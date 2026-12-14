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
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.policy import Denied, boundary, check_payload, external_args, public_json, require_external
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from cpu_guard import recommended_io_workers
from deepseek_tools import JSONChatError, deepseek_json_chat, gemini_json_chat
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


def _screening_items(batch: list[dict[str, Any]]) -> str:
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
    return "Items to score:\n" + "\n".join(lines) + "\n"


def _screening_system(topic: str, scope_hint: str) -> str:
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
    )


def build_screening_prompt(topic: str, scope_hint: str, batch: list[dict[str, Any]]) -> str:
    return _screening_system(topic, scope_hint) + _screening_items(batch)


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


_CLI_RUNNERS = (_run_llm_batch, run_opencode_prompt, run_isolated_cli)


def _checkpoint_key(item, context):
    identity = (item.get("work_cluster_id") or item.get("doi") or item.get("openalex_id")
                or item.get("arxiv_id") or item.get("source_url") or item.get("local_path")
                or item.get("slug") or [item.get("title"), item.get("year"), item.get("authors")])
    # Ignore ledger order but invalidate if evidence shown to the judge changes.
    evidence = _screening_items([{**item, "idx": 0}])
    return hashlib.sha256(json.dumps([context, identity, evidence], ensure_ascii=False).encode()).hexdigest()


def _load_checkpoint(handle):
    rows = {}
    while True:
        offset = handle.tell()
        line = handle.readline()
        if not line:
            return rows
        if not line.endswith(b"\n"):
            # A crash may leave the final append incomplete.
            handle.seek(offset)
            handle.truncate()
            return rows
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("key"), str) and isinstance(entry.get("row"), dict):
            rows[entry["key"]] = entry["row"]


def screen_records(
    records: list[dict[str, Any]],
    topic: str,
    scope_hint: str = "",
    batch_size: int | None = None,
    max_items: int | None = None,
    timeout: int = 60,
    opencode_model: str = os.environ.get("LJ_OPENCODE_MODEL", "deepseek/deepseek-chat"),
    agy_model: str = os.environ.get("LJ_MODEL_FAST", "gemini-2.5-flash"),
    *,
    mode: str = "exploratory",
    checkpoint: Path | None = None,
    workers: int | None = None,
    allow_rest: bool = True,
) -> dict[str, Any]:
    """Run parallel LLM-as-Judge batches over candidate records and update them in place."""
    check_payload(records)
    if any(r.get("in_local_corpus") or r.get("local_path") for r in records):
        raise Denied()
    rest = None
    rest_model = {}
    if allow_rest and (_run_llm_batch, run_opencode_prompt, run_isolated_cli) == _CLI_RUNNERS:
        if os.environ.get("DEEPSEEK_API_KEY", "").strip():
            rest = deepseek_json_chat
            if os.environ.get("LJ_DEEPSEEK_MODEL"):
                rest_model["model"] = os.environ["LJ_DEEPSEEK_MODEL"]
        elif os.environ.get("GEMINI_API_KEY", "").strip():
            rest = gemini_json_chat
            rest_model["model"] = agy_model
    if mode not in {"exploratory", "systematic"}:
        raise ValueError("invalid screening mode")
    if (batch_size is not None and batch_size < 1 or max_items is not None and max_items < 0
            or workers is not None and workers < 1):
        raise ValueError("batch size and workers must be positive and max items nonnegative")
    batch_size = 1 if mode == "systematic" else (batch_size or (10 if rest else 25))
    if max_items is None:
        max_items = 0 if mode == "systematic" else 225
    workers = workers or min(16 if rest else 4, recommended_io_workers())
    system = _screening_system(topic, scope_hint)
    context = hashlib.sha256((mode + "\n" + system).encode()).hexdigest()
    fatal = threading.Event()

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
    to_score = candidates[:max_items] if max_items else candidates
    opencode_tripped = threading.Event()

    def _exec_batch(bi: int, b: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
        user = _screening_items(b)
        prompt = system + user
        valid_ids = {int(it["idx"]) for it in b}
        if fatal.is_set():
            return [], "skipped"
        if rest:
            try:
                parsed = rest(system, user, timeout=timeout, max_tokens=1024, **rest_model)
            except JSONChatError as exc:
                if exc.status in (401, 402):
                    fatal.set()
                    return [], f"fatal:HTTP {exc.status}"
                return [], f"rest:{exc}"
            return _filter_valid_batch_rows(parsed, valid_ids), "rest:ok"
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
    handle = None
    try:
        keys = {}
        if checkpoint is not None:
            checkpoint = Path(checkpoint)
            checkpoint.parent.mkdir(parents=True, exist_ok=True)
            handle = checkpoint.open("a+b")
            handle.seek(0)
            previous = _load_checkpoint(handle)
            keys = {it["idx"]: _checkpoint_key(it, context) for it in to_score}
            scored_map.update({idx: {**previous[key], "id": idx} for idx, key in keys.items() if key in previous})
        resumed = len(scored_map)
        pending = [it for it in to_score if it["idx"] not in scored_map]
        batches = [pending[i:i + batch_size] for i in range(0, len(pending), batch_size)]
        if batches:
            last_fsync = time.monotonic()
            dirty_fsync = False
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(workers, len(batches))) as ex:
                    queue = iter(enumerate(batches))
                    active = {ex.submit(_exec_batch, i, b) for i, b in
                              [next(queue) for _ in range(min(workers, len(batches)))]}
                    while active:
                        done, active = concurrent.futures.wait(active, return_when=concurrent.futures.FIRST_COMPLETED)
                        for fut in done:
                            rows, status = fut.result()
                            batch_statuses.append(status)
                            for row in rows:
                                idx = row["id"]
                                scored_map[idx] = row
                                if handle is not None:
                                    handle.write((json.dumps({"key": keys[idx], "row": row}, ensure_ascii=False)
                                                  + "\n").encode("utf-8"))
                            if handle is not None and rows:
                                handle.flush()
                                dirty_fsync = True
                                now_s = time.monotonic()
                                if now_s - last_fsync >= 2.0:
                                    os.fsync(handle.fileno())
                                    last_fsync = now_s
                                    dirty_fsync = False
                            if not fatal.is_set() and (job := next(queue, None)) is not None:
                                active.add(ex.submit(_exec_batch, *job))
            finally:
                if handle is not None and dirty_fsync:
                    handle.flush()
                    os.fsync(handle.fileno())
    finally:
        if handle is not None:
            handle.close()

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
        "batches": len(batch_statuses),
        "resumed_count": resumed,
        "fatal_error": next((st for st in batch_statuses if st.startswith("fatal:")), None),
        "batch_statuses": batch_statuses,
        "score_distribution": counts,
    }


