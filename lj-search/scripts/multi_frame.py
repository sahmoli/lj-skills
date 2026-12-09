#!/usr/bin/env python3
"""Blind Parallel 4-Lineage Multi-Search Framer & Query Hygiene Compiler (`lj-search` v4.0).

Zero third-party dependencies (Python stdlib only).
Executes truly independent, zero-shared-context framing across 4 heterogeneous model lineages:
  1. Primary    — Headless Agent CLI (`$LJ_AGENT_BIN`, `$LJ_MODEL_FAST`, or `--primary-frame`)
  2. Codex      — OpenAI Codex CLI (`$LJ_CODEX_MODEL`, `--ignore-user-config --ephemeral --sandbox read-only`)
  3. Grok       — Grok CLI (`$LJ_GROK_MODEL`; gracefully skipped if unavailable)
  4. OpenCode   — OpenCode CLI (`$LJ_OPENCODE_MODEL`, isolated read-only config, hard timeout)

Compiles merged, hygiene-cleaned, language-routed `query-plan.json` (default budget: 12–18 queries)
plus ready-to-paste CNKI / monograph retrieval cards, enforcing Privacy Gate 0.
"""
from __future__ import annotations

import argparse
import queue
import threading
import time
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from cpu_guard import recommended_io_workers
from deepseek_tools import JSONChatError, deepseek_json_chat, gemini_json_chat, grok_json_chat, openai_json_chat
from cli_runner import CLI_CANCEL_EVENT, DEFAULT_GROK_MODEL, log_stage_telemetry, run_grok_prompt, run_isolated_cli, run_opencode_prompt  # noqa: E402

DEAD_ZH_SUFFIX_RE = re.compile(r"(?:研究|分析|探讨|综述|初探|浅析|试论|考察|进展|现状)+$")
DEAD_EN_PREFIX_RE = re.compile(r"^(?:a\s+|the\s+)?(?:study|research|analysis|review|investigation|survey)\s+(?:of|on|into|about)\s+", re.IGNORECASE)
DEAD_EN_SUFFIX_RE = re.compile(r"\s+(?:study|research|analysis|studies)$", re.IGNORECASE)
DANGLING_EN_PREP_RE = re.compile(r"(?:^|\s)(?:of|on|in|for|to|into|about|with|from|by|as|at)$", re.IGNORECASE)

BARE_GENERIC_STOP = {
    "瓷器", "历史", "文化", "经济", "社会", "政策", "生态", "保护", "算法", "模型", "系统", "方法", "理论",
    "history", "culture", "policy", "ecology", "model", "method", "theory", "system", "data", "ceramic", "art",
}

DEFAULT_SOURCES_BY_LANG = {
    "en": ["openalex", "s2", "europepmc"],
    "zh": ["openalex", "crossref"],
    "fr": ["hal", "openalex"],
    "de": ["openalex", "hal"],
    "es": ["openalex", "crossref"],
    "ja": ["openalex", "crossref"],
    "ru": ["openalex", "crossref"],
    "sv": ["openalex", "crossref"],
    "no": ["openalex", "crossref"],
}


