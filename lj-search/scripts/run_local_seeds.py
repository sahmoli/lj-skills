#!/usr/bin/env python3
"""Optional seed generation for public topics. A local executable may contact a remote service."""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.policy import Denied, PUBLIC, boundary, external_args, require_external
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SCRIPT_DIR), str(SHARED_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from cli_runner import DEFAULT_GROK_MODEL, log_stage_telemetry, run_grok_prompt, run_opencode_prompt  # noqa: E402
from provider_tools import deepseek_web_chat  # noqa: E402
from discover_sources import parse_seed_report  # noqa: E402


def build_deepseek_zh_seed_prompt(topic: str, scope_hint: str = "", *, live_search: bool = False) -> str:
    scope_line = f"\n边界与排除约束：{scope_hint}" if scope_hint else ""
    tool_clause = (
        "先用联网搜索核查中文与跨文化一手文献、政策/机构公开报告、学者讲稿与高质量访谈（确保真实链接/DOI/年份，不确定的 DOI 一律省略），"
        if live_search
        else "Direct synthesis only — do NOT call any tools."
    )
    return (
        f"[Output constraint: {tool_clause} Keep prose ultra-compact "
        "(<= 450 Chinese chars of analysis + 16–22 structured bibliography lines).]\n\n"
        f"核心命题：{topic}{scope_line}\n\n"
        "请聚焦**底层第一性原理机制（信息论/因果识别/认知架构）、华人与跨文化大家一手治学讲稿/档案/深度访谈，以及高生态效度实证或正向人机放大机制**（零预设锚定，拒绝琐碎软件操作教程或中学生短文玩具实验；严禁编造文献、年份、URL 或 DOI，不确定的 DOI 一律省略）。\n\n"
        "请直接输出两节紧凑 Markdown（无寒暄）：\n"
        "## 一、中文与跨文化语境独有机制及盲区（4 条单句要点）\n"
        "## 二、高信号中文与跨文化一手文献及访谈种子清单（16–22 条：中文一手专著/论文/讲稿/报告/播客不少于 10 条）\n"
        "格式铁律：第二节每一条必须独占一行、顶格以 `**` 开头（前面绝不加 `- ` 或数字序号）：\n"
        "**作者或讲者. 年份. 《中文篇名或书名》（英文用 \"Exact Article Title\" 或 _Exact Book Title_）. 期刊/出版社/机构/演讲或播客载体. [仅100%确定时附 DOI `10.xxxx/...` 或公开 URL]** — 一句话点明核心机制贡献。"
    )


def build_grok_frontier_seed_prompt(topic: str, scope_hint: str = "", live_search: bool = True) -> str:
    scope_line = f"\nScope & Exclusions: {scope_hint}" if scope_hint else ""
    search_clause = (
        "Run at most 1–2 focused `web_search` queries for practitioner essays, lab blogs, Substacks, "
        "recent preprints (2022–2026), or scientific debates, then synthesize immediately."
        if live_search
        else "Do NOT call any tools; synthesize directly."
    )
    return (
        f"[Output constraint: {search_clause} Keep prose ultra-compact (<= 350 English words of analysis "
        "+ 14–18 structured source lines). Never fabricate DOIs, URLs, titles, or years.]\n\n"
        f"Research Question / Topic: {topic}{scope_line}\n\n"
        "Focus on **first-principles mechanisms (identifiability, information loss, epistemic warrant), authentic scientist/practitioner decision records under uncertainty, high-validity empirical studies, counter-evidence / failure boundaries, and genuine AI capability amplification (2022–2026)** — explicitly avoiding narrow toy UI demos or trivial classroom exercises (Zero-Anchoring).\n\n"
        "Output 2 concise Markdown sections (no preamble, no leading chatter before the first `## ` heading):\n"
        "## 1. Practitioner Signals & Counter-Intuitive Failure Modes (4 crisp bullets)\n"
        "## 2. Orthogonal Source Ledger (14–18 Primary Works, Essays, Talks, or Preprints)\n"
        "FORMAT RULE: Every source on its own line starting at column 0 with `**` (NO leading `- ` or number):\n"
        "**Author or Speaker. Year. \"Exact Article/Essay/Talk Title\" (or _Exact Book Title_). Venue / Platform / Publisher. [Optional verified DOI `10.xxxx/...` or URL]** — 1-sentence core claim."
    )


def normalize_seed_markdown(raw_text: str) -> str:
    """Strip pre-heading tool chatter and normalize bulleted `**Author. Year...**` lines to column 0."""
    text = (raw_text or "").strip()
    first_h2 = re.search(r"(?m)^##\s+", text)
    if first_h2:
        text = text[first_h2.start() :]
    out_lines: list[str] = []
    for ln in text.splitlines():
        m = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(\*\*[^\n]{14,420}\*\*.*)$", ln)
        if m and re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", m.group(1)):
            ln = m.group(1)
        out_lines.append(ln)
    return "\n".join(out_lines).strip()


def _save_seeds(path, doc, engine, elapsed, backend):
    from _lj.store import atomic_write
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp) / path.name
        stage.write_text(doc, encoding="utf-8")
        records, dois, books = parse_seed_report(stage)
    if not (records or dois or books):
        return dict(engine=engine, status="error", elapsed_sec=elapsed, error="no structured candidates")
    try:
        atomic_write(path, doc, "missing")
    except RuntimeError:
        return dict(engine=engine, status="conflict", code=409)
    return dict(engine=engine, backend=backend, status="ok", elapsed_sec=elapsed, path=str(path),
                parsed_records=len(records), dois=len(dois), books=len(books))