@boundary
def main(argv: list[str] | None = None) -> int:
    t0 = time.monotonic()
    ap = argparse.ArgumentParser(description="LLM-as-Judge batch semantic screener (`lj-search` v6.0).")
    ap.add_argument("--ledger", required=True, type=Path, help="Input discovery-ledger.json")
    ap.add_argument("--out", default="", help="Output path (defaults to overwriting --ledger)")
    ap.add_argument("--topic", default="", help="Override topic/research question")
    ap.add_argument("--scope", default="", help="Explicit scope/exclusion guidance for the semantic judge")
    ap.add_argument("--batch-size", type=int)
    ap.add_argument("--max-items", type=int, help="0 is unlimited (the systematic default)")
    ap.add_argument("--mode", choices=["exploratory", "systematic"])
    ap.add_argument("--checkpoint", type=Path, help="Append-only score journal for crash-safe resume")
    ap.add_argument("--workers", type=int, help="Override the portable worker default")
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--manifest-out", default="", help="Optional: re-export noise-free lj-fetch manifest.json after screening")
    ap.add_argument("--media-manifest-out", default="", help="Optional: re-export noise-free lj-fetch (Track B) media-manifest.json after screening")
    external_args(ap, agents=True)
    args = ap.parse_args(argv)

    require_external(args, agent=True)
    original = args.ledger.read_bytes()
    payload = public_json(original)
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
        workers=args.workers,
        mode=args.mode or ("systematic" if payload.get("mode") == "systematic" else "exploratory"),
        checkpoint=args.checkpoint,
    )
    if summary["fatal_error"]:
        print(f"Screening stopped ({summary['fatal_error']}); completed scores retained in checkpoint if configured.",
              file=sys.stderr)
        return 1
    payload["semantic_screening"] = summary
    out_p = Path(args.out) if args.out else args.ledger
    from _lj.store import atomic_write
    expected = hashlib.sha256(original).hexdigest() if out_p.resolve() == args.ledger.resolve() else "missing"
    try:
        atomic_write(out_p, json.dumps(payload, ensure_ascii=False, indent=2) + "\n", expected)
    except RuntimeError:
        print("CAS 409: changed ledger or destination exists", file=sys.stderr)
        return 49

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
