"""Admit public leads as data and build export-only browser handoffs."""
import ipaddress
import re
from urllib.parse import quote, urlencode, urlsplit

from _lj.policy import Denied, PUBLIC, public_json
from corpus_schema import strict_doi
from url_policy import canonical_url, redact_url, scholar_host
from transport import public_ip_address


BROWSER_ONLY = {"academia.edu", "researchgate.net"}
ARCHIVE_HOSTS = {"web.archive.org", "wayback.archive.org"}
ACADEMIC_REPOSITORIES = {
    "arxiv.org", "biorxiv.org", "medrxiv.org", "zenodo.org", "europepmc.org",
    "pmc.ncbi.nlm.nih.gov", "pmc-oa-opendata.s3.amazonaws.com", "hal.science",
    "archives-ouvertes.fr", "osf.io", "figshare.com", "oapen.org", "doabooks.org",
    "osti.gov", "openresearch-repository.anu.edu.au", "escholarship.org", "dash.harvard.edu",
    "ora.ox.ac.uk", "repository.cam.ac.uk", "dspace.mit.edu", "openaccess.city.ac.uk",
}
LEAD_KEYS = {"doi", "slug", "url", "url_kind", "source_kind", "version_hint", "source_doi", "note"}
URL_KINDS = {"pdf_direct", "landing", "xml", "browser_only"}
UNSAFE_PATH = re.compile(r"/+(?:cdn-cgi/challenge-platform|anubis-challenge|captcha)(?:/|$)", re.I)


def host_in(host, domains):
    host = (host or "").lower().rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def safe_public_url(url):
    """Check syntax and literals. Transport resolves and pins each actual hop."""
    if (not isinstance(url, str) or not url or len(url) > 2048
            or any(ord(ch) <= 32 or ord(ch) == 127 or ch in "\\<>\"`" for ch in url)):
        return False
    canonical = canonical_url(url)
    if not canonical:
        return False
    parts = urlsplit(canonical)
    host = parts.hostname or ""
    if "%" in host or scholar_host(host) or UNSAFE_PATH.search(parts.path):
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return (len(host) <= 253 and "." in host and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in host.split(".")) and not host_in(host, {"localhost", "local", "internal", "home.arpa"}))
    return public_ip_address(host)


def load_leads(path, forbidden_url, *, max_entries=500):
    with path.open("rb") as stream:
        raw = stream.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise Denied()
    payload = public_json(raw)
    if (not isinstance(payload, dict) or set(payload) != {"schema_version", "privacy", "leads"}
            or payload.get("schema_version") != "lj-retrieval-leads/v1"
            or payload.get("privacy") not in PUBLIC):
        raise Denied()
    rows = payload["leads"]
    if not isinstance(rows, list) or len(rows) > max_entries:
        raise Denied()
    result = []
    for row in rows:
        if (not isinstance(row, dict) or set(row) - LEAD_KEYS or not (row.get("doi") or row.get("slug"))
                or any(not isinstance(v, str) or len(v) > (2048 if k == "url" else 512)
                       or any(ord(ch) < 32 or ord(ch) == 127 for ch in v) for k, v in row.items())):
            raise Denied()
        url = row.get("url", "")
        try:
            row = {**row, **{field: strict_doi(row[field]) for field in ("doi", "source_doi") if field in row}}
        except ValueError:
            raise Denied() from None
        if not safe_public_url(url) or row.get("url_kind", "landing") not in URL_KINDS:
            raise Denied()
        host = urlsplit(url).hostname
        if host_in(host, BROWSER_ONLY):
            result.append({**row, "url": redact_url(url), "url_kind": "browser_only"})
        elif forbidden_url(url) or host_in(host, ARCHIVE_HOSTS):
            raise Denied()
        else:
            result.append(dict(row))
    return result


def build_handoff(doi, *, publisher_landing="", waf_urls=(), browser_leads=(), wayback_leads=(), isbn=""):
    keys = {"ctx_ver": "Z39.88-2004"}
    if doi:
        keys["rft_id"] = "info:doi/" + doi
    elif isbn:
        keys["rft.isbn"] = isbn
    return {
        "doi_url": f"https://doi.org/{quote(doi, safe='/')}" if doi else "",
        "publisher_landing_url": redact_url(publisher_landing) if safe_public_url(publisher_landing) else "",
        "waf_urls": list(dict.fromkeys(redact_url(url) for url in waf_urls if safe_public_url(url))),
        "browser_only_leads": [{**{key: lead[key] for key in ("source_kind", "source_doi", "version_hint") if key in lead},
                                "url": redact_url(lead["url"])} for lead in browser_leads],
        "wayback_leads": list(wayback_leads),
        "openurl_query": urlencode(keys) if len(keys) > 1 else "",
    }
