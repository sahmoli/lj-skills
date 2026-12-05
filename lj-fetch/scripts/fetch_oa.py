#!/usr/bin/env python3
"""Legal Open-Access & repository full-text fetcher, dual-axis verifier & provenance ledger (`lj-fetch` v3.0).

Repository-first legal cascade (zero anti-bot bypass, zero Sci-Hub):
  0. Revalidate cached local PDF via `verify_pdf.py` (never blindly trust file size).
  1. Explicit legal URL & arXiv direct (`arxiv.org/pdf/{id}.pdf`).
  2. PLOS CC-BY printable PDF & Europe PMC OA (PDF + JATS XML `<!-- jats-sec:... -->` fallback).
  3. OpenAIRE Graph v3 (OPEN institutional repository copies prioritized over WAF publisher hosts).
  4. Unpaywall (`$UNPAYWALL_EMAIL`; `publishedVersion > acceptedVersion > submittedVersion`).
  5. OpenAlex (`best_oa_location`, `locations`, `is_retracted` flag).
  6. HAL Open Archive (`api.archives-ouvertes.fr`), Fatcat (Wayback/IA), DOAB Monographs, Internet Archive.
  7. Optional Wiley TDM API (`$WILEY_TDM_TOKEN`), Semantic Scholar `openAccessPdf`, Crossref TDM/OA links.
  8. Isolated `curl.exe`/`curl` HTTP/2 + ephemeral cookie-jar + Referer + FAIR Signposting `Link` header +
     DSpace 7 `/server/api/core/bitstreams/<uuid>/content` extraction (fixes repository HTTP 403s).
  9. Optional single-item (`batch_size=1`, `90s` timeout, privacy-gated) DeepSeek repository URL hunter
     (`--hunter deepseek`), whose candidate URLs still pass `try_download_pdf` + `verify_pdf.py`.

Dual-axis `verify_pdf.py`:
  - `verified` (`main` | `main_with_bound_si`) -> saved as `{slug}.pdf` + logged to `_provenance.jsonl`.
  - `verified-si` (`supplement`) -> saved separately as `{slug}-si-1.pdf` (NEVER overwrites main paper!).
  - `needs-review` -> `_needs_review/` (or auto-OCR if low-text scan).
  - `rejected` -> `_rejected/`.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import html as htmlmod
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SCRIPT_DIR), str(SHARED_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from corpus_schema import sha256_file
from pdf_facts import PdfFacts, scan_stream
from transport import retry_after, transport
from corpus_schema import (  # noqa: E402
    FetchStateStore,
    append_provenance,
    atomic_check_off_wanted,
    clean_doi,
    extract_arxiv_id,
    parse_wanted_note,
    sha256_bytes,
    slugify_paper,
)
from cpu_guard import apply_cpu_guard  # noqa: E402
from deepseek_tools import (  # noqa: E402
    DEEPSEEK_DEFAULT_MODEL,
    build_paper_search_query,
    deepseek_fetch,
    deepseek_search,
    deepseek_web_chat,
    extract_pdf_links_from_markdown,
    has_deepseek_api_key,
    is_candidate_repo_landing,
)
from verify_pdf import (  # noqa: E402
    extract_author_surname,
    extract_year,
    normalize_text,
    title_tokens,
    validate as validate_pdf,
)

TIMEOUT = 25
MAX_PDF_BYTES = 80 * 1024 * 1024
BROWSER_LIKE_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
FORBIDDEN_DOMAINS = (
    "sci-hub",
    "libgen",
    "annas-archive",
    "z-lib",
    "zlibrary",
    "scribd.com",
    "researchgate.net",
)
VERSION_RANK = {
    "publishedversion": 0,
    "published": 0,
    "acceptedversion": 1,
    "accepted": 1,
    "submittedversion": 2,
    "submitted": 2,
    "": 3,
}


def default_papers_dir() -> str:
    env_dir = os.environ.get("LJ_PAPERS_DIR", "").strip()
    if env_dir:
        return env_dir
    hub_root = os.environ.get("LJ_HUB_ROOT", "").strip()
    if hub_root:
        cand = Path(hub_root).expanduser() / "10_raw" / "papers"
        if cand.is_dir():
            return str(cand)
    return str(Path.cwd() / "papers")


def default_inbox_dir() -> str:
    env_dir = os.environ.get("LJ_INBOX_DIR", "").strip()
    if env_dir:
        return env_dir
    papers = Path(default_papers_dir())
    if papers.name in ("papers", "books") and papers.parent.name == "10_raw":
        cand = papers.parent.parent / "00_inbox"
        if cand.is_dir():
            return str(cand)
    return str(Path.cwd())


def build_api_ua(email: str = "") -> str:
    return f"lj-fetch-oa/3.0 (mailto:{email})" if email else "lj-fetch-oa/3.0"


def _is_non_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
        return bool(ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified)
    except ValueError:
        return True


def is_unsafe_or_forbidden_url(url: str, resolve_dns: bool = False) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme.lower() not in ("http", "https"):
            return True
        host = (parsed.hostname or "").lower()
        if not host:
            return True
        low = url.lower()
        if any(bad in host or bad in low for bad in FORBIDDEN_DOMAINS):
            return True
        if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local") or host.endswith(".internal"):
            return True
        try:
            ipaddress.ip_address(host)
            if _is_non_public_ip(host):
                return True
        except ValueError:
            if resolve_dns:
                try:
                    infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme.lower() == "https" else 80), type=socket.SOCK_STREAM)
                    if not infos:
                        return True
                    for info in infos:
                        sockaddr = info[4]
                        if sockaddr and _is_non_public_ip(str(sockaddr[0])):
                            return True
                except OSError:
                    return True
        return False
    except Exception:
        return True


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        full = urllib.parse.urljoin(req.full_url, newurl)
        if is_unsafe_or_forbidden_url(full, resolve_dns=True):
            raise urllib.error.URLError(f"blocked unsafe or forbidden redirect: {full}")
        new_req = super().redirect_request(req, fp, code, msg, headers, full)
        if new_req is not None:
            orig_host = (urllib.parse.urlparse(req.full_url).hostname or "").lower()
            next_host = (urllib.parse.urlparse(full).hostname or "").lower()
            if orig_host != next_host:
                for hdr in list(new_req.headers.keys()):
                    if "token" in hdr.lower() or "authorization" in hdr.lower():
                        new_req.headers.pop(hdr, None)
        return new_req


def _resolve_curl_bin() -> str | None:
    if os.name == "nt":
        sys_curl = (Path(os.environ["SystemRoot"]) / "System32" / "curl.exe" if "SystemRoot" in os.environ else Path("/usr/bin/curl"))
        if sys_curl.is_file():
            return str(sys_curl)
    return shutil.which("curl.exe") or shutil.which("curl")


CURL_BIN = _resolve_curl_bin()


def http_get_json(url: str, timeout: int = TIMEOUT, email: str = "") -> tuple[int, Any | None, str | None]:
    status, raw, error = transport().get(
        url, timeout=timeout, headers={"User-Agent": build_api_ua(email), "Accept": "application/json"})
    if raw is None:
        return status, None, error
    try:
        return status, json.loads(raw), None
    except (ValueError, UnicodeError):
        return status, None, "invalid_response"


_probe_pool = concurrent.futures.ThreadPoolExecutor(16, thread_name_prefix="oa-probe")


def start_probe(url, **kwargs):
    return url, _probe_pool.submit(http_get_json, url, **kwargs)


def finish_probe(pending):
    url, future = pending
    return classify_probe(url, future.result())


_probe_state = threading.local()


def valid_registry_shape(host, payload):
    """Check only paths consumed by this adapter. Other registry fields are opaque."""
    paths = {
        "api.openaire.eu": ("results[].instances[]", "results[].authors[]", "results[].instances[].accessRight"),
        "api.crossref.org": ("message", "message.author[]", "message.link[]", "message.resource", "message.issued"),
        "api.openalex.org": ("locations[]", "best_oa_location", "authorships[]", "open_access",
                             "results[].authorships[]", "results[].locations[]"),
        "api.semanticscholar.org": ("data[]", "data[].authors[]", "openAccessPdf", "externalIds"),
        "api.unpaywall.org": ("oa_locations[]", "best_oa_location"),
        "api.fatcat.wiki": ("files[]", "files[].urls[]"),
    }
    def matches(node, segments):
        if not segments or node is None:
            return True
        if not isinstance(node, dict):
            return False
        key, *tail = segments
        child = node.get(key.removesuffix("[]"))
        if child is None:
            return True
        if key.endswith("[]"):
            return isinstance(child, list) and all(isinstance(x, dict) and matches(x, tail) for x in child)
        return isinstance(child, dict) and matches(child, tail)

    return all(matches(payload, path.split(".")) for path in paths.get(host, ()))


def probe_json(url: str, timeout: int = TIMEOUT, email: str = ""):
    return classify_probe(url, http_get_json(url, timeout=timeout, email=email))


def classify_probe(url, response):
    status, payload, error = response
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if status in {401, 403, 451}:
        outcome = "blocked"
    elif status == 0 or status in {408, 425, 429} or status >= 500:
        outcome = "deferred"
    elif status in {404, 410}:
        endpoint_lookup = (host in {"api.crossref.org", "api.unpaywall.org", "api.fatcat.wiki"}
                           or (host == "api.openalex.org" and parts.path.startswith("/works/"))
                           or (host == "api.semanticscholar.org" and not parts.path.endswith("/search")))
        outcome = "valid_empty" if endpoint_lookup else "invalid_response"
    elif status != 200:
        outcome = "invalid_response"
    else:
        schema = {
            "www.ebi.ac.uk": ("resultList", "result"),
            "api.openaire.eu": ("results",),
            "api.archives-ouvertes.fr": ("response", "docs"),
            "api.semanticscholar.org": ("data",) if parts.path.endswith("/search") else ("paperId",),
            "api.openalex.org": ("results",) if parts.path == "/works" else ("id",),
            "api.crossref.org": ("message",),
            "api.unpaywall.org": ("doi",),
            "api.fatcat.wiki": ("files",),
            "archive.org": ("response", "docs") if "advancedsearch" in parts.path else ("files",),
        }
        value = payload
        for key in schema.get(host, ()):
            value = value.get(key) if isinstance(value, dict) else None
        leaf = schema.get(host, ("results",))[-1]
        expected = str if leaf in {"paperId", "id", "doi"} else (dict if leaf == "message" else list)
        valid = (isinstance(value, expected) and valid_registry_shape(host, payload)
                 and (not isinstance(value, list) or all(isinstance(r, dict) for r in value))
                 and (not isinstance(value, str) or bool(value.strip()))
                 and (leaf != "message" or bool(value)))
        if not valid:
            outcome = "invalid_response"
        else:
            outcome = "hit" if value else "valid_empty"
    if hasattr(_probe_state, "observations"):
        _probe_state.observations.append((host, outcome, status))
    if outcome in {"invalid_response", "deferred", "blocked"}:
        return status, None, outcome
    return status, payload, error


def _parse_retry_after(raw_headers):
    for line in reversed((raw_headers or "").splitlines()):
        key, _, value = line.partition(":")
        if key.lower() == "retry-after":
            return retry_after(value.strip())
    return 0.


def classify_html(html_text: str, status_code: int = 200, raw_headers: str = "") -> str:
    low = (html_text or "")[:16000].lower()
    hdr_low = (raw_headers or "").lower()
    if status_code == 429:
        return "rate-limited"
    # Anubis proof-of-work JS challenge (HAL / DUMAS / CNRS etc., often HTTP 200)
    if any(
        k in low or k in hdr_low
        for k in (
            "anubis",
            "making sure you're not a bot",
            "making sure you&#39;re not a bot",
            "making sure you&rsquo;re not a bot",
            "x-anubis",
            "anubis_challenge",
        )
    ):
        return "waf-html"
    if status_code in (403, 503) and any(
        k in low for k in ("cloudflare", "just a moment", "cf-mitigated", "challenge-platform", "attention required")
    ):
        return "waf-html"
    if any(k in low for k in ("cf-mitigated", "just a moment", "challenge-platform", "enable javascript and cookies", "attention required")):
        return "waf-html"
    if any(k in low for k in ("institutional login", "sign in to access", "purchase pdf", "subscribe to read", "buy this article", "access through your institution", "get access")):
        return "paywall-html"
    if status_code in (401, 402):
        return "paywall-html"
    if status_code == 403:
        return "waf-html"
    return "landing-html"


def extract_signposting_links(raw_headers: str, base_url: str) -> list[str]:
    """Parse FAIR Signposting `Link: <url>; rel="item"; type="application/pdf"` HTTP headers."""
    out: list[str] = []
    for line in (raw_headers or "").splitlines():
        if not line.lower().startswith("link:"):
            continue
        body = line.split(":", 1)[1]
        for part in body.split(","):
            if "application/pdf" in part.lower() or 'rel="item"' in part.lower():
                m = re.search(r"<([^>]+)>", part)
                if m:
                    full = urllib.parse.urljoin(base_url, m.group(1).strip())
                    if not is_unsafe_or_forbidden_url(full) and full not in out:
                        out.append(full)
    return out


def extract_pdf_links_from_html(html_text: str, base_url: str) -> list[str]:
    """Extract candidate legal PDF URLs (citation_pdf_url, DSpace 7 bitstreams, PDF anchors), 1 hop."""
    found: list[str] = []
    seen: set[str] = set()

    def push(raw_u: str) -> None:
        u = htmlmod.unescape(raw_u.strip())
        if not u or u.startswith(("javascript:", "mailto:", "#")):
            return
        full = urllib.parse.urljoin(base_url, u)
        if is_unsafe_or_forbidden_url(full):
            return
        if re.search(r"\.(?:jpe?g|png|gif|svg|css|js|ico|woff2?)(?:\?|$)", full, re.I):
            return
        if re.search(r"media[-_]?kit|rate[-_]?card|advertis", full, re.I):
            return
        key = full.split("#")[0]
        if key not in seen and key != base_url.split("#")[0]:
            seen.add(key)
            found.append(full)

    for m in re.finditer(
        r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']([^"\']+)["\']|<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']citation_pdf_url["\']',
        html_text,
        re.IGNORECASE,
    ):
        push(m.group(1) or m.group(2))

    # DSpace 7 JSON/REST bitstream UUID links embedded in Angular SSR state
    for m_ds7 in re.finditer(r"(/server/api/core/bitstreams/[0-9a-fA-F-]{36}/content)", html_text):
        push(m_ds7.group(1))

    for m in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html_text, re.IGNORECASE | re.DOTALL):
        href, text = m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))
        if re.search(r"\.pdf(?:\?|$)|/bitstream/|/bitstreams/|/download/|/pdf/|pdfdirect|blobtype=pdf|type=printable", href, re.I) or re.search(r"\bpdf\b|full\s*text\s*pdf|download\s*pdf", text, re.I):
            push(href)

    return found[:6]


def _read_download(source):
    prefix = source.read(5)
    destination = getattr(_probe_state, "pdf_destination", None)
    if destination and prefix == b"%PDF-":
        with destination.open("wb") as sink:
            return scan_stream(source, sink, MAX_PDF_BYTES, initial=prefix)
    if prefix != b"%PDF-":
        return prefix + source.read(250000)
    body = prefix + source.read(MAX_PDF_BYTES - len(prefix) + 1)
    if len(body) > MAX_PDF_BYTES:
        raise ValueError("PDF exceeds size limit")
    return body


def _curl_download(
    url: str,
    timeout: int = 40,
    referer: str = "",
    extra_headers: dict[str, str] | None = None,
    redirects_left: int = 5,
) -> tuple[bytes | None, int, str, str, str]:
    """Download using curl with in-memory cookies and bounded file size."""
    if not CURL_BIN or is_unsafe_or_forbidden_url(url, resolve_dns=True):
        return None, 0, "", "", "curl-unavailable-or-blocked"
    tmp_dir = Path(tempfile.mkdtemp(prefix="ljfetch_curl_"))
    out_file = tmp_dir / "body.bin"

    try:
        # Never follow cross-origin redirects when sensitive custom API headers (e.g. TDM token) are attached
        base_cmd = [
            CURL_BIN,
            "-q",
            "-sS",
            "--proto", "=http,https",
            "--proto-redir", "=http,https",
            "--max-time", str(timeout),
            "--cookie", "",
            "--max-filesize", str(MAX_PDF_BYTES),
            "-A", BROWSER_LIKE_UA,
            "-H", "Accept: application/pdf,application/xhtml+xml,text/html;q=0.9,*/*;q=0.8",
            "-H", "Accept-Language: en-US,en;q=0.9",
            "-D", "-",
            "-o", str(out_file),
            "-w", "%{http_code}\n%{content_type}\n%{url_effective}",
        ]
        if referer and not is_unsafe_or_forbidden_url(referer):
            base_cmd.extend(["-e", referer])
        for hk, hv in (extra_headers or {}).items():
            base_cmd.extend(["-H", f"{hk}: {hv}"])

        # Try HTTP/2 first; fallback without --http2 if local curl lacks nghttp2
        proc = subprocess.run(base_cmd[:2] + ["--http2"] + base_cmd[2:] + [url], capture_output=True, text=True, timeout=timeout + 8, check=False)
        if proc.returncode == 2:  # unsupported option
            proc = subprocess.run(base_cmd + [url], capture_output=True, text=True, timeout=timeout + 8, check=False)

        output_lines = (proc.stdout or "").splitlines()
        meta_lines = output_lines[-3:]
        status_code = int(meta_lines[0]) if meta_lines and meta_lines[0].isdigit() else 0
        ctype = meta_lines[1].lower() if len(meta_lines) > 1 else ""
        eff_url = meta_lines[2].strip() if len(meta_lines) > 2 else url
        if eff_url and is_unsafe_or_forbidden_url(eff_url, resolve_dns=True):
            return None, 0, "", "", "forbidden-redirect"
        raw_hdrs = "\n".join(output_lines[:-3])
        if status_code in {301, 302, 303, 307, 308}:
            location = next((line.partition(":")[2].strip() for line in reversed(output_lines[:-3])
                             if line.lower().startswith("location:")), "")
            next_url = urllib.parse.urljoin(url, location)
            if (not location or not redirects_left or extra_headers
                    or is_unsafe_or_forbidden_url(next_url, resolve_dns=True)):
                return None, status_code, ctype, "", "forbidden-redirect"
            return _curl_download(next_url, timeout, referer=url, redirects_left=redirects_left-1)
        if proc.returncode == 28:
            return None, status_code, ctype, raw_hdrs, "timeout"
        if proc.returncode == 63:
            return None, status_code, ctype, raw_hdrs, "size-limit"
        if proc.returncode:
            return None, status_code, ctype, raw_hdrs, "network"
        try:
            with out_file.open("rb") as source:
                data = _read_download(source)
        except ValueError:
            return None, status_code, ctype, raw_hdrs, "size-limit"
        return data, status_code, ctype, raw_hdrs, (eff_url or url)
    except subprocess.TimeoutExpired:
        return None, 0, "", "", "timeout"
    except Exception as exc:
        return None, 0, "", "", f"curl-err:{exc}"
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def try_download_pdf(
    url: str,
    timeout: int = 40,
    referer: str = "",
    extra_headers: dict[str, str] | None = None,
    retry_429: bool = True,
) -> tuple[bytes | None, str, str, list[str]]:
    """Fetch URL via curl HTTP/2 (with urllib fallback). Returns (pdf_bytes, fclass, detail, scraped_links)."""
    if is_unsafe_or_forbidden_url(url, resolve_dns=True):
        return None, "rejected", "forbidden-or-unsafe-url", []

    if CURL_BIN:
        data, status, ctype, raw_hdrs, eff_or_err = _curl_download(url, timeout=timeout, referer=referer, extra_headers=extra_headers)
        if status == 429 and retry_429:
            wait = _parse_retry_after(raw_hdrs) or 2.0
            if wait > timeout:
                return None, "rate-limited", f"retry-after={wait:.0f}s", []
            time.sleep(wait)
            data, status, ctype, raw_hdrs, eff_or_err = _curl_download(url, timeout=timeout, referer=referer, extra_headers=extra_headers)
        if eff_or_err == "size-limit":
            return None, "rejected", "PDF exceeds size limit", []
        if eff_or_err == "network":
            return None, "network", "incomplete transfer", []
        if eff_or_err == "timeout":
            return None, "timeout", "timeout (curl)", []
        if eff_or_err == "forbidden-redirect":
            return None, "rejected", "forbidden-redirect", []
        if status >= 500 or status == 408:
            return None, "network", f"transient HTTP {status}", []
        if status == 429:
            return None, "rate-limited", "HTTP 429", []
        if isinstance(data, PdfFacts):
            if data.size < 20_000:
                return None, "truncated-no-eof", "too-small", []
            return data, "ok", f"ok ({data.size} bytes)", []
        if data is not None and len(data) > 0:
            if data[:5] == b"%PDF-":
                if len(data) < 20_000:
                    return None, "truncated-no-eof", f"too-small ({len(data)} bytes)", []
                return data, "ok", f"ok ({len(data)} bytes, {ctype or 'pdf'})", []
            html_text = data[:250_000].decode("utf-8", errors="replace")
            fclass = classify_html(html_text, status or 200, raw_hdrs)
            scraped = extract_signposting_links(raw_hdrs, eff_or_err)
            if fclass == "landing-html":
                for su in extract_pdf_links_from_html(html_text, eff_or_err):
                    if su not in scraped:
                        scraped.append(su)
            return None, fclass, f"{fclass} (http={status}, ctype={ctype}, bytes={len(data)})", scraped[:6]
        if status == 429:
            return None, "rate-limited", "rate-limited (http=429)", []

    # Fallback to Python urllib when curl binary is unavailable
    headers = {
        "User-Agent": BROWSER_LIKE_UA,
        "Accept": "application/pdf,application/xhtml+xml,text/html;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if referer and not is_unsafe_or_forbidden_url(referer):
        headers["Referer"] = referer
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    try:
        with opener.open(req, timeout=timeout) as resp:
            final_url = resp.geturl() or url
            if is_unsafe_or_forbidden_url(final_url, resolve_dns=True):
                return None, "rejected", "forbidden-redirect", []
            ctype = (resp.headers.get("Content-Type") or "").lower()
            data = _read_download(resp)
            if isinstance(data, PdfFacts):
                if data.size < 20_000:
                    return None, "truncated-no-eof", "too-small", []
                return data, "ok", f"ok ({data.size} bytes)", []
            if data[:5] == b"%PDF-":
                if len(data) < 20_000:
                    return None, "truncated-no-eof", f"too-small ({len(data)} bytes)", []
                return data, "ok", f"ok ({len(data)} bytes, {ctype})", []
            html_text = data[:180_000].decode("utf-8", errors="replace")
            raw_h = str(resp.headers)
            fclass = classify_html(html_text, resp.status, raw_h)
            scraped = extract_signposting_links(raw_h, final_url)
            if fclass == "landing-html":
                scraped.extend(u for u in extract_pdf_links_from_html(html_text, final_url) if u not in scraped)
            return None, fclass, f"{fclass} (http={resp.status}, ctype={ctype}, bytes={len(data)})", scraped[:6]
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read(16_000).decode("utf-8", errors="replace")
        except Exception:
            pass
        raw_h = str(getattr(e, "headers", "") or "")
        if e.code == 429 and retry_429:
            wait = _parse_retry_after(raw_h) or 2.0
            if wait > timeout:
                return None, "rate-limited", f"retry-after={wait:.0f}s", []
            time.sleep(wait)
            return try_download_pdf(url, timeout=timeout, referer=referer, extra_headers=extra_headers, retry_429=False)
        if e.code >= 500 or e.code == 408:
            return None, "network", f"transient HTTP {e.code}", []
        fclass = classify_html(body, e.code, raw_h)
        return None, fclass, f"{fclass} (HTTP {e.code})", []
    except ValueError:
        return None, "rejected", "size-limit or invalid response", []
    except (TimeoutError, socket.timeout) as e:
        return None, "timeout", f"timeout ({e})", []
    except Exception as e:
        return None, "network", f"network ({e})", []


def fetch_jats_xml_markdown(pmcid: str, meta: dict[str, Any], out_dir: Path, slug: str, email: str = "") -> dict[str, Any] | None:
    """Fetch official Europe PMC JATS fullTextXML and render section-anchored Markdown (NEVER fabricates PDF pages)."""
    url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{urllib.parse.quote(pmcid, safe='')}/fullTextXML"
    req = urllib.request.Request(url, headers={"User-Agent": build_api_ua(email), "Accept": "application/xml,text/xml"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            xml_bytes = resp.read(25 * 1024 * 1024)
    except Exception:
        return None
    if not xml_bytes or b"<article" not in xml_bytes[:4000]:
        return None
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return None

    def txt_of(el: ET.Element | None) -> str:
        return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""

    sections: list[tuple[str, str, str]] = []
    abstract_el = root.find(".//abstract")
    if abstract_el is not None and txt_of(abstract_el):
        sections.append(("sec:abstract", "Abstract", txt_of(abstract_el)))

    body_el = root.find(".//body")
    sec_idx = 0
    if body_el is not None:
        for sec in body_el.findall("./sec"):
            sec_idx += 1
            heading = txt_of(sec.find("title")) or f"Section {sec_idx}"
            sec_id = re.sub(r"[^a-z0-9_-]+", "-", heading.lower()).strip("-")[:32] or f"s{sec_idx}"
            paras = [txt_of(p) for p in sec.findall(".//p") if txt_of(p)]
            for tw in sec.findall(".//table-wrap"):
                cap = txt_of(tw.find("caption"))
                if cap:
                    paras.append(f"**Table**: {cap}")
            for fig in sec.findall(".//fig"):
                cap = txt_of(fig.find("caption"))
                if cap:
                    paras.append(f"**Figure**: {cap}")
            if paras:
                sections.append((f"sec:{sec_idx}-{sec_id}", heading, "\n\n".join(paras)))

    if not sections:
        return None

    xml_sha = sha256_bytes(xml_bytes)
    xml_path = out_dir / f"{slug}.jats.xml"
    md_path = out_dir / f"{slug}.md"
    xml_path.write_bytes(xml_bytes)

    def yq(v: str) -> str:
        return '"' + (v or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'

    today = dt.date.today().isoformat()
    title = meta.get("title") or slug
    authors_year = meta.get("authors_year") or ""
    venue = meta.get("venue") or ""
    doi = meta.get("doi") or ""

    lines = [
        "---",
        f"slug: {slug}",
        f"title: {yq(title)}",
        f"authors_year: {yq(authors_year)}",
        f"venue: {yq(venue)}",
        f"doi: {yq(doi)}",
        f"pmcid: {yq(pmcid)}",
        "source_format: jats_xml",
        "read_status: ready",
        "provenance: source",
        "privacy: private",
        f"xml_sha256: {yq(xml_sha)}",
        'converter: "europepmc-jats-xml"',
        f"updated: {today}",
        "---",
        "",
        f"# {authors_year + ' · ' if authors_year else ''}{title}",
        "",
        f"> - 原版来源：Europe PMC JATS XML（`{pmcid}`，`DOI: {doi or '无'}`，`SHA-256: {xml_sha[:12]}`）",
        "> - **锚点提醒**：本文档来自官方 JATS XML，使用 `<!-- jats-sec:... -->` 语义节锚点（**无物理 PDF 页码**）；如需物理页码或排版图表复核，请同时获取 PDF。",
        "",
        "---",
        "",
    ]
    for anchor_id, heading, body_md in sections:
        lines.append(f"## {heading}")
        lines.append(f"<!-- jats-{anchor_id} -->")
        lines.append("")
        lines.append(body_md)
        lines.append("")

    md_path.write_text("\n".join(lines), encoding="utf-8")
    return {
        "slug": slug,
        "pmcid": pmcid,
        "xml_path": str(xml_path),
        "md_path": str(md_path),
        "xml_sha256": xml_sha,
        "bytes": len(xml_bytes),
        "sections": len(sections),
        "source_url": url,
    }


def probe_fatcat_doab_ia(doi: str = "", title: str = "", author: str = "") -> list[tuple[str, str]]:
    """Deterministic Fatcat (Wayback/IA), DOAB open monographs, and public-domain IA texts."""
    found: list[tuple[str, str]] = []
    if doi:
        st, data, _ = probe_json(f"https://api.fatcat.wiki/v0/release/lookup?doi={urllib.parse.quote(doi, safe='')}&expand=files", timeout=15)
        if st == 200 and isinstance(data, dict):
            for fobj in data.get("files") or []:
                for u in fobj.get("urls") or []:
                    u_str = (u.get("url") or "").strip()
                    if u_str and not is_unsafe_or_forbidden_url(u_str):
                        found.append((u_str, "fatcat-wayback"))
    if title:
        q = urllib.parse.quote(f'"{title}"', safe="")
        st, data, _ = probe_json(f"https://directory.doabooks.org/rest/search?query={q}&expand=bitstreams&limit=3", timeout=15)
        if st == 200 and isinstance(data, list):
            for item in data:
                for bs in item.get("bitstreams") or []:
                    ret = bs.get("retrieveLink") or ""
                    if ret and "pdf" in str(bs.get("mimeType") or "").lower():
                        u = "https://directory.doabooks.org" + ret if ret.startswith("/") else ret
                        if not is_unsafe_or_forbidden_url(u):
                            found.append((u, "doab-monograph"))
        q_parts = [f'title:("{title}")', "mediatype:(texts)"]
        if author:
            first_au = re.split(r"[,;&\s]+", author.strip())[0]
            if len(first_au) >= 3:
                q_parts.append(f"creator:({first_au})")
        q_ia = urllib.parse.quote(" AND ".join(q_parts), safe="")
        st, ia_data, _ = probe_json(f"https://archive.org/advancedsearch.php?q={q_ia}&fl[]=identifier,lending___status&rows=2&output=json", timeout=15)
        if st == 200 and isinstance(ia_data, dict):
            for d in ((ia_data.get("response") or {}).get("docs")) or []:
                ident = d.get("identifier")
                if ident and not d.get("lending___status"):
                    mst, meta, _ = probe_json(f"https://archive.org/metadata/{ident}", timeout=12)
                    if mst == 200 and isinstance(meta, dict):
                        for f in meta.get("files") or []:
                            fname = str(f.get("name") or "")
                            if fname.lower().endswith(".pdf") and not f.get("private"):
                                found.append((f"https://archive.org/download/{ident}/{urllib.parse.quote(fname)}", "internet-archive-open"))
                                break
    return found


def _resolve_native_opencode() -> str | None:
    env_bin = os.environ.get("OPENCODE_BIN", "").strip()
    if env_bin and Path(env_bin).is_file() and not env_bin.lower().endswith((".cmd", ".bat")):
        return env_bin
    if os.name == "nt":
        win_exe = shutil.which("opencode.exe")
        if win_exe:
            return win_exe
        # Resolve npm global wrapper `opencode.cmd` -> `node_modules\@opencode\cli\bin\opencode.exe`
        cmd_path = shutil.which("opencode.cmd")
        if cmd_path:
            cmd_dir = Path(cmd_path).resolve().parent
            try:
                cmd_txt = Path(cmd_path).read_text(encoding="utf-8", errors="ignore")
                m = re.search(r'"%~?dp0%\\([^"]+?opencode\.exe)"', cmd_txt, re.I)
                if m:
                    resolved = (cmd_dir / m.group(1)).resolve()
                    if resolved.is_file():
                        return str(resolved)
            except OSError:
                pass
            for rel in (
                r"node_modules\@opencode\cli\bin\opencode.exe",
                r"node_modules\@opencode\cli\node_modules\@opencode\cli-windows-x64\bin\opencode.exe",
            ):
                cand_npm = cmd_dir / rel
                if cand_npm.is_file():
                    return str(cand_npm)
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            for rel in (
                r"npm\node_modules\@opencode\cli\bin\opencode.exe",
                r"npm\node_modules\@opencode\cli\node_modules\@opencode\cli-windows-x64\bin\opencode.exe",
            ):
                cand_ap = Path(appdata) / rel
                if cand_ap.is_file():
                    return str(cand_ap)
        local_app = os.environ.get("LOCALAPPDATA", "")
        cand = Path(local_app) / "Programs" / "OpenCode" / "opencode.exe"
        if cand.is_file():
            return str(cand)
        return None
    return shutil.which("opencode")


_HOST_SEMS: dict[str, threading.Semaphore] = {}
_HOST_SEM_LOCK = threading.Lock()


def _host_semaphore(url: str) -> threading.Semaphore:
    host = (urllib.parse.urlparse(url).hostname or "_default").lower()
    with _HOST_SEM_LOCK:
        sem = _HOST_SEMS.get(host)
        if sem is None:
            sem = threading.Semaphore(2)
            _HOST_SEMS[host] = sem
        return sem


def hunt_single_item_deepseek_api(
    title: str,
    authors_year: str,
    doi: str,
    timeout_sec: int = 30,
    *,
    fetch_landing_pages: bool = True,
    max_landing_fetches: int = 2,
) -> list[str]:
    """Fast deterministic legal OA repository hunt via official DeepSeek Search (+ optional repo HTML Fetch).

    Returns up to 8 legal candidate URLs (prioritizing direct `.pdf` / `/bitstreams/`).
    Every returned URL STILL passes `fetch_oa.py` downloader + `verify_pdf.py` dual-axis check.
    """
    if not has_deepseek_api_key():
        return ["__HUNTER_API_UNAVAILABLE__"]
    q1 = build_paper_search_query(title=title, authors_year=authors_year, doi=doi, exclude_piracy=True)
    if not q1:
        return []

    per_req_timeout = max(8, min(25, int(timeout_sec)))
    res1 = deepseek_search(q1, count=12, need_content=False, timeout=per_req_timeout, retries=1)
    if not res1["ok"]:
        if res1["status"] == "timeout":
            return ["__HUNTER_TIMEOUT__"]
        return ["__HUNTER_API_ERROR__"]

    hits = list(res1.get("results") or [])
    direct_urls: list[str] = []
    landing_urls: list[str] = []

    def _collect(rows: list[dict[str, Any]]) -> None:
        for r in rows:
            u = str(r.get("url") or "").strip()
            if not u or is_unsafe_or_forbidden_url(u):
                continue
            score = float(r.get("rerank_score") or 0.0)
            if score < 0.7:
                continue
            low = u.lower()
            if ".pdf" in low or "/bitstreams/" in low or "/bitstream/" in low or "download" in low or "pdfdirect" in low:
                direct_urls.append(u)
            else:
                landing_urls.append(u)

    _collect(hits)

    # Second targeted DOI query if first query yielded zero direct PDF links
    if not direct_urls and doi:
        q2 = f'"{doi.strip()}" pdf -site:researchgate.net -site:scribd.com'
        res2 = deepseek_search(q2, count=8, need_content=False, timeout=per_req_timeout, retries=1)
        if res2["ok"]:
            _collect(res2.get("results") or [])

    # Selective P1 Fetch on open institutional repo / NGO / gov HTML landing pages to extract `.pdf` links
    if not direct_urls and fetch_landing_pages and max_landing_fetches > 0:
        repo_pages = [u for u in dict.fromkeys(landing_urls) if is_candidate_repo_landing(u)][:max_landing_fetches]
        for rp in repo_pages:
            fres = deepseek_fetch(rp, timeout=per_req_timeout, retries=1)
            if fres["ok"] and fres.get("content"):
                for extracted in extract_pdf_links_from_markdown(fres["content"], base_url=rp):
                    if not is_unsafe_or_forbidden_url(extracted):
                        direct_urls.append(extracted)
                if direct_urls:
                    break

    merged = list(dict.fromkeys(direct_urls + landing_urls))
    merged.sort(key=lambda u: (0 if (".pdf" in u.lower() or "/bitstreams/" in u.lower() or "download" in u.lower()) else 1))
    return merged[:8]


def hunt_single_item_deepseek_deep(
    title: str,
    authors_year: str,
    doi: str,
    timeout_sec: int = 60,
) -> list[str]:
    """Bounded P1 deep-thinking search escalation (`deepseek-flash` + `deepseek_web_search`) for stubborn P0 works."""
    if not has_deepseek_api_key():
        return ["__HUNTER_API_UNAVAILABLE__"]
    safe_title = re.sub(r"[\r\n\x00-\x1f]+", " ", title or "")[:300]
    safe_ay = re.sub(r"[\r\n\x00-\x1f]+", " ", authors_year or "")[:120]
    safe_doi = re.sub(r"[\r\n\x00-\x1f]+", "", doi or "")[:120]
    prompt = (
        "Use web search to find up to 5 direct, legal Open-Access PDF or institutional repository URLs "
        "(university repository, author faculty page, DSpace, Pure, ePrints, HAL, PMC, arXiv, irgrid, NGO/gov report, archive.org) "
        "for this published work:\n"
        f"- Title: {safe_title}\n"
        f"- Authors/Year: {safe_ay}\n"
        f"- DOI: {safe_doi or 'none'}\n"
        "STRICT RULES: Never use Sci-Hub, LibGen, Anna's Archive, Z-Library, Scribd, or ResearchGate. "
        "Never fabricate URLs. Prefer direct `.pdf` URLs over HTML pages. Return ONLY a JSON array of verified URL strings."
    )
    res = deepseek_web_chat(
        prompt,
        model=DEEPSEEK_DEFAULT_MODEL,
        thinking=True,
        web_search=True,
        max_tokens=1024,
        timeout=max(15, int(timeout_sec)),
        retries=1,
    )
    if not res["ok"]:
        return ["__HUNTER_TIMEOUT__"] if res["status"] == "timeout" else []
    urls = [
        u.rstrip(".,;)\"']")
        for u in re.findall(r"https?://[^\s\"'<>\]\)]+", res.get("text") or "")
        if not is_unsafe_or_forbidden_url(u)
    ]
    dedup = list(dict.fromkeys(urls))
    dedup.sort(key=lambda u: (0 if (".pdf" in u.lower() or "/bitstreams/" in u.lower() or "download" in u.lower()) else 1))
    return dedup[:6]


def hunt_single_item_deepseek(title: str, authors_year: str, doi: str, timeout_sec: int = 60, *, mode: str = "auto") -> list[str]:
    """Run isolated `batch_size=1` DeepSeek repository URL hunt.

    Prefers official DeepSeek Search API (`POST /v1/tools/search` + selective repo HTML Fetch) when
    `DEEPSEEK_API_KEY` is configured (1-2s/paper, zero subprocess overhead), and falls back cleanly
    to isolated native `opencode.exe` (`opencode-go/deepseek-v4.1-flash`) when no API key is set.
    """
    is_subproc_mocked = getattr(subprocess.run, "__module__", "") != "subprocess"
    env_backend = os.environ.get("LJ_HUNTER_BACKEND", "auto").strip().lower()
    if mode == "deepseek-deep" and not is_subproc_mocked and has_deepseek_api_key():
        api_urls = hunt_single_item_deepseek_api(title, authors_year, doi, timeout_sec=min(30, timeout_sec))
        if api_urls and not api_urls[0].startswith("__HUNTER_"):
            return api_urls
        return hunt_single_item_deepseek_deep(title, authors_year, doi, timeout_sec=timeout_sec)

    if not is_subproc_mocked and env_backend != "opencode" and mode != "opencode" and has_deepseek_api_key():
        api_urls = hunt_single_item_deepseek_api(title, authors_year, doi, timeout_sec=timeout_sec)
        if api_urls != ["__HUNTER_API_UNAVAILABLE__"] and api_urls != ["__HUNTER_API_ERROR__"]:
            return api_urls
        if mode == "deepseek-api":
            return []

    opencode_bin = _resolve_native_opencode()
    if not opencode_bin:
        print("[WARN]  opencode native binary not found; skipping deepseek hunter.", file=sys.stderr)
        return ["__HUNTER_UNAVAILABLE__"]
    tmp_dir = Path(tempfile.mkdtemp(prefix="ljfetch_hunter_"))
    cfg = tmp_dir / "opencode-readonly.json"
    cfg.write_text(
        json.dumps({"permission": {"bash": "deny", "edit": "deny", "write": "deny", "webfetch": "deny"}}) + "\n",
        encoding="utf-8",
    )
    safe_title = re.sub(r"[\r\n\x00-\x1f]+", " ", title or "")[:300]
    safe_ay = re.sub(r"[\r\n\x00-\x1f]+", " ", authors_year or "")[:120]
    safe_doi = re.sub(r"[\r\n\x00-\x1f]+", "", doi or "")[:120]
    prompt = (
        f'Do at most 2 web searches (start with `"{safe_title}" pdf`, do not call webfetch) '
        "to find up to 5 direct, legal Open-Access PDF or institutional repository URLs "
        "(university repository, course reading PDF, faculty page, DSpace, Pure, ePrints, HAL, PMC, arXiv, archive.org) "
        "for this published work:\n"
        f"- Title: {safe_title}\n"
        f"- Authors/Year: {safe_ay}\n"
        f"- DOI: {safe_doi or 'none'}\n"
        "STRICT RULES: Never use Sci-Hub, LibGen, Anna's Archive, Z-Library, Scribd, or ResearchGate. "
        "Prefer direct `.pdf` URLs over HTML pages. Do not run shell commands or edit files. "
        "Return ONLY a JSON array of URL strings."
    )
    env = os.environ.copy()
    env["OPENCODE_CONFIG"] = str(cfg)
    env["PWD"] = str(tmp_dir)
    cmd = [opencode_bin, "run", "--archived", "--auto", "--format", "json", "-m", os.environ.get("LJ_HUNTER_MODEL", "opencode-go/deepseek-v4.1-flash"), prompt]
    try:
        # Preserve unit-test mockability when `subprocess.run` is patched; in live runs use
        # temp-file + Job-Object isolated runner (`cli_runner.run_isolated_cli`) so grandchild
        # server handles can never deadlock `communicate()` on timeout.
        if getattr(subprocess.run, "__module__", "") != "subprocess":
            proc = subprocess.run(
                cmd,
                cwd=str(tmp_dir),
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
                check=False,
            )
            raw_out = proc.stdout or ""
        else:
            from cli_runner import run_isolated_cli  # noqa: E402
            iso_res = run_isolated_cli(
                cmd,
                timeout_sec=timeout_sec,
                cwd=tmp_dir,
                extra_env={"OPENCODE_CONFIG": str(cfg), "PWD": str(tmp_dir)},
            )
            if iso_res.get("timed_out"):
                return ["__HUNTER_TIMEOUT__"]
            raw_out = iso_res.get("stdout") or ""
        text_chunks: list[str] = []
        for line in raw_out.splitlines():
            s = line.strip()
            if not s or not s.startswith("{"):
                continue
            try:
                ev = json.loads(s)
            except Exception:
                continue
            if ev.get("type") == "text":
                txt = (ev.get("part") or {}).get("text") or ""
                if txt:
                    text_chunks.append(txt)
        scan_target = "\n".join(text_chunks) if text_chunks else raw_out
        urls = [
            u.rstrip(".,;)\"']")
            for u in re.findall(r"https?://[^\s\"'<>\]\)]+", scan_target)
            if not is_unsafe_or_forbidden_url(u)
        ]
        dedup = list(dict.fromkeys(urls))
        # Prioritize direct PDF / bitstream URLs ahead of generic HTML landing pages
        dedup.sort(key=lambda u: (0 if (".pdf" in u.lower() or "/bitstreams/" in u.lower() or "download" in u.lower()) else 1))
        return dedup[:6]
    except subprocess.TimeoutExpired:
        return ["__HUNTER_TIMEOUT__"]
    except Exception:
        return []
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def publisher_direct_oa_candidates(doi: str, landing: str = "") -> list[tuple[str, str, int, str, str]]:
    """Declarative Gold-OA / preprint publisher PDF URL registry (`metapub.FindIt`-style)."""
    out: list[tuple[str, str, int, str, str]] = []
    if not doi:
        return out
    plos_map = {
        "pone": "plosone", "pcbi": "ploscompbiol", "pbio": "plosbiology", "pgen": "plosgenetics",
        "ppat": "plospathogens", "pmed": "plosmedicine", "pntd": "plosntds", "pclm": "climate",
        "pwat": "water", "pgph": "globalpublichealth", "pstr": "sustainabilitytransformation", "pdig": "digitalhealth",
    }
    pm = re.match(r"^10\.1371/journal\.([a-z]+)\.\d+$", doi, re.IGNORECASE)
    if pm and pm.group(1).lower() in plos_map:
        out.append((
            f"https://journals.plos.org/{plos_map[pm.group(1).lower()]}/article/file?id={urllib.parse.quote(doi, safe='')}&type=printable",
            "plos-direct-oa", 12, "cc-by", "gold",
        ))
    # Royal Society (RSOS, Proc B, Phil Trans B, Biol Lett)
    if re.match(r"^10\.1098/", doi, re.IGNORECASE):
        out.append((f"https://royalsocietypublishing.org/doi/pdf/{doi}", "royalsoc-direct", 26, "", "gold"))
    # eLife
    em = re.match(r"^10\.7554/eLife\.(\d+)", doi, re.IGNORECASE)
    if em:
        out.append((f"https://elifesciences.org/articles/{em.group(1)}.pdf", "elife-direct", 26, "cc-by", "gold"))
    # PeerJ
    pjm = re.match(r"^10\.7717/peerj\.(\d+)", doi, re.IGNORECASE)
    if pjm:
        out.append((f"https://peerj.com/articles/{pjm.group(1)}.pdf", "peerj-direct", 26, "cc-by", "gold"))
    # bioRxiv / medRxiv
    if re.match(r"^10\.1101/", doi, re.IGNORECASE):
        out.append((f"https://www.biorxiv.org/content/{doi}.full.pdf", "biorxiv-direct", 28, "preprint", "green"))
    # PNAS
    if re.match(r"^10\.1073/pnas\.", doi, re.IGNORECASE):
        out.append((f"https://www.pnas.org/doi/pdf/{doi}", "pnas-direct", 56, "", "oa-or-bronze"))
    if landing:
        if re.search(r"link\.springer\.com/article/", landing, re.I):
            out.append((f"https://link.springer.com/content/pdf/{doi}.pdf", "springer-direct", 62, "", ""))
        elif re.search(r"frontiersin\.org/articles/", landing, re.I):
            out.append((landing.rstrip("/") + "/pdf", "frontiers-direct", 60, "cc-by", "gold"))
        elif re.search(r"mdpi\.com/", landing, re.I):
            out.append((landing.rstrip("/") + "/pdf", "mdpi-direct", 60, "cc-by", "gold"))
        elif re.search(r"nature\.com/articles/", landing, re.I):
            out.append((landing.rstrip("/") + ".pdf", "nature-direct", 64, "", ""))
    return out


def detect_doi_title_mismatch(
    req_title: str,
    req_authors_year: str,
    doi_title: str,
    doi_authors: list[str] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Conservative DOI-vs-Title mismatch check (double-gated on title AND first-author surname)."""
    toks = title_tokens(req_title or "")
    if len(toks) < 3 or not (doi_title or "").strip():
        return False, {}
    norm_doi_title = normalize_text(doi_title)
    cov = round(sum(1 for t in toks if t in norm_doi_title) / len(toks), 3)
    surname = extract_author_surname(req_authors_year or "")
    author_list = [a for a in (doi_authors or []) if a]
    author_match: bool | None = None
    if surname and author_list:
        author_match = surname in normalize_text(" ".join(author_list))
    is_mismatch = (cov < 0.35 and author_match is False) or (cov < 0.20 and author_match is None)
    if not is_mismatch:
        return False, {}
    return True, {
        "requested_title": req_title,
        "doi_actual_title": doi_title,
        "title_coverage": cov,
        "author_match": author_match,
    }


