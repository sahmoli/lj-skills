#!/usr/bin/env python3
"""Compile supplied query frames locally. Optional processors require separate permission."""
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
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.policy import PUBLIC, boundary, external_args, public_json, require_external
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from cpu_guard import recommended_io_workers
sys.path.insert(0, str(Path(__file__).resolve().parent))
from provider_tools import JSONChatError, deepseek_json_chat, gemini_json_chat, grok_json_chat, openai_json_chat
from cli_runner import (CLI_CANCEL_EVENT, log_stage_telemetry, run_agy_prompt, run_grok_prompt,
                        run_isolated_cli, run_opencode_prompt)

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


def _valid_frame(frame):
    return isinstance(frame, dict) and isinstance(frame.get("queries"), list) and any(
        isinstance(query, dict) and isinstance(query.get("phrases"), list)
        and any(isinstance(phrase, str) and phrase.strip() for phrase in query["phrases"])
        for query in frame["queries"])


def _frame_lineage(lineage, prompt, timeout, model, effort):
    """No re-routing. Application errors and arbitrary provider output are not telemetry."""
    start = time.monotonic()
    meta = dict(lineage=lineage, model=model, status="unavailable", frame=None)
    rest = {"openai": openai_json_chat, "deepseek": deepseek_json_chat,
            "gemini": gemini_json_chat, "xai": grok_json_chat}
    if lineage in rest:
        try:
            frame = rest[lineage]("Return a single JSON object matching the requested framing schema.",
                                  prompt, model=model, max_tokens=4096, timeout=timeout, retries=0)
        except JSONChatError:
            return meta
    elif lineage == "codex":
        executable = shutil.which("codex")
        if not executable:
            return meta
        cmd = [executable, "exec", "-m", model, "-c", f'model_reasoning_effort="{effort}"',
               "--ignore-user-config", "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check", "-"]
        result = run_isolated_cli(cmd, timeout_sec=timeout, stdin_text=prompt)
        frame = extract_json_object(result["stdout"]) if result["returncode"] == 0 else None
    else:
        run = {"agent": run_agy_prompt, "grok": run_grok_prompt, "opencode": run_opencode_prompt}[lineage]
        result = run(prompt, model=model, timeout_sec=timeout)
        if not result["ok"]:
            return {**meta, "status": result["status"]}
        frame = extract_json_object(result["text"])
    if not _valid_frame(frame):
        return {**meta, "status": "invalid"}
    return {**meta, "frame": frame, "status": "ok", "elapsed_sec": time.monotonic() - start}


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


@boundary
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Independent query frame compiler (`lj-search` v4.0).")
    ap.add_argument("--topic", required=True, help="Research topic or core question")
    ap.add_argument("--scope", default="", help="Optional scope / discipline focus hint")
    ap.add_argument("--languages", default="", help="Optional regional archival languages hint (e.g. 'en,zh,fr')")
    ap.add_argument("--primary-frame", default="", help="Optional path to pre-generated JSON frame from current active primary session")
    ap.add_argument("--lineages", default="primary", help="Comma-separated processor names. Default: local primary frame")
    model_env = {"agent": "LJ_MODEL_FAST", "codex": "LJ_CODEX_MODEL", "grok": "LJ_GROK_MODEL",
                 "opencode": "LJ_OPENCODE_MODEL", "deepseek": "LJ_DEEPSEEK_MODEL",
                 "openai": "LJ_OPENAI_MODEL", "gemini": "LJ_GEMINI_MODEL", "xai": "LJ_GROK_REST_MODEL"}
    for adapter, variable in model_env.items():
        ap.add_argument(f"--{adapter}-model", default=os.environ.get(variable, ""), help=variable)
    ap.add_argument("--codex-effort", choices=("low", "medium", "high"), default="medium")
    ap.add_argument("--timeout", type=int, default=55, help="Hard per-lineage timeout in seconds (default: 55)")
    ap.add_argument("--quorum-wait", type=float, default=18, help="Stop waiting for stragglers after this many seconds if two frames are valid")
    ap.add_argument("--max-queries", type=int, default=18, help="Max bounded executable queries in plan (default: 18)")
    ap.add_argument("--out", required=True, help="Output path for compiled query-plan.json")
    external_args(ap, agents=True)
    args = ap.parse_args(argv)

    prompt = build_blind_framing_prompt(args.topic, scope_hint=args.scope, languages_hint=args.languages)
    requested = [x.strip().lower() for x in args.lineages.split(",") if x.strip()]
    results: list[dict[str, Any]] = []

    remote = [x for x in requested if x != "primary"]
    if remote:
        require_external(args, agent=True)
    elif not args.primary_frame:
        ap.error("a primary frame or an external adapter is required")
    if args.primary_frame:
        raw = Path(args.primary_frame).read_bytes()
        pframe = public_json(raw) if remote or args.privacy in PUBLIC else json.loads(raw)
        results.append({"lineage": "primary", "model": "active-session", "status": "ok", "elapsed_sec": 0.0, "frame": pframe})

    if args.timeout <= 0 or args.quorum_wait < 0:
        ap.error("--timeout must be positive and --quorum-wait cannot be negative")
    if len(set(requested)) != len(requested) or set(remote) - model_env.keys():
        ap.error("unknown or duplicate processor")
    jobs = {}
    for name in remote:
        model = getattr(args, f"{name}_model")
        if not model:
            ap.error(f"supply --{name}-model or set {model_env[name]}")
        jobs[name] = (prompt, args.timeout, model, args.codex_effort)
    _collect_frames(jobs, results, args.quorum_wait, args.timeout)
    results.sort(key=lambda row: row.get("lineage", ""))
    if not any(_valid_frame(row.get("frame")) for row in results):
        print("No usable frames", file=sys.stderr)
        return 11

    plan = compile_query_plan(
        args.topic,
        results,
        max_queries=args.max_queries,
        include_aminer=bool(os.environ.get("AMINER_API_KEY", "").strip()),
        include_deepseek_search="deepseek" in remote and bool(os.environ.get("DEEPSEEK_API_KEY", "").strip()),
    )
    plan["privacy"] = args.privacy
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    from _lj.store import atomic_write
    try:
        atomic_write(out_p, json.dumps(plan, ensure_ascii=False, indent=2) + "\n", "missing")
    except RuntimeError:
        print("CAS 409: choose a new plan path", file=sys.stderr)
        return 49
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
