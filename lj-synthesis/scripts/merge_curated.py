#!/usr/bin/env python3
"""Deterministic, provenance-preserving multi-paper dataset merger (`lj-synthesis` v5).

Pure Python 3.11+ stdlib only. Design invariants:
  1. Prevents self-ingestion (skips output paths, `*.raw.json`, `*.verification_report.json`,
     and `*merge_audit.json`).
  2. By default REQUIRES a matching sibling `<file>.verification_report.json` whose
     `output_sha256` matches the exact bytes of `<file>` (opt-out only via `--allow-unverified`,
     explicitly stamped in `merge_audit.json`).
  3. Preserves every record and its `provenance` object unchanged (never strips `provenance`).
  4. Handles empty arrays `[]` (papers with zero qualifying records) honestly with zero mock rows.
  5. Conflict-aware deduplication on `--id-fields`:
     - Same identity + identical analytical values -> deduplicate cleanly.
     - Same identity + DIFFERENT analytical values -> flag explicit conflict in `merge_audit.json`
       (never silently overwrite or drop!).
  6. Produces byte-identical outputs across repeated runs (sorted inputs, sorted keys, LF newlines).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SUITE_DIR = SCRIPT_DIR.parent.parent
if str(SUITE_DIR) not in sys.path:
    sys.path.insert(0, str(SUITE_DIR))

from _lj.store import atomic_write, digest_or_missing  # noqa: E402

MERGE_SCHEMA_VERSION = "lj-curated-merge/v1.0"
SKIP_SUFFIXES = (".raw.json", ".raw.jsonl", ".verification_report.json", "merge_audit.json")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_records_from_bytes(raw_bytes: bytes, filename: str) -> list[dict[str, Any]]:
    raw = raw_bytes.decode("utf-8-sig")
    if filename.lower().endswith(".jsonl"):
        return [json.loads(ln) for ln in raw.splitlines() if ln.strip()]
    data = json.loads(raw)
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("answer"), list):
        return data["answer"]
    raise ValueError(f"{filename}: unsupported JSON container (expected list, JSONL, or {{'answer': [...]}})")


def _analytical_signature(rec: dict[str, Any]) -> str:
    """Canonical signature of all non-provenance analytical fields for conflict detection."""
    body = {k: v for k, v in rec.items() if k != "provenance"}
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _record_identity(rec: dict[str, Any], id_fields: list[str]) -> str | None:
    if not id_fields:
        return None
    parts = [rec.get(f) for f in id_fields]
    if all(p is None for p in parts):
        return None
    return json.dumps(parts, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def merge_curated_directory(
    input_dir: Path,
    *,
    exclude_paths: set[Path] | None = None,
    id_fields: list[str] | None = None,
    allow_unverified: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Deterministically merge per-paper curated files from `input_dir`."""
    root = input_dir.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")
    excluded = {p.resolve() for p in (exclude_paths or set())}
    id_cols = list(id_fields or [])

    candidates: list[Path] = []
    for p in sorted(root.iterdir(), key=lambda x: x.name):
        if not p.is_file() or p.is_symlink():
            continue
        if p.resolve() in excluded:
            continue
        lname = p.name.lower()
        if not (lname.endswith(".json") or lname.endswith(".jsonl")):
            continue
        if any(lname.endswith(suf) for suf in SKIP_SUFFIXES):
            continue
        candidates.append(p)

    merged_records: list[dict[str, Any]] = []
    # Track EVERY seen analytical signature per identity so conflicting A, B, B deduplicates exact B cleanly
    seen_identities: dict[str, dict[str, Any]] = {}  # id_key -> {first_sig, first_file, first_idx, sigs: set[str]}
    conflicts: list[dict[str, Any]] = []
    deduped_count = 0
    input_audit: list[dict[str, Any]] = []
    agg_rejected = 0
    agg_unverifiable = 0
    agg_verified = 0
    skipped_unverified_files: list[dict[str, str]] = []

    for fp in candidates:
        raw_bytes = fp.read_bytes()
        file_sha = _sha256_bytes(raw_bytes)
        rep_path = Path(str(fp) + ".verification_report.json")
        rep_data: dict[str, Any] | None = None
        verified_digest_ok = False

        if rep_path.is_file():
            try:
                rep_data = json.loads(rep_path.read_text(encoding="utf-8-sig"))
                if rep_data.get("output_sha256") == file_sha:
                    verified_digest_ok = True
            except Exception:
                rep_data = None

        if not verified_digest_ok and not allow_unverified:
            reason = (
                "verification_report_sha256_mismatch"
                if rep_path.is_file()
                else "missing_verification_report"
            )
            skipped_unverified_files.append({"file": fp.name, "reason": reason})
            continue

        recs = _load_records_from_bytes(raw_bytes, fp.name)
        if verified_digest_ok and rep_data is not None:
            agg_verified += int(rep_data.get("verified_records", 0))
            agg_rejected += int(rep_data.get("rejected_records", 0))
            agg_unverifiable += int(rep_data.get("unverifiable_records", 0))

        file_added = 0
        for r_idx, rec in enumerate(recs):
            if not isinstance(rec, dict) or not isinstance(rec.get("provenance"), dict):
                raise ValueError(f"{fp.name}[{r_idx}]: record missing mandatory provenance object")
            ident = _record_identity(rec, id_cols)
            sig = _analytical_signature(rec)
            if ident is not None and ident in seen_identities:
                entry = seen_identities[ident]
                if sig in entry["sigs"]:
                    deduped_count += 1
                    continue
                entry["sigs"].add(sig)
                conflicts.append({
                    "identity": json.loads(ident),
                    "first_file": entry["first_file"],
                    "first_merged_index": entry["first_idx"],
                    "conflicting_file": fp.name,
                    "conflicting_record_index": r_idx,
                    "first_values": json.loads(entry["first_sig"]),
                    "conflicting_values": json.loads(sig),
                })
                # Preserve BOTH conflicting distinct variants (never silently overwrite!)
                merged_records.append(rec)
                file_added += 1
            else:
                if ident is not None:
                    seen_identities[ident] = {
                        "first_sig": sig,
                        "first_file": fp.name,
                        "first_idx": len(merged_records),
                        "sigs": {sig},
                    }
                merged_records.append(rec)
                file_added += 1

        input_audit.append({
            "file": fp.name,
            "sha256": file_sha,
            "verified_report_matched": verified_digest_ok,
            "records_in_file": len(recs),
            "records_added": file_added,
            "empty_zero_mock_paper": len(recs) == 0,
        })

    audit = {
        "schema_version": MERGE_SCHEMA_VERSION,
        "allow_unverified": allow_unverified,
        "verified_inputs_only": (not allow_unverified) and len(skipped_unverified_files) == 0,
        "input_files_merged": len(input_audit),
        "empty_zero_mock_files": sum(1 for a in input_audit if a["empty_zero_mock_paper"]),
        "skipped_unverified_files": skipped_unverified_files,
        "total_merged_records": len(merged_records),
        "deduplicated_exact_matches": deduped_count,
        "conflict_count": len(conflicts),
        "conflicts": conflicts,
        "aggregated_verification_counts": {
            "verified_records": agg_verified,
            "rejected_records": agg_rejected,
            "unverifiable_records": agg_unverifiable,
        },
        "inputs": input_audit,
    }
    return merged_records, audit