def resolve_suggested_doi_by_metadata(
    title: str,
    authors_year: str = "",
    year: str | int | None = None,
    email: str = "",
) -> dict[str, Any] | None:
    """Read-only metadata lookup requiring Title + Author + Year triple agreement before suggesting a DOI."""
    toks = title_tokens(title or "")
    if len(toks) < 3:
        return None
    surname = extract_author_surname(authors_year or "")
    yr_str = extract_year(authors_year or "", year)
    target_yr = int(yr_str) if yr_str.isdigit() else None

    def score_candidate(cand_title: str, cand_authors: list[str], cand_year: int | None, cand_doi: str, venue: str, src: str) -> dict[str, Any] | None:
        cdoi = clean_doi(cand_doi)
        if not cdoi or not cand_title:
            return None
        nt = normalize_text(cand_title)
        cov = round(sum(1 for t in toks if t in nt) / len(toks), 3)
        if cov < 0.65:
            return None
        if surname and cand_authors:
            if surname not in normalize_text(" ".join(cand_authors)):
                return None
        if target_yr and cand_year:
            if abs(int(cand_year) - target_yr) > 1:
                return None
        return {
            "doi": cdoi,
            "title": cand_title,
            "venue": venue,
            "year": cand_year,
            "title_coverage": cov,
            "source": src,
        }

    # 1. OpenAlex title search
    oa_q = urllib.parse.quote(title[:200])
    oa_url = f"https://api.openalex.org/works?search={oa_q}&per-page=5"
    if email:
        oa_url += f"&mailto={urllib.parse.quote(email)}"
    st, data, _ = probe_json(oa_url, timeout=18, email=email)
    if st == 200 and isinstance(data, dict):
        for w in data.get("results") or []:
            auths = [((a.get("author") or {}).get("display_name") or "") for a in (w.get("authorships") or [])]
            venue = (((w.get("primary_location") or {}).get("source") or {}).get("display_name")) or ""
            hit = score_candidate(w.get("display_name") or w.get("title") or "", auths, w.get("publication_year"), w.get("doi") or "", venue, "openalex-title")
            if hit:
                return hit

    # 2. Crossref title search
    cr_url = f"https://api.crossref.org/works?query.title={urllib.parse.quote(title[:200])}&rows=5"
    if surname:
        cr_url += f"&query.author={urllib.parse.quote(surname)}"
    st, data, _ = probe_json(cr_url, timeout=18, email=email)
    if st == 200 and isinstance(data, dict):
        for m in ((data.get("message") or {}).get("items")) or []:
            ctitle = (m.get("title") or [""])[0]
            auths = [f"{a.get('given', '')} {a.get('family', '')}".strip() for a in (m.get("author") or [])]
            issued = ((m.get("issued") or {}).get("date-parts") or [[None]])[0][0]
            venue = (m.get("container-title") or [""])[0]
            hit = score_candidate(ctitle, auths, issued, m.get("DOI") or "", venue, "crossref-title")
            if hit:
                return hit
    return None