def _format_seed_file(
    *,
    title: str,
    engine_slug: str,
    topic_slug: str,
    privacy: str,
    h1: str,
    note_line: str,
    body_md: str,
    changelog_line: str,
) -> str:
    today = dt.date.today().isoformat()
    safe_title = title.replace('"', "'")
    safe_slug = topic_slug.replace('"', "'")
    return "\n".join([
        "---",
        f'title: "{safe_title}"',
        "role: deep-research-seed",
        f"engine: {engine_slug}",
        f'topic: "{safe_slug}"',
        "provenance: ai-draft",
        "epistemic_status: seed-only-not-primary-evidence",
        f"privacy: {privacy}",
        f"created: {today}",
        f"updated: {today}",
        "---",
        "",
        f"# {h1}",
        "",
        "> [!NOTE]",
        f"> {note_line}",
        "",
        body_md,
        "",
        "## Changelog",
        f"- `{today}`: {changelog_line}",
        "",
    ])


def run_deepseek_seed(
    topic: str,
    scope: str,
    out_dir: Path,
    topic_slug: str,
    privacy: str,
    model: str,
    timeout_sec: int,
    backend: str = "opencode",
) -> dict[str, Any]:
    if privacy not in PUBLIC:
        raise Denied()
    used_engine = "deepseek-api-web-search" if backend == "api" else "opencode"
    used_model = model
    prompt = build_deepseek_zh_seed_prompt(topic, scope, live_search=backend == "api")
    if backend == "api":
        res = deepseek_web_chat(prompt, model=model, thinking=True, web_search=True,
                                max_tokens=4096, timeout=timeout_sec)
    elif backend == "opencode":
        res = run_opencode_prompt(prompt, model=model, timeout_sec=timeout_sec, allow_websearch=False)
    else:
        raise ValueError("select a seed adapter")

    if not res["ok"]:
        log_stage_telemetry(out_dir, stage="local-seed", engine="deepseek", model=used_model, status=res["status"], elapsed_sec=res["elapsed_sec"])
        return {"engine": "deepseek", "status": res["status"], "elapsed_sec": res["elapsed_sec"], "error": res["error"]}

    norm_md = normalize_seed_markdown(res["text"])
    out_path = out_dir / "dr-deepseek-seed.md"
    engine_slug = used_engine
    note_engine = f"{used_model} ({used_engine})"
    doc = _format_seed_file(
        title=f"Deep Research 种子报告 (DeepSeek) — {topic[:60]}",
        engine_slug=engine_slug,
        topic_slug=topic_slug,
        privacy=privacy,
        h1=f"{topic}（DeepSeek 中文与跨文化正交种子报告）",
        note_line=f"**证据边界**：本文件由 {note_engine} 在零锚定提示词下生成（`provenance: ai-draft`），仅作中文与跨文化检索种子清单，**绝不替代一手原文**。",
        body_md=norm_md,
        changelog_line=f"通过 `run_local_seeds.py` ({engine_slug}) 生成中文与跨文化正交种子清单。",
    )
    return _save_seeds(out_path, doc, "deepseek", res["elapsed_sec"], used_engine)


