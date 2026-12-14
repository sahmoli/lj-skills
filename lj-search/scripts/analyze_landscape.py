#!/usr/bin/env python3
"""Fast Bibliometric Landscape Analyzer & One-Screen Horizontal Editorial HTML Cockpit (`lj-search` v4.0).

Zero third-party dependencies (Python stdlib only).
Reads `discover_sources.py` v4 JSON ledger (`search-ledger.json`) and emits:
  1. `search-landscape.md`   — Obsidian-ready PRISMA-S query ledger, temporal pulse, emergent
                               unqueried sub-themes (litsearchr-style, suggestion-only), genre &
                               CNKI/humanities indexing audit, adaptive Tier 1/2/3 triage.
  2. `search-landscape.html` — Single-file self-contained horizontal one-screen editorial cockpit
                               matching a companion workbench (`now-dashboard.html`) &
                               warm-paper editorial spec (`#FBF9F6` W3 bone paper, `#F1EEE9` tray,
                               Newsreader + Noto Sans SC + IBM Plex Mono, zero `#FFFFFF` cards,
                               inline SVG temporal pulse, magnitude bars, interactive title-screening
                               with H·C·G·D provenance dots, 1-click `manifest.json` export, and
                               slide-over Query Ledger + Chinese CNKI Retrieval Card drawers).
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import html
import json
import math
import os
import re
import unicodedata
import sys
from pathlib import Path
from typing import Any

TITLE_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "using", "study", "analysis",
    "review", "effect", "effects", "based", "toward", "towards", "between", "among", "over",
    "under", "across", "evidence", "impact", "impacts", "approach", "model", "models", "data",
    "research", "paper", "case", "new", "their", "its", "are", "was", "were", "have", "has",
}


def _extract_embedded_font_css() -> str:
    """Reuse verified offline Newsreader + IBM Plex Mono base64 @font-face rules when present locally."""
    for cand in (
        *( [Path(os.environ["LJ_FONT_SOURCE_HTML"])] if os.environ.get("LJ_FONT_SOURCE_HTML") else [] ),
    ):
        if cand.is_file():
            try:
                raw = cand.read_text(encoding="utf-8", errors="ignore")
                faces = re.findall(r"@font-face\{[^}]+\}", raw)
                picked = [f for f in faces if ("font-family:'NR'" in f or "font-family:'PlexMono'" in f)]
                if picked:
                    return "\n".join(picked[:6])
            except OSError:
                pass
    return ""


def _clean_tokens(text: str) -> list[str]:
    s = unicodedata.normalize("NFKC", (text or "").lower())
    toks = re.findall(r"[^\W_\d]{3,}", s, re.UNICODE)
    return [t for t in toks if t not in TITLE_STOPWORDS]


def analyze_ledger(payload: dict[str, Any]) -> dict[str, Any]:
    """Compute fast bibliometrics, emergent co-word suggestions, genre/CNKI audit & adaptive triage."""
    results = list(payload.get("results") or [])
    q_ledger = list(payload.get("query_ledger") or [])
    gl = payload.get("global_landscape") or {}
    plan_meta = payload.get("plan_meta") or {}
    cur_year = dt.date.today().year

    # 1. Temporal distribution (prefer OpenAlex global complete years if available, fallback to local pool)
    year_counts: dict[int, int] = {}
    temporal_source = "local-pool"
    if gl.get("by_year"):
        temporal_source = "openalex-global"
        for row in gl["by_year"]:
            k = str(row.get("key") or "")
            if k.isdigit():
                yr = int(k)
                if 1950 <= yr <= cur_year:
                    year_counts[yr] = int(row.get("count") or 0)
    else:
        for r in results:
            yr = r.get("year")
            if isinstance(yr, int) and 1950 <= yr <= cur_year:
                year_counts[yr] = year_counts.get(yr, 0) + 1

    sorted_years = sorted(year_counts.keys())[-16:]
    complete_vals = [year_counts[y] for y in sorted_years if y < cur_year]
    mean_v = (sum(complete_vals) / len(complete_vals)) if complete_vals else 0.0
    var_v = (sum((v - mean_v) ** 2 for v in complete_vals) / max(1, len(complete_vals))) if complete_vals else 0.0
    std_v = math.sqrt(var_v) if var_v > 0 else 1.0

    year_series: list[dict[str, Any]] = []
    candidate_inflections: list[dict[str, Any]] = []
    for idx, yr in enumerate(sorted_years):
        cnt = year_counts[yr]
        prev_cnt = year_counts[sorted_years[idx - 1]] if idx > 0 else cnt
        yoy_ratio = round(cnt / max(1, prev_cnt), 2) if idx > 0 else 1.0
        z = round((cnt - mean_v) / std_v, 2) if yr < cur_year and len(complete_vals) >= 4 else 0.0
        is_partial = yr >= cur_year
        is_spike = (not is_partial) and ((z >= 1.4 and yoy_ratio >= 1.35 and cnt >= 3) or (yoy_ratio >= 2.0 and cnt >= 5))
        entry = {"year": yr, "count": cnt, "z_score": z, "yoy_ratio": yoy_ratio, "partial": is_partial, "candidate_spike": is_spike}
        year_series.append(entry)
        if is_spike:
            candidate_inflections.append(entry)

    # 2. Genre & Language distribution
    genre_counts: collections.Counter[str] = collections.Counter()
    lang_counts: collections.Counter[str] = collections.Counter()
    venue_counts: collections.Counter[str] = collections.Counter()
    topic_counts: collections.Counter[str] = collections.Counter()
    framer_hits: collections.Counter[str] = collections.Counter()
    framer_unique: collections.Counter[str] = collections.Counter()

    for r in results:
        if r.get("is_noise"):
            continue
        wt = (r.get("work_type") or "article").lower()
        if "book" in wt or wt == "monograph":
            genre_counts["经典专著"] += 1
        elif wt in ("podcast-interview", "video-talk", "audio"):
            genre_counts["访谈/播客"] += 1
        elif wt in ("talk-essay", "web-guide"):
            genre_counts["演讲/长文"] += 1
        elif "dataset" in wt:
            genre_counts["数据集"] += 1
        elif "preprint" in wt:
            genre_counts["预印本"] += 1
        elif wt in ("repository", "report", "mem", "these", "other"):
            genre_counts["仓库/灰文献"] += 1
        else:
            genre_counts["学术论文"] += 1

        lg = (r.get("language") or ((r.get("matched_langs") or ["en"])[0])).lower()
        lang_counts[lg or "unknown"] += 1
        if r.get("venue"):
            venue_counts[r["venue"]] += 1
        for tp in r.get("topics") or []:
            topic_counts[tp] += 1
        frs = r.get("matched_framers") or []
        for f in frs:
            framer_hits[f] += 1
        if len(frs) == 1:
            framer_unique[frs[0]] += 1

    total_n = max(1, sum(1 for r in results if not r.get("is_noise")))
    book_share = round(genre_counts["经典专著"] / total_n, 3)
    book_heavy_warning = book_share >= 0.15 or any("book" in (r.get("work_type") or "") for r in results[:10])

    # 3. litsearchr-style Emergent Unqueried Sub-Themes (suggestion-only!)
    queried_tokens: set[str] = set()
    for ql in q_ledger:
        for p in ql.get("phrases") or []:
            queried_tokens.update(_clean_tokens(p))
    if payload.get("query"):
        queried_tokens.update(_clean_tokens(str(payload["query"])))

    emergent_topics: list[tuple[str, int]] = []
    for tp, cnt in topic_counts.most_common(18):
        tp_toks = set(_clean_tokens(tp))
        if cnt >= 2 and tp_toks and len(tp_toks - queried_tokens) >= max(1, len(tp_toks) // 2):
            emergent_topics.append((tp, cnt))
    # Fallback: title bigram extraction when OpenAlex topics are sparse
    if len(emergent_topics) < 4:
        bg_counts: collections.Counter[str] = collections.Counter()
        for r in results:
            toks = _clean_tokens(r.get("title") or "")
            seen_bg = set()
            for a, b in zip(toks, toks[1:]):
                if a in queried_tokens and b in queried_tokens:
                    continue
                bg = f"{a} {b}"
                if bg not in seen_bg:
                    seen_bg.add(bg)
                    bg_counts[bg] += 1
        for bg, cnt in bg_counts.most_common(10):
            if cnt >= 2 and all(bg.lower() != et[0].lower() for et in emergent_topics):
                emergent_topics.append((bg, cnt))

    # 4. Adaptive Wide-In -> Strict-Out Triage (EP27 domain-density scaling!)
    total_indexed = int(gl.get("total_indexed") or 0)
    if not total_indexed:
        avail_vals = [int(run["total_available"]) for ql in q_ledger for run in (ql.get("runs") or []) if run.get("total_available")]
        total_indexed = max(avail_vals) if avail_vals else len(results)
    if total_indexed >= 3000:
        density_label, cite_floor = "高密度成熟领域", 20
    elif total_indexed >= 250:
        density_label, cite_floor = "中等密度领域", 8
    else:
        density_label, cite_floor = "小众/前沿稀疏领域", 0

    tier1: list[dict[str, Any]] = []
    tier2: list[dict[str, Any]] = []
    tier3_excluded: list[dict[str, Any]] = []
    noise_filtered: list[dict[str, Any]] = []

    has_semantic = any(r.get("semantic_score") is not None for r in results)

    # Sort valid items so high semantic_score + curated/local/DR seeds + RRF/cites rise cleanly before facet-balanced T1
    def _triage_sort_key(r: dict[str, Any]) -> tuple[int, int, float, int]:
        sem = int(r.get("semantic_score") if r.get("semantic_score") is not None else (0 if r.get("is_noise") else 2))
        rts = r.get("routes") or []
        curated_boost = 1 if (
            r.get("in_local_corpus")
            or any(rt.startswith(("deep-research:", "web:", "openalex:seed")) for rt in rts)
        ) else 0
        return (sem, curated_boost, float(r.get("rrf_score") or 0.0), int(r.get("cited_by_count") or 0))

    ordered_results = sorted(results, key=_triage_sort_key, reverse=True) if has_semantic else results
    t1_facet_counts: collections.Counter[str] = collections.Counter()

    for idx_r, r in enumerate(ordered_results):
        item = dict(r)
        cites = int(item.get("cited_by_count") or 0)
        yr = item.get("year") or 0
        wt = (item.get("work_type") or "").lower()
        routes = item.get("routes") or []
        is_recent = isinstance(yr, int) and yr >= cur_year - 2
        is_graph_front = any("bib-coupling" in rt or "cociting" in rt for rt in routes)
        is_co_hub = any("cocited" in rt or "coref" in rt or "cociting" in rt or "openalex:seed" in rt for rt in routes)
        is_dr_seed = any(rt.startswith("deep-research:") for rt in routes)
        is_book = "book" in wt or wt == "monograph"
        is_media = wt in ("podcast-interview", "video-talk", "audio")
        is_web_essay = wt in ("talk-essay", "web-guide")
        is_local = bool(item.get("in_local_corpus"))
        n_framers = len(item.get("matched_framers") or [])
        sem_sc = item.get("semantic_score")
        sem_reason = (item.get("semantic_reason") or "").strip()
        facet_bucket = "book" if is_book else ("media" if is_media else ("essay" if is_web_essay else "paper"))

        if item.get("is_retracted"):
            item["triage_tier"] = "T3"
            item["triage_reason"] = "已撤稿（严出剔除）"
            tier3_excluded.append(item)
            continue

        if item.get("is_noise"):
            item["triage_tier"] = "NOISE"
            item["triage_reason"] = sem_reason or "相关性不足（已过滤跨界噪音）"
            noise_filtered.append(item)
            continue

        if has_semantic and sem_sc is not None and int(sem_sc) <= 1:
            item["triage_tier"] = "T3"
            item["triage_reason"] = f"待复核（{sem_reason}）" if sem_reason else "待复核（模型低分）"
            tier3_excluded.append(item)
            continue

        # Facet-balanced T1: cap each carrier facet (paper/book/media/essay) so no single discipline crowds out books/interviews!
        t1_facet_cap = {"paper": 6, "book": 5, "media": 4, "essay": 4}.get(facet_bucket, 5)
        eligible_t1 = (
            (has_semantic and sem_sc is not None and int(sem_sc) >= 3 and t1_facet_counts[facet_bucket] < t1_facet_cap)
            or (
                not has_semantic
                and (
                    is_co_hub
                    or (is_local and (is_book or is_media))
                    or (is_web_essay and int(item.get("relevance_score") or 0) >= 3)
                    or (cites >= max(cite_floor * 3, 50) and idx_r < 35)
                    or (is_book and idx_r < 25)
                    or (n_framers >= 2 and cites >= cite_floor)
                )
            )
        )

        if len(tier1) < 18 and eligible_t1:
            t1_facet_counts[facet_bucket] += 1
            reasons = []
            if sem_reason:
                reasons.append(sem_reason)
            if is_dr_seed:
                reasons.append("DR种子")
            if is_local:
                reasons.append("本地已有")
            elif is_book:
                reasons.append("经典专著")
            elif is_media:
                reasons.append("大师访谈/播客")
            elif is_web_essay:
                reasons.append("经典演讲/长文")
            if cites >= max(cite_floor * 2, 20):
                reasons.append(f"被引{cites}")
            item["triage_tier"] = "T1"
            item["triage_reason"] = " · ".join(dict.fromkeys(reasons)) or "综合排序前列主干"
            tier1.append(item)
        elif len(tier2) < 42 and (
            (has_semantic and sem_sc is not None and int(sem_sc) >= 2)
            or (
                not has_semantic
                and (
                    is_local or is_book or is_media or is_web_essay
                    or item.get("is_blindspot_gem") or is_graph_front or is_recent
                    or cites >= cite_floor or "C" in (item.get("matched_buckets") or []) or idx_r < 35
                )
            )
        ):
            reasons = []
            if sem_reason:
                reasons.append(sem_reason)
            if is_dr_seed:
                reasons.append("DR种子")
            if is_local:
                reasons.append("本地已有")
            elif is_media:
                reasons.append("待转写")
            if item.get("is_blindspot_gem") and not sem_reason:
                reasons.append("独门盲区/非英语")
            if cites >= cite_floor and cite_floor > 0:
                reasons.append(f"被引{cites}")
            item["triage_tier"] = "T2"
            item["triage_reason"] = " · ".join(dict.fromkeys(reasons)) or "高相关实证候选"
            tier2.append(item)
        else:
            item["triage_tier"] = "T3"
            if sem_reason:
                item["triage_reason"] = f"严出暂缓（{sem_reason}）"
            elif cites >= cite_floor and cite_floor > 0:
                item["triage_reason"] = f"严出暂缓（被引 {cites}，超出本轮席位上限）"
            else:
                item["triage_reason"] = f"严出暂缓（被引 {cites} < 领域门槛 {cite_floor}）"
            tier3_excluded.append(item)

    openalex_rate_limited = any(
        lg.get("source") == "openalex" and lg.get("http_status") == 429
        for lg in (payload.get("search_log") or [])
    )

    # 5. Chinese / CNKI boundary check
    has_zh_context = bool(
        re.search(r"[\u4e00-\u9fff]", str(payload.get("query") or ""))
        or lang_counts.get("zh", 0) > 0
        or any(ql.get("lang") == "zh" for ql in q_ledger)
        or plan_meta.get("cnki_queries")
    )
    cnki_queries = list(plan_meta.get("cnki_queries") or [])
    if has_zh_context and not cnki_queries:
        zh_q = str(payload.get("query") or "").strip()
        if zh_q:
            cnki_queries = [{"label": "知网主题检索式（SU）", "syntax": f"SU='{zh_q}'"}]

    return {
        "topic": payload.get("query") or payload.get("seed_doi") or "Untitled Search",
        "generated_at": payload.get("generated_at") or dt.datetime.now(dt.timezone.utc).isoformat(),
        "mode": payload.get("mode") or "landscape",
        "profile": payload.get("profile") or "wide-recall",
        "total_unique": len(results),
        "valid_count": len(tier1) + len(tier2) + len(tier3_excluded),
        "noise_count": len(noise_filtered),
        "openalex_rate_limited": openalex_rate_limited,
        "local_count": sum(1 for r in results if r.get("in_local_corpus") and not r.get("is_noise")),
        "retracted_count": sum(1 for r in results if r.get("is_retracted")),
        "blindspot_count": sum(1 for r in results if r.get("is_blindspot_gem") and not r.get("is_noise")),
        "media_count": sum(1 for r in results if not r.get("is_noise") and (r.get("work_type") or "").lower() in ("podcast-interview", "video-talk", "audio")),
        "book_count": sum(1 for r in results if not r.get("is_noise") and ("book" in (r.get("work_type") or "").lower() or (r.get("work_type") or "").lower() == "monograph")),
        "essay_count": sum(1 for r in results if not r.get("is_noise") and (r.get("work_type") or "").lower() in ("talk-essay", "web-guide")),
        "total_indexed_est": total_indexed,
        "density_label": density_label,
        "cite_floor": cite_floor,
        "temporal_source": temporal_source,
        "year_series": year_series,
        "candidate_inflections": candidate_inflections,
        "genre_counts": genre_counts.most_common(),
        "book_heavy_warning": book_heavy_warning,
        "lang_counts": lang_counts.most_common(8),
        "top_venues": venue_counts.most_common(8),
        "top_topics": topic_counts.most_common(8),
        "emergent_topics": emergent_topics[:8],
        "framers_meta": plan_meta.get("framers") or [],
        "framer_hits": dict(framer_hits),
        "framer_unique": dict(framer_unique),
        "query_ledger": q_ledger,
        "cnki_queries": cnki_queries,
        "cnki_terms": plan_meta.get("cnki_terms") or [],
        "book_or_primary_leads": plan_meta.get("book_or_primary_leads") or [],
        "has_zh_context": has_zh_context,
        "tier1": tier1,
        "tier2": tier2,
        "tier3_excluded": tier3_excluded,
        "noise_filtered": noise_filtered,
        "all_triaged": tier1 + tier2 + tier3_excluded + noise_filtered,
    }


def render_landscape_markdown(stats: dict[str, Any]) -> str:
    """Render Obsidian-ready PRISMA-S Query Ledger + Fast Bibliometric Landscape Markdown."""
    lines = [
        "---",
        f"updated: {dt.date.today().isoformat()}",
        "role: search-landscape",
        "privacy: private",
        "---",
        "",
        f"# 检索账本与文献计量地形图 — {stats['topic']}",
        "",
        f"> - **模式**：`{stats['mode']}` · **全局密度判级**：`{stats['density_label']}`（估测库规模 `{stats['total_indexed_est']:,}`，自适应引用门槛 `≥ {stats['cite_floor']}`）",
        f"> - **宽进严出漏斗**：宽进去重 `{stats['total_unique']}` 簇（本地已有 `{stats['local_count']}`，撤稿剔除 `{stats['retracted_count']}`）→ **Tier 1 主干 `{len(stats['tier1'])}`** + **Tier 2 实证/盲区 `{len(stats['tier2'])}`** · 严出暂缓 `{len(stats['tier3_excluded'])}`",
    ]
    if stats["framers_meta"]:
        f_bar = " | ".join(f"{f['lineage']} (`{f['status']}`)" for f in stats["framers_meta"])
        lines.append(f"> - **四路独立 Multi-Search**：{f_bar}")
    lines.append("")

    # 1. Temporal pulse
    lines.append("## 1. 时间演化脉冲与候选拐点")
    lines.append(f"- 数据源：`{stats['temporal_source']}`（注意：当年为不完整收录年；显著跃升仅作 `⚡ 待核候选拐点`，须先排除数据库回溯补录或语种结构变化，再核查历史/政策事件）。")
    if stats["year_series"]:
        max_c = max(r["count"] for r in stats["year_series"]) or 1
        lines.append("```text")
        for row in stats["year_series"]:
            bar_n = max(1, int(round((row["count"] / max_c) * 28))) if row["count"] > 0 else 0
            tag = " [不完整年]" if row["partial"] else (f" ⚡ 候选拐点 (z={row['z_score']:+.1f}, YoY={row['yoy_ratio']}x)" if row["candidate_spike"] else "")
            lines.append(f"{row['year']} | {'█' * bar_n:<28} {row['count']:>5}{tag}")
        lines.append("```")
    lines.append("")

    # 2. Emergent sub-themes & genre skew
    lines.append("## 2. 研究群落、未搜高频子簇与文体偏态")
    if stats["top_topics"]:
        lines.append("- **主流子簇**：" + " · ".join(f"`{t}` ({c})" for t, c in stats["top_topics"][:6]))
    if stats["emergent_topics"]:
        lines.append("- **未搜高频子簇（`litsearchr` 启发提示，仅建议不自动递归）**：" + " · ".join(f"**{t}** ({c})" for t, c in stats["emergent_topics"][:6]))
    lines.append("- **文体构成**：" + " · ".join(f"{g} `{c}`" for g, c in stats["genre_counts"]))
    if stats["book_heavy_warning"]:
        lines.append("- > **专著核心型领域提示**：结果中专著/书章占比较高，只读期刊论文极易漏掉领域主干，建议优先精读 Tier 1 专著。")
    if stats["has_zh_context"]:
        lines.append("- > **中文数据库收录边界**：OpenAlex 与 Crossref 对国内中文期刊（尤其知网 CNKI / 万方人文社科与未数字化古籍）存在收录缺口；此处零命中不代表中文学界无人研究。")
    lines.append("")

    # 3. Query Yield & Exclusivity Matrix
    lines.append("## 3. 检索词效与血统账本（PRISMA-S Query Ledger）")
    if stats["query_ledger"]:
        lines.append("| ID | 语种 | 桶 | 独立模型谱系 | 检索词 | 拉取数 | 命中簇 | 独占盲区簇 | 各库状态（total_available） |")
        lines.append("|---|---|---|---|---|---:|---:|---:|---|")
        for ql in stats["query_ledger"]:
            fr_str = ",".join(ql.get("framers") or ["-"])
            phr = " / ".join(ql.get("phrases") or [])
            run_bits = "; ".join(
                f"{rn['source']}:{rn['status']}(n={rn['count']}/{rn['total_available'] if rn.get('total_available') is not None else '?'})"
                for rn in (ql.get("runs") or [])
            )
            lines.append(f"| `{ql['query_id']}` | `{ql['lang']}` | `{ql['bucket']}` | `{fr_str}` | {phr.replace('|', '/')} | {ql.get('fetched_total', 0)} | {ql.get('clusters_hit', 0)} | **{ql.get('unique_clusters_contributed', 0)}** | `{run_bits}` |")
    else:
        lines.append("（单条查询或纯引文雪球模式，详见 JSON `search_log`。）")
    lines.append("")

    # 4. CNKI / Chinese Card
    if stats["cnki_queries"] or stats["book_or_primary_leads"]:
        lines.append("## 4. 中文知网（CNKI）与一手专著补盲词卡")
        for cq in stats["cnki_queries"]:
            lines.append(f"- **{cq['label']}**：`{cq['syntax']}`")
        if stats["book_or_primary_leads"]:
            lines.append("- **专著 / 一手史料线索**：" + "；".join(stats["book_or_primary_leads"]))
        lines.append("")

    # 5. Adaptive Strict-Out Triage
    lines.append("## 5. 宽进严出分层选单（人眼刷标题定权后送 `lj-fetch`）")
    for label, bucket in (("Tier 1 · 主干必读", stats["tier1"]), ("Tier 2 · 实证 / 反例 / 盲区代表", stats["tier2"])):
        lines.append(f"### {label} ({len(bucket)})")
        lines.append("| Year | Cites | RRF | 本地 | 模型/语种 | 标题 & 出处 | 入选理由 |")
        lines.append("|---:|---:|---:|---|---|---|---|")
        for r in bucket:
            loc = "✓" if r.get("in_local_corpus") else "待下"
            fl = f"{','.join(r.get('matched_framers') or ['-'])}/{r.get('language') or '-'}"
            doi_s = f" (`{r['doi']}`)" if r.get("doi") else ""
            tit = (r.get("title") or "").replace("|", "/")
            ven = (r.get("venue") or "").replace("|", "/")
            lines.append(f"| {r.get('year') or '-'} | {r.get('cited_by_count') or 0} | {r.get('rrf_score', 0):.3f} | {loc} | `{fl}` | {tit} — *{ven}*{doi_s} | {r.get('triage_reason', '')} |")
        lines.append("")

    if stats["tier3_excluded"]:
        lines.append(f"### 严出剔除 / 暂缓记录 ({len(stats['tier3_excluded'])})")
        for r in stats["tier3_excluded"][:12]:
            lines.append(f"- `{r.get('year') or '-'}` {r.get('title', '')} — *{r.get('triage_reason', '')}*")
        if len(stats["tier3_excluded"]) > 12:
            lines.append(f"- …（其余 {len(stats['tier3_excluded']) - 12} 条见 JSON 账本）")
        lines.append("")
    return "\n".join(lines)


def _render_temporal_svg(year_series: list[dict[str, Any]]) -> str:
    """Render clean, zero-overlap inline SVG bar chart with direct labels (no floating legend)."""
    if not year_series:
        return '<div style="font-size:12.5px;color:var(--ink3);padding:14px 0;">暂无年份分布数据</div>'
    w, h = 340, 136
    pad_l, pad_r, pad_t, pad_b = 8, 8, 24, 24
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    n = len(year_series)
    max_c = max(r["count"] for r in year_series) or 1
    slot = plot_w / max(1, n)
    bar_w = max(8.0, min(18.0, slot * 0.64))
    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" style="max-width:100%;height:auto;display:block;" role="img" aria-label="Publication year pulse">',
        f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{w - pad_r}" y2="{pad_t + plot_h}" stroke="#E2DDD6" stroke-width="1"/>',
    ]
    label_step = 1 if n <= 6 else (2 if n <= 12 else 3)
    for i, row in enumerate(year_series):
        cx = pad_l + (i + 0.5) * slot
        bh = max(2.0, (row["count"] / max_c) * plot_h) if row["count"] > 0 else 1.5
        x = cx - bar_w / 2
        y = pad_t + plot_h - bh
        if row["partial"]:
            fill = "#EAE6DF"
            stroke = "#6E655E"
            dash = ' stroke-dasharray="2,2"'
        elif row["candidate_spike"]:
            fill = "#94501F"
            stroke = "none"
            dash = ""
        else:
            fill = "#2F6F6A"
            stroke = "none"
            dash = ""
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="2" fill="{fill}" stroke="{stroke}"{dash}><title>{row["year"]}: {row["count"]} (z={row["z_score"]})</title></rect>')
        if row["candidate_spike"]:
            parts.append(f'<text x="{cx:.1f}" y="{max(14.0, y - 5):.1f}" text-anchor="middle" font-size="14" fill="#94501F" font-family="PlexMono, Noto Sans SC, sans-serif">⚡{row["count"]}</text>')
        elif i == n - 1 or row["count"] == max_c:
            ta = "end" if i >= n - 2 else "middle"
            tx = min(w - 2.0, cx + bar_w / 2) if ta == "end" else cx
            parts.append(f'<text x="{tx:.1f}" y="{max(14.0, y - 5):.1f}" text-anchor="{ta}" font-size="14" fill="#5C524B" font-family="PlexMono, Noto Sans SC, sans-serif">{row["count"]}</text>')
        if i % label_step == 0 or i == n - 1:
            yr_lbl = str(row["year"])[-2:] if n > 7 else str(row["year"])
            parts.append(f'<text x="{cx:.1f}" y="{h - 5}" text-anchor="middle" font-size="14" fill="#6E655E" font-family="PlexMono, Noto Sans SC, sans-serif">{yr_lbl}</text>')
    parts.append("</svg>")
    return "".join(parts)


def render_landscape_html(stats: dict[str, Any]) -> str:
    """Render single-file one-screen horizontal editorial cockpit matching the warm-paper editorial spec."""
    font_css = _extract_embedded_font_css()
    esc = html.escape
    temporal_svg = _render_temporal_svg(stats["year_series"])

    # Left rail: Topic & Emergent bars
    max_topic = max((c for _, c in stats["top_topics"]), default=1) or 1
    topic_rows_html = "".join(
        f'<div class="tb-item"><span class="tb-lbl" title="{esc(t)}">{esc(t)}</span>'
        f'<div class="tb-well"><div class="tb-fill" style="width:{max(6, int(c / max_topic * 100))}%;background:var(--teal);"></div></div>'
        f'<span class="tb-cnt mono">{c}</span></div>'
        for t, c in stats["top_topics"][:5]
    ) or '<div class="muted-sm">尚无 OpenAlex 主题聚类标签</div>'

    emergent_chips = "".join(
        f'<span class="em-chip">{esc(t)} <b class="mono">{c}</b></span>'
        for t, c in stats["emergent_topics"][:6]
    ) or '<span class="muted-sm">无额外未搜高频词</span>'

    # Genre stacked strip
    genre_colors = {"学术论文": "var(--teal)", "经典专著": "var(--rust)", "访谈/播客": "var(--slate)", "演讲/长文": "var(--moss)", "预印本": "var(--ochre)", "数据集": "var(--moss)", "仓库/灰文献": "var(--ink3)"}
    total_g = sum(c for _, c in stats["genre_counts"]) or 1
    genre_segs = "".join(
        f'<div style="width:{c / total_g * 100:.1f}%;background:{genre_colors.get(g, "var(--ink3)")};" title="{esc(g)}: {c}"></div>'
        for g, c in stats["genre_counts"] if c > 0
    )
    genre_labels = " · ".join(f'{esc(g)} <span class="mono">{c}</span>' for g, c in stats["genre_counts"])

    is_seed_first = (stats.get("profile") == "seed-first") or any(k in stats["framer_hits"] for k in ("chatgpt", "gemini"))
    if is_seed_first:
        lineage_meta = [
            ("chatgpt", "ChatGPT DR", "var(--teal)", "C"),
            ("gemini", "Gemini DR", "var(--slate)", "M"),
            ("grok", "Grok 4.7", "var(--ochre)", "G"),
            ("deepseek", "DeepSeek V4.1", "var(--moss)", "D"),
        ]
        lineage_card_title = "四源 Deep Research 种子与独占贡献"
        prov_col_title = "C·M·G·D 血统"
        prov_legend = "C=ChatGPT DR · M=Gemini DR · G=Grok 4.7 · D=DeepSeek V4.1"
    else:
        lineage_meta = [
            ("primary", "Primary", "var(--teal)", "P"),
            ("codex", "Codex", "var(--slate)", "C"),
            ("grok", "Grok", "var(--ochre)", "G"),
            ("deepseek", "DeepSeek", "var(--moss)", "D"),
        ]
        lineage_card_title = "四路 Multi-Search 覆盖与独占盲区"
        prov_col_title = "H·C·G·D 血统"
        prov_legend = "P=Primary · C=Codex · G=Grok · D=DeepSeek"
    framer_status_map = {f.get("lineage"): f.get("status", "ok") for f in stats["framers_meta"]}
    max_fh = max((stats["framer_hits"].get(k, 0) for k, _, _, _ in lineage_meta), default=1) or 1
    framer_rows_html = ""
    for lkey, llabel, lcol, _ in lineage_meta:
        cnt = stats["framer_hits"].get(lkey, 0)
        uniq = stats["framer_unique"].get(lkey, 0)
        st = framer_status_map.get(lkey, "idle" if not stats["framers_meta"] else "skipped")
        pct = int(cnt / max_fh * 100) if cnt > 0 else 0
        st_note = f"+{uniq}独" if uniq > 0 else (st if cnt == 0 else "共识")
        framer_rows_html += (
            f'<div class="tb-item"><span class="tb-lbl">{esc(llabel)}</span>'
            f'<div class="tb-well"><div class="tb-fill" style="width:{pct}%;background:{lcol};"></div></div>'
            f'<span class="tb-cnt mono">{cnt} <small>{esc(st_note)}</small></span></div>'
        )
    lang_line = " · ".join(f'<span class="mono">{esc(lg.upper())}</span> {c}' for lg, c in stats["lang_counts"][:6])

    # Right panel: Interactive screening rows + manifest payload
    manifest_items: list[dict[str, Any]] = []
    table_rows_html = []
    for idx, r in enumerate(stats["all_triaged"]):
        tier = r.get("triage_tier", "T2")
        in_local = bool(r.get("in_local_corpus"))
        retracted = bool(r.get("is_retracted"))
        gem = bool(r.get("is_blindspot_gem"))
        lang = (r.get("language") or "en").lower()
        checked = (tier in ("T1", "T2")) and (not in_local) and (not retracted)
        au_list = r.get("authors") or []
        au_short = (", ".join(au_list[:2]) + (" et al." if len(au_list) > 2 else "")) if au_list else "Anon"
        au_yr = f"{au_list[0].split()[-1] if au_list else 'Anon'}{' et al.' if len(au_list) > 1 else ''} {r.get('year') or ''}".strip()
        slug = r.get("slug") or f"work-{idx + 1}"
        doi = r.get("published_doi") or r.get("doi") or ""
        wt = (r.get("work_type") or "article").lower()
        is_media = wt in ("podcast-interview", "video-talk", "audio")
        is_book = "book" in wt or wt == "monograph"
        is_essay = wt in ("talk-essay", "web-guide")
        media_kind = "podcast" if is_media else ("book" if is_book else ("essay" if is_essay else "paper"))
        route_target = "transcribe" if is_media else "fetch"
        link_url = r.get("source_url") or r.get("oa_pdf_url") or (f"https://doi.org/{doi}" if doi else "")
        manifest_items.append({
            "idx": idx,
            "checked": checked,
            "route_target": route_target,
            "slug": slug,
            "kind": wt if is_media else ("book" if is_book else ("web" if is_essay else "paper")),
            "doi": doi,
            "arxiv_id": r.get("arxiv_id") or "",
            "title": r.get("title") or "",
            "authors_year": au_yr,
            "year": r.get("year"),
            "venue": r.get("venue") or "",
            "known_oa_url": r.get("oa_pdf_url") or r.get("source_url") or "",
            "media_url": r.get("media_url") or (link_url if is_media else ""),
            "feed_url": r.get("feed_url") or "",
            "work_cluster_id": r.get("work_cluster_id") or "",
        })

        frs = set(r.get("matched_framers") or [])
        dots = "".join(
            f'<span class="pulse-dot {"on" if k in frs else "off"}" title="{lbl}: {"命中" if k in frs else "未命中"}">{ch}</span>'
            for k, lbl, _, ch in lineage_meta
        )
        qids = ",".join(dict.fromkeys(mq.get("query_id", "") for mq in (r.get("matched_queries") or []) if mq.get("query_id")))[:14]
        if not qids:
            rts_all = r.get("routes") or [""]
            co_rt = next((rt for rt in rts_all if "coref(" in rt or "cociting(" in rt), "")
            if co_rt:
                km = re.search(r"k=(\d+)", co_rt)
                qids = f"{'共引祖' if 'coref' in co_rt else '共引新'}k={km.group(1) if km else 2}"
            else:
                rt0 = rts_all[0]
                rt_head = rt0.split(":", 1)[0].lower()
                qids = {"deep-research": "DR-SEED", "local": "LOCAL", "web": "WEB", "openlibrary": "BOOK", "itunes": "PODCAST", "openalex": "OPENALEX"}.get(rt_head, rt_head[:8].upper())
        tier_cls = "prio-p0" if tier == "T1" else ("prio-p1" if tier == "T2" else "prio-t3")
        badge_html = f'<span class="prio-tag {tier_cls} mono">{tier if tier != "NOISE" else "噪"}</span>'
        if retracted:
            badge_html += '<span class="wait-pill badge-brick">撤稿</span>'
        elif tier == "NOISE":
            badge_html += '<span class="wait-pill badge-brick">噪音</span>'
        elif in_local:
            badge_html += '<span class="wait-pill badge-go">本地✓</span>'
        elif is_media:
            badge_html += '<span class="wait-pill badge-media">转写</span>'
        elif is_book:
            badge_html += '<span class="wait-pill badge-book">专著</span>'
        elif is_essay:
            badge_html += '<span class="wait-pill badge-book">长文</span>'
        elif gem:
            badge_html += '<span class="wait-pill badge-wait">盲区</span>'

        title_inner = esc(r.get("title") or "(Untitled)")
        title_cell = (
            f'<a class="proj-link" href="{esc(link_url)}" target="_blank" rel="noopener">{title_inner}</a>'
            if link_url else f'<span class="proj-link">{title_inner}</span>'
        )
        is_valid = tier != "NOISE"
        data_tags = " ".join(filter(None, [
            "valid" if is_valid else "noise",
            tier.lower(),
            media_kind,
            "gem" if (gem and is_valid) else "",
            "nonen" if (lang != "en" and is_valid) else ("en" if is_valid else ""),
            "local" if (in_local and is_valid) else ("fetch" if is_valid else ""),
            "recent" if (is_valid and isinstance(r.get("year"), int) and r["year"] >= dt.date.today().year - 2) else "",
        ]))
        row_hidden_cls = ' class="hidden"' if not is_valid else ""
        meta_metric = "本地全文" if in_local else ("待转写" if is_media else (f'{r.get("cited_by_count") or 0}版' if is_book and (r.get("cited_by_count") or 0) > 0 else f'{r.get("cited_by_count") or 0}引'))
        table_rows_html.append(
            f'<tr{row_hidden_cls} data-idx="{idx}" data-route="{route_target}" data-tags="{esc(data_tags)}" data-text="{esc((r.get("title","") + " " + au_short + " " + r.get("venue","")).lower())}">'
            f'<td class="col-chk"><input type="checkbox" class="row-chk" data-idx="{idx}" data-route="{route_target}" {"checked" if checked else ""} aria-label="选择入库"></td>'
            f'<td class="col-meta">{badge_html}<span class="mono yr-c">{r.get("year") or "-"} · {meta_metric}</span></td>'
            f'<td class="col-title">{title_cell}<div class="sub-line">{esc(au_short)} · <em>{esc(r.get("venue") or "—")}</em> · <span class="reason-txt">{esc(r.get("triage_reason") or "")}</span></div></td>'
            f'<td class="col-prov"><span class="pulse-strip">{dots}</span><div class="mono qid-line">{esc(lang.upper())} {esc(qids)}</div></td>'
            f'</tr>'
        )

    # Drawer 1: Query Ledger table
    q_drawer_rows = "".join(
        f'<tr><td class="mono">{esc(ql["query_id"])}</td><td class="mono">{esc(ql["lang"])}/{esc(ql["bucket"])}</td>'
        f'<td>{esc(" / ".join(ql.get("phrases") or []))}</td>'
        f'<td class="mono">{ql.get("clusters_hit", 0)} (<b>+{ql.get("unique_clusters_contributed", 0)}</b>)</td></tr>'
        for ql in stats["query_ledger"]
    ) or '<tr><td colspan="4" class="muted-sm">本次为单条查询或纯引文雪球运行。</td></tr>'

    # Drawer 2: Chinese CNKI & Book Leads
    cnki_cards_html = "".join(
        f'<div class="cnki-card"><div class="cnki-lbl">{esc(cq["label"])}</div>'
        f'<code class="cnki-code mono">{esc(cq["syntax"])}</code></div>'
        for cq in stats["cnki_queries"]
    ) or '<div class="muted-sm">当前检索未含中文词条；如需补全知网，可在检索计划加入中文语种。</div>'
    book_leads_html = "".join(f'<li>{esc(b)}</li>' for b in stats["book_or_primary_leads"]) or '<li class="muted-sm">暂无额外专著/一手史料线索</li>'

    manifest_json_js = json.dumps(manifest_items, ensure_ascii=False).replace("</", "<\\/")
    warn_bits = []
    if stats.get("openalex_rate_limited"):
        warn_bits.append("OpenAlex 触发 429 限流（建议配置 $OPENALEX_API_KEY）")
    if stats["book_heavy_warning"]:
        warn_bits.append("专著核心型领域：勿只读碎论文")
    if stats["has_zh_context"]:
        warn_bits.append("OpenAlex 对知网 CNKI / 古籍存在收录盲区")
    warn_banner = f'<div class="caution-line">边界提示：{" · ".join(warn_bits)}</div>' if warn_bits else ""

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="jl-carrier" content="web">
<title>检索地形与文献计量驾驶舱 · {esc(stats['topic'])}</title>
<style>
{font_css}
:root {{
  --paper: #FBF9F6;
  --surface: #F1EEE9;
  --well: #EAE6DF;
  --rule: #E2DDD6;
  --ink: #2E2926;
  --ink2: #5C524B;
  --ink3: #6E655E;
  --teal: #2F6F6A;
  --slate: #355C6E;
  --moss: #275D46;
  --ochre: #8A5614;
  --brick: #8A3B32;
  --rust: #94501F;
}}
* {{ box-sizing: border-box; }}
strong, b {{ font-weight: 400; color: var(--ink); }}
html, body {{
  margin: 0; padding: 0;
  background: var(--paper); color: var(--ink);
  font-family: 'NR', 'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif;
  font-weight: 400; font-synthesis: none;
  font-size: 14px; line-height: 1.42;
  -webkit-font-smoothing: antialiased;
}}
.mono {{
  font-family: 'PlexMono', 'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', monospace;
  font-variant-numeric: tabular-nums;
}}
a {{ color: inherit; text-decoration: none; }}
a:hover {{ color: var(--rust); text-decoration: underline; text-underline-offset: 3px; }}
.cockpit {{ max-width: 1440px; margin: 0 auto; padding: 10px 20px 12px; }}
.masthead {{
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
  padding-bottom: 8px; border-bottom: 1px solid var(--rule); margin-bottom: 10px;
}}
.mh-left {{ display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px; min-width: 0; }}
.mh-left h1 {{ margin: 0; font-size: 19px; font-weight: 400; letter-spacing: -0.01em; }}
.mh-meta {{ font-size: 12.5px; color: var(--ink2); }}
.mh-pill {{
  display: inline-block; font-size: 12px; padding: 2px 8px; border-radius: 4px;
  background: rgba(47,111,106,0.12); color: var(--teal);
}}
.mh-right {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}
.nav-btn {{
  display: inline-flex; align-items: center; gap: 4px;
  border: 1px solid var(--rule); background: var(--surface); color: var(--ink);
  font-family: inherit; font-size: 12.5px; padding: 4px 10px; border-radius: 5px; cursor: pointer;
}}
.nav-btn:hover {{ background: var(--well); }}
.nav-btn.primary {{ border-color: rgba(148,80,31,0.38); color: var(--rust); }}
.grid-main {{ display: grid; grid-template-columns: 416px minmax(0, 1fr); gap: 14px; align-items: start; }}
.col-left {{ display: grid; gap: 9px; min-width: 0; }}
.col-right {{
  background: var(--paper); border: 1px solid var(--rule); border-radius: 8px;
  padding: 11px 14px; min-width: 0;
}}
.card-box {{
  background: var(--surface); border: 1px solid var(--rule); border-radius: 8px; padding: 10px 13px;
}}
.box-head {{
  display: flex; justify-content: space-between; align-items: center; gap: 8px;
  font-size: 12.5px; color: var(--ink2); margin-bottom: 6px;
}}
.muted-sm {{ font-size: 12px; color: var(--ink3); }}
.caution-line {{
  margin-top: 6px; padding: 5px 8px; border-left: 3px solid var(--ochre);
  background: var(--well); font-size: 12px; color: var(--ink2); border-radius: 0 4px 4px 0;
}}
.tb-grid {{ display: grid; gap: 5px; }}
.tb-item {{ display: grid; grid-template-columns: 116px 1fr 68px; align-items: center; gap: 7px; font-size: 12.5px; }}
.tb-lbl {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: var(--ink); }}
.tb-well {{ height: 9px; background: var(--well); border-radius: 3px; overflow: hidden; }}
.tb-fill {{ height: 100%; border-radius: 3px; }}
.tb-cnt {{ font-size: 12px; color: var(--ink2); text-align: right; white-space: nowrap; }}
.tb-cnt small {{ font-size: 12px; color: var(--ink3); }}
.em-wrap {{ display: flex; flex-wrap: wrap; gap: 5px; margin-top: 6px; }}
.em-chip {{
  display: inline-flex; align-items: center; gap: 4px; font-size: 12px;
  padding: 2px 7px; border-radius: 4px; background: var(--well); color: var(--ink);
}}
.em-chip b {{ color: var(--rust); font-size: 12px; }}
.genre-bar {{ display: flex; height: 9px; border-radius: 3px; overflow: hidden; background: var(--well); margin: 6px 0 5px; }}
.right-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
.filter-pills {{ display: flex; gap: 4px; flex-wrap: wrap; }}
.filter-pills button {{
  border: 1px solid var(--rule); background: var(--surface); color: var(--ink2);
  font-family: inherit; font-size: 12px; padding: 3px 8px; border-radius: 4px; cursor: pointer;
}}
.filter-pills button.active {{ background: var(--ink); color: var(--paper); border-color: var(--ink); }}
.q-input {{
  border: 1px solid var(--rule); background: var(--surface); color: var(--ink);
  font-family: inherit; font-size: 12.5px; padding: 3px 9px; border-radius: 4px; width: 170px;
}}
.pipe-wrap {{ width: 100%; max-height: calc(100vh - 205px); overflow-y: auto; }}
table.pipe-table {{ width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 13px; }}
.pipe-table th {{
  text-align: left; font-weight: 400; font-size: 12px; color: var(--ink3);
  border-bottom: 1px solid var(--rule); padding: 4px 6px 6px; position: sticky; top: 0; background: var(--paper); z-index: 2;
}}
.pipe-table td {{ border-bottom: 1px solid var(--rule); padding: 8px 6px; vertical-align: top; }}
.pipe-table tr.hidden {{ display: none; }}
.col-chk {{ width: 28px; text-align: center; }}
.col-meta {{ width: 146px; }}
.col-title {{ width: auto; }}
.col-prov {{ width: 112px; text-align: right; }}
.prio-tag {{ display: inline-block; font-size: 12px; padding: 1px 5px; border-radius: 3px; margin-right: 4px; }}
.prio-p0 {{ background: rgba(148,80,31,0.14); color: var(--rust); }}
.prio-p1 {{ background: var(--well); color: var(--ink2); }}
.prio-t3 {{ background: var(--surface); color: var(--ink3); }}
.wait-pill {{ display: inline-block; font-size: 12px; padding: 1px 5px; border-radius: 3px; }}
.badge-go {{ background: rgba(47,111,106,0.12); color: var(--teal); }}
.badge-wait {{ background: rgba(138,86,20,0.13); color: var(--ochre); }}
.badge-brick {{ background: rgba(138,59,50,0.14); color: var(--brick); }}
.badge-media {{ background: rgba(53,92,110,0.14); color: var(--slate); }}
.badge-book {{ background: rgba(39,93,70,0.12); color: var(--moss); }}
.yr-c {{ display: block; font-size: 12px; color: var(--ink2); margin-top: 3px; }}
.proj-link {{ font-size: 14px; color: var(--ink); line-height: 1.35; display: block; }}
.sub-line {{ font-size: 12.5px; color: var(--ink2); margin-top: 2px; line-height: 1.35; }}
.reason-txt {{ color: var(--teal); }}
.pulse-strip {{ display: inline-flex; align-items: center; gap: 3px; }}
.pulse-dot {{
  width: 18px; height: 18px; border-radius: 3px; display: inline-flex; align-items: center; justify-content: center;
  font-size: 12px; font-family: 'PlexMono', 'Noto Sans SC', monospace;
}}
.pulse-dot.on {{ background: var(--teal); color: var(--paper); }}
.pulse-dot.off {{ background: var(--well); color: var(--ink3); }}
.qid-line {{ font-size: 12px; color: var(--ink3); margin-top: 3px; }}
.insight-foot {{
  margin-top: 9px; background: var(--surface); border-radius: 6px; padding: 7px 11px;
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px;
  font-size: 12.5px; color: var(--ink2);
}}
.drawer-bg {{
  display: none; position: fixed; inset: 0; background: rgba(46,41,38,0.28); z-index: 60;
}}
.drawer-bg.open {{ display: flex; justify-content: flex-end; }}
.drawer {{
  width: min(580px, 94vw); height: 100%; background: var(--paper); border-left: 1px solid var(--rule);
  padding: 18px 20px; overflow-y: auto;
}}
.drawer-head {{
  display: flex; justify-content: space-between; align-items: center; padding-bottom: 10px;
  border-bottom: 1px solid var(--rule); margin-bottom: 14px;
}}
table.ledger-tbl {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
.ledger-tbl th, .ledger-tbl td {{ border-bottom: 1px solid var(--rule); padding: 6px 5px; text-align: left; vertical-align: top; }}
.cnki-card {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 6px; padding: 10px 12px; margin-bottom: 10px; }}
.cnki-lbl {{ font-size: 12.5px; color: var(--ink2); margin-bottom: 5px; }}
.cnki-code {{ display: block; font-size: 12.5px; color: var(--ink); word-break: break-all; background: var(--well); padding: 6px 8px; border-radius: 4px; }}
@media (max-width: 1020px) {{
  .grid-main {{ grid-template-columns: minmax(0, 1fr); }}
  .pipe-wrap {{ max-height: none; }}
}}
@media (max-width: 720px) {{
  .cockpit {{ padding: 10px 12px 20px; }}
  .pipe-table thead {{ display: none; }}
  .pipe-table, .pipe-table tbody, .pipe-table tr, .pipe-table td {{ display: block; width: 100%; }}
  .col-chk, .col-meta, .col-prov {{ width: 100%; text-align: left; }}
}}
</style>
</head>
<body>
<div class="cockpit">
  <header class="masthead">
    <div class="mh-left">
      <h1>检索地形驾驶舱 · {esc(stats['topic'])}</h1>
      <span class="mh-meta mono">有效 {stats['valid_count']} 簇 · T1 {len(stats['tier1'])} / T2 {len(stats['tier2'])} · 本地 {stats['local_count']} · 滤噪 {stats['noise_count']}</span>
      <span class="mh-pill mono">{esc(stats['density_label'])} · 门槛 ≥{stats['cite_floor']}引</span>
    </div>
    <div class="mh-right">
      <button type="button" class="nav-btn" onclick="openDrawer('ledger')">词效账本 ({len(stats['query_ledger'])})</button>
      <button type="button" class="nav-btn" onclick="openDrawer('cnki')">中文知网/专著卡</button>
      <button type="button" class="nav-btn primary" onclick="exportManifest('fetch')">导出 manifest (fetch)</button>
      <button type="button" class="nav-btn primary" onclick="exportManifest('transcribe')">导出 media (transcribe)</button>
    </div>
  </header>

  <main class="grid-main">
    <section class="col-left">
      <div class="card-box">
        <div class="box-head">
          <span>时间演化脉冲（{esc(stats['temporal_source'])}）</span>
          <span class="muted-sm">⚡ 候选拐点 · 虚线不完整年</span>
        </div>
        {temporal_svg}
        <div class="muted-sm" style="margin-top:4px;">先排除数据库回溯补录/语种波动，再核查历史或政策事件。</div>
      </div>

      <div class="card-box">
        <div class="box-head">
          <span>主题群落 &amp; 未搜高频子簇</span>
          <span class="muted-sm">litsearchr 启发</span>
        </div>
        <div class="tb-grid">{topic_rows_html}</div>
        <div class="em-wrap">{emergent_chips}</div>
        <div class="genre-bar">{genre_segs}</div>
        <div class="muted-sm">{genre_labels}</div>
        {warn_banner}
      </div>

      <div class="card-box">
        <div class="box-head">
          <span>{lineage_card_title}</span>
          <span class="muted-sm">{lang_line}</span>
        </div>
        <div class="tb-grid">{framer_rows_html}</div>
      </div>
    </section>

    <section class="col-right">
      <div class="right-head">
        <div class="filter-pills" id="filterPills">
          <button type="button" class="active" data-filter="valid">全部有效 ({stats['valid_count']})</button>
          <button type="button" data-filter="local">本地已有 ({stats['local_count']})</button>
          <button type="button" data-filter="t1">T1 主干 ({len(stats['tier1'])})</button>
          <button type="button" data-filter="book">专著 ({stats['book_count']})</button>
          <button type="button" data-filter="podcast">访谈/播客 ({stats['media_count']})</button>
          <button type="button" data-filter="essay">演讲/长文 ({stats['essay_count']})</button>
          <button type="button" data-filter="paper">学术论文</button>
          <button type="button" data-filter="nonen">非英语</button>
          <button type="button" data-filter="noise">已滤噪音 ({stats['noise_count']})</button>
        </div>
        <input type="search" id="searchBox" class="q-input" placeholder="筛标题 / 作者 / 期刊…" aria-label="筛选文献">
      </div>

      <div class="pipe-wrap">
        <table class="pipe-table">
          <thead>
            <tr>
              <th class="col-chk">选</th>
              <th class="col-meta">分级 · 年/引</th>
              <th class="col-title">标题 · 作者 · 出处 · 权重理由（人眼刷标题定权）</th>
              <th class="col-prov">{prov_col_title}</th>
            </tr>
          </thead>
          <tbody id="workBody">
            {''.join(table_rows_html)}
          </tbody>
        </table>
      </div>

      <div class="insight-foot">
        <span id="selSummary" class="mono">已勾选待送 lj-fetch：0 篇</span>
        <span>{prov_legend}</span>
      </div>
    </section>
  </main>
</div>

<div class="drawer-bg" id="drawerBg" onclick="if(event.target===this)closeDrawer()">
  <aside class="drawer">
    <div class="drawer-head">
      <span id="drawerTitle" style="font-size:15px;">检索详情</span>
      <button type="button" class="nav-btn" onclick="closeDrawer()">关闭</button>
    </div>
    <div id="drawerLedger" style="display:none;">
      <p class="muted-sm" style="margin-top:0;">PRISMA-S 检索词血统表：记录每条多语种词的命中簇数与独占盲区贡献（+N）。</p>
      <table class="ledger-tbl">
        <thead><tr><th>ID</th><th>语/桶</th><th>检索词</th><th>命中(独占)</th></tr></thead>
        <tbody>{q_drawer_rows}</tbody>
      </table>
    </div>
    <div id="drawerCnki" style="display:none;">
      <p class="muted-sm" style="margin-top:0;">严守合法红线不绕知网验证码；以下高级检索式可直接粘贴进知网 / 读秀，或接入已安装的 cnki-mcp / AMiner API。</p>
      {cnki_cards_html}
      <div class="cnki-lbl" style="margin-top:14px;">专著与一手史料线索</div>
      <ul style="padding-left:18px;margin:4px 0;font-size:13px;">{book_leads_html}</ul>
    </div>
  </aside>
</div>

<script>
const ITEMS = {manifest_json_js};
const LOCAL_COUNT = {stats['local_count']};
let activeFilter = 'valid';
function updateSummary() {{
  const checked = Array.from(document.querySelectorAll('.row-chk:checked'));
  const nFetch = checked.filter(el => el.dataset.route !== 'transcribe').length;
  const nTrans = checked.filter(el => el.dataset.route === 'transcribe').length;
  document.getElementById('selSummary').textContent = '已勾选：lj-fetch ' + nFetch + ' 项 · lj-fetch (audio) ' + nTrans + ' 条（本地已有 ' + LOCAL_COUNT + ' 项免重下）';
}}
function applyFilters() {{
  const q = (document.getElementById('searchBox').value || '').trim().toLowerCase();
  document.querySelectorAll('#workBody tr').forEach(tr => {{
    const tags = (tr.dataset.tags || '').split(/\\s+/);
    const txt = tr.dataset.text || '';
    const okTag = activeFilter === 'all' || tags.includes(activeFilter);
    const okQ = !q || txt.includes(q);
    tr.classList.toggle('hidden', !(okTag && okQ));
  }});
}}
document.getElementById('filterPills').addEventListener('click', e => {{
  const btn = e.target.closest('button[data-filter]');
  if (!btn) return;
  document.querySelectorAll('#filterPills button').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  activeFilter = btn.dataset.filter;
  applyFilters();
}});
document.getElementById('searchBox').addEventListener('input', applyFilters);
document.getElementById('workBody').addEventListener('change', e => {{
  if (e.target.classList.contains('row-chk')) updateSummary();
}});
function openDrawer(kind) {{
  document.getElementById('drawerBg').classList.add('open');
  document.getElementById('drawerLedger').style.display = kind === 'ledger' ? 'block' : 'none';
  document.getElementById('drawerCnki').style.display = kind === 'cnki' ? 'block' : 'none';
  document.getElementById('drawerTitle').textContent = kind === 'ledger' ? 'PRISMA-S 检索词效账本' : '中文知网（CNKI）与专著补盲卡';
}}
function closeDrawer() {{ document.getElementById('drawerBg').classList.remove('open'); }}
function exportManifest(mode) {{
  const checkedIdxs = new Set(Array.from(document.querySelectorAll('.row-chk:checked')).map(el => Number(el.dataset.idx)));
  const selected = ITEMS.filter(it => checkedIdxs.has(it.idx));
  let payload, fname;
  if (mode === 'transcribe') {{
    const items = selected.filter(it => it.route_target === 'transcribe').map(({{idx, checked, route_target, ...rest}}) => rest);
    payload = {{ schema_version: 'lj-fetch-media-manifest/v1', generated_at: new Date().toISOString(), items }};
    fname = 'media-manifest.json';
  }} else {{
    const papers = selected.filter(it => it.route_target !== 'transcribe').map(({{idx, checked, route_target, ...rest}}) => rest);
    payload = {{ schema_version: 'lj-fetch-manifest/v4', generated_at: new Date().toISOString(), papers }};
    fname = 'manifest.json';
  }}
  const blob = new Blob([JSON.stringify(payload, null, 2) + '\\n'], {{ type: 'application/json' }});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = fname;
  a.click();
  URL.revokeObjectURL(a.href);
}}
updateSummary();
</script>
</body>
</html>
"""


sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.store import create_once, report_conflicts


@report_conflicts
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Analyze lj-search v4 ledger into Markdown + one-screen editorial HTML cockpit.")
    ap.add_argument("--ledger", required=True, type=Path, help="Input JSON discovery ledger from discover_sources.py")
    ap.add_argument("--md-out", default="", help="Output path for search-landscape.md")
    ap.add_argument("--html-out", default="", help="Output path for one-screen horizontal search-landscape.html")
    ap.add_argument("--json-out", default="", help="Optional path for machine-readable bibliometric summary JSON")
    args = ap.parse_args(argv)

    payload = json.loads(args.ledger.read_text(encoding="utf-8-sig"))
    stats = analyze_ledger(payload)

    if args.json_out:
        jp = Path(args.json_out)
        jp.parent.mkdir(parents=True, exist_ok=True)
        create_once(jp, json.dumps(stats, ensure_ascii=False, indent=2) + "\n")
        print(f"Wrote bibliometric summary JSON: {jp}")

    if args.md_out:
        mp = Path(args.md_out)
        mp.parent.mkdir(parents=True, exist_ok=True)
        create_once(mp, render_landscape_markdown(stats))
        print(f"Wrote Markdown landscape report: {mp}")

    if args.html_out:
        hp = Path(args.html_out)
        hp.parent.mkdir(parents=True, exist_ok=True)
        create_once(hp, render_landscape_html(stats))
        print(f"Wrote one-screen HTML cockpit: {hp}")

    if not (args.md_out or args.html_out or args.json_out):
        print(render_landscape_markdown(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
