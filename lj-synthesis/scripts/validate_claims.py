#!/usr/bin/env python3
"""Deterministic, zero-dependency v4.0 validator for `lj-synthesis` claim packets (`claims/*.md` + `claims.base`).

Checks enforced on every claim packet:
  1. Independent-cluster / N_eff anti-laundering gate:
     - Requires `study_cluster_id` (or `study_cluster_ids` / `dataset_cluster`) and `n_eff` (or `cluster_count`).
     - Computes unique cluster count when a cluster list or per-source `evidence` mapping is given,
       and FAILS if `n_eff` exceeds unique independent clusters (catching same-cluster multi-carrier laundering).
     - FAILS if a single scalar `study_cluster_id` is paired with `n_eff > 1` (without distinct cluster IDs).
     - Checks study roles separately from document totals.
  2. Counterexample search boundary gate:
     - Requires non-empty, non-placeholder `counterexample_search_bound` (or legacy `counter_search_scope`).
  3. Status enum gate:
     - Core v4.0 statuses: `supported | contested | underdetermined`.
     - Extended synthesis-packet statuses (allowed unless `--strict-status`):
       `gap | residue | incommensurable | access_failed | rejected`.
  4. Page & source anchor validity gate:
     - Requires at least one valid source anchor (`primary_anchor` or body citation link).
     - Validates `#page=K` (`K >= 1`, integer; checks `K <= page_count` when PDF exists under `--vault-root`).
     - Rejects malformed `#page=0`, `#page=-1`, `#page=NaN`, fake `.md#Page K`, and unencoded `obsidian://...#page=`.
  5. Companion Obsidian `.base` file check:
     - Verifies `views:` and `filters:` structure and checks `file.inFolder(...)` alignment with the claims folder.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote
import hashlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_shared"))
from evidence_contract import checks  # noqa: E402


CORE_STATUSES = frozenset({"supported", "contested", "underdetermined"})
EXTENDED_STATUSES = frozenset({"gap", "residue", "incommensurable", "access_failed", "rejected"})
ALL_STATUSES = CORE_STATUSES | EXTENDED_STATUSES

PLACEHOLDER_VALUES = frozenset({"", "-", "--", "—", "tbd", "todo", "n/a", "na", "none", "null", "?", "pending"})

WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\]|#\\]+)(?:#([^\]|\\]+))?(?:\\?\|[^\]]*)?\]\]")
MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s#]+)(?:#([^)\s]+))?\)")
OBSIDIAN_URI_RE = re.compile(r"obsidian://open\?[^\s)\]>\"']+")
INLINE_PAGE_LOCATOR_RE = re.compile(
    r"(?:#page=\d+|pdf-p\d{4}|<!--\s*pdf-p\d+|<!--\s*audio-t|<!--\s*jats-sec:|"
    r"jats-sec:[^\s\]]+|\bp\.?\s*\d+|\bpp\.?\s*\d+|\bP\d+\b|¶\s*\d+|\b\d{1,2}:\d{2}(?::\d{2})?\b)",
    re.IGNORECASE,
)


def _strip_quotes(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1].strip()
    return s


def parse_yaml_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Zero-dependency YAML subset parser supporting scalars, inline/block lists, and simple list-of-dicts."""
    norm = text.replace("\r\n", "\n").lstrip("\ufeff")
    m = re.match(r"^---\n([\s\S]*?)\n---\n?", norm)
    if not m:
        return {}, norm
    raw = m.group(1)
    body = norm[m.end() :]
    meta: dict[str, Any] = {}
    lines = raw.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if line.startswith((" ", "\t")) or ":" not in line:
            i += 1
            continue
        key, rest = line.split(":", 1)
        key = key.strip()
        val_str = rest.strip()
        if val_str:
            if val_str.startswith("[") and val_str.endswith("]"):
                inner = val_str[1:-1].strip()
                if not inner:
                    meta[key] = []
                else:
                    meta[key] = [_strip_quotes(x) for x in inner.split(",") if x.strip()]
            else:
                meta[key] = _strip_quotes(val_str)
            i += 1
        else:
            # Look ahead for indented block list or mapping
            items: list[Any] = []
            j = i + 1
            while j < len(lines):
                nxt = lines[j]
                if not nxt.strip() or nxt.strip().startswith("#"):
                    j += 1
                    continue
                if not nxt.startswith((" ", "\t")):
                    break
                s_nxt = nxt.strip()
                if s_nxt.startswith("- "):
                    item_val = s_nxt[2:].strip()
                    if ":" in item_val and not item_val.startswith(('"', "'", "http://", "https://", "[[")):
                        # List of dicts
                        k2, v2 = item_val.split(":", 1)
                        d: dict[str, str] = {k2.strip(): _strip_quotes(v2)}
                        j += 1
                        while j < len(lines):
                            sub = lines[j]
                            if not sub.strip() or sub.strip().startswith("#"):
                                j += 1
                                continue
                            if sub.startswith(("    ", "\t\t")) or (
                                sub.startswith("  ") and not sub.strip().startswith("- ")
                            ):
                                if ":" in sub:
                                    sk, sv = sub.strip().split(":", 1)
                                    d[sk.strip()] = _strip_quotes(sv)
                                j += 1
                            else:
                                break
                        items.append(d)
                        continue
                    items.append(_strip_quotes(item_val))
                j += 1
            meta[key] = items if items else ""
            i = j
    return meta, body


