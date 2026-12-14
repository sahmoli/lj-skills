#!/usr/bin/env python3
"""Keep registry identity, retraction signals and local passage candidates separate.

Offline by default. Confidential mode also skips the registry cache and redacts
manuscript claims. A passage match never certifies the direction of support.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.policy import Denied, boundary, check_payload, public_json
from _lj.jsonio import loads
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from _lj.store import create_once, digest_or_missing, report_conflicts
from corpus_schema import clean_doi, slugify_paper  # noqa: E402
from resolve_citation import render_bibtex, resolve_one  # noqa: E402
from search_local_corpus import default_papers_dir, search_corpus  # noqa: E402


@boundary
@report_conflicts
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify citation existence, retractions, local full-text locators, and BibTeX.")
    ap.add_argument("claims_json", type=Path, help="Input JSON from extract_citations.py or citation-refs.json")
    ap.add_argument("--corpus-dir", type=Path, default=Path(default_papers_dir()), help="Local anchored Markdown corpus")
    ap.add_argument("--out", required=True, type=Path, help="Output JSON verification ledger")
    ap.add_argument("--bibtex-out", default="", help="Optional clean verified.bib output path")
    ap.add_argument("--wanted-out", default="", help="Optional unverified-wanted.md output path for missing full texts")
    ap.add_argument("--cache", default="", help="Optional HTTP cache dir for resolve_citation")
    ap.add_argument("--from-cache-only", action="store_true", help="Offline cache-only mode")
    ap.add_argument("--confidential", action="store_true", help="Never contact a registry. Only inspect local candidates; redact claims and citation labels.")
    ap.add_argument("--online", action="store_true", help="Allow registry lookups for explicitly authorized public material")
    ap.add_argument("--services", default="crossref,openalex,pubmed,arxiv")
    ap.add_argument("--mailto", default=os.environ.get("UNPAYWALL_EMAIL", ""))
    ap.add_argument("--min-interval", type=float, default=0.5)
    args = ap.parse_args(argv)

    if args.online and (args.confidential or args.from_cache_only):
        print("denied: offline and online scopes conflict", file=sys.stderr)
        return 13
    outputs = [args.out, *(Path(o) for o in (args.bibtex_out, args.wanted_out) if o)]
    resolved = {o.resolve() for o in outputs}
    if len(outputs) != len(resolved) or args.claims_json.resolve() in resolved:
        ap.error("output paths must be distinct from inputs and each other")
    if args.wanted_out and digest_or_missing(Path(args.wanted_out)) != "missing":
        print("CAS 409: choose a new wanted list or review a separate diff", file=sys.stderr)
        return 49
    raw = args.claims_json.read_bytes()
    try:
        refs = public_json(raw) if args.online else loads(raw)
    except ValueError:
        ap.error("invalid or ambiguous reference input")
    if not args.online:
        try:
            check_payload(refs)
        except Denied:
            # One restricted reference protects the entire batch, even when
            # the downstream caller omitted the original classification.
            args.confidential = True
    if not isinstance(refs, list):
        ap.error("claims_json must be a JSON array")

    if any(not isinstance(r, dict) for r in refs):
        ap.error("each reference must be an object")
    services = [s.strip() for s in args.services.split(",") if s.strip()]
    cache_dir = Path(args.cache) if args.cache else None
    last_req = [0.0]
    out_rows: list[dict[str, Any]] = []
    missing_fulltext: dict[str, dict[str, Any]] = {}

    for r in refs:
        if args.confidential:
            # Do not even construct a request URL or touch a shared HTTP cache.
            res = {"id": r.get("id"), "queries": [], "best_match": None,
                   "integrity": {"status": "unknown", "is_retracted": False}, "verdict": "offline-unresolved"}
        else:
            query_ref = {k: r[k] for k in ("id", "title", "doi", "arxiv_id", "year", "author") if k in r}
            res = resolve_one(
                query_ref, services=services, mailto=args.mailto or None, cache_dir=cache_dir,
                cache_only=not args.online, min_interval=args.min_interval, last_request=last_req,
            )
        best = res.get("best_match") or {}
        integ = res.get("integrity") or {}
        resolved_doi = clean_doi(r.get("doi") or best.get("doi"))
        if r.get("doi") and best and clean_doi(best.get("doi")).casefold() != resolved_doi.casefold():
            res["verdict"] = "identity-conflict"
        claim_text = str(r.get("claim") or "")

        local_hits: list[dict[str, Any]] = []
        if args.corpus_dir.is_dir() and (resolved_doi or r.get("author")):
            slug_hint = str(r.get("author") or "").split()[0].lower() if r.get("author") else ""
            q = claim_text if claim_text else (best.get("title") or r.get("title") or resolved_doi)
            cand_hits = search_corpus(args.corpus_dir, q, limit=5, slug_filter=slug_hint,
                                      isolated=args.confidential)
            if resolved_doi:
                doi_hits = [h for h in cand_hits if clean_doi(h.get("doi")).lower() == resolved_doi.lower()]
                local_hits = doi_hits
            else:
                local_hits = cand_hits[:2]

        if res["verdict"] != "resolved":
            support_ceiling = "Unresolved_Identity"
        elif integ.get("is_retracted"):
            support_ceiling = "Retracted_Do_Not_Cite_Positively"
        elif local_hits:
            support_ceiling = "Candidate_Passage_Found_Verify_Direction_And_Denominator"
        else:
            support_ceiling = "Unverified_No_Fulltext"
            au_list = best.get("authors") or ([r["author"]] if r.get("author") else [])
            slug = slugify_paper(best.get("year") or r.get("year"), au_list[0] if au_list else "anon", best.get("title") or r.get("title") or resolved_doi)
            dedup_k = resolved_doi.lower() or slug
            if dedup_k not in missing_fulltext:
                missing_fulltext[dedup_k] = {
                    "slug": slug,
                    "doi": resolved_doi,
                    "title": best.get("title") or r.get("title") or slug,
                    "authors_year": f"{au_list[0] if au_list else ''} {best.get('year') or r.get('year') or ''}".strip(),
                    "venue": best.get("venue") or "",
                    "claim": "" if args.confidential else claim_text[:180],
                }

        res["claim"] = "[REDACTED: --confidential]" if args.confidential else claim_text
        res["cited_as"] = "" if args.confidential else r.get("cited_as") or ""
        res["support_status"] = support_ceiling
        res["local_passage_candidates"] = local_hits
        out_rows.append(res)

    create_once(args.out, json.dumps(out_rows, ensure_ascii=False, indent=2) + "\n")

    if args.bibtex_out:
        bp = Path(args.bibtex_out)
        bp.parent.mkdir(parents=True, exist_ok=True)
        create_once(bp, render_bibtex(out_rows))

    if args.wanted_out and missing_fulltext:
        wp = Path(args.wanted_out)
        wp.parent.mkdir(parents=True, exist_ok=True)
        today = dt.date.today().isoformat()
        lines = [
            "---",
            f"updated: {today}",
            "role: wanted-papers",
            "privacy: private",
            "---",
            "",
            f"# 核引待补全文清单（{today} · 存在 ≠ 支撑）",
            "",
        ]
        for w in missing_fulltext.values():
            dlink = f"https://doi.org/{w['doi']}" if w["doi"] else "(无 DOI)"
            lines.append(f"- [ ] **`{w['slug']}.pdf`** — {w['authors_year']} · *{w['title']}* ({w['venue']})")
            lines.append(f"  - DOI / 出版社直链：{dlink}")
            if w["claim"]:
                lines.append(f"  - 用途：核验正文引述支撑性 — {w['claim']}")
        lines.append("")
        create_once(wp, "\n".join(lines))

    print(
        f"Checked {len(out_rows)} claims -> {args.out} "
        f"(resolved={sum(1 for x in out_rows if x['verdict']=='resolved')}, "
        f"retracted={sum(1 for x in out_rows if x['integrity']['is_retracted'])}, "
        f"missing_fulltext={len(missing_fulltext)})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