def build_blind_framing_prompt(topic: str, scope_hint: str = "", languages_hint: str = "") -> str:
    extra = []
    if scope_hint:
        extra.append(f"Scope / Focus: {scope_hint}")
    if languages_hint:
        extra.append(f"Suggested archival/research languages: {languages_hint}")
    extra_block = ("\n" + "\n".join(extra)) if extra else ""
    return (
        "Research framing only; do not edit files, run shell commands, or post messages.\n"
        "You are an independent senior scholar designing a 10-12 week syllabus AND an unlimited-budget "
        "multilingual research librarian. Independently map the topic below WITHOUT guessing citations.\n\n"
        f"Topic: {topic}{extra_block}\n\n"
        "Output ONLY a valid JSON object (no markdown fences, no commentary) with this exact schema:\n"
        "{\n"
        '  "coordinate_axes": ["5-8 core sub-themes, historical turns, or overturned intuitions"],\n'
        '  "regional_languages": ["ISO-639-1 codes where primary archives or flagship research live, e.g. en, zh, fr, ja"],\n'
        '  "queries": [\n'
        '    {\n'
        '      "phrases": ["2-4 concise searchable phrases (NO dead suffixes like 研究/study of; NO bare generic nouns)"],\n'
        '      "lang": "en|zh|fr|ja|de|es|ru|...",\n'
        '      "bucket": "A|B|C|genre",\n'
        '      "granularity": "macro|micro",\n'
        '      "family": "short_concept_slug",\n'
        '      "genre_hint": "article|book|dataset|primary|any",\n'
        '      "rationale": "1 short phrase why this angle matters"\n'
        '    }\n'
        "  ],\n"
        '  "cnki_terms": ["4-8 precise Chinese academic terms for CNKI/Wanfang"],\n'
        '  "book_or_primary_leads": ["3-6 canonical monograph titles or primary archive categories"],\n'
        '  "media_or_talk_leads": ["3-6 iconic master interviews, Nobel lectures, podcasts, or seminal essays"]\n'
        "}\n"
        "Bucket rules: A=canonical nomenclature; B=cross-disciplinary/historical aliases + concrete named micro-entities; "
        "C=counter-evidence, null results, failures, critiques; genre=monographs/datasets/primary sources.\n"
        "Provide 8-14 diverse, high-information queries spanning the relevant regional languages."
    )


def clean_search_phrase(phrase: str, topic_anchor: str = "") -> str:
    """Apply EP27 query hygiene: strip dead meta-suffixes and guard bare generic nouns."""
    s = unicodedata.normalize("NFKC", (phrase or "").strip())
    s = re.sub(r"\s+", " ", s).strip(" \"'“”‘’.,;:")
    if not s:
        return ""
    s = DEAD_EN_PREFIX_RE.sub("", s).strip()
    cand_en = DEAD_EN_SUFFIX_RE.sub("", s).strip()
    if cand_en and not DANGLING_EN_PREP_RE.search(cand_en) and len(cand_en.split()) >= 2:
        s = cand_en
    if re.search(r"[\u4e00-\u9fff]", s) and len(s) > 3:
        stripped = DEAD_ZH_SUFFIX_RE.sub("", s).strip()
        if len(stripped) >= 2:
            s = stripped
    low = s.lower()
    if low in BARE_GENERIC_STOP:
        anchor = (topic_anchor or "").strip()
        if anchor and anchor.lower() not in low:
            s = f"{anchor} {s}"
        else:
            return ""
    # Reject single ultra-short Latin tokens
    if re.fullmatch(r"[a-z0-9]{1,2}", low):
        return ""
    return s


