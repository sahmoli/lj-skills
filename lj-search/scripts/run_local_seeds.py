#!/usr/bin/env python3
"""Canonical Fast Orthogonal Local Seed Runner for WF02 (`lj-search` v6.0, stdlib only).

Runs alongside local discovery and any ChatGPT or Gemini Deep Research tasks,
generating independent, low-latency seed reports:
  1. DeepSeek V4.1-Flash (`deepseek/deepseek-chat`) — Chinese scholarship, seminal
     Chinese lectures/essays/podcasts, cross-cultural classics, and CNKI terms (~20-40s).
  2. Grok (`grok-4.7 · effort=low`) — Live web/practitioner/Substack/X frontier
     signals using tool-locked `web_search` ONLY (zero shell/file/fetch tools exposed, ~30-60s).

Design invariants:
  - Enforces Privacy Gate 0 (`--privacy private` blocked unless `--allow-desensitized-concepts`).
  - Zero-Anchoring prompts: never pre-plants author/book examples that bias recall.
  - Compact output budget (3-4 crisp mechanism/tension bullets + 14-20 structured `**...**`
    seed lines), validated immediately through `discover_sources.parse_seed_report`.
  - Graceful soft-fail by default: a single engine timeout/offline state never blocks WF02.
"""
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
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SCRIPT_DIR), str(SHARED_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from cli_runner import DEFAULT_GROK_MODEL, log_stage_telemetry, run_grok_prompt, run_opencode_prompt  # noqa: E402
from deepseek_tools import DEEPSEEK_DEFAULT_MODEL, deepseek_web_chat, has_deepseek_api_key  # noqa: E402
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


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp", delete=False
    ) as tf:
        tf.write(content)
        tmp_name = tf.name
    os.replace(tmp_name, path)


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
    backend: str = "auto",
) -> dict[str, Any]:
    oc_mocked = getattr(run_opencode_prompt, "__module__", "") != "cli_runner"
    use_api = (
        backend == "api"
        or (backend == "auto" and not oc_mocked and has_deepseek_api_key())
    )
    used_engine = "opencode"
    used_model = model
    if use_api:
        prompt_live = build_deepseek_zh_seed_prompt(topic, scope, live_search=True)
        res = deepseek_web_chat(
            prompt_live,
            model=DEEPSEEK_DEFAULT_MODEL,
            thinking=True,
            web_search=True,
            max_tokens=4096,
            timeout=timeout_sec,
        )
        if res["ok"]:
            used_engine = "deepseek-api-web-search"
            used_model = f"{DEEPSEEK_DEFAULT_MODEL}·deep_search"
        elif backend == "api":
            log_stage_telemetry(out_dir, stage="local-seed", engine="deepseek-api", model=DEEPSEEK_DEFAULT_MODEL, status=res["status"], elapsed_sec=res["elapsed_sec"])
            return {"engine": "deepseek", "status": res["status"], "elapsed_sec": res["elapsed_sec"], "error": res["error"]}
        else:
            # Graceful fallback to OpenCode Go when official API fails transiently
            prompt = build_deepseek_zh_seed_prompt(topic, scope, live_search=False)
            res = run_opencode_prompt(prompt, model=model, timeout_sec=timeout_sec, allow_websearch=False)
    else:
        prompt = build_deepseek_zh_seed_prompt(topic, scope, live_search=False)
        res = run_opencode_prompt(prompt, model=model, timeout_sec=timeout_sec, allow_websearch=False)

    if not res["ok"]:
        log_stage_telemetry(out_dir, stage="local-seed", engine="deepseek", model=used_model, status=res["status"], elapsed_sec=res["elapsed_sec"])
        return {"engine": "deepseek", "status": res["status"], "elapsed_sec": res["elapsed_sec"], "error": res["error"]}

    norm_md = normalize_seed_markdown(res["text"])
    if len(norm_md) < 200:
        log_stage_telemetry(out_dir, stage="local-seed", engine="deepseek", model=used_model, status="short_output", elapsed_sec=res["elapsed_sec"])
        return {"engine": "deepseek", "status": "error", "elapsed_sec": res["elapsed_sec"], "error": f"output too short ({len(norm_md)} chars)"}

    out_path = out_dir / "dr-deepseek-seed.md"
    engine_slug = "deepseek-flash-web-search" if used_engine == "deepseek-api-web-search" else "opencode-deepseek-v4.1-flash"
    note_engine = (
        f"`{DEEPSEEK_DEFAULT_MODEL}` 官方 API 深度思考搜索（`deepseek_web_search` + `thinking`）"
        if used_engine == "deepseek-api-web-search"
        else f"`{model}`（OpenCode 离线回退）"
    )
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
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=out_dir, prefix=".ds-seed-", suffix=".md", delete=False) as tf:
        tf.write(doc)
        stage_p = Path(tf.name)
    try:
        drecs, ddois, dbooks = parse_seed_report(stage_p)
        total_items = len(drecs) + len(ddois)
        if total_items == 0:
            stage_p.unlink(missing_ok=True)
            log_stage_telemetry(out_dir, stage="local-seed", engine="deepseek", model=used_model, status="no_sources_parsed", elapsed_sec=res["elapsed_sec"])
            return {"engine": "deepseek", "status": "error", "elapsed_sec": res["elapsed_sec"], "error": "0 structured citations parsed"}
        os.replace(stage_p, out_path)
    except Exception:
        stage_p.unlink(missing_ok=True)
        raise
    log_stage_telemetry(out_dir, stage="local-seed", engine="deepseek", model=used_model, status="ok", elapsed_sec=res["elapsed_sec"], items_count=total_items)
    return {
        "engine": "deepseek",
        "backend": used_engine,
        "status": "ok",
        "elapsed_sec": res["elapsed_sec"],
        "path": str(out_path),
        "parsed_records": len(drecs),
        "dois": len(ddois),
        "books": len(dbooks),
    }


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
    if len(norm_md) < 200:
        log_stage_telemetry(out_dir, stage="local-seed", engine="grok", model=f"{model}·{effort}", status="short_output", elapsed_sec=res["elapsed_sec"])
        return {"engine": "grok", "status": "error", "elapsed_sec": res["elapsed_sec"], "error": f"output too short ({len(norm_md)} chars)"}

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
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=out_dir, prefix=".gk-seed-", suffix=".md", delete=False) as tf:
        tf.write(doc)
        stage_p = Path(tf.name)
    try:
        drecs, ddois, dbooks = parse_seed_report(stage_p)
        total_items = len(drecs) + len(ddois)
        if total_items == 0:
            stage_p.unlink(missing_ok=True)
            log_stage_telemetry(out_dir, stage="local-seed", engine="grok", model=f"{model}·{effort}", status="no_sources_parsed", elapsed_sec=res["elapsed_sec"])
            return {"engine": "grok", "status": "error", "elapsed_sec": res["elapsed_sec"], "error": "0 structured citations parsed"}
        os.replace(stage_p, out_path)
    except Exception:
        stage_p.unlink(missing_ok=True)
        raise
    log_stage_telemetry(out_dir, stage="local-seed", engine="grok", model=f"{model}·{effort}", status="ok", elapsed_sec=res["elapsed_sec"], items_count=total_items)
    return {
        "engine": "grok",
        "status": "ok",
        "elapsed_sec": res["elapsed_sec"],
        "path": str(out_path),
        "parsed_records": len(drecs),
        "dois": len(ddois),
        "books": len(dbooks),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Canonical parallel local orthogonal seed runner (`lj-search` v6.0).")
    ap.add_argument("--topic", required=True, help="Core research question or topic")
    ap.add_argument("--scope", default="", help="Sharp in/out scope & counter-anchoring exclusions")
    ap.add_argument("--topic-slug", default="topic", help="ASCII kebab-case slug for YAML metadata")
    ap.add_argument("--out-dir", required=True, type=Path, help="Target directory for dr-{deepseek,grok}-seed.md")
    ap.add_argument("--privacy", choices=["private", "lab-internal", "public-candidate", "published"], default="lab-internal")
    ap.add_argument("--allow-desensitized-concepts", action="store_true", help="Allow desensitized generic concepts when --privacy private")
    ap.add_argument("--skip-deepseek", action="store_true", help="Skip DeepSeek Chinese/cross-cultural seed run")
    ap.add_argument("--skip-grok", action="store_true", help="Skip Grok live web/practitioner seed run (recommended for purely historical/classical topics)")
    ap.add_argument("--no-grok-web", action="store_true", help="Disable live web_search in Grok")
    ap.add_argument("--deepseek-model", default=os.environ.get("LJ_OPENCODE_MODEL", "opencode-go/deepseek-v4.1-flash"))
    ap.add_argument("--deepseek-backend", choices=["auto", "api", "opencode"], default="auto", help="DeepSeek seed backend: auto (official API deep_search if DEEPSEEK_API_KEY set, else OpenCode), api, or opencode")
    ap.add_argument("--grok-model", default=DEFAULT_GROK_MODEL)
    ap.add_argument("--grok-effort", default="low")
    ap.add_argument("--timeout", type=int, default=120, help="Per-engine hard timeout in seconds (default: 120)")
    ap.add_argument("--strict", action="store_true", help="Exit non-zero if any enabled engine fails (default: soft-fail)")
    args = ap.parse_args(argv)

    if args.privacy == "private" and not args.allow_desensitized_concepts:
        ap.error("Privacy Gate 0: --privacy private forbids sending raw topics to external CLIs. Supply desensitized concepts with --allow-desensitized-concepts.")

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
                results[eng] = {"engine": eng, "status": "error", "error": str(exc)[:200]}

    ok_count = sum(1 for r in results.values() if r.get("status") == "ok")
    fail_count = sum(1 for r in results.values() if r.get("status") != "ok")
    payload = {"ok_count": ok_count, "fail_count": fail_count, "results": results}
    print(json.dumps(payload, ensure_ascii=False, indent=2))

    if args.strict and fail_count > 0:
        return 1
    return 0 if (ok_count > 0 or not tasks or not args.strict) else 1


if __name__ == "__main__":
    raise SystemExit(main())