def _parse_int(val: Any) -> int | None:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    if isinstance(val, str) and re.fullmatch(r"-?\d+", val.strip()):
        return int(val.strip())
    return None


def _get_pdf_page_count(pdf_path: Path) -> int | None:
    try:
        import pymupdf  # type: ignore

        doc = pymupdf.open(pdf_path)
        n = len(doc)
        doc.close()
        return n
    except Exception:
        pass
    try:
        import pypdf  # type: ignore

        return len(pypdf.PdfReader(str(pdf_path)).pages)
    except Exception:
        pass
    companion_md = pdf_path.with_suffix(".md")
    if companion_md.exists():
        try:
            head = companion_md.read_text(encoding="utf-8", errors="replace")[:2048]
            m = re.search(r"^page_count:\s*(\d+)\s*$", head, re.M)
            if m:
                return int(m.group(1))
        except Exception:
            pass
    return None


def _validate_pdf_anchor(
    raw_rel: str,
    anchor: str,
    vault_root: Path | None,
    page_cache: dict[str, int | None],
    errors: list[str],
    warnings: list[str],
) -> None:
    pdf_file = None
    if vault_root is not None:
        rel = unquote(raw_rel).replace("\\", "/")
        root = vault_root.resolve()
        if rel.startswith("/") or ":" in rel or ".." in rel.split("/") or "\x00" in rel:
            errors.append(f"Unsafe PDF path outside the vault: `{raw_rel}`.")
            return
        try:
            pdf_file = (root / rel).resolve()
            pdf_file.relative_to(root)
            if not pdf_file.is_file():
                errors.append(f"Broken PDF link: `{raw_rel}` does not exist.")
                return
        except (OSError, RuntimeError, ValueError):
            errors.append(f"Unable to resolve PDF inside vault: `{raw_rel}`.")
            return
    if not anchor:
        warnings.append(f"PDF anchor `{raw_rel}` has no `#page=K` locator.")
        return
    # Check for page= parameter
    m_page = re.search(r"(?:^|&)page=([^&]+)", anchor)
    if not m_page:
        errors.append(f"Invalid PDF anchor `#{anchor}` on `{raw_rel}`: missing `page=<int>` parameter.")
        return
    raw_page = m_page.group(1).strip()
    if not re.fullmatch(r"\d+", raw_page):
        errors.append(f"Invalid PDF page number `page={raw_page}` on `{raw_rel}`: must be a positive integer.")
        return
    pno = int(raw_page)
    if pno < 1:
        errors.append(f"PDF page out of bounds: `{raw_rel}#page={pno}` (must be >= 1).")
        return

    if pdf_file is not None:
        key = str(pdf_file)
        if key not in page_cache:
            page_cache[key] = _get_pdf_page_count(pdf_file)
        pc = page_cache[key]
        if pc is None:
            errors.append(f"Unverifiable PDF page count: `{raw_rel}`.")
        elif pno > pc:
            errors.append(f"PDF page out of bounds: `{raw_rel}#page={pno}` (page_count={pc}).")
    else:
        warnings.append(f"No vault root: PDF file and page not checked for `{raw_rel}`.")


