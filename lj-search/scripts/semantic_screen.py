#!/usr/bin/env python3
"""LLM-as-Judge Batch Semantic Screener & Facet Classifier (`lj-search` v6.0).

Zero third-party dependencies (Python stdlib only).
Replaces fragile pure-lexical regex triage with Deep-Research-grade semantic screening:
  - Scores every candidate (0-3) on whether it ACTUALLY answers the research question
    (explicitly distinguishing meta-methodology from narrow object-level subfield question lists
    and off-topic high-citation co-citation neighbors).
  - Assigns a clean semantic facet (`meta_theory`, `monograph`, `master_interview`,
    `empirical_scisci`, `ai_frontier`, `zh_context`, `off_topic`) and a <=16-char Chinese rationale.
  - Uses `_shared/cli_runner.py` (temp-file IO + Windows Job Object kill + strict read-only
    permissions) with batch-ID isolation and an automatic OpenCode circuit breaker to headless agent CLI.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from cli_runner import log_stage_telemetry, resolve_opencode_bin, run_isolated_cli, run_opencode_prompt  # noqa: E402


def _resolve_opencode_bin() -> str | None:
    oc, _ = resolve_opencode_bin(prefer_baseline=True)
    return oc


def _resolve_agy_bin() -> str | None:
    env_bin = os.environ.get("AGY_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    if os.name == "nt":
        cand = Path(os.environ.get("LJ_AGENT_BIN", ""))
        if cand.is_file():
            return str(cand)
    return shutil.which(os.environ.get("LJ_AGENT_CLI_NAME", "claude"))


def _extract_json_payload(raw_text: str) -> dict[str, Any] | None:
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


def build_screening_prompt(topic: str, scope_hint: str, batch: list[dict[str, Any]]) -> str:
    lines = []
    for item in batch:
        idx = item["idx"]
        wt = item.get("work_type") or "article"
        yr = item.get("year") or "-"
        cites = item.get("cited_by_count") or 0
        loc = "LOCAL" if item.get("in_local_corpus") else "EXT"
        title = re.sub(r"\s+", " ", (item.get("title") or "").strip())[:170]
        venue = re.sub(r"\s+", " ", (item.get("venue") or "").strip())[:60]
        au = ", ".join((item.get("authors") or [])[:2])[:50]
        snip = re.sub(r"\s+", " ", (item.get("abstract_snippet") or "").strip())[:180]
        lines.append(f"[{idx}] ({loc}|{wt}|{yr}|{cites}c) {title} — {au} ({venue}) :: {snip}")
    items_block = "\n".join(lines)
    scope_line = f"\nScope / Intent: {scope_hint}" if scope_hint else ""
    return (
        "Verification & relevance scoring only; do not run tools or edit files.\n"
        f"Research Question / Topic: {topic}{scope_line}\n\n"
        "You are a ruthless, first-principles scientific editor screening candidate sources for a definitive research dossier.\n"
        "Score EVERY item ID below on a strict 0-3 relevance AND epistemic-weight rubric:\n"
        "  3 = FIRST-PRINCIPLES / CANONICAL / HIGH-VALIDITY CORE HIT: Foundational theory/invariant (causal, statistical, "
        "information-theoretic, cognitive), primary archival/code record of authentic scientific practice, classic monograph, "
        "or high-ecological-validity empirical study on real practitioners directly answering the core question.\n"
        "  2 = STRONG SUPPORTING MECHANISM / COUNTEREXAMPLE: Rigorous methodology, failure-boundary evidence, institutional/SciSci "
        "analysis, or substantive AI capability/benchmark study with clear scientific transfer.\n"
        "  1 = MARGINAL OR LOW-ECOLOGICAL-VALIDITY TRIVIA (CAP AT 1 — DO NOT SCORE 2 OR 3): Tangentially related works, OR "
        "surface-matched micro-studies with weak transfer to real scientific craft (e.g., short middle/high-school reading tasks, "
        "generic mobile news-skimming surveys, tiny 30-min toy UI widget demos without deep theoretical mechanism, or pedantic edge cases).\n"
        "  0 = OFF-TOPIC NOISE (MUST EXCLUDE): Includes (a) keyword collisions in unrelated fields, "
        "(b) narrow object-level lists of questions inside one tiny subfield when the topic is meta-level "
        "(e.g. 'research questions in subterranean biology', 'weed ecology horizon scan', 'seismic prediction' "
        "do NOT answer 'how to ask a good scientific question'), (c) unrelated high-citation co-citation "
        "neighbors (e.g. 'Theory of the firm', 'SEM two-step approach'), and (d) unrelated movies/religion/parenting podcasts.\n\n"
        "Also assign each item one facet from:\n"
        "  meta_theory | monograph | master_interview | empirical_scisci | ai_frontier | zh_context | off_topic\n"
        "And a crisp Chinese reason (<= 16 Chinese chars).\n\n"
        "Return ONLY valid JSON (no markdown fences, no prose):\n"
        '{"scores": [{"id": 0, "score": 3, "facet": "monograph", "reason": "经典科研选题方法专著"}]}\n\n'
        f"Items to score:\n{items_block}\n"
    )


def _filter_valid_batch_rows(parsed: dict[str, Any] | None, valid_ids: set[int]) -> list[dict[str, Any]]:
    """Enforce strict batch-ID isolation: reject non-ASCII digits and IDs outside `valid_ids`."""
    if not parsed or not isinstance(parsed.get("scores"), list):
        return []
    seen_ids: set[int] = set()
    clean_rows: list[dict[str, Any]] = []
    for row in parsed["scores"]:
        if not isinstance(row, dict):
            continue
        raw_id = row.get("id")
        if isinstance(raw_id, bool):
            continue
        if isinstance(raw_id, int):
            rid = raw_id
        elif isinstance(raw_id, str) and re.fullmatch(r"[0-9]+", raw_id.strip()):
            rid = int(raw_id.strip())
        else:
            continue
        if rid not in valid_ids or rid in seen_ids:
            continue
        seen_ids.add(rid)
        clean_rows.append({**row, "id": rid})
    return clean_rows


def _run_llm_batch(prompt: str, model: str, backend: str, timeout: int) -> tuple[dict[str, Any] | None, str]:
    if backend == "opencode":
        oc_res = run_opencode_prompt(prompt, model=model, timeout_sec=timeout, allow_websearch=False)
        if not oc_res["ok"]:
            return None, oc_res["error"] or oc_res["status"]
        parsed = _extract_json_payload(oc_res["text"])
        if parsed and isinstance(parsed.get("scores"), list):
            return parsed, "ok"
        return None, "invalid JSON from opencode"

    agy = _resolve_agy_bin()
    if not agy:
        return None, "agent CLI binary not found"
    cmd = [agy, f"-p={prompt}", "--model", model, "--mode", "plan", "--disable-slash-commands", "--output-format", "text", "--sandbox"]
    res = run_isolated_cli(cmd, timeout_sec=timeout)
    if res["returncode"] == 0:
        parsed = _extract_json_payload(res.get("stdout") or "")
        if parsed and isinstance(parsed.get("scores"), list):
            return parsed, "ok"
        return None, "invalid JSON from agent CLI"
    if res.get("timed_out"):
        return None, f"timeout({timeout}s)"
    return None, (res.get("stderr") or res.get("stdout") or f"exit={res['returncode']}")[:180]


def screen_records(
    records: list[dict[str, Any]],
    topic: str,
    scope_hint: str = "",
    batch_size: int = 25,
    max_items: int = 225,
    timeout: int = 60,
    opencode_model: str = os.environ.get("LJ_OPENCODE_MODEL", "deepseek/deepseek-chat"),
    agy_model: str = os.environ.get("LJ_MODEL_FAST", "gemini-2.5-flash"),
) -> dict[str, Any]:
    """Run parallel LLM-as-Judge batches over candidate records and update them in place."""
    candidates: list[dict[str, Any]] = []
    for idx, r in enumerate(records):
        if r.get("is_retracted"):
            continue
        if r.get("is_noise") and not r.get("in_local_corpus"):
            continue
        item = dict(r)
        item["idx"] = idx
        candidates.append(item)

    def _priority(it: dict[str, Any]) -> tuple[int, float, int]:
        rts = it.get("routes") or []
        tier_boost = 1 if (
            it.get("in_local_corpus")
            or any(rt.startswith(("deep-research:", "web:", "openalex:seed", "openlibrary:", "itunes:")) for rt in rts)
        ) else 0
        return (tier_boost, float(it.get("rrf_score") or 0.0), int(it.get("cited_by_count") or 0))

    candidates.sort(key=_priority, reverse=True)
    to_score = candidates[:max_items]
    batches = [to_score[i : i + batch_size] for i in range(0, len(to_score), batch_size)]
    opencode_tripped = threading.Event()

    def _exec_batch(bi: int, b: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
        prompt = build_screening_prompt(topic, scope_hint, b)
        valid_ids = {int(it["idx"]) for it in b}
        min_expected = max(1, len(b) // 2)
        partial_oc_rows: list[dict[str, Any]] = []

        if not opencode_tripped.is_set():
            parsed, status = _run_llm_batch(prompt, opencode_model, "opencode", timeout)
            valid_rows = _filter_valid_batch_rows(parsed, valid_ids)
            if len(valid_rows) >= min_expected:
                return valid_rows, f"opencode:{status}"
            partial_oc_rows = valid_rows
            opencode_tripped.set()
            sys.stderr.write(f"[semantic_screen] batch {bi} opencode degraded ({status}, valid={len(valid_rows)}/{len(b)}) -> {agy_model}\n")

        parsed, status = _run_llm_batch(prompt, agy_model, "agy", timeout)
        valid_rows = _filter_valid_batch_rows(parsed, valid_ids)
        if valid_rows:
            return valid_rows, f"agy:{status}"
        if partial_oc_rows:
            return partial_oc_rows, "opencode:partial"
        sys.stderr.write(f"[semantic_screen] batch {bi} FAILED ({status})\n")
        return [], status

    scored_map: dict[int, dict[str, Any]] = {}
    batch_statuses: list[str] = []
    if batches:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(batches))) as ex:
            futs = [ex.submit(_exec_batch, i, b) for i, b in enumerate(batches)]
            for fut in concurrent.futures.as_completed(futs):
                rows, st = fut.result()
                batch_statuses.append(st)
                for row in rows:
                    scored_map[int(row["id"])] = row

    counts = {0: 0, 1: 0, 2: 0, 3: 0}
    for idx, row in scored_map.items():
        if 0 <= idx < len(records):
            r = records[idx]
            try:
                sc = max(0, min(3, int(row.get("score", 1))))
            except (TypeError, ValueError):
                sc = 1
            facet = str(row.get("facet") or "off_topic").strip()
            reason = str(row.get("reason") or "").strip()[:40]
            r["semantic_score"] = sc
            r["semantic_facet"] = facet
            r["semantic_reason"] = reason
            r["relevance_score"] = sc
            if sc == 0:
                r["is_noise"] = True
                r["is_blindspot_gem"] = False
            else:
                r["is_noise"] = False
                if sc == 1:
                    r["is_blindspot_gem"] = False
            counts[sc] += 1

    return {
        "screened_count": len(scored_map),
        "batches": len(batches),
        "batch_statuses": batch_statuses,
        "score_distribution": counts,
    }


def main(argv: list[str] | None = None) -> int:
    t0 = time.monotonic()
    ap = argparse.ArgumentParser(description="LLM-as-Judge batch semantic screener (`lj-search` v6.0).")
    ap.add_argument("--ledger", required=True, type=Path, help="Input discovery-ledger.json")
    ap.add_argument("--out", default="", help="Output path (defaults to overwriting --ledger)")
    ap.add_argument("--topic", default="", help="Override topic/research question")
    ap.add_argument("--scope", default="", help="Explicit scope/exclusion guidance for the semantic judge")
    ap.add_argument("--batch-size", type=int, default=25)
    ap.add_argument("--max-items", type=int, default=225)
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--manifest-out", default="", help="Optional: re-export noise-free lj-fetch manifest.json after screening")
    ap.add_argument("--media-manifest-out", default="", help="Optional: re-export noise-free lj-fetch (Track B) media-manifest.json after screening")
    args = ap.parse_args(argv)

    payload = json.loads(args.ledger.read_text(encoding="utf-8-sig"))
    topic = args.topic or payload.get("query") or ""
    if not topic:
        ap.error("No topic found in ledger; pass --topic.")
    results = payload.get("results") or []
    summary = screen_records(
        results,
        topic=topic,
        scope_hint=args.scope,
        batch_size=args.batch_size,
        max_items=args.max_items,
        timeout=args.timeout,
    )
    payload["semantic_screening"] = summary
    out_p = Path(args.out) if args.out else args.ledger
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=out_p.parent, prefix=".ledger-", suffix=".tmp", delete=False) as tf:
        tf.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        tmp_ledger = tf.name
    os.replace(tmp_ledger, out_p)

    if args.manifest_out or args.media_manifest_out:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import discover_sources  # noqa: E402
        if args.manifest_out:
            mp = Path(args.manifest_out)
            mp.parent.mkdir(parents=True, exist_ok=True)
            mp.write_text(json.dumps(discover_sources.build_fetch_manifest(results), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.media_manifest_out:
            mmp = Path(args.media_manifest_out)
            mmp.parent.mkdir(parents=True, exist_ok=True)
            mmp.write_text(json.dumps(discover_sources.build_media_manifest(results), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    log_stage_telemetry(
        out_p.parent,
        stage="semantic-screen",
        engine="llm-judge",
        model="opencode|agent-cli",
        status="ok" if summary["screened_count"] > 0 or not results else "empty",
        elapsed_sec=time.monotonic() - t0,
        items_count=summary["screened_count"],
    )
    print(f"Semantic screening complete -> {out_p} (screened={summary['screened_count']}, dist={summary['score_distribution']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
