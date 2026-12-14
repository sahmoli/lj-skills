#!/usr/bin/env python3
"""Deterministic bibliographic, independent-registry & integrity resolver (`_shared` v3.0).

stdlib-only. Queries Crossref / OpenAlex / PubMed E-utilities / arXiv Atom API / DataCite.
Preserves 100% cache-key backward compatibility for Crossref & OpenAlex while adding:
  1. Independent registry lineage tracking (`crossref`, `pubmed`, `arxiv`, `datacite`,
     plus `openalex` noted as downstream aggregator of Crossref unless carrying independent
     PMID/PMCID/MAG/OA signals — per OpenDraft ≥2-registry verification discipline).
  2. Axis 1.5 integrity checks: retractions, corrections/expressions of concern, and
     preprint-to-published VoR resolution (`published_doi`).
  3. Optional `--bibtex-out <verified.bib>` deterministic BibTeX export for resolved clean works.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _lj.policy import boundary, check_agent_source, public_json

CROSSREF = "https://api.crossref.org"
OPENALEX = "https://api.openalex.org"
PUBMED = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
ARXIV = "https://export.arxiv.org/api/query"
DATACITE = "https://api.datacite.org/dois"

from corpus_schema import clean_doi, extract_arxiv_id
from file_cas import atomic_write, digest_or_missing


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _cache_key(service: str, url: str) -> str:
    return hashlib.sha256(f"{service}\n{url}".encode()).hexdigest()


def _cache_path(cache_dir: Path, service: str, url: str) -> Path:
    return cache_dir / f"{_cache_key(service, url)}.json"


def _load_cache(cache_dir: Path | None, service: str, url: str):
    if cache_dir is None:
        return None
    path = _cache_path(cache_dir, service, url)
    if not path.is_file():
        return None
    try:
        cached = json.loads(path.read_bytes())
    except (ValueError, OSError):
        return None
    if (not isinstance(cached, dict) or cached.get("service") != service
            or cached.get("url", url) != url or cached.get("http_status") != 200
            or cached.get("body") is None or cached.get("error")):
        return None
    return cached


def _save_cache(cache_dir: Path | None, service: str, url: str, payload: dict) -> None:
    if cache_dir is None:
        return
    if payload.get("error") or payload.get("http_status") != 200:
        return
    target = _cache_path(cache_dir, service, url)
    public = {k: v for k, v in payload.items() if k != "url"}
    try:
        atomic_write(target, json.dumps(public, ensure_ascii=False), digest_or_missing(target))
    except RuntimeError:
        pass  # Cache races cannot change this invocation's evidence.


def _fetch(url: str, timeout: float = 20.0, expect_xml: bool = False) -> tuple[int | None, dict | str | None, str | None]:
    request = urllib.request.Request(url, headers={"User-Agent": "lj-skills/resolve_citation/3.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status = response.getcode()
    except urllib.error.HTTPError as exc:
        return exc.code, None, str(exc)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, None, str(exc)
    text = raw.decode("utf-8", errors="replace")
    if expect_xml:
        return status, text, None
    try:
        return status, json.loads(text), None
    except json.JSONDecodeError:
        return status, None, "non-json response"


def query_service(
    service: str,
    url: str,
    cache_dir: Path | None,
    cache_only: bool,
    min_interval: float,
    last_request: list[float],
    expect_xml: bool = False,
) -> dict:
    cached = _load_cache(cache_dir, service, url)
    if cached is not None:
        cached = dict(cached)
        cached["from_cache"] = True
        return cached
    if cache_only:
        return {
            "service": service,
            "url": url,
            "http_status": None,
            "body": None,
            "error": "cache-miss under --from-cache-only",
            "from_cache": False,
        }
    elapsed = time.monotonic() - last_request[0]
    if elapsed < min_interval:
        time.sleep(min_interval - elapsed)
    status, body, error = _fetch(url, expect_xml=expect_xml)
    last_request[0] = time.monotonic()
    payload = {
        "service": service,
        "url": url,
        "http_status": status,
        "body": body,
        "error": error,
        "from_cache": False,
        "fetched_at": _now(),
    }
    _save_cache(cache_dir, service, url, payload)
    return payload


def _norm(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _title_from_crossref(item: dict) -> str:
    titles = item.get("title") or []
    return titles[0] if titles else ""


def _authors_from_crossref(item: dict) -> list[str]:
    out = []
    for author in item.get("author") or []:
        family = author.get("family") or ""
        given = author.get("given") or ""
        name = " ".join(part for part in (given, family) if part)
        if name:
            out.append(name)
    return out


def _year_from_crossref(item: dict):
    issued = ((item.get("issued") or {}).get("date-parts") or [[None]])[0]
    return issued[0] if issued else None


def _crossref_integrity(item: dict) -> dict:
    is_retracted = False
    signals: list[str] = []
    published_doi: str | None = None
    work_type = (item.get("type") or "").lower()

    for upd in item.get("update-to") or []:
        utype = (upd.get("type") or "").lower()
        ulabel = (upd.get("label") or "").lower()
        target_doi = upd.get("DOI") or ""
        if "retract" in utype or "retract" in ulabel:
            is_retracted = True
            signals.append(f"crossref:update-to:{utype or ulabel}({target_doi})")
        elif utype or ulabel:
            signals.append(f"crossref:update-to:{utype or ulabel}({target_doi})")

    relation = item.get("relation") or {}
    if isinstance(relation, dict):
        for rel_key, entries in relation.items():
            rk = rel_key.lower()
            if not isinstance(entries, list):
                continue
            for entry in entries:
                rid = entry.get("id") or ""
                if "retract" in rk:
                    is_retracted = True
                    signals.append(f"crossref:relation:{rel_key}({rid})")
                elif rk == "is-preprint-of" and rid:
                    published_doi = rid
                    signals.append(f"crossref:preprint-published({rid})")
                elif rk in ("is-updated-by", "has-correction", "has-expression-of-concern"):
                    signals.append(f"crossref:relation:{rel_key}({rid})")

    title_lower = _title_from_crossref(item).lower()
    if title_lower.startswith(("retracted:", "retraction:", "retraction notice")):
        is_retracted = True
        signals.append("crossref:retracted-title-prefix")

    return {
        "is_retracted": is_retracted,
        "work_type": work_type or None,
        "published_doi": published_doi,
        "signals": signals,
    }


def _openalex_integrity(item: dict) -> dict:
    is_retracted = bool(item.get("is_retracted"))
    signals: list[str] = []
    published_doi: str | None = None
    work_type = (item.get("type") or "").lower()

    if is_retracted:
        signals.append("openalex:is_retracted=true")

    primary_doi = (item.get("doi") or "").replace("https://doi.org/", "").strip() or None
    for loc in item.get("locations") or []:
        if not isinstance(loc, dict):
            continue
        ver = (loc.get("version") or "").lower()
        src_type = ((loc.get("source") or {}).get("type") or "").lower()
        loc_doi = (loc.get("doi") or "").replace("https://doi.org/", "").strip() if loc.get("doi") else None
        if work_type == "preprint" and ver == "publishedversion" and src_type == "journal":
            published_doi = loc_doi or primary_doi
            signals.append(f"openalex:preprint-has-published-version({published_doi or 'journal'})")

    return {
        "is_retracted": is_retracted,
        "work_type": work_type or None,
        "published_doi": published_doi,
        "signals": signals,
    }


def _match_from_crossref(item: dict) -> dict:
    integ = _crossref_integrity(item)
    return {
        "service": "crossref",
        "registry_lineage": "crossref",
        "doi": item.get("DOI"),
        "title": _title_from_crossref(item),
        "authors": _authors_from_crossref(item),
        "year": _year_from_crossref(item),
        "venue": (item.get("container-title") or [None])[0],
        "page": item.get("page"),
        "volume": item.get("volume"),
        "issue": item.get("issue"),
        "is_retracted": integ["is_retracted"],
        "work_type": integ["work_type"],
        "published_doi": integ["published_doi"],
        "integrity_signals": integ["signals"],
    }


def _match_from_openalex(item: dict) -> dict:
    authors = [auth.get("author", {}).get("display_name") for auth in item.get("authorships") or []]
    integ = _openalex_integrity(item)
    oa = item.get("open_access") or {}
    ids = item.get("ids") or {}
    return {
        "service": "openalex",
        "registry_lineage": "openalex(aggregator)",
        "doi": (item.get("doi") or "").replace("https://doi.org/", "") or None,
        "openalex_id": item.get("id"),
        "pmid": (ids.get("pmid") or "").replace("https://pubmed.ncbi.nlm.nih.gov/", "") or None,
        "title": item.get("title") or item.get("display_name"),
        "authors": [name for name in authors if name],
        "year": item.get("publication_year"),
        "venue": ((item.get("primary_location") or {}).get("source") or {}).get("display_name"),
        "cited_by_count": item.get("cited_by_count"),
        "oa_url": oa.get("oa_url"),
        "is_retracted": integ["is_retracted"],
        "work_type": integ["work_type"],
        "published_doi": integ["published_doi"],
        "integrity_signals": integ["signals"],
    }


def _arxiv_items(body) -> list[dict]:
    if not isinstance(body, str) or "<entry>" not in body:
        return []
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    items: list[dict] = []
    for entry in root.findall("atom:entry", ns):
        raw_id = (entry.findtext("atom:id", "", ns) or "").strip()
        aid = extract_arxiv_id(raw_id)
        title = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ns) or "")).strip()
        if not title:
            continue
        authors = [
            re.sub(r"\s+", " ", (a.findtext("atom:name", "", ns) or "")).strip()
            for a in entry.findall("atom:author", ns)
        ]
        published = (entry.findtext("atom:published", "", ns) or "").strip()
        year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
        pub_doi = (entry.findtext("arxiv:doi", "", ns) or "").strip() or None
        journal_ref = (entry.findtext("arxiv:journal_ref", "", ns) or "").strip() or None
        signals: list[str] = []
        if pub_doi:
            signals.append(f"arxiv:published-doi({pub_doi})")
        clean_aid = re.sub(r"v\d+$", "", aid) if aid else None
        items.append({
            "service": "arxiv",
            "registry_lineage": "arxiv",
            "doi": f"10.48550/arXiv.{clean_aid}" if clean_aid else None,
            "arxiv_id": aid,
            "title": title,
            "authors": [a for a in authors if a],
            "year": year,
            "venue": journal_ref or "arXiv",
            "oa_url": f"https://arxiv.org/pdf/{aid}.pdf" if aid else None,
            "is_retracted": False,
            "work_type": "preprint",
            "published_doi": pub_doi,
            "integrity_signals": signals,
        })
    return items


def _datacite_items(body) -> list[dict]:
    if not isinstance(body, dict):
        return []
    data = body.get("data")
    if isinstance(data, dict):
        attrs = data.get("attributes") or {}
        titles = attrs.get("titles") or []
        t = (titles[0].get("title") if titles and isinstance(titles[0], dict) else "") or ""
        creators = [c.get("name") or f"{c.get('givenName','')} {c.get('familyName','')}".strip() for c in (attrs.get("creators") or [])]
        return [{
            "service": "datacite",
            "registry_lineage": "datacite",
            "doi": attrs.get("doi"),
            "title": t,
            "authors": [c for c in creators if c],
            "year": attrs.get("publicationYear"),
            "venue": attrs.get("publisher"),
            "is_retracted": False,
            "work_type": (attrs.get("types") or {}).get("resourceTypeGeneral", "dataset").lower(),
            "published_doi": None,
            "integrity_signals": [],
        }]
    return []


def _score(ref: dict, match: dict) -> float:
    score = 0.0
    if ref.get("doi") and match.get("doi") and _norm(ref["doi"]) == _norm(match["doi"]):
        score += 0.7
    if ref.get("arxiv_id") and match.get("arxiv_id"):
        a1 = re.sub(r"v\d+$", "", _norm(ref["arxiv_id"]))
        a2 = re.sub(r"v\d+$", "", _norm(match["arxiv_id"]))
        if a1 == a2:
            score += 0.7
    if ref.get("title") and match.get("title"):
        a, b = _norm(ref["title"]), _norm(match["title"])
        if a == b:
            score += 0.3
        elif a in b or b in a:
            score += 0.2
        elif set(a.split()) & set(b.split()):
            score += 0.1
    if ref.get("year") and match.get("year") and str(ref["year"]) == str(match["year"]):
        score += 0.1
    if ref.get("author") and match.get("authors"):
        family = _norm(ref["author"]).split()[-1]
        if any(family in _norm(name) for name in match["authors"]):
            score += 0.1
    return min(score, 1.0)


def _crossref_items(body):
    if not isinstance(body, dict):
        return []
    message = body.get("message")
    if not isinstance(message, dict):
        return []
    if message.get("DOI"):
        return [message]
    return list(message.get("items") or [])


def _openalex_items(body):
    if not isinstance(body, dict):
        return []
    if body.get("id") or body.get("doi"):
        return [body]
    return list(body.get("results") or [])


def _pubmed_items(body, requested):
    """An ESearch hit is a lead. Only metadata returned for that UID counts."""
    result = body.get("result") if isinstance(body, dict) else None
    if not isinstance(result, dict):
        return
    for uid in requested:
        row = result.get(uid)
        if not isinstance(row, dict) or str(row.get("uid")) != uid or not row.get("title"):
            continue
        dois = {clean_doi(a.get("value")).lower() for a in row.get("articleids") or []
                if a.get("idtype") == "doi" and a.get("value")}
        if len(dois) > 1:
            continue
        types = {_norm(kind) for kind in row.get("pubtype", [])}
        yield {
            "service": "pubmed", "registry_lineage": "pubmed", "pmid": uid,
            "doi": next(iter(dois), None), "title": row["title"],
            "authors": [a["name"] for a in row.get("authors") or [] if a.get("name")],
            "year": str(row.get("pubdate") or "")[:4], "venue": row.get("source"),
            "is_retracted": "retracted publication" in types, "integrity_signals": [],
        }


def _doi(row):
    value = clean_doi(row.get("doi")).lower()
    return value if re.fullmatch(r"10\.\d{4,9}/\S+", value) else ""


def _identity(ref, record):
    """Only exact identifiers resolve automatically. Titles rank candidates."""
    doi, aid = _doi(ref), _norm(ref.get("arxiv_id"))
    if ref.get("doi") and (not doi or doi != _doi(record)):
        return False
    if aid:
        observed = _norm(record.get("arxiv_id"))
        if not re.search(r"v\d+$", aid):
            observed = re.sub(r"v\d+$", "", observed)
        if observed != aid:
            return False
    if not record.get("title") or not (doi or aid):
        return False
    title = _norm(ref.get("title")).rstrip(".")
    actual = _norm(record["title"]).rstrip(".")
    if title and title != actual:
        return False
    return True


def _same_record(best, row):
    if best is row:
        return True
    for key in ("doi", "arxiv_id", "pmid"):
        a, b = (_doi(best), _doi(row)) if key == "doi" else (_norm(best.get(key)), _norm(row.get(key)))
        if a and b and a != b:
            return False
    return bool((_doi(best) and _doi(best) == _doi(row)) or
                any(best.get(k) and best.get(k) == row.get(k) for k in ("pmid", "arxiv_id")))


def parse_text_refs(text: str) -> list[dict]:
    refs = []
    for index, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        doi = None
        doi_match = re.search(r"10\.\d{4,9}/\S+", line)
        if doi_match:
            doi = doi_match.group(0).rstrip(".)],;")
        arxiv_id = extract_arxiv_id(line)
        year = None
        year_match = re.search(r"\b(19|20)\d{2}\b", line)
        if year_match:
            year = year_match.group(0)
        author = line.split(",")[0].split("(")[0].strip()
        refs.append({
            "id": f"T{index}",
            "doi": doi,
            "arxiv_id": arxiv_id,
            "author": author,
            "year": year,
            "title": None if doi or arxiv_id else line,
        })
    return refs


def _summarize_integrity(candidates: list[dict], best: dict | None) -> dict:
    if not best:
        return {
            "status": "unknown",
            "is_retracted": False,
            "published_doi": None,
            "independent_registries": [],
            "registry_agreement": "none",
            "signals": [],
        }
    is_retracted = bool(best.get("is_retracted"))
    signals: list[str] = list(best.get("integrity_signals") or [])
    published_doi = best.get("published_doi")
    work_type = best.get("work_type")
    indep_roots: set[str] = set()

    for c in candidates:
        if _same_record(best, c):
            svc = c.get("service")
            if svc in ("crossref", "pubmed", "arxiv", "datacite"):
                indep_roots.add(svc)
            if c.get("is_retracted"):
                is_retracted = True
            for sig in c.get("integrity_signals") or []:
                if sig not in signals:
                    signals.append(sig)
            if not published_doi and c.get("published_doi"):
                published_doi = c["published_doi"]

    if not indep_roots and best.get("service") == "openalex":
        indep_roots.add("openalex")
    if is_retracted:
        status = "retracted"
    elif any("update-to" in s or "is-updated-by" in s or "correction" in s or "concern" in s for s in signals):
        status = "updated-or-corrected"
    elif published_doi and (work_type == "preprint" or (best.get("arxiv_id") and published_doi != best.get("doi"))):
        status = "preprint-published"
    elif work_type == "preprint" or (best.get("arxiv_id") and not published_doi):
        status = "preprint-only"
    else:
        status = "clean"

    agreement = "multi-registry-verified" if len(indep_roots) >= 2 else ("single-registry-verified" if len(indep_roots) == 1 else "none")
    return {
        "status": status,
        "is_retracted": is_retracted,
        "published_doi": published_doi,
        "independent_registries": sorted(indep_roots),
        "registry_agreement": agreement,
        "signals": signals,
    }


def resolve_one(
    ref: dict,
    services: list[str],
    mailto: str | None,
    cache_dir: Path | None,
    cache_only: bool,
    min_interval: float,
    last_request: list[float],
) -> dict:
    doi = clean_doi(ref.get("doi"))
    arxiv_id = ref.get("arxiv_id") or extract_arxiv_id(doi) or (not doi and extract_arxiv_id(ref.get("title")))
    if arxiv_id and not ref.get("arxiv_id"):
        ref = {**ref, "arxiv_id": arxiv_id}
    bibliographic = " ".join(str(ref.get(key) or "") for key in ("author", "year", "title")).strip()
    queries = []
    candidates = []

    def add(service: str, url: str, extractor, expect_xml: bool = False):
        result = query_service(service, url, cache_dir, cache_only, min_interval, last_request, expect_xml=expect_xml)
        queries.append({
            "service": service,
            "http_status": result.get("http_status"),
            "error": "unavailable" if result.get("error") else None,
            "cached": bool(result.get("from_cache")),
            "fetched_at": result.get("fetched_at"),
        })
        if result.get("http_status") == 200:
            for item in extractor(result.get("body")):
                if service == "crossref":
                    match = _match_from_crossref(item)
                elif service == "openalex":
                    match = _match_from_openalex(item)
                else:
                    match = item
                match["match_score"] = _score(ref, match)
                candidates.append(match)
            return result.get("body")

    params = {"mailto": mailto} if mailto else {}
    if "crossref" in services:
        if doi:
            add("crossref", f"{CROSSREF}/works/{urllib.parse.quote(doi)}?{urllib.parse.urlencode(params)}", _crossref_items)
        elif bibliographic:
            query = dict(params)
            query["query.bibliographic"] = bibliographic
            query["rows"] = "3"
            add("crossref", f"{CROSSREF}/works?{urllib.parse.urlencode(query)}", _crossref_items)
    if "openalex" in services:
        if doi:
            add("openalex", f"{OPENALEX}/works/doi:{urllib.parse.quote(doi)}?{urllib.parse.urlencode(params)}", _openalex_items)
        elif bibliographic:
            query = dict(params)
            query["search"] = bibliographic
            query["per_page"] = "3"
            add("openalex", f"{OPENALEX}/works?{urllib.parse.urlencode(query)}", _openalex_items)
    if "pubmed" in services and (doi or bibliographic):
        term = f"{doi}[AID]" if doi else bibliographic
        query = {"db": "pubmed", "term": term, "retmode": "json", "retmax": "3"}
        if mailto:
            query["email"] = mailto
            query["tool"] = "lj-skills"
        hits = add("pubmed", f"{PUBMED}/esearch.fcgi?{urllib.parse.urlencode(query)}", lambda _: ())
        found = hits.get("esearchresult") if isinstance(hits, dict) else None
        if isinstance(found, dict) and isinstance(found.get("idlist"), list):
            ids = [str(i) for i in found["idlist"] if re.fullmatch(r"[1-9][0-9]{0,9}", str(i))][:3]
            if ids:
                lookup = {"db": "pubmed", "id": ",".join(ids), "retmode": "json"}
                if mailto:
                    lookup.update(email=mailto, tool="lj-skills")
                add("pubmed", f"{PUBMED}/esummary.fcgi?{urllib.parse.urlencode(lookup)}",
                    lambda body: _pubmed_items(body, ids))
    if "arxiv" in services and (arxiv_id or (not doi and ref.get("title"))):
        if arxiv_id:
            clean_aid = arxiv_id
            add("arxiv", f"{ARXIV}?id_list={urllib.parse.quote(clean_aid)}", _arxiv_items, expect_xml=True)
        else:
            q = urllib.parse.quote(f'ti:"{ref.get("title", "")[:120]}"')
            add("arxiv", f"{ARXIV}?search_query={q}&max_results=3", _arxiv_items, expect_xml=True)
    if "datacite" in services and doi:
        add("datacite", f"{DATACITE}/{urllib.parse.quote(doi, safe='')}", _datacite_items)

    eligible = [item for item in candidates if _identity(ref, item)]
    best = max(eligible or candidates, key=lambda item: item.get("match_score", 0), default=None)
    reachable = [row for row in queries if row["http_status"] is not None]
    ok_empty = [row for row in reachable if row["http_status"] in (200, 404)]
    unreachable = [row for row in queries if row["http_status"] is None or (row["http_status"] >= 500)]
    if eligible:
        verdict = "resolved"
    elif best:
        verdict = "identity-conflict" if doi or arxiv_id else "candidate"
    elif unreachable:
        verdict = "api-unreachable"
    elif ok_empty:
        verdict = "no-match"
    else:
        verdict = "api-unreachable"

    integrity = _summarize_integrity(candidates, best if eligible else None)

    return {
        "id": ref.get("id"),
        "input": {key: ref.get(key) for key in ("doi", "arxiv_id", "author", "year", "title")},
        "queries": queries,
        "best_match": best,
        "integrity": integrity,
        "verdict": verdict,
        "checked_at": _now(),
    }


def render_bibtex(ledger: list[dict]) -> str:
    """Emit clean BibTeX entries ONLY for resolved, non-retracted works."""
    entries: list[str] = []
    seen_keys: set[str] = set()
    for row in ledger:
        if row.get("verdict") != "resolved":
            continue
        integ = row.get("integrity") or {}
        if integ.get("is_retracted"):
            continue
        m = row.get("best_match") or {}
        authors = m.get("authors") or []
        first_fam = re.sub(r"[^A-Za-z0-9]", "", (authors[0].split()[-1] if authors else "anon")).lower() or "ref"
        yr = str(m.get("year") or "nd")
        short_w = re.sub(r"[^A-Za-z0-9]", "", ((m.get("title") or "work").split()[0])).lower() or "work"
        key = f"{first_fam}{yr}{short_w}"
        if key in seen_keys:
            key = f"{key}_{row.get('id') or len(seen_keys)}"
        seen_keys.add(key)

        wtype = (m.get("work_type") or "").lower()
        bib_type = "misc" if "preprint" in wtype or "dataset" in wtype else ("book" if "book" in wtype else "article")
        doi = m.get("doi") or ""
        fields = [
            ("title", m.get("title") or ""),
            ("author", " and ".join(authors)),
            ("year", yr if yr != "nd" else ""),
            ("journal" if bib_type == "article" else "publisher", m.get("venue") or ""),
            ("volume", str(m.get("volume") or "")),
            ("number", str(m.get("issue") or "")),
            ("pages", str(m.get("page") or "")),
            ("doi", doi),
        ]
        lines = [f"@{bib_type}{{{key},"]
        for fk, fv in fields:
            if fv:
                safe_v = fv.replace("{", "\\{").replace("}", "\\}")
                lines.append(f"  {fk} = {{{safe_v}}},")
        lines.append("}")
        entries.append("\n".join(lines))
    return "\n\n".join(entries) + ("\n" if entries else "")


@boundary
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Resolve citations, verify multi-registry lineage & integrity, and export BibTeX."
    )
    parser.add_argument("refs", nargs="?", help="JSON array of {id, doi?, arxiv_id?, author?, year?, title?, claim?}")
    parser.add_argument("--from-text", dest="from_text")
    parser.add_argument("--out", required=True)
    parser.add_argument("--bibtex-out", default="", help="Optional path to write verified clean BibTeX")
    parser.add_argument("--cache")
    parser.add_argument("--mailto")
    parser.add_argument("--services", default="crossref,openalex,pubmed,arxiv")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--from-cache-only", action="store_true")
    mode.add_argument("--online", action="store_true", help="Explicit public registry access (offline by default)")
    parser.add_argument("--min-interval", type=float, default=1.0)
    args = parser.parse_args(argv)

    if args.from_text:
        text = Path(args.from_text).read_text(encoding="utf-8-sig")
        if args.online:
            check_agent_source(text)
        refs = parse_text_refs(text)
    elif args.refs:
        raw = Path(args.refs).read_bytes()
        refs = public_json(raw) if args.online else json.loads(raw)
        if not isinstance(refs, list):
            raise SystemExit("refs JSON must be an array")
    else:
        parser.error("provide refs.json or --from-text")

    if any(not isinstance(r, dict) for r in refs):
        parser.error("each reference must be an object")
    outputs = [Path(args.out)] + ([Path(args.bibtex_out)] if args.bibtex_out else [])
    if (len({o.resolve() for o in outputs}) != len(outputs)
            or Path(args.from_text or args.refs).resolve() in {o.resolve() for o in outputs}):
        parser.error("input and output files must be distinct")
    expected = {o: digest_or_missing(o) for o in outputs}
    services = [name.strip() for name in args.services.split(",") if name.strip()]
    cache_dir = Path(args.cache) if args.cache else None
    last_request = [0.0]
    ledger = [
        resolve_one(ref, services, args.mailto, cache_dir, not args.online, args.min_interval, last_request)
        for ref in refs
    ]
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(out_p, json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", expected[out_p])
    if args.bibtex_out:
        bib_p = Path(args.bibtex_out)
        bib_p.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(bib_p, render_bibtex(ledger), expected[bib_p])
    retracted = sum(1 for r in ledger if r.get("integrity", {}).get("is_retracted"))
    print(f"wrote {len(ledger)} records to {args.out} (retracted={retracted})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