def validate_claim_file(
    claim_path: Path,
    *,
    vault_root: Path | None = None,
    strict_status: bool = False,
    require_confronted: bool = False,
    page_cache: dict[str, int | None] | None = None,
) -> dict[str, Any]:
    """Validate a single `claims/*.md` packet deterministically."""
    errors: list[str] = []
    warnings: list[str] = []
    cache = page_cache if page_cache is not None else {}

    raw = claim_path.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    meta, body = parse_yaml_frontmatter(text)

    if not meta:
        return {
            "ok": False,
            "file": str(claim_path),
            "claim_id": claim_path.stem,
            "errors": ["Missing YAML frontmatter (`--- ... ---`)."],
            "warnings": [],
        }

    claim_id = str(meta.get("claim_id") or meta.get("id") or claim_path.stem)

    # 1. Status enum check
    status = str(meta.get("status") or "").strip().lower()
    allowed = CORE_STATUSES if strict_status else ALL_STATUSES
    if not status:
        errors.append("Missing required `status` field (expected: `supported | contested | underdetermined`).")
    elif status not in allowed:
        enum_hint = "supported | contested | underdetermined"
        if not strict_status:
            enum_hint += " | gap | residue | incommensurable | access_failed | rejected"
        errors.append(f"Invalid `status: {status}` (allowed: `{enum_hint}`).")

    # 2. Independent cluster & N_eff anti-laundering check
    raw_neff = meta.get("n_eff")
    used_legacy_cluster_count = False
    if raw_neff is None or raw_neff == "":
        raw_neff = meta.get("cluster_count")
        if raw_neff is not None and raw_neff != "":
            used_legacy_cluster_count = True

    n_eff = _parse_int(raw_neff)
    if n_eff is None:
        errors.append("Missing or non-integer `n_eff` (effective independent study cluster count).")
    elif n_eff < 0:
        errors.append(f"Invalid negative `n_eff: {n_eff}`.")
    elif status in ("supported", "contested") and n_eff < 1:
        errors.append(f"Claim with `status: {status}` requires `n_eff >= 1`, got `{n_eff}`.")

    # Gather study_cluster_id / study_cluster_ids / evidence[].study_cluster_id / legacy dataset_cluster
    explicit_cluster_field = None
    for key in ("study_cluster_ids", "study_cluster_id"):
        if key in meta and meta[key] not in ("", None, []):
            explicit_cluster_field = (key, meta[key])
            break

    legacy_dataset_cluster = meta.get("dataset_cluster")
    evidence_items = meta.get("evidence") or meta.get("sources") or []
    evidence_clusters: list[str] = []
    confirmatory_evidence_clusters: list[str] = []
    exploratory_seed_count = 0
    if isinstance(evidence_items, list):
        for item in evidence_items:
            if isinstance(item, dict):
                cid = str(item.get("study_cluster_id") or "").strip()
                role = str(item.get("role") or "unknown").strip().lower()
                is_exploratory = role in ("hypothesis-generating", "exploratory", "seed", "night-mode")
                if is_exploratory:
                    exploratory_seed_count += 1
                if cid:
                    evidence_clusters.append(cid)
                    if role in ("confirmatory", "test", "replication"):
                        confirmatory_evidence_clusters.append(cid)

    if explicit_cluster_field is None and not evidence_clusters and not legacy_dataset_cluster:
        errors.append("Missing required `study_cluster_id` (independent study cluster identifier).")

    # Compute unique independent cluster upper bound when explicit cluster IDs are declared
    declared_clusters: list[str] = []
    is_single_scalar_cluster = False
    if explicit_cluster_field is not None:
        _, cval = explicit_cluster_field
        if isinstance(cval, list):
            declared_clusters = [str(x).strip() for x in cval if str(x).strip()]
            if not declared_clusters:
                errors.append("`study_cluster_id` list is empty.")
        else:
            s_cval = str(cval).strip()
            if s_cval.lower() in PLACEHOLDER_VALUES:
                errors.append(f"Placeholder `study_cluster_id: {s_cval}` is not allowed.")
            else:
                declared_clusters = [s_cval]
                is_single_scalar_cluster = True
    elif evidence_clusters:
        declared_clusters = evidence_clusters
    elif isinstance(legacy_dataset_cluster, list):
        declared_clusters = [str(x).strip() for x in legacy_dataset_cluster if str(x).strip()]

    if evidence_items and n_eff and status in ("supported", "contested"):
        excluded = {str(i.get("study_cluster_id")).strip().lower() for i in evidence_items
                    if isinstance(i, dict) and str(i.get("role") or "unknown").strip().lower()
                    not in ("confirmatory", "test", "replication")}
        eligible = {x.lower() for x in confirmatory_evidence_clusters} - excluded
        if n_eff > len(eligible):
            errors.append("n_eff counts unknown, overlapping or exploratory evidence as confirmatory.")
    # Cross-station double-dipping guard: hypothesis-generating seeds cannot count toward confirmatory n_eff
    if exploratory_seed_count > 0 and status in ("supported", "contested") and n_eff is not None:
        if confirmatory_evidence_clusters:
            unique_conf = len({c.lower() for c in confirmatory_evidence_clusters})
            if n_eff > unique_conf:
                errors.append(
                    f"Cross-station double-dipping detected: `n_eff={n_eff}` counts `hypothesis-generating`/`exploratory` "
                    f"seed item(s) as confirmatory support (only {unique_conf} independent confirmatory cluster(s))."
                )
        elif evidence_items and len(evidence_items) == exploratory_seed_count and n_eff > 0:
            errors.append(
                "Cross-station double-dipping detected: all evidence items are `hypothesis-generating`/`exploratory`, "
                f"which cannot support confirmatory `n_eff={n_eff}`."
            )

    # Legacy dataset_cluster + cluster_count anti-laundering guard
    if explicit_cluster_field is None and not evidence_clusters and legacy_dataset_cluster:
        overlap_sens = str(meta.get("overlap_sensitivity") or "").strip().lower()
        if overlap_sens.startswith("high") and n_eff is not None and n_eff > 1:
            errors.append(
                f"Evidence laundering detected: legacy `dataset_cluster` (`{legacy_dataset_cluster}`) declares "
                f"`overlap_sensitivity: high` (same underlying archive/baseline) yet claims `cluster_count={n_eff}` > 1."
            )
        elif isinstance(legacy_dataset_cluster, str) and n_eff is not None and n_eff > 1:
            if strict_status:
                errors.append(
                    f"Unverified legacy cluster independence: scalar `dataset_cluster: {legacy_dataset_cluster}` "
                    f"with `cluster_count={n_eff}` > 1 must itemize distinct `study_cluster_id` entries under strict mode."
                )
            else:
                warnings.append(
                    f"Scalar legacy `dataset_cluster: {legacy_dataset_cluster}` paired with `cluster_count={n_eff}` > 1: "
                    "itemize distinct `study_cluster_id` list to prove dataset independence."
                )

    if declared_clusters and n_eff is not None:
        unique_clusters = len({c.lower() for c in declared_clusters})
        if n_eff > unique_clusters:
            errors.append(
                f"Evidence laundering detected: `n_eff={n_eff}` exceeds unique independent `study_cluster_id` "
                f"count ({unique_clusters} unique out of {len(declared_clusters)} declared: {declared_clusters})."
            )
        elif is_single_scalar_cluster and n_eff > 1:
            errors.append(
                f"Evidence laundering detected: single scalar `study_cluster_id` (`{declared_clusters[0]}`) "
                f"cannot support `n_eff={n_eff}` > 1 without listing distinct independent cluster IDs."
            )

    if evidence_clusters and n_eff is not None:
        unique_ev = len({c.lower() for c in evidence_clusters})
        if n_eff > unique_ev:
            errors.append(
                f"Evidence laundering detected: `n_eff={n_eff}` exceeds unique `study_cluster_id` count "
                f"in `evidence`/`sources` ({unique_ev} unique out of {len(evidence_clusters)} records)."
            )

    # A report may contain several studies, and reports may reuse one sample.
    work_ids = meta.get("work_id") or meta.get("work_ids")
    doc_count = _parse_int(meta.get("doc_count"))
    if isinstance(work_ids, list):
        distinct = len(set(str(w).strip() for w in work_ids))
        if doc_count is not None and doc_count != distinct:
            errors.append("doc_count disagrees with distinct work IDs")
        doc_count = distinct
    if doc_count is not None and doc_count < 0:
        errors.append("negative doc_count")
    if n_eff and not evidence_items:
        warnings.append("Cluster counts are declared only. Verify roles and shared samples before confirmation.")
    if used_legacy_cluster_count and explicit_cluster_field is None and not evidence_clusters:
        warnings.append(
            "Using legacy pilot keys (`dataset_cluster`/`cluster_count`); prefer canonical v4.0 "
            "`study_cluster_id` (list for n_eff > 1) and `n_eff`."
        )

    # 3. Counterexample search bound check
    ce_bound = str(
        meta.get("counterexample_search_bound")
        or meta.get("counter_search_scope")
        or ""
    ).strip()
    if not ce_bound or ce_bound.lower() in PLACEHOLDER_VALUES:
        errors.append(
            "Missing required `counterexample_search_bound` (must declare where/how counterexamples were searched)."
        )
    elif len(ce_bound) < 8:
        errors.append(
            f"`counterexample_search_bound` is too short/uninformative (`{ce_bound}`): state scope, corpus, or boundary."
        )

    # 4. Page & source anchor validity check
    stripped_body = re.sub(r"```[\s\S]*?```", "", body)
    anchor_haystack = str(meta.get("primary_anchor") or "") + "\n" + stripped_body

    for m_uri in OBSIDIAN_URI_RE.finditer(anchor_haystack):
        uri = m_uri.group(0)
        if "#page=" in uri:
            errors.append(f"Unencoded `#page=` in Obsidian URI `{uri}` -> use `%23page%3D`.")

    pdf_anchor_count = 0
    md_anchor_count = 0

    for m_wl in WIKILINK_RE.finditer(anchor_haystack):
        raw_rel = m_wl.group(1).strip()
        anchor = (m_wl.group(2) or "").strip()
        if raw_rel.lower().endswith(".pdf"):
            pdf_anchor_count += 1
            _validate_pdf_anchor(raw_rel, anchor, vault_root, cache, errors, warnings)
        else:
            md_anchor_count += 1
            if anchor and re.match(r"^page\s+\d+$", anchor, re.I):
                errors.append(
                    f"Invalid `.md` heading anchor `[[{raw_rel}#{anchor}]]`: link to `.pdf#page=K` instead."
                )

    for m_ml in MD_LINK_RE.finditer(anchor_haystack):
        raw_rel = m_ml.group(1).strip()
        anchor = (m_ml.group(2) or "").strip()
        if raw_rel.startswith(("http://", "https://", "file://")):
            continue
        if raw_rel.lower().endswith(".pdf"):
            pdf_anchor_count += 1
            _validate_pdf_anchor(raw_rel, anchor, vault_root, cache, errors, warnings)
        else:
            md_anchor_count += 1

    has_inline_locator = bool(INLINE_PAGE_LOCATOR_RE.search(anchor_haystack))
    if pdf_anchor_count == 0 and md_anchor_count == 0 and not has_inline_locator:
        errors.append(
            "Missing source/page anchor: provide `primary_anchor` or body locator (`#page=K`, `jats-sec:...`, `p. N`)."
        )

    # 5. Optional pre-outline confrontation gate (G4 fidelity: contested claims must reopen raw sources + log caveat)
    confronted_raw = str(meta.get("confronted") or "").strip().lower()
    is_confronted = confronted_raw == "true"
    confronted_note = str(meta.get("confronted_note") or "").strip()
    if require_confronted and status == "contested":
        if not is_confronted:
            errors.append(
                "Pre-outline gate failed: contested claim has not reopened dual raw sources (`confronted: true` required)."
            )
        elif not confronted_note or confronted_note.lower() in PLACEHOLDER_VALUES or len(confronted_note) < 6:
            errors.append(
                "Pre-outline gate failed: `confronted: true` requires a non-placeholder `confronted_note` recording the denominator/scale caveat."
            )

    return {
        "ok": len(errors) == 0,
        "file": str(claim_path),
        "claim_id": claim_id,
        "status": status,
        "n_eff": n_eff,
        "doc_count": doc_count,
        "confronted": is_confronted,
        "claim_sha256": hashlib.sha256(raw).hexdigest(),
        "checks": checks(interpretation="pending_review", flags=["locator_checks_only"]),
        "pdf_paths_checked": bool(vault_root is not None and pdf_anchor_count and not errors),
        "pdf_anchors": pdf_anchor_count,
        "md_anchors": md_anchor_count,
        "errors": errors,
        "warnings": warnings,
    }


