#!/usr/bin/env python3
"""Active scholarly & monograph discovery, graph coupling & manifest builder (`lj-search` v3.0).

Zero third-party dependencies (Python stdlib only).
Capabilities:
  1. Local-first corpus cross-check (`$LJ_PAPERS_DIR` / `--local-dir`) tagging `in_local_corpus`.
  2. Multi-database topic discovery across:
     - OpenAlex (`openalex`)
     - Semantic Scholar (`s2`)
     - Europe PMC (`europepmc`)
     - arXiv (`arxiv`)
     - HAL open archive (`hal`, strong European & French/multilingual repo coverage)
     - DOAB open-access monographs (`doab`)
     - DataCite datasets & software (`datacite`)
  3. Batched OpenAlex citation graph operations (zero S2 429 bottlenecks, optional JSON cache):
     - `--backward`: referenced works
     - `--forward`: citing works
     - `--cocitation`: works co-cited alongside seed(s)
     - `--bib-coupling`: recent works (catches 0-citation 2025-2026 papers!) sharing >=2 references with seed
  4. Work-cluster deduplication (`work_cluster_id`) collapsing preprints + published VoRs.
  5. Outputs discovery JSON (`--out`), Markdown ledger (`--md-out`), and `lj-fetch`-ready
     `manifest.json` (`--manifest-out`).
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import re
import sys
import sqlite3
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.store import create_once, report_conflicts
from _lj.policy import Denied, boundary, check_agent_source, external_args, public_json, require_external
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from cpu_guard import recommended_io_workers
from cli_runner import log_stage_telemetry  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from provider_tools import compress_search_query, deepseek_search, has_deepseek_api_key  # noqa: E402
from local_cache import ENTITY_TTL, SEARCH_TTL, SampleCache, metadata_get
from transport import transport
from console import console_print as print
from url_policy import executable_url, redact_url as _redact_url, redact_urls
from corpus_schema import clean_doi, compute_work_cluster_id, extract_arxiv_id, slugify_paper, strict_doi  # noqa: E402
from corpus_index import FOLDERS, MEDIA_FOLDERS, MEDIA_WORK_TYPES, SCHOLARLY_FOLDERS, is_scholarly_source

MEDIA_SOURCES = {"podcasts", "itunes"}

_ENV_EMAIL = (os.environ.get("UNPAYWALL_EMAIL") or os.environ.get("OPENALEX_EMAIL") or "").strip()
USER_AGENT = f"lj-search-discover/4.1 (mailto:{_ENV_EMAIL})" if _ENV_EMAIL else "lj-search-discover/4.1"
OPENALEX = "https://api.openalex.org"
OPENALEX_SELECT = ("id,doi,ids,title,display_name,publication_year,cited_by_count,is_retracted,"
                   "type,language,topics,open_access,best_oa_location,locations,primary_location,"
                   "authorships,abstract_inverted_index,has_content")
S2 = "https://api.semanticscholar.org/graph/v1"
ARXIV = "https://export.arxiv.org/api/query"
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
HAL = "https://api.archives-ouvertes.fr/search/"
DOAB = "https://directory.doabooks.org/rest/search"
DATACITE = "https://api.datacite.org/dois"
CROSSREF = "https://api.crossref.org/works"
AMINER = "https://api.aminer.cn/api/search/pub"
OPENLIBRARY = "https://openlibrary.org/search.json"
ITUNES_SEARCH = "https://itunes.apple.com/search"

_HOST_MIN_INTERVAL = {
    "openlibrary.org": 0.3,
    "itunes.apple.com": 0.35,
}


def _openalex_api_key() -> str:
    return (os.environ.get("OPENALEX_API_KEY") or "").strip()


def _http_get(
    url: str,
    timeout: int = 25,
    headers: dict[str, str] | None = None,
    retries: int = 2,
    cache_dir: Path | None = None,
    interval: float | None = None,
) -> tuple[int, str | None, str | None]:
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    def retrieve():
        return transport().get(url, headers=hdrs, timeout=timeout, retries=retries,
                               interval=interval if interval is not None else _HOST_MIN_INTERVAL.get(urllib.parse.urlsplit(url).hostname))
    path = urllib.parse.urlsplit(url).path.rstrip("/")
    ttl = (ENTITY_TTL if re.search(r"/(?:works|paper|dois)/.+", path)
           and not path.endswith(("/search", "/search/bulk", "/batch")) else SEARCH_TTL)
    status, raw, error = metadata_get("lj-search" if str(cache_dir) == "default" else cache_dir, url, hdrs, retrieve, ttl=ttl)
    return status, raw.decode("utf-8", errors="replace") if raw is not None else None, error


def _norm_title(title: str) -> str:
    """Unicode-aware title normalization preserving Latin diacritics, Cyrillic, Kana, Hangul, Han."""
    s = unicodedata.normalize("NFKC", (title or "").lower())
    return " ".join(re.findall(r"[^\W_]+", s, re.UNICODE))


def compile_source_query(phrases: list[str], source: str) -> str:
    """Compile adapter-appropriate query syntax (S2/DOAB/DataCite lack complex Boolean support)."""
    clean = [re.sub(r"\s+", " ", p).strip() for p in phrases if (p or "").strip()]
    if not clean:
        return ""
    src = source.lower()
    if src in ("s2", "doab", "datacite", "crossref", "aminer"):
        # Strip explicit Boolean operators; keep top concise plain concepts
        plain = re.sub(r"\b(?:AND|OR|NOT)\b", " ", " ".join(clean[:2]))
        plain = re.sub(r"[()\"']", " ", plain)
        return re.sub(r"\s+", " ", plain).strip()[:160]
    if src == "arxiv":
        # Concise top phrase for arXiv Atom query
        return clean[0][:140]
    if src in ("deepseek", "deepseek-search"):
        plain = re.sub(r"\b(?:AND|OR|NOT)\b", " ", " ".join(clean[:2]))
        return compress_search_query(plain, max_chars=104)
    if len(clean) == 1:
        return clean[0]
    # OpenAlex / Europe PMC / HAL support clean OR grouping across 2-3 phrases
    quoted = [f'"{p}"' if (" " in p and not re.search(r"[\u4e00-\u9fff]", p)) else p for p in clean[:3]]
    return " OR ".join(quoted)


def _reconstruct_abstract(inv_idx: dict[str, list[int]] | None, max_chars: int = 420) -> str:
    if not isinstance(inv_idx, dict) or not inv_idx:
        return ""
    pos: list[tuple[int, str]] = []
    for word, idxs in inv_idx.items():
        if isinstance(idxs, list):
            for i in idxs:
                pos.append((i, word))
    pos.sort(key=lambda x: x[0])
    text = " ".join(w for _, w in pos)
    return (text[:max_chars].rsplit(" ", 1)[0] + "…") if len(text) > max_chars else text


def _openalex_to_record(w: dict[str, Any], route: str) -> dict[str, Any]:
    doi = clean_doi(w.get("doi")) or None
    authors = [
        (a.get("author") or {}).get("display_name", "")
        for a in (w.get("authorships") or [])[:6]
    ]
    authors = [a for a in authors if a]
    pl = w.get("primary_location") or {}
    venue = ((pl.get("source") or {}).get("display_name") or "").strip()
    best_oa = w.get("best_oa_location") or {}
    locations = list(loc for loc in w.get("locations") or [] if isinstance(loc, dict))
    for location in (pl, best_oa):
        if location and location not in locations:
            locations.append(location)
    oa_locations = [loc for loc in locations if loc.get("is_oa") is True]
    oa_pdf = next((loc["pdf_url"] for loc in [best_oa, *oa_locations]
                   if loc.get("is_oa") is True and loc.get("pdf_url")
                   and clean_doi(loc.get("doi")).lower() in {"", (doi or "").lower()}), None)
    arxiv_id = extract_arxiv_id(doi)
    published_doi = None
    wtype = (w.get("type") or "").lower()
    for loc in w.get("locations") or []:
        if isinstance(loc, dict) and wtype == "preprint":
            if (loc.get("version") or "").lower() == "publishedversion" and ((loc.get("source") or {}).get("type") or "").lower() == "journal":
                if published_doi := clean_doi(loc.get("doi")):
                    break
    topics = [
        (t.get("display_name") or "").strip()
        for t in (w.get("topics") or [])[:4]
        if isinstance(t, dict) and (t.get("display_name") or "").strip()
    ]
    return {
        "title": (w.get("display_name") or w.get("title") or "").strip(),
        "authors": authors,
        "year": w.get("publication_year"),
        "venue": venue,
        "doi": doi,
        "published_doi": published_doi,
        "arxiv_id": arxiv_id,
        "openalex_id": w.get("id"),
        "pmcid": (w.get("ids") or {}).get("pmcid"),
        "pmid": (w.get("ids") or {}).get("pmid"),
        "has_content": w.get("has_content"),
        "doi_resolved_title": (w.get("display_name") or w.get("title") or "").strip(),
        "doi_resolved_authors": authors,
        "is_oa": (w.get("open_access") or {}).get("is_oa"),
        "all_locations": locations,
        "oa_locations": oa_locations,
        "oa_urls": [{"url": loc["pdf_url"], "license": loc.get("license"),
                     "source_doi": clean_doi(loc.get("doi")) or doi or "",
                     "version": loc.get("version"), "pdf": True}
                    for loc in oa_locations if loc.get("pdf_url")],
        "cited_by_count": w.get("cited_by_count") or 0,
        "is_retracted": bool(w.get("is_retracted")),
        "work_type": wtype,
        "language": (w.get("language") or "").strip().lower(),
        "topics": topics,
        "oa_pdf_url": oa_pdf,
        "abstract_snippet": _reconstruct_abstract(w.get("abstract_inverted_index")),
        "routes": [route],
        "matched_queries": [],
    }


def _paged(endpoint, params, limit, read_page, *, request, cursor=None, reserve=lambda: True,
           **request_options):
    """Consume bounded pages, preserving partial results and the first request URL."""
    first_url = f"{endpoint}?{urllib.parse.urlencode(params)}"
    rows, seen = [], set()
    total, pages, status, error = None, 0, 0, None
    while len(rows) < limit:
        url = f"{endpoint}?{urllib.parse.urlencode(params)}"
        status, raw, error = request(url, **request_options)
        pages += 1
        if status != 200 or not raw:
            break
        try:
            batch, reported, token = read_page(json.loads(raw))
        except (ValueError, TypeError, AttributeError):
            status, error = 502, "invalid provider metadata"
            break
        if total is None:
            total = reported
        rows.extend(batch[:limit - len(rows)])
        if not cursor or not batch or not token or token in seen or token == params.get(cursor) or len(rows) >= limit:
            break
        if not reserve():
            error = "page request budget exhausted"
            break
        seen.add(token)
        params[cursor] = token
    outcome = ("partial" if rows else "rate_limited" if status == 429 else "error") if status != 200 or error else (
        "zero_hits" if not rows else "truncated" if (total or 0) > len(rows) else "ok")
    return rows, {"route": "topic-search", "url": _redact_url(first_url), "http_status": status,
                  "error": error, "status": outcome, "total_available": total, "pages": pages}


def _positive_semantic_query(query):
    # Semantic retrieval is opt-in and accepts one positive concept, not Boolean syntax.
    return bool(query.strip()) and not re.search(
        r"\b(?:not|no|without|except|exclude\w*|excluding|versus|vs|and|or)\b|"
        r"(^|[\s(])[!-]\S|[|+]|\u4e0d\u542b|\u6392\u9664|\u9664\u5916|\u6ca1\u6709|\u65e0\u5173", query, re.I)


def search_openalex(
    query: str,
    year_from: int | None,
    year_to: int | None,
    limit: int,
    sort: str,
    mailto: str | None,
    cache_dir: Path | None = None,
    lang_filter: str = "",
    genre_hint: str = "",
    *, paginate=False, semantic=False, max_results=2000, reserve=lambda: True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    limit = min(limit, max_results)
    semantic = semantic and _positive_semantic_query(query)
    if semantic:
        limit, paginate, sort = min(limit, 50), False, "relevance"
    params = {"search.semantic" if semantic else "search": query,
              "per-page": str(min(limit, 200)), "select": OPENALEX_SELECT}
    if paginate or limit > 200:
        params["cursor"] = "*"
    filters: list[str] = []
    if semantic:
        if year_from and year_to:
            filters.append(f"publication_year:{year_from}-{year_to}" if year_from != year_to else f"publication_year:{year_from}")
        elif year_from:
            filters.append(f"publication_year:>{year_from - 1}")
        elif year_to:
            filters.append(f"publication_year:<{year_to + 1}")
    else:
        if year_from:
            filters.append(f"from_publication_date:{year_from}-01-01")
        if year_to:
            filters.append(f"to_publication_date:{year_to}-12-31")
    if lang_filter and re.fullmatch(r"[a-z]{2}", lang_filter.lower()):
        filters.append(f"language:{lang_filter.lower()}")
    if genre_hint == "book":
        filters.append("type:book|book-chapter")
    if filters:
        params["filter"] = ",".join(filters)
    if sort == "cited":
        params["sort"] = "cited_by_count:desc"
    elif sort == "recent":
        params["sort"] = "publication_date:desc"
    if mailto:
        params["mailto"] = mailto
    oa_key = _openalex_api_key()
    if oa_key:
        params["api_key"] = oa_key
    opts = {"interval": 1.0, "retries": 0} if semantic else {}
    rows, log = _paged(
        f"{OPENALEX}/works", params, limit,
        lambda data: (data.get("results") or [], (data.get("meta") or {}).get("count"),
                      (data.get("meta") or {}).get("next_cursor")),
        cursor="cursor" if "cursor" in params else None, reserve=reserve,
        request=_http_get, cache_dir=cache_dir, **opts,
    )
    recs = [_openalex_to_record(w, "openalex:semantic" if semantic else "openalex:search") for w in rows]
    log.update(source="openalex", query_sent=query, count=len(recs))
    return recs, log


def snowball_and_couple_openalex(
    seed_dois: list[str],
    backward: bool,
    forward: bool,
    cocitation: bool,
    bib_coupling: bool,
    year_from: int | None,
    limit: int,
    mailto: str | None,
    cache_dir: Path | None = None,
    resolved_seeds: dict[str, dict] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    logs: list[dict[str, Any]] = []
    seed_recs: list[dict[str, Any]] = []
    seed_oa_ids: list[str] = []
    all_ref_ids: list[str] = []
    out: list[dict[str, Any]] = []
    oa_key = _openalex_api_key()
    base_params: dict[str, str] = {"select": OPENALEX_SELECT + ",referenced_works"}
    if mailto:
        base_params["mailto"] = mailto
    if oa_key:
        base_params["api_key"] = oa_key

    for raw_d in seed_dois:
        clean_d = clean_doi(raw_d)
        if not clean_d:
            continue
        seed_url = f"{OPENALEX}/works/https://doi.org/{urllib.parse.quote(clean_d, safe='')}"
        if base_params:
            seed_url += f"?{urllib.parse.urlencode(base_params)}"
        prior = (resolved_seeds or {}).get(clean_d.lower())
        if prior is not None:
            st, raw, err = 200, json.dumps(prior), None
        else:
            st, raw, err = _http_get(seed_url, cache_dir=cache_dir)
        logs.append({"source": "openalex", "route": f"seed-lookup({clean_d})", "url": _redact_url(seed_url), "http_status": st, "error": err})
        if st != 200 or not raw:
            continue
        seed_raw = json.loads(raw)
        seed_recs.append(_openalex_to_record(seed_raw, "openalex:seed"))
        oid = (seed_raw.get("id") or "").rsplit("/", 1)[-1]
        if oid:
            seed_oa_ids.append(oid)
        refs = [r.rsplit("/", 1)[-1] for r in (seed_raw.get("referenced_works") or []) if r]
        all_ref_ids.extend(refs[:40])

    if not seed_oa_ids:
        return seed_recs, out, logs

    unique_refs = list(dict.fromkeys(all_ref_ids))[:45]

    def stage_result(route, url, status, error, records):
        return records, {"source": "openalex", "route": route, "url": _redact_url(url),
                         "http_status": status, "error": error, "count": len(records)}

    def forward_page():
        f_filters = [f"cites:{'|'.join(seed_oa_ids[:20 if forward else 10])}"]
        if year_from and forward:
            f_filters.append(f"from_publication_date:{year_from}-01-01")
        fp = dict(base_params, **{"filter": ",".join(f_filters), "sort": "cited_by_count:desc", "per-page": str(min(max(limit if forward else 0, 35 if cocitation else 0), 200))})
        f_url = f"{OPENALEX}/works?{urllib.parse.urlencode(fp)}"
        fst, fraw, ferr = _http_get(f_url, cache_dir=cache_dir)
        return f_url, fst, fraw, ferr

    def backward_stage():
        bp = dict(base_params, **{"filter": f"openalex:{'|'.join(unique_refs)}", "sort": "cited_by_count:desc", "per-page": str(min(len(unique_refs), 50))})
        b_url = f"{OPENALEX}/works?{urllib.parse.urlencode(bp)}"
        bst, braw, berr = _http_get(b_url, cache_dir=cache_dir)
        recs = [_openalex_to_record(w, "openalex:backward-refs") for w in (json.loads(braw).get("results") or [])] if (bst == 200 and braw) else []
        return stage_result("backward-refs", b_url, bst, berr, recs)

    def coupling_stage():
        top_refs = unique_refs[:25]
        bc_filters = [f"cites:{'|'.join(top_refs)}"]
        if year_from:
            bc_filters.append(f"from_publication_date:{year_from}-01-01")
        bcp = dict(base_params, **{"filter": ",".join(bc_filters), "sort": "publication_date:desc", "per-page": str(min(200, max(50, limit)))})
        bc_url = f"{OPENALEX}/works?{urllib.parse.urlencode(bcp)}"
        cst, craw, cerr = _http_get(bc_url, cache_dir=cache_dir)
        coupled: list[dict[str, Any]] = []
        if cst == 200 and craw:
            ref_set = set(top_refs)
            seed_set = set(seed_oa_ids)
            for w in json.loads(craw).get("results") or []:
                wid = (w.get("id") or "").rsplit("/", 1)[-1]
                if wid in seed_set:
                    continue
                w_refs = {r.rsplit("/", 1)[-1] for r in (w.get("referenced_works") or [])}
                overlap = len(w_refs & ref_set)
                if overlap >= 2:
                    rec = _openalex_to_record(w, f"openalex:bib-coupling(shared={overlap})")
                    coupled.append(rec)
        return stage_result("bib-coupling", bc_url, cst, cerr, coupled[:limit])

    def cocitation_stage(citation_page):
        cc_url, cst, craw, cerr = citation_page.result()
        co_counts: collections.Counter[str] = collections.Counter()
        if cst == 200 and craw:
            seed_set = set(seed_oa_ids)
            for citing_w in (json.loads(craw).get("results") or [])[:35]:
                for r in citing_w.get("referenced_works") or []:
                    rid = r.rsplit("/", 1)[-1]
                    if rid and rid not in seed_set:
                        co_counts[rid] += 1
        top_co = [rid for rid, cnt in co_counts.most_common(min(limit, 25)) if cnt >= 2]
        co_recs: list[dict[str, Any]] = []
        if top_co:
            lk_p = dict(base_params, **{"filter": f"openalex:{'|'.join(top_co)}", "per-page": str(len(top_co))})
            lk_url = f"{OPENALEX}/works?{urllib.parse.urlencode(lk_p)}"
            lst, lraw, _ = _http_get(lk_url, cache_dir=cache_dir)
            if lst == 200 and lraw:
                for w in json.loads(lraw).get("results") or []:
                    wid = (w.get("id") or "").rsplit("/", 1)[-1]
                    co_recs.append(_openalex_to_record(w, f"openalex:cocited(n={co_counts[wid]})"))
        return stage_result("cocitation", cc_url, cst, cerr, co_recs)

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, recommended_io_workers())) as pool:
        citation_page = pool.submit(forward_page) if forward or cocitation else None
        stages = []
        if backward and unique_refs:
            stages.append(pool.submit(backward_stage))
        if bib_coupling and unique_refs:
            stages.append(pool.submit(coupling_stage))
        if cocitation:
            stages.append(pool.submit(cocitation_stage, citation_page))
        if forward:
            url, status, raw, error = citation_page.result()
            rows = (json.loads(raw).get("results") or [])[:limit] if status == 200 and raw else []
            recs, log = stage_result("forward-cites", url, status, error,
                                     [_openalex_to_record(w, "openalex:forward-cites") for w in rows])
            out.extend(recs)
            logs.append(log)
        for stage in stages:
            recs, log = stage.result()
            out.extend(recs)
            logs.append(log)

    return seed_recs, out, logs


def seed_intersection_snowball_openalex(
    seed_raw_works: list[dict[str, Any]],
    min_overlap: int = 2,
    limit: int = 25,
    mailto: str | None = None,
    cache_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """High-SNR k>=2 seed-set intersection snowball (eliminates single-paper polite-citation dilution).

    1. Co-Referenced Ancestors (`openalex:coref(k>=2)`): works cited by >=min_overlap distinct seeds.
    2. Co-Citing Descendants (`openalex:cociting(k>=2)`): classic & recent (2022+) works that
       simultaneously cite >=min_overlap distinct seeds.
    """
    logs: list[dict[str, Any]] = []
    out: list[dict[str, Any]] = []
    oa_key = _openalex_api_key()
    base_params: dict[str, str] = {"select": OPENALEX_SELECT + ",referenced_works"}
    if mailto:
        base_params["mailto"] = mailto
    if oa_key:
        base_params["api_key"] = oa_key

    seed_ids: list[str] = []
    ref_counts: collections.Counter[str] = collections.Counter()
    for w in seed_raw_works:
        wid = (w.get("id") or "").rsplit("/", 1)[-1]
        if wid and wid not in seed_ids:
            seed_ids.append(wid)
        seen_in_w: set[str] = set()
        for r in w.get("referenced_works") or []:
            rid = r.rsplit("/", 1)[-1]
            if rid and rid not in seen_in_w:
                seen_in_w.add(rid)
                ref_counts[rid] += 1

    seed_set = set(seed_ids)
    eff_min = max(1, min_overlap if len(seed_ids) >= min_overlap else 1)

    # 1. Co-Referenced Intellectual Ancestors (cited by >= eff_min seeds)
    shared_anc_ids = [
        rid for rid, cnt in ref_counts.most_common(min(limit * 2, 45))
        if cnt >= eff_min and rid not in seed_set
    ][: min(limit, 30)]
    if shared_anc_ids:
        ap_p = dict(base_params, **{"filter": f"openalex:{'|'.join(shared_anc_ids)}", "per-page": str(len(shared_anc_ids))})
        ap_url = f"{OPENALEX}/works?{urllib.parse.urlencode(ap_p)}"
        ast, araw, aerr = _http_get(ap_url, cache_dir=cache_dir)
        anc_recs: list[dict[str, Any]] = []
        if ast == 200 and araw:
            for w in json.loads(araw).get("results") or []:
                wid = (w.get("id") or "").rsplit("/", 1)[-1]
                k = ref_counts.get(wid, eff_min)
                anc_recs.append(_openalex_to_record(w, f"openalex:coref(k={k})"))
        logs.append({"source": "openalex", "route": f"seed-coref(k>={eff_min})", "url": _redact_url(ap_url), "http_status": ast, "error": aerr, "count": len(anc_recs), "status": "ok" if ast == 200 else "error"})
        out.extend(anc_recs)

    # 2. Co-Citing Descendants & 2022+ Frontier (simultaneously citing >= eff_min seeds!)
    if len(seed_ids) >= 2:
        top_seeds = seed_ids[:20]
        seen_desc: set[str] = set()
        for tag, extra_flt in (("alltime", ""), ("recent2022", ",from_publication_date:2022-01-01")):
            cp = dict(
                base_params,
                **{
                    "filter": f"cites:{'|'.join(top_seeds)}{extra_flt}",
                    "sort": "cited_by_count:desc",
                    "per-page": "100",
                },
            )
            c_url = f"{OPENALEX}/works?{urllib.parse.urlencode(cp)}"
            cst, craw, cerr = _http_get(c_url, cache_dir=cache_dir)
            desc_recs: list[dict[str, Any]] = []
            if cst == 200 and craw:
                for cw in json.loads(craw).get("results") or []:
                    cwid = (cw.get("id") or "").rsplit("/", 1)[-1]
                    if not cwid or cwid in seed_set or cwid in seen_desc:
                        continue
                    cw_refs = {r.rsplit("/", 1)[-1] for r in (cw.get("referenced_works") or [])}
                    k = len(cw_refs & seed_set)
                    if k >= eff_min:
                        seen_desc.add(cwid)
                        desc_recs.append(_openalex_to_record(cw, f"openalex:cociting(k={k})"))
            logs.append({"source": "openalex", "route": f"seed-cociting-{tag}(k>={eff_min})", "url": _redact_url(c_url), "http_status": cst, "error": cerr, "count": len(desc_recs[:limit]), "status": "ok" if cst == 200 else "error"})
            out.extend(desc_recs[:limit])

    return out, logs


class S2RateBreaker:
    """Allow one unauthenticated probe at a time so a 429 stops queued jobs."""
    def __init__(self):
        self.tripped = threading.Event()
        self.probe = threading.Lock()
        self.probed = threading.Event()


def search_s2(query: str, year_from: int | None, year_to: int | None, limit: int,
              cache_dir: Path | None = None, *, systematic=False, breaker=None,
              reserve=lambda: True) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    api_key = (os.environ.get("SEMANTIC_SCHOLAR_API_KEY") or "").strip()
    bulk = systematic or limit > 30 or not api_key
    params = {"query": query,
              "fields": "title,authors,year,venue,citationCount,externalIds,openAccessPdf,abstract"}
    if year_from or year_to:
        params["year"] = f"{year_from or ''}-{year_to or ''}"
    hdrs = {"x-api-key": api_key} if api_key else {}
    breaker = breaker or S2RateBreaker()

    def request(url, **kwargs):
        if api_key:
            return _http_get(url, **kwargs)
        def unauthenticated_request():
            if breaker.tripped.is_set():
                return 429, None, "S2 per-run rate breaker open"
            status, raw, err = _http_get(url, **kwargs)
            if status == 429:
                breaker.tripped.set()
            return status, raw, err

        if not breaker.probed.is_set():
            with breaker.probe:
                if not breaker.probed.is_set():
                    reply = unauthenticated_request()
                    breaker.probed.set()
                    return reply
        return unauthenticated_request()

    def fetch(use_bulk):
        options = dict(params, limit=str(min(limit, 1000 if use_bulk else 30)))
        return _paged(f"{S2}/paper/search" + ("/bulk" if use_bulk else ""), options, limit,
                      lambda data: (data.get("data") or [], data.get("total"), data.get("token")),
                      cursor="token" if use_bulk else None, reserve=reserve, request=request,
                      headers=hdrs, cache_dir=cache_dir, retries=0)

    rows, log = fetch(bulk)
    if not bulk and log["http_status"] == 429 and reserve():
        rows, log = fetch(True)
    log["source"] = "semantic-scholar"
    recs: list[dict[str, Any]] = []
    for p in rows:
        ext = p.get("externalIds") or {}
        doi = clean_doi(ext.get("DOI")) or None
        aid = ext.get("ArXiv") or None
        abs_text = (p.get("abstract") or "").strip()
        if len(abs_text) > 420:
            abs_text = abs_text[:420].rsplit(" ", 1)[0] + "…"
        oa_url = (p.get("openAccessPdf") or {}).get("url") or (f"https://arxiv.org/pdf/{aid}.pdf" if aid else None)
        recs.append({
            "title": (p.get("title") or "").strip(),
            "authors": [a.get("name", "") for a in (p.get("authors") or [])[:6] if a.get("name")],
            "year": p.get("year"),
            "venue": (p.get("venue") or "").strip(),
            "doi": doi,
            "published_doi": doi if (doi and not doi.lower().startswith("10.48550/arxiv.")) else None,
            "arxiv_id": aid,
            "openalex_id": None,
            "cited_by_count": p.get("citationCount") or 0,
            "is_retracted": False,
            "work_type": "preprint" if (aid and not doi) else "",
            "oa_pdf_url": oa_url,
            "abstract_snippet": abs_text,
            "routes": ["s2:search"],
        })
    log["count"] = len(recs)
    return recs, log


def search_europepmc(query: str, year_from: int | None, year_to: int | None, limit: int,
                     cache_dir: Path | None = None, *, systematic=False, reserve=lambda: True
                     ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    q = query
    if year_from or year_to:
        y1 = year_from or 1900
        y2 = year_to or dt.date.today().year + 1
        q = f"({query}) AND PUB_YEAR:[{y1} TO {y2}]"
    params = {"query": q, "format": "json", "pageSize": str(min(limit, 1000)), "resultType": "core"}
    if systematic or limit > 1000:
        params["cursorMark"] = "*"
    rows, log = _paged(
        EPMC, params, limit,
        lambda data: ((data.get("resultList") or {}).get("result") or [], data.get("hitCount"),
                      data.get("nextCursorMark")),
        cursor="cursorMark" if "cursorMark" in params else None, reserve=reserve,
        request=_http_get, cache_dir=cache_dir,
    )
    log["source"] = "europepmc"
    recs: list[dict[str, Any]] = []
    for rec in rows:
        doi = clean_doi(rec.get("doi")) or None
        pmcid = rec.get("pmcid")
        is_oa = str(rec.get("isOpenAccess", "")).upper() == "Y"
        yr = int(rec["pubYear"]) if str(rec.get("pubYear", "")).isdigit() else None
        authors = [a.strip() for a in str(rec.get("authorString") or "").split(",") if a.strip()][:6]
        abs_txt = re.sub(r"<[^>]+>", " ", str(rec.get("abstractText") or "")).strip()
        if len(abs_txt) > 420:
            abs_txt = abs_txt[:420].rsplit(" ", 1)[0] + "…"
        recs.append({
            "title": (rec.get("title") or "").strip().rstrip("."),
            "authors": authors,
            "year": yr,
            "venue": (rec.get("journalTitle") or "").strip(),
            "doi": doi,
            "published_doi": None,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": int(rec.get("citedByCount") or 0),
            "is_retracted": "retracted" in str(rec.get("pubType") or "").lower(),
            "work_type": "preprint" if rec.get("source") == "PPR" else "journal-article",
            "pmcid": pmcid,
            "oa_pdf_url": f"https://europepmc.org/backend/ptpmcrender.fcgi?accid={pmcid}&blobtype=pdf" if (pmcid and is_oa) else None,
            "abstract_snippet": abs_txt,
            "routes": ["europepmc:search"],
        })
    log["count"] = len(recs)
    return recs, log


def search_arxiv(query: str, year_from: int | None, year_to: int | None, limit: int, sort: str, cache_dir: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    sort_by = "submittedDate" if sort == "recent" else "relevance"
    params = {
        "search_query": f"all:{query}",
        "start": "0",
        "max_results": str(min(limit, 30)),
        "sortBy": sort_by,
        "sortOrder": "descending",
    }
    url = f"{ARXIV}?{urllib.parse.urlencode(params)}"
    st, raw, err = _http_get(url, cache_dir=cache_dir)
    log = {"source": "arxiv", "route": "topic-search", "url": url, "http_status": st, "error": err, "count": 0}
    if st != 200 or not raw:
        return [], log
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom", "os": "http://a9.com/-/spec/opensearch/1.1/"}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        log["error"] = f"xml parse error: {exc}"
        return [], log
    tot_txt = (root.findtext("os:totalResults", "", ns) or "").strip()
    recs: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ns):
        raw_id = (entry.findtext("atom:id", "", ns) or "").strip()
        m = re.search(r"arxiv\.org/abs/([^\s]+)", raw_id)
        aid = re.sub(r"v\d+$", "", m.group(1)) if m else None
        published = (entry.findtext("atom:published", "", ns) or "").strip()
        year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
        if year_from and year and year < year_from:
            continue
        if year_to and year and year > year_to:
            continue
        title = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ns) or "")).strip()
        summary = re.sub(r"\s+", " ", (entry.findtext("atom:summary", "", ns) or "")).strip()
        if len(summary) > 420:
            summary = summary[:420].rsplit(" ", 1)[0] + "…"
        authors = [
            re.sub(r"\s+", " ", (a.findtext("atom:name", "", ns) or "")).strip()
            for a in entry.findall("atom:author", ns)[:6]
        ]
        pub_doi = clean_doi(entry.findtext("arxiv:doi", "", ns)) or None
        jref = (entry.findtext("arxiv:journal_ref", "", ns) or "").strip() or None
        recs.append({
            "title": title,
            "authors": [a for a in authors if a],
            "year": year,
            "venue": jref or "arXiv",
            "doi": pub_doi or (f"10.48550/arXiv.{aid}" if aid else None),
            "published_doi": pub_doi,
            "arxiv_id": aid,
            "openalex_id": None,
            "cited_by_count": 0,
            "is_retracted": False,
            "work_type": "journal-article" if pub_doi else "preprint",
            "oa_pdf_url": f"https://arxiv.org/pdf/{aid}.pdf" if aid else None,
            "abstract_snippet": summary,
            "routes": ["arxiv:search"],
        })
    log["count"] = len(recs)
    log["total_available"] = int(tot_txt) if tot_txt.isdigit() else len(recs)
    log["status"] = "zero_hits" if log["total_available"] == 0 else ("truncated" if log["total_available"] > len(recs) else "ok")
    return recs, log


def search_hal(query: str, year_from: int | None, year_to: int | None, limit: int, cache_dir: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    params: dict[str, str] = {
        "q": query,
        "wt": "json",
        "rows": str(min(limit, 25)),
        "fl": "title_s,authFullName_s,producedDateY_i,doiId_s,fileMain_s,journalTitle_s,abstract_s,docType_s",
    }
    if year_from or year_to:
        params["fq"] = f"producedDateY_i:[{year_from or '*'} TO {year_to or '*'}]"
    url = f"{HAL}?{urllib.parse.urlencode(params)}"
    st, raw, err = _http_get(url, cache_dir=cache_dir)
    log = {"source": "hal", "route": "topic-search", "url": url, "http_status": st, "error": err, "count": 0}
    if st != 200 or not raw:
        return [], log
    resp_obj = json.loads(raw).get("response") or {}
    docs = resp_obj.get("docs") or []
    recs: list[dict[str, Any]] = []
    for d in docs:
        titles = d.get("title_s") or []
        title = titles[0] if titles else ""
        if not title:
            continue
        abs_list = d.get("abstract_s") or []
        abs_txt = (abs_list[0] if abs_list else "")[:420]
        recs.append({
            "title": title.strip(),
            "authors": (d.get("authFullName_s") or [])[:6],
            "year": d.get("producedDateY_i"),
            "venue": d.get("journalTitle_s") or "HAL Archive",
            "doi": clean_doi(d.get("doiId_s")) or None,
            "published_doi": None,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": 0,
            "is_retracted": False,
            "work_type": d.get("docType_s") or "repository",
            "oa_pdf_url": d.get("fileMain_s") or None,
            "abstract_snippet": abs_txt,
            "routes": ["hal:search"],
        })
    log["count"] = len(recs)
    log["total_available"] = int(resp_obj.get("numFound") or len(recs))
    log["status"] = "zero_hits" if log["total_available"] == 0 else ("truncated" if log["total_available"] > len(recs) else "ok")
    return recs, log


def search_doab(query: str, limit: int, cache_dir: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    params = {"query": query, "expand": "bitstreams,metadata", "limit": str(min(limit, 15))}
    url = f"{DOAB}?{urllib.parse.urlencode(params)}"
    st, raw, err = _http_get(url, headers={"Accept": "application/json"}, cache_dir=cache_dir)
    log = {"source": "doab", "route": "monograph-search", "url": url, "http_status": st, "error": err, "count": 0}
    if st != 200 or not raw:
        return [], log
    items = json.loads(raw)
    if not isinstance(items, list):
        return [], log
    recs: list[dict[str, Any]] = []
    for it in items:
        title = (it.get("name") or "").strip()
        if not title:
            continue
        doi = None
        year = None
        authors: list[str] = []
        publisher = "DOAB Open Monograph"
        for md in it.get("metadata") or []:
            k, v = md.get("key", ""), str(md.get("value") or "").strip()
            if k in ("dc.identifier.doi", "oapen.identifier.doi") and not doi:
                doi = clean_doi(v) or None
            elif k == "dc.date.issued" and not year and len(v) >= 4 and v[:4].isdigit():
                year = int(v[:4])
            elif k in ("dc.contributor.author", "dc.contributor.editor") and v:
                authors.append(v)
            elif k == "publisher.name" and v:
                publisher = v
        pdf_url = None
        for bs in it.get("bitstreams") or []:
            ret = bs.get("retrieveLink") or ""
            if ret and "pdf" in str(bs.get("mimeType") or "").lower():
                pdf_url = f"https://directory.doabooks.org{ret}" if ret.startswith("/") else ret
                break
        recs.append({
            "title": title,
            "authors": authors[:6],
            "year": year,
            "venue": publisher,
            "doi": doi,
            "published_doi": None,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": 0,
            "is_retracted": False,
            "work_type": "book",
            "oa_pdf_url": pdf_url,
            "abstract_snippet": "",
            "routes": ["doab:monograph"],
        })
    log["count"] = len(recs)
    log["total_available"] = len(recs)
    log["status"] = "zero_hits" if not recs else "ok"
    return recs, log


def search_datacite(query: str, year_from: int | None, limit: int, cache_dir: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    params: dict[str, str] = {
        "query": query,
        "resource-type-id": "dataset",
        "page[size]": str(min(limit, 20)),
    }
    if year_from:
        params["registered"] = str(year_from)
    url = f"{DATACITE}?{urllib.parse.urlencode(params)}"
    st, raw, err = _http_get(url, cache_dir=cache_dir)
    log = {"source": "datacite", "route": "dataset-search", "url": url, "http_status": st, "error": err, "count": 0}
    if st != 200 or not raw:
        return [], log
    dc_obj = json.loads(raw)
    rows = dc_obj.get("data") or []
    recs: list[dict[str, Any]] = []
    for row in rows:
        attrs = row.get("attributes") or {}
        titles = attrs.get("titles") or []
        title = (titles[0].get("title") if titles and isinstance(titles[0], dict) else "") or ""
        if not title:
            continue
        creators = [c.get("name") or f"{c.get('givenName','')} {c.get('familyName','')}".strip() for c in (attrs.get("creators") or [])[:6]]
        recs.append({
            "title": title.strip(),
            "authors": [c for c in creators if c],
            "year": attrs.get("publicationYear"),
            "venue": attrs.get("publisher") or "DataCite Repository",
            "doi": clean_doi(attrs.get("doi")) or None,
            "published_doi": None,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": int(attrs.get("citationCount") or 0),
            "is_retracted": False,
            "work_type": "dataset",
            "oa_pdf_url": attrs.get("url") or None,
            "abstract_snippet": "",
            "routes": ["datacite:dataset"],
        })
    log["count"] = len(recs)
    log["total_available"] = int((dc_obj.get("meta") or {}).get("total") or len(recs))
    log["status"] = "zero_hits" if log["total_available"] == 0 else ("truncated" if log["total_available"] > len(recs) else "ok")
    return recs, log


def search_crossref(
    query: str,
    year_from: int | None,
    year_to: int | None,
    limit: int,
    mailto: str | None = None,
    cache_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query Crossref REST API (uses stricter `query.title` for CJK to prevent loose single-char noise)."""
    is_cjk = bool(re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", query or ""))
    params: dict[str, str] = {"query.title" if is_cjk else "query": query, "rows": str(min(limit, 25))}
    flt: list[str] = []
    if year_from:
        flt.append(f"from-pub-date:{year_from}-01-01")
    if year_to:
        flt.append(f"until-pub-date:{year_to}-12-31")
    if flt:
        params["filter"] = ",".join(flt)
    if mailto:
        params["mailto"] = mailto
    url = f"{CROSSREF}?{urllib.parse.urlencode(params)}"
    st, raw, err = _http_get(url, cache_dir=cache_dir)
    log: dict[str, Any] = {
        "source": "crossref", "route": "topic-search", "query_sent": query, "url": url,
        "http_status": st, "error": err, "count": 0, "total_available": None,
        "status": "rate_limited" if st == 429 else ("error" if st != 200 else "ok"),
    }
    if st != 200 or not raw:
        return [], log
    msg = json.loads(raw).get("message") or {}
    total_avail = int(msg.get("total-results") or 0)
    recs: list[dict[str, Any]] = []
    for it in msg.get("items") or []:
        titles = it.get("title") or []
        title = (titles[0] if titles else "").strip()
        if not title:
            continue
        authors = []
        for a in (it.get("author") or [])[:6]:
            if isinstance(a, dict):
                nm = f"{a.get('given', '')} {a.get('family', '')}".strip() or a.get("name", "")
                if nm:
                    authors.append(nm)
        issued = ((it.get("issued") or {}).get("date-parts") or [[None]])[0][0]
        venue = (it.get("container-title") or [""])[0]
        doi = clean_doi(it.get("DOI")) or None
        recs.append({
            "title": title,
            "authors": authors,
            "year": int(issued) if str(issued or "").isdigit() else None,
            "venue": venue.strip(),
            "doi": doi,
            "published_doi": doi,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": int(it.get("is-referenced-by-count") or 0),
            "is_retracted": False,
            "work_type": (it.get("type") or "journal-article").lower(),
            "language": (it.get("language") or ("zh" if re.search(r"[\u4e00-\u9fff]", title) else "")).lower(),
            "topics": [],
            "oa_pdf_url": None,
            "abstract_snippet": re.sub(r"<[^>]+>", " ", str(it.get("abstract") or "")).strip()[:420],
            "routes": ["crossref:search"],
            "matched_queries": [],
        })
    log["count"] = len(recs)
    log["total_available"] = total_avail
    log["status"] = "zero_hits" if total_avail == 0 else ("truncated" if total_avail > len(recs) else "ok")
    return recs, log


def search_aminer(query: str, limit: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Optional Tsinghua AMiner open API (active only when $AMINER_API_KEY is configured)."""
    api_key = os.environ.get("AMINER_API_KEY", "").strip()
    log: dict[str, Any] = {
        "source": "aminer", "route": "topic-search", "query_sent": query, "url": AMINER,
        "http_status": 0, "error": None, "count": 0, "total_available": None, "status": "skipped",
    }
    if not api_key:
        log["error"] = "AMINER_API_KEY not set"
        return [], log
    payload = json.dumps({"action": "query", "searchType": "pub", "queryString": query, "size": min(limit, 20)}).encode("utf-8")
    status, raw, error = transport().get(AMINER, data=payload, timeout=20,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "User-Agent": USER_AGENT})
    log["http_status"] = status
    if status != 200 or raw is None:
        log.update(error=error, status="rate_limited" if status == 429 else "error")
        return [], log
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        log.update(error="invalid_response", status="error")
        return [], log
    items = (data.get("data") or {}).get("hitList") or data.get("data") or []
    recs: list[dict[str, Any]] = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        title = (it.get("title_zh") or it.get("title") or "").strip()
        if not title:
            continue
        authors = [a.get("name_zh") or a.get("name") or "" for a in (it.get("authors") or [])[:6] if isinstance(a, dict)]
        doi = clean_doi(it.get("doi")) or None
        recs.append({
            "title": title,
            "authors": [a for a in authors if a],
            "year": it.get("year"),
            "venue": str((it.get("venue") or {}).get("raw") if isinstance(it.get("venue"), dict) else (it.get("venue") or "")).strip(),
            "doi": doi,
            "published_doi": doi,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": int(it.get("num_citation") or 0),
            "is_retracted": False,
            "work_type": "journal-article",
            "language": "zh" if re.search(r"[\u4e00-\u9fff]", title) else "",
            "topics": [],
            "oa_pdf_url": it.get("pdf") or None,
            "abstract_snippet": (it.get("abstract_zh") or it.get("abstract") or "")[:420],
            "routes": ["aminer:search"],
            "matched_queries": [],
        })
    log["count"] = len(recs)
    log["total_available"] = len(recs)
    log["status"] = "zero_hits" if not recs else "ok"
    return recs, log


def search_openlibrary(query: str, limit: int = 8, cache_dir: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query Open Library REST API for classic & modern scholarly monographs."""
    params = {"q": query, "limit": str(min(limit, 15)), "fields": "key,title,author_name,first_publish_year,publisher,isbn,language,edition_count"}
    url = f"{OPENLIBRARY}?{urllib.parse.urlencode(params)}"
    st, raw, err = _http_get(url, cache_dir=cache_dir)
    log: dict[str, Any] = {
        "source": "openlibrary", "route": "book-search", "query_sent": query, "url": url,
        "http_status": st, "error": err, "count": 0, "total_available": None,
        "status": "rate_limited" if st == 429 else ("error" if st != 200 else "ok"),
    }
    if st != 200 or not raw:
        return [], log
    data = json.loads(raw)
    docs = data.get("docs") or []
    recs: list[dict[str, Any]] = []
    for d in docs[:limit]:
        title = (d.get("title") or "").strip()
        if not title:
            continue
        key = d.get("key") or ""
        ol_url = f"https://openlibrary.org{key}" if key.startswith("/") else ""
        pubs = d.get("publisher") or []
        langs = d.get("language") or []
        lang_code = "zh" if any(l in ("chi", "zho", "zh") for l in langs) else ("en" if any(l in ("eng", "en") for l in langs) else "")
        recs.append({
            "title": title,
            "authors": [a for a in (d.get("author_name") or [])[:4] if a],
            "year": d.get("first_publish_year"),
            "venue": (pubs[0] if pubs else "Open Library Monograph"),
            "doi": None,
            "published_doi": None,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": int(d.get("edition_count") or 0),
            "is_retracted": False,
            "work_type": "book",
            "language": lang_code or ("zh" if re.search(r"[\u4e00-\u9fff]", title) else "en"),
            "topics": [],
            "oa_pdf_url": ol_url or None,
            "source_url": ol_url,
            "abstract_snippet": f"Editions: {d.get('edition_count') or 1}",
            "routes": ["openlibrary:book"],
            "matched_queries": [],
        })
    log["count"] = len(recs)
    log["total_available"] = int(data.get("numFound") or len(recs))
    log["status"] = "zero_hits" if not recs else ("truncated" if log["total_available"] > len(recs) else "ok")
    return recs, log


def search_itunes_podcasts(query: str, limit: int = 8, cache_dir: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query Apple iTunes Podcast Search API for interviews, lectures & episodes (returns metadata only)."""
    params = {"media": "podcast", "entity": "podcastEpisode", "term": query, "limit": str(min(limit, 15))}
    url = f"{ITUNES_SEARCH}?{urllib.parse.urlencode(params)}"
    st, raw, err = _http_get(url, cache_dir=cache_dir)
    log: dict[str, Any] = {
        "source": "itunes-podcasts", "route": "podcast-search", "query_sent": query, "url": url,
        "http_status": st, "error": err, "count": 0, "total_available": None,
        "status": "rate_limited" if st == 429 else ("error" if st != 200 else "ok"),
    }
    if st != 200 or not raw:
        return [], log
    data = json.loads(raw)
    items = data.get("results") or []
    recs: list[dict[str, Any]] = []
    for it in items[:limit]:
        title = (it.get("trackName") or "").strip()
        if not title:
            continue
        show = (it.get("collectionName") or "Podcast").strip()
        rdate = str(it.get("releaseDate") or "")
        yr = int(rdate[:4]) if len(rdate) >= 4 and rdate[:4].isdigit() else None
        ep_url = it.get("trackViewUrl") or it.get("episodeUrl") or ""
        audio_url = it.get("episodeUrl") or ""
        desc = re.sub(r"\s+", " ", str(it.get("description") or it.get("shortDescription") or "")).strip()[:320]
        recs.append({
            "title": title,
            "authors": [show],
            "year": yr,
            "venue": show,
            "doi": None,
            "published_doi": None,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": 0,
            "is_retracted": False,
            "work_type": "podcast-interview",
            "language": "zh" if re.search(r"[\u4e00-\u9fff]", title + show) else "en",
            "topics": [],
            "oa_pdf_url": ep_url or audio_url or None,
            "source_url": ep_url,
            "media_url": audio_url or ep_url,
            "feed_url": it.get("feedUrl") or "",
            "abstract_snippet": desc,
            "routes": ["itunes:podcast"],
            "matched_queries": [],
        })
    log["count"] = len(recs)
    log["total_available"] = int(data.get("resultCount") or len(recs))
    log["status"] = "zero_hits" if not recs else "ok"
    return recs, log


def search_deepseek_web(
    query: str,
    year_from: int | None = None,
    year_to: int | None = None,
    limit: int = 15,
    lang_filter: str = "",
    min_score: float = 1.2,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query DeepSeek official Search API (`POST /v1/tools/search`) for Chinese/grey/open-web sources."""
    log: dict[str, Any] = {
        "source": "deepseek-search",
        "route": "deepseek:search",
        "query_sent": "",
        "http_status": 0,
        "error": None,
        "count": 0,
        "total_available": None,
        "status": "ok",
    }
    if not has_deepseek_api_key():
        log["status"] = "skipped"
        log["error"] = "DEEPSEEK_API_KEY not set"
        return [], log

    q_parts = [query.strip()]
    if lang_filter and lang_filter in ("zh", "en", "fr", "de", "ja", "es", "ru"):
        q_parts.append(f"lang:{lang_filter}")
    if year_from:
        q_parts.append(f"after:{int(year_from)}")
    if year_to:
        q_parts.append(f"before:{int(year_to)}")
    q_built = compress_search_query(" ".join(p for p in q_parts if p), max_chars=128)
    log["query_sent"] = q_built

    res = deepseek_search(q_built, count=max(1, min(50, int(limit))), need_content=False, timeout=25, retries=2)
    log["http_status"] = int(res.get("http_status") or 0)
    if not res["ok"]:
        log["status"] = res.get("status") or "error"
        log["error"] = res.get("error") or "deepseek search failed"
        return [], log

    recs: list[dict[str, Any]] = []
    for it in res.get("results") or []:
        url = str(it.get("url") or "").strip()
        title = str(it.get("title") or "").strip()
        if not url or not title:
            continue
        score = float(it.get("rerank_score") or 0.0)
        if score < min_score:
            continue
        low_u = url.lower()
        low_t = title.lower()
        parsed_u = urllib.parse.urlparse(url)
        site_name = (it.get("site_name") or parsed_u.netloc or "Open Web").strip()
        date_str = str(it.get("date") or "")
        yr = int(date_str[:4]) if len(date_str) >= 4 and date_str[:4].isdigit() else None
        summary = re.sub(r"\s+", " ", str(it.get("summary") or it.get("snippet") or "")).strip()
        doi_m = re.search(r"10\.\d{4,9}/[^\s\)\]>\"',;]+", f"{url} {summary}")
        doi = clean_doi(doi_m.group(0)) if doi_m else None
        ax_id = extract_arxiv_id(url) or extract_arxiv_id(doi)

        if any(k in low_u for k in ("youtube.com", "youtu.be", "ted.com/talks", "podcasts.apple.com", "xiaoyuzhoufm.com", "podcast")) or any(k in low_t for k in ("podcast", "interview", "访谈", "播客", "演讲")):
            wtype = "podcast-interview"
        elif any(k in low_u for k in ("openlibrary.org", "/book", "doabooks.org")) or any(k in low_t for k in ("专著", "monograph")):
            wtype = "book"
        elif doi or ax_id or ".pdf" in low_u or any(k in low_u for k in ("arxiv.org", "ncbi.nlm.nih.gov", "europepmc.org", "nature.com", "science.org", "springer.com", "wiley.com", "ora.ox.ac.uk", "irgrid.ac.cn", "hal.")):
            wtype = "journal-article"
        else:
            wtype = "talk-essay"

        recs.append({
            "title": title,
            "authors": [site_name] if site_name else [],
            "year": yr,
            "venue": f"{site_name} (DeepSeek Search)",
            "doi": doi,
            "published_doi": doi,
            "arxiv_id": ax_id,
            "openalex_id": None,
            "cited_by_count": 0,
            "is_retracted": False,
            "work_type": wtype,
            "language": "zh" if re.search(r"[\u4e00-\u9fff]", title + summary[:120]) else (lang_filter or "en"),
            "topics": [],
            "oa_pdf_url": url if (".pdf" in low_u or ax_id or "/bitstreams/" in low_u) else None,
            "source_url": url,
            "media_url": url if wtype == "podcast-interview" else "",
            "abstract_snippet": summary[:420],
            "rerank_score": round(score, 3),
            "authority": int(it.get("authority") if it.get("authority") is not None else -1),
            "routes": ["deepseek:search"],
            "matched_queries": [],
        })
    log["count"] = len(recs)
    log["total_available"] = len(res.get("results") or [])
    log["status"] = "zero_hits" if not recs else "ok"
    return recs, log


def load_web_hits(web_hits_path: Path) -> list[dict[str, Any]]:
    """Ingest curated/open web search hits (seminal talks, Nobel interviews, essays, syllabi, podcasts)."""
    raw = public_json(web_hits_path.read_bytes())
    items = raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    recs: list[dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        title = (it.get("title") or "").strip()
        if not title:
            continue
        wtype = (it.get("work_type") or it.get("kind") or "talk-essay").strip().lower()
        url = (it.get("url") or it.get("source_url") or "").strip()
        media_url = (it.get("media_url") or (url if wtype in ("podcast-interview", "video-talk", "audio") else "")).strip()
        authors = it.get("authors") or []
        if isinstance(authors, str):
            authors = [a.strip() for a in authors.split(",") if a.strip()]
        recs.append({
            "title": title,
            "authors": authors[:6],
            "year": it.get("year"),
            "venue": (it.get("venue") or it.get("source") or "Open Web").strip(),
            "doi": clean_doi(it.get("doi")) or None,
            "published_doi": clean_doi(it.get("doi")) or None,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": int(it.get("cited_by_count") or 0),
            "is_retracted": False,
            "work_type": wtype,
            "language": (it.get("language") or ("zh" if re.search(r"[\u4e00-\u9fff]", title) else "en")).lower(),
            "topics": list(it.get("topics") or []),
            "oa_pdf_url": url or None,
            "source_url": url,
            "media_url": media_url,
            "abstract_snippet": (it.get("snippet") or it.get("abstract_snippet") or "")[:360],
            "routes": ["web:search"],
            "matched_queries": list(it.get("matched_queries") or []),
            "retrieved_at": it.get("retrieved_at") or dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
            "web_query": it.get("query") or "",
            **({"relevance_override": int(it["relevance_score"])} if it.get("verified_permalink") and it.get("relevance_score") is not None else {}),
        })
    return recs


def recall_local_all_media(local_raw_root: Path, anchor_terms: list[str], max_items: int = 25,
                           include_media: bool = False, *, heads=None) -> list[dict[str, Any]]:
    if not local_raw_root or not local_raw_root.is_dir():
        return []
    pools = (True, False) if include_media else (True,)
    return [record for scholarly in pools
            for record in _recall_local_pool(local_raw_root, anchor_terms, max_items, heads, scholarly)]


def _recall_local_pool(local_raw_root, anchor_terms, max_items, heads, scholarly):
    from corpus_index import recall_all_media_fts
    try:
        if heads is None:
            hits = recall_all_media_fts(local_raw_root, anchor_terms, max_items, scholarly=scholarly)
            if hits:
                return hits
    except (OSError, sqlite3.Error):
        pass
    with SampleCache() as cache:
        return _recall_local(local_raw_root, anchor_terms, max_items, heads, cache, scholarly)


def _recall_local(local_raw_root, anchor_terms, max_items, heads, cache, scholarly):
    """Rank passages only within the selected local corpus roles."""
    from search_local_corpus import _is_excluded_md, parse_frontmatter

    terms = [t.strip().lower() for t in anchor_terms if len(t.strip()) >= 2]
    if not terms:
        return []

    scored: list[tuple[int, dict[str, Any]]] = []
    for relative in SCHOLARLY_FOLDERS if scholarly else MEDIA_FOLDERS:
        folder = local_raw_root / relative
        wtype, venue_lbl = FOLDERS[relative]
        if not folder.is_dir():
            continue
        prov_map: dict[str, dict[str, Any]] = {}
        prov_p = folder / "_provenance.jsonl"
        if prov_p.is_file():
            for ln in prov_p.read_text(encoding="utf-8", errors="replace").splitlines():
                if not ln.strip():
                    continue
                try:
                    obj = json.loads(ln)
                    sl = str(obj.get("slug") or "").lower()
                    if sl:
                        prov_map[sl] = obj
                except Exception:
                    continue
        for md in sorted(folder.rglob("*.md")):
            if (_is_excluded_md(md) or _is_excluded_md(md.resolve())
                    or not md.resolve().is_relative_to(folder.resolve())):
                continue
            slug = md.stem
            try:
                raw = md.read_bytes()
            except OSError:
                continue
            head = raw[:20000].decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")[:4000]
            prov = prov_map.get(slug.lower()) or {}
            if scholarly and not is_scholarly_source({**prov, **parse_frontmatter(head)[0]}):
                continue
            if heads is not None:
                heads[md] = head
            h1_m = re.search(r"(?m)^#\s+(.+)$", head)
            title_m = re.search(r"(?m)^title:\s*[\"']?(.+?)[\"']?\s*$", head)
            title = (prov.get("title") or (title_m.group(1).strip() if title_m else "") or (h1_m.group(1).strip() if h1_m else "") or slug.replace("-", " "))
            title_slug_l = (slug + " " + title).lower()
            counts = cache.term_counts(raw, terms)
            score = 0
            distinct_hits: list[str] = []
            title_hit = False
            for t, cnt in zip(terms, counts):
                is_compound = (" " in t) or (len(t) >= 4 and bool(re.search(r"[\u4e00-\u9fff]", t)))
                if t in title_slug_l:
                    score += (8 if is_compound else 5)
                    title_hit = True
                    distinct_hits.append(t)
                elif cnt:
                    score += (3 if is_compound else 1) + min(cnt, 2)
                    distinct_hits.append(t)
            # Require either a strong title/slug match OR >=2 distinct anchor concepts in body (prevents single-word noise)
            if not (title_hit or (len(distinct_hits) >= 2 and score >= 6)):
                continue
            yr_m = re.search(r"\b(19\d{2}|20[0-2]\d)\b", slug + " " + str(prov.get("year") or ""))
            yr = int(yr_m.group(1)) if yr_m else None
            au = prov.get("authors") or []
            if isinstance(au, str):
                au = [au]
            recs_item = {
                "title": title,
                "authors": au[:4],
                "year": yr,
                "venue": venue_lbl,
                "doi": clean_doi(prov.get("doi")) or None,
                "published_doi": clean_doi(prov.get("doi")) or None,
                "arxiv_id": None,
                "openalex_id": None,
                "cited_by_count": 0,
                "is_retracted": False,
                "work_type": wtype,
                "language": "zh" if re.search(r"[\u4e00-\u9fff]", title) else "en",
                "topics": [],
                "oa_pdf_url": md.as_uri(),
                "source_url": md.as_uri(),
                "local_path": str(md),
                "slug": slug,
                "in_local_corpus": True,
                "abstract_snippet": f"本地命中: {', '.join(dict.fromkeys(distinct_hits[:5]))}",
                "routes": [f"local:{folder.name}"],
                "matched_queries": [],
            }
            scored.append((score, recs_item))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [it for _, it in scored[:max_items]]


_GENERIC_TOPIC_STOP = {
    "the", "and", "for", "with", "from", "how", "what", "why", "good", "best", "new", "make",
    "study", "studies", "analysis", "review", "approach", "system", "model", "data",
    "如何", "怎么", "什么", "一个", "好的", "研究", "分析", "机制", "模式", "探讨", "基于", "影响",
}
_ZH_SPLIT_RE = re.compile(r"[，,。；;：:？?！!（）()《》“”\"'\s/、的与和及中在为是对如何怎么什么一个好的]+")


def _title_core_key(title: str) -> str:
    """Strip subtitles and edition suffixes so local/OpenLibrary/web editions deduplicate cleanly."""
    t = unicodedata.normalize("NFKC", (title or "").lower())
    t = re.split(r"[:：—–(（]", t, maxsplit=1)[0]
    t = re.sub(r"\b(?:\d+(?:st|nd|rd|th)|first|second|third|fourth|fifth)\s+ed(?:ition)?\b", "", t)
    t = re.sub(r"第[一二三四五六七八九十\d]+版", "", t)
    words = re.findall(r"[^\W_]+", t, re.UNICODE)
    return " ".join(words[:5])


def apply_relevance_gate(
    records: list[dict[str, Any]],
    topic: str,
    query_phrases: list[str],
    extra_terms: list[str] | None = None,
) -> None:
    """Topic-Aware Zero-Junk Relevance Gate (adjudicated via 6-lineage lj-review (multi-model mode)).

    - Preserves topic-bearing terms (never deletes 'question'/'problem'/'科学问题' when they ARE the topic!)
    - Avoids greedy CJK slicing; uses explicit phrases + particle-split 2-6 char CJK terms + EN word boundaries.
    - Only `openalex:seed`, `openalex:cocited`, and `local:` bypass lexical noise filtering; `forward-cites`,
      `openlibrary`, `itunes`, and `web` hits are ALL lexically checked (floor=1 for verified curated leads, never blind 3).
    """
    topic_l = unicodedata.normalize("NFKC", (topic or "").lower())
    # Topic-aware stopword filter: keep any word that appears directly in the topic itself!
    eff_stop = {w for w in _GENERIC_TOPIC_STOP if w not in topic_l}

    anchor_phrases: list[str] = []
    anchor_en_tokens: set[str] = set()
    anchor_zh_terms: set[str] = set()

    raw_inputs = [topic] + list(query_phrases or []) + list(extra_terms or [])
    for txt in raw_inputs:
        s = unicodedata.normalize("NFKC", (txt or "").strip().lower())
        if not s:
            continue
        for seg in re.split(r"[,;/()（）？?！!：:]+", s):
            seg = seg.strip()
            if not seg:
                continue
            if re.search(r"[\u4e00-\u9fff]", seg):
                for chunk in _ZH_SPLIT_RE.split(seg):
                    chunk = chunk.strip()
                    if len(chunk) >= 2 and chunk not in eff_stop:
                        anchor_zh_terms.add(chunk)
                        if len(chunk) >= 3:
                            anchor_phrases.append(chunk)
                        # Add 2-4 char sliding CJK phrases for longer compounds (never arbitrary mid-word cuts)
                        if len(chunk) > 4:
                            for n_len in (2, 3, 4):
                                for pos in range(0, len(chunk) - n_len + 1):
                                    sub = chunk[pos : pos + n_len]
                                    if sub not in eff_stop:
                                        anchor_zh_terms.add(sub)
            else:
                words = [w for w in re.findall(r"[a-z0-9-]{3,}", seg) if w not in eff_stop]
                if len(words) >= 2:
                    anchor_phrases.append(" ".join(words[:3]))
                for w in words:
                    if len(w) >= 4 or w in topic_l:
                        anchor_en_tokens.add(w)

    anchor_phrases = list(dict.fromkeys(anchor_phrases))[:100]
    en_word_res = {tok: re.compile(rf"\b{re.escape(tok)}\b", re.IGNORECASE) for tok in list(anchor_en_tokens)[:120]}

    for r in records:
        routes = r.get("routes") or []
        if r.get("relevance_override") is not None:
            r["relevance_score"] = int(r["relevance_override"])
            r["is_noise"] = r["relevance_score"] <= 0
            continue

        # Seeds, local holdings, and high-SNR k>=2 seed-intersection graph items bypass blind lexical drop (judged by semantic_screen.py!)
        if r.get("in_local_corpus") or any(
            rt.startswith(("local:", "openalex:seed", "deep-research:", "openalex:coref(", "openalex:cociting(")) for rt in routes
        ):
            r["relevance_score"] = 3
            r["is_noise"] = False
            continue

        title_l = unicodedata.normalize("NFKC", (r.get("title") or "").lower())
        abs_l = unicodedata.normalize("NFKC", (r.get("abstract_snippet") or "").lower())
        venue_l = unicodedata.normalize("NFKC", (r.get("venue") or "").lower())
        topics_l = " ".join(r.get("topics") or []).lower()
        body = f"{title_l} {abs_l} {venue_l} {topics_l}"

        score = 0
        title_phrase_hits = sum(1 for p in anchor_phrases if p in title_l)
        body_phrase_hits = sum(1 for p in anchor_phrases if p in body)
        title_en_hits = sum(1 for rx in en_word_res.values() if rx.search(title_l))
        body_en_hits = sum(1 for rx in en_word_res.values() if rx.search(body))
        title_zh_hits = sum(1 for z in anchor_zh_terms if len(z) >= 2 and z in title_l)
        body_zh_hits = sum(1 for z in anchor_zh_terms if len(z) >= 2 and z in body)

        if title_phrase_hits >= 1:
            score += 2
        elif body_phrase_hits >= 1:
            score += 1

        if title_en_hits >= 2 or title_zh_hits >= 2:
            score += 2
        elif (title_en_hits == 1 and body_en_hits >= 2) or (title_zh_hits == 1 and body_zh_hits >= 2):
            score += 1
        elif body_en_hits >= 3 or body_zh_hits >= 3:
            score += 1

        # Crossref CJK strictness: must hit either a >=3-char anchor phrase OR >=2 distinct >=2-char CJK terms in title
        is_crossref_only = all(rt.startswith("crossref:") for rt in routes) and bool(routes)
        if is_crossref_only and re.search(r"[\u4e00-\u9fff]", title_l):
            strong_zh_phrase = any(p in title_l for p in anchor_phrases if re.search(r"[\u4e00-\u9fff]", p) and len(p) >= 3)
            if not (strong_zh_phrase or title_zh_hits >= 2):
                score = 0

        # Non-exempt secondary channels (openlibrary / itunes / web / backward / forward): still lexically checked!
        is_curated_channel = any(rt.startswith(("web:", "openlibrary:", "itunes:", "openalex:backward-refs")) for rt in routes)
        if score == 0 and is_curated_channel and (body_en_hits >= 1 or body_zh_hits >= 1):
            score = 1

        # Multi-lineage consensus (>=2 framers) protects valid metaphorical titles from harsh lexical drop
        if score == 0 and len(r.get("matched_framers") or []) >= 2:
            score = 1

        if score == 0:
            r["relevance_score"] = 0
            r["is_noise"] = True
            r["is_blindspot_gem"] = False
        else:
            r["relevance_score"] = min(3, score)
            r["is_noise"] = False


def parse_seed_report(report_path: Path, *, for_remote: bool = False) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Parse a ChatGPT / Gemini Deep Research Markdown report into seed records, DOIs, and book titles."""
    text = report_path.read_text(encoding="utf-8-sig")
    if for_remote:
        check_agent_source(text)
    recs: list[dict[str, Any]] = []
    dois: list[str] = []
    books: list[str] = []
    seen_urls: set[str] = set()

    rn = report_path.name.lower()
    dr_eng = "chatgpt" if "chatgpt" in rn else ("gemini" if "gemini" in rn else ("grok" if "grok" in rn else ("deepseek" if "deepseek" in rn else "report")))
    dr_route = f"deep-research:{dr_eng}"

    # 1. Extract all explicit DOIs (capped to prevent noisy bibliography tail explosion)
    for raw_d in re.findall(r"10\.\d{4,9}/[^\s\)\]>\"',;`]+", text):
        cd = clean_doi(raw_d.rstrip(".*"))
        if cd and cd not in dois and len(dois) < 40:
            dois.append(cd)

    # 1b. Extract explicit arXiv IDs (including bulleted/numbered `**...**` lines)
    seen_arxiv: set[str] = set()
    for ax_m in re.finditer(r"(?m)^\s*(?:[-*+]|\d+[.)])?\s*\*\*([^\n]{10,280}arXiv:(\d{4}\.\d{4,5})[^\n]*)\*\*", text):
        line_txt, ax_id = ax_m.group(1), ax_m.group(2)
        if ax_id in seen_arxiv:
            continue
        seen_arxiv.add(ax_id)
        q_title = re.search(r"[“\"]([^”\"]{6,160})[”\"]", line_txt)
        yr_m = re.search(r"\b(19\d{2}|20[0-2]\d)\b", line_txt)
        au_part = line_txt.split(".")[0].strip()[:80]
        recs.append({
            "title": (q_title.group(1).rstrip(".,") if q_title else f"arXiv:{ax_id}").strip(),
            "authors": [au_part] if au_part else [],
            "year": int(yr_m.group(1)) if yr_m else None,
            "venue": "arXiv (Deep Research Seed)",
            "doi": f"10.48550/arXiv.{ax_id}",
            "published_doi": None,
            "arxiv_id": ax_id,
            "openalex_id": None,
            "cited_by_count": 0,
            "is_retracted": False,
            "work_type": "preprint",
            "language": "en",
            "topics": [],
            "oa_pdf_url": f"https://arxiv.org/pdf/{ax_id}.pdf",
            "source_url": f"https://arxiv.org/abs/{ax_id}",
            "abstract_snippet": f"Extracted arXiv seed from {report_path.name}",
            "routes": [dr_route],
            "dr_engines": [dr_eng],
            "matched_queries": [],
        })

    # 2. Extract Markdown links [Title](URL)
    for raw_t, raw_u in re.findall(r"\[([^\]]{4,180})\]\((https?://[^\s\)]+)\)", text):
        url = raw_u.strip().rstrip(".,;")
        if url in seen_urls or "vertexaisearch.cloud.google.com" in url:
            continue
        parsed_u = urllib.parse.urlparse(url)
        if not parsed_u.path or parsed_u.path == "/":
            continue
        seen_urls.add(url)
        low_u = url.lower()
        low_t = raw_t.lower()
        if any(k in low_u for k in ("youtube.com", "youtu.be", "ted.com/talks", "podcasts.apple.com", "xiaoyuzhoufm.com", "podcast", "nobelprize.org")) or any(k in low_t for k in ("podcast", "interview", "lecture", "talk", "访谈", "播客", "演讲")):
            wtype = "podcast-interview"
        elif any(k in low_u for k in ("openlibrary.org", "press.uchicago.edu", "global.oup.com", "mitpress", "goodreads.com", "/book")) or any(k in low_t for k in ("book", "专著", "edition")):
            wtype = "book"
        elif "doi.org/" in low_u or any(k in low_u for k in ("nature.com", "science.org", "cell.com", "arxiv.org", "pubmed", "ncbi.nlm.nih.gov", "springer.com", "wiley.com", "jstor.org", "pnas.org")):
            wtype = "journal-article"
        else:
            wtype = "talk-essay"
        doi_m = re.search(r"10\.\d{4,9}/[^\s\)\]>\"',;]+", url)
        yr_m = re.search(r"\b(19\d{2}|20[0-2]\d)\b", raw_t)
        recs.append({
            "title": raw_t.strip(),
            "authors": [],
            "year": int(yr_m.group(1)) if yr_m else None,
            "venue": f"Deep Research Seed ({parsed_u.netloc})",
            "doi": clean_doi(doi_m.group(0)) if doi_m else None,
            "published_doi": clean_doi(doi_m.group(0)) if doi_m else None,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": 0,
            "is_retracted": False,
            "work_type": wtype,
            "language": "zh" if re.search(r"[\u4e00-\u9fff]", raw_t) else "en",
            "topics": [],
            "oa_pdf_url": url,
            "source_url": url,
            "media_url": url if wtype == "podcast-interview" else "",
            "abstract_snippet": f"Extracted from Deep Research report: {report_path.name}",
            "routes": [dr_route],
            "dr_engines": [dr_eng],
            "matched_queries": [],
        })

    # 2b. Extract bold citation lines lacking DOI/arXiv (supports bare & bulleted/numbered `**...**`, rejecting section headings)
    heading_prefix_re = re.compile(r"^(?:section|part|chapter|phase|stage|table|figure|step|track|第[一二三四五六七八九十\d]+[章节部分步])\b", re.I)
    for b_line in re.findall(r"(?m)^\s*(?:[-*+]|\d+[.)])?\s*\*\*([^\n]{14,280})\*\*", text):
        if "10." in b_line or "arXiv:" in b_line:
            continue
        yr_m = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", b_line)
        if not yr_m:
            continue
        au_part = b_line.split(yr_m.group(1))[0].strip(" .,-—()（）:：")[:80]
        if not au_part or re.fullmatch(r"\d+", au_part) or heading_prefix_re.search(au_part):
            continue
        q_m = re.search(r"[“\"《]([^”\"》]{4,140})[”\"》]", b_line)
        it_m = re.search(r"(?:\*|_)([A-Z][A-Za-z0-9 :,'’-]{5,80})(?:\*|_)", b_line)
        title = (q_m.group(1) if q_m else (it_m.group(1) if it_m else "")).rstrip(".,").strip()
        if not title or len(title) < 4:
            continue
        low_b = b_line.lower()
        if any(k in low_b for k in ("podcast", "interview", "nobel lecture", "colloquium", "biographical", "访谈", "演讲")):
            wtype = "podcast-interview"
        elif any(k in low_b for k in ("press", "edition", "ed.", "heinemann", "books", "methuen", "institution")) or (it_m and not q_m):
            wtype = "book"
        else:
            wtype = "journal-article"
        au_part = b_line.split(yr_m.group(1))[0].strip(" .,-—")[:80]
        recs.append({
            "title": title,
            "authors": [au_part] if au_part else [],
            "year": int(yr_m.group(1)),
            "venue": f"Deep Research Seed ({report_path.stem})",
            "doi": None,
            "published_doi": None,
            "arxiv_id": None,
            "openalex_id": None,
            "cited_by_count": 0,
            "is_retracted": False,
            "work_type": wtype,
            "language": "zh" if re.search(r"[\u4e00-\u9fff]", title) else "en",
            "topics": [],
            "oa_pdf_url": None,
            "source_url": "",
            "abstract_snippet": b_line[:240],
            "routes": [dr_route],
            "dr_engines": [dr_eng],
            "matched_queries": [],
        })

    # 3. Extract italicized/bracketed book leads (*Title*, _Title_, 《书名》; bounded)
    for m_b in re.findall(r"(?:\*([A-Z][A-Za-z0-9 :,'’-]{6,65})\*|_([A-Z][A-Za-z0-9 :,'’-]{6,65})_|《([^》]{3,30})》)", text):
        cand = (m_b[0] or m_b[1] or m_b[2] or "").strip()
        # Skip short journal names (Nature, Science, Cell, Molecular Cell, Genome Biology)
        if cand.lower() in ("nature", "science", "cell", "molecular cell", "genome biology", "organization", "nature communications", "nature medicine", "american sociological review", "academy of management review", "rand journal of economics", "journal of finance", "philosophy of the social sciences", "npj artificial intelligence", "bmc health services research"):
            continue
        if cand and cand not in books and len(books) < 8:
            books.append(cand)
    return recs, dois, books


def build_media_manifest(records: list[dict[str, Any]], include_local: bool = False) -> dict[str, Any]:
    """Build a media-lead manifest for explicit lj-capture follow-up."""
    media_items: list[dict[str, Any]] = []
    for r in records:
        if r.get("is_retracted") or r.get("is_noise"):
            continue
        if r.get("in_local_corpus") and not include_local:
            continue
        wt = (r.get("work_type") or "").lower()
        if wt not in MEDIA_WORK_TYPES:
            continue
        source_url = executable_url(r.get("source_url"))
        audio_url = executable_url(r.get("media_url"))
        url = audio_url or source_url or executable_url(r.get("oa_pdf_url"))
        if not url:
            continue
        media_items.append({
            "slug": r.get("slug") or slugify_paper(r.get("year"), (r.get("authors") or ["media"])[0], r.get("title") or ""),
            "kind": wt,
            "title": r.get("title") or "",
            "show_or_speaker": ", ".join((r.get("authors") or [])[:3]) or r.get("venue") or "",
            "year": r.get("year"),
            "url": source_url or url,
            "audio_url": audio_url,
            "feed_url": executable_url(r.get("feed_url")),
            "language": r.get("language") or "en",
        })
    return {
        "schema_version": "lj-fetch (Track B)-manifest/v1",
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "items": media_items,
    }


def fetch_openalex_landscape_stats(
    query: str,
    year_from: int | None = None,
    year_to: int | None = None,
    mailto: str | None = None,
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Fetch lightweight OpenAlex `group_by` global counts (year, type, language, top venues)."""
    filters = [f"default.search:{query}"]
    if year_from:
        filters.append(f"from_publication_date:{year_from}-01-01")
    if year_to:
        filters.append(f"to_publication_date:{year_to}-12-31")
    flt_str = ",".join(filters)
    out: dict[str, Any] = {"query": query, "total_indexed": 0, "by_year": [], "by_type": [], "by_language": [], "top_venues": []}
    oa_key = _openalex_api_key()
    specs = [
        ("publication_year", "by_year", 40),
        ("type", "by_type", 12),
        ("language", "by_language", 12),
        ("primary_location.source.id", "top_venues", 12),
    ]

    def _fetch_group(spec: tuple[str, str, int]) -> tuple[str, int, list[dict[str, Any]]]:
        field, target_key, cap = spec
        params: dict[str, str] = {"filter": flt_str, "group_by": field, "per-page": str(cap)}
        if mailto:
            params["mailto"] = mailto
        if oa_key:
            params["api_key"] = oa_key
        url = f"{OPENALEX}/works?{urllib.parse.urlencode(params)}"
        st, raw, _ = _http_get(url, cache_dir=cache_dir)
        if st != 200 or not raw:
            return target_key, 0, []
        data = json.loads(raw)
        tot = int((data.get("meta") or {}).get("count") or 0)
        groups = [
            {"key": str(g.get("key") or ""), "name": str(g.get("key_display_name") or g.get("key") or ""), "count": int(g.get("count") or 0)}
            for g in (data.get("group_by") or data.get("results") or [])[:cap]
            if isinstance(g, dict)
        ]
        return target_key, tot, groups

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for target_key, tot, groups in pool.map(_fetch_group, specs):
            if tot and not out["total_indexed"]:
                out["total_indexed"] = tot
            out[target_key] = groups
    return out


def compute_stratified_rrf(records: list[dict[str, Any]], k: int = 60) -> None:
    """Stratified Family-Capped RRF: caps near-duplicate queries within each (lang, family) so English repetition cannot drown regional/unique gems."""
    for r in records:
        mqs = r.get("matched_queries") or []
        best_by_family: dict[str, float] = {}
        framers_set: set[str] = set()
        buckets_set: set[str] = set()
        langs_set: set[str] = set()
        for de in r.get("dr_engines") or []:
            if de and de != "report":
                framers_set.add(str(de))
        for mq in mqs:
            fam = str(mq.get("family") or f"{mq.get('lang', 'en')}:{mq.get('query_id', 'q')}")
            rank = max(1, int(mq.get("rank") or 1))
            score = 1.0 / (k + rank)
            if score > best_by_family.get(fam, 0.0):
                best_by_family[fam] = score
            for fr in mq.get("framers") or []:
                framers_set.add(fr)
            if mq.get("bucket"):
                buckets_set.add(str(mq["bucket"]))
            if mq.get("lang"):
                langs_set.add(str(mq["lang"]).lower())

        graph_routes = [rt for rt in (r.get("routes") or []) if any(g in rt for g in ("cocited", "coref", "cociting", "bib-coupling", "forward-cites", "backward-refs"))]
        graph_bonus = min(0.03, 0.012 * len(graph_routes))
        multi_framer_bonus = 0.006 * max(0, len(framers_set) - 1)
        cross_bucket_bonus = 0.008 * max(0, len(buckets_set) - 1)
        rrf_total = round(sum(best_by_family.values()) + graph_bonus + multi_framer_bonus + cross_bucket_bonus, 5)
        r["rrf_score"] = rrf_total
        r["matched_framers"] = sorted(framers_set)
        r["matched_buckets"] = sorted(buckets_set)
        r["matched_langs"] = sorted(langs_set)
        top_rank = min((int(mq.get("rank") or 99) for mq in mqs), default=99)
        non_en = any(l != "en" for l in langs_set) or (r.get("language") and r.get("language") != "en")
        r["is_blindspot_gem"] = bool((non_en and top_rank <= 8) or (len(framers_set) == 1 and top_rank <= 3 and ("C" in buckets_set or "B" in buckets_set)))


def deduplicate(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for r in records:
        cid = compute_work_cluster_id(r)
        doi_k = f"doi:{r['doi'].lower()}" if r.get("doi") else ""
        pub_k = f"doi:{r['published_doi'].lower()}" if r.get("published_doi") else ""
        aid_k = f"arxiv:{r['arxiv_id'].lower()}" if r.get("arxiv_id") else ""
        title = _norm_title(r.get("title", ""))
        tit_k = f"title:{title}" if title else ""
        core_t = _title_core_key(r.get("title", ""))
        wt_l = (r.get("work_type") or "").lower()
        core_k = f"core:{wt_l if wt_l in ('book', 'podcast-interview') else 'work'}:{core_t}" if len(core_t) >= 8 else ""
        media_url = (r.get("media_url") or "").strip().lower()
        media_k = f"media:{media_url}" if media_url else ""
        scope = "" if is_scholarly_source(r) else "media/"
        keys = tuple(scope + key for key in (pub_k, doi_k, aid_k, media_k, cid, tit_k) if key)
        aliases = (*keys, scope + core_k) if core_k else keys
        matched_key = next((key for key in aliases if key in by_key), None)
        if matched_key:
            cur = by_key[matched_key]
            leads = _manifest_retrieval_leads(cur) + _manifest_retrieval_leads(r)
            keyed_leads = {}
            for lead in leads:
                keyed_leads.setdefault((lead["url"], lead["source_doi"]), lead)
            cur["retrieval_leads"] = [keyed_leads[key] for key in sorted(keyed_leads)]
            cur["cited_by_count"] = max(cur.get("cited_by_count") or 0, r.get("cited_by_count") or 0)
            cur["is_retracted"] = bool(cur.get("is_retracted") or r.get("is_retracted"))
            if r.get("published_doi") and not cur.get("published_doi"):
                cur["published_doi"] = r["published_doi"]
            registry_fields = ("openalex_id", "pmcid", "pmid", "has_content", "is_oa",
                               "doi_resolved_title", "doi_resolved_authors", "all_locations", "oa_locations", "oa_urls")
            current_doi = clean_doi(cur.get("doi")).lower()
            incoming_doi = clean_doi(r.get("doi")).lower()
            prefer_incoming = not current_doi or (cur.get("work_type") == "preprint" and r.get("work_type") not in ("", "preprint"))
            if incoming_doi and prefer_incoming and current_doi != incoming_doi:
                # The original links are already in retrieval_leads with their original DOI (if any).
                for field in (*registry_fields, "oa_pdf_url", "source_url", "arxiv_id"):
                    cur.pop(field, None)
                cur["doi"] = r["doi"]
            if cur.get("work_type") == "preprint" and r.get("work_type") not in ("", "preprint"):
                cur["work_type"] = r["work_type"]
                if r.get("venue"):
                    cur["venue"] = r["venue"]
            for field in ("venue", "media_url", "feed_url", "local_path", "abstract_snippet", "language"):
                if not cur.get(field) and r.get(field):
                    cur[field] = r[field]
            if clean_doi(cur.get("doi")).lower() == clean_doi(r.get("doi")).lower():
                for field in ("oa_pdf_url", "source_url", "arxiv_id"):
                    if not cur.get(field) and r.get(field):
                        cur[field] = r[field]
                for field in registry_fields:
                    if cur.get(field) in (None, "", []) and r.get(field) is not None:
                        cur[field] = r[field]
            if r.get("in_local_corpus"):
                cur["in_local_corpus"] = True
            if r.get("relevance_override") is not None:
                cur["relevance_override"] = max(int(cur.get("relevance_override") or 0), int(r["relevance_override"]))
            for tp in r.get("topics") or []:
                if tp not in cur.setdefault("topics", []):
                    cur["topics"].append(tp)
            for rt in r.get("routes") or []:
                if rt not in cur["routes"]:
                    cur["routes"].append(rt)
            for de in r.get("dr_engines") or []:
                if de not in cur.setdefault("dr_engines", []):
                    cur["dr_engines"].append(de)
            for mq in r.get("matched_queries") or []:
                if mq not in cur.setdefault("matched_queries", []):
                    cur["matched_queries"].append(mq)
            # Back-register newly discovered aliases on merge (prevents duplicate splits!)
            for alias in aliases:
                by_key.setdefault(alias, cur)
        else:
            if not keys:
                continue
            entry = dict(r)
            entry.setdefault("topics", [])
            entry.setdefault("language", "")
            entry["matched_queries"] = list(r.get("matched_queries") or [])
            entry["work_cluster_id"] = cid
            order.append(keys[0])
            for alias in aliases:
                by_key[alias] = entry
    return [by_key[k] for k in order]


def _norm_url_key(u: str) -> str:
    s = (u or "").strip().lower()
    s = re.sub(r"^https?://(?:www\.)?", "", s).rstrip("/")
    return s


def _holding_maps(scan_dirs, heads, scholarly):
    from corpus_index import lookup_holdings_maps
    from search_local_corpus import _iter_md_files, parse_frontmatter

    if heads is None:
        try:
            return lookup_holdings_maps(scan_dirs, scholarly=scholarly)
        except (OSError, sqlite3.Error):
            pass

    def read_head(md):
        head = (heads or {}).get(md)
        if head is not None:
            return head
        with md.open(encoding="utf-8-sig", errors="replace") as handle:
            return handle.read(20000)

    known_dois: dict[str, str] = {}
    known_slugs: dict[str, str] = {}
    known_titles: dict[str, str] = {}
    known_cores: dict[str, str] = {}
    known_urls: dict[str, str] = {}

    def _reg_title(t: str, path_s: str) -> None:
        nt = _norm_title(t)
        if len(nt) >= 6:
            known_titles.setdefault(nt, path_s)
        ct = _title_core_key(t)
        if len(ct) >= 10:
            known_cores.setdefault(ct, path_s)

    for sdir in scan_dirs:
        ledger = sdir / "_provenance.jsonl"
        if not ledger.is_symlink() and ledger.is_file():
            root = sdir.resolve()
            for ln in ledger.read_text(encoding="utf-8", errors="replace").splitlines():
                if not ln.strip():
                    continue
                try:
                    obj = json.loads(ln)
                    slug = str(obj.get("slug") or "")
                    if not slug or Path(slug).name != slug or "/" in slug or "\\" in slug:
                        continue
                    md = sdir / f"{slug}.md"
                    if not md.resolve().is_relative_to(root):
                        continue
                    if scholarly:
                        if not is_scholarly_source(obj):
                            continue
                        if md.is_file():
                            if not is_scholarly_source(parse_frontmatter(read_head(md))[0]):
                                continue
                        else:
                            pdf = md.with_suffix(".pdf")
                            if pdf.is_symlink() or not pdf.is_file():
                                continue
                    p_str = str(md)
                    if obj.get("doi"):
                        known_dois.setdefault(clean_doi(obj["doi"]).lower(), p_str)
                    if obj.get("slug"):
                        known_slugs.setdefault(str(obj["slug"]).lower(), p_str)
                    if obj.get("title"):
                        _reg_title(str(obj["title"]), p_str)
                except Exception:
                    continue
        for p in sdir.glob("*.pdf"):
            if p.is_file() and not p.is_symlink():
                known_slugs.setdefault(p.stem.lower(), str(p))
        for md in _iter_md_files([sdir], recursive=True):
            p_str = str(md)
            try:
                head = read_head(md)
            except OSError:
                continue
            if scholarly and not is_scholarly_source(parse_frontmatter(head)[0]):
                continue
            head = head[:3000]
            known_slugs.setdefault(md.stem.lower(), p_str)
            for dm in re.findall(r"(?m)^doi:\s*[\"']?([^\"'\r\n]+)[\"']?\s*$", head):
                cd = clean_doi(dm).lower()
                if cd:
                    known_dois.setdefault(cd, p_str)
            for um in re.findall(r"(?m)^url:\s*[\"']?(https?://[^\"'\s\r\n]+)[\"']?\s*$", head):
                uk = _norm_url_key(um)
                if len(uk) >= 10:
                    known_urls.setdefault(uk, p_str)
            for tm in re.findall(r"(?m)^title:\s*[\"']?(.+?)[\"']?\s*$", head):
                _reg_title(tm, p_str)
            for h1 in re.findall(r"(?m)^#\s+(.+)$", head):
                _reg_title(h1, p_str)
            am = re.search(r"(?m)^aliases:\s*\[([^\]]+)\]", head)
            if am:
                for raw_a in am.group(1).split(","):
                    cl_a = raw_a.strip().strip("\"'")
                    if cl_a:
                        _reg_title(cl_a, p_str)

    return known_dois, known_slugs, known_titles, known_cores, known_urls


def mark_local_holdings(records: list[dict[str, Any]], local_dir: Path | None,
                        local_raw_root: Path | None = None, *, heads=None) -> None:
    if (not local_dir or not local_dir.is_dir()) and (not local_raw_root or not local_raw_root.is_dir()):
        for record in records:
            record.setdefault("in_local_corpus", False)
        return

    folders = {}
    for scholarly, roles in ((True, SCHOLARLY_FOLDERS), (False, MEDIA_FOLDERS)):
        folders[scholarly] = [local_raw_root / role for role in roles
                             if local_raw_root and (local_raw_root / role).is_dir()]
    if local_dir and local_dir.is_dir():
        resolved = local_dir.resolve()
        if not local_raw_root or resolved != local_raw_root.resolve():
            parts = tuple(part.lower() for part in resolved.parts)
            media_parts = {tuple(role.split("/")) for role in MEDIA_FOLDERS}
            media = (parts[-1:] in media_parts
                     or any(parts[i:i+2] in media_parts for i in range(len(parts) - 1))
                     or any(resolved.is_relative_to(folder.resolve()) for folder in folders[False]))
            if local_dir not in folders[not media]:
                folders[not media].insert(0, local_dir)

    holdings = {}
    for r in records:
        first_au = (r.get("authors") or ["anon"])[0]
        slug = r.get("slug") or slugify_paper(r.get("year"), first_au, r.get("title") or "")
        r["slug"] = slug
        if r.get("in_local_corpus"):
            continue
        scholarly = is_scholarly_source(r)
        if scholarly not in holdings:
            holdings[scholarly] = _holding_maps(folders[scholarly], heads, scholarly)
        known_dois, known_slugs, known_titles, known_cores, known_urls = holdings[scholarly]
        d = clean_doi(r.get("published_doi") or r.get("doi")).lower()
        nt = _norm_title(r.get("title") or "")
        ct = _title_core_key(r.get("title") or "")
        uk1 = _norm_url_key(r.get("source_url") or "")
        uk2 = _norm_url_key(r.get("oa_pdf_url") or "")
        hit_path = (
            (known_dois.get(d) if d else None)
            or known_slugs.get(slug.lower())
            or (known_urls.get(uk1) if uk1 else None)
            or (known_urls.get(uk2) if uk2 else None)
            or (known_titles.get(nt) if len(nt) >= 6 else None)
            or (known_cores.get(ct) if len(ct) >= 10 else None)
        )
        if hit_path:
            r["in_local_corpus"] = True
            r.setdefault("local_path", hit_path)
        else:
            r["in_local_corpus"] = False


def render_markdown(payload: dict[str, Any]) -> str:
    lines = [
        f"# Source Discovery Ledger — {payload.get('query') or payload.get('seed_doi')}",
        "",
        f"- **Generated**: `{payload['generated_at']}` (`mode={payload.get('mode', 'exploratory')}`)",
        f"- **Unique works**: `{len(payload['results'])}` (in local corpus: `{sum(1 for r in payload['results'] if r.get('in_local_corpus'))}`, retracted: `{sum(1 for r in payload['results'] if r['is_retracted'])}`)",
        "- **Routes run**: " + ", ".join(f"`{lg['source']}:{lg['route']}` (HTTP {lg['http_status']}, n={lg.get('count', '-')})" for lg in payload["search_log"]),
        "",
        "| Year | Cites | Status | Local | Title | Authors / Venue | ID / OA | Routes |",
        "|---:|---:|---|---|---|---|---|---|",
    ]
    for r in payload["results"]:
        st = "🔴 RETRACTED" if r["is_retracted"] else (r.get("work_type") or "ok")
        loc = "✓ local" if r.get("in_local_corpus") else "need-fetch"
        au = ", ".join((r.get("authors") or [])[:2]) + (" et al." if len(r.get("authors") or []) > 2 else "")
        id_parts = []
        if r.get("doi"):
            id_parts.append(f"`{r['doi']}`")
        elif r.get("arxiv_id"):
            id_parts.append(f"`arXiv:{r['arxiv_id']}`")
        if r.get("oa_pdf_url"):
            id_parts.append(f"[OA PDF]({r['oa_pdf_url']})")
        title_safe = (r.get("title") or "").replace("|", "\\|")
        venue_safe = (r.get("venue") or "").replace("|", "\\|")
        lines.append(
            f"| {r.get('year') or '-'} | {r.get('cited_by_count') or 0} | {st} | {loc} | {title_safe} | {au} · *{venue_safe}* | {' · '.join(id_parts)} | `{', '.join(r.get('routes') or [])}` |"
        )
    lines.append("")
    return "\n".join(lines)


def _manifest_retrieval_leads(record):
    source_doi = clean_doi(record.get("doi"))
    leads = {}

    def add(url, kind, source_kind, version, doi, is_oa):
        url = executable_url(url)
        try:
            doi = strict_doi(doi)
        except ValueError:
            return
        if url and (url, doi) not in leads:
            leads[url, doi] = dict(url=url, url_kind=kind, source_kind=source_kind,
                                   version_hint=version or "", source_doi=doi, is_oa=is_oa)

    for lead in record.get("retrieval_leads") or []:
        if isinstance(lead, dict):
            add(lead.get("url"), lead.get("url_kind") or "landing", lead.get("source_kind") or "registry_location",
                lead.get("version_hint"), clean_doi(lead.get("source_doi")), lead.get("is_oa") is True)
    for loc in record.get("all_locations") or record.get("oa_locations") or []:
        if not isinstance(loc, dict):
            continue
        source = (loc.get("source") or {}).get("type") or ""
        source_kind = "institutional_repository" if source == "repository" else "publisher" if source == "journal" else "registry_location"
        doi = clean_doi(loc.get("doi")) if "doi" in loc else source_doi
        version = loc.get("version") or ("submittedVersion" if record.get("work_type") == "preprint" else "")
        for field, kind in (("pdf_url", "pdf_direct"), ("landing_page_url", "landing")):
            add(loc.get(field), kind, source_kind, version, doi, loc.get("is_oa") is True)
    for record_url in record.get("oa_urls") or []:
        if isinstance(record_url, dict):
            add(record_url.get("url"), "pdf_direct" if record_url.get("pdf") else "landing",
                "registry_location", record_url.get("version"),
                clean_doi(record_url["source_doi"]) if "source_doi" in record_url else source_doi, True)
    add(record.get("oa_pdf_url"), "pdf_direct", "registry_location", "submittedVersion" if record.get("work_type") == "preprint" else "", source_doi, True)
    return list(leads.values())


def build_fetch_manifest(records: list[dict[str, Any]], include_local: bool = False) -> dict[str, Any]:
    papers: list[dict[str, Any]] = []
    for r in records:
        if r.get("is_retracted") or r.get("is_noise"):
            continue
        if r.get("in_local_corpus") and not include_local:
            continue
        wt = (r.get("work_type") or "").lower()
        if wt in MEDIA_WORK_TYPES:
            continue
        au_list = r.get("authors") or []
        au_yr = f"{au_list[0].split()[-1] if au_list else 'Anon'}{' et al.' if len(au_list) > 1 else ''} {r.get('year') or ''}".strip()
        try:
            target_doi = strict_doi(r.get("published_doi") or r.get("doi"))
        except ValueError:
            continue
        # Do not attach a preprint's registry identity to a different VoR DOI.
        same_work = clean_doi(target_doi).lower() == clean_doi(r.get("doi")).lower()
        leads = _manifest_retrieval_leads(r)
        access = "unknown"
        if any(lead["is_oa"] and lead["url_kind"] == "pdf_direct" for lead in leads):
            access = "oa_pdf_direct"
        elif any(lead["is_oa"] for lead in leads):
            access = "oa_landing"
        elif (r.get("has_content") or {}).get("grobid_xml"):
            access = "xml_only"
        elif any(lead["source_kind"] == "publisher" for lead in leads):
            access = "closed_publisher_only"
        hints = {}
        if same_work:
            if r.get("arxiv_id"):
                hints["arxiv_id"] = r["arxiv_id"]
            if r.get("oa_urls"):
                urls = []
                for hint in r["oa_urls"]:
                    if not isinstance(hint, dict) or not (url := executable_url(hint.get("url"))):
                        continue
                    try:
                        hint_doi = strict_doi(hint.get("source_doi", r.get("doi")))
                    except ValueError:
                        continue
                    urls.append({**hint, "url": url, "source_doi": hint_doi})
                hints["oa_urls"] = urls
            hints.update({k: r[k] for k in ("openalex_id", "pmcid", "pmid", "has_content", "is_oa", "is_retracted")
                          if r.get(k) is not None})
            if r.get("openalex_id"):
                hints.update(doi_resolved_title=r.get("doi_resolved_title") or r.get("title") or "",
                             doi_resolved_authors=r.get("doi_resolved_authors") or au_list)
        papers.append({
            "slug": r.get("slug") or slugify_paper(r.get("year"), au_list[0] if au_list else "anon", r.get("title") or ""),
            "kind": "book" if wt == "book" else ("web" if wt in ("talk-essay", "web-guide") else "paper"),
            "doi": target_doi,
            "arxiv_id": (r.get("arxiv_id") or "") if same_work else "",
            "title": r.get("title") or "",
            "authors_year": au_yr,
            "year": r.get("year"),
            "venue": r.get("venue") or "",
            "known_oa_url": (executable_url(r.get("oa_pdf_url")) or executable_url(r.get("source_url"))) if same_work else "",
            "retrieval_leads": leads,
            "availability_state": access,
            "work_cluster_id": r.get("work_cluster_id") or "",
            "discovery_hints": hints,
        })
    return {
        "schema_version": "lj-fetch-manifest/v4",
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "papers": papers,
    }


@boundary
@report_conflicts
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Active multi-database literature discovery, Multi-Search RRF fusion & manifest builder (`lj-search` v4.0).")
    ap.add_argument("--query", action="append", default=[], help="Topic search query (repeatable)")
    ap.add_argument("--topic", default="", help="Human-readable research topic title (used in Seed-First mode when --query-plan is omitted)")
    ap.add_argument("--profile", choices=["auto", "seed-first", "wide-recall"], default="auto", help="seed-first runs Deep Research seeds, intersection snowballing, and local and book alignment")
    ap.add_argument("--seed-intersection-min", type=int, default=2, help="Min distinct seeds (k>=2) required for co-referenced/co-citing intersection snowball (default: 2)")
    ap.add_argument("--query-plan", default="", help="Path to multi_frame.py compiled query-plan.json")
    ap.add_argument("--seed-doi", default="", help="Seed DOI(s), comma-separated, for snowballing & graph coupling")
    ap.add_argument("--backward", action="store_true", help="Include backward referenced works from --seed-doi")
    ap.add_argument("--forward", action="store_true", help="Include forward citing works from --seed-doi")
    ap.add_argument("--cocitation", action="store_true", help="Include works co-cited alongside --seed-doi")
    ap.add_argument("--bib-coupling", action="store_true", help="Include bibliographic-coupled works sharing >=2 refs with --seed-doi")
    ap.add_argument("--sources", default="openalex,s2,arxiv", help="Comma-separated sources (openalex,s2,europepmc,arxiv,hal,doab,datacite,crossref,aminer,deepseek)")
    ap.add_argument("--mode", choices=["exploratory", "systematic", "landscape", "crosscut"], default="exploratory", help="Discovery mode")
    ap.add_argument("--local-dir", default=os.environ.get("LJ_PAPERS_DIR", ""), help="Local papers dir to flag in_local_corpus")
    ap.add_argument("--local-raw-root", default="", help="Local corpus root for papers and books, with a separate recall pool for opted-in media")
    ap.add_argument("--web-hits", default="", help="Optional JSON file of open web search hits (seminal talks, Nobel interviews, essays, podcasts)")
    ap.add_argument("--seed-report", action="append", default=[], help="Optional ChatGPT/Gemini Deep Research Markdown report(s) to extract seed DOIs, books & URLs")
    ap.add_argument("--book-query", action="append", default=[], help="Extra book/monograph query for Open Library (repeatable)")
    ap.add_argument("--podcast-query", action="append", default=[], help="Extra podcast/interview query for Apple iTunes API (repeatable)")
    ap.add_argument("--relevance-terms", default="", help="Comma-separated core anchor terms for Zero-Junk Relevance Gate")
    ap.add_argument("--no-relevance-filter", action="store_true", help="Disable Zero-Junk Relevance Gate")
    ap.add_argument("--cache-dir", default="default", help="Public metadata cache namespace (enabled by default)")
    ap.add_argument("--no-cache", action="store_true", help="Disable the public metadata cache")
    ap.add_argument("--paginate", action="store_true", help="Enable OpenAlex cursor pagination")
    ap.add_argument("--semantic", action="store_true", help="Add OpenAlex semantic retrieval for positive concepts")
    ap.add_argument("--max-results", type=int, default=2000, help="Maximum results per paginated query and source")
    ap.add_argument("--year-from", type=int, default=None, help="Filter lower publication year (inclusive)")
    ap.add_argument("--year-to", type=int, default=None, help="Filter upper publication year (inclusive)")
    ap.add_argument("--limit", type=int, default=None, help="Max results per source/direction (default: 15, or --max-results in systematic mode)")
    ap.add_argument("--max-requests", type=int, default=45, help="Cap on primary query jobs and continuation pages (default: 45)")
    ap.add_argument("--landscape-stats", action="store_true", help="Fetch lightweight OpenAlex group_by global landscape distributions")
    ap.add_argument("--sort", choices=["relevance", "cited", "recent", "rrf"], default="rrf", help="Sort order (default: rrf)")
    ap.add_argument("--mailto", default=os.environ.get("UNPAYWALL_EMAIL", ""), help="Polite-pool email for OpenAlex/Crossref")
    ap.add_argument("--out", default="", help="Write structured JSON discovery ledger to path")
    ap.add_argument("--md-out", default="", help="Write Markdown table ledger to path")
    ap.add_argument("--manifest-out", default="", help="Write lj-fetch-ready manifest.json (excludes retracted, noise & already-local works)")
    ap.add_argument("--media-manifest-out", default="", help="Export media leads for lj-capture without adding media queries")
    external_args(ap, agents=True)
    args = ap.parse_args(argv)
    require_external(args)
    try:
        seed_doi_list = [strict_doi(s.strip()) for s in args.seed_doi.split(",") if s.strip()]
    except ValueError:
        raise Denied() from None
    args.seed_doi = ",".join(seed_doi_list)
    if min(args.max_results, args.max_requests) <= 0 or (args.limit is not None and args.limit <= 0):
        ap.error("--limit, --max-results and --max-requests must be positive")
    systematic = args.mode == "systematic"
    args.limit = min(args.limit or (args.max_results if systematic else 15), args.max_results)

    plan_meta: dict[str, Any] = {}
    planned_queries: list[dict[str, Any]] = []
    default_srcs = [s.strip().lower() for s in args.sources.split(",") if s.strip()]
    media_sources = MEDIA_SOURCES.intersection(default_srcs)
    include_media = bool(media_sources or args.podcast_query or args.media_manifest_out or args.web_hits)

    if args.query_plan:
        plan_obj = public_json(Path(args.query_plan).read_bytes())
        plan_meta = {k: v for k, v in plan_obj.items() if k != "queries"}
        for q in plan_obj.get("queries") or []:
            planned_queries.append(q)

    for idx_q, raw_q in enumerate(args.query or [], 1):
        rq = (raw_q or "").strip()
        if not rq:
            continue
        planned_queries.append({
            "query_id": f"CLI{idx_q:02d}",
            "phrases": [rq],
            "lang": "zh" if re.search(r"[\u4e00-\u9fff]", rq) else "en",
            "bucket": "A",
            "granularity": "macro",
            "family": f"cli:{idx_q}",
            "genre_hint": "any",
            "framers": ["primary"],
            "target_sources": default_srcs,
        })

    eff_profile = args.profile
    if eff_profile == "auto":
        eff_profile = "seed-first" if (args.seed_report and not args.query_plan and not args.query) else "wide-recall"
    if eff_profile == "seed-first":
        planned_queries = []

    if not planned_queries and not args.seed_doi and not args.seed_report:
        ap.error("Provide --query <text>, --query-plan <json>, --seed-doi <doi>, and/or --seed-report <md>.")

    wrecs = load_web_hits(Path(args.web_hits)) if args.web_hits else []
    t_discover_start = time.monotonic()
    cache_dir = Path(args.cache_dir) if args.cache_dir and not args.no_cache else None
    s2_breaker = S2RateBreaker()
    all_recs: list[dict[str, Any]] = []
    search_log: list[dict[str, Any]] = []
    query_ledger: list[dict[str, Any]] = []
    seed_recs: list[dict[str, Any]] = []
    req_count = 0
    req_lock = threading.Lock()

    def _reserve_req_slot() -> bool:
        nonlocal req_count
        with req_lock:
            if req_count >= args.max_requests:
                return False
            req_count += 1
            return True

    def _run_source(src_name: str, q_entry: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        phrases = q_entry.get("phrases") or []
        q_str = compile_source_query(phrases, src_name)
        lang = (q_entry.get("lang") or "en").lower()
        genre_hint = (q_entry.get("genre_hint") or "any").lower()
        if src_name == "openalex":
            options = dict(cache_dir=cache_dir, lang_filter=lang if lang != "en" else "", genre_hint=genre_hint,
                           paginate=args.paginate or systematic, max_results=args.max_results, reserve=_reserve_req_slot)
            sort = "relevance" if args.sort == "rrf" else args.sort
            recs, log = search_openalex(q_str, args.year_from, args.year_to, args.limit, sort, args.mailto or None, **options)
            if args.semantic and _positive_semantic_query(q_str) and _reserve_req_slot():
                semantic_recs, semantic_log = search_openalex(
                    q_str, args.year_from, args.year_to, min(args.limit, 200), "relevance",
                    args.mailto or None, **{**options, "paginate": False}, semantic=True)
                recs = [*recs, *semantic_recs]
                log["semantic"] = semantic_log
                log["count"] = len(recs)
            return recs, log
        if src_name == "s2":
            if systematic or args.limit > 30 or not os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip():
                q_str = " | ".join(f'"{p}"' for p in phrases[:3]) if len(phrases) > 1 else (phrases[0] if phrases else "")
            return search_s2(q_str, args.year_from, args.year_to, args.limit, cache_dir=cache_dir,
                             systematic=systematic, breaker=s2_breaker, reserve=_reserve_req_slot)
        if src_name == "europepmc":
            return search_europepmc(q_str, args.year_from, args.year_to, args.limit, cache_dir=cache_dir,
                                    systematic=systematic, reserve=_reserve_req_slot)
        if src_name == "arxiv":
            return search_arxiv(q_str, args.year_from, args.year_to, args.limit, "relevance" if args.sort == "rrf" else args.sort, cache_dir=cache_dir)
        if src_name == "hal":
            return search_hal(q_str, args.year_from, args.year_to, args.limit, cache_dir=cache_dir)
        if src_name == "doab":
            return search_doab(q_str, args.limit, cache_dir=cache_dir)
        if src_name == "datacite":
            return search_datacite(q_str, args.year_from, args.limit, cache_dir=cache_dir)
        if src_name == "crossref":
            return search_crossref(q_str, args.year_from, args.year_to, args.limit, args.mailto or None, cache_dir=cache_dir)
        if src_name == "aminer":
            return search_aminer(q_str, args.limit)
        if src_name == "openlibrary":
            return search_openlibrary(q_str, min(args.limit, 8), cache_dir=cache_dir)
        if src_name in MEDIA_SOURCES:
            return search_itunes_podcasts(q_str, min(args.limit, 8), cache_dir=cache_dir)
        if src_name in ("deepseek", "deepseek-search"):
            return search_deepseek_web(q_str, args.year_from, args.year_to, args.limit, lang_filter=lang)
        return [], {"source": src_name, "route": "unknown", "http_status": 0, "error": "unsupported source", "count": 0, "status": "error"}

    # Build deterministic `(q_idx, src)` schedule and execute concurrently across hosts
    scheduled_jobs: list[tuple[int, dict[str, Any], str, bool]] = []
    for q_idx, q_entry in enumerate(planned_queries):
        srcs = [s.strip().lower() for s in (q_entry.get("target_sources") or default_srcs) if s.strip()]
        for src in srcs:
            if src in MEDIA_SOURCES and src not in media_sources:
                continue
            if src in ("deepseek", "deepseek-search"):
                require_external(args, agent=True)
            scheduled_jobs.append((q_idx, q_entry, src, _reserve_req_slot()))

    def _exec_scheduled(job: tuple[int, dict[str, Any], str, bool]) -> tuple[int, str, list[dict[str, Any]], dict[str, Any] | None]:
        q_idx, q_entry, src, allowed = job
        if not allowed:
            return q_idx, src, [], None
        recs, lg = _run_source(src, q_entry)
        return q_idx, src, recs, lg

    # Optional Deep Research report seed ingestion (--seed-report)
    report_records, report_logs = [], []
    dr_seed_dois: list[str] = []
    dr_doi_engines: dict[str, list[str]] = collections.defaultdict(list)
    dr_book_leads: list[str] = []
    for rp_str in list(args.seed_report or []):
        rp = Path(rp_str)
        if not rp.is_file():
            ap.error("missing seed report")
        rn_l = rp.name.lower()
        eng_k = "chatgpt" if "chatgpt" in rn_l else ("gemini" if "gemini" in rn_l else ("grok" if "grok" in rn_l else ("deepseek" if "deepseek" in rn_l else "report")))
        drecs, ddois, dbooks = parse_seed_report(rp, for_remote=True)
        report_records.extend(drecs)
        for dd in ddois:
            dr_seed_dois.append(dd)
            if eng_k not in dr_doi_engines[dd.lower()]:
                dr_doi_engines[dd.lower()].append(eng_k)
        dr_book_leads.extend(dbooks)
        report_logs.append({"source": "deep-research", "route": f"seed-report({rp.name})", "http_status": 200, "error": None, "count": len(drecs), "status": "ok"})
    try:
        dr_seed_dois = [strict_doi(s) for s in dr_seed_dois]
    except ValueError:
        raise Denied() from None
    all_seed_dois: list[str] = list(dict.fromkeys(seed_doi_list + dr_seed_dois))[:40]

    # Book leads can come from the plan. Media search requires an explicit query or source.
    auto_books: list[str] = list(args.book_query or []) + dr_book_leads[:6]
    if not auto_books and plan_meta.get("book_or_primary_leads"):
        for lead in plan_meta["book_or_primary_leads"]:
            m_b = re.sub(r"^.*?\(\d{4}\)\s*", "", str(lead)).split("(")[0].strip()
            if 4 <= len(m_b) <= 75 and len(auto_books) < 4:
                auto_books.append(m_b)
    dedup_books = list(dict.fromkeys(auto_books))
    dedup_pods = list(dict.fromkeys(args.podcast_query))
    aux_tasks: list[tuple[str, str]] = [("book", bq) for bq in dedup_books] + [("pod", pq) for pq in dedup_pods]
    def _run_aux(pair):
        kind, query = pair
        if kind == "book":
            return search_openlibrary(query, limit=5, cache_dir=cache_dir)
        return search_itunes_podcasts(query, limit=5, cache_dir=cache_dir)

    # Track 1: Full Local All-Media Recall (papers + books + media/transcripts + web inside 10_raw)
    raw_root = Path(args.local_raw_root) if args.local_raw_root else None
    if raw_root is None and args.local_dir:
        ld = Path(args.local_dir)
        if ld.name.lower() == "papers" and (ld.parent / "books").is_dir():
            raw_root = ld.parent
    extra_rel_terms = [t.strip() for t in (args.relevance_terms or "").split(",") if t.strip()]
    plan_cnki_terms = [str(t).strip() for t in (plan_meta.get("cnki_terms") or []) if str(t).strip()]
    extra_rel_terms = list(dict.fromkeys(extra_rel_terms + plan_cnki_terms))
    all_plan_phrases = [p for q in planned_queries for p in (q.get("phrases") or [])]
    if raw_root and raw_root.is_dir():
        topic_str = args.topic or plan_meta.get("topic") or " ".join(args.query or [])
        local_anchors = list(dict.fromkeys(
            extra_rel_terms
            + list(all_plan_phrases[:18])
            + ([topic_str] if topic_str else [])
            + list(dr_book_leads[:8])
        ))
    else:
        local_anchors = None

    anchor_q = ""
    if args.landscape_stats:
        en_phrases = [p for q in planned_queries if (q.get("lang") or "en") == "en" for p in (q.get("phrases") or [])]
        raw_anc = en_phrases[0] if en_phrases else (args.topic or plan_meta.get("topic") or (planned_queries[0]["phrases"][0] if planned_queries and planned_queries[0].get("phrases") else ""))
        en_only = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 -]+", " ", raw_anc)).strip()
        anchor_q = en_only if len(en_only) >= 8 else raw_anc
    def _resolve_seed_batch():
        # Batch-resolve ALL Deep Research & CLI seed DOIs in 1 OpenAlex call (zero API bloat!)
        resolved_seed_raw_works = []
        if all_seed_dois:
            doi_filter = "|".join(f"https://doi.org/{d}" for d in all_seed_dois)
            params = {"select": OPENALEX_SELECT + ",referenced_works", "filter": f"doi:{doi_filter}", "per-page": str(len(all_seed_dois))}
            if args.mailto:
                params["mailto"] = args.mailto
            oa_key = os.environ.get("OPENALEX_API_KEY", "").strip()
            if oa_key:
                params["api_key"] = oa_key
            url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
            status, body, err = _http_get(url, cache_dir=cache_dir)
            dr_oa_recs: list[dict[str, Any]] = []
            if status == 200 and body:
                try:
                    data = json.loads(body)
                    for w in data.get("results") or []:
                        resolved_seed_raw_works.append(w)
                        rec = _openalex_to_record(w, "deep-research:doi")
                        w_doi = clean_doi(rec.get("doi") or "").lower()
                        engs = dr_doi_engines.get(w_doi, [])
                        rec["dr_engines"] = list(engs)
                        rec["routes"] = ([f"deep-research:{e}" for e in engs] if engs else (["deep-research:doi"] if dr_seed_dois else [])) + ["openalex:seed"]
                        dr_oa_recs.append(rec)
                except Exception as exc:
                    err = str(exc)
            return resolved_seed_raw_works, dr_oa_recs, {"source": "openalex", "route": "seed-doi-batch",
                    "http_status": status, "error": err, "count": len(dr_oa_recs),
                    "status": "ok" if status == 200 else "error"}
        return [], [], None

    per_query_results = collections.defaultdict(list)
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(12, recommended_io_workers())) as pool:
        local_future = (pool.submit(recall_local_all_media, raw_root, local_anchors, 40, include_media)
                        if local_anchors is not None else None)
        seed_future = pool.submit(_resolve_seed_batch) if all_seed_dois else None
        landscape_future = (pool.submit(fetch_openalex_landscape_stats, anchor_q, args.year_from, args.year_to,
                                         args.mailto or None, cache_dir=cache_dir) if anchor_q else None)
        aux_futures = [pool.submit(_run_aux, pair) for pair in aux_tasks]
        for q_idx, src, recs, lg in pool.map(_exec_scheduled, scheduled_jobs):
            per_query_results[q_idx].append((src, recs, lg))
        seed_result = seed_future.result() if seed_future else ([], [], None)
        lrecs = local_future.result() if local_future else []
        global_landscape = landscape_future.result() if landscape_future else {}
        aux_results = [future.result() for future in aux_futures]

    for q_idx, q_entry in enumerate(planned_queries):
        qid = q_entry.get("query_id") or "Q00"
        q_runs: list[dict[str, Any]] = []
        for src, recs, lg in per_query_results.get(q_idx, []):
            if lg is None:
                q_runs.append({"source": src, "status": "budget_capped", "count": 0, "total_available": None})
                continue
            lg["query_id"] = qid
            lg["lang"] = q_entry.get("lang", "en")
            lg["bucket"] = q_entry.get("bucket", "A")
            search_log.append(lg)
            q_runs.append({
                "source": src,
                "query_sent": lg.get("query_sent") or compile_source_query(q_entry.get("phrases") or [], src),
                "http_status": lg.get("http_status", 0),
                "status": lg.get("status", "ok" if lg.get("http_status") == 200 else "error"),
                "count": lg.get("count", len(recs)),
                "total_available": lg.get("total_available"),
                "error": lg.get("error"),
            })
            for rank_i, rec in enumerate(recs, 1):
                rec.setdefault("matched_queries", []).append({
                    "query_id": qid,
                    "phrases": q_entry.get("phrases") or [],
                    "lang": q_entry.get("lang", "en"),
                    "bucket": q_entry.get("bucket", "A"),
                    "family": q_entry.get("family", qid),
                    "framers": list(q_entry.get("framers") or []),
                    "source": src,
                    "rank": rank_i,
                })
            all_recs.extend(recs)
        query_ledger.append({
            "query_id": qid,
            "phrases": q_entry.get("phrases") or [],
            "lang": q_entry.get("lang", "en"),
            "bucket": q_entry.get("bucket", "A"),
            "granularity": q_entry.get("granularity", "macro"),
            "family": q_entry.get("family", qid),
            "framers": list(q_entry.get("framers") or []),
            "runs": q_runs,
            "fetched_total": sum(r["count"] for r in q_runs),
            "unique_clusters_contributed": 0,
        })

    all_recs.extend(report_records)
    search_log.extend(report_logs)
    resolved_seed_raw_works, dr_oa_recs, seed_log = seed_result
    seed_recs.extend(dr_oa_recs)
    all_recs.extend(dr_oa_recs)
    if seed_log:
        search_log.append(seed_log)

    # High-SNR k>=2 Seed-Set Intersection Snowball (default for Seed-First & multi-seed runs!)
    if len(resolved_seed_raw_works) >= 2 and (eff_profile == "seed-first" or args.seed_report):
        isec_recs, isec_lgs = seed_intersection_snowball_openalex(
            resolved_seed_raw_works,
            min_overlap=args.seed_intersection_min,
            limit=max(args.limit, 25),
            mailto=args.mailto or None,
            cache_dir=cache_dir,
        )
        all_recs.extend(isec_recs)
        search_log.extend(isec_lgs)
    elif seed_doi_list:
        seeds = seed_doi_list[:5]
        any_graph = args.backward or args.forward or args.cocitation or args.bib_coupling
        do_back = args.backward or not any_graph
        do_fwd = args.forward or not any_graph
        s_recs, recs, lgs = snowball_and_couple_openalex(
            seeds,
            backward=do_back,
            forward=do_fwd,
            cocitation=args.cocitation,
            bib_coupling=args.bib_coupling,
            year_from=args.year_from,
            limit=args.limit,
            mailto=args.mailto or None,
            resolved_seeds={clean_doi(w.get("doi")).lower(): w for w in resolved_seed_raw_works},
            cache_dir=cache_dir,
        )
        seed_recs.extend(s_recs)
        all_recs.extend(recs)
        search_log.extend(lgs)

    for aux_recs, aux_lg in aux_results:
        all_recs.extend(aux_recs)
        search_log.append(aux_lg)

    # Track 2: Open Web Search curated/discovered hits (Feynman, Hamming, Nobel interviews, essays, Xiaoyuzhou/YouTube)
    if args.web_hits:
        all_recs.extend(wrecs)
        search_log.append({"source": "open-web", "route": "web-hits", "http_status": 200, "error": None, "count": len(wrecs), "status": "ok"})

    if local_anchors is not None:
        all_recs.extend(lrecs)
        search_log.append({"source": "local-corpus", "route": "all-raw-recall", "http_status": 200,
                           "error": None, "count": len(lrecs), "status": "ok"})

    # Also include seed records themselves in the candidate pool so seeds aren't dropped!
    if seed_recs:
        all_recs.extend(seed_recs)

    if not include_media:
        all_recs = [r for r in all_recs if r.get("work_type") not in MEDIA_WORK_TYPES]
    deduped = deduplicate(all_recs)
    mark_local_holdings(deduped, Path(args.local_dir) if args.local_dir else None, raw_root)
    for record in deduped:
        if record.get("in_local_corpus"):
            record["local_only"] = True
    compute_stratified_rrf(deduped)
    if not args.no_relevance_filter:
        topic_for_rel = args.topic or plan_meta.get("topic") or " ".join(args.query or [])
        apply_relevance_gate(deduped, topic_for_rel, all_plan_phrases, extra_rel_terms)
    else:
        for r in deduped:
            r.setdefault("relevance_score", 2)
            r.setdefault("is_noise", False)

    # Compute unique_clusters_contributed per query_id (exclusivity audit!)
    qid_to_clusters: dict[str, set[str]] = collections.defaultdict(set)
    cluster_to_qids: dict[str, set[str]] = collections.defaultdict(set)
    for rec in deduped:
        cid = rec.get("work_cluster_id") or rec.get("slug") or rec.get("title", "")
        for mq in rec.get("matched_queries") or []:
            qid_to_clusters[mq["query_id"]].add(cid)
            cluster_to_qids[cid].add(mq["query_id"])
    for ql in query_ledger:
        qid = ql["query_id"]
        cids = qid_to_clusters.get(qid, set())
        ql["clusters_hit"] = len(cids)
        ql["unique_clusters_contributed"] = sum(1 for c in cids if len(cluster_to_qids.get(c, set())) == 1)

    if args.sort == "cited":
        deduped.sort(key=lambda r: (r.get("cited_by_count") or 0, r.get("year") or 0), reverse=True)
    elif args.sort == "recent":
        deduped.sort(key=lambda r: (r.get("year") or 0, r.get("cited_by_count") or 0), reverse=True)
    elif args.sort == "rrf":
        deduped.sort(key=lambda r: (r.get("rrf_score") or 0.0, r.get("cited_by_count") or 0, r.get("year") or 0), reverse=True)
    else:
        deduped.sort(key=lambda r: (len(r.get("routes") or []), r.get("cited_by_count") or 0, r.get("year") or 0), reverse=True)

    primary_query_label = args.topic or plan_meta.get("topic") or ("; ".join(args.query) if args.query else (f"Seed-First ({len(args.seed_report)} reports)" if args.seed_report else None))
    payload = {
        "schema_version": "lj-search-ledger/v4",
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "mode": args.mode,
        "profile": eff_profile,
        "privacy": args.privacy,
        "query": primary_query_label,
        "seed_doi": args.seed_doi or None,
        "seed_record": redact_urls(seed_recs[0], url_redactor=executable_url) if seed_recs else None,
        "seed_records": redact_urls(seed_recs, url_redactor=executable_url),
        "year_from": args.year_from,
        "year_to": args.year_to,
        "plan_meta": redact_urls(plan_meta),
        "query_ledger": redact_urls(query_ledger),
        "global_landscape": redact_urls(global_landscape),
        "search_log": redact_urls(search_log),
        "results": redact_urls(deduped, url_redactor=executable_url),
    }

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        create_once(out_p, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        log_stage_telemetry(
            out_p.parent,
            stage="discover-sources",
            engine=eff_profile,
            model=args.sources,
            status="ok",
            elapsed_sec=time.monotonic() - t_discover_start,
            items_count=len(deduped),
        )
        print(f"Wrote JSON discovery ledger: {out_p} ({len(deduped)} unique works)")

    if args.manifest_out:
        mf_p = Path(args.manifest_out)
        mf_p.parent.mkdir(parents=True, exist_ok=True)
        mf = build_fetch_manifest(deduped)
        create_once(mf_p, json.dumps(mf, ensure_ascii=False, indent=2) + "\n")
        print(f"Wrote fetch manifest: {mf_p} ({len(mf['papers'])} works queued for lj-fetch)")

    if args.media_manifest_out:
        mm_p = Path(args.media_manifest_out)
        mm_p.parent.mkdir(parents=True, exist_ok=True)
        mm = build_media_manifest(deduped)
        create_once(mm_p, json.dumps(mm, ensure_ascii=False, indent=2) + "\n")
        print(f"Wrote media manifest: {mm_p} ({len(mm['items'])} leads for lj-capture)")

    md_text = render_markdown(payload)
    if args.md_out:
        md_p = Path(args.md_out)
        md_p.parent.mkdir(parents=True, exist_ok=True)
        create_once(md_p, md_text)
        print(f"Wrote Markdown discovery ledger: {md_p}")
    elif not args.out and not args.manifest_out:
        print(md_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
