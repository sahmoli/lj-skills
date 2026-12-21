#!/usr/bin/env python3
"""Find legal book editions, open files and human library routes."""
import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote, urlencode, urljoin, urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "_shared"), str(SCRIPT_DIR)]
from _lj.policy import Denied, boundary, external_args, public_json, require_external
from retrieval_leads import build_handoff
from verify_pdf import normalize_text, extract_author_surname, validate as validate_pdf
from console import console_print as print
from corpus_schema import clean_doi, strict_doi
from url_policy import host_in, redact_url, redact_urls, safe_public_url


CATALOGS = {"doab_url": "https://directory.doabooks.org", "oapen_url": "https://library.oapen.org"}


def normalize_isbn(value):
    value = re.sub(r"[\s-]", "", str(value or "")).upper()
    if re.fullmatch(r"[0-9]{9}[0-9X]", value):
        digits = [int(d) if d != "X" else 10 for d in value]
        if sum(i * digit for i, digit in enumerate(digits, 1)) % 11:
            return ""
        value = "978" + value[:9]
        return value + str((-sum(int(d) * (1, 3)[i % 2] for i, d in enumerate(value))) % 10)
    if re.fullmatch(r"97[89][0-9]{10}", value) and sum(int(d) * (1, 3)[i % 2] for i, d in enumerate(value)) % 10 == 0:
        return value
    return ""


def _isbns(value):
    return {isbn for raw in value if (isbn := normalize_isbn(raw))} if isinstance(value, list) else {normalize_isbn(value)} - {""}


def _detail_isbns(metadata):
    return set().union(*(_isbns(value) for field, value in metadata.items()
                        if isinstance(field, str)
                        and re.fullmatch(r"(?:dc\.identifier\.)?isbn(?:[-_ ]?(?:10|13))?", field, re.I)))


def _matching_book(target_isbn, title, author, source_isbns, source_title, source_author):
    if target_isbn and source_isbns:
        return target_isbn in source_isbns
    source_title = normalize_text(str(source_title or ""))
    target_title = normalize_text(title)
    return bool(target_title and source_title == target_title and author
                and re.search(rf"\b{re.escape(author)}\b", normalize_text(str(source_author or ""))))


def local_book_matches(item, records):
    isbn = normalize_isbn(item.get("isbn"))
    title = str(item.get("title") or "")
    author = extract_author_surname(str(item.get("authors_year") or item.get("author") or ""))
    for record in records:
        if (_matching_book(isbn, title, author, _isbns(record.get("isbn")), record.get("title"),
                           record.get("author") or record.get("authors_year")) and record.get("path")):
            path = Path(record["path"])
            if path.is_file() and not path.is_symlink():
                yield path, record


def corpus_book_records(corpus):
    ledger = corpus / "_provenance.jsonl"
    if not ledger.is_file() or ledger.is_symlink():
        return
    with ledger.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            name = str(row.get("pdf_file") or "") if isinstance(row, dict) else ""
            if re.fullmatch(r"[^/\\:]+\.pdf", name, re.I):
                yield {**row, "path": corpus / name}


def book_edition(item):
    return {
        "doi": clean_doi(item.get("doi")).lower(), "isbn": normalize_isbn(item.get("isbn")),
        "title": normalize_text(str(item.get("title") or "")),
        "author": extract_author_surname(str(item.get("authors_year") or item.get("author") or "")),
        "year": str(item.get("year") or ""),
    }


def matching_book_rights(item, digest, record):
    evidence = record.get("book_rights")
    if (isinstance(evidence, dict) and evidence.get("artifact_sha256") == digest
            and evidence.get("edition") == book_edition(item) and safe_public_url(evidence.get("evidence_url"))):
        host = urlsplit(evidence["evidence_url"]).hostname
        if (evidence.get("basis") == "open_directory" and host_in(host, {"doabooks.org", "oapen.org"})) or (
            evidence.get("basis") == "open_license" and host == "archive.org" and evidence.get("license")
        ):
            return evidence
    return None


def _restricted(value):
    return str(value or "").strip().lower() not in {"", "0", "false", "none", "null", "no"}


def ia_book_state(metadata):
    lending = str(metadata.get("lending___status") or "").lower()
    if any(marker in lending for marker in ("unavailable", "waitlist", "disabled")):
        return "borrow_unavailable"
    if _restricted(lending):
        return "borrow_required"
    if _restricted(metadata.get("preview_only")) or str(metadata.get("ebook_access") or "").lower() in {"printdisabled", "preview"}:
        return "preview_only"
    if _restricted(metadata.get("access-restricted-item")):
        return "borrow_required"
    return "rights_unknown"


