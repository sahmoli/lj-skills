#!/usr/bin/env python3
"""Dual-registry & local full-text claim-support verifier (`lj-cite` v3.0, stdlib only).

Combines `_shared/resolve_citation.py` (Axis 1 existence + independent registry lineage +
Axis 1.5 retraction/preprint drift) with `_shared/search_local_corpus.py` (Axis 2 passage
locator lookup) so `existence != support` is enforced mechanically:
  - Never marks `Supported` unless a local anchored full text exists and yields a passage hit
    (which the researcher/agent still confirms for semantic direction & denominator!).
  - Supports `--confidential` (strips unpublished manuscript `claim` text before external API queries).
  - Emits `--out cite-report.json`, optional `--bibtex-out verified.bib`, and optional
    `--wanted-out unverified-wanted.md` for `lj-fetch`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from corpus_schema import clean_doi, slugify_paper  # noqa: E402
from resolve_citation import render_bibtex, resolve_one  # noqa: E402
from search_local_corpus import default_papers_dir, search_corpus  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify citation existence, retractions, local full-text locators, and BibTeX.")
    ap.add_argument("claims_json", type=Path, help="Input JSON from extract_citations.py or citation-refs.json")
    ap.add_argument("--corpus-dir", type=Path, default=Path(default_papers_dir()), help="Local anchored Markdown corpus")
    ap.add_argument("--out", required=True, type=Path, help="Output JSON verification ledger")
    ap.add_argument("--bibtex-out", default="", help="Optional clean verified.bib output path")
    ap.add_argument("--wanted-out", default="", help="Optional unverified-wanted.md output path for missing full texts")
    ap.add_argument("--cache", default="", help="Optional HTTP cache dir for resolve_citation")
    ap.add_argument("--from-cache-only", action="store_true", help="Offline cache-only mode")
    ap.add_argument("--confidential", action="store_true", help="Strip unpublished claim prose before external queries")
    ap.add_argument("--services", default="crossref,openalex,pubmed,arxiv")
    ap.add_argument("--mailto", default=os.environ.get("UNPAYWALL_EMAIL", ""))
    ap.add_argument("--min-interval", type=float, default=0.5)
    args = ap.parse_args(argv)

    refs = json.loads(args.claims_json.read_text(encoding="utf-8-sig"))
    if not isinstance(refs, list):
        ap.error("claims_json must be a JSON array")

    services = [s.strip() for s in args.services.split(",") if s.strip()]
    cache_dir = Path(args.cache) if args.cache else None
    last_req = [0.0]
    out_rows: list[dict[str, Any]] = []
    missing_fulltext: dict[str, dict[str, Any]] = {}

    for r in refs:
        query_ref = dict(r)
        if args.confidential:
            query_ref.pop("claim", None)
            if query_ref.get("doi") or query_ref.get("arxiv_id"):
                query_ref.pop("title", None)
        res = resolve_one(
            query_ref,
            services=services,
            mailto=args.mailto or None,
            cache_dir=cache_dir,
            cache_only=args.from_cache_only,
            min_interval=args.min_interval,
            last_request=last_req,
        )
        best = res.get("best_match") or {}
        integ = res.get("integrity") or {}
        resolved_doi = clean_doi(integ.get("published_doi") or best.get("doi") or r.get("doi"))
        claim_text = str(r.get("claim") or "")

        local_hits: list[dict[str, Any]] = []
        if args.corpus_dir.is_dir() and (resolved_doi or r.get("author")):
            slug_hint = str(r.get("author") or "").split()[0].lower() if r.get("author") else ""
            q = claim_text if claim_text else (best.get("title") or r.get("title") or resolved_doi)
            cand_hits = search_corpus(args.corpus_dir, q, limit=5, slug_filter=slug_hint)
            if resolved_doi:
                doi_hits = [h for h in cand_hits if clean_doi(h.get("doi")).lower() == resolved_doi.lower()]
                local_hits = doi_hits or cand_hits[:2]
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
        res["cited_as"] = r.get("cited_as") or ""
        res["support_status"] = support_ceiling
        res["local_passage_candidates"] = local_hits
        out_rows.append(res)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out_rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.bibtex_out:
        bp = Path(args.bibtex_out)
        bp.parent.mkdir(parents=True, exist_ok=True)
        bp.write_text(render_bibtex(out_rows), encoding="utf-8")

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
        wp.write_text("\n".join(lines), encoding="utf-8")

    print(
        f"Verified {len(out_rows)} claims -> {args.out} "
        f"(resolved={sum(1 for x in out_rows if x['verdict']=='resolved')}, "
        f"retracted={sum(1 for x in out_rows if x['integrity']['is_retracted'])}, "
        f"missing_fulltext={len(missing_fulltext)})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
