#!/usr/bin/env python3
"""Validate inspectable honesty fields in an unranked lj-question Night-Mode Explore pool.

Supports both modern v4.0 Night-Mode Explore ledgers and legacy `lj-roam` records.
"""
from __future__ import annotations

import pathlib
import re
import sys

PREMATURE_RANK_RE = re.compile(
    r"(?:^|\n)\s*(?:Rank\s*#?\s*1|排名第\s*1|综合得分\s*[:：]\s*\d|Total\s+Score\s*[:：]\s*\d)",
    re.I,
)


def validate_pool_text(text: str) -> list[str]:
    errors: list[str] = []
    if not re.search(r"【候选种子池】|##\s*(?:Candidate\s+Pool|Night[- ]Mode\s+Pool|候选问题池|候选种子池|暗夜探索账本)", text, re.I):
        errors.append("missing pool heading (【候选种子池】 or ## Candidate Pool / Night-Mode Pool)")

    if PREMATURE_RANK_RE.search(text):
        errors.append("Night-Mode pool must stay unranked: premature numeric score or ranking detected")

    records = re.split(r"(?m)(?=^[ONCA]\d+\.)", text)[1:]
    if not records:
        errors.append("pool needs at least one numbered candidate (e.g. C1. / O1. / N1. / A1.)")

    seen_ids: set[str] = set()
    for record in records:
        rid_m = re.match(r"^([ONCA]\d+)\.", record)
        if rid_m:
            rid = rid_m.group(1)
            if rid in seen_ids:
                errors.append(f"duplicate candidate ID: {rid}")
            seen_ids.add(rid)
        has_legacy = all(tok in record for tok in ("Move:", "来源:", "共享结构:", "接地状态:", "新颖性: ⚠待核"))
        has_modern = (
            re.search(r"来源:|Source:", record, re.I)
            and re.search(r"共享结构:|Structure:|Relation:|异常:|Anomaly:", record, re.I)
            and re.search(r"接地状态:|Grounding:", record, re.I)
            and re.search(r"⚠待核|unverified|provisional", record, re.I)
        )
        if not (has_legacy or has_modern):
            errors.append(
                f"candidate record missing source/structure-or-anomaly/grounding/unverified-novelty markers: {record[:45].strip()}"
            )

    if re.search(r"<[^>]+>|\b(?:TODO|TBD)\b", text, re.I):
        errors.append("template placeholder remains")
    return errors


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        print("usage: validate_pool.py POOL.md", file=sys.stderr)
        return 2
    text = pathlib.Path(args[0]).read_text(encoding="utf-8")
    errors = validate_pool_text(text)
    if errors:
        print("FAIL\n- " + "\n- ".join(errors))
        return 1
    print("PASS: Night-Mode pool has required unranked honesty fields (idea quality unverified)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