def _safe_csv_cell(val: Any) -> Any:
    """Neutralize spreadsheet formula injection on string cells while preserving pure numbers."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val
    s = json.dumps(val, ensure_ascii=False, sort_keys=True) if isinstance(val, (dict, list)) else str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        # Allow pure numeric literals (e.g. "-0.05", "+1.2") without quoting
        try:
            float(s)
            return s
        except ValueError:
            return "'" + s
    return s


def _render_csv(records: list[dict[str, Any]]) -> bytes:
    cols: list[str] = []
    for r in records:
        for k in sorted(r.keys()):
            if k != "provenance" and k not in cols:
                cols.append(k)
    cols.extend(["provenance_paper_id", "provenance_file_path", "provenance_source_type"])
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    writer.writeheader()
    for r in records:
        prov = r.get("provenance") or {}
        row = {}
        for c in cols:
            if c == "provenance_paper_id":
                row[c] = _safe_csv_cell(prov.get("paper_id", ""))
            elif c == "provenance_file_path":
                row[c] = _safe_csv_cell(prov.get("file_path", ""))
            elif c == "provenance_source_type":
                row[c] = _safe_csv_cell(prov.get("source_type", ""))
            else:
                row[c] = _safe_csv_cell(r.get(c, ""))
        writer.writerow(row)
    return buf.getvalue().encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic provenance-preserving multi-paper dataset merger (`lj-synthesis` v5).")
    ap.add_argument("--input-dir", required=True, type=Path, help="Directory holding per-paper curated JSON/JSONL files")
    ap.add_argument("--output-json", required=True, type=Path, help="Unified merged JSON output path")
    ap.add_argument("--output-csv", type=Path, default=None, help="Optional flat CSV export path (provenance summary preserved)")
    ap.add_argument("--audit-out", type=Path, default=None, help="Optional audit JSON path (default: <output-json>.merge_audit.json)")
    ap.add_argument("--id-fields", default="", help="Comma-separated fields defining observation identity for conflict-aware dedup")
    ap.add_argument("--allow-unverified", action="store_true", help="Allow merging files lacking a matching verification_report.json")
    ap.add_argument("--fail-on-conflicts", action="store_true", help="Exit 1 if any conflicting duplicate records or skipped unverified files exist")
    args = ap.parse_args(argv)

    audit_path = args.audit_out or Path(str(args.output_json) + ".merge_audit.json")
    exclude = {args.output_json, audit_path}
    if args.output_csv is not None:
        exclude.add(args.output_csv)
    id_fields = [s.strip() for s in args.id_fields.split(",") if s.strip()]

    records, audit = merge_curated_directory(
        args.input_dir,
        exclude_paths=exclude,
        id_fields=id_fields,
        allow_unverified=args.allow_unverified,
    )

    out_bytes = (json.dumps(records, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    audit["output_json_sha256"] = _sha256_bytes(out_bytes)

    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(args.output_json, out_bytes, digest_or_missing(args.output_json))

    if args.output_csv is not None:
        csv_bytes = _render_csv(records)
        audit["output_csv_sha256"] = _sha256_bytes(csv_bytes)
        args.output_csv.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(args.output_csv, csv_bytes, digest_or_missing(args.output_csv))

    audit_bytes = (json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(audit_path, audit_bytes, digest_or_missing(audit_path))

    print(json.dumps({
        "merged_records": audit["total_merged_records"],
        "input_files_merged": audit["input_files_merged"],
        "skipped_unverified": len(audit["skipped_unverified_files"]),
        "conflicts": audit["conflict_count"],
        "output_json_sha256": audit["output_json_sha256"],
    }, ensure_ascii=False))

    if args.fail_on_conflicts and (audit["conflict_count"] > 0 or audit["skipped_unverified_files"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
