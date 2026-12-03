#!/usr/bin/env python3
"""Stage 4 Clean-Room Human Judgment Promoter (`lj-read` v4.0, stdlib only).

Extracts ONLY human-authored reflections from a project reading companion's
`## 我的预判与位移 (Clean-Room Scratchpad)` or `## 我的判断 (My Take)` section
(plus any explicit `PDF++` / Markdown source locators the human included there),
strictly stripping `<details>` AI forensic blocks and AI-generated tables/summaries,
and writes/updates an atomic note in `20_wiki/notes/` with SHA-256 optimistic CAS.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import os
import re
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from search_local_corpus import parse_frontmatter  # noqa: E402

HUMAN_SECTION_RE = re.compile(
    r"(?ms)^##\s*(?:我的预判与位移|我的判断|My Take)[^\n]*\n(.*?)(?=^##\s|\Z)"
)
DETAILS_BLOCK_RE = re.compile(r"(?is)<details\b.*?</details>")
EMPTY_SCAFFOLD_LINE_RE = re.compile(
    r"^\s*[-*]\s*\*\*(?:我的预判\s*/\s*自解|它凭什么成立\s*/\s*漏洞在哪|对课题的位移\s*\(Δ\))\*\*\s*[：:]\s*$"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def extract_human_scratchpad(companion_text: str) -> tuple[dict[str, object], str]:
    cleaned = DETAILS_BLOCK_RE.sub("", companion_text)
    meta, body = parse_frontmatter(cleaned)
    m = HUMAN_SECTION_RE.search(body)
    if not m:
        return meta, ""
    raw_block = m.group(1)
    kept_lines: list[str] = []
    for ln in raw_block.splitlines():
        if EMPTY_SCAFFOLD_LINE_RE.match(ln):
            continue
        if "AI 默认只读" in ln or "<!-- ai-draft" in ln.lower():
            continue
        kept_lines.append(ln.rstrip())
    human_prose = "\n".join(kept_lines).strip()
    return meta, human_prose


def promote_companion_to_wiki(
    companion_path: Path,
    wiki_note_path: Path,
    *,
    expected_sha256: str = "",
    today: str = "",
) -> dict[str, object]:
    raw_comp = companion_path.read_text(encoding="utf-8")
    meta, human_text = extract_human_scratchpad(raw_comp)
    if not human_text:
        raise ValueError(
            "Clean-Room Guard: Human scratchpad section is empty (only template prompts found). "
            "Write at least one genuine human judgment before promoting to `20_wiki/notes/`."
        )

    date_str = today or dt.date.today().isoformat()
    title = str(meta.get("paper") or meta.get("book") or meta.get("title") or wiki_note_path.stem)
    serves = str(meta.get("serves") or "")
    source_ref = str(meta.get("source") or companion_path.name)

    if wiki_note_path.is_file():
        current_hash = sha256_file(wiki_note_path)
        if expected_sha256 and current_hash != expected_sha256:
            raise RuntimeError(
                f"409 CAS Conflict on {wiki_note_path}: expected sha256={expected_sha256}, actual={current_hash}"
            )
        existing = wiki_note_path.read_text(encoding="utf-8")
        if "## Changelog" in existing:
            updated = existing.replace(
                "## Changelog",
                f"\n### 补充判断 ({date_str})\n\n{human_text}\n\n## Changelog",
                1,
            )
            updated += f"\n- `{date_str}`: 从伴读速记 `{companion_path.name}` 增量升格本人亲笔判断。"
        else:
            updated = (
                existing.rstrip()
                + f"\n\n### 补充判断 ({date_str})\n\n{human_text}\n\n"
                + f"## Changelog\n- `{date_str}`: 从伴读速记 `{companion_path.name}` 增量升格本人亲笔判断。\n"
            )
    else:
        updated = f"""---
title: "{title.replace('"', "'")}"
serves: "{serves.replace('"', "'")}"
source: "{source_ref.replace('"', "'")}"
provenance: author-confirmed
privacy: lab-internal
updated: {date_str}
---

# {title}

## 我的判断 (My Take)

{human_text}

## Changelog
- `{date_str}`: 由本人伴读速记 `{companion_path.name}` 净室升格创建（已剥离全部 AI 折叠区与预生成摘要）。
"""

    wiki_note_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=wiki_note_path.parent, prefix=".wiki-", suffix=".tmp", delete=False
    ) as tf:
        tf.write(updated)
        tmp_name = tf.name
    os.replace(tmp_name, wiki_note_path)

    return {
        "ok": True,
        "companion": str(companion_path.resolve()),
        "wiki_note": str(wiki_note_path.resolve()),
        "sha256": sha256_file(wiki_note_path),
        "promoted_chars": len(human_text),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Promote human-only scratchpad reflections into clean-room `20_wiki/notes/`.")
    ap.add_argument("--companion", required=True, type=Path, help="Source reading companion Markdown file")
    ap.add_argument("--target", required=True, type=Path, help="Destination clean-room note in `20_wiki/notes/`")
    ap.add_argument("--expected-sha256", default="", help="Expected SHA-256 of existing --target (409 CAS guard)")
    args = ap.parse_args(argv)

    if not args.companion.is_file():
        ap.error(f"--companion not found: {args.companion}")
    try:
        res = promote_companion_to_wiki(args.companion, args.target, expected_sha256=args.expected_sha256)
    except Exception as exc:
        print(f"[BLOCKED] {exc}", file=sys.stderr)
        return 1
    print(f"[OK] Promoted {res['promoted_chars']} chars of human judgment -> {res['wiki_note']} (sha256={res['sha256'][:12]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