def discover_title_twin_candidates(
    title: str,
    authors_year: str = "",
    year: str | int | None = None,
    exclude_doi: str = "",
    email: str = "",
) -> list[dict[str, Any]]:
    """Bounded Title+Author twin search (OpenAlex + OpenAIRE + Semantic Scholar) for green-OA AMs/working papers/grey lit."""
    toks = title_tokens(title or "")
    if len(toks) < 3:
        return []
    surname = extract_author_surname(authors_year or "")
    ex_doi = clean_doi(exclude_doi).lower()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def matches_work(cand_title: str, cand_authors: list[str]) -> bool:
        if not cand_title:
            return False
        nt = normalize_text(cand_title)
        cov = sum(1 for t in toks if t in nt) / len(toks)
        if cov < 0.60:
            return False
        if surname and cand_authors:
            return surname in normalize_text(" ".join(cand_authors))
        return True

    def push(url: str | None, api: str, pri: int, version: str, twin_doi: str = "", lic: str = "", oa_status: str = "green") -> None:
        if not url:
            return
        u = url.strip()
        if is_unsafe_or_forbidden_url(u):
            return
        key = u.split("#")[0]
        if key in seen:
            return
        seen.add(key)
        out.append({
            "url": u,
            "source_api": api,
            "priority": pri,
            "version": version or "acceptedVersion",
            "license": lic,
            "oa_status": oa_status,
            "headers": {},
            "from_twin_search": True,
            "twin_doi": clean_doi(twin_doi),
        })

    # 1. OpenAlex title search (captures working papers, institutional repos, & monographs without DOI)
    oa_url = f"https://api.openalex.org/works?search={urllib.parse.quote(title[:200])}&per-page=5"
    if email:
        oa_url += f"&mailto={urllib.parse.quote(email)}"
    openalex_probe = start_probe(oa_url, timeout=18, email=email)
    openaire_probe = start_probe(
        f"https://api.openaire.eu/graph/v3/research-products?mainTitle={urllib.parse.quote(title[:180])}&pageSize=4",
        timeout=18,
        email=email,
    )
    s2_probe = start_probe(
        f"https://api.semanticscholar.org/graph/v1/paper/search?query={urllib.parse.quote(title[:180])}&limit=4&fields=title,authors,year,openAccessPdf,externalIds",
        timeout=18,
        email=email,
    )

    st, data, _ = finish_probe(openalex_probe)
    if st == 200 and isinstance(data, dict):
        for w in data.get("results") or []:
            auths = [((a.get("author") or {}).get("display_name") or "") for a in (w.get("authorships") or [])]
            if not matches_work(w.get("display_name") or w.get("title") or "", auths):
                continue
            wdoi = clean_doi(w.get("doi") or "")
            ver_default = "workingPaper" if (wdoi and ex_doi and wdoi.lower() != ex_doi) else "acceptedVersion"
            for loc in ([w.get("best_oa_location")] if w.get("best_oa_location") else []) + (w.get("locations") or []):
                if not isinstance(loc, dict) or not loc.get("is_oa"):
                    continue
                u = loc.get("pdf_url") or loc.get("landing_page_url")
                if u:
                    is_waf = bool(re.search(r"onlinelibrary\.wiley\.com|sciencedirect\.com|tandfonline\.com", u, re.I))
                    pri = 66 if is_waf else (50 if loc.get("pdf_url") else 56)
                    push(u, "openalex-title-twin", pri, loc.get("version") or ver_default, wdoi, loc.get("license") or "", ((w.get("open_access") or {}).get("oa_status")) or "green")

    # 2. OpenAIRE Graph v3 title search
    st, data, _ = finish_probe(openaire_probe)
    if st == 200 and isinstance(data, dict):
        for res in data.get("results") or []:
            auths = [a.get("fullName") or "" for a in (res.get("authors") or []) if isinstance(a, dict)]
            if not matches_work(res.get("mainTitle") or "", auths):
                continue
            for inst in res.get("instances") or []:
                access = ((inst.get("accessRight") or {}).get("label") or "").upper()
                if access and access not in ("OPEN", "UNKNOWN"):
                    continue
                for u in inst.get("urls") or []:
                    if isinstance(u, str):
                        is_waf = bool(re.search(r"onlinelibrary\.wiley\.com|sciencedirect\.com|tandfonline\.com", u, re.I))
                        pri = 68 if is_waf else (52 if re.search(r"\.pdf|bitstream|download|pmc", u, re.I) else 57)
                        push(u, "openaire-title-twin", pri, "acceptedVersion", "", inst.get("license") or "", access.lower() or "green")

    # 3. Semantic Scholar title search
    st, data, _ = finish_probe(s2_probe)
    if st == 200 and isinstance(data, dict):
        for p in data.get("data") or []:
            auths = [a.get("name") or "" for a in (p.get("authors") or []) if isinstance(a, dict)]
            if not matches_work(p.get("title") or "", auths):
                continue
            oapdf = p.get("openAccessPdf") or {}
            pdoi = (p.get("externalIds") or {}).get("DOI") or ""
            if oapdf.get("url"):
                push(oapdf["url"], "s2-title-twin", 54, "acceptedVersion", pdoi, "", oapdf.get("status") or "green")
            arx = (p.get("externalIds") or {}).get("ArXiv")
            if arx:
                push(f"https://arxiv.org/pdf/{arx}.pdf", "s2-title-arxiv", 48, "submittedVersion", pdoi, "arxiv", "green/arxiv")

    out.sort(key=lambda c: c["priority"])
    return out[:10]


