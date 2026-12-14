#!/usr/bin/env python3
"""Seed-Paper Pedigree & Post-Publication Battleground Probe (`lj-search` v5.0, stdlib only).

Complements offline single-work deep reading (`lj-read`) via Unix skill composition:
given a target paper's `--doi` (plus optional `--method-terms` and `--premise-terms`),
maps its intellectual pedigree and post-publication reception without mutating the corpus:

  1. Layer 0 — Editorial Integrity (`Crossref` updates/relations + keyless `Scite` tallies/notices,
     explicitly flagging Scite's >90% `mentioning` blind spot when `contradicting == 0`).
  2. Layer 1 — Stratified Scholarly Graph (`OpenAlex`, auto-redacting `$OPENALEX_API_KEY`):
     - `foundation_ancestors`: load-bearing referenced works ranked by citation weight & term overlap
     - `critique_or_comment`: citing works raising comments, replies, reassessments, flaws, or biases
     - `method_modification_or_calibration`: citing works extending, calibrating, or benchmarking the method
     - `influential_adopters`: highest-impact citing works
  3. Layer 2 — Citing Contexts (`EuropePMC` + optional `Semantic Scholar` `contexts/intents` with
     automatic keyless retry / graceful fallback on HTTP 403/429).
  4. Emits JSON (`--out`), Markdown battleground brief (`--md-out`), and `lj-fetch`-ready
     `manifest.json` (`--manifest-out`) tagged with `in_local_corpus`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.store import create_once, report_conflicts
from _lj.policy import boundary, external_args, require_external
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from corpus_schema import clean_doi, compute_work_cluster_id, slugify_paper, utc_now_iso  # noqa: E402
from local_cache import ENTITY_TTL, SEARCH_TTL, metadata_get  # noqa: E402
from transport import transport  # noqa: E402

_ENV_EMAIL = (os.environ.get("UNPAYWALL_EMAIL") or os.environ.get("OPENALEX_EMAIL") or "").strip()
USER_AGENT = f"lj-search-lineage/5.0 (mailto:{_ENV_EMAIL})" if _ENV_EMAIL else "lj-search-lineage/5.0"

OPENALEX = "https://api.openalex.org"
OPENALEX_SELECT = (
    "id,doi,title,display_name,publication_year,cited_by_count,is_retracted,"
    "type,open_access,best_oa_location,primary_location,authorships,abstract_inverted_index,referenced_works"
)
CROSSREF = "https://api.crossref.org/works"
SCITE_PAPERS = "https://api.scite.ai/papers"
SCITE_TALLIES = "https://api.scite.ai/tallies"
EPMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
S2_API = "https://api.semanticscholar.org/graph/v1"

CRITIQUE_RX = re.compile(
    r"\b(?:comment\s+on|reply\s+to|response\s+to|critique|reassess\w*|re-?analy\w*|revisit\w*|"
    r"pitfall\w*|flaw\w*|artefact\w*|artifact\w*|overestimat\w*|underestimat\w*|mislead\w*|"
    r"confound\w*|pseudoreplicat\w*|challenge\w*|questioning|caveat\w*|fail\w*\s+to)\b",
    re.I,
)
CALIBRATION_RX = re.compile(
    r"\b(?:calibrat\w*|modif\w+\s+(?:method|design|model|estimator)|extend\w+\s+(?:BACI|framework|model)|"
    r"generaliz\w+|benchmark\w*|simulat\w+|power\s+analysis|correct\w+\s+for|adjust\w+\s+for)\b",
    re.I,
)


def _redact_url(url: str) -> str:
    return re.sub(r"([?&])api_key=[^&]+(&?)", lambda m: m.group(1) if m.group(2) else "", url).rstrip("?&")


def _openalex_url(path: str, params: dict[str, Any] | None = None) -> str:
    q = dict(params or {})
    key = (os.environ.get("OPENALEX_API_KEY") or "").strip()
    if key:
        q["api_key"] = key
    elif _ENV_EMAIL:
        q.setdefault("mailto", _ENV_EMAIL)
    qs = urllib.parse.urlencode(q, doseq=True)
    return f"{OPENALEX}{path}" + (f"?{qs}" if qs else "")


def _http_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
    use_cache: bool = True,
    fetcher: Any = None,
) -> tuple[int, dict[str, Any] | None, str | None]:
    if fetcher is not None:
        return fetcher(url, headers or {})
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}

    def retrieve():
        return transport().get(url, headers=hdrs, timeout=timeout, retries=1)

    ttl = ENTITY_TTL if "/works/https" in url or "/tallies/" in url or "/papers/" in url else SEARCH_TTL
    ns = "lj-search-lineage" if use_cache else None
    status, raw, err = metadata_get(ns, url, hdrs, retrieve, ttl=ttl)
    if status != 200 or not raw:
        return status, None, err or f"HTTP {status}"
    try:
        payload = json.loads(raw.decode("utf-8", errors="replace"))
        return (200, payload, None) if isinstance(payload, dict) else (status, None, "non-dict JSON")
    except ValueError as exc:
        return status, None, _redact_url(f"invalid JSON: {exc}")


def _decode_inverted_abstract(inv: dict[str, list[int]] | None) -> str:
    if not isinstance(inv, dict) or not inv:
        return ""
    pos_to_word: dict[int, str] = {}
    for word, positions in inv.items():
        if isinstance(positions, list):
            for p in positions:
                if isinstance(p, int) and p < 400:
                    pos_to_word[p] = word
    if not pos_to_word:
        return ""
    return " ".join(pos_to_word[idx] for idx in sorted(pos_to_word))


def _scan_local_dois(local_dir: Path | None) -> tuple[set[str], dict[str, str]]:
    dois: set[str] = set()
    doi_to_slug: dict[str, str] = {}
    if not local_dir or not local_dir.is_dir():
        return dois, doi_to_slug
    doi_rx = re.compile(r"(?mi)^doi:\s*[\"']?(10\.\d{4,9}/[^\s\"']+)[\"']?\s*$")
    for md in local_dir.glob("*.md"):
        try:
            head = md.read_text(encoding="utf-8", errors="ignore")[:3000]
        except OSError:
            continue
        m = doi_rx.search(head)
        if m:
            d = clean_doi(m.group(1))
            if d:
                dois.add(d.lower())
                doi_to_slug[d.lower()] = md.stem
    return dois, doi_to_slug


def _normalize_oa_work(
    w: dict[str, Any],
    *,
    local_dois: set[str],
    doi_to_slug: dict[str, str],
    terms: list[str],
) -> dict[str, Any]:
    raw_doi = clean_doi(w.get("doi") or "")
    title = (w.get("title") or w.get("display_name") or "").strip()
    year = w.get("publication_year")
    authors: list[str] = []
    for a in (w.get("authorships") or [])[:6]:
        name = ((a.get("author") or {}).get("display_name") or "").strip()
        if name:
            authors.append(name)
    venue = (((w.get("primary_location") or {}).get("source") or {}).get("display_name") or "").strip()
    oa_url = (((w.get("best_oa_location") or {}).get("pdf_url"))
              or ((w.get("open_access") or {}).get("oa_url")) or "")
    abstract = _decode_inverted_abstract(w.get("abstract_inverted_index"))
    blob = f"{title} {abstract}".lower()
    matched_terms = [t for t in terms if t and t.lower() in blob]
    first_author = authors[0].split()[-1] if authors else "unknown"
    slug = doi_to_slug.get(raw_doi.lower()) or slugify_paper(year, first_author, title)
    rec = {
        "openalex_id": (w.get("id") or "").rsplit("/", 1)[-1],
        "doi": raw_doi,
        "title": title,
        "year": year,
        "authors": authors,
        "venue": venue,
        "cited_by_count": int(w.get("cited_by_count") or 0),
        "is_retracted": bool(w.get("is_retracted")),
        "oa_url": oa_url,
        "matched_terms": matched_terms,
        "abstract_snippet": abstract[:320],
        "in_local_corpus": bool(raw_doi and raw_doi.lower() in local_dois),
        "slug": slug,
    }
    rec["work_cluster_id"] = compute_work_cluster_id(rec)
    return rec


def probe_layer0_integrity(doi: str, *, use_cache: bool = True, fetcher: Any = None) -> dict[str, Any]:
    encoded = urllib.parse.quote(doi, safe="")
    cr_status, cr_data, cr_err = _http_json(f"{CROSSREF}/{encoded}", use_cache=use_cache, fetcher=fetcher)
    updates: list[dict[str, Any]] = []
    relations: dict[str, Any] = {}
    cr_title = ""
    if cr_status == 200 and cr_data and isinstance(cr_data.get("message"), dict):
        msg = cr_data["message"]
        titles = msg.get("title") or []
        cr_title = titles[0] if titles else ""
        for key in ("update-to", "updated-by"):
            for item in msg.get(key) or []:
                if isinstance(item, dict):
                    updates.append({
                        "direction": key,
                        "type": item.get("type") or item.get("label") or "",
                        "doi": clean_doi(item.get("DOI") or ""),
                    })
        if isinstance(msg.get("relation"), dict):
            relations = {k: v for k, v in msg["relation"].items() if v}

    sc_t_status, sc_tallies, _ = _http_json(f"{SCITE_TALLIES}/{encoded}", use_cache=use_cache, fetcher=fetcher)
    sc_p_status, sc_paper, _ = _http_json(f"{SCITE_PAPERS}/{encoded}", use_cache=use_cache, fetcher=fetcher)

    tallies = {}
    caveat = ""
    if sc_t_status == 200 and isinstance(sc_tallies, dict):
        total = int(sc_tallies.get("total") or 0)
        mentioning = int(sc_tallies.get("mentioning") or 0)
        supporting = int(sc_tallies.get("supporting") or 0)
        contradicting = int(sc_tallies.get("contradicting") or 0)
        tallies = {
            "total": total,
            "supporting": supporting,
            "contradicting": contradicting,
            "mentioning": mentioning,
            "unclassified": int(sc_tallies.get("unclassified") or 0),
        }
        if total >= 10 and (mentioning / max(total, 1)) >= 0.90:
            caveat = (
                f"Scite classifies {mentioning}/{total} ({mentioning / total:.1%}) citations as 'mentioning'; "
                "a 0 contradicting tally does NOT prove absence of substantive methodological critique."
            )

    editorial_notices = []
    retracted = False
    preprint_links = []
    if sc_p_status == 200 and isinstance(sc_paper, dict):
        retracted = bool(sc_paper.get("retracted"))
        editorial_notices = sc_paper.get("editorialNotices") or []
        preprint_links = sc_paper.get("preprintLinks") or []

    if any("retract" in (u.get("type") or "").lower() for u in updates) or "is-retracted-by" in relations:
        retracted = True

    return {
        "crossref_status": cr_status,
        "crossref_error": cr_err,
        "crossref_title": cr_title,
        "updates": updates,
        "relations": relations,
        "retracted": retracted,
        "editorial_notices": editorial_notices,
        "preprint_links": preprint_links,
        "scite_tallies": tallies,
        "scite_caveat": caveat,
    }


def probe_layer1_openalex(
    doi: str,
    *,
    terms: list[str],
    local_dois: set[str],
    doi_to_slug: dict[str, str],
    max_per_bucket: int = 8,
    use_cache: bool = True,
    fetcher: Any = None,
) -> dict[str, Any]:
    seed_url = _openalex_url(f"/works/https://doi.org/{urllib.parse.quote(doi, safe='/')}", {"select": OPENALEX_SELECT})
    st, seed, err = _http_json(seed_url, use_cache=use_cache, fetcher=fetcher)
    if st != 200 or not seed:
        return {
            "status": st,
            "error": err or "seed not resolved in OpenAlex",
            "seed": None,
            "foundation_ancestors": [],
            "critique_or_comment": [],
            "method_modification_or_calibration": [],
            "influential_adopters": [],
        }

    seed_norm = _normalize_oa_work(seed, local_dois=local_dois, doi_to_slug=doi_to_slug, terms=terms)
    oa_id = seed_norm["openalex_id"]
    ref_ids = [(r or "").rsplit("/", 1)[-1] for r in (seed.get("referenced_works") or []) if r][:40]

    ancestors: list[dict[str, Any]] = []
    if ref_ids:
        anc_url = _openalex_url(
            "/works",
            {
                "filter": f"openalex_id:{'|'.join(ref_ids)}",
                "per-page": str(min(len(ref_ids), 40)),
                "sort": "cited_by_count:desc",
                "select": OPENALEX_SELECT,
            },
        )
        ast, adata, _ = _http_json(anc_url, use_cache=use_cache, fetcher=fetcher)
        if ast == 200 and adata:
            raw_anc = [
                _normalize_oa_work(w, local_dois=local_dois, doi_to_slug=doi_to_slug, terms=terms)
                for w in (adata.get("results") or [])
            ]
            raw_anc.sort(key=lambda r: (len(r["matched_terms"]) > 0, len(r["matched_terms"]), r["cited_by_count"]), reverse=True)
            ancestors = raw_anc[:max_per_bucket]

    # Top citing works + targeted critique/calibration search inside citing set
    citing_pool: dict[str, dict[str, Any]] = {}
    top_url = _openalex_url(
        "/works",
        {"filter": f"cites:{oa_id}", "per-page": "40", "sort": "cited_by_count:desc", "select": OPENALEX_SELECT},
    )
    cst, cdata, _ = _http_json(top_url, use_cache=use_cache, fetcher=fetcher)
    if cst == 200 and cdata:
        for w in cdata.get("results") or []:
            rec = _normalize_oa_work(w, local_dois=local_dois, doi_to_slug=doi_to_slug, terms=terms)
            citing_pool[rec["work_cluster_id"]] = rec

    crit_query = "comment OR reply OR critique OR reassess OR bias OR flaw OR pitfall OR limitation OR overestimate"
    crit_url = _openalex_url(
        "/works",
        {"filter": f"cites:{oa_id}", "search": crit_query, "per-page": "25", "select": OPENALEX_SELECT},
    )
    qst, qdata, _ = _http_json(crit_url, use_cache=use_cache, fetcher=fetcher)
    critique_ids: set[str] = set()
    if qst == 200 and qdata:
        for w in qdata.get("results") or []:
            rec = _normalize_oa_work(w, local_dois=local_dois, doi_to_slug=doi_to_slug, terms=terms)
            citing_pool[rec["work_cluster_id"]] = rec
            critique_ids.add(rec["work_cluster_id"])

    cal_terms = " OR ".join(["calibrated", "modified", "extended", "simulation", "benchmark"] + terms[:4])
    cal_url = _openalex_url(
        "/works",
        {"filter": f"cites:{oa_id}", "search": cal_terms, "per-page": "25", "select": OPENALEX_SELECT},
    )
    mst, mdata, _ = _http_json(cal_url, use_cache=use_cache, fetcher=fetcher)
    calib_ids: set[str] = set()
    if mst == 200 and mdata:
        for w in mdata.get("results") or []:
            rec = _normalize_oa_work(w, local_dois=local_dois, doi_to_slug=doi_to_slug, terms=terms)
            citing_pool[rec["work_cluster_id"]] = rec
            calib_ids.add(rec["work_cluster_id"])

    critiques: list[dict[str, Any]] = []
    calibrations: list[dict[str, Any]] = []
    for cid, rec in citing_pool.items():
        text_blob = f"{rec['title']} {rec['abstract_snippet']}"
        if CRITIQUE_RX.search(text_blob) or cid in critique_ids:
            rec_copy = dict(rec)
            rec_copy["lineage_role"] = "critique_or_comment"
            critiques.append(rec_copy)
        elif CALIBRATION_RX.search(text_blob) or cid in calib_ids:
            rec_copy = dict(rec)
            rec_copy["lineage_role"] = "method_modification_or_calibration"
            calibrations.append(rec_copy)

    critiques.sort(key=lambda r: (bool(CRITIQUE_RX.search(r["title"])), len(r["matched_terms"]), r["cited_by_count"]), reverse=True)
    crit_seen = {r["work_cluster_id"] for r in critiques[:max_per_bucket]}
    calibrations = [r for r in calibrations if r["work_cluster_id"] not in crit_seen]
    calibrations.sort(key=lambda r: (len(r["matched_terms"]), r["cited_by_count"]), reverse=True)

    adopters = sorted(citing_pool.values(), key=lambda r: r["cited_by_count"], reverse=True)[:max_per_bucket]

    return {
        "status": 200,
        "subquery_statuses": {
            "ancestors": ast if ref_ids else 204,
            "top_citing": cst,
            "critique_search": qst,
            "calibration_search": mst,
        },
        "seed": seed_norm,
        "queries_executed": [_redact_url(seed_url), _redact_url(top_url), _redact_url(crit_url), _redact_url(cal_url)],
        "foundation_ancestors": ancestors,
        "critique_or_comment": critiques[:max_per_bucket],
        "method_modification_or_calibration": calibrations[:max_per_bucket],
        "influential_adopters": adopters,
    }


def probe_layer2_contexts(
    doi: str,
    seed_title: str,
    *,
    use_cache: bool = True,
    fetcher: Any = None,
) -> dict[str, Any]:
    contexts: list[dict[str, Any]] = []
    s2_status_label = "not_queried"

    # Optional Semantic Scholar citation contexts with automatic keyless fallback on 403/429
    s2_url = (
        f"{S2_API}/paper/DOI:{urllib.parse.quote(doi, safe='')}/citations?"
        "fields=contexts,intents,isInfluential,citingPaper.title,citingPaper.year,"
        "citingPaper.externalIds,citingPaper.citationCount&limit=25"
    )
    s2_key = (os.environ.get("SEMANTIC_SCHOLAR_API_KEY") or "").strip()
    hdrs = {"x-api-key": s2_key} if s2_key else {}
    st, s2_data, _ = _http_json(s2_url, headers=hdrs, use_cache=use_cache, fetcher=fetcher)
    if st in (401, 403, 429) and s2_key:
        orig_st = st
        st2, s2_data2, _ = _http_json(s2_url, headers={}, use_cache=use_cache, fetcher=fetcher)
        if st2 == 200 and s2_data2:
            st, s2_data = st2, s2_data2
            s2_status_label = f"keyless_retry_ok_after_{orig_st}"
        else:
            s2_status_label = f"degraded_{orig_st}_fallback_to_openalex_epmc"
    elif st == 200:
        s2_status_label = "ok"
    else:
        s2_status_label = f"degraded_{st}_fallback_to_openalex_epmc"

    if st == 200 and isinstance(s2_data, dict):
        for row in s2_data.get("data") or []:
            if not isinstance(row, dict):
                continue
            ctxs = [c.strip() for c in (row.get("contexts") or []) if isinstance(c, str) and c.strip()]
            if not ctxs:
                continue
            cp = row.get("citingPaper") or {}
            ext = cp.get("externalIds") or {}
            contexts.append({
                "source": "semantic_scholar",
                "citing_doi": clean_doi(ext.get("DOI") or ""),
                "citing_title": cp.get("title") or "",
                "citing_year": cp.get("year"),
                "intents": row.get("intents") or [],
                "is_influential": bool(row.get("isInfluential")),
                "snippet": ctxs[0][:360],
            })

    # EuropePMC open-access metadata/abstract search around DOI or exact title phrase
    epmc_q = f'"{doi}"'
    if seed_title and len(seed_title) >= 16:
        short_title = " ".join(seed_title.split()[:8]).replace('"', "")
        epmc_q = f'("{doi}" OR "{short_title}")'
    epmc_url = f"{EPMC_SEARCH}?query={urllib.parse.quote(epmc_q)}&resultType=core&pageSize=10&format=json"
    est, edata, _ = _http_json(epmc_url, use_cache=use_cache, fetcher=fetcher)
    epmc_hits = 0
    if est == 200 and isinstance(edata, dict):
        for item in ((edata.get("resultList") or {}).get("result") or []):
            if not isinstance(item, dict):
                continue
            c_doi = clean_doi(item.get("doi") or "")
            if c_doi.lower() == doi.lower():
                continue
            epmc_hits += 1
            abst = (item.get("abstractText") or "").strip()
            if abst and len(contexts) < 12:
                contexts.append({
                    "source": "europepmc",
                    "citing_doi": c_doi,
                    "citing_title": item.get("title") or "",
                    "citing_year": int(item["pubYear"]) if str(item.get("pubYear", "")).isdigit() else None,
                    "intents": ["critique_cue"] if CRITIQUE_RX.search(abst) else ["mention"],
                    "is_influential": False,
                    "snippet": abst[:360],
                })

    return {
        "s2_status": s2_status_label,
        "europepmc_status": est,
        "europepmc_related_hits": epmc_hits,
        "citing_contexts": contexts[:12],
    }


def build_fetch_manifest(report: dict[str, Any], max_items: int = 12) -> dict[str, Any]:
    layer1 = report.get("layer1_openalex") or {}
    ordered_buckets = [
        ("critique_or_comment", layer1.get("critique_or_comment") or []),
        ("method_modification_or_calibration", layer1.get("method_modification_or_calibration") or []),
        ("foundation_ancestors", layer1.get("foundation_ancestors") or []),
    ]
    seen_clusters: set[str] = set()
    works: list[dict[str, Any]] = []
    seed = layer1.get("seed") or {}
    if seed.get("work_cluster_id"):
        seen_clusters.add(seed["work_cluster_id"])

    for role, items in ordered_buckets:
        for item in items:
            cid = item.get("work_cluster_id") or ""
            if not cid or cid in seen_clusters:
                continue
            seen_clusters.add(cid)
            if item.get("in_local_corpus"):
                continue
            if not item.get("doi") and not item.get("oa_url"):
                continue
            works.append({
                "slug": item["slug"],
                "title": item["title"],
                "doi": item["doi"],
                "year": item["year"],
                "authors": item["authors"],
                "venue": item["venue"],
                "oa_url": item["oa_url"],
                "work_cluster_id": cid,
                "selection_reason": role,
                "priority": "P0" if role == "critique_or_comment" else "P1",
            })
            if len(works) >= max_items:
                break
        if len(works) >= max_items:
            break

    return {
        "schema_version": "lj-manifest/v3",
        "generated_at": report["generated_at"],
        "seed_doi": report["seed_doi"],
        "purpose": "lineage_pedigree_and_battleground",
        "works": works,
    }


def render_markdown(report: dict[str, Any]) -> str:
    l0 = report["layer0_integrity"]
    l1 = report["layer1_openalex"]
    l2 = report["layer2_contexts"]
    seed = l1.get("seed") or {}
    title = seed.get("title") or l0.get("crossref_title") or report["seed_doi"]

    lines = [
        f"# Pedigree & Post-Publication Battleground (`{report['seed_doi']}`)",
        "",
        f"- **Target Work**: **{title}** ({seed.get('year') or 'n.d.'}, *{seed.get('venue') or 'venue unknown'}*)",
        f"- **OpenAlex Citations**: `{seed.get('cited_by_count', 'n/a')}` · **Retracted**: `{l0['retracted'] or seed.get('is_retracted', False)}`",
    ]
    if l0.get("scite_tallies"):
        t = l0["scite_tallies"]
        lines.append(
            f"- **Scite Tallies**: supporting `{t.get('supporting', 0)}` · contradicting `{t.get('contradicting', 0)}` "
            f"· mentioning `{t.get('mentioning', 0)}` / total `{t.get('total', 0)}`"
        )
    if l0.get("scite_caveat"):
        lines.append(f"- **Epistemic Caveat**: {l0['scite_caveat']}")
    if l0.get("updates") or l0.get("editorial_notices"):
        lines.append(f"- **Editorial Updates / Notices**: `{json.dumps(l0['updates'] + l0['editorial_notices'], ensure_ascii=False)}`")
    lines.append("")

    def _fmt_bucket(heading: str, rows: list[dict[str, Any]]) -> None:
        lines.append(f"## {heading}")
        if not rows:
            lines.append("- *(No records matched in current scholarly graph snapshot.)*")
            lines.append("")
            return
        for r in rows:
            loc_tag = " `[本地✓]`" if r.get("in_local_corpus") else ""
            doi_str = f" · DOI: `{r['doi']}`" if r.get("doi") else ""
            terms_str = f" · matched: `{', '.join(r['matched_terms'])}`" if r.get("matched_terms") else ""
            lines.append(
                f"- **{r.get('authors', ['?'])[0] if r.get('authors') else 'Unknown'} ({r.get('year') or 'n.d.'})**{loc_tag} — "
                f"*{r['title']}* ({r.get('venue') or 'n/a'}, cited `{r.get('cited_by_count', 0)}`){doi_str}{terms_str}"
            )
        lines.append("")

    _fmt_bucket("1. Load-Bearing Pedigree (`foundation_ancestors`)", l1.get("foundation_ancestors") or [])
    _fmt_bucket("2. Post-Publication Critiques, Comments & Reassessments (`critique_or_comment`)", l1.get("critique_or_comment") or [])
    _fmt_bucket("3. Method Modifications, Calibrations & Benchmarks (`method_modification_or_calibration`)", l1.get("method_modification_or_calibration") or [])
    _fmt_bucket("4. High-Impact Adopters (`influential_adopters`)", l1.get("influential_adopters") or [])

    lines.append(f"## 5. Citing Context Snippets (`S2: {l2['s2_status']}` · `EuropePMC hits: {l2['europepmc_related_hits']}`)")
    if not l2.get("citing_contexts"):
        lines.append("- *(No open citing sentence snippets returned; fetch top `critique_or_comment` DOIs via `lj-fetch` for primary full-text verification.)*")
    else:
        for ctx in l2["citing_contexts"][:6]:
            lines.append(
                f"- **{ctx.get('citing_title') or ctx.get('citing_doi') or 'Citing work'}** ({ctx.get('citing_year') or 'n.d.'}, `{ctx['source']}`): "
                f"\"{ctx['snippet']}\""
            )
    lines.append("")
    return "\n".join(lines)


def run_lineage_probe(
    doi: str,
    *,
    method_terms: list[str] | None = None,
    premise_terms: list[str] | None = None,
    local_dir: Path | None = None,
    max_per_bucket: int = 8,
    use_cache: bool = True,
    fetcher: Any = None,
) -> dict[str, Any]:
    cleaned = clean_doi(doi)
    if not cleaned:
        raise ValueError(f"Invalid DOI: {doi!r}")
    terms = [t.strip() for t in (method_terms or []) + (premise_terms or []) if t and t.strip()]
    local_dois, doi_to_slug = _scan_local_dois(local_dir)

    l0 = probe_layer0_integrity(cleaned, use_cache=use_cache, fetcher=fetcher)
    l1 = probe_layer1_openalex(
        cleaned,
        terms=terms,
        local_dois=local_dois,
        doi_to_slug=doi_to_slug,
        max_per_bucket=max_per_bucket,
        use_cache=use_cache,
        fetcher=fetcher,
    )
    seed_title = ((l1.get("seed") or {}).get("title")) or l0.get("crossref_title") or ""
    l2 = probe_layer2_contexts(cleaned, seed_title, use_cache=use_cache, fetcher=fetcher)

    report = {
        "schema_version": "lj-lineage-focus/v5.0",
        "generated_at": utc_now_iso(),
        "seed_doi": cleaned,
        "terms": terms,
        "layer0_integrity": l0,
        "layer1_openalex": l1,
        "layer2_contexts": l2,
    }
    report["fetch_manifest_preview_count"] = len(build_fetch_manifest(report)["works"])
    return report


@boundary
@report_conflicts
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Probe a seed paper's pedigree and post-publication battleground (`lj-search` v5.0).")
    ap.add_argument("--doi", required=True, help="Target seed paper DOI (e.g. 10.1111/1365-2664.13499)")
    ap.add_argument("--method-terms", default="", help="Comma-separated focal method terms (e.g. 'BACI,before-after,simulation')")
    ap.add_argument("--premise-terms", default="", help="Comma-separated load-bearing premise terms")
    ap.add_argument(
        "--local-dir",
        type=Path,
        default=Path(os.environ["LJ_PAPERS_DIR"]) if os.environ.get("LJ_PAPERS_DIR") else None,
        help="Local corpus papers directory for `in_local_corpus` tagging",
    )
    ap.add_argument("--max-per-bucket", type=int, default=8, help="Maximum works per lineage bucket (default: 8)")
    ap.add_argument("--no-cache", action="store_true", help="Disable SQLite metadata cache")
    ap.add_argument("--out", type=Path, help="Output JSON report path")
    ap.add_argument("--md-out", type=Path, help="Output Markdown battleground summary path")
    ap.add_argument("--manifest-out", type=Path, help="Output lj-fetch manifest.json for unread pedigree/critique papers")
    external_args(ap)
    args = ap.parse_args(argv)

    require_external(args)
    m_terms = [x.strip() for x in args.method_terms.split(",") if x.strip()]
    p_terms = [x.strip() for x in args.premise_terms.split(",") if x.strip()]
    report = run_lineage_probe(
        args.doi,
        method_terms=m_terms,
        premise_terms=p_terms,
        local_dir=args.local_dir,
        max_per_bucket=args.max_per_bucket,
        use_cache=not args.no_cache,
    )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        create_once(args.out, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    if args.manifest_out:
        manifest = build_fetch_manifest(report)
        args.manifest_out.parent.mkdir(parents=True, exist_ok=True)
        create_once(args.manifest_out, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    md = render_markdown(report)
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        create_once(args.md_out, md)
        print(f"Wrote lineage battleground report -> {args.md_out}")
    elif not args.out:
        print(md)
    else:
        print(json.dumps({"seed_doi": report["seed_doi"], "fetch_candidates": report["fetch_manifest_preview_count"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
