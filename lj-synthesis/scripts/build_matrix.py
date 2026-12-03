#!/usr/bin/env python3
"""Ai2 ScholarQA-style deduplicated Evidence Matrix builder (`lj-synthesis` v3.0, stdlib only).

Consumes one or more `rcs.jsonl` files produced by `lj-read/scripts/extract_rcs.py`,
collapses duplicate preprint + published VoR clusters via `work_cluster_id` so syntheses
never double-count studies, and emits both a structured JSON matrix and a Markdown table
with exact PDF page (`#page=K`) or JATS section (`jats-sec:...`) anchors.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from corpus_schema import compute_work_cluster_id, utc_now_iso  # noqa: E402
from workbench import VALID_PROFILES, detect_workbench, format_pdf_locator  # noqa: E402


def build_matrix(rcs_paths: list[Path], min_score: int = 3, workbench_profile: str = "plain") -> dict[str, Any]:
    clusters: dict[str, dict[str, Any]] = {}
    raw_count = 0

    for p in rcs_paths:
        for line in p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            raw_count += 1
            if int(row.get("relevance_score", 0)) < min_score:
                continue
            cid = row.get("work_cluster_id") or compute_work_cluster_id(row)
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
            if len(entry["evidence_passages"]) < 3:
                entry["evidence_passages"].append({
                    "locator": loc,
                    "score": row.get("relevance_score"),
                    "excerpt": row.get("verbatim_excerpt") or "",
                })

    studies = sorted(clusters.values(), key=lambda x: x["max_score"], reverse=True)
    return {
        "schema_version": "lj-evidence-matrix/v3",
        "generated_at": utc_now_iso(),
        "raw_rcs_cards_read": raw_count,
        "unique_work_clusters": len(studies),
        "studies": studies,
    }


def render_markdown(matrix: dict[str, Any]) -> str:
    lines = [
        "# Deduplicated Empirical Evidence Matrix (`lj-synthesis`)",
        "",
        f"- **Generated**: `{matrix['generated_at']}`",
        f"- **Unique studies (`work_cluster_id` deduplicated)**: `{matrix['unique_work_clusters']}` (from `{matrix['raw_rcs_cards_read']}` RCS cards)",
        "",
        "| Study & Venue | Score | Sample / Quant Cues | Anchored Primary Evidence Excerpt | Exact Locator(s) |",
        "| :--- | ---: | :--- | :--- | :--- |",
    ]
    for s in matrix["studies"]:
        title = s["title"].replace("|", "\\|")
        venue = s["venue"].replace("|", "\\|")
        study_col = f"**{s['authors_year'] or s['slug']}** · *{title}*"
        if s["venue"]:
            study_col += f" ({venue})"
        quant_col = ", ".join(f"`{q}`" for q in s["quantitative_cues"][:4]) or "`⚠待核 (inspect PDF)`"
        top_ex = (s["evidence_passages"][0]["excerpt"] if s["evidence_passages"] else "").replace("|", "\\|")
        loc_col = ", ".join(s["locators"][:4]) or "`unanchored`"
        lines.append(f"| {study_col} | {s['max_score']} | {quant_col} | {top_ex[:260]} | {loc_col} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build deduplicated ScholarQA-style Evidence Matrix from rcs.jsonl files.")
    ap.add_argument("rcs", nargs="+", type=Path, help="Input rcs.jsonl file(s) from lj-read/scripts/extract_rcs.py")
    ap.add_argument("--min-score", type=int, default=3, help="Minimum RCS score (0-10) to include (default: 3)")
    ap.add_argument("--json-out", type=Path, help="Optional JSON matrix output path")
    ap.add_argument("--md-out", type=Path, help="Optional Markdown table output path")
    ap.add_argument("--workbench", choices=VALID_PROFILES, default="auto", help="Workbench profile (auto|plain|obsidian-hub)")
    ap.add_argument("--hub-root", type=Path, default=None, help="Explicit Hub/Obsidian vault root")
    args = ap.parse_args(argv)

    wb = detect_workbench(args.md_out or args.rcs[0], profile=args.workbench, hub_root=args.hub_root)
    matrix = build_matrix(args.rcs, min_score=args.min_score, workbench_profile=wb["profile"])
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(matrix, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = render_markdown(matrix)
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")
        print(f"Wrote evidence matrix ({matrix['unique_work_clusters']} unique studies) -> {args.md_out}")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
