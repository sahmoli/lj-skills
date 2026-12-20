"""Pure outcome and route policy, with an injectable openRxiv lookup."""
import datetime as dt
import math
import os
import re
import shutil
from dataclasses import dataclass
from urllib.parse import quote, urlsplit


LINEAGES = {
    "api.openalex.org": "openalex_unpaywall",
    "api.unpaywall.org": "openalex_unpaywall",
    "api.crossref.org": "crossref",
    "www.ebi.ac.uk": "europe_pmc",
}
HEALTHY = {"hit", "valid_empty"}
UNAVAILABLE = {"failed", "deferred", "blocked", "invalid_response", "quota_exhausted"}


def classify_item_outcome(observations=(), *, acquisition_state="unresolved",
                          publisher_denial="", transient_candidate=False,
                          has_identifier=True, retry_at=None):
    covered, core, degraded = set(), set(), set()
    auxiliary_failed = False
    for source, outcome, status in observations:
        lineage = LINEAGES.get(source)
        if lineage and outcome in HEALTHY | UNAVAILABLE:
            core.add(lineage)
            if outcome in HEALTHY:
                covered.add(lineage)
        if outcome in UNAVAILABLE:
            degraded.add(f"{source}:{status or outcome}")
            auxiliary_failed |= lineage is None

    if core and not covered:
        coverage = "insufficient"
    elif core != covered or auxiliary_failed:
        coverage = "partial"
    elif len(covered) == 1:
        coverage = "adequate"
    else:
        coverage = "complete"

    if acquisition_state in {"verified_main", "fetched_jats", "fetched_tei"}:
        access, legacy, wanted, pending = "open_verified", acquisition_state, False, False
    elif publisher_denial in {"paywall-html", "waf-html"}:
        access, legacy = (("publisher_paywall", "paywalled_institutional")
                          if publisher_denial == "paywall-html" else ("waf_blocked", "waf_blocked"))
        wanted, pending = True, transient_candidate
    else:
        pending = transient_candidate or coverage in {"insufficient", "partial"}
        wanted = not pending or acquisition_state != "unresolved"
        access = "unknown" if pending else "no_oa_found" if has_identifier else "no_identifier"
        legacy = acquisition_state if acquisition_state != "unresolved" else {
            "no_oa_found": "no_oa", "no_identifier": "no_doi", "unknown": "timeout_retryable",
        }[access]
        if legacy == "timeout_retryable" and any(s.endswith(":429") for s in degraded):
            legacy = "rate_limited"
    return dict(acquisition_state=acquisition_state, access_state=access, discovery_coverage=coverage,
                wanted=wanted, retry_pending=pending, degraded_sources=sorted(degraded),
                next_retry_at=retry_at if pending else None, legacy_state=legacy)


def retryable_attempt(status, outcome=""):
    if status in {401, 403, 404, 410, 451} or outcome in {
        "waf-html", "paywall-html", "rejected", "nx-domain", "forbidden-redirect", "quota-exhausted"
    }:
        return False
    return status in {408, 425, 429, 500, 502, 503, 504} or (
        not status and outcome in {"timeout", "network"})


def next_retry_iso(delay):
    now = dt.datetime.now(dt.timezone.utc)
    last = dt.datetime.max.replace(tzinfo=dt.timezone.utc)
    remaining = (last - now).total_seconds()
    return (now + dt.timedelta(seconds=delay) if math.isfinite(delay) and delay < remaining else last).isoformat()


def circuit_key(url, service_class):
    parts = urlsplit(url)
    port = parts.port
    default = 443 if parts.scheme == "https" else 80
    host = parts.hostname or ""
    host = f"[{host}]" if ":" in host else host
    origin = f"{parts.scheme}://{host}"
    return (f"{origin}:{port}" if port and port != default else origin, service_class)


@dataclass(frozen=True)
class OpenRxivRoute:
    url: str
    server: str
    version: str = "submittedVersion"
    jav_version: str = "AO"


def openrxiv_excluded(doi, metadata):
    return (metadata.get("type") == "journal-article" or bool(re.match(
        r"10\.1101/(?:sqb|gad|gr|lm|rna|cshperspect|pdb|mcs|cshprotocols)", doi, re.I)))


def resolve_openrxiv_route(doi, metadata=None, lookup=None):
    metadata = metadata or {}
    doi = doi.strip().lower()
    if openrxiv_excluded(doi, metadata):
        return None
    if not re.fullmatch(r"10\.(?:1101/(?:20\d{2}\.\d{2}\.\d{2}\.\d+|\d{5,8})(?:v\d+)?|64898/[a-z0-9./_-]+)", doi):
        return None
    landing = urlsplit(metadata.get("landing_url") or "")
    for server in ("biorxiv", "medrxiv"):
        if landing.hostname in {f"www.{server}.org", f"{server}.org"}:
            return OpenRxivRoute(f"https://www.{server}.org/content/{doi}.full.pdf", server)
    for field in ("institution", "source"):
        value = str(metadata.get(field) or "").strip().lower()
        if value in {"biorxiv", "medrxiv"}:
            return OpenRxivRoute(f"https://www.{value}.org/content/{doi}.full.pdf", value)
    if lookup is not None:
        bare_doi = re.sub(r"v\d+$", "", doi)
        for server in ("biorxiv", "medrxiv"):
            result = lookup(f"https://api.biorxiv.org/details/{server}/{quote(bare_doi, safe='/')}")
            rows = result.get("collection") if isinstance(result, dict) else None
            if isinstance(rows, list) and any(isinstance(row, dict)
                    and str(row.get("doi", "")).lower() == bare_doi
                    and str(row.get("server") or server).lower() == server for row in rows):
                return OpenRxivRoute(f"https://www.{server}.org/content/{doi}.full.pdf", server)
    return None


@dataclass(frozen=True)
class HunterResult:
    status: str
    urls: tuple[str, ...] = ()
    error: str = ""


def inspect_capabilities(email, hunter, wayback_mode, *, resolve_opencode=None):
    def keyed(*names):
        return "configured" if any(os.environ.get(name, "").strip() for name in names) else "missing_key"

    return {
        "openalex_api": keyed("OPENALEX_API_KEY"),
        "unpaywall": "configured" if email else "missing_key",
        "semantic_scholar": keyed("SEMANTIC_SCHOLAR_API_KEY", "S2_API_KEY"),
        "ncbi_idconv": "configured",
        "elsevier_tdm": keyed("ELSEVIER_API_KEY"),
        "springer_tdm": keyed("SPRINGER_API_KEY", "SPRINGER_OA_API_KEY"),
        "wiley_tdm": keyed("WILEY_TDM_TOKEN"),
        "deepseek_hunter": keyed("DEEPSEEK_API_KEY") if hunter.startswith("deepseek") else "disabled",
        "opencode_hunter": ("configured" if (resolve_opencode or (lambda: shutil.which("opencode")))() else "unavailable")
        if hunter == "opencode" else "disabled",
        "wayback_cdx": "disabled" if wayback_mode == "off" else "configured",
    }