def discover_oa_candidates(
    doi: str = "",
    email: str | None = None,
    known_url: str | None = None,
    arxiv_id: str | None = None,
    title: str = "",
    authors_year: str = "",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return (metadata, repository-first ordered candidate list)."""
    doi = clean_doi(doi)
    meta: dict[str, Any] = {"doi": doi}
    if title:
        meta["title"] = title
    cands: list[dict[str, Any]] = []
    seen: set[str] = set()
    email_str = (email or "").strip()

    def add(
        url: str | None,
        api: str,
        priority: int,
        version: str | None = None,
        lic: str | None = None,
        status: str | None = None,
        headers: dict[str, str] | None = None,
        twin: dict[str, Any] | None = None,
    ) -> None:
        if not url:
            return
        u = url.strip()
        if is_unsafe_or_forbidden_url(u):
            return
        key = u.split("#")[0]
        if key not in seen:
            seen.add(key)
            cands.append({
                "url": u,
                "source_api": api,
                "priority": priority,
                "version": version or "",
                "license": lic or "",
                "oa_status": status or "",
                "headers": headers or {},
                **({"from_twin_search": True, "twin_doi": twin.get("twin_doi", "")} if twin else {}),
            })

    if known_url:
        add(known_url, "explicit-legal-url", 5, version="author-or-repo", status="explicit")

    detected_arxiv = arxiv_id or extract_arxiv_id(doi)
    if detected_arxiv:
        meta["arxiv_id"] = detected_arxiv
        add(f"https://arxiv.org/pdf/{detected_arxiv}.pdf", "arxiv-direct", 10, version="submittedVersion", lic="arxiv", status="green/arxiv")
        if not doi:
            clean_aid = re.sub(r"v\d+$", "", detected_arxiv)
            doi = f"10.48550/arXiv.{clean_aid}"
            meta["doi"] = doi

    if not doi:
        for u, src in probe_fatcat_doab_ia(title=title, author=authors_year):
            add(u, src, 30, version="open-book", status="oa")
        for tw in discover_title_twin_candidates(title=title, authors_year=authors_year, email=email_str):
            add(tw["url"], tw["source_api"], tw["priority"], version=tw["version"], lic=tw["license"], status=tw["oa_status"], twin=tw)
        cands.sort(key=lambda c: c["priority"])
        return meta, cands

    # Declarative Gold-OA / preprint publisher direct PDF registry (`metapub.FindIt`-style)
    for pu, papi, ppri, plic, pstat in publisher_direct_oa_candidates(doi):
        add(pu, papi, ppri, version="publishedVersion", lic=plic, status=pstat)

    # Europe PMC
    epmc_q = urllib.parse.quote(f'DOI:"{doi}"')
    oa_url = f"https://api.openalex.org/works/https://doi.org/{urllib.parse.quote(doi, safe='')}"
    if email_str:
        oa_url += f"?mailto={urllib.parse.quote(email_str)}"
    epmc_probe = start_probe(f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={epmc_q}&format=json&resultType=core", email=email_str)
    openaire_probe = start_probe(f"https://api.openaire.eu/graph/v3/research-products?pid={urllib.parse.quote(doi, safe='')}&pageSize=3", email=email_str)
    hal_probe = start_probe(f"https://api.archives-ouvertes.fr/search/?q=doiId_s:%22{urllib.parse.quote(doi, safe='')}%22&fl=fileMain_s,files_s&wt=json", email=email_str)
    unpaywall_probe = start_probe(f"https://api.unpaywall.org/v2/{urllib.parse.quote(doi, safe='')}?email={urllib.parse.quote(email_str)}", email=email_str) if email_str else None
    openalex_probe = start_probe(oa_url, email=email_str)
    s2_probe = start_probe(f"https://api.semanticscholar.org/graph/v1/paper/DOI:{urllib.parse.quote(doi, safe='')}?fields=openAccessPdf,title,year,venue,externalIds", email=email_str)
    crossref_probe = start_probe(f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='')}", email=email_str)

    st, data, _ = finish_probe(epmc_probe)
    if st == 200 and isinstance(data, dict):
        for rec in ((data.get("resultList") or {}).get("result") or [])[:2]:
            pmcid = rec.get("pmcid")
            is_oa = str(rec.get("isOpenAccess", "")).upper() == "Y"
            if rec.get("title"):
                meta.setdefault("title", rec["title"])
            if rec.get("pubYear"):
                meta.setdefault("year", int(rec["pubYear"]) if str(rec["pubYear"]).isdigit() else rec["pubYear"])
            if pmcid and is_oa:
                meta["pmcid"] = pmcid
                meta["epmc_license"] = rec.get("license") or "pmc-oa"
                add(f"https://europepmc.org/backend/ptpmcrender.fcgi?accid={pmcid}&blobtype=pdf", "europepmc-oa", 15, version="publishedVersion", lic=rec.get("license") or "pmc-oa", status="gold/pmc")

    # OpenAIRE Graph v3
    st, data, _ = finish_probe(openaire_probe)
    if st == 200 and isinstance(data, dict):
        for res in data.get("results") or []:
            if res.get("mainTitle"):
                meta.setdefault("title", res["mainTitle"])
            pub_date = res.get("publicationDate") or ""
            if len(pub_date) >= 4 and pub_date[:4].isdigit():
                meta.setdefault("year", int(pub_date[:4]))
            for inst in res.get("instances") or []:
                access = ((inst.get("accessRight") or {}).get("label") or "").upper()
                if access and access not in ("OPEN", "UNKNOWN"):
                    continue
                lic = inst.get("license") or ""
                for u in inst.get("urls") or []:
                    if isinstance(u, str):
                        is_waf = bool(re.search(r"onlinelibrary\.wiley\.com|sciencedirect\.com|tandfonline\.com", u, re.I))
                        pri = 65 if is_waf else (20 if re.search(r"\.pdf|bitstream|download|pmc", u, re.I) else 24)
                        add(u, "openaire-repo", pri, version="publishedVersion", lic=lic, status=access.lower() or "open")

    # HAL Open Archive
    st, data, _ = finish_probe(hal_probe)
    if st == 200 and isinstance(data, dict):
        for doc in ((data.get("response") or {}).get("docs")) or []:
            if doc.get("fileMain_s"):
                add(doc["fileMain_s"], "hal-repo", 22, version="acceptedVersion", status="green/hal")
            for fu in doc.get("files_s") or []:
                add(fu, "hal-repo", 23, version="acceptedVersion", status="green/hal")

    # Unpaywall
    if email_str:
        st, data, _ = finish_probe(unpaywall_probe)
        if st == 200 and isinstance(data, dict):
            if data.get("title"):
                meta.setdefault("title", data["title"])
            if data.get("year"):
                meta.setdefault("year", data["year"])
            if data.get("journal_name"):
                meta.setdefault("venue", data["journal_name"])
            locs = ([data["best_oa_location"]] if data.get("best_oa_location") else []) + (data.get("oa_locations") or [])
            for loc in locs:
                if not isinstance(loc, dict):
                    continue
                ver = (loc.get("version") or "").lower()
                host_type = (loc.get("host_type") or "").lower()
                repo_bonus = 0 if host_type == "repository" else 12
                pri = 28 + VERSION_RANK.get(ver, 3) + repo_bonus
                if loc.get("url_for_pdf"):
                    add(loc["url_for_pdf"], f"unpaywall-{host_type or 'loc'}", pri, loc.get("version"), loc.get("license"), data.get("oa_status"))
                elif loc.get("url"):
                    add(loc["url"], "unpaywall-landing", pri + 5, loc.get("version"), loc.get("license"), data.get("oa_status"))

    # OpenAlex
    st, data, _ = finish_probe(openalex_probe)
    if st == 200 and isinstance(data, dict):
        oa_title = data.get("display_name") or data.get("title") or ""
        if oa_title:
            meta["doi_resolved_title"] = oa_title
        meta.setdefault("title", oa_title)
        meta.setdefault("year", data.get("publication_year"))
        if "is_retracted" in data and data["is_retracted"] is not None:
            meta["is_retracted"] = bool(data["is_retracted"])
            meta["retraction_status"] = "flagged" if meta["is_retracted"] else "checked_clear"
        auths = data.get("authorships") or []
        if auths:
            oa_auths = [a.get("author", {}).get("display_name", "") for a in auths if a.get("author")]
            meta["doi_resolved_authors"] = oa_auths
            meta.setdefault("authors", oa_auths)
        src = ((data.get("primary_location") or {}).get("source")) or {}
        if src.get("display_name"):
            meta.setdefault("venue", src["display_name"])
        oa_status = ((data.get("open_access") or {}).get("oa_status")) or ""
        best = data.get("best_oa_location") or {}
        if best.get("pdf_url"):
            is_waf = bool(re.search(r"onlinelibrary\.wiley\.com|sciencedirect\.com", best["pdf_url"], re.I))
            add(best["pdf_url"], "openalex-best", 55 if is_waf else 35, best.get("version"), best.get("license"), oa_status)
        for loc in data.get("locations") or []:
            if isinstance(loc, dict) and loc.get("is_oa"):
                u = loc.get("pdf_url") or loc.get("landing_page_url")
                if u:
                    is_waf = bool(re.search(r"onlinelibrary\.wiley\.com|sciencedirect\.com", u, re.I))
                    pri = 58 if is_waf else (38 if loc.get("pdf_url") else 46)
                    add(u, "openalex-location", pri, loc.get("version"), loc.get("license"), oa_status)

    # Fatcat / DOAB / IA
    for u, src in probe_fatcat_doab_ia(doi=doi, title=meta.get("title") or title, author=authors_year):
        add(u, src, 40, version="archive", status="oa")

    # Optional Wiley TDM
    wiley_token = os.environ.get("WILEY_TDM_TOKEN", "").strip()
    if wiley_token and re.match(r"^10\.(1002|1111|1046|1890)/", doi, re.I):
        add(
            f"https://api.wiley.com/onlinelibrary/tdm/v1/articles/{urllib.parse.quote(doi, safe='')}",
            "wiley-tdm-api", 42, version="publishedVersion", status="tdm-authorized",
            headers={"Wiley-TDM-Client-Token": wiley_token, "Accept": "application/pdf"},
        )

    # Semantic Scholar
    st, data, _ = finish_probe(s2_probe)
    if st == 200 and isinstance(data, dict):
        oapdf = data.get("openAccessPdf") or {}
        if oapdf.get("url"):
            add(oapdf["url"], "semantic-scholar-oa", 48, status=oapdf.get("status") or "oa")
        s2_arxiv = (data.get("externalIds") or {}).get("ArXiv")
        if s2_arxiv:
            add(f"https://arxiv.org/pdf/{s2_arxiv}.pdf", "s2-arxiv-direct", 11, version="submittedVersion", status="green/arxiv")

    # Crossref TDM & deterministic OA publisher links
    st, data, _ = finish_probe(crossref_probe)
    if st == 200 and isinstance(data, dict):
        m = data.get("message") or {}
        if m.get("title"):
            cr_title = (m["title"] or [""])[0]
            meta.setdefault("doi_resolved_title", cr_title)
            meta.setdefault("title", cr_title)
        if m.get("author") and not meta.get("doi_resolved_authors"):
            meta["doi_resolved_authors"] = [
                f"{a.get('given', '')} {a.get('family', '')}".strip()
                for a in (m.get("author") or [])
                if isinstance(a, dict)
            ]
        if m.get("container-title"):
            meta.setdefault("venue", (m["container-title"] or [""])[0])
        issued = ((m.get("issued") or {}).get("date-parts") or [[None]])[0][0]
        if issued:
            meta.setdefault("year", issued)
        for lnk in m.get("link") or []:
            if isinstance(lnk, dict) and (lnk.get("content-type") or "").lower() == "application/pdf":
                add(lnk.get("URL"), "crossref-pdf-link", 68, version="publishedVersion", status="crossref")
        landing = ((m.get("resource") or {}).get("primary") or {}).get("URL", "")
        if landing:
            meta["landing_url"] = landing
            for pu, papi, ppri, plic, pstat in publisher_direct_oa_candidates(doi, landing=landing):
                add(pu, papi, ppri, version="publishedVersion", lic=plic, status=pstat)

    cands.sort(key=lambda c: c["priority"])
    return meta, cands


def run_pdf_to_md(pdf_path: Path, meta: dict[str, Any], overwrite: bool = False) -> bool:
    try:
        from pdf_to_md import convert_one  # noqa: E402

        res = convert_one(pdf_path, meta, overwrite=overwrite, engine="pymupdf", ocr_mode="auto")
        return res.get("status") in ("converted", "skipped")
    except Exception as exc:
        print(f"[WARN]  pdf_to_md failed for {pdf_path.name}: {exc}", file=sys.stderr)
        return False


def main(argv: list[str] | None = None) -> int:
    apply_cpu_guard()
    ap = argparse.ArgumentParser(description="Fetch & verify legal OA full texts with dual-axis PDF verification (`lj-fetch` v3.0).")
    ap.add_argument("--manifest", help="JSON manifest file ({slug, doi?, arxiv_id?, title?, authors_year?, venue?, known_oa_url?})")
    ap.add_argument("--doi", action="append", default=[], help="Single DOI (repeatable)")
    ap.add_argument("--arxiv", action="append", default=[], help="Single arXiv ID (repeatable)")
    ap.add_argument("--wanted-note", action="append", default=[], help="Read unchecked items from a *wanted*.md file (repeatable)")
    ap.add_argument("--scan-inbox", action="store_true", help="Scan all *wanted*.md files in --inbox-dir and deduplicate by DOI")
    ap.add_argument("--inbox-dir", default=default_inbox_dir(), help="Inbox directory for --scan-inbox")
    ap.add_argument("--out-dir", default=default_papers_dir(), help="Target private papers dir (default: $LJ_PAPERS_DIR or ./papers)")
    ap.add_argument("--wanted-out", default="", help="Optional path to write remaining unresolved _wanted.md")
    ap.add_argument("--hunter", choices=["off", "auto", "deepseek", "deepseek-api", "deepseek-deep"], default="off", help="Optional isolated DeepSeek repository URL hunter (prefers official Search API when DEEPSEEK_API_KEY is set)")
    ap.add_argument("--workers", type=int, default=6, help="Parallel workers for Stage 1-2 OA discovery & download (default: 6)")
    ap.add_argument("--hunter-workers", type=int, default=4, help="Parallel workers for Phase 2 DeepSeek repository hunting (default: 4)")
    ap.add_argument("--hunter-max-items", type=int, default=10, help="Hard cap on unresolved paper items sent to DeepSeek hunter per run (default: 10; 0 = unlimited)")
    ap.add_argument("--hunter-timeout", type=int, default=45, help="Per-item hard timeout in seconds for DeepSeek repository hunter (default: 45)")
    ap.add_argument("--hunt-books", action="store_true", help="Allow DeepSeek hunter to query unresolved kind=='book' monographs (default: skipped after deterministic OA/DOAB check)")
    ap.add_argument("--hunter-only", action="store_true", help="Skip Stage 1-1.5 9-source API cascade and run parallel DeepSeek hunting directly")
    ap.add_argument("--privacy", choices=["private", "lab-internal", "public-candidate", "published"], default="lab-internal")
    ap.add_argument("--max-retries", type=int, default=2, help="Legacy retry budget; incomplete discovery remains resumable")
    ap.add_argument("--email", default=os.environ.get("UNPAYWALL_EMAIL", ""), help="Polite-pool email for Unpaywall/OpenAlex")
    ap.add_argument("--limit", type=int, default=0, help="Optional cap on number of papers processed")
    ap.add_argument("--dry-run", action="store_true", help="Probe APIs and print ordered candidates without downloading")
    ap.add_argument("--convert", action="store_true", help="Convert newly verified PDFs to page-anchored Markdown immediately")
    ap.add_argument("--jats-fallback", action="store_true", default=True, help="Allow Europe PMC JATS XML structured fallback when OA PDF fails")
    ap.add_argument("--no-jats-fallback", action="store_false", dest="jats_fallback", help="Disable JATS XML fallback")
    ap.add_argument("--open-wanted", action="store_true", help="Open remaining unresolved DOIs in desktop browser (max 10 tabs)")
    ap.add_argument("--open-waf", action="store_true", help="Open only waf_blocked (e.g. HAL Anubis) direct URLs in desktop browser (max 10 tabs)")
    ap.add_argument("--accept-doi-correction", action="store_true", help="Explicitly allow retrying with verified suggested_doi when DOI-vs-Title mismatch is detected (still logs doi_corrected_from)")
    ap.add_argument("--force", action="store_true", help="Re-download even if verified <slug>.pdf already exists")
    ap.add_argument("--overwrite", action="store_true", help="Overwrite existing .md files when --convert is set")
    args = ap.parse_args(argv)

    email = (args.email or "").strip()
    if not email:
        print("[INFO]  UNPAYWALL_EMAIL not set; skipping Unpaywall API.", file=sys.stderr)

    items: list[dict[str, Any]] = []
    if args.manifest:
        raw = json.loads(Path(args.manifest).read_text(encoding="utf-8-sig"))
        items.extend(raw if isinstance(raw, list) else raw.get("papers", []))
    for wn in args.wanted_note:
        wp = Path(wn)
        if wp.exists():
            items.extend(parse_wanted_note(wp))
    if args.scan_inbox:
        inbox = Path(args.inbox_dir)
        if inbox.is_dir():
            for wp in sorted(inbox.glob("*wanted*.md")):
                items.extend(parse_wanted_note(wp))
    for d in args.doi:
        items.append({"doi": clean_doi(d)})
    for a in args.arxiv:
        items.append({"arxiv_id": a.strip()})

    t_fetch_start = time.monotonic()
    deduped: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    seen_slugs: set[str] = set()
    for it in items:
        key = (clean_doi(it.get("doi") or "").lower()) or (it.get("arxiv_id") or "").lower() or (it.get("slug") or "").lower()
        if key and key in seen_keys:
            continue
        if key:
            seen_keys.add(key)
        it_copy = dict(it)
        raw_slug = (it_copy.get("slug") or "").strip()
        if raw_slug:
            base_slug = raw_slug
            suffix_n = 2
            while raw_slug.lower() in seen_slugs:
                raw_slug = f"{base_slug}-{suffix_n}"
                suffix_n += 1
            seen_slugs.add(raw_slug.lower())
            it_copy["slug"] = raw_slug
        deduped.append(it_copy)
    items = deduped[: args.limit] if (args.limit and args.limit > 0) else deduped

    if not items:
        print("No inputs given. Pass --manifest, --wanted-note, --scan-inbox, --doi, or --arxiv.", file=sys.stderr)
        return 2

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rejected_dir = out_dir / "_rejected"
    review_dir = out_dir / "_needs_review"
    acq_dir = out_dir / "_acquisition"
    acq_dir.mkdir(parents=True, exist_ok=True)
    state_store = FetchStateStore(acq_dir / "fetch-state.json")
    ledger = out_dir / "_provenance.jsonl"
    today = dt.date.today().isoformat()

    fetched: list[dict[str, Any]] = []
    si_saved: list[dict[str, Any]] = []
    review_saved: list[dict[str, Any]] = []
    jats_saved: list[dict[str, Any]] = []
    existing: list[dict[str, Any]] = []
    doi_mismatches: list[dict[str, Any]] = []
    needs_review: list[dict[str, Any]] = []
    retry_pending: list[dict[str, Any]] = []
    wanted: list[dict[str, Any]] = []
    from multiprocessing import get_context
    converter = (concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn"),
                 initializer=apply_cpu_guard) if args.convert and not args.dry_run else None)
    conversion_jobs = []

    def enqueue(pair):
        if converter is not None:
            conversion_jobs.append((pair[0], converter.submit(run_pdf_to_md, *pair, overwrite=args.overwrite)))
    state_lock = threading.Lock()

    def _try_candidate_list(ctx: dict[str, Any], max_extra: int = 28) -> bool:
        expanded_cands: list[dict[str, Any]] = ctx["expanded_cands"]
        tried_urls: set[str] = ctx["tried_urls"]
        attempts: list[str] = ctx["attempts"]
        failure_classes: list[str] = ctx["failure_classes"]
        waf_urls: list[str] = ctx["waf_urls"]
        si_paths: list[str] = ctx["si_paths"]
        review_paths: list[str] = ctx["review_paths"]
        target_dir: Path = ctx["target_dir"]
        pdf_path: Path = ctx["pdf_path"]
        item_ledger: Path = ctx["item_ledger"]
        slug: str = ctx["slug"]
        doi: str = ctx["doi"]
        arxiv_id: str = ctx["arxiv_id"]
        title: str = ctx["title"]
        authors_year: str = ctx["authors_year"]
        year = ctx["year"]
        venue: str = ctx["venue"]
        kind: str = ctx["kind"]
        meta: dict[str, Any] = ctx["meta"]
        item: dict[str, Any] = ctx["item"]
        doi_corrected_from: str = ctx["doi_corrected_from"]
        state_key: str = ctx["state_key"]

        idx = ctx["idx"]
        limit = idx + max_extra
        while idx < len(expanded_cands) and idx < limit:
            cand = expanded_cands[idx]
            idx += 1
            u = cand["url"]
            if u in tried_urls:
                continue
            tried_urls.add(u)

            tmp_pdf = target_dir / f".{slug}.{os.getpid()}.{threading.get_ident()}.tmp.pdf"
            _probe_state.pdf_destination = tmp_pdf
            try:
                with _host_semaphore(u):
                    data, fclass, detail, scraped = try_download_pdf(
                        u,
                        referer=meta.get("landing_url") or (f"https://doi.org/{doi}" if doi else ""),
                        extra_headers=cand.get("headers") or None,
                    )
            finally:
                _probe_state.pdf_destination = None
            attempts.append(f"{cand['source_api']}: {detail}")
            if fclass != "ok":
                tmp_pdf.unlink(missing_ok=True)
                failure_classes.append(fclass)
                if fclass == "waf-html" and u not in waf_urls:
                    waf_urls.append(u)
                for su in scraped:
                    if su not in tried_urls:
                        expanded_cands.insert(
                            idx,
                            {
                                "url": su, "source_api": f"{cand['source_api']}+scrape",
                                "priority": cand["priority"] + 1, "version": cand.get("version", ""),
                                "license": cand.get("license", ""), "oa_status": cand.get("oa_status", ""),
                                "headers": {}, "from_twin_search": cand.get("from_twin_search", False),
                                "twin_doi": cand.get("twin_doi", ""),
                            },
                        )
                continue

            facts = data if isinstance(data, PdfFacts) else None
            if facts is None:
                tmp_pdf.write_bytes(data)
            v = validate_pdf(tmp_pdf, title=title, doi=doi, authors_year=authors_year, year=year, kind=kind, facts=facts)

            if v["status"] == "verified":
                os.replace(tmp_pdf, pdf_path)
                digest = v["sha256"]
                ver_str = (cand.get("version") or "").strip()
                is_non_vor = bool(cand.get("from_twin_search")) or (ver_str.lower() in ("acceptedversion", "accepted", "submittedversion", "submitted", "workingpaper", "repository"))
                rec = {
                    "slug": slug,
                    "doi": doi,
                    "vor_doi": doi,
                    "doi_corrected_from": doi_corrected_from,
                    "twin_doi": cand.get("twin_doi") or "",
                    "arxiv_id": arxiv_id or "",
                    "pmcid": meta.get("pmcid") or "",
                    "source_format": "pdf",
                    "role": v["role"],
                    "is_retracted": meta.get("is_retracted", None),
                    "retraction_status": meta.get("retraction_status", "unknown"),
                    "title": title,
                    "authors_year": authors_year,
                    "venue": venue,
                    "pdf_file": pdf_path.name,
                    "pages": v["pages"],
                    "sha256": digest,
                    "bytes": v["bytes"],
                    "source_url": u,
                    "source_api": cand["source_api"],
                    "oa_status": cand["oa_status"],
                    "version": ver_str or ("acceptedVersion" if is_non_vor else "publishedVersion"),
                    "pagination_differs_from_vor": is_non_vor,
                    "license": cand["license"],
                    "retrieval_status": "verified_main",
                    "verification": {"status": v["status"], "role": v["role"], "doi_found": v["doi_found"], "title_coverage": v["title_coverage"]},
                    "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "redistribution_note": "Local research copy only; OA access does not grant public redistribution unless license permits.",
                }
                with state_lock:
                    append_provenance(item_ledger, rec)
                    state_store.update(state_key, "verified_main", slug=slug, doi=doi, title=title, attempts=attempts, artifact_path=str(pdf_path), si_paths=si_paths, sha256=digest)
                    if item.get("wanted_note") and not doi_corrected_from:
                        atomic_check_off_wanted(Path(item["wanted_note"]), slug, doi)
                    fetched.append({**item, **meta, **rec, "pdf_path": str(pdf_path)})
                    if args.convert:
                        enqueue((pdf_path, {**item, **meta, **rec}))
                print(f"[OK]    {slug}.pdf <- {cand['source_api']} ({v['pages']}p, role={v['role']}, ver={rec['version']}, {v['bytes']:,} bytes)")
                ctx["idx"] = idx
                ctx["saved"] = True
                return True

            if v["status"] == "verified-review":
                rev_dest = target_dir / f"{slug}-peer-review.pdf"
                os.replace(tmp_pdf, rev_dest)
                review_paths.append(str(rev_dest))
                attempts.append(f"{cand['source_api']}: saved standalone peer review -> {rev_dest.name}")
                with state_lock:
                    review_saved.append({"slug": slug, "doi": doi, "review_path": str(rev_dest), "pages": v["pages"], "source_url": u})
                print(f"[REV]   {rev_dest.name} saved separately ({v['pages']}p); continuing hunt for main article...")
                continue

            if v["status"] == "verified-si":
                ctx["si_count"] += 1
                si_dest = target_dir / f"{slug}-si-{ctx['si_count']}.pdf"
                os.replace(tmp_pdf, si_dest)
                si_paths.append(str(si_dest))
                attempts.append(f"{cand['source_api']}: saved standalone supplement -> {si_dest.name}")
                with state_lock:
                    si_saved.append({"slug": slug, "doi": doi, "si_path": str(si_dest), "pages": v["pages"], "source_url": u})
                print(f"[SI]    {si_dest.name} saved separately ({v['pages']}p); continuing hunt for main article...")
                continue

            if v["status"] == "needs-review":
                review_dir.mkdir(parents=True, exist_ok=True)
                dest = review_dir / f"{slug}.pdf"
                os.replace(tmp_pdf, dest)
                attempts.append(f"{cand['source_api']}: needs-review ({v['reason']})")
                failure_classes.append("needs-review")
                if v.get("doi_found") and v.get("title_coverage") is not None and v["title_coverage"] < 0.20 and not v.get("author_found"):
                    attempts.append(f"runtime-doi-mismatch-suspect: PDF embeds {doi} with title_coverage={v['title_coverage']}")
                ctx["review_item"] = {
                    "slug": slug, "doi": doi, "title": title, "path": str(dest),
                    "reason": v["reason"], "source_api": cand["source_api"], "source_url": u,
                }
                continue

            rejected_dir.mkdir(parents=True, exist_ok=True)
            os.replace(tmp_pdf, rejected_dir / f"{slug}.{re.sub(r'[^a-z0-9_-]+', '-', cand['source_api'])}.pdf")
            attempts.append(f"{cand['source_api']}: rejected ({v['reason']})")
            failure_classes.append("wrong-article" if "wrong-article" in v["reason"] else "truncated-no-eof")

        ctx["idx"] = idx
        return False

    def _run_phase1_item(item: dict[str, Any]) -> dict[str, Any] | None:
        doi = clean_doi(item.get("doi") or "")
        arxiv_id = extract_arxiv_id(item.get("arxiv_id")) or extract_arxiv_id(doi)
        known_url = item.get("known_oa_url")
        title_in = item.get("title") or ""
        authors_year = item.get("authors_year") or ""
        kind = item.get("kind") or "paper"
        doi_corrected_from = ""
        _probe_state.observations = []

        if doi and not args.force and not args.dry_run:
            receipt = state_store.get(doi.lower()) or {}
            slug = item.get("slug") or receipt.get("slug")
            target_dir = out_dir.parent / "books" if kind == "book" and out_dir.name == "papers" and (out_dir.parent / "books").is_dir() else out_dir
            if slug and Path(slug).name == slug:
                local = target_dir / f"{slug}.pdf"
                if (receipt.get("state") == "verified_main" and receipt.get("doi") == doi
                        and (not title_in or title_in == receipt.get("title"))
                        and Path(receipt.get("artifact_path") or "").resolve() == local.resolve()
                        and local.is_file() and sha256_file(local) == receipt.get("sha256")):
                    with state_lock:
                        existing.append({**item, "slug": slug, "title": title_in or receipt.get("title"),
                                         "pdf_path": str(local), "sha256": receipt["sha256"]})
                        if args.convert:
                            enqueue((local, {**receipt, **item, "slug": slug}))
                        if item.get("wanted_note"):
                            atomic_check_off_wanted(Path(item["wanted_note"]), slug, doi)
                    return None

        if args.hunter_only:
            meta: dict[str, Any] = {"doi": doi, "title": title_in, "year": item.get("year"), "venue": item.get("venue") or ""}
            cands: list[dict[str, Any]] = []
            if known_url and not is_unsafe_or_forbidden_url(known_url):
                cands.append({
                    "url": known_url, "source_api": "explicit-legal-url",
                    "priority": 5, "version": "author-or-repo", "license": "", "oa_status": "explicit", "headers": {},
                })
        else:
            meta, cands = discover_oa_candidates(
                doi=doi,
                email=email or None,
                known_url=known_url,
                arxiv_id=arxiv_id,
                title=title_in,
                authors_year=authors_year,
            )
            if not doi and meta.get("doi"):
                doi = meta["doi"]

        title = title_in or meta.get("title") or ""
        first_author = (authors_year or ((meta.get("authors") or ["anon"])[0])).split()[0]
        year = item.get("year") or meta.get("year")
        venue = item.get("venue") or meta.get("venue") or ""
        slug = item.get("slug") or slugify_paper(year, first_author, title or arxiv_id or doi)
        target_dir = (out_dir.parent / "books") if (kind == "book" and out_dir.name == "papers" and (out_dir.parent / "books").is_dir()) else out_dir
        item_ledger = target_dir / "_provenance.jsonl"
        pdf_path = target_dir / f"{slug}.pdf"

        # Stage 0.5: Safe DOI-vs-Title Preflight Cross-Check (flag & suggest; NEVER silent overwrite)
        if not args.hunter_only and doi and title_in and meta.get("doi_resolved_title"):
            is_mm, mm_detail = detect_doi_title_mismatch(
                title_in,
                authors_year,
                meta.get("doi_resolved_title", ""),
                meta.get("doi_resolved_authors"),
            )
            if is_mm:
                suggestion = resolve_suggested_doi_by_metadata(title_in, authors_year=authors_year, year=year, email=email)
                mm_rec = {
                    "slug": slug,
                    "supplied_doi": doi,
                    "supplied_doi_actual_title": mm_detail.get("doi_actual_title", ""),
                    "requested_title": title_in,
                    "title_coverage": mm_detail.get("title_coverage"),
                    "author_match": mm_detail.get("author_match"),
                    "suggested_doi": (suggestion or {}).get("doi", ""),
                    "suggested_venue": (suggestion or {}).get("venue", ""),
                    "suggested_year": (suggestion or {}).get("year"),
                    "accepted_correction": False,
                }
                print(
                    f"[MISMATCH] {slug}: supplied DOI {doi} resolves to '{mm_rec['supplied_doi_actual_title']}', "
                    f"NOT '{title_in}'. Suggested DOI: {mm_rec['suggested_doi'] or 'none'}",
                    file=sys.stderr,
                )
                if args.accept_doi_correction and suggestion and suggestion.get("doi"):
                    doi_corrected_from = doi
                    doi = suggestion["doi"]
                    mm_rec["accepted_correction"] = True
                    with state_lock:
                        doi_mismatches.append(mm_rec)
                    meta, cands = discover_oa_candidates(
                        doi=doi,
                        email=email or None,
                        known_url=known_url,
                        arxiv_id=arxiv_id,
                        title=title_in,
                        authors_year=authors_year,
                    )
                    venue = suggestion.get("venue") or meta.get("venue") or venue
                else:
                    state_key = doi.lower() if doi else slug.lower()
                    with state_lock:
                        doi_mismatches.append(mm_rec)
                        state_store.update(
                            state_key,
                            "doi_mismatch",
                            slug=slug,
                            doi=doi,
                            title=title_in,
                            detail=f"supplied DOI resolves to '{mm_rec['supplied_doi_actual_title']}'; suggested_doi={mm_rec['suggested_doi'] or 'none'}",
                            attempts=[f"doi-preflight-mismatch: {doi} -> '{mm_rec['supplied_doi_actual_title']}' (suggested: {mm_rec['suggested_doi'] or 'none'})"],
                        )
                        wanted.append({
                            "slug": slug,
                            "doi": doi,
                            "suggested_doi": mm_rec["suggested_doi"],
                            "suggested_venue": mm_rec["suggested_venue"],
                            "arxiv_id": arxiv_id or "",
                            "title": title_in,
                            "authors_year": authors_year,
                            "venue": venue,
                            "why_read": item.get("why_read") or "",
                            "failure_class": "doi_mismatch",
                            "waf_urls": [],
                            "si_paths": [],
                            "attempts": [f"DOI mismatch: {doi} resolves to '{mm_rec['supplied_doi_actual_title']}'; re-run with corrected DOI ({mm_rec['suggested_doi'] or 'verify manually'}) or --accept-doi-correction"],
                        })
                    return None

        state_key = doi.lower() if doi else slug.lower()

        if meta.get("is_retracted"):
            print(f"[WARN]  {slug} is flagged RETRACTED in OpenAlex!")

        if args.dry_run:
            top = ", ".join(f"{c['source_api']}(p{c['priority']})" for c in cands[:6]) or ("hunter-only" if args.hunter_only else "none")
            print(f"[DRY]   {slug} | doi={doi or arxiv_id or 'NONE'} | cands({len(cands)}): {top}")
            return None

        # Stage 0: Revalidate cached local PDF
        if pdf_path.exists() and not args.force:
            v = validate_pdf(pdf_path, title=title, doi=doi, authors_year=authors_year, year=year, kind=kind)
            if v["status"] == "verified":
                digest = v["sha256"]
                with state_lock:
                    state_store.update(state_key, "verified_main", slug=slug, doi=doi, title=title, artifact_path=str(pdf_path), sha256=digest)
                    if args.convert:
                        enqueue((pdf_path, {**item, **meta, "slug": slug, "title": title, "authors_year": authors_year, "venue": venue, "doi": doi}))
                    if item.get("wanted_note"):
                        atomic_check_off_wanted(Path(item["wanted_note"]), slug, doi)
                    existing.append({**item, **meta, "slug": slug, "pdf_path": str(pdf_path), "sha256": digest})
                print(f"[EXIST] {slug}.pdf verified ({v['pages']}p, role={v['role']}, sha256={digest[:12]})")
                return None
            if v["status"] == "verified-review":
                rev_dest = target_dir / f"{slug}-peer-review.pdf"
                if not rev_dest.exists():
                    shutil.move(str(pdf_path), str(rev_dest))
                else:
                    review_dir.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(pdf_path), str(review_dir / f"{slug}.cached-peer-review.pdf"))
                print(f"[REV]   Cached {slug}.pdf is standalone peer review; moved to {rev_dest.name} and continuing hunt for main article.")
            else:
                target_q = review_dir if v["status"] in ("needs-review", "verified-si") else rejected_dir
                target_q.mkdir(parents=True, exist_ok=True)
                shutil.move(str(pdf_path), str(target_q / f"{slug}.cached-invalid.pdf"))

        ctx: dict[str, Any] = {
            "item": item, "meta": meta, "slug": slug, "doi": doi, "arxiv_id": arxiv_id or "",
            "title": title, "authors_year": authors_year, "year": year, "venue": venue, "kind": kind,
            "doi_corrected_from": doi_corrected_from, "target_dir": target_dir, "item_ledger": item_ledger,
            "pdf_path": pdf_path, "state_key": state_key, "saved": False, "si_count": 0,
            "si_paths": [], "review_paths": [], "waf_urls": [], "review_item": None,
            "attempts": [], "failure_classes": [], "expanded_cands": list(cands),
            "tried_urls": set(), "idx": 0,
        }

        if ctx["expanded_cands"]:
            if _try_candidate_list(ctx, max_extra=28):
                return None

        # Stage 1.5 ("Block the URL, not the work"): Bounded Title+Author twin search after DOI cands fail
        if not args.hunter_only and not ctx["saved"] and doi and title and ctx["idx"] < 28:
            twins = discover_title_twin_candidates(title=title, authors_year=authors_year, year=year, exclude_doi=doi, email=email)
            added_twins = 0
            for tw in twins:
                if tw["url"] not in ctx["tried_urls"]:
                    ctx["expanded_cands"].append(tw)
                    added_twins += 1
            if added_twins:
                ctx["attempts"].append(f"title-twin-search: enqueued {added_twins} legal repository/AM candidates")
                if _try_candidate_list(ctx, max_extra=max(1, 28 - ctx["idx"])):
                    return None

        ctx["probes"] = _probe_state.observations
        return ctx

    # Phase 1: Parallel deterministic Stage 0-1.5
    p1_workers = max(1, min(args.workers, len(items)))
    unresolved: list[dict[str, Any]] = []
    if p1_workers == 1:
        for it in items:
            rem = _run_phase1_item(it)
            if rem is not None:
                unresolved.append(rem)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=p1_workers) as ex:
            for rem in ex.map(_run_phase1_item, items):
                if rem is not None:
                    unresolved.append(rem)

    if args.dry_run:
        return 0

    # Phase 2: Bounded, feasibility-ranked parallel DeepSeek repository hunter
    if unresolved and args.privacy != "private" and args.hunter in ("deepseek", "auto", "deepseek-api", "deepseek-deep"):
        def _hunter_feasibility_key(ctx: dict[str, Any]) -> tuple[int, int, int]:
            has_waf = 1 if ("waf-html" in ctx["failure_classes"] or ctx["waf_urls"]) else 0
            yr_val = int(ctx["year"]) if str(ctx.get("year") or "").isdigit() else 0
            recent_boost = 1 if yr_val >= 2008 else 0
            has_doi = 1 if ctx.get("doi") else 0
            return (has_waf, recent_boost, has_doi)

        eligible_indices: list[int] = []
        for idx_u, ctx in enumerate(unresolved):
            if ctx["saved"] or not ctx["title"]:
                continue
            if ctx.get("kind") == "book" and not args.hunt_books:
                ctx["attempts"].append("deepseek-hunter: skipped (non-OA monograph -> route to wanted.md)")
                continue
            eligible_indices.append(idx_u)

        eligible_indices.sort(key=lambda i: _hunter_feasibility_key(unresolved[i]), reverse=True)
        if args.hunter_max_items and args.hunter_max_items > 0 and len(eligible_indices) > args.hunter_max_items:
            for skipped_idx in eligible_indices[args.hunter_max_items :]:
                unresolved[skipped_idx]["attempts"].append(
                    f"deepseek-hunter: skipped (exceeded --hunter-max-items={args.hunter_max_items})"
                )
            eligible_indices = eligible_indices[: args.hunter_max_items]

        def _run_phase2_hunter(ctx: dict[str, Any]) -> dict[str, Any]:
            if ctx["saved"] or not ctx["title"]:
                return ctx
            hunt_kwargs: dict[str, Any] = {
                "title": ctx["title"],
                "authors_year": ctx["authors_year"],
                "doi": ctx["doi"],
                "timeout_sec": max(1, int(args.hunter_timeout)),
            }
            if args.hunter in ("deepseek-api", "deepseek-deep"):
                hunt_kwargs["mode"] = args.hunter
            h_urls = hunt_single_item_deepseek(**hunt_kwargs)
            if h_urls == ["__HUNTER_TIMEOUT__"]:
                ctx["attempts"].append(f"deepseek-hunter: timeout (batch_size=1, {args.hunter_timeout}s)")
                ctx["failure_classes"].append("timeout")
                return ctx
            if h_urls == ["__HUNTER_UNAVAILABLE__"]:
                ctx["attempts"].append("deepseek-hunter: unavailable (opencode binary not found)")
                return ctx
            if ctx["idx"] < len(ctx["expanded_cands"]):
                ctx["idx"] = len(ctx["expanded_cands"])
            added_hunt = 0
            for hu in h_urls:
                if hu not in ctx["tried_urls"]:
                    ctx["expanded_cands"].append({
                        "url": hu, "source_api": "deepseek-repo-hunter",
                        "priority": 75, "version": "acceptedVersion", "license": "", "oa_status": "green", "headers": {}, "from_twin_search": True,
                    })
                    added_hunt += 1
            if added_hunt:
                _try_candidate_list(ctx, max_extra=added_hunt + 4)
            return ctx

        if eligible_indices:
            h_workers = max(1, min(args.hunter_workers, len(eligible_indices)))
            if h_workers == 1:
                for idx_u in eligible_indices:
                    unresolved[idx_u] = _run_phase2_hunter(unresolved[idx_u])
            else:
                with concurrent.futures.ThreadPoolExecutor(max_workers=h_workers) as ex:
                    updated_subset = list(ex.map(lambda i: _run_phase2_hunter(unresolved[i]), eligible_indices))
                for idx_u, updated_ctx in zip(eligible_indices, updated_subset):
                    unresolved[idx_u] = updated_ctx

    # Finalize remaining unresolved items (JATS XML fallback + terminal state classification)
    for ctx in unresolved:
        if ctx["saved"]:
            continue
        meta = ctx["meta"]
        item = ctx["item"]
        slug = ctx["slug"]
        doi = ctx["doi"]
        arxiv_id = ctx["arxiv_id"]
        title = ctx["title"]
        authors_year = ctx["authors_year"]
        venue = ctx["venue"]
        target_dir = ctx["target_dir"]
        item_ledger = ctx["item_ledger"]
        state_key = ctx["state_key"]
        attempts = ctx["attempts"]
        failure_classes = ctx["failure_classes"]
        si_paths = ctx["si_paths"]
        review_paths = ctx["review_paths"]
        waf_urls = ctx["waf_urls"]
        review_item = ctx["review_item"]

        # JATS XML structured fallback
        if args.jats_fallback and meta.get("pmcid"):
            jres = fetch_jats_xml_markdown(
                meta["pmcid"],
                {**item, **meta, "title": title, "authors_year": authors_year, "venue": venue, "doi": doi},
                target_dir,
                slug,
                email=email,
            )
            if jres:
                rec = {
                    "slug": slug, "doi": doi, "pmcid": meta["pmcid"], "source_format": "jats_xml",
                    "is_retracted": meta.get("is_retracted", None), "retraction_status": meta.get("retraction_status", "unknown"),
                    "title": title, "authors_year": authors_year, "venue": venue,
                    "md_file": Path(jres["md_path"]).name, "xml_sha256": jres["xml_sha256"],
                    "sections": jres["sections"], "source_url": jres["source_url"], "source_api": "europepmc-jats-xml",
                    "oa_status": "gold/pmc", "version": "publishedVersion", "license": meta.get("epmc_license") or "pmc-oa",
                    "retrieval_status": "fetched_jats",
                    "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "redistribution_note": "Structured JATS XML (no physical PDF page anchors).",
                }
                append_provenance(item_ledger, rec)
                state_store.update(state_key, "fetched_jats", slug=slug, doi=doi, title=title, attempts=attempts, artifact_path=jres["md_path"], si_paths=si_paths, sha256=jres["xml_sha256"])
                print(f"[JATS]  {slug}.md <- europepmc-jats-xml ({jres['sections']} sections, {meta['pmcid']})")
                jats_saved.append(rec)
                continue

        probes = ctx.get("probes", [])
        attempts.extend(f"{host}: {outcome} (HTTP {status})" for host, outcome, status in probes)
        incomplete = {outcome for _, outcome, _ in probes} & {"deferred", "invalid_response", "blocked"}
        if review_item:
            needs_review.append(review_item)
            primary_state = "needs_review"
        elif incomplete or set(failure_classes) & {"timeout", "network", "rate-limited"}:
            st_name = "rate_limited" if "rate-limited" in failure_classes or any(st == 429 for _, _, st in probes) else "timeout_retryable"
            reason = ", ".join(sorted(incomplete)) or st_name
            st_rec = state_store.update(state_key, st_name, slug=slug, doi=doi, title=title, attempts=attempts, si_paths=si_paths, detail=reason)
            retry_pending.append(st_rec)
            print(f"[RETRY] {slug}: {reason} (attempt {st_rec['retry_count']})")
            continue
        elif "waf-html" in failure_classes:
            primary_state = "waf_blocked"
        elif "paywall-html" in failure_classes:
            primary_state = "paywalled_institutional"
        elif not doi and not arxiv_id and not item.get("known_oa_url"):
            primary_state = "no_doi"
        else:
            primary_state = "no_oa"

        state_store.update(state_key, primary_state, slug=slug, doi=doi, title=title, attempts=attempts, si_paths=si_paths)
        print(f"[WANT]  {slug} ({primary_state}) — doi={doi or arxiv_id} ({len(attempts)} attempts)")
        wanted.append({
            "slug": slug,
            "doi": doi,
            "arxiv_id": arxiv_id or "",
            "title": title or slug,
            "authors_year": authors_year,
            "venue": venue,
            "why_read": item.get("why_read") or "",
            "failure_class": primary_state,
            "waf_urls": waf_urls[:3],
            "si_paths": si_paths,
            "review_paths": review_paths,
            "attempts": attempts or ["no legal OA PDF URL returned across cascade + twin search"],
        })

    # Phase 3: Decoupled post-fetch PDF -> Markdown conversion (sequential to avoid PyMuPDF
    # thread-unsafety and ONNX/RapidOCR multi-session spin-wait CPU saturation)
    conversion_failures = []
    if converter is not None:
        converter.shutdown(wait=True)
        for path, job in conversion_jobs:
            try:
                if job.result():
                    continue
            except Exception as exc:
                print(f"[WARN] Conversion failed for {path.name}: {type(exc).__name__}", file=sys.stderr)
            conversion_failures.append(path.name)


    report_payload = {
        "schema_version": "lj-fetch-report/v4",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "summary": {
            "fetched_pdf": len(fetched),
            "saved_supplements": len(si_saved),
            "saved_peer_reviews": len(review_saved),
            "fetched_jats": len(jats_saved),
            "existing_verified": len(existing),
            "doi_mismatches": len(doi_mismatches),
            "needs_review": len(needs_review),
            "retry_pending": len(retry_pending),
            "wanted": len(wanted),
        },
        "fetched": fetched,
        "si_saved": si_saved,
        "review_saved": review_saved,
        "jats_saved": jats_saved,
        "doi_mismatches": doi_mismatches,
        "needs_review": needs_review,
        "conversion_failures": conversion_failures,
        "retry_pending": retry_pending,
        "wanted": wanted,
    }
    (acq_dir / "acquisition-report.json").write_text(json.dumps(report_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        from cli_runner import log_stage_telemetry  # noqa: E402
        log_stage_telemetry(
            acq_dir,
            stage="fetch-oa",
            engine=f"cascade+hunter({args.hunter})",
            model=f"workers={args.workers},max_hunt={args.hunter_max_items}",
            status="ok",
            elapsed_sec=time.monotonic() - t_fetch_start,
            items_count=len(fetched) + len(existing) + len(jats_saved),
        )
    except Exception:
        pass

    if args.wanted_out and wanted:
        wp = Path(args.wanted_out)
        wp.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "---",
            f"updated: {today}",
            "role: wanted-papers",
            "privacy: private",
            "---",
            "",
            f"# 待补全文文献清单（{today}）",
            "",
            f"以下文献已完成终态核验（未混入未重试的临时超时/429限流项），未能从公开合法渠道取得主文 PDF。请通过浏览器点击或机构图书馆 / Zotero 下载后运行 `lj-fetch/scripts/ingest_local.py` 自动核验入 `{out_dir}` 并勾销：",
            "",
        ]
        for w in wanted:
            doi_link = f"https://doi.org/{w['doi']}" if w["doi"] else (f"https://arxiv.org/abs/{w['arxiv_id']}" if w["arxiv_id"] else "(无 DOI)")
            lines.append(f"- [ ] **`{w['slug']}.pdf`** — {w['authors_year']} · *{w['title']}* ({w['venue']})")
            lines.append(f"  - DOI / 出版社直链：{doi_link}")
            if w.get("waf_urls"):
                lines.append(f"  - 浏览器直下（WAF/Anubis 人工点击）：{w['waf_urls'][0]}")
            if w.get("suggested_doi"):
                lines.append(f"  - 元数据勘误建议：原 DOI 指向他文，建议核对 `{w['suggested_doi']}`（{w.get('suggested_venue', '')}）")
            if w["why_read"]:
                lines.append(f"  - 用途：{w['why_read']}")
            if w["si_paths"]:
                lines.append(f"  - 已捕获独立补充材料：`{', '.join(Path(p).name for p in w['si_paths'])}`")
            if w.get("review_paths"):
                lines.append(f"  - 已捕获独立同行评审记录：`{', '.join(Path(p).name for p in w['review_paths'])}`")
            lines.append(f"  - 终态分类：`{w['failure_class']}` · 检索记录：`{'; '.join(w['attempts'][:3])}`")
        lines.append("")
        wp.write_text("\n".join(lines), encoding="utf-8")
        print(f"Wrote wanted list: {wp} ({len(wanted)} terminal items)")

    if args.open_waf and wanted:
        waf_links = [w["waf_urls"][0] for w in wanted if w.get("failure_class") == "waf_blocked" and w.get("waf_urls")][:10]
        for wu in waf_links:
            webbrowser.open_new_tab(wu)
    elif args.open_wanted and wanted:
        for w in [w for w in wanted if w.get("doi") or w.get("waf_urls")][:10]:
            webbrowser.open_new_tab((w.get("waf_urls") or [f"https://doi.org/{w['doi']}"])[0])

    print(
        f"\nSummary: fetched_pdf={len(fetched)}, si_saved={len(si_saved)}, review_saved={len(review_saved)}, fetched_jats={len(jats_saved)}, "
        f"existing={len(existing)}, doi_mismatches={len(doi_mismatches)}, needs_review={len(needs_review)}, retry_pending={len(retry_pending)}, wanted={len(wanted)}"
    )
    return 1 if conversion_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