def run_grok_seed(
    topic: str,
    scope: str,
    out_dir: Path,
    topic_slug: str,
    privacy: str,
    model: str,
    effort: str,
    timeout_sec: int,
    live_search: bool,
) -> dict[str, Any]:
    if privacy not in PUBLIC:
        raise Denied()
    prompt = build_grok_frontier_seed_prompt(topic, scope, live_search=live_search)
    res = run_grok_prompt(
        prompt,
        model=model,
        effort=effort,
        timeout_sec=timeout_sec,
        search_only=live_search,
        max_turns=3 if live_search else 1,
    )
    if not res["ok"]:
        log_stage_telemetry(out_dir, stage="local-seed", engine="grok", model=f"{model}·{effort}", status=res["status"], elapsed_sec=res["elapsed_sec"])
        return {"engine": "grok", "status": res["status"], "elapsed_sec": res["elapsed_sec"], "error": res["error"]}

    norm_md = normalize_seed_markdown(res["text"])
    out_path = out_dir / "dr-grok-seed.md"
    doc = _format_seed_file(
        title=f"Deep Research Seed Report (Grok) — {topic[:60]}",
        engine_slug=model,
        topic_slug=topic_slug,
        privacy=privacy,
        h1=f"{topic} (Grok Frontier & Practitioner Seed Report)",
        note_line=f"**证据边界**：本文件由本机 `{model}`（`effort={effort}`, `web_search={'on' if live_search else 'off'}`）生成（`provenance: ai-draft`），仅作正交前沿线索与种子清单，**绝不替代一手原文**。",
        body_md=norm_md,
        changelog_line=f"通过 `run_local_seeds.py` (`{model}`, `effort={effort}`) 生成前沿正交种子清单。",
    )
    return _save_seeds(out_path, doc, "grok", res["elapsed_sec"], "grok")


@boundary
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Canonical parallel local orthogonal seed runner (`lj-search` v6.0).")
    ap.add_argument("--topic", required=True, help="Core research question or topic")
    ap.add_argument("--scope", default="", help="Sharp in/out scope & counter-anchoring exclusions")
    ap.add_argument("--topic-slug", default="topic", help="ASCII kebab-case slug for YAML metadata")
    ap.add_argument("--out-dir", required=True, type=Path, help="Target directory for dr-{deepseek,grok}-seed.md")
    ap.add_argument("--skip-deepseek", action="store_true", help="Skip DeepSeek Chinese/cross-cultural seed run")
    ap.add_argument("--skip-grok", action="store_true", help="Skip Grok live web/practitioner seed run (recommended for purely historical/classical topics)")
    ap.add_argument("--no-grok-web", action="store_true", help="Disable live web_search in Grok")
    ap.add_argument("--deepseek-model", help="Model ID for the selected provider")
    ap.add_argument("--deepseek-backend", choices=["api", "opencode"], default="opencode")
    ap.add_argument("--grok-model", default=DEFAULT_GROK_MODEL)
    ap.add_argument("--grok-effort", default="low")
    ap.add_argument("--timeout", type=int, default=120, help="Per-engine hard timeout in seconds (default: 120)")
    ap.add_argument("--strict", action="store_true", help="Exit non-zero if any enabled engine fails (default: soft-fail)")
    external_args(ap, agents=True)
    args = ap.parse_args(argv)

    require_external(args, agent=True)
    args.deepseek_model = args.deepseek_model or os.environ.get(
        "LJ_OPENCODE_MODEL" if args.deepseek_backend == "opencode" else "LJ_DEEPSEEK_MODEL")
    if ((not args.skip_deepseek and not args.deepseek_model) or (not args.skip_grok and not args.grok_model)
            or (args.skip_deepseek and args.skip_grok)):
        ap.error("select at least one processor and supply its model")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    tasks: dict[concurrent.futures.Future[dict[str, Any]], str] = {}
    results: dict[str, dict[str, Any]] = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        if not args.skip_deepseek:
            tasks[pool.submit(
                run_deepseek_seed,
                args.topic, args.scope, args.out_dir, args.topic_slug, args.privacy, args.deepseek_model, args.timeout, args.deepseek_backend,
            )] = "deepseek"
        if not args.skip_grok:
            tasks[pool.submit(
                run_grok_seed,
                args.topic, args.scope, args.out_dir, args.topic_slug, args.privacy, args.grok_model, args.grok_effort, args.timeout, not args.no_grok_web,
            )] = "grok"

        for fut in concurrent.futures.as_completed(tasks):
            eng = tasks[fut]
            try:
                results[eng] = fut.result()
            except Exception as exc:
                results[eng] = {"engine": eng, "status": "error", "error": type(exc).__name__}

    ok_count = sum(1 for r in results.values() if r.get("status") == "ok")
    fail_count = sum(1 for r in results.values() if r.get("status") != "ok")
    payload = {"ok_count": ok_count, "fail_count": fail_count, "results": results}
    print(json.dumps(payload, ensure_ascii=False, indent=2))

    if any(r.get("code") == 409 for r in results.values()):
        return 49
    if args.strict and fail_count > 0:
        return 1
    return 0 if not fail_count else 11 if ok_count else 1


if __name__ == "__main__":
    raise SystemExit(main())
