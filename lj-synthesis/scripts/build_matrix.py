#!/usr/bin/env python3
"""Group related versions, retain counterevidence and report potential sample overlap."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from corpus_schema import compute_work_cluster_id, utc_now_iso  # noqa: E402
sys.path.insert(0, str(SCRIPT_DIR.parent.parent))
from _lj.jsonio import loads
from _lj.evidence_contract import checks, evidence_digest, read_checks
from _lj.store import create_once, digest_or_missing, report_conflicts, write_revision
from workbench import VALID_PROFILES, detect_workbench, format_pdf_locator  # noqa: E402

_REPO_DOI_RX = re.compile(
    r"\b(10\.(?:5281/zenodo|5061/dryad|6084/m9\.figshare|17605/osf\.io|7910/dvn|5066/)[A-Za-z0-9._/-]+)",
    re.I,
)
_NAMED_DB_RX = re.compile(
    r"\b(BioTIME|PREDICTS|Living\s+Planet\s+Index|LPD|Breeding\s+Bird\s+Survey|"
    r"North\s+American\s+BBS|TRY\s+Plant\s+Trait|COMPADRE|COMADRE|PanTHERIA|EltonTraits|"
    r"AVONET|GPDD|RivFishTIME|InsectChange|sPlot|ForestGEO)\b",
    re.I,
)
_RAW_PORTAL_DB_SET = {"GBIF", "EBIRD", "NEON", "WORLDCLIM", "CHELSA", "ERA5", "MODIS", "LANDSAT"}


def _extract_row_datasets(row: dict[str, Any]) -> tuple[set[str], set[str], set[str]]:
    repo_dois: set[str] = set()
    accessions: set[str] = set()
    named_dbs: set[str] = set()

    fp = row.get("dataset_fingerprint")
    if isinstance(fp, dict):
        for d in fp.get("data_repository_dois") or []:
            if isinstance(d, str) and d.strip():
                repo_dois.add(d.strip().lower().rstrip(".,;)"))
        for a in fp.get("accession_ids") or []:
            if isinstance(a, str) and a.strip():
                accessions.add(a.strip().upper())
        for db in fp.get("named_databases") or []:
            if isinstance(db, str) and db.strip():
                norm_db = re.sub(r"\s+", " ", db.strip()).upper()
                if norm_db not in _RAW_PORTAL_DB_SET:
                    named_dbs.add(norm_db)
        card = fp.get("dataset_card")
        if isinstance(card, str) and card.strip():
            for m in _REPO_DOI_RX.finditer(card):
                repo_dois.add(m.group(1).lower().rstrip(".,;)"))
            for m in _NAMED_DB_RX.finditer(card):
                named_dbs.add(re.sub(r"\s+", " ", m.group(1).strip()).upper())

    slots = row.get("anti_generalization_slots") if isinstance(row.get("anti_generalization_slots"), dict) else {}
    excerpt = " ".join(
        str(x)
        for x in (
            row.get("verbatim_excerpt") or "",
            row.get("verbatim_quote") or "",
            slots.get("claim_verbatim") or "",
        )
        if x
    )
    for m in _REPO_DOI_RX.finditer(excerpt):
        repo_dois.add(m.group(1).lower().rstrip(".,;)"))
    for m in _NAMED_DB_RX.finditer(excerpt):
        named_dbs.add(re.sub(r"\s+", " ", m.group(1).strip()).upper())
    return repo_dois, accessions, named_dbs


def _source_path(root: Path, name: str) -> Path:
    """Accept corpus-relative and project-relative names. Never guess by basename."""
    root = root.resolve(strict=True)
    label = name.replace("\\", "/")
    rel = Path(label)
    if (label.startswith("//") or ".." in rel.parts or rel.suffix.lower() != ".md"
            or ":" in label[len(rel.drive):] or (rel.drive and not rel.is_absolute())):
        raise ValueError("invalid source path")
    variants = [root / rel]
    if not rel.is_absolute() and rel.parts[0] == root.name:
        variants.append(root.parent / rel)
    paths = {p.resolve() for p in variants if p.is_relative_to(root)}
    matches = [p for p in paths if p.is_relative_to(root) and p.is_file()]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous source")
    return matches[0]


def _passage(row: dict, root: Path | None) -> tuple[str, bool | None]:
    """Only operator-authorized sources can upgrade a candidate to an exact match."""
    anchor = row.get("anchor")
    quote = row.get("verbatim_quote") or row.get("verbatim_excerpt") or ""
    if root is None or not anchor:
        return quote, None
    from _lj.anchors import replay
    try:
        path = _source_path(root, row["md_file"])
        source = path.read_bytes()
        if row.get("md_sha256") != hashlib.sha256(source).hexdigest():
            return "", False
        if row.get("match_basis") == "pdf_page":
            from _lj.pages import companion, corroborated, inspect_pages, page_bytes

            page = row["page"]
            pdf = companion(path, row.get("pdf_file"), root)
            digest, pages = inspect_pages(pdf, [page])
            if not digest or digest != row.get("pdf_sha256") or not corroborated(pages.get(page, ()), quote):
                return "", False
        if row.get("anchor_origin") == "pdf_page":
            if row.get("match_basis") != "pdf_page":
                return "", False
            snapshot = anchor["snapshot"]["sha256"]
            source = next((raw for raw in page_bytes(pages[page], page)
                           if hashlib.sha256(raw).hexdigest() == snapshot), None)
            if source is None:
                return "", False
        proof = replay(source, anchor)["anchor"]
        if (proof["source_id"] != row.get("work_cluster_id")
                or row.get("claim_id") != proof["claim_id"]
                or quote.replace("\\r\\n", "\\n") != proof["selector"]["exact"]):
            return "", False
        scope = proof.get("scope", {})
        if row.get("page") != scope.get("page") or type(row.get("page")) is not type(scope.get("page")):
            return "", False
        for field, kind in (("audio_timecode", "time"), ("jats_section", "jats"), ("section_heading", "section")):
            if field in row and row[field] != scope.get(kind):
                return "", False
        return proof["selector"]["exact"], True
    except (OSError, KeyError, ValueError, TypeError, RuntimeError, AttributeError):
        return "", False


def _assess(row: dict, excerpt: str, matched: bool | None) -> tuple[str, dict, bool]:
    """Replay submitted observations even without file access, without certifying their source."""
    previous = row.get("checks", {})
    flags = previous.get("flags", [])
    if not isinstance(flags, list) or any(not isinstance(flag, str) for flag in flags):
        raise ValueError("invalid flags")
    flags = list(flags)
    role = str(row.get("highlight_role") or "").strip().lower()
    epistemic = row.get("epistemic_2d") or {}
    if "contradicted" in (row.get("proposed_support_verdict"), epistemic.get("support_verdict")):
        role = "counterevidence"
    observation = checks(quote_matched=matched)
    if row.get("evidence_sha256") or (row.get("schema_version") == "lj-rcs/v7" and row.get("anchor")):
        if row.get("evidence_sha256") != evidence_digest(row):
            flags.append("evidence_changed_or_unbound")
            if matched is not False:
                observation["quote_matched"] = None
    if matched is False:
        flags.append("source_replay_failed")
    elif (row.get("evidence_sha256") or "numeric_checks" in row
          or previous.get("numeric_audit", {}).get("status", "not_run") != "not_run"):
        # A card can never supply its own successful interpretation or reproduction.
        proposal = dict(row.get("proposed_comparison") or {})
        proposal.update(claim_summary=row.get("claim_summary"),
                        material_state=epistemic.get("material_state"), numeric_checks=row.get("numeric_checks"))
        replayed = read_checks(excerpt, proposal, source_sha256=row.get("md_sha256", ""))
        flags.extend(replayed["flags"])
        audit = observation["numeric_audit"] = replayed["numeric_audit"]
        if audit != previous.get("numeric_audit", {"status": "not_run"}):
            flags.append("numeric_receipt_changed")
    concern = (role in {"counterevidence", "caveat"} or any(f != "locator_candidate_only" for f in flags))
    observation.update(flags=list(dict.fromkeys(flags)), interpretation="needs_review" if concern else "pending_review")
    return role, observation, concern


def build_matrix(rcs_paths: list[Path], min_score: int = 3, workbench_profile: str = "plain",
                 source_root: Path | None = None) -> dict[str, Any]:
    clusters: dict[str, dict[str, Any]] = {}
    raw_count = 0
    study_roles = {}
    missing_ids = 0
    failed_replays = 0

    for p in rcs_paths:
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            row = loads(line)
            raw_count += 1
            if not isinstance(row, dict) or not isinstance(row.get("checks", {}), dict):
                raise ValueError("expected an RCS object with structured checks")
            excerpt, matched = _passage(row, source_root)
            role, observation, adverse = _assess(row, excerpt, matched)
            if int(row.get("relevance_score", 0)) < min_score and not adverse:
                continue
            cid = row.get("work_cluster_id") or compute_work_cluster_id(row)
            if matched is False:
                failed_replays += 1
            sid = row.get("study_cluster_id")
            if isinstance(sid, str) and sid.strip() and sid.lower().strip() not in ("unknown", "na", "n/a", "tbd"):
                study_roles.setdefault(sid.strip().lower(), set()).add(str(row.get("role") or "unknown").strip().lower())
            else:
                missing_ids += 1
            entry = clusters.get(cid)
            if entry is None:
                entry = {
                    "work_cluster_id": cid,
                    "slug": row.get("slug") or "",
                    "title": row.get("title") or "",
                    "authors_year": row.get("authors_year") or "",
                    "venue": row.get("venue") or "",
                    "doi": row.get("doi") or "",
                    "max_score": int(row.get("relevance_score", 0)),
                    "locators": [],
                    "quantitative_cues": [],
                    "evidence_passages": [],
                    "dataset_fingerprint": {
                        "data_repository_dois": [],
                        "accession_ids": [],
                        "named_databases": [],
                    },
                }
                clusters[cid] = entry
            else:
                entry["max_score"] = max(entry["max_score"], int(row.get("relevance_score", 0)))
                # Prefer journal DOI/venue over arXiv preprint if merged
                if row.get("doi") and ("arxiv" in entry["doi"].lower() or not entry["doi"]):
                    entry["doi"] = row["doi"]
                    if row.get("venue"):
                        entry["venue"] = row["venue"]

            loc = row.get("locator") or ""
            if row.get("locator_type") == "pdf-page" and row.get("page") and row.get("pdf_file"):
                loc = format_pdf_locator(
                    row["pdf_file"],
                    int(row["page"]),
                    f"P{int(row['page'])}",
                    profile=workbench_profile,
                    in_table=True,
                )
            if loc and loc not in entry["locators"]:
                entry["locators"].append(loc)
            for q in row.get("quantitative_cues") or []:
                if q not in entry["quantitative_cues"]:
                    entry["quantitative_cues"].append(q)
            entry["evidence_passages"].append({
                "locator": loc,
                "score": row.get("relevance_score"),
                "excerpt": excerpt,
                "anchor": row.get("anchor"),
                "highlight_role": role,
                "study_cluster_id": sid,
                "role": row.get("role") or "unknown",
                "match_basis": row.get("match_basis") if matched else None,
                "md_sha256": row.get("md_sha256"),
                "pdf_sha256": row.get("pdf_sha256"),
                "source_sha256": row.get("pdf_sha256") if row.get("match_basis") == "pdf_page" else row.get("md_sha256"),
                "proposed_comparison": row.get("proposed_comparison") or {},
                "claim_summary": row.get("claim_summary") or "",
                "checks": observation,
                **({"numeric_checks": row["numeric_checks"]} if "numeric_checks" in row else {}),
            })

            r_dois, r_acc, r_dbs = _extract_row_datasets(row)
            efp = entry["dataset_fingerprint"]
            for tok in sorted(r_dois):
                if tok not in efp["data_repository_dois"]:
                    efp["data_repository_dois"].append(tok)
            for tok in sorted(r_acc):
                if tok not in efp["accession_ids"]:
                    efp["accession_ids"].append(tok)
            for tok in sorted(r_dbs):
                if tok not in efp["named_databases"]:
                    efp["named_databases"].append(tok)

    studies = sorted(clusters.values(), key=lambda x: x["max_score"], reverse=True)

    # Detect cross-study shared-dataset non-independence across distinct work_cluster_ids
    token_index: dict[tuple[str, str], list[dict[str, str]]] = {}
    for s in studies:
        fp = s.get("dataset_fingerprint") or {}
        label = s["authors_year"] or s["slug"] or s["work_cluster_id"]
        for d in fp.get("data_repository_dois") or []:
            token_index.setdefault(("repository_doi", d), []).append(
                {"work_cluster_id": s["work_cluster_id"], "slug": s["slug"], "label": label}
            )
        for a in fp.get("accession_ids") or []:
            token_index.setdefault(("accession_id", a), []).append(
                {"work_cluster_id": s["work_cluster_id"], "slug": s["slug"], "label": label}
            )
        for db in fp.get("named_databases") or []:
            token_index.setdefault(("named_database", db), []).append(
                {"work_cluster_id": s["work_cluster_id"], "slug": s["slug"], "label": label}
            )

    overlap_warnings: list[dict[str, Any]] = []
    for (kind, token), holders in sorted(token_index.items()):
        unique_cids = {h["work_cluster_id"] for h in holders}
        if len(unique_cids) >= 2:
            overlap_warnings.append({
                "kind": kind,
                "severity": "high_exact_archive" if kind in ("repository_doi", "accession_id") else "candidate_verify_subset",
                "shared_dataset": token,
                "study_count": len(unique_cids),
                "work_cluster_ids": sorted(unique_cids),
                "studies": [h["label"] for h in holders],
            })

    return {
        "schema_version": "lj-evidence-matrix/v4",
        "study_clusters_declared": len(study_roles),
        "study_roles": {k: sorted(v) for k, v in sorted(study_roles.items())},
        "cards_without_study_id": missing_ids,
        "failed_replays": failed_replays,
        "independent_studies": None,
        "generated_at": utc_now_iso(),
        "raw_rcs_cards_read": raw_count,
        "unique_work_clusters": len(studies),
        "dataset_overlap_warnings": overlap_warnings,
        "studies": studies,
    }


def render_markdown(matrix: dict[str, Any]) -> str:
    lines = [
        "# Deduplicated Empirical Evidence Matrix (`lj-synthesis`)",
        "",
        f"- **Generated**: `{matrix['generated_at']}`",
        f"- **Distinct works**: `{matrix['unique_work_clusters']}` (from `{matrix['raw_rcs_cards_read']}` RCS cards)",
    ]
    lines.append(f"- Declared study clusters {matrix['study_clusters_declared']}. "
                 f"Unassigned cards {matrix['cards_without_study_id']}. Independence requires review.")
    warnings = matrix.get("dataset_overlap_warnings") or []
    if warnings:
        lines.append(f"- **Shared-Dataset Non-Independence Alerts**: `{len(warnings)}`")
    lines.extend([
        "",
        "| Work & Venue | Score | Sample / Quant Cues | Excerpt / match status | Exact Locator(s) |",
        "| :--- | ---: | :--- | :--- | :--- |",
    ])
    for s in matrix["studies"]:
        title = s["title"].replace("|", "\\|")
        venue = s["venue"].replace("|", "\\|")
        study_col = f"**{s['authors_year'] or s['slug']}** · *{title}*"
        if s["venue"]:
            study_col += f" ({venue})"
        quant_col = ", ".join(f"`{q}`" for q in s["quantitative_cues"][:4]) or "`⚠待核 (inspect PDF)`"
        passages = s["evidence_passages"]
        concerns = [p for p in passages if p["checks"]["interpretation"] == "needs_review"]
        opposing = [p for p in passages if p["highlight_role"] == "counterevidence"]
        discrepancies = [p for p in passages if p["checks"].get("numeric_audit", {}).get("status") == "discrepancy"]
        pool = opposing or discrepancies or concerns or passages
        top = next((p for p in pool if p["checks"]["quote_matched"] is True), pool[0])
        label = {True: "matched", None: "candidate", False: "stale"}[top["checks"]["quote_matched"]]
        top_ex = ("[" + label + "] " + top["excerpt"]).replace("|", "\\|").replace("\n", " ")
        notes = [f"{name} {len(rows)} 条" for name, rows in
                 (("待复核", concerns), ("待核反证", opposing), ("统计不一致", discrepancies)) if rows]
        if notes:
            top_ex = "**" + " · ".join(notes) + "** · " + top_ex
        priority = [p["locator"] for p in [top, *concerns] if p["locator"]]
        loc_col = ", ".join(dict.fromkeys(priority + s["locators"][:4])) or "unanchored"
        lines.append(f"| {study_col} | {s['max_score']} | {quant_col} | {top_ex[:260]} | {loc_col} |")
    lines.append("")

    lines.extend(["原文片段仅供定位。解释、复算和使用许可须分别核对。", ""])
    if warnings:
        lines.extend([
            "## Shared-Dataset Overlap Warnings (Cross-Study Non-Independence Check)",
            "",
        ])
        for w in warnings:
            action_note = (
                "exact shared archive/accession — adjust $N_{\\text{eff}}$ or model study-cluster covariance."
                if w.get("severity") == "high_exact_archive"
                else "curated database shared — verify taxonomic/spatial/temporal subset overlap before treating as independent $N_{\\text{eff}}$."
            )
            lines.append(
                f"- **`{w['shared_dataset']}`** (`{w['kind']}` · `{w.get('severity', 'candidate')}`) across `{w['study_count']}` distinct works: "
                f"{', '.join(f'**{st}**' for st in w['studies'])} — {action_note}"
            )
        lines.append("")
    return "\n".join(lines)


@report_conflicts
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build deduplicated ScholarQA-style Evidence Matrix from rcs.jsonl files.")
    ap.add_argument("rcs", nargs="+", type=Path, help="Input rcs.jsonl file(s) from lj-read/scripts/extract_rcs.py")
    ap.add_argument("--min-score", type=int, default=3, help="Minimum ordinary candidate score. Keep flagged evidence regardless of score.")
    ap.add_argument("--expect-md-sha256", default="missing", help="Reviewed SHA-256 for a generated matrix replacement")
    ap.add_argument("--source-root", type=Path, help="Replay frozen anchors inside this trusted Markdown corpus")
    ap.add_argument("--json-out", type=Path, help="Optional JSON matrix output path")
    ap.add_argument("--md-out", type=Path, help="Optional Markdown table output path")
    ap.add_argument("--workbench", choices=VALID_PROFILES, default="auto", help="Workbench profile (auto|plain|obsidian-hub)")
    ap.add_argument("--hub-root", type=Path, default=None, help="Explicit Hub/Obsidian vault root")
    args = ap.parse_args(argv)

    if args.md_out and digest_or_missing(args.md_out) != args.expect_md_sha256:
        print("409: choose a new output or supply the reviewed matrix digest", file=sys.stderr)
        return 49
    wb = detect_workbench(args.md_out or args.rcs[0], profile=args.workbench, hub_root=args.hub_root)
    try:
        matrix = build_matrix(args.rcs, min_score=args.min_score, workbench_profile=wb["profile"], source_root=args.source_root)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        print("Invalid evidence input. No matrix written.", file=sys.stderr)
        return 2
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        create_once(args.json_out, json.dumps(matrix, ensure_ascii=False, indent=2) + "\n")
    md = render_markdown(matrix)
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        write_revision(args.md_out, md, args.expect_md_sha256)
        print(f"Wrote evidence matrix ({matrix['unique_work_clusters']} distinct works) -> {args.md_out}")
    else:
        print(md)
    return 11 if matrix["failed_replays"] else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