def ia_open_rights(identifier, meta):
    if not isinstance(meta, dict) or ia_book_state(meta) != "rights_unknown":
        return None
    license_url = str(meta.get("licenseurl") or "")
    license_parts = urlsplit(license_url) if safe_public_url(license_url) else urlsplit("")
    cc_license = (license_parts.hostname in {"creativecommons.org", "www.creativecommons.org"} and
                  bool(re.match(r"^/(?:licenses/by(?:-nc)?(?:-nd|-sa)?|publicdomain/(?:zero|mark))/(?:1\.0|2\.[05]|3\.0|4\.0)(?:/|$)",
                                license_parts.path)))
    rights = str(meta.get("rights") or "").strip().lower().rstrip(".")
    if not cc_license and rights not in {
        "public domain", "public domain mark", "cc0"
    }:
        return None
    return {"basis": "open_license", "evidence_url": f"https://archive.org/metadata/{identifier}",
            "license": redact_url(license_url) if cc_license else rights}


def ia_open_pdf(identifier, payload):
    """Offer bytes only with explicit open rights and an unrestricted public PDF."""
    if not ia_open_rights(identifier, payload.get("metadata") or {}):
        return ""
    for file in payload.get("files") or []:
        name = str(file.get("name") or "") if isinstance(file, dict) else ""
        if (name.lower().endswith(".pdf") and not _restricted(file.get("private"))
                and not any(marker in name.lower() for marker in ("encrypt", "preview", "sample"))
                and "/" not in name and "\\" not in name):
            return f"https://archive.org/download/{identifier}/{quote(name, safe='')}"
    return ""


