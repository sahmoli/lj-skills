#!/usr/bin/env python3
"""Compile workbench-adapted PDF locators and sentence highlights for `lj-synthesis`.

Reads a draft synthesis/dossier `.md` containing inline highlight directives:
  `[[10_raw/papers/foo.pdf#page=2|P2 原句]]<!-- hl:yellow:verbatim phrase -->`
  `[P2](corpus/foo.pdf#page=2)<!-- hl:red:verbatim caveat -->`
and/or a sidecar `--anchors <anchors.json>` mapping, and compiles them cleanly according to
the detected or requested workbench profile (`plain` vs `obsidian-hub`):
  - `plain`: normalizes to clean `[label](rel.pdf#page=K)` links and strips `<!-- hl:... -->`.
  - `obsidian-hub`: fetches `PDF.js` page text via `_shared/pdf_highlight.py` (or `--pdfjs-dump`),
    resolves `selection=bIdx,bOff,eIdx,eOff&color=yellow|red` (checking `page`, then `page-1`/`page+1`
    for ±1 physical page offset shifts; falling back to `rect=` on `<3`-item figure pages or
    `&search=` when Obsidian CLI is offline), automatically escapes `\\|` inside Markdown table rows,
    and reports unmatched quotes loudly (`--strict` exits non-zero).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from file_cas import atomic_write
from pdf_highlight import dump_pdfjs_pages, resolve_page_highlight  # noqa: E402
from workbench import VALID_PROFILES, detect_workbench, format_pdf_locator  # noqa: E402

WIKI_HL_RE = re.compile(
    r"\[\[([^\]|#\\]+?\.pdf)#page=(\d+)[^\]|]*\\?\|([^\]]+)\]\](?:\s*<!--\s*hl:(yellow|red|note|important):([\s\S]*?)-->)?",
    re.IGNORECASE,
)
MD_HL_RE = re.compile(
    r"\[([^\]]+)\]\(([^)\s#]+?\.pdf)#page=(\d+)[^)]*\)(?:\s*<!--\s*hl:(yellow|red|note|important):([\s\S]*?)-->)?",
    re.IGNORECASE,
)
COMBINED_HL_RE = re.compile(
    r"(?:"
    r"\[\[([^\]|#\\]+?\.pdf)#page=(\d+)[^\]|]*\\?\|([^\]]+)\]\](?:\s*<!--\s*hl:(yellow|red|note|important):([\s\S]*?)-->)?"
    r"|"
    r"\[([^\]]+)\]\(([^)\s#]+?\.pdf)#page=(\d+)[^)]*\)(?:\s*<!--\s*hl:(yellow|red|note|important):([\s\S]*?)-->)?"
    r")",
    re.IGNORECASE,
)


def _search_page_candidates(
    pdf_dump: dict[str, dict[str, Any]],
    page_no: int,
    phrase: str,
) -> tuple[int, str, str, str]:
    """Search `page_no` then `page_no-1`, `page_no+1` for exact `phrase`."""
    order = [page_no] + [p for p in (page_no - 1, page_no + 1) if p >= 1]
    for cand_p in order:
        pobj = pdf_dump.get(str(cand_p))
        if not pobj:
            continue
        kind, param, preview = resolve_page_highlight(pobj, phrase)
        if kind != "unmatched":
            return cand_p, kind, param, preview
    return page_no, "unmatched", "", ""


def _resolve_anchor_override(
    anchors: dict[str, Any],
    pdf_rel: str,
    page_no: int,
    label: str,
    color: str,
    phrase: str,
) -> tuple[str, str]:
    if not anchors:
        return color, phrase
    for key in (
        f"{pdf_rel}#page={page_no}|{label}",
        f"{pdf_rel}#page={page_no}",
        pdf_rel,
    ):
        entry = anchors.get(key)
        if isinstance(entry, dict):
            return entry.get("color") or color, entry.get("phrase") or entry.get("quote") or phrase
        if isinstance(entry, str) and not phrase:
            return color, entry
    return color, phrase


def compile_markdown(
    text: str,
    vault_root: Path,
    *,
    profile: str,
    pdfjs_dump: dict[str, dict[str, Any]] | None = None,
    anchors: dict[str, Any] | None = None,
    strict: bool = False,
) -> tuple[str, dict[str, Any]]:
    norm = text.replace("\r\n", "\n")
    anchors = anchors or {}
    dump = dict(pdfjs_dump or {})

    # Discover all (pdf, page) needed when running in obsidian-hub mode
    if profile == "obsidian-hub":
        needed: dict[str, list[int]] = {}
        for line in norm.splitlines():
            for pat in (WIKI_HL_RE, MD_HL_RE):
                for m in pat.finditer(line):
                    if pat is WIKI_HL_RE:
                        rel, pno_s, _, _, _ = m.groups()
                    else:
                        _, rel, pno_s, _, _ = m.groups()
                    pno = int(pno_s)
                    norm_rel = rel.replace("\\", "/")
                    for cand in (pno - 1, pno, pno + 1):
                        if cand >= 1:
                            needed.setdefault(norm_rel, []).append(cand)
        if needed and not dump:
            dump = dump_pdfjs_pages(vault_root, needed)
        elif needed:
            # Fill only missing pages if Obsidian CLI is available
            missing = {
                r: sorted(set(ps) - {int(k) for k in dump.get(r, {})})
                for r, ps in needed.items()
            }
            missing = {r: ps for r, ps in missing.items() if ps}
            if missing:
                extra = dump_pdfjs_pages(vault_root, missing)
                for r, pm in extra.items():
                    dump.setdefault(r, {}).update(pm)

    stats = {
        "profile": profile,
        "total_links": 0,
        "selection_hits": 0,
        "rect_fallbacks": 0,
        "search_fallbacks": 0,
        "plain_links": 0,
        "unmatched": [],
    }

    compiled_lines: list[str] = []
    for line in norm.splitlines():
        in_table = line.lstrip().startswith("|")

        def replace_match(pdf_rel: str, pno_s: str, label: str, hl_color: str | None, hl_phrase: str | None) -> str:
            stats["total_links"] += 1
            pno = int(pno_s)
            norm_rel = pdf_rel.replace("\\", "/")
            c = (hl_color or "").strip().lower()
            phr = (hl_phrase or "").strip()
            c, phr = _resolve_anchor_override(anchors, norm_rel, pno, label.strip(), c, phr)

            if profile != "obsidian-hub":
                stats["plain_links"] += 1
                return format_pdf_locator(norm_rel, pno, label.strip(), profile="plain")

            pdf_pages = dump.get(norm_rel, {})
            if phr:
                if pdf_pages:
                    hit_p, kind, param, _ = _search_page_candidates(pdf_pages, pno, phr)
                    if kind == "selection":
                        stats["selection_hits"] += 1
                        return format_pdf_locator(
                            norm_rel, hit_p, label.strip(), profile="obsidian-hub",
                            selection=param, color=c or "yellow", in_table=in_table,
                        )
                    if kind == "rect":
                        stats["rect_fallbacks"] += 1
                        return format_pdf_locator(
                            norm_rel, hit_p, label.strip(), profile="obsidian-hub",
                            rect=param, color=c or "yellow", in_table=in_table,
                        )
                    stats["unmatched"].append({"pdf": norm_rel, "page": pno, "phrase": phr[:120]})
                    return format_pdf_locator(
                        norm_rel, pno, label.strip(), profile="obsidian-hub",
                        search=phr[:120], in_table=in_table,
                    )
                # Obsidian CLI offline without dump: degrade cleanly to searchable link
                stats["search_fallbacks"] += 1
                return format_pdf_locator(
                    norm_rel, pno, label.strip(), profile="obsidian-hub",
                    search=phr[:120], in_table=in_table,
                )

            return format_pdf_locator(norm_rel, pno, label.strip(), profile="obsidian-hub", in_table=in_table)

        def _dispatch(m: re.Match[str]) -> str:
            if m.group(1) is not None:
                return replace_match(m.group(1), m.group(2), m.group(3), m.group(4), m.group(5))
            return replace_match(m.group(7), m.group(8), m.group(6), m.group(9), m.group(10))

        out_line = COMBINED_HL_RE.sub(_dispatch, line)
        compiled_lines.append(out_line)

    out_text = "\n".join(compiled_lines) + ("\n" if norm.endswith("\n") else "")
    stats["ok"] = not (strict and stats["unmatched"])
    return out_text, stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Compile workbench-adapted PDF locators & PDF++ sentence highlights.")
    ap.add_argument("--input", required=True, type=Path, help="Draft synthesis/dossier Markdown")
    ap.add_argument("--out", required=True, type=Path, help="Compiled output Markdown")
    ap.add_argument("--workbench", choices=VALID_PROFILES, default="auto", help="Workbench profile")
    ap.add_argument("--hub-root", type=Path, default=None, help="Explicit vault/project root")
    ap.add_argument("--pdfjs-dump", type=Path, default=None, help="Optional cached PDF.js page items JSON")
    ap.add_argument("--anchors", type=Path, default=None, help="Optional sidecar JSON mapping locator -> {phrase, color}")
    ap.add_argument("--strict", action="store_true", help="Exit 1 if any explicit highlight phrase fails to match")
    ap.add_argument("--json", action="store_true", help="Print JSON summary")
    args = ap.parse_args(argv)

    wb = detect_workbench(args.out if args.out else args.input, profile=args.workbench, hub_root=args.hub_root)
    dump = json.loads(args.pdfjs_dump.read_text(encoding="utf-8-sig")) if args.pdfjs_dump and args.pdfjs_dump.is_file() else None
    anchors = json.loads(args.anchors.read_text(encoding="utf-8-sig")) if args.anchors and args.anchors.is_file() else None

    compiled_text, stats = compile_markdown(
        args.input.read_text(encoding="utf-8"),
        wb["vault_root"],
        profile=wb["profile"],
        pdfjs_dump=dump,
        anchors=anchors,
        strict=args.strict,
    )
    if stats["ok"]:
        try:
            atomic_write(args.out, compiled_text, "missing")
        except RuntimeError:
            print("CAS 409: choose a new output path", file=sys.stderr)
            return 49

    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    else:
        print(
            f"[compile_highlights] profile={stats['profile']} total={stats['total_links']} "
            f"selection={stats['selection_hits']} rect={stats['rect_fallbacks']} "
            f"search={stats['search_fallbacks']} plain={stats['plain_links']} "
            f"unmatched={len(stats['unmatched'])}"
        )
    return 0 if stats["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