def validate_base_file(base_path: Path, claims_dir: Path | None = None) -> dict[str, Any]:
    """Validate companion Obsidian `.base` index file for `claims/*.md`."""
    errors: list[str] = []
    warnings: list[str] = []
    if not base_path.exists():
        return {"ok": False, "file": str(base_path), "errors": [f"Base file not found: {base_path}"], "warnings": []}

    text = base_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    if not text.strip():
        errors.append("`.base` file is empty.")
    if not re.search(r"(?m)^views\s*:", text):
        errors.append("`.base` file missing top-level `views:` section.")
    if not re.search(r"(?m)^filters\s*:", text):
        warnings.append("`.base` file has no top-level `filters:` section.")
    if "status" not in text:
        errors.append("`.base` file does not reference `status` property/view.")

    m_folder = re.search(r'file\.inFolder\(\s*["\']([^"\']+)["\']\s*\)', text)
    if m_folder and claims_dir is not None:
        declared_folder = m_folder.group(1).replace("\\", "/").strip("/")
        actual_posix = claims_dir.resolve().as_posix().rstrip("/")
        if not actual_posix.endswith(declared_folder) and claims_dir.name != Path(declared_folder).name:
            errors.append(
                f"`.base` folder filter `file.inFolder(\"{declared_folder}\")` does not match claims dir `{claims_dir}`."
            )
        else:
            vault_anc = next((anc for anc in claims_dir.resolve().parents if (anc / ".obsidian").is_dir()), None)
            if vault_anc is not None:
                expected_rel = claims_dir.resolve().relative_to(vault_anc).as_posix()
                if declared_folder != expected_rel:
                    errors.append(
                        f"`.base` folder filter `file.inFolder(\"{declared_folder}\")` must use full vault-relative path `{expected_rel}` inside an Obsidian vault to prevent cross-project claim leakage."
                    )

    return {"ok": len(errors) == 0, "file": str(base_path), "errors": errors, "warnings": warnings}