def extract_json_object(raw_text: str) -> dict[str, Any] | None:
    if not raw_text:
        return None
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S | re.I)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _resolve_agy_bin() -> str | None:
    env_bin = os.environ.get("AGY_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "")
        cand = Path(os.environ.get("LJ_AGENT_BIN", ""))
        if cand.is_file():
            return str(cand)
    return shutil.which(os.environ.get("LJ_AGENT_CLI_NAME", "claude"))


def _resolve_opencode_bin() -> str | None:
    env_bin = os.environ.get("OPENCODE_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    if os.name == "nt":
        backup_dir = Path.home() / ".cache" / "opencode-cli-backup"
        pinned = backup_dir / "opencode-2.0.32-win-x64-baseline.exe"
        if pinned.is_file():
            return str(pinned)
        cmd = shutil.which("opencode.cmd")
        if cmd:
            cmd_dir = Path(cmd).resolve().parent
            for rel in (
                r"node_modules\@opencode\cli\bin\opencode.exe",
                r"node_modules\@opencode\cli\node_modules\@opencode\cli-windows-x64\bin\opencode.exe",
            ):
                p = cmd_dir / rel
                if p.is_file():
                    return str(p)
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            p = Path(appdata) / r"npm\node_modules\@opencode\cli\bin\opencode.exe"
            if p.is_file():
                return str(p)
    return shutil.which("opencode.exe") or shutil.which("opencode")


def _resolve_codex_cmd() -> list[str] | None:
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        js = Path(appdata) / "npm" / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        node = shutil.which("node.exe") or shutil.which("node")
        if js.is_file() and node:
            return [node, str(js)]
    c = shutil.which("codex.exe") or shutil.which("codex") or shutil.which("codex.cmd")
    return [c] if c else None


def _resolve_grokbot_cmd() -> list[str] | None:
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        for rel in (
            r"npm\node_modules\@grokbot\cli\bin\grokbot.js",
            r"npm\node_modules\grokbot\bin\grokbot.js",
        ):
            js = Path(appdata) / rel
            node = shutil.which("node.exe") or shutil.which("node")
            if js.is_file() and node:
                return [node, str(js)]
    g = shutil.which("grokbot.cmd") or shutil.which("grokbot")
    return [g] if g else None


_CLI_RUNNERS = (run_isolated_cli, run_opencode_prompt, run_grok_prompt)


def _valid_frame(frame):
    return isinstance(frame, dict) and isinstance(frame.get("queries"), list) and any(
        isinstance(query, dict) and isinstance(query.get("phrases"), list)
        and any(isinstance(phrase, str) and phrase.strip() for phrase in query["phrases"])
        for query in frame["queries"])


def _frame_lineage(lineage, prompt, timeout, runner, runner_args, api, key_env, model):
    start = time.monotonic()
    if api and os.environ.get(key_env, "").strip() and (run_isolated_cli, run_opencode_prompt, run_grok_prompt) == _CLI_RUNNERS:
        try:
            options = {"model": model} if model else {}
            frame = api("Return a single JSON object matching the user's framing schema.", prompt,
                        max_tokens=4096, timeout=min(timeout, 15), retries=0, **options)
            if _valid_frame(frame):
                return {"lineage": lineage, "model": model or lineage + "-rest", "status": "ok",
                        "elapsed_sec": time.monotonic() - start, "frame": frame}
        except JSONChatError:
            pass
    cancel = CLI_CANCEL_EVENT.get()
    elapsed = time.monotonic() - start
    if (cancel and cancel.is_set()) or elapsed >= timeout:
        return {"lineage": lineage, "model": model or "", "status": "timeout", "frame": None}
    return runner(*runner_args, max(1, int(timeout - elapsed)))


def _collect_frames(jobs, results, quorum_wait, timeout):
    """Daemon collectors let unresponsive integrations outlive only the result deadline."""
    todo, done = queue.Queue(), queue.Queue()
    cancel = threading.Event()
    start = time.monotonic()
    pending = set(jobs)
    for name, args in jobs.items():
        todo.put((name, args))

    def worker():
        CLI_CANCEL_EVENT.set(cancel)
        while not cancel.is_set():
            try:
                name, args = todo.get_nowait()
            except queue.Empty:
                return
            try:
                result = _frame_lineage(name, *args)
            except Exception:
                result = {"lineage": name, "status": "error", "error": "framing adapter failed", "frame": None}
            done.put((name, result))

    threads = []
    for _ in range(min(len(jobs), recommended_io_workers())):
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        threads.append(thread)
    enough = False
    try:
        while pending:
            enough = sum(r.get("status") == "ok" and _valid_frame(r.get("frame")) for r in results) >= 2
            stop_at = start + min(timeout, quorum_wait if enough else timeout)
            try:
                name, result = done.get(timeout=max(0, stop_at - time.monotonic()))
            except queue.Empty:
                break
            pending.remove(name)
            results.append(result)
    finally:
        cancel.set()
        # Give owned CLI groups a short opportunity to observe cancellation.
        cleanup_deadline = time.monotonic() + 0.25
        for thread in threads:
            thread.join(timeout=max(0, cleanup_deadline - time.monotonic()))
    results.extend({"lineage": name, "status": "quorum-skipped" if enough else "timeout", "frame": None}
                   for name in sorted(pending))


def _run_hydrogen_framer(prompt: str, model: str, timeout_sec: int) -> dict[str, Any]:
    agy = _resolve_agy_bin()
    if not agy:
        return {"lineage": "hydrogen", "model": model, "status": "unavailable", "error": "agent CLI binary not found", "frame": None}
    res = run_isolated_cli([agy, "-p", "-m", model, prompt], timeout_sec=timeout_sec)
    frame = extract_json_object(res.get("stdout") or "")
    if res["returncode"] == 0 and frame:
        return {"lineage": "hydrogen", "model": model, "status": "ok", "elapsed_sec": res["elapsed_sec"], "frame": frame}
    if res.get("timed_out"):
        return {"lineage": "hydrogen", "model": model, "status": "timeout", "elapsed_sec": timeout_sec, "error": f"timeout>{timeout_sec}s", "frame": None}
    return {"lineage": "hydrogen", "model": model, "status": "error", "elapsed_sec": res["elapsed_sec"], "error": (res.get("stderr") or res.get("stdout") or f"exit={res['returncode']}")[:240], "frame": None}


def _run_codex_framer(prompt: str, model: str, effort: str, timeout_sec: int) -> dict[str, Any]:
    cmd_base = _resolve_codex_cmd()
    if not cmd_base:
        return {"lineage": "codex", "model": model, "status": "unavailable", "error": "codex CLI not found", "frame": None}
    cmd = [
        *cmd_base, "exec",
        "-m", model,
        "-c", f'model_reasoning_effort="{effort}"',
        "--ignore-user-config",
        "--ephemeral",
        "--sandbox", "read-only",
        "--skip-git-repo-check",
        "-",
    ]
    res = run_isolated_cli(cmd, timeout_sec=timeout_sec, stdin_text=prompt)
    frame = extract_json_object(res.get("stdout") or "")
    if res["returncode"] == 0 and frame:
        return {"lineage": "codex", "model": f"{model}·{effort}", "status": "ok", "elapsed_sec": res["elapsed_sec"], "frame": frame}
    if res.get("timed_out"):
        return {"lineage": "codex", "model": f"{model}·{effort}", "status": "timeout", "elapsed_sec": timeout_sec, "error": f"timeout>{timeout_sec}s", "frame": None}
    return {"lineage": "codex", "model": f"{model}·{effort}", "status": "error", "elapsed_sec": res["elapsed_sec"], "error": (res.get("stderr") or res.get("stdout") or f"exit={res['returncode']}")[:240], "frame": None}


def _run_grok_framer(prompt: str, bot_name: str, timeout_sec: int, grok_model: str = DEFAULT_GROK_MODEL) -> dict[str, Any]:
    # Prefer fast, zero-port-9333 headless `grok -p` (`effort=low`, tools stripped)
    g_res = run_grok_prompt(prompt, model=grok_model, effort="low", timeout_sec=timeout_sec, search_only=False)
    if g_res["status"] != "unavailable":
        frame = extract_json_object(g_res.get("text") or "")
        if g_res["ok"] and frame:
            return {"lineage": "grok", "model": f"{grok_model}·low", "status": "ok", "elapsed_sec": g_res["elapsed_sec"], "frame": frame}
        if g_res["status"] == "timeout":
            return {"lineage": "grok", "model": f"{grok_model}·low", "status": "timeout", "elapsed_sec": timeout_sec, "error": g_res["error"], "frame": None}
        return {"lineage": "grok", "model": f"{grok_model}·low", "status": "error", "elapsed_sec": g_res["elapsed_sec"], "error": g_res["error"], "frame": None}

    # Legacy fallback: Grok Bot desktop (`grokbot`, skipped cleanly if port 9333 closed)
    cmd_base = _resolve_grokbot_cmd()
    if not cmd_base:
        return {"lineage": "grok", "model": bot_name, "status": "unavailable", "error": "grok and grokbot CLIs not found", "frame": None}
    tmp_dir = Path(tempfile.mkdtemp(prefix="ljsearch_grok_"))
    try:
        probe = run_isolated_cli([*cmd_base, "bots"], timeout_sec=6, cwd=tmp_dir)
        if probe["returncode"] != 0:
            return {"lineage": "grok", "model": bot_name, "status": "skipped", "error": "Grok Bot desktop not running", "frame": None}
        pf = tmp_dir / "frame_prompt.txt"
        pf.write_text(prompt, encoding="utf-8")
        res = run_isolated_cli(
            [*cmd_base, "ask", bot_name, "--file", str(pf), "Read frame_prompt.txt and output ONLY the JSON object."],
            timeout_sec=timeout_sec,
            cwd=tmp_dir,
        )
        frame = extract_json_object(res.get("stdout") or "")
        if res["returncode"] == 0 and frame:
            return {"lineage": "grok", "model": bot_name, "status": "ok", "elapsed_sec": res["elapsed_sec"], "frame": frame}
        if res.get("timed_out"):
            return {"lineage": "grok", "model": bot_name, "status": "timeout", "elapsed_sec": timeout_sec, "error": f"timeout>{timeout_sec}s", "frame": None}
        return {"lineage": "grok", "model": bot_name, "status": "error", "elapsed_sec": res["elapsed_sec"], "error": (res.get("stderr") or res.get("stdout") or f"exit={res['returncode']}")[:240], "frame": None}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _run_deepseek_framer(prompt: str, model: str, timeout_sec: int) -> dict[str, Any]:
    ds_res = run_opencode_prompt(prompt, model=model, timeout_sec=timeout_sec, allow_websearch=False)
    if ds_res["status"] == "unavailable":
        return {"lineage": "deepseek", "model": model, "status": "unavailable", "error": ds_res["error"], "frame": None}
    frame = extract_json_object(ds_res.get("text") or "")
    if ds_res["ok"] and frame:
        return {"lineage": "deepseek", "model": model, "status": "ok", "elapsed_sec": ds_res["elapsed_sec"], "frame": frame}
    return {
        "lineage": "deepseek",
        "model": model,
        "status": ds_res["status"] if ds_res["status"] == "timeout" else "error",
        "elapsed_sec": ds_res["elapsed_sec"],
        "error": ds_res["error"] or "invalid JSON from deepseek",
        "frame": None,
    }


def _norm_key(text: str) -> str:
    s = unicodedata.normalize("NFKC", (text or "").lower())
    return " ".join(re.findall(r"[^\W_]+", s, re.UNICODE))


def build_cnki_advanced_queries(topic: str, cnki_terms: list[str]) -> list[dict[str, str]]:
    """Build ready-to-paste CNKI advanced search strings (SU=...) without any illegal scraping."""
    clean_terms = [t for t in dict.fromkeys(clean_search_phrase(x) for x in cnki_terms) if t and re.search(r"[\u4e00-\u9fff]", t)]
    if not clean_terms:
        zh_topic = clean_search_phrase(topic)
        if zh_topic and re.search(r"[\u4e00-\u9fff]", zh_topic):
            clean_terms = [zh_topic]
    if not clean_terms:
        return []
    primary = clean_terms[0]
    others = clean_terms[1:6]
    out = [
        {
            "label": "知网核心主题宽进式（SU 主题检索）",
            "syntax": " OR ".join(f"SU='{t}'" for t in clean_terms[:5]),
        }
    ]
    if others:
        out.append({
            "label": "知网聚焦交叉式（核心词 AND 细分机制）",
            "syntax": f"SU='{primary}' AND (" + " OR ".join(f"SU='{t}'" for t in others[:4]) + ")",
        })
    return out


def compile_query_plan(
    topic: str,
    framer_results: list[dict[str, Any]],
    *,
    max_queries: int = 18,
    include_aminer: bool = False,
    include_deepseek_search: bool = False,
) -> dict[str, Any]:
    """Merge independent blind frames with hygiene cleaning, lineage attribution, and balanced stratum budget."""
    axes: list[dict[str, Any]] = []
    axes_seen: dict[str, dict[str, Any]] = {}
    langs_counter: dict[str, int] = {}
    cnki_terms: list[str] = []
    book_leads: list[str] = []

    merged_q: dict[tuple[str, str], dict[str, Any]] = {}
    topic_anchor = topic.split()[0] if topic else ""

    for fr in framer_results:
        lineage = fr.get("lineage", "unknown")
        frame = fr.get("frame")
        if not isinstance(frame, dict):
            continue
        for ax in frame.get("coordinate_axes") or []:
            ax_s = str(ax or "").strip()
            k = _norm_key(ax_s)
            if not k:
                continue
            if k in axes_seen:
                if lineage not in axes_seen[k]["framers"]:
                    axes_seen[k]["framers"].append(lineage)
            else:
                rec = {"axis": ax_s, "framers": [lineage]}
                axes_seen[k] = rec
                axes.append(rec)

        for lg in frame.get("regional_languages") or []:
            lc = str(lg or "").strip().lower()[:5]
            if lc:
                langs_counter[lc] = langs_counter.get(lc, 0) + 1

        for ct in frame.get("cnki_terms") or []:
            cs = clean_search_phrase(str(ct or ""))
            if cs and cs not in cnki_terms:
                cnki_terms.append(cs)

        for bl in frame.get("book_or_primary_leads") or []:
            bs = str(bl or "").strip()
            if bs and bs not in book_leads:
                book_leads.append(bs)

        for q in frame.get("queries") or []:
            if not isinstance(q, dict):
                continue
            lang = (str(q.get("lang") or "en").strip().lower())[:5] or "en"
            bucket = str(q.get("bucket") or "A").strip().upper()
            if bucket not in ("A", "B", "C", "GENRE"):
                bucket = "A"
            gran = str(q.get("granularity") or "macro").strip().lower()
            if gran not in ("macro", "micro"):
                gran = "macro"
            genre_hint = str(q.get("genre_hint") or "any").strip().lower()
            raw_phrases = q.get("phrases") or ([q.get("query")] if q.get("query") else [])
            cleaned = [clean_search_phrase(str(p), topic_anchor=topic_anchor) for p in raw_phrases]
            cleaned = [p for p in dict.fromkeys(cleaned) if p]
            if not cleaned:
                continue
            if lang == "zh":
                for p in cleaned:
                    if p not in cnki_terms:
                        cnki_terms.append(p)
            fam = re.sub(r"[^a-z0-9_-]+", "_", str(q.get("family") or "").lower()).strip("_")
            if not fam:
                fam = _norm_key(cleaned[0]).replace(" ", "_")[:24] or "core"
            key = (lang, _norm_key(cleaned[0]))
            if key in merged_q:
                entry = merged_q[key]
                if lineage not in entry["framers"]:
                    entry["framers"].append(lineage)
                for p in cleaned:
                    if p not in entry["phrases"] and len(entry["phrases"]) < 4:
                        entry["phrases"].append(p)
            else:
                target_srcs = list(DEFAULT_SOURCES_BY_LANG.get(lang, ["openalex", "crossref"]))
                if genre_hint == "book" and "doab" not in target_srcs:
                    target_srcs.append("doab")
                elif genre_hint == "dataset" and "datacite" not in target_srcs:
                    target_srcs.append("datacite")
                if lang == "zh" and include_aminer and "aminer" not in target_srcs:
                    target_srcs.append("aminer")
                if include_deepseek_search and (lang == "zh" or bucket == "C" or genre_hint == "primary") and "deepseek" not in target_srcs:
                    target_srcs.append("deepseek")
                merged_q[key] = {
                    "phrases": cleaned[:4],
                    "lang": lang,
                    "bucket": bucket,
                    "granularity": gran,
                    "family": f"{lang}:{fam}",
                    "genre_hint": genre_hint,
                    "rationale": str(q.get("rationale") or "").strip()[:140],
                    "framers": [lineage],
                    "target_sources": target_srcs,
                }

    all_entries = list(merged_q.values())
    # Stratified selection: guarantee non-English, Bucket C (counter-evidence), and micro/genre representation!
    selected: list[dict[str, Any]] = []
    used_ids: set[int] = set()

    def pick(predicate, cap: int) -> None:
        cands = [(i, e) for i, e in enumerate(all_entries) if i not in used_ids and predicate(e)]
        cands.sort(key=lambda pair: (len(pair[1]["framers"]), pair[1]["granularity"] == "micro"), reverse=True)
        for i, e in cands[:cap]:
            if len(selected) >= max_queries:
                return
            used_ids.add(i)
            selected.append(e)

    # 1. At least 2 counter-evidence (Bucket C)
    pick(lambda e: e["bucket"] == "C", max(2, max_queries // 5))
    # 2. At least 1 per non-English language present
    non_en_langs = sorted({e["lang"] for e in all_entries if e["lang"] != "en"})
    for nl in non_en_langs:
        pick(lambda e, _l=nl: e["lang"] == _l, max(2, max_queries // max(3, len(non_en_langs) + 2)))
    # 3. Genre (books/datasets) & Bucket B (cross-disciplinary/micro)
    pick(lambda e: e["bucket"] == "GENRE" or e["genre_hint"] in ("book", "dataset"), 2)
    pick(lambda e: e["bucket"] == "B", max(3, max_queries // 3))
    # 4. Fill remaining slots by multi-framer consensus + diversity
    pick(lambda e: True, max_queries)

    for idx, entry in enumerate(selected, 1):
        entry["query_id"] = f"Q{idx:02d}"

    return {
        "schema_version": "lj-query-plan/v4",
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "topic": topic,
        "framers": [
            {
                "lineage": r.get("lineage"),
                "model": r.get("model"),
                "status": r.get("status"),
                "elapsed_sec": r.get("elapsed_sec"),
                "error": r.get("error", ""),
            }
            for r in framer_results
        ],
        "regional_languages": sorted(langs_counter.keys(), key=lambda x: langs_counter[x], reverse=True),
        "coordinate_axes": sorted(axes, key=lambda a: len(a["framers"]), reverse=True)[:12],
        "queries": selected,
        "cnki_queries": build_cnki_advanced_queries(topic, cnki_terms),
        "cnki_terms": cnki_terms[:16],
        "book_or_primary_leads": book_leads[:10],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Blind 4-lineage Multi-Search framer & query hygiene compiler (`lj-search` v4.0).")
    ap.add_argument("--topic", required=True, help="Research topic or core question")
    ap.add_argument("--scope", default="", help="Optional scope / discipline focus hint")
    ap.add_argument("--languages", default="", help="Optional regional archival languages hint (e.g. 'en,zh,fr')")
    ap.add_argument("--privacy", choices=["private", "lab-internal", "public-candidate", "published"], default="lab-internal")
    ap.add_argument("--allow-desensitized-concepts", action="store_true", help="Allow desensitized generic concepts when --privacy private")
    ap.add_argument("--primary-frame", default="", help="Optional path to pre-generated JSON frame from current active primary session")
    ap.add_argument("--lineages", default="hydrogen,codex,grok,deepseek", help="Comma-separated blind lineages to run in parallel")
    ap.add_argument("--hydrogen-model", default=os.environ.get("LJ_MODEL_FAST", "gemini-2.5-flash"), help="Headless agent CLI model ID ($LJ_MODEL_FAST)")
    ap.add_argument("--codex-model", default=os.environ.get("LJ_CODEX_MODEL", "o3-mini"), help="Codex model ID (default: $LJ_CODEX_MODEL)")
    ap.add_argument("--codex-effort", default="medium", help="Codex reasoning effort (default: medium)")
    ap.add_argument("--grok-bot", default=os.environ.get("LJ_GROK_BOT", "ResearchCheck"), help="Grok Bot target name")
    ap.add_argument("--deepseek-model", default=os.environ.get("LJ_OPENCODE_MODEL", "deepseek/deepseek-chat"), help="OpenCode CLI model ID ($LJ_OPENCODE_MODEL)")
    ap.add_argument("--timeout", type=int, default=55, help="Hard per-lineage timeout in seconds (default: 55)")
    ap.add_argument("--quorum-wait", type=float, default=18, help="Stop waiting for stragglers after this many seconds if two frames are valid")
    ap.add_argument("--max-queries", type=int, default=18, help="Max bounded executable queries in plan (default: 18)")
    ap.add_argument("--out", required=True, help="Output path for compiled query-plan.json")
    args = ap.parse_args(argv)

    if args.privacy == "private" and not args.allow_desensitized_concepts:
        ap.error("Privacy Gate 0: --privacy private forbids sending raw topics to external framing models. Desensitize topic and pass --allow-desensitized-concepts or supply --primary-frame with --lineages primary.")

    prompt = build_blind_framing_prompt(args.topic, scope_hint=args.scope, languages_hint=args.languages)
    requested = [x.strip().lower() for x in args.lineages.split(",") if x.strip()]
    results: list[dict[str, Any]] = []

    if args.primary_frame and Path(args.primary_frame).is_file():
        pframe = json.loads(Path(args.primary_frame).read_text(encoding="utf-8-sig"))
        results.append({"lineage": "hydrogen", "model": "active-session", "status": "ok", "elapsed_sec": 0.0, "frame": pframe})
        requested = [x for x in requested if x != "hydrogen"]

    if args.timeout <= 0 or args.quorum_wait < 0:
        ap.error("--timeout must be positive and --quorum-wait cannot be negative")
    adapters = {
        "hydrogen": (_run_hydrogen_framer, (prompt, args.hydrogen_model), gemini_json_chat,
                     "GEMINI_API_KEY", args.hydrogen_model),
        "codex": (_run_codex_framer, (prompt, args.codex_model, args.codex_effort), openai_json_chat,
                  "OPENAI_API_KEY", os.environ.get("LJ_OPENAI_MODEL")),
        "deepseek": (_run_deepseek_framer, (prompt, args.deepseek_model), deepseek_json_chat,
                     "DEEPSEEK_API_KEY", os.environ.get("LJ_DEEPSEEK_MODEL")),
        "grok": (_run_grok_framer, (prompt, args.grok_bot), grok_json_chat,
                 "XAI_API_KEY", os.environ.get("LJ_GROK_REST_MODEL")),
    }
    jobs = {name: (prompt, args.timeout, *adapters[name]) for name in requested if name in adapters}
    _collect_frames(jobs, results, args.quorum_wait, args.timeout)

    # Deterministic order: hydrogen, codex, grok, deepseek
    order_rank = {"hydrogen": 0, "codex": 1, "grok": 2, "deepseek": 3}
    results.sort(key=lambda r: order_rank.get(r.get("lineage", ""), 9))

    plan = compile_query_plan(
        args.topic,
        results,
        max_queries=args.max_queries,
        include_aminer=bool(os.environ.get("AMINER_API_KEY", "").strip()),
        include_deepseek_search=bool(os.environ.get("DEEPSEEK_API_KEY", "").strip()) and args.privacy != "private",
    )
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for r in results:
        log_stage_telemetry(
            out_p.parent,
            stage="multi-frame",
            engine=str(r.get("lineage") or "unknown"),
            model=str(r.get("model") or ""),
            status=str(r.get("status") or "unknown"),
            elapsed_sec=float(r.get("elapsed_sec") or 0.0),
            items_count=len((r.get("frame") or {}).get("queries") or []),
        )

    status_bits = " | ".join(f"{r['lineage']}:{r['status']}" for r in results)
    print(f"Multi-Search Plan -> {out_p} ({len(plan['queries'])} queries, langs={plan['regional_languages']}) [{status_bits}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
