"""Opt-in archive recovery for eligible public repository links."""
import datetime as dt
import json
import re
from urllib.parse import unquote, urlencode, urlsplit

from attempt_ledger import canonical_url
from retrieval_leads import ACADEMIC_REPOSITORIES, OA_KINDS, host_in, safe_public_url


ARCHIVE_HOST = "web.archive.org"
COMMERCIAL = {
    "science.org", "elsevier.com", "sciencedirect.com", "cell.com", "springer.com",
    "springernature.com", "springeropen.com", "nature.com", "biomedcentral.com", "wiley.com",
    "tandfonline.com", "taylorfrancis.com", "sagepub.com", "oup.com", "academic.oup.com",
    "cambridge.org", "jstor.org", "degruyter.com", "worldscientific.com", "ieee.org", "acm.org",
    "pnas.org", "aps.org", "acs.org", "rsc.org", "emerald.com", "doi.org", "karger.com",
    "lww.com", "nejm.org", "bmj.com", "theiet.org", "mdpi.com", "frontiersin.org",
}


def archive_url_allowed(url):
    return (safe_public_url(url) and urlsplit(url).scheme == "https"
            and urlsplit(url).hostname == ARCHIVE_HOST and urlsplit(url).port in (None, 443))


def eligible(candidate, status, outcome):
    if outcome in {"paywall-html", "waf-html"} or not (status in {404, 410} or outcome == "nx-domain"):
        return False
    url = candidate["url"]
    if not safe_public_url(url) or candidate.get("headers") or candidate.get("primary"):
        return False
    parts = urlsplit(url)
    # Queryless public URLs avoid both signed requests and leaking opaque access parameters to CDX.
    if (parts.query or re.search(r"(?:[/;])(?:sig(?:nature)?|signed|token|session|jsessionid|credential)(?:[/=;]|$)",
                                 unquote(parts.path), re.I)
            or host_in(parts.hostname, COMMERCIAL | {"archive.org"})):
        return False
    explicit = (candidate.get("source_api") == "external-lead" or
                "external-lead" in candidate.get("discovered_by", ()))
    return host_in(parts.hostname, ACADEMIC_REPOSITORIES) or (
        explicit and candidate.get("source_kind") in OA_KINDS)


def authoritative_nxdomain(client, url):
    """Confirm the local name error with an authenticated DNS negative answer."""
    name = urlsplit(url).hostname
    endpoint = "https://dns.google/resolve?" + urlencode({"name": name, "type": "A", "edns_client_subnet": "0.0.0.0/0"})
    response = client.download_stream(endpoint, max_bytes=16 * 1024, timeout=10, strict_public=True,
                                      max_redirects=0, url_validator=lambda u: u == endpoint)
    if response.status != 200 or response.error:
        return response.status, False
    try:
        payload = json.loads(response.preview)
    except (ValueError, UnicodeError):
        return response.status, False
    return response.status, bool(isinstance(payload, dict) and payload.get("Status") == 3
                                 and payload.get("AD") is True and payload.get("TC") is False
                                 and payload.get("Question") == [{"name": name + ".", "type": 1}])


def query_snapshots(url, download_stream, *, max_bytes=64 * 1024):
    original = canonical_url(url)
    params = [("url", original), ("filter", "statuscode:200"), ("filter", "mimetype:application/pdf"),
              ("output", "json"), ("limit", "-5")]
    endpoint = f"https://{ARCHIVE_HOST}/cdx/search/cdx?{urlencode(params)}"
    response = download_stream(endpoint, max_bytes=max_bytes, timeout=20,
                               url_validator=archive_url_allowed, strict_public=True)
    if response.status != 200 or response.error:
        return response.status, []
    try:
        columns, *rows = json.loads(response.preview)
        if not isinstance(columns, list) or any(not isinstance(column, str) for column in columns):
            return response.status, []
    except (ValueError, TypeError):
        return response.status, []
    snapshots = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != len(columns):
            continue
        record = dict(zip(columns, row))
        timestamp = str(record.get("timestamp", ""))
        digest = str(record.get("digest", ""))
        archived = record.get("original")
        if (not isinstance(archived, str) or canonical_url(archived) != original
                or record.get("mimetype") != "application/pdf" or str(record.get("statuscode")) != "200"
                or not re.fullmatch(r"[0-9]{14}", timestamp) or not re.fullmatch(r"[A-Za-z0-9=-]{1,80}", digest)):
            continue
        try:
            dt.datetime.strptime(timestamp, "%Y%m%d%H%M%S")
        except ValueError:
            continue
        snapshots[timestamp] = dict(original_url=original, timestamp=timestamp, digest=digest,
                                    mimetype="application/pdf",
                                    archive_url=f"https://{ARCHIVE_HOST}/web/{timestamp}id_/{original}")
    return response.status, [snapshots[ts] for ts in sorted(snapshots, reverse=True)[:5]]