def find_book_leads(item, fetch_json, *, local_records=()):
    title = str(item.get("title") or "")[:350]
    author = extract_author_surname(str(item.get("authors_year") or item.get("author") or ""))
    isbn = normalize_isbn(item.get("isbn"))
    publisher = item.get("publisher_url") or ""
    handoff = build_handoff(item.get("doi") or "", publisher_landing=publisher, isbn=isbn)
    result = dict(state="user_action_required", isbn=isbn, candidates=[], rights_evidence={},
                  routes=dict.fromkeys([*CATALOGS, "ia_borrow_url", "openlibrary_url", "publisher_url", "openurl_query"], ""))
    routes = result["routes"]
    routes.update(publisher_url=handoff["publisher_landing_url"], openurl_query=handoff["openurl_query"])
    for path, record in local_book_matches(item, local_records):
        verdict = validate_pdf(path, kind="book", title=title, doi=str(item.get("doi") or record.get("doi") or ""),
                               authors_year=str(item.get("authors_year") or record.get("authors_year") or author),
                               year=item.get("year") or record.get("year"))
        if verdict["status"] == "verified":
            evidence = matching_book_rights(item, verdict["sha256"], record)
            return {**result, "local_match": str(path), "sha256": verdict["sha256"],
                    "state": "verified_open_book" if evidence else "rights_unknown"}
    if not (title or isbn):
        return result
    states = {"institutional_or_purchase_required"} if publisher else set()
    for label, base in CATALOGS.items():
        query = urlencode({"query": isbn or title, "expand": "metadata,bitstreams", "limit": 5})
        _, rows, _ = fetch_json(f"{base}/rest/search?{query}")
        for row in rows[:5] if isinstance(rows, list) else ():
            if not isinstance(row, dict):
                continue
            fields = {}
            for field in row.get("metadata") or []:
                if isinstance(field, dict):
                    fields.setdefault(field.get("key"), []).append(field.get("value"))
            detail_isbns = _detail_isbns(fields)
            if isbn and detail_isbns and isbn not in detail_isbns:
                states.add("edition_mismatch")
                continue
            if not _matching_book(isbn, title, author, detail_isbns,
                                  row.get("name"), fields.get("dc.contributor.author")):
                continue
            handle = row.get("handle")
            if isinstance(handle, str) and re.fullmatch(r"[\w.-]+/[\w.-]+", handle):
                routes[label] = f"{base}/handle/{handle}"
            for bs in row.get("bitstreams") or []:
                if not isinstance(bs, dict) or bs.get("mimeType") != "application/pdf":
                    continue
                url = urljoin(base, str(bs.get("retrieveLink") or ""))
                if bs.get("retrieveLink") and safe_public_url(url) and host_in(urlsplit(url).hostname, {"doabooks.org", "oapen.org"}):
                    result["candidates"].append((url, label.removesuffix("_url") + "-monograph"))
                    if routes[label]:
                        result["rights_evidence"][url] = {"basis": "open_directory", "evidence_url": routes[label]}

    query = {"isbn": isbn} if isbn else {"title": title, "author": author}
    query.update(limit=5, fields="key,title,author_name,isbn,ebook_access")
    _, ol, _ = fetch_json("https://openlibrary.org/search.json?" + urlencode(query))
    for doc in (ol.get("docs") or [])[:5] if isinstance(ol, dict) else ():
        if not isinstance(doc, dict):
            continue
        if not _matching_book(isbn, title, author, _isbns(doc.get("isbn")), doc.get("title"), doc.get("author_name")):
            if isbn and normalize_text(str(doc.get("title") or "")) == normalize_text(title):
                states.add("edition_mismatch")
            continue
        key = str(doc.get("key") or "")
        if re.fullmatch(r"/(?:books|works)/OL\d+[MW]", key):
            routes["openlibrary_url"] = "https://openlibrary.org" + key
        ol_state = {"borrowable": "borrow_required", "printdisabled": "preview_only",
                    "no_ebook": "institutional_or_purchase_required"}.get(doc.get("ebook_access"))
        if ol_state:
            states.add(ol_state)

    expression = (f'isbn:"{isbn}"' if isbn else 'title:"' + re.sub(r'["\\]', " ", title) + '"')
    query = urlencode({"q": f"mediatype:texts AND {expression}", "fl[]": (
        "identifier,title,creator,isbn,openlibrary_edition,lending___status,access-restricted-item,preview_only"),
        "rows": 5, "output": "json"})
    _, archive, _ = fetch_json("https://archive.org/advancedsearch.php?" + query)
    response = archive.get("response") if isinstance(archive, dict) else None
    for doc in (response.get("docs") or [])[:5] if isinstance(response, dict) else ():
        if not isinstance(doc, dict) or not _matching_book(isbn, title, author, _isbns(doc.get("isbn")),
                                                         doc.get("title"), doc.get("creator")):
            continue
        identifier = str(doc.get("identifier") or "")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", identifier):
            continue
        state = ia_book_state(doc)
        if state == "rights_unknown":
            _, snapshot, _ = fetch_json(f"https://archive.org/metadata/{identifier}")
            if isinstance(snapshot, dict) and isinstance(snapshot.get("metadata"), dict):
                detail = snapshot["metadata"]
                detail_isbns = _detail_isbns(detail)
                search_edition, detail_edition = doc.get("openlibrary_edition"), detail.get("openlibrary_edition")
                if ((isbn and detail_isbns and isbn not in detail_isbns)
                        or (search_edition and detail_edition and search_edition != detail_edition)):
                    states.add("edition_mismatch")
                    continue
                state = ia_book_state(detail)
                if pdf := ia_open_pdf(identifier, snapshot):
                    result["candidates"].append((pdf, "internet-archive-open"))
                    result["rights_evidence"][pdf] = ia_open_rights(identifier, detail)
        if state in {"borrow_required", "borrow_unavailable", "preview_only"}:
            routes["ia_borrow_url"] = f"https://archive.org/details/{identifier}"
        states.add(state)
    result["state"] = next((state for state in (
        "borrow_required", "borrow_unavailable", "preview_only", "edition_mismatch",
        "institutional_or_purchase_required", "rights_unknown") if state in states), "user_action_required")
    return result


@boundary
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", default="")
    parser.add_argument("--author", default="")
    parser.add_argument("--year", type=int)
    parser.add_argument("--isbn", default="")
    parser.add_argument("--doi", default="")
    parser.add_argument("--publisher-url", default="")
    parser.add_argument("--local-index", type=Path, help="JSON array of title, author, ISBN and local path records")
    external_args(parser)
    args = parser.parse_args(argv)
    require_external(args)
    try:
        args.doi = strict_doi(args.doi)
    except ValueError:
        raise Denied() from None
    if not (args.title or args.isbn):
        parser.error("supply --title or --isbn")
    from fetch_oa import http_get_json
    local_records = public_json(args.local_index.read_bytes()) if args.local_index else []
    if not isinstance(local_records, list) or any(not isinstance(row, dict) for row in local_records):
        parser.error("invalid local index")
    result = find_book_leads(vars(args), http_get_json, local_records=local_records)
    entries = result.pop("rights_evidence")
    result["rights_evidence"] = [{"url": url, **evidence} for url, evidence in entries.items()]
    print(json.dumps(redact_urls(result), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
