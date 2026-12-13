#!/usr/bin/env python3
"""Unified Mechanical Contract Validator for Opt-In Reading Companions & Book Maps (`lj-read` v5.0).

Supports:
  - `lj-read v5.0` companions with 2D epistemic matrix (`inspected`/`missing_si_or_code` x
    `verified`/`conditional`/`underdetermined`/`contradicted`/`abstain`) and Obsidian native
    `> [!abstract]-` or `<details>` soft-folds
  - Backwards-compatible v2–v4 paper companions (`genre: paper`) & legacy `lj-paper`
  - Whole-book `x -> f -> f(x)` companions paired with `--coverage <coverage.md>`.
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parents[1] / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from note_hygiene import run_anchor_check  # noqa: E402

PAPER_REQUIRED_FIELDS = ("paper", "authors", "venue", "source", "created")
LEGACY_MODE_TOKENS = {
    "complete": ["【证据链】", "【解释模型】", "【批判性评估】", "confirmed", "inferred", "falsifier"],
    "parked": ["【PARKED】"],
    "halted": ["【HALTED】", "【概念缺口】"],
}
PORTABLE_MODE_PATTERNS = {
    "complete": [
        r"【证据链】|##\s*(?:Evidence|证据链)|###\s*【证据链】",
        r"【解释模型】|##\s*(?:Model|Mechanism|解释模型|核心论断)|###\s*【解释模型】",
        r"【批判性评估】|##\s*(?:Appraisal|Critique|批判性评估|边界与局限)|###\s*【批判性评估】",
        r"falsifier|weakening observation|证伪|削弱条件|underdetermined",
    ],
    "parked": [r"【PARKED】|\bPARKED\b|reading_gear:\s*Triage"],
    "halted": [r"【HALTED】|\bHALTED\b", r"【概念缺口】|missing|缺口|partial|unocred|truncation"],
}
EVIDENCE_STATUS_TOKENS = (
    "grounded",
    "speculative",
    "confirmed",
    "⚠待核",
    "verified",
    "conditional",
    "underdetermined",
    "contradicted",
    "abstain",
)
PLACEHOLDER_PAPER = re.compile(
    r"<(?!/?(?:details|summary|div|span|code|br|sup|sub|svg|rect|text|g|path|title|desc)\b|!--)[A-Za-z][^>]*>|\b(?:TODO|TBD)\b",
    re.I,
)

BOOK_CORE_SECTIONS = ["# x：", "# f：", "# f(x)：", "# 迁移与边界", "# 资料校准"]
BOOK_DELTA_RE = re.compile(r"(?m)^#\s*(?:读者增量|Reader\s+Delta|[^\n]{1,20}的\s*delta)\s*[：:]?")
BOOK_ZONES = ["Introduction/front matter", "Early setup", "Middle mechanism", "Late findings", "Ending/boundaries"]
PLACEHOLDER_BOOK = re.compile(
    r"<(?!/?(?:details|summary|div|span|code|br|sup|sub|a|table|thead|tbody|tr|th|td)\b|!--)[A-Za-z][^>]*>|\b(?:TODO|TBD)\b",
    re.I,
)


def validate_book_companion(note_path: pathlib.Path, coverage_path: pathlib.Path) -> int:
    note = note_path.read_text(encoding="utf-8")
    coverage = coverage_path.read_text(encoding="utf-8")
    errors: list[str] = []

    if "type: reading-companion" not in note:
        errors.append("missing frontmatter token: type: reading-companion")
    if not re.search(r"(?m)^genre:\s*(?:book|拆书\s*\(lj-read\)|拆书\s*\(lj-book\))\s*$", note):
        errors.append("missing frontmatter token: genre (expected book / 拆书 (lj-read))")
    for field in ("book:", "author:", "source:", "created:"):
        if field not in note:
            errors.append(f"missing frontmatter token: {field}")

    for label in ("- **x**：", "- **f**：", "- **f(x)**："):
        if len(re.findall(re.escape(label), note)) != 1:
            errors.append(f"expected exactly one {label}")
    for section in BOOK_CORE_SECTIONS:
        if section not in note:
            errors.append(f"missing section: {section}")
    if not BOOK_DELTA_RE.search(note):
        errors.append("missing delta section (# 读者增量： / # Reader Delta:)")

    for zone in BOOK_ZONES:
        if zone not in coverage:
            errors.append(f"coverage missing zone: {zone}")
    if len(re.findall(r"(?m)^\| C\d+ \|", coverage)) < 1:
        errors.append("coverage needs at least one candidate component")
    status = re.search(r"(?m)^status:\s*(complete|partial|hypothesis)\s*$", note)
    if not status:
        errors.append("note status must be complete, partial, or hypothesis")
    material = re.search(r"(?mi)^- Material status:\s*(full text|substantial excerpts|thin/partial)\s*$", coverage)
    if not material:
        errors.append("coverage verdict lacks a valid Material status")
    if "## Coverage verdict" not in coverage:
        errors.append("coverage missing ## Coverage verdict")
    if status and status.group(1) == "complete" and (not material or material.group(1).lower() != "full text"):
        errors.append("status complete requires coverage Material status: full text")
    for source_name, text in (("note", note), ("coverage", coverage)):
        if PLACEHOLDER_BOOK.search(text) or "| | |" in text:
            errors.append(f"{source_name} contains template placeholders")
    for line_no, line in enumerate(note.splitlines(), 1):
        if len(line) > 100 and re.match(r"^[ |+\-<>v^]+$", line):
            errors.append(f"ASCII line {line_no} exceeds 100 characters")
    if errors:
        print("FAIL\n- " + "\n- ".join(errors))
        return 1
    print("PASS: mechanical book contract OK (reading quality unverified)")
    return 0


def validate_paper_companion(path: pathlib.Path) -> int:
    text = path.read_text(encoding="utf-8")
    errors: list[str] = []

    if "type: reading-companion" not in text:
        errors.append("missing token: type: reading-companion")
    if not re.search(
        r"(?m)^genre:\s*(?:paper|book|archive|transcript|精读\s*\(lj-read\)|精读\s*\(lj-paper\))\s*$",
        text,
    ):
        errors.append("missing or invalid genre")

    is_legacy = "genre: 精读 (lj-paper)" in text
    if is_legacy:
        for tok in ("lane: raw/reading", "status: read-only-input", "【速读卡】", "【→ 下游】"):
            if tok not in text:
                errors.append(f"missing token: {tok}")

    mode_match = re.search(r"(?m)^reading_status:\s*(complete|parked|halted)\s*$", text)
    if not mode_match:
        errors.append("reading_status must be complete, parked, or halted")
        mode = None
    else:
        mode = mode_match.group(1)
        if is_legacy:
            errors.extend(f"missing {mode} token: {tok}" for tok in LEGACY_MODE_TOKENS[mode] if tok not in text)
        else:
            for pat in PORTABLE_MODE_PATTERNS[mode]:
                if not re.search(pat, text, re.I):
                    errors.append(f"missing {mode} pattern: {pat}")

    for field in PAPER_REQUIRED_FIELDS:
        if not re.search(rf"(?m)^{field}:\s*\S.+$", text):
            errors.append(f"frontmatter field is empty: {field}")

    if mode == "complete" and not any(tok in text for tok in EVIDENCE_STATUS_TOKENS):
        errors.append("complete companion lacks evidence-status language")
    if PLACEHOLDER_PAPER.search(text):
        errors.append("template placeholder remains")
    resolved_parts = tuple(p.lower() for p in path.resolve().parts)
    for idx in range(len(resolved_parts) - 1):
        if resolved_parts[idx : idx + 2] in (("20_wiki", "notes"), ("wiki", "sources")):
            errors.append("reading companion must not be written directly into durable Wiki notes")
            break

    hygiene = run_anchor_check(path)
    errors.extend(f"line {item['line']}: missing source locator" for item in hygiene["warnings"])
    if errors:
        print("FAIL\n- " + "\n- ".join(errors))
        return 1
    print(f"PASS: mechanical companion contract OK for reading_status={mode} (reading quality unverified)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate opt-in lj-read companion or book coverage contract.")
    ap.add_argument("target", type=pathlib.Path, help="Companion Markdown path")
    ap.add_argument("--coverage", type=pathlib.Path, default=None, help="Whole-book coverage-map Markdown path")
    args = ap.parse_args(argv)
    if args.coverage is not None:
        return validate_book_companion(args.target, args.coverage)
    return validate_paper_companion(args.target)


if __name__ == "__main__":
    raise SystemExit(main())