def validate_claims_dir(
    claims_dir: Path,
    *,
    base_file: Path | None = None,
    vault_root: Path | None = None,
    strict_status: bool = False,
    require_confronted: bool = False,
) -> dict[str, Any]:
    """Validate all `*.md` claim packets in `claims_dir` plus optional companion `.base` file."""
    if not claims_dir.is_dir():
        return {
            "ok": False,
            "claims_dir": str(claims_dir),
            "checked_claims": 0,
            "failed_claims": 0,
            "results": [],
            "base": None,
            "errors": [f"Claims directory does not exist: {claims_dir}"],
        }

    md_files = sorted(p for p in claims_dir.glob("*.md") if not p.name.startswith("_"))
    page_cache: dict[str, int | None] = {}
    results: list[dict[str, Any]] = []
    top_errors: list[str] = []

    if not md_files:
        top_errors.append(f"No claim packet `.md` files found in `{claims_dir}`.")

    for md in md_files:
        results.append(
            validate_claim_file(
                md,
                vault_root=vault_root,
                strict_status=strict_status,
                require_confronted=require_confronted,
                page_cache=page_cache,
            )
        )

    resolved_base = base_file
    if resolved_base is None:
        for cand in (claims_dir.parent / "claims.base", claims_dir / "claims.base"):
            if cand.is_file():
                resolved_base = cand
                break

    base_res = validate_base_file(resolved_base, claims_dir=claims_dir) if resolved_base else None
    failed_claims = sum(1 for r in results if not r["ok"])
    base_ok = True if base_res is None else base_res["ok"]

    return {
        "ok": (len(top_errors) == 0) and (failed_claims == 0) and base_ok,
        "claims_dir": str(claims_dir),
        "checked_claims": len(results),
        "failed_claims": failed_claims,
        "results": results,
        "base": base_res,
        "errors": top_errors,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Deterministic v4.0 validator for `lj-synthesis` claim packets (`claims/*.md` + `claims.base`)."
    )
    ap.add_argument("target", type=Path, help="Path to `claims/` directory or a single claim `.md` file")
    ap.add_argument("--base", type=Path, default=None, help="Path to companion `claims.base` file")
    ap.add_argument("--vault-root", type=Path, default=None, help="Vault/workspace root for PDF page-bound checks")
    ap.add_argument(
        "--strict-status",
        action="store_true",
        help="Restrict `status` strictly to `supported | contested | underdetermined`",
    )
    ap.add_argument(
        "--require-confronted",
        action="store_true",
        help="Enforce pre-outline G4 gate: contested claims must declare `confronted: true` and `confronted_note`",
    )
    ap.add_argument("--json", action="store_true", help="Emit JSON report")
    args = ap.parse_args(argv)

    target = args.target.resolve()
    vroot = args.vault_root.resolve() if args.vault_root else None

    if target.is_file():
        res = validate_claim_file(
            target,
            vault_root=vroot,
            strict_status=args.strict_status,
            require_confronted=args.require_confronted,
        )
        if args.base:
            base_res = validate_base_file(args.base.resolve(), claims_dir=target.parent)
            res["base"] = base_res
            res["ok"] = res["ok"] and base_res["ok"]
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            if res["ok"]:
                print(f"[OK] {target} (status={res.get('status')}, n_eff={res.get('n_eff')})")
            else:
                print(f"[FAIL] {target}", file=sys.stderr)
                for e in res["errors"]:
                    print(f"  - {e}", file=sys.stderr)
                if res.get("base") and not res["base"]["ok"]:
                    for e in res["base"]["errors"]:
                        print(f"  - [base] {e}", file=sys.stderr)
        return 0 if res["ok"] else 1

    report = validate_claims_dir(
        target,
        base_file=args.base.resolve() if args.base else None,
        vault_root=vroot,
        strict_status=args.strict_status,
        require_confronted=args.require_confronted,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if report["ok"]:
            print(f"[OK] Verified {report['checked_claims']} claim packet(s) in {target}")
        else:
            print(f"[FAIL] {report['failed_claims']}/{report['checked_claims']} claim packet(s) failed in {target}", file=sys.stderr)
            for e in report["errors"]:
                print(f"  - {e}", file=sys.stderr)
            for r in report["results"]:
                if not r["ok"]:
                    print(f"  * {Path(r['file']).name}:", file=sys.stderr)
                    for e in r["errors"]:
                        print(f"      - {e}", file=sys.stderr)
            if report["base"] and not report["base"]["ok"]:
                print(f"  * {Path(report['base']['file']).name}:", file=sys.stderr)
                for e in report["base"]["errors"]:
                    print(f"      - {e}", file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
