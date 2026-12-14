#!/usr/bin/env python3
"""Extract in-text citations and attached claim sentences from Markdown or LaTeX (`lj-cite` v3.0)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

PANDOC_RE = re.compile(r"\[([^\[\]]*@[A-Za-z0-9_.:-]+[^\[\]]*)\]")
LATEX_RE = re.compile(r"\\cite[a-zA-Z]*\*?\{([^}]+)\}")
PAREN_AY_RE = re.compile(
    r"\(([^()]{3,120}?\b(?:18|19|20)\d{2}[a-z]?(?:\s*;\s*[^()]{3,120}?\b(?:18|19|20)\d{2}[a-z]?)*)\)"
)
NARR_AY_RE = re.compile(r"\b([A-Z][A-Za-z'’-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z'’-]+))?)\s+\(((?:18|19|20)\d{2}[a-z]?)\)")
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\])>\"',;]+")


def split_sentences(text: str) -> list[str]:
    clean = re.sub(r"```[\s\S]*?```", " ", text)
    paras = [p.strip() for p in re.split(r"\n\s*\n", clean) if p.strip() and not p.lstrip().startswith("#")]
    sents: list[str] = []
    for p in paras:
        flat = re.sub(r"\s+", " ", p)
        parts = re.split(r"(?<=[.!?。！？])\s+(?=[A-Z\u4e00-\u9fff(\[])", flat)
        sents.extend(s.strip() for s in parts if s.strip())
    return sents


def parse_reference_section(text: str) -> dict[str, dict[str, Any]]:
    """Build a lookup map from `(author_lower, year)` or `@key` to full reference lines."""
    ref_map: dict[str, dict[str, Any]] = {}
    m = re.search(r"^#{1,3}\s+(?:References|Bibliography|Literature Cited|参考文献)\b([\s\S]*)$", text, re.I | re.M)
    if not m:
        return ref_map
    for line in m.group(1).splitlines():
        ln = re.sub(r"^[-*•\d.\[\]]+\s*", "", line.strip())
        if len(ln) < 15:
            continue
        dm = DOI_RE.search(ln)
        doi = dm.group(0).rstrip(".") if dm else None
        ym = re.search(r"\b((?:18|19|20)\d{2})[a-z]?\b", ln)
        yr = ym.group(1) if ym else None
        au = re.split(r"[,(\s]", ln, maxsplit=1)[0].lower().strip(".,")
        if au and yr:
            ref_map[f"{au}:{yr}"] = {"raw_ref": ln, "doi": doi, "author": au, "year": yr, "title": ln}
    return ref_map


def extract_claims(text: str) -> list[dict[str, Any]]:
    ref_map = parse_reference_section(text)
    body = re.split(r"^#{1,3}\s+(?:References|Bibliography|Literature Cited|参考文献)\b", text, maxsplit=1, flags=re.I | re.M)[0]
    records: list[dict[str, Any]] = []
    cid = 0

    for sent in split_sentences(body):
        cites: list[tuple[str, str, str]] = []  # (cited_as, author, year)
        for m in PAREN_AY_RE.finditer(sent):
            for chunk in m.group(1).split(";"):
                ym = re.search(r"\b((?:18|19|20)\d{2})[a-z]?\b", chunk)
                if ym:
                    yr = ym.group(1)
                    au_part = chunk[: ym.start()].strip(" ,e.g.cf.see")
                    au_fam = re.split(r"\s+et\s+al\.?|\s+and\s+|&|,", au_part)[0].strip()
                    if au_fam and re.match(r"^[A-Z]", au_fam):
                        cites.append((chunk.strip(), au_fam, yr))
        for m in NARR_AY_RE.finditer(sent):
            au_fam = re.split(r"\s+et\s+al\.?|\s+and\s+", m.group(1))[0].strip()
            cites.append((f"{m.group(1)} ({m.group(2)})", au_fam, m.group(2)[:4]))
        for m in PANDOC_RE.finditer(sent):
            for k in re.findall(r"@([A-Za-z0-9_.:-]+)", m.group(1)):
                ym = re.search(r"((?:18|19|20)\d{2})", k)
                cites.append((f"@{k}", re.sub(r"\d+.*$", "", k), ym.group(1) if ym else ""))
        for m in LATEX_RE.finditer(sent):
            for k in m.group(1).split(","):
                ks = k.strip()
                ym = re.search(r"((?:18|19|20)\d{2})", ks)
                cites.append((f"\\cite{{{ks}}}", re.sub(r"\d+.*$", "", ks), ym.group(1) if ym else ""))

        seen_in_sent: set[str] = set()
        for cited_as, au, yr in cites:
            dedup_k = f"{au.lower()}:{yr}:{cited_as}"
            if dedup_k in seen_in_sent:
                continue
            seen_in_sent.add(dedup_k)
            cid += 1
            matched_bib = ref_map.get(f"{au.lower()}:{yr}") or {}
            inline_doi = DOI_RE.search(sent)
            records.append({
                "id": f"C{cid}",
                "claim": sent,
                "cited_as": cited_as,
                "author": au,
                "year": yr,
                "doi": matched_bib.get("doi") or (inline_doi.group(0) if inline_doi else None),
                "title": matched_bib.get("title") or "",
            })
    return records


sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.store import create_once, report_conflicts
from _lj.policy import Denied, check_agent_source


@report_conflicts
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Extract in-text citations & attached claims from Markdown/LaTeX.")
    ap.add_argument("manuscript", type=Path, help="Input Markdown or LaTeX draft")
    ap.add_argument("--out", required=True, type=Path, help="Output JSON array for verify_claims.py / resolve_citation.py")
    ap.add_argument("--confidential", action="store_true", help="Mark every derived reference local-only")
    args = ap.parse_args(argv)

    text = args.manuscript.read_text(encoding="utf-8-sig")
    restricted = args.confidential
    try:
        check_agent_source(text)
    except Denied:
        restricted = True
    recs = extract_claims(text)
    if restricted:
        for row in recs:
            row["local_only"] = True
    args.out.parent.mkdir(parents=True, exist_ok=True)
    create_once(args.out, json.dumps(recs, ensure_ascii=False, indent=2) + "\n")
    print(f"Extracted {len(recs)} citation-claim pairs -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
