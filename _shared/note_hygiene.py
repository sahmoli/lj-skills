#!/usr/bin/env python3
"""Deterministic, zero-LLM Note Provenance, Ledger & Clean-Room Hygiene Helper (`lj-skills` v3.1, stdlib only).

Shared lightweight guard invoked on-demand by `lj-read`, `lj-concept`, and `lj-sync` on
explicitly named files (NEVER unbounded whole-vault sweeps, NEVER blocking raw capture):
  1. `anchor-check`    : Post-hoc check for unanchored source citations / paraphrases.
  2. `ledger-lint`     : Validates the 6 Leopold/Faraday quantitative ledger metadata fields
                         (`date_precision`, `site_or_frame`, `observer`, `unit`, `denominator`, `effort`)
                         and flags ambiguous blank/`-` cells vs explicit `0` (non-detection) / `NA` (no visit).
  3. `supersede`       : Dry-run-by-default immutable-ID redirect (`status: superseded`,
                         `superseded_by: [[new]]`) with cycle detection and SHA-256 CAS (`exit 49`).
  4. `cleanroom-guard` : Enforces `10_raw/` immutability and `20_wiki/` human clean-room lock
                         (AI writes permitted ONLY inside `## AI 苏格拉底追问` or `## [AI-Draft]`
                         with byte-for-byte preservation of `## 我的判断 (My Take)` + SHA-256 CAS).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

EXIT_FORBIDDEN = 43
EXIT_CONFLICT = 49

ALLOWED_AI_SECTIONS = ("AI 苏格拉底追问", "[AI-Draft]")

LOCK_SECTION_PATTERNS = (
    r"(## 我的判断 \(My Take\)\n[\s\S]*?)(?=\n## |\n---\n|\Z)",
    r"(## 我的直觉、困惑与主线草稿 \(Juan Lock\)\n[\s\S]*?)(?=\n## |\n---\n|\Z)",
    r"(## My Take\n[\s\S]*?)(?=\n## |\n---\n|\Z)",
)

SOURCE_MENTION_RE = re.compile(
    r"(?:10_raw/|\.pdf\b|10\.\d{4,9}/\S+|\([A-Z][A-Za-z\-]+(?:\s+(?:&|and|et al\.?)\s+[A-Z][A-Za-z\-]+)?,?\s*(?:1[6-9]\d{2}|20\d{2})\)"
    r"|[A-Z][A-Za-z\-]+(?:\s+et al\.?)?\s*\((?:1[6-9]\d{2}|20\d{2})\))",
)

ANCHOR_LOCATOR_RE = re.compile(
    r"(?:#page=\d+|pdf-p\d{4}|<!--\s*pdf-p\d+|<!--\s*audio-t|<!--\s*jats-sec:|"
    r"\bp\.?\s*\d+|\bpp\.?\s*\d+|\bP\d+\b|¶\s*\d+|\bSec\.?\s*[\dIVX]+|§\s*[\dIVX]+|"
    r"\b\d{1,2}:\d{2}(?::\d{2})?\b|\bZK_[12]_\w+|\bPT/\d+/\d+|\bMS_\d+|Kasten\s*\d+|web-section-\d+|line\s*\d+|第\s*\d+\s*[页段条])",
    re.IGNORECASE,
)

LEDGER_REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "date_precision": ("date_precision", "date", "日期精度", "日期"),
    "site_or_frame": ("site_or_frame", "site", "location", "sampling_frame", "地点", "采样框"),
    "observer": ("observer", "recorder", "记录者", "观测者"),
    "unit": ("unit", "units", "单位"),
    "denominator": ("denominator", "n", "sample_size", "total", "分母", "样本量"),
    "effort": ("effort", "observation_effort", "cadence", "hours", "days_in_field", "努力量", "观测努力"),
}

AMBIGUOUS_MISSING_TOKENS = {"", "-", "--", "—", "none", "null", "n/a", "?", "tbd"}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".note_hygiene_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def parse_frontmatter(text: str) -> tuple[dict[str, str], str, str]:
    """Return (meta_dict, raw_fm_block_without_delims, body)."""
    norm = text.replace("\r\n", "\n")
    m = re.match(r"^---\n([\s\S]*?)\n---\n?", norm)
    if not m:
        return {}, "", norm
    raw_fm = m.group(1)
    body = norm[m.end() :]
    meta: dict[str, str] = {}
    for line in raw_fm.splitlines():
        if ":" in line and not line.lstrip().startswith("#") and not line.startswith(" "):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, raw_fm, body


def update_frontmatter_fields(text: str, updates: dict[str, str]) -> str:
    norm = text.replace("\r\n", "\n")
    _, raw_fm, body = parse_frontmatter(norm)
    lines = raw_fm.splitlines() if raw_fm else []
    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        if ":" in line and not line.lstrip().startswith("#") and not line.startswith(" "):
            k = line.split(":", 1)[0].strip()
            if k in updates:
                new_lines.append(f"{k}: {updates[k]}")
                seen.add(k)
                continue
        new_lines.append(line)
    for k, v in updates.items():
        if k not in seen:
            new_lines.append(f"{k}: {v}")
    return "---\n" + "\n".join(new_lines) + "\n---\n" + body.lstrip("\n")


def append_changelog(text: str, entry: str) -> str:
    norm = text.replace("\r\n", "\n").rstrip() + "\n"
    if re.search(r"(?m)^## Changelog\s*$", norm):
        return norm + f"- {entry}\n"
    return norm + f"\n## Changelog\n- {entry}\n"


def is_under_dir(path: Path, vault_root: Path | None, subdir: str) -> bool:
    resolved = path.expanduser().resolve()
    if vault_root is not None:
        base = (vault_root.expanduser().resolve() / subdir).resolve()
        try:
            resolved.relative_to(base)
            return True
        except ValueError:
            return False
    parts = [p.lower() for p in resolved.parts]
    return subdir.lower() in parts


def extract_locks(text: str) -> dict[str, str]:
    norm = text.replace("\r\n", "\n")
    out: dict[str, str] = {}
    for pat in LOCK_SECTION_PATTERNS:
        m = re.search(pat, norm)
        if m:
            out[pat] = m.group(1).strip()
    return out


# ---------------------------------------------------------------------------
# 1. anchor-check
# ---------------------------------------------------------------------------
def run_anchor_check(target: Path) -> dict[str, Any]:
    text = target.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    _, _, body = parse_frontmatter(text)
    findings: list[dict[str, Any]] = []
    checked_lines = 0
    in_code = False

    # Compute starting line offset of body
    body_start_line = len(text.splitlines()) - len(body.splitlines()) + 1
    for idx, line in enumerate(body.splitlines(), start=body_start_line):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not stripped or stripped.startswith("#") or stripped.startswith("<!--"):
            continue
        if SOURCE_MENTION_RE.search(stripped):
            checked_lines += 1
            if not ANCHOR_LOCATOR_RE.search(stripped):
                findings.append({
                    "line": idx,
                    "issue": "unanchored_source_reference",
                    "excerpt": stripped[:180],
                })

    return {
        "ok": len(findings) == 0,
        "command": "anchor-check",
        "target": str(target),
        "checked_source_lines": checked_lines,
        "unanchored_count": len(findings),
        "warnings": findings,
    }


# ---------------------------------------------------------------------------
# 2. ledger-lint
# ---------------------------------------------------------------------------
def _extract_md_tables(body: str) -> list[tuple[list[str], list[list[str]]]]:
    tables: list[tuple[list[str], list[list[str]]]] = []
    lines = body.splitlines()
    i = 0
    while i < len(lines) - 1:
        if "|" in lines[i] and re.match(r"^\s*\|?[\s:\-|]+\|[\s:\-|]*$", lines[i + 1]):
            headers = [c.strip() for c in lines[i].strip().strip("|").split("|")]
            rows: list[list[str]] = []
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            tables.append((headers, rows))
        else:
            i += 1
    return tables


def run_ledger_lint(target: Path) -> dict[str, Any]:
    missing_fields: list[str] = []
    ambiguous_cells: list[dict[str, Any]] = []
    present_keys: set[str] = set()

    if target.suffix.lower() == ".csv":
        with target.open("r", encoding="utf-8-sig", newline="") as f:
            reader = list(csv.reader(f))
        headers = [h.strip().lower() for h in (reader[0] if reader else [])]
        present_keys.update(headers)
        for r_idx, row in enumerate(reader[1:], start=2):
            for c_idx, cell in enumerate(row):
                if cell.strip().lower() in AMBIGUOUS_MISSING_TOKENS:
                    col = headers[c_idx] if c_idx < len(headers) else f"col_{c_idx + 1}"
                    ambiguous_cells.append({"row": r_idx, "column": col, "value": cell})
    else:
        text = target.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        meta, _, body = parse_frontmatter(text)
        present_keys.update(k.lower() for k in meta.keys() if meta.get(k, "").strip().lower() not in AMBIGUOUS_MISSING_TOKENS)
        tables = _extract_md_tables(body)
        for t_idx, (headers, rows) in enumerate(tables, start=1):
            low_h = [h.lower() for h in headers]
            present_keys.update(low_h)
            for r_idx, row in enumerate(rows, start=1):
                for c_idx, cell in enumerate(row):
                    if cell.strip().lower() in AMBIGUOUS_MISSING_TOKENS:
                        col = headers[c_idx] if c_idx < len(headers) else f"col_{c_idx + 1}"
                        ambiguous_cells.append({"table": t_idx, "row": r_idx, "column": col, "value": cell})

    for canonical, aliases in LEDGER_REQUIRED_FIELDS.items():
        matched = False
        for k in present_keys:
            for a in aliases:
                if len(a) <= 2:
                    if k == a:
                        matched = True
                        break
                elif a in k:
                    matched = True
                    break
            if matched:
                break
        if not matched:
            missing_fields.append(canonical)

    return {
        "ok": len(missing_fields) == 0 and len(ambiguous_cells) == 0,
        "command": "ledger-lint",
        "target": str(target),
        "missing_required_fields": missing_fields,
        "ambiguous_zero_vs_na_cells": ambiguous_cells[:30],
        "ambiguous_total": len(ambiguous_cells),
        "note": "Never invent missing metadata; record explicit `NA` (no visit/unmeasured) vs `0` (non-detection).",
    }


# ---------------------------------------------------------------------------
# 3. supersede
# ---------------------------------------------------------------------------
def _extract_superseded_target(md_path: Path) -> str | None:
    if not md_path.exists():
        return None
    meta, _, _ = parse_frontmatter(md_path.read_text(encoding="utf-8", errors="replace"))
    raw = meta.get("superseded_by", "").strip()
    if not raw:
        return None
    m = re.search(r"\[\[([^\]|]+)", raw)
    return m.group(1).strip() if m else raw


def run_supersede(
    old_path: Path,
    new_path: Path,
    apply: bool = False,
    expected_sha256: str | None = None,
    vault_root: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    old_res = old_path.expanduser().resolve()
    new_res = new_path.expanduser().resolve()

    if is_under_dir(old_res, vault_root, "10_raw"):
        return EXIT_FORBIDDEN, {"ok": False, "error": "Refusing to mutate immutable `10_raw/` source."}
    if not old_res.exists():
        return 1, {"ok": False, "error": f"Old note not found: {old_res}"}
    if not new_res.exists():
        return 1, {"ok": False, "error": f"Replacement note not found: {new_res}"}
    if old_res == new_res:
        return 1, {"ok": False, "error": "Cycle detected: a note cannot supersede itself."}

    # Cycle detection along existing superseded_by chain from new_path
    visited = {old_res.stem.lower()}
    curr: Path | None = new_res
    hops = 0
    while curr is not None and hops < 20:
        visited.add(curr.stem.lower())
        nxt = _extract_superseded_target(curr)
        if not nxt:
            break
        nxt_stem = Path(nxt).stem.lower()
        if nxt_stem in visited:
            return 1, {"ok": False, "error": f"Redirect cycle detected involving `{nxt}`."}
        cand = curr.parent / f"{nxt}.md"
        curr = cand if cand.exists() else None
        hops += 1

    actual_sha = sha256_file(old_res)
    if expected_sha256 and actual_sha.lower() != expected_sha256.strip().lower():
        return EXIT_CONFLICT, {
            "ok": False,
            "error": "409 Conflict: SHA-256 mismatch (file modified concurrently).",
            "expected_sha256": expected_sha256,
            "actual_sha256": actual_sha,
        }

    today = dt.date.today().isoformat()
    old_text = old_res.read_text(encoding="utf-8", errors="replace")
    updated = update_frontmatter_fields(
        old_text,
        {
            "status": "superseded",
            "superseded_by": f'"[[{new_res.stem}]]"',
            "superseded_at": today,
        },
    )
    updated = append_changelog(updated, f"`{today}` Marked superseded by `[[{new_res.stem}]]` (immutable ID preserved).")

    if apply:
        atomic_write_text(old_res, updated)

    return 0, {
        "ok": True,
        "command": "supersede",
        "mode": "applied" if apply else "dry-run",
        "old_note": str(old_res),
        "superseded_by": f"[[{new_res.stem}]]",
        "before_sha256": actual_sha,
        "after_sha256": sha256_bytes(updated.encode("utf-8")),
    }


# ---------------------------------------------------------------------------
# 4. cleanroom-guard
# ---------------------------------------------------------------------------
def _splice_ai_section(text: str, section_title: str, block_content: str) -> str:
    norm = text.replace("\r\n", "\n")
    heading = f"## {section_title}"
    esc = re.escape(heading)
    pat = re.compile(rf"(?m)^{esc}\n[\s\S]*?(?=\n## |\Z)")
    replacement = f"{heading}\n{block_content.strip()}\n"
    if pat.search(norm):
        return pat.sub(lambda _: replacement, norm, count=1)
    m_ch = re.search(r"(?m)^## Changelog\s*$", norm)
    if m_ch:
        return norm[: m_ch.start()].rstrip() + "\n\n" + replacement + "\n" + norm[m_ch.start() :]
    return norm.rstrip() + "\n\n" + replacement


def run_cleanroom_guard(
    target: Path,
    section: str = "AI 苏格拉底追问",
    write_block: Path | None = None,
    apply: bool = False,
    expected_sha256: str | None = None,
    vault_root: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    res = target.expanduser().resolve()
    if is_under_dir(res, vault_root, "10_raw"):
        return EXIT_FORBIDDEN, {"ok": False, "error": "Refusing to write inside immutable `10_raw/`."}

    in_wiki = is_under_dir(res, vault_root, "20_wiki")
    if section not in ALLOWED_AI_SECTIONS:
        return EXIT_FORBIDDEN, {
            "ok": False,
            "error": f"Section `{section}` is forbidden for AI writes. Allowed: {ALLOWED_AI_SECTIONS}",
        }

    if not res.exists():
        return 1, {"ok": False, "error": f"Target file does not exist: {res}"}

    actual_sha = sha256_file(res)
    if expected_sha256 and actual_sha.lower() != expected_sha256.strip().lower():
        return EXIT_CONFLICT, {
            "ok": False,
            "error": "409 Conflict: SHA-256 mismatch (file modified concurrently).",
            "expected_sha256": expected_sha256,
            "actual_sha256": actual_sha,
        }

    original = res.read_text(encoding="utf-8", errors="replace")
    locks_before = extract_locks(original)

    if write_block is None:
        return 0, {
            "ok": True,
            "command": "cleanroom-guard",
            "mode": "audit-only",
            "target": str(res),
            "in_20_wiki": in_wiki,
            "sha256": actual_sha,
            "human_lock_sections_found": len(locks_before),
        }

    block_text = write_block.read_text(encoding="utf-8", errors="replace").strip()
    if not block_text:
        return 1, {"ok": False, "error": "Write block is empty."}

    updated = _splice_ai_section(original, section, block_text)
    locks_after = extract_locks(updated)
    if locks_before != locks_after:
        return EXIT_FORBIDDEN, {
            "ok": False,
            "error": "Human authorship lock violation: `My Take` / `Juan Lock` changed.",
        }

    if apply:
        atomic_write_text(res, updated)

    return 0, {
        "ok": True,
        "command": "cleanroom-guard",
        "mode": "applied" if apply else "dry-run",
        "target": str(res),
        "in_20_wiki": in_wiki,
        "section": section,
        "before_sha256": actual_sha,
        "after_sha256": sha256_bytes(updated.encode("utf-8")),
        "human_locks_preserved": True,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic note hygiene & clean-room guard (`lj-skills`).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_anc = sub.add_parser("anchor-check", help="Check a note for unanchored source references.")
    p_anc.add_argument("target", type=Path)
    p_anc.add_argument("--strict", action="store_true", help="Exit 1 if unanchored references exist.")
    p_anc.add_argument("--json", action="store_true")

    p_led = sub.add_parser("ledger-lint", help="Check 6 quantitative ledger fields and 0 vs NA hygiene.")
    p_led.add_argument("target", type=Path)
    p_led.add_argument("--strict", action="store_true", help="Exit 1 if missing fields or ambiguous cells exist.")
    p_led.add_argument("--json", action="store_true")

    p_sup = sub.add_parser("supersede", help="Mark an old note superseded with cycle check & SHA-256 CAS.")
    p_sup.add_argument("old_note", type=Path)
    p_sup.add_argument("--by", required=True, type=Path, dest="new_note")
    p_sup.add_argument("--apply", action="store_true")
    p_sup.add_argument("--expected-sha256", default=None)
    p_sup.add_argument("--vault-root", type=Path, default=None)
    p_sup.add_argument("--json", action="store_true")

    p_cr = sub.add_parser("cleanroom-guard", help="Verify/apply AI-only block write preserving human locks.")
    p_cr.add_argument("target", type=Path)
    p_cr.add_argument("--section", default="AI 苏格拉底追问")
    p_cr.add_argument("--write-block", type=Path, default=None)
    p_cr.add_argument("--apply", action="store_true")
    p_cr.add_argument("--expected-sha256", default=None)
    p_cr.add_argument("--vault-root", type=Path, default=None)
    p_cr.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "anchor-check":
        res = run_anchor_check(args.target)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1 if (args.strict and not res["ok"]) else 0

    if args.cmd == "ledger-lint":
        res = run_ledger_lint(args.target)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1 if (args.strict and not res["ok"]) else 0

    if args.cmd == "supersede":
        code, res = run_supersede(
            args.old_note,
            args.new_note,
            apply=args.apply,
            expected_sha256=args.expected_sha256,
            vault_root=args.vault_root,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return code

    if args.cmd == "cleanroom-guard":
        code, res = run_cleanroom_guard(
            args.target,
            section=args.section,
            write_block=args.write_block,
            apply=args.apply,
            expected_sha256=args.expected_sha256,
            vault_root=args.vault_root,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return code

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
