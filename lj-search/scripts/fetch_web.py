#!/usr/bin/env python3
"""Public web-page Markdown acquirer (`lj-search`, Python stdlib only).

Acquires non-PDF public essays, scholar interviews, WeChat public articles (`mp.weixin.qq.com`),
policy briefings, and NGO/government web pages (`kind == "web"` or explicit `--url`) as clean
YAML-frontmattered Markdown into `$LJ_CORPUS_DIR/../web/` (or `--out-dir`) plus `_provenance.jsonl`.

Uses direct `#js_content` HTML extraction for `mp.weixin.qq.com` (with an 8 MB raw HTML envelope
strictly scoped to `mp.weixin.qq.com`, vs. a 2 MB limit for all other domains), official DeepSeek
Fetch API (`POST /v1/tools/fetch`) when `DEEPSEEK_API_KEY` is set and authorized, and graceful
local `defuddle` CLI fallback.

Non-Negotiable Boundaries:
  - Strictly public non-PDF web pages ONLY: explicitly refuses `.pdf` URLs and PDF bytes (route
    PDFs to `fetch_oa.py` + `verify_pdf.py` to preserve binary verification & `<!-- pdf-pNNNN -->`
    anchors).
  - Enforces Privacy Gate 0 (`--privacy private` blocked), forbidden piracy domain blocklist,
    strict DNS-pinned public-IP validation (fail-closed on unvetted proxies and HTTPS downgrades),
    and honest refusal on verification walls (never bypass or fabricate).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import html as htmlmod
from html.parser import HTMLParser
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.policy import boundary, external_args, public_json, require_external
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SCRIPT_DIR), str(SHARED_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from corpus_schema import append_provenance, sha256_bytes, slugify_paper  # noqa: E402
from provider_tools import deepseek_fetch, has_deepseek_api_key, is_forbidden_url  # noqa: E402

from cpu_guard import recommended_io_workers
from file_cas import atomic_write, writer_lock
from fetch_oa import is_unsafe_or_forbidden_url, public_url_validator, redact_source_url
from transport import transport

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_MAX_HTML_BYTES = 2 * 1024 * 1024
WECHAT_MAX_HTML_BYTES = 8 * 1024 * 1024
WECHAT_HOST = "mp.weixin.qq.com"
_CST = dt.timezone(dt.timedelta(hours=8))

_MAX_TABLE_COLS = 32
_MAX_TABLE_ROWS = 500
_MAX_OUTPUT_CHARS = 2 * 1024 * 1024
_MAX_SCRIPT_CHARS = 512 * 1024
_MAX_LINK_CHARS = 4096
_MAX_CELL_CHARS = 4096
_FORBIDDEN_BIN_EXTS = frozenset({
    ".cmd", ".bat", ".ps1", ".vbs", ".js", ".jse", ".wsf", ".wsh", ".com", ".scr",
})

_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_BENCH_NET = ipaddress.ip_network("198.18.0.0/15")

_WIN_RESERVED_STEMS = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
    "com\u00b9", "com\u00b2", "com\u00b3",
    "lpt\u00b9", "lpt\u00b2", "lpt\u00b3",
})
_SENSITIVE_QUERY_KEYS = frozenset({
    "token", "access_token", "auth", "key", "api_key", "apikey",
    "sig", "signature", "sessdata", "bili_jct", "cookie",
    "pass_ticket", "exportkey", "chksm", "ticket", "secret",
})
_WECHAT_STATIC_HOSTS = frozenset({
    "mmbiz.qpic.cn",
    "mmbiz.qlogo.cn",
    "res.wx.qq.com",
    "wx.qlogo.cn",
    "mp.weixin.qq.com",
})
_VOID_HTML_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})
_SKIP_HTML_TAGS = frozenset({"script", "style", "noscript", "template", "svg", "iframe"})
_WECHAT_VERIFY_PHRASES = ("环境异常", "去验证", "滑块验证", "安全验证", "完成验证后即可继续访问")
_WECHAT_UNAVAILABLE_PHRASES = ("该内容已被发布者删除", "此内容因违规无法查看", "此内容发送失败无法查看")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _is_safe_portable_slug(slug: str) -> bool:
    if not slug or Path(slug).name != slug or "/" in slug or chr(92) in slug or slug in {".", ".."}:
        return False
    if not re.fullmatch(r"[\w.-]+", slug):
        return False
    stem = slug.split(".", 1)[0].lower()
    return stem not in _WIN_RESERVED_STEMS


def _yaml_quote(value: str) -> str:
    cleaned = _CTRL_CHARS_RE.sub("", value or "")
    cleaned = re.sub(r"[\r\n]+", " ", cleaned).strip()
    return '"' + cleaned.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _is_non_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if isinstance(ip, ipaddress.IPv4Address) and (ip in _CGNAT_NET or ip in _BENCH_NET):
            return True
        return bool(
            not ip.is_global
            or ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        )
    except ValueError:
        return True


def _has_ambient_proxy(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    proxies = urllib.request.getproxies()
    if scheme not in proxies and "all" not in proxies:
        return False
    return not urllib.request.proxy_bypass(host)


def _strict_public_addresses(url: str) -> tuple[str, ...]:
    """Return vetted global IP addresses for connection-time pinning; fail closed on proxies/errors."""
    clean_u = (url or "").strip()
    if not clean_u or is_forbidden_url(clean_u) or is_unsafe_or_forbidden_url(clean_u):
        return ()
    try:
        parsed = urllib.parse.urlsplit(clean_u)
        port = parsed.port
    except ValueError:
        return ()
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    if scheme not in ("http", "https") or not host or parsed.username is not None or parsed.password is not None:
        return ()
    if port not in (None, 80, 443):
        return ()
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith((".local", ".internal")):
        return ()
    if _has_ambient_proxy(clean_u):
        return ()
    try:
        ipaddress.ip_address(host)
        return () if _is_non_public_ip(host) else (host,)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, port or (443 if scheme == "https" else 80), type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return ()
    addrs = tuple(dict.fromkeys(str(i[4][0]) for i in infos if i[4]))
    if not addrs or any(_is_non_public_ip(a) for a in addrs):
        return ()
    return addrs


def is_wechat_article_url(url: str) -> bool:
    """Return True strictly for public `mp.weixin.qq.com` HTTP/HTTPS URLs."""
    if not url:
        return False
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        port = parsed.port
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if port not in (None, 80, 443):
        return False
    return (parsed.hostname or "").lower().rstrip(".") == WECHAT_HOST


def max_html_bytes_for_url(url: str) -> int:
    """Allow an 8 MB raw HTML envelope for `mp.weixin.qq.com` ONLY; 2 MB for all other domains."""
    return WECHAT_MAX_HTML_BYTES if is_wechat_article_url(url) else DEFAULT_MAX_HTML_BYTES


def default_web_dir() -> str:
    env_papers = os.environ.get("LJ_PAPERS_DIR", "").strip()
    if env_papers:
        p = Path(env_papers)
        if p.name.lower() == "papers":
            return str(p.parent / "web")
    return str(Path.cwd() / "web")


def _is_pdf_url(url: str) -> bool:
    low = (url or "").lower().split("?", 1)[0]
    return low.endswith(".pdf") or "/pdfdirect/" in low or "/bitstreams/" in low


def _interstitial_markdown(content):
    heading = re.sub(r"^[# >]+\s*", "", content.lstrip().split("\n", 1)[0]).lower()
    return any(heading.startswith(text) for text in (
        "just a moment", "making sure you're not a bot", "verify you are human",
        "captcha verification", "slider verification", "access denied",
        "滑块验证", "安全验证", "环境异常", "去验证"))


def _bounded_decompress(raw: bytes, encoding: str, limit: int) -> bytes | None:
    """Decompress strictly supported encodings (`identity`, `gzip`, `deflate`) with completeness & size checks."""
    enc = (encoding or "").strip().lower()
    if not enc or enc == "identity":
        return raw if len(raw) <= limit else None
    if enc not in ("gzip", "deflate"):
        return None
    wbits = (16 + zlib.MAX_WBITS) if enc == "gzip" else zlib.MAX_WBITS
    remaining = raw
    out = bytearray()
    try:
        while remaining:
            dec = zlib.decompressobj(wbits)
            room = limit - len(out) + 1
            chunk = dec.decompress(remaining, room)
            out.extend(chunk)
            if len(out) > limit or dec.unconsumed_tail:
                return None
            tail = dec.flush(limit - len(out) + 1)
            out.extend(tail)
            if len(out) > limit:
                return None
            if not dec.eof:
                return None
            if enc == "gzip" and dec.unused_data:
                remaining = dec.unused_data
                continue
            if dec.unused_data:
                return None
            break
    except zlib.error:
        return None
    return bytes(out) if len(out) <= limit else None


def _decode_html_bytes(raw: bytes, content_type: str = "") -> str:
    m = re.search(r"charset=([^\s;\"']+)", content_type or "", re.I)
    if not m:
        head = raw[:4096].decode("ascii", errors="ignore")
        m = re.search(r"<meta[^>]+charset=[\"']?([A-Za-z0-9._-]+)", head, re.I)
    enc = (m.group(1).strip() if m else "utf-8") or "utf-8"
    try:
        return raw.decode(enc, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _has_sensitive_query(url: str) -> bool:
    try:
        q = urllib.parse.urlsplit(url).query
    except ValueError:
        return True
    if not q:
        return False
    for k, _ in urllib.parse.parse_qsl(q, keep_blank_values=True):
        if k.strip().lower() in _SENSITIVE_QUERY_KEYS:
            return True
    return False


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _make_pinned_conn_factory(base_cls, addresses: tuple[str, ...]):
    def _factory(host, **kwargs):
        conn = base_cls(host, **kwargs)

        def _connect_pinned(target, timeout, source_address=None):
            last_err: OSError | None = None
            for addr in addresses:
                try:
                    return socket.create_connection((addr, target[1]), timeout, source_address)
                except OSError as exc:
                    last_err = exc
            assert last_err is not None
            raise last_err

        conn._create_connection = _connect_pinned
        return conn

    return _factory


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, addresses: tuple[str, ...]):
        super().__init__()
        self._addresses = addresses

    def http_open(self, req):
        if req.has_proxy() or not self._addresses:
            raise ValueError("blocked unpinned or proxied HTTP request")
        return self.do_open(_make_pinned_conn_factory(http.client.HTTPConnection, self._addresses), req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, addresses: tuple[str, ...]):
        super().__init__(context=ssl.create_default_context())
        self._addresses = addresses

    def https_open(self, req):
        if req.has_proxy() or not self._addresses:
            raise ValueError("blocked unpinned or proxied HTTPS request")
        return self.do_open(
            _make_pinned_conn_factory(http.client.HTTPSConnection, self._addresses),
            req,
            context=self._context,
        )


def _set_stream_deadline_timeout(stream: Any, remaining: float) -> None:
    """Update underlying socket timeout to enforce wall-clock deadline across trickle reads."""
    t_val = max(0.05, float(remaining))
    for attr_chain in (("fp", "raw", "_sock"), ("raw", "_sock"), ("_sock",)):
        obj = stream
        for attr in attr_chain:
            obj = getattr(obj, attr, None)
            if obj is None:
                break
        if obj is not None and hasattr(obj, "settimeout"):
            try:
                obj.settimeout(t_val)
                return
            except OSError:
                return


def _open_pinned_hop(url: str, headers: dict[str, str], timeout: float, addresses: tuple[str, ...]):
    """Open one non-following, DNS-pinned stdlib HTTP/HTTPS connection (zero proxy, zero HTTP/2)."""
    req = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _PinnedHTTPHandler(addresses),
        _PinnedHTTPSHandler(addresses),
        _NoRedirectHandler(),
    )
    try:
        resp = opener.open(req, timeout=timeout)
        return int(getattr(resp, "status", 200)), resp.headers, resp
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.headers, exc


def _fetch_raw_html(url: str, *, timeout: int = 35, max_bytes: int | None = None, max_redirects: int = 6) -> dict[str, Any]:
    """Fetch bounded raw HTML via dedicated DNS-pinned stdlib HTTP/HTTPS hops.

    Enforces 8 MB ONLY for `mp.weixin.qq.com` (pinning every redirect hop to `mp.weixin.qq.com`
    under that elevated envelope) and a strict 2 MB limit for all other domains. Refuses
    monotonic HTTPS downgrades, unvetted proxies, query-credential redirects, unknown encodings,
    and disguised PDFs.
    """
    clean_u = urllib.parse.urldefrag((url or "").strip()).url
    if not clean_u or is_forbidden_url(clean_u) or is_unsafe_or_forbidden_url(clean_u):
        return {"ok": False, "status": "blocked", "http_status": 0, "html": "", "final_url": clean_u, "bytes": 0, "source_sha256": "", "error": "forbidden or invalid URL"}
    if redact_source_url(clean_u) != clean_u or _has_sensitive_query(clean_u):
        return {"ok": False, "status": "blocked", "http_status": 0, "html": "", "final_url": redact_source_url(clean_u), "bytes": 0, "source_sha256": "", "error": "URL contains credential or sensitive query parameters"}

    domain_cap = max_html_bytes_for_url(clean_u)
    limit = domain_cap if max_bytes is None else min(int(max_bytes), domain_cap)
    wechat_only_envelope = limit > DEFAULT_MAX_HTML_BYTES
    seen_https = urllib.parse.urlsplit(clean_u).scheme.lower() == "https"
    outgoing = {
        "User-Agent": BROWSER_UA,
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "identity",
    }
    deadline = time.monotonic() + timeout
    current = clean_u

    for _ in range(max_redirects + 1):
        current = urllib.parse.urldefrag(current.strip()).url
        parsed = urllib.parse.urlsplit(current)
        scheme = parsed.scheme.lower()
        if seen_https and scheme != "https":
            return {"ok": False, "status": "blocked", "http_status": 0, "html": "", "final_url": redact_source_url(current), "bytes": 0, "source_sha256": "", "error": "blocked HTTPS downgrade redirect"}
        if scheme == "https":
            seen_https = True
        if redact_source_url(current) != current or _has_sensitive_query(current):
            return {"ok": False, "status": "blocked", "http_status": 0, "html": "", "final_url": redact_source_url(current), "bytes": 0, "source_sha256": "", "error": "blocked credential-bearing redirect"}
        if wechat_only_envelope and not is_wechat_article_url(current):
            return {"ok": False, "status": "blocked", "http_status": 0, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": "forbidden-redirect"}
        addrs = _strict_public_addresses(current)
        if not addrs:
            return {"ok": False, "status": "blocked", "http_status": 0, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": "blocked non-public or proxied destination"}
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {"ok": False, "status": "failed", "http_status": 0, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": "timeout"}

        try:
            with transport().pace(current, timeout=remaining):
                status, hdrs, stream = _open_pinned_hop(current, outgoing, remaining, addrs)
                with stream:
                    hdrs = hdrs or {}
                    if status in (301, 302, 303, 307, 308) and hdrs.get("Location"):
                        target = urllib.parse.urljoin(current, str(hdrs.get("Location")).strip())
                        next_hop = urllib.parse.urlsplit(target)
                        if (parsed.scheme, parsed.netloc) != (next_hop.scheme, next_hop.netloc):
                            outgoing = {
                                k: v for k, v in outgoing.items()
                                if k.lower() in {"user-agent", "accept", "accept-language", "accept-encoding"}
                            }
                        current = target
                        continue
                    if status in (403, 429):
                        return {"ok": False, "status": "blocked", "http_status": status, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": f"HTTP {status} denied"}
                    if status != 200:
                        return {"ok": False, "status": "failed", "http_status": status, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": f"HTTP {status or 'error'}"}
                    ctype = str(hdrs.get("Content-Type") or "")
                    if "application/pdf" in ctype.lower() or _is_pdf_url(current):
                        return {"ok": False, "status": "skipped_pdf", "http_status": 200, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": "PDF URLs must use fetch_oa.py + verify_pdf.py"}
                    clen = str(hdrs.get("Content-Length") or "").strip()
                    if clen.isdigit() and int(clen) > limit:
                        return {"ok": False, "status": "failed", "http_status": 200, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": f"HTML response exceeds {limit} byte limit"}
                    buf = bytearray()
                    while True:
                        rem_read = deadline - time.monotonic()
                        if rem_read <= 0:
                            return {"ok": False, "status": "failed", "http_status": 0, "html": "", "final_url": current, "bytes": len(buf), "source_sha256": "", "error": "timeout"}
                        _set_stream_deadline_timeout(stream, rem_read)
                        chunk = stream.read(min(65536, limit - len(buf) + 1))
                        if not chunk:
                            break
                        buf.extend(chunk)
                        if len(buf) > limit:
                            return {"ok": False, "status": "failed", "http_status": 200, "html": "", "final_url": current, "bytes": len(buf), "source_sha256": "", "error": f"HTML response exceeds {limit} byte limit"}
                    raw = bytes(buf)
                    enc = str(hdrs.get("Content-Encoding") or "")
                    if clen.isdigit() and not enc and len(raw) != int(clen):
                        return {"ok": False, "status": "failed", "http_status": 200, "html": "", "final_url": current, "bytes": len(raw), "source_sha256": "", "error": "incomplete transfer"}
                    decoded_bytes = _bounded_decompress(raw, enc, limit)
                    if decoded_bytes is None or len(decoded_bytes) > limit:
                        return {"ok": False, "status": "failed", "http_status": 200, "html": "", "final_url": current, "bytes": len(raw), "source_sha256": "", "error": f"HTML response exceeds {limit} byte limit or unsupported/truncated encoding"}
                    if decoded_bytes.lstrip()[:5] == b"%PDF-":
                        return {"ok": False, "status": "skipped_pdf", "http_status": 200, "html": "", "final_url": current, "bytes": len(decoded_bytes), "source_sha256": "", "error": "PDF bytes must use fetch_oa.py + verify_pdf.py"}
                    html_text = _decode_html_bytes(decoded_bytes, ctype)
                    return {
                        "ok": True,
                        "status": "ok",
                        "http_status": 200,
                        "html": html_text,
                        "final_url": current,
                        "bytes": len(decoded_bytes),
                        "source_sha256": sha256_bytes(decoded_bytes),
                        "error": "",
                    }
        except TimeoutError:
            return {"ok": False, "status": "failed", "http_status": 0, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": "timeout"}
        except ValueError as exc:
            return {"ok": False, "status": "blocked", "http_status": 0, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": str(exc)[:160]}
        except (ssl.SSLError, urllib.error.URLError, OSError, http.client.HTTPException):
            return {"ok": False, "status": "failed", "http_status": 0, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": "network"}

    return {"ok": False, "status": "blocked", "http_status": 0, "html": "", "final_url": current, "bytes": 0, "source_sha256": "", "error": "forbidden-redirect"}


def _clean_text_inline(text: str) -> str:
    txt = htmlmod.unescape(text or "")
    txt = _CTRL_CHARS_RE.sub("", txt).replace("\u200b", "").replace("\ufeff", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", txt)


def _normalize_markdown(text: str) -> str:
    text = _CTRL_CHARS_RE.sub("", (text or "").replace("\r\n", "\n").replace("\r", "\n"))
    text = text.replace("\u200b", "").replace("\ufeff", "")
    lines = [ln.rstrip() for ln in text.split("\n")]
    out = "\n".join(lines)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def _sanitize_public_link(url: str, base_url: str = "") -> str:
    """Validate and sanitize an external HTTP/HTTPS link; drop credentials, secrets, fragments, and piracy."""
    raw = (url or "").strip()
    if not raw or raw.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
        return ""
    try:
        full = urllib.parse.urljoin(base_url, raw) if base_url else raw
        full = urllib.parse.urldefrag(full).url
        parsed = urllib.parse.urlsplit(full)
        _ = parsed.port
    except ValueError:
        return ""
    if parsed.scheme.lower() not in ("http", "https"):
        return ""
    if parsed.username is not None or parsed.password is not None:
        return ""
    if is_forbidden_url(full) or is_unsafe_or_forbidden_url(full):
        return ""
    if redact_source_url(full) != full:
        return ""
    if parsed.query:
        for k, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
            if k.strip().lower() in _SENSITIVE_QUERY_KEYS:
                return ""
    return full


def _is_upstream_reference_url(url: str) -> bool:
    clean = _sanitize_public_link(url)
    if not clean:
        return False
    host = (urllib.parse.urlsplit(clean).hostname or "").lower().rstrip(".")
    return bool(host) and host not in _WECHAT_STATIC_HOSTS


def _extract_js_var(script_text: str, var_name: str) -> str:
    patterns = (
        rf'\b(?:var|let|const|window\.)\s*{re.escape(var_name)}\s*=\s*(?:htmlDecode|JsDecode)\(\s*["\']([^"\']{{1,1024}})["\']\s*\)',
        rf'\b(?:var|let|const|window\.)\s*{re.escape(var_name)}\s*=\s*["\']([^"\']{{0,1024}})["\']',
    )
    for pat in patterns:
        m = re.search(pat, script_text)
        if m and m.group(1).strip():
            val = m.group(1).replace("\\x26", "&").replace("\\x2f", "/").replace("\\/", "/")
            return _clean_text_inline(val).strip()
    return ""


def _parse_wechat_publish_time(script_text: str) -> tuple[int | None, str, str, int | None]:
    """Extract and validate WeChat publish timestamp (`ct` epoch in CST +08:00, or calendar-checked date)."""
    ct_patterns = (
        r'\bvar\s+ct\s*=\s*["\']?(\d{9,11})["\']?',
        r'\bcreate_time\s*[:=]\s*(?:JsDecode\()?["\']?(\d{9,11})["\']?\)?',
        r'"ct"\s*:\s*["\']?(\d{9,11})["\']?',
    )
    for pat in ct_patterns:
        m = re.search(pat, script_text)
        if m:
            try:
                ct_int = int(m.group(1))
                if 1262304000 <= ct_int <= 4102444800:
                    published_dt = dt.datetime.fromtimestamp(ct_int, tz=_CST)
                    return ct_int, published_dt.replace(microsecond=0).isoformat(), published_dt.date().isoformat(), published_dt.year
            except (ValueError, OSError, OverflowError):
                pass
    m_date = re.search(r'\bpublish_time\s*=\s*["\'](\d{4}-\d{2}-\d{2})', script_text)
    if m_date:
        date_str = m_date.group(1)
        try:
            d = dt.date.fromisoformat(date_str)
            return None, d.isoformat(), d.isoformat(), d.year
        except ValueError:
            return None, "", "", None
    return None, "", "", None


def _escape_md_text(text: str) -> str:
    return (
        text.replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def _format_md_link(label: str, href: str) -> str:
    safe_label = re.sub(r"\s+", " ", label).strip().replace("[", "\\[").replace("]", "\\]")
    safe_href = href.replace(" ", "%20")
    if "(" in safe_href or ")" in safe_href:
        safe_href = f"<{safe_href}>"
    if safe_label and safe_label != href:
        return f"[{safe_label}]({safe_href})"
    return safe_href


class _HtmlDocumentParser(HTMLParser):
    """Single-pass, bounded HTML-to-Markdown + metadata + structural wall detector."""

    def __init__(self, *, target_id: str = "", base_url: str = "", max_chars: int = _MAX_OUTPUT_CHARS):
        super().__init__(convert_charrefs=True)
        self.target_id = target_id
        self.base_url = base_url
        self.max_chars = max_chars
        self.found_target = not bool(target_id)
        self._in_target = not bool(target_id)
        self._target_tag_stack: list[str] = []
        self._skip_stack: list[str] = []
        self._in_pre = False
        self._pre_buf: list[str] = []
        self._in_code = False
        self._blockquote_depth = 0
        self._list_stack: list[tuple[str, int]] = []
        self._link_stack: list[tuple[str, list[str]]] = []
        self._table_rows: list[list[str]] = []
        self._current_row: list[str] | None = None
        self._current_cell: list[str] | None = None
        self._out: list[str] = []
        self._out_chars = 0
        self.truncated = False
        self.image_count = 0
        self.links: list[str] = []
        self._seen_links: set[str] = set()

        # Single-pass document metadata & structural wall signals
        self.meta_props: dict[str, str] = {}
        self.meta_names: dict[str, str] = {}
        self._cap_title = False
        self.title_chunks: list[str] = []
        self._cap_h1 = False
        self.h1_chunks: list[str] = []
        self._cap_js_name = False
        self.js_name_chunks: list[str] = []
        self._cap_script = False
        self._script_chars = 0
        self.script_chunks: list[str] = []
        self._cap_weui_msg = False
        self.weui_msg_chunks: list[str] = []
        self.has_verify_control = False
        self.target_hidden = False

    def _emit(self, text: str) -> None:
        if not text or self._out_chars >= self.max_chars:
            if text and self._out_chars >= self.max_chars:
                self.truncated = True
            return
        if self._link_stack:
            buf = self._link_stack[-1][1]
            cur = sum(len(x) for x in buf)
            room = min(_MAX_LINK_CHARS - cur, self.max_chars - self._out_chars)
            if room <= 0:
                self.truncated = True
                return
            if len(text) > room:
                text = text[:room]
                self.truncated = True
            buf.append(text)
            return
        if self._current_cell is not None:
            cur = sum(len(x) for x in self._current_cell)
            room = min(_MAX_CELL_CHARS - cur, self.max_chars - self._out_chars)
            if room <= 0:
                self.truncated = True
                return
            if len(text) > room:
                text = text[:room]
                self.truncated = True
            self._current_cell.append(text)
            return
        room = self.max_chars - self._out_chars
        if len(text) > room:
            text = text[:room]
            self.truncated = True
        self._out.append(text)
        self._out_chars += len(text)

    def _emit_block_break(self) -> None:
        if self._link_stack or self._current_cell is not None:
            return
        prefix = "> " * self._blockquote_depth if self._blockquote_depth else ""
        if self._out and not self._out[-1].endswith("\n\n"):
            if self._out[-1].endswith("\n"):
                self._emit(f"{prefix}\n" if prefix else "\n")
            else:
                self._emit(f"\n\n{prefix}" if prefix else "\n\n")

    def _record_link(self, raw_href: str) -> str:
        clean = _sanitize_public_link(raw_href, base_url=self.base_url)
        if clean and clean not in self._seen_links:
            self._seen_links.add(clean)
            self.links.append(clean)
        return clean

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        el_id = attr_map.get("id", "").strip()
        el_cls = attr_map.get("class", "").lower()

        # Global single-pass metadata & structural wall capture
        if t == "meta":
            prop = attr_map.get("property", "").strip().lower()
            name = attr_map.get("name", "").strip().lower()
            content = _clean_text_inline(attr_map.get("content", "")).strip()
            if prop and content and prop not in self.meta_props:
                self.meta_props[prop] = content
            if name and content and name not in self.meta_names:
                self.meta_names[name] = content
        elif t == "title" and not self._in_target:
            self._cap_title = True
        elif t == "h1" and el_id == "activity-name":
            self._cap_h1 = True
        elif t == "a" and el_id == "js_name":
            self._cap_js_name = True
        elif t == "script":
            self._cap_script = True
            src = attr_map.get("src", "").lower()
            if "wappoc_appmsgcaptcha" in src or "secitptpage/verify" in src:
                self.has_verify_control = True

        if el_id == "js_verify":
            self.has_verify_control = True
        if t in ("form", "a"):
            target_attr = (attr_map.get("action") or attr_map.get("href") or "").lower()
            if "secitptpage/verify" in target_attr or "wappoc_appmsgcaptcha" in target_attr:
                self.has_verify_control = True
        if "weui-msg__title" in el_cls or "weui-msg__desc" in el_cls:
            self._cap_weui_msg = True

        # Target container entry
        if not self._in_target:
            if self.target_id and el_id == self.target_id:
                self.found_target = True
                self._in_target = True
                self._target_tag_stack = [t]
                style_val = attr_map.get("style", "").replace(" ", "").lower()
                if "display:none" in style_val:
                    self.target_hidden = True
            return

        if t not in _VOID_HTML_TAGS:
            self._target_tag_stack.append(t)

        if self._skip_stack:
            if t not in _VOID_HTML_TAGS:
                self._skip_stack.append(t)
            return
        if t in _SKIP_HTML_TAGS:
            if t not in _VOID_HTML_TAGS:
                self._skip_stack.append(t)
            return

        if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            lvl = min(6, int(t[1]) + 1)
            self._emit_block_break()
            self._emit("#" * lvl + " ")
        elif t in ("p", "div", "section", "article", "header", "footer"):
            self._emit_block_break()
        elif t == "br":
            self._emit("\n" + ("> " * self._blockquote_depth if self._blockquote_depth else ""))
        elif t == "hr":
            self._emit_block_break()
            self._emit("---\n\n")
        elif t == "blockquote":
            self._emit_block_break()
            self._blockquote_depth += 1
            self._emit("> " * self._blockquote_depth)
        elif t == "ul":
            self._emit_block_break()
            self._list_stack.append(("ul", 0))
        elif t == "ol":
            self._emit_block_break()
            self._list_stack.append(("ol", 0))
        elif t == "li":
            indent = "  " * max(0, len(self._list_stack) - 1)
            if self._list_stack and self._list_stack[-1][0] == "ol":
                kind, idx = self._list_stack[-1]
                self._list_stack[-1] = (kind, idx + 1)
                bullet = f"{idx + 1}. "
            else:
                bullet = "- "
            if self._out and not self._out[-1].endswith("\n"):
                self._emit("\n")
            self._emit(f"{indent}{bullet}")
        elif t == "pre":
            self._emit_block_break()
            self._in_pre = True
            self._pre_buf = []
        elif t == "code" and not self._in_pre:
            self._in_code = True
            self._emit("`")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t in ("em", "i"):
            self._emit("*")
        elif t == "a":
            href = self._record_link(attr_map.get("href", ""))
            self._link_stack.append((href, []))
        elif t == "table":
            self._emit_block_break()
            self._table_rows = []
        elif t == "tr":
            self._current_row = []
        elif t in ("th", "td"):
            self._current_cell = []
        elif t == "img":
            has_src = bool((attr_map.get("data-src") or attr_map.get("src") or "").strip())
            alt = _clean_text_inline(attr_map.get("alt", "")).strip()
            if has_src or alt:
                self.image_count += 1
            if alt and len(alt) >= 2:
                self._emit(f" [Image: {_escape_md_text(alt)}] ")
            elif has_src:
                self._emit(" [Image] ")

    def _flush_open_link(self) -> None:
        if not self._link_stack:
            return
        href, buf = self._link_stack.pop()
        label = re.sub(r"\s+", " ", "".join(buf)).strip()
        if href:
            self._emit(_format_md_link(label, href))
        elif label:
            self._emit(label)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._cap_title = False
        elif t == "h1":
            self._cap_h1 = False
        elif t == "a":
            self._cap_js_name = False
        elif t == "script":
            self._cap_script = False
        if t in ("div", "h2", "p", "span") and self._cap_weui_msg:
            self._cap_weui_msg = False

        if not self._in_target:
            return

        if self._skip_stack:
            if t in self._skip_stack:
                while self._skip_stack and self._skip_stack[-1] != t:
                    self._skip_stack.pop()
                if self._skip_stack:
                    self._skip_stack.pop()
            if t in self._target_tag_stack:
                while len(self._target_tag_stack) > 1 and self._target_tag_stack[-1] != t:
                    self._target_tag_stack.pop()
                if self._target_tag_stack[-1] == t:
                    self._target_tag_stack.pop()
                if not self._target_tag_stack:
                    self._in_target = False
            return

        if t == "a" and self._link_stack:
            self._flush_open_link()
        elif t in ("th", "td") and self._current_cell is not None:
            cell_txt = re.sub(r"\s+", " ", "".join(self._current_cell)).strip().replace("|", "\\|")
            self._current_cell = None
            if self._current_row is not None:
                if len(self._current_row) < _MAX_TABLE_COLS:
                    self._current_row.append(cell_txt)
                else:
                    self.truncated = True
        elif t == "tr" and self._current_row is not None:
            if any(c for c in self._current_row):
                if len(self._table_rows) < _MAX_TABLE_ROWS:
                    self._table_rows.append(self._current_row)
                else:
                    self.truncated = True
            self._current_row = None
        elif t == "table" and self._table_rows:
            cols = min(_MAX_TABLE_COLS, max(len(r) for r in self._table_rows))
            lines = []
            for idx, row in enumerate(self._table_rows):
                padded = row[:cols] + [""] * max(0, cols - len(row))
                lines.append("| " + " | ".join(padded) + " |")
                if idx == 0:
                    lines.append("| " + " | ".join(["---"] * cols) + " |")
            self._table_rows = []
            self._emit("\n".join(lines) + "\n\n")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t in ("em", "i"):
            self._emit("*")
        elif t == "code" and self._in_code:
            self._in_code = False
            self._emit("`")
        elif t == "pre" and self._in_pre:
            self._flush_pre_block()
        elif t == "blockquote" and self._blockquote_depth > 0:
            self._blockquote_depth -= 1
            self._emit_block_break()
        elif t in ("ul", "ol") and self._list_stack:
            self._list_stack.pop()
            self._emit_block_break()
        elif t in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "section", "article"):
            self._emit_block_break()

        if t not in _VOID_HTML_TAGS and self._target_tag_stack:
            if t in self._target_tag_stack:
                # Pop back to the matching open tag; flush any unclosed <a> popped along the way
                while self._target_tag_stack and self._target_tag_stack[-1] != t:
                    popped = self._target_tag_stack.pop()
                    if popped == "a" and self._link_stack:
                        self._flush_open_link()
                if self._target_tag_stack:
                    popped = self._target_tag_stack.pop()
                    if popped == "a" and self._link_stack:
                        self._flush_open_link()
                if not self._target_tag_stack:
                    self._in_target = False

    def _flush_pre_block(self) -> None:
        self._in_pre = False
        code_txt = _CTRL_CHARS_RE.sub("", "".join(self._pre_buf)).strip("\r\n")
        self._pre_buf = []
        if not code_txt:
            return
        max_ticks = max((len(m.group(0)) for m in re.finditer(r"`+", code_txt)), default=2)
        fence = "`" * max(3, max_ticks + 1)
        self._emit(f"{fence}\n{code_txt}\n{fence}\n\n")

    def handle_data(self, data: str) -> None:
        if self._cap_title:
            self.title_chunks.append(data)
        if self._cap_h1:
            self.h1_chunks.append(data)
        if self._cap_js_name:
            self.js_name_chunks.append(data)
        if self._cap_weui_msg:
            self.weui_msg_chunks.append(data)
        if self._cap_script and self._script_chars < _MAX_SCRIPT_CHARS:
            take = data[: _MAX_SCRIPT_CHARS - self._script_chars]
            self.script_chunks.append(take)
            self._script_chars += len(take)

        if not self._in_target or self._skip_stack:
            return
        if self._in_pre:
            cur_pre = sum(len(x) for x in self._pre_buf)
            room = self.max_chars - self._out_chars - cur_pre
            if room <= 0:
                self.truncated = True
                return
            if len(data) > room:
                self._pre_buf.append(data[:room])
                self.truncated = True
                return
            self._pre_buf.append(data)
            return
        cleaned = _CTRL_CHARS_RE.sub("", data).replace("\u200b", "").replace("\ufeff", "").replace("\xa0", " ")
        cleaned = re.sub(r"[ \t\r\n]+", " ", cleaned)
        if not cleaned.strip():
            if self._out and not self._out[-1].endswith((" ", "\n")):
                self._emit(" ")
            return
        self._emit(cleaned if self._in_code else _escape_md_text(cleaned))

    def markdown(self) -> str:
        if self._in_pre:
            self._flush_pre_block()
        while self._link_stack:
            self._flush_open_link()
        raw = "".join(self._out)
        raw = re.sub(r"\*\*\s*\*\*", "", raw)
        raw = re.sub(r"(?<!\*)\*\s+\*(?!\*)", "", raw)
        return _normalize_markdown(raw)


def extract_wechat_article(html_text: str, source_url: str = "") -> dict[str, Any]:
    """Extract metadata, `#js_content` Markdown, and sanitized upstream links from WeChat HTML.

    Uses structural HTML signals to distinguish verification walls, deleted/removed articles, and
    unsupported layouts without relying on arbitrary text-length cutoffs. Fails closed with
    `status="blocked"` without bypassing or fabricating content.
    """
    raw = html_text or ""
    parser = _HtmlDocumentParser(target_id="js_content", base_url=source_url)
    parser.feed(raw)
    parser.close()

    page_title_tag = _clean_text_inline("".join(parser.title_chunks)).strip()
    weui_msg = _clean_text_inline("".join(parser.weui_msg_chunks)).strip()
    script_text = "\n".join(parser.script_chunks)

    if not parser.found_target:
        if parser.has_verify_control or any(p in weui_msg for p in _WECHAT_VERIFY_PHRASES) or any(p in page_title_tag for p in ("环境异常", "去验证", "滑块验证", "安全验证", "验证")):
            return {"ok": False, "status": "blocked", "block_reason": "verification_wall", "error": "WeChat verification wall detected (missing js_content)"}
        if any(p in weui_msg for p in _WECHAT_UNAVAILABLE_PHRASES) or any(p in raw for p in _WECHAT_UNAVAILABLE_PHRASES):
            return {"ok": False, "status": "blocked", "block_reason": "article_unavailable", "error": "WeChat article unavailable or deleted"}
        if any(p in raw for p in _WECHAT_VERIFY_PHRASES):
            return {"ok": False, "status": "blocked", "block_reason": "verification_wall", "error": "WeChat verification wall detected (missing js_content)"}
        return {"ok": False, "status": "blocked", "block_reason": "unsupported_layout", "error": "WeChat page missing js_content (unsupported layout)"}

    body_md = parser.markdown()
    if parser.truncated:
        return {"ok": False, "status": "failed", "error": "extracted Markdown exceeded output size limit"}
    if parser.has_verify_control and not body_md:
        return {"ok": False, "status": "blocked", "block_reason": "verification_wall", "error": "WeChat verification wall detected"}
    if not body_md and parser.image_count == 0:
        if any(p in weui_msg for p in _WECHAT_UNAVAILABLE_PHRASES):
            return {"ok": False, "status": "blocked", "block_reason": "article_unavailable", "error": "WeChat article unavailable or deleted"}
        return {"ok": False, "status": "blocked", "block_reason": "verification_wall", "error": "WeChat js_content is empty"}

    if _interstitial_markdown(body_md):
        return {"ok": False, "status": "blocked", "block_reason": "verification_wall", "error": "WeChat verification wall detected inside js_content"}
    if parser.has_verify_control and (parser.target_hidden or any(p in weui_msg for p in _WECHAT_VERIFY_PHRASES)):
        return {"ok": False, "status": "blocked", "block_reason": "verification_wall", "error": "WeChat verification wall overlay detected"}

    title = (
        parser.meta_props.get("og:title")
        or parser.meta_names.get("twitter:title")
        or _extract_js_var(script_text, "msg_title")
        or _clean_text_inline("".join(parser.h1_chunks)).strip()
        or page_title_tag
    )
    nickname = (
        _extract_js_var(script_text, "nickname")
        or _clean_text_inline("".join(parser.js_name_chunks)).strip()
        or parser.meta_props.get("og:site_name", "")
    )
    author = parser.meta_names.get("author") or _extract_js_var(script_text, "author")
    ct_int, published_at, published_date, published_year = _parse_wechat_publish_time(script_text)

    raw_msg_source = _extract_js_var(script_text, "msg_source_url")
    msg_source_url = _sanitize_public_link(raw_msg_source) if _is_upstream_reference_url(raw_msg_source) else ""

    upstream_links: list[str] = []
    seen_up: set[str] = set()

    def _add_upstream(candidate: str) -> None:
        cu = _sanitize_public_link((candidate or "").strip().rstrip(".,;)\"'>"))
        if cu and cu not in seen_up and _is_upstream_reference_url(cu):
            seen_up.add(cu)
            upstream_links.append(cu)

    if msg_source_url:
        _add_upstream(msg_source_url)
    for lnk in parser.links:
        _add_upstream(lnk)
    for bare in re.findall(r"https?://[^\s\"'<>\]\)]+", body_md):
        _add_upstream(bare)

    final_md = body_md
    if msg_source_url and msg_source_url not in final_md:
        final_md = f"{final_md}\n\n## Upstream Reference Links\n\n- Original source: {msg_source_url}"

    return {
        "ok": True,
        "status": "ok",
        "title": title,
        "nickname": nickname,
        "author": author,
        "ct": ct_int,
        "published_at": published_at,
        "published_date": published_date,
        "published_year": published_year,
        "msg_source_url": msg_source_url,
        "upstream_links": upstream_links,
        "content": final_md,
        "error": "",
    }


def _extract_generic_html_markdown(html_text: str, source_url: str = "") -> tuple[str, str, bool]:
    body_m = re.search(r"<body\b[^>]*>(.*)</body>", html_text or "", re.I | re.S)
    head_parser = _HtmlDocumentParser(target_id="", base_url=source_url)
    head_parser.feed((html_text or "")[:65536])
    head_parser.close()
    title = head_parser.meta_props.get("og:title") or _clean_text_inline("".join(head_parser.title_chunks)).strip()
    body_parser = _HtmlDocumentParser(target_id="", base_url=source_url)
    body_parser.feed(body_m.group(1) if body_m else (html_text or ""))
    body_parser.close()
    return title, body_parser.markdown(), body_parser.truncated


def _is_trusted_native_bin(path_str: str | None) -> str | None:
    if not path_str:
        return None
    resolved = Path(path_str).resolve()
    if not resolved.is_absolute() or not resolved.is_file():
        return None
    if resolved.suffix.lower() in _FORBIDDEN_BIN_EXTS:
        return None
    return str(resolved)


def _resolve_defuddle_command() -> list[str] | None:
    """Resolve `defuddle` safely without ever executing a Windows `.cmd`/`.bat` wrapper.

    Supports native binaries, Unix npm `.js` symlink targets (invoked directly via `node`), and
    Windows npm `.cmd` shims (by parsing their `node_modules/.../*.js` entrypoint and invoking
    `node` directly with `shell=False`).
    """
    node_bin = _is_trusted_native_bin(shutil.which("node") or shutil.which("node.exe"))
    cand = shutil.which("defuddle") or shutil.which("defuddle.exe") or shutil.which("defuddle.cmd")
    if not cand:
        return None
    raw_path = Path(cand).resolve()
    if not raw_path.is_file():
        return None
    suf = raw_path.suffix.lower()
    if suf not in _FORBIDDEN_BIN_EXTS:
        return [str(raw_path)]
    if suf == ".js" and node_bin:
        return [node_bin, str(raw_path)]
    if suf == ".cmd" and node_bin:
        try:
            shim_txt = raw_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return None
        m = re.search(r'"%dp0%[\\/](node_modules[\\/][^"\r\n]+\.(?:c?js|mjs))"', shim_txt, re.I)
        if m:
            js_target = (raw_path.parent / m.group(1).replace("\\", "/")).resolve()
            if js_target.is_file() and js_target.is_relative_to(raw_path.parent):
                return [node_bin, str(js_target)]
    return None


def _fetch_via_defuddle(url: str, timeout: int = 40) -> tuple[bool, str, str, str]:
    cmd_prefix = _resolve_defuddle_command()
    if not cmd_prefix:
        return False, "", "", "defuddle CLI not found (unverified batch wrappers are refused)"
    try:
        proc = subprocess.run(
            [*cmd_prefix, "parse", "--md", "--", url],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            stdin=subprocess.DEVNULL,
        )
        txt = (proc.stdout or "").strip()
        if proc.returncode == 0 and len(txt) >= 80:
            title_m = re.search(r"^#\s+(.+)$", txt, re.M)
            return True, (title_m.group(1).strip() if title_m else ""), txt, ""
        return False, "", "", f"defuddle_exit_{proc.returncode}"
    except Exception:
        return False, "", "", "defuddle_exec_error"


def fetch_web_item(
    *,
    url: str,
    out_dir: Path,
    slug: str = "",
    title_hint: str = "",
    authors_year: str = "",
    year: int | None = None,
    backend: str = "auto",
    overwrite: bool = False,
    expected_sha256: str = "missing",
    timeout: int = 35,
) -> dict[str, Any]:
    clean_u = urllib.parse.urldefrag((url or "").strip()).url
    if not clean_u or is_forbidden_url(clean_u) or is_unsafe_or_forbidden_url(clean_u):
        return {"url": "", "status": "blocked", "error": "forbidden or invalid URL"}
    if redact_source_url(clean_u) != clean_u:
        return {"url": redact_source_url(clean_u), "status": "blocked", "error": "URL contains credential fields"}
    if _is_pdf_url(clean_u):
        return {"url": clean_u, "status": "skipped_pdf", "error": "PDF URLs must use fetch_oa.py + verify_pdf.py"}

    if slug and not _is_safe_portable_slug(slug):
        return {"url": clean_u, "status": "blocked", "error": "invalid or reserved slug"}

    used_backend = ""
    title = title_hint.strip()
    content = ""
    err = ""
    final_url = clean_u
    source_sha256 = ""
    wechat_meta: dict[str, Any] = {}

    denied = False
    if is_wechat_article_url(clean_u):
        if backend == "deepseek":
            return {"url": clean_u, "status": "blocked", "error": "WeChat public articles require local direct extraction; refusing external deepseek backend"}
        raw_res = _fetch_raw_html(clean_u, timeout=timeout)
        if raw_res["status"] == "skipped_pdf":
            return {"url": clean_u, "status": "skipped_pdf", "error": raw_res["error"]}
        if not raw_res["ok"]:
            return {"url": clean_u, "status": raw_res["status"], "error": raw_res["error"]}
        final_url = raw_res["final_url"]
        source_sha256 = raw_res["source_sha256"]
        wx = extract_wechat_article(raw_res["html"], source_url=final_url)
        if not wx["ok"]:
            return {"url": clean_u, "status": wx["status"], "block_reason": wx.get("block_reason", ""), "error": wx["error"]}
        used_backend = "wechat-direct-html"
        title = wx["title"] or title
        content = wx["content"]
        wechat_meta = wx
        if not authors_year:
            byline = " / ".join(dict.fromkeys(p for p in (wx.get("nickname"), wx.get("author")) if p))
            if byline and wx.get("published_year"):
                authors_year = f"{byline} ({wx['published_year']})"
            elif byline:
                authors_year = byline
        if year is None and wx.get("published_year"):
            year = wx["published_year"]
    elif backend == "direct":
        raw_res = _fetch_raw_html(clean_u, timeout=timeout)
        if raw_res["status"] == "skipped_pdf":
            return {"url": clean_u, "status": "skipped_pdf", "error": raw_res["error"]}
        if not raw_res["ok"]:
            return {"url": clean_u, "status": raw_res["status"], "error": raw_res["error"]}
        final_url = raw_res["final_url"]
        source_sha256 = raw_res["source_sha256"]
        if is_wechat_article_url(final_url):
            wx = extract_wechat_article(raw_res["html"], source_url=final_url)
            if not wx["ok"]:
                return {"url": clean_u, "status": wx["status"], "block_reason": wx.get("block_reason", ""), "error": wx["error"]}
            used_backend = "wechat-direct-html"
            title = wx["title"] or title
            content = wx["content"]
            wechat_meta = wx
        else:
            g_title, g_md, g_trunc = _extract_generic_html_markdown(raw_res["html"], source_url=final_url)
            if g_trunc:
                return {"url": clean_u, "status": "failed", "error": "extracted Markdown exceeded output size limit"}
            if _interstitial_markdown(g_md):
                return {"url": clean_u, "status": "blocked", "error": "interstitial or verification wall detected"}
            if len(g_md) >= 80:
                used_backend = "direct-html"
                title = g_title or title
                content = g_md
            else:
                err = "no extractable Markdown content"

    if not content and backend in ("auto", "deepseek") and has_deepseek_api_key():
        with transport().pace(clean_u, interval=.35, timeout=timeout):
            res = deepseek_fetch(clean_u, timeout=timeout, retries=2)
        denied = res.get("http_status") in (403, 429) or _interstitial_markdown(res.get("content") or "")
        if not denied and res["ok"] and len((res.get("content") or "").strip()) >= 80:
            used_backend = "deepseek-fetch-api"
            title = res.get("title") or title
            content = res["content"].strip()
        else:
            err = res.get("error") or res.get("status") or "deepseek fetch failed"

    if not content and not denied and backend in ("auto", "defuddle") and public_url_validator(clean_u):
        with transport().pace(clean_u, interval=.35, timeout=timeout):
            ok_d, d_title, d_md, d_err = _fetch_via_defuddle(clean_u, timeout=timeout)
        if ok_d and _interstitial_markdown(d_md):
            denied = True
            err = "interstitial or verification wall detected"
        elif ok_d:
            used_backend = "defuddle-cli"
            title = d_title or title
            content = d_md
        else:
            err = err or d_err

    if not content:
        if denied:
            return {"url": clean_u, "status": "blocked", "error": err or "blocked by interstitial or HTTP denial"}
        return {"url": clean_u, "status": "failed", "error": err or "no extractable Markdown content"}

    host = urllib.parse.urlparse(final_url).netloc
    eff_slug = (slug or slugify_paper(year, host.split(".")[0] if host else "web", title or clean_u)).strip()
    if not _is_safe_portable_slug(eff_slug):
        eff_slug = f"web-{sha256_bytes(clean_u.encode('utf-8'))[:12]}"
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / f"{eff_slug}.md"

    today = dt.date.today().isoformat()
    fm_lines = [
        "---",
        f"slug: {_yaml_quote(eff_slug)}",
        "kind: web",
        f"title: {_yaml_quote(title or eff_slug)}",
        f"source_url: {_yaml_quote(final_url)}",
        f"source_host: {_yaml_quote(host)}",
        f"authors_year: {_yaml_quote(authors_year)}",
    ]
    if wechat_meta.get("nickname"):
        fm_lines.append(f"account_name: {_yaml_quote(wechat_meta['nickname'])}")
    if wechat_meta.get("author"):
        fm_lines.append(f"author: {_yaml_quote(wechat_meta['author'])}")
    if wechat_meta.get("published_at"):
        fm_lines.append(f"published_at: {_yaml_quote(wechat_meta['published_at'])}")
    if wechat_meta.get("ct") is not None:
        fm_lines.append(f"published_ct: {int(wechat_meta['ct'])}")
    if wechat_meta.get("msg_source_url"):
        fm_lines.append(f"upstream_source_url: {_yaml_quote(wechat_meta['msg_source_url'])}")
    if source_sha256:
        fm_lines.append(f"source_sha256: {_yaml_quote(source_sha256)}")
    fm_lines.extend([
        f"fetched_via: {used_backend}",
        "licence_scope: personal-research-only",
        f"created: {today}",
        f"updated: {today}",
        "---",
    ])
    safe_heading = _escape_md_text(_clean_text_inline(title or eff_slug)).strip()
    header_lines = [
        "",
        f"# {safe_heading}",
        "",
        f"> Source: {final_url}  ",
    ]
    if wechat_meta.get("nickname") or wechat_meta.get("published_date"):
        meta_bits = []
        if wechat_meta.get("nickname"):
            meta_bits.append(f"Account: {wechat_meta['nickname']}")
        if wechat_meta.get("author") and wechat_meta.get("author") != wechat_meta.get("nickname"):
            meta_bits.append(f"Author: {wechat_meta['author']}")
        if wechat_meta.get("published_date"):
            meta_bits.append(f"Published: {wechat_meta['published_date']}")
        header_lines.append(f"> {' · '.join(meta_bits)}  ")
    header_lines.extend([
        f"> Fetched via `{used_backend}` on `{today}`.",
        "",
        content,
        "",
    ])
    doc = "\n".join(fm_lines + header_lines)
    raw_bytes = doc.encode("utf-8")
    processor_map = {
        "deepseek-fetch-api": "deepseek-fetch-api",
        "wechat-direct-html": "local-wechat-html",
        "direct-html": "local-direct-html",
    }
    prov_record: dict[str, Any] = {
        "ts": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "slug": eff_slug,
        "kind": "web",
        "title": title or eff_slug,
        "source_url": final_url,
        "source_api": used_backend,
        "md_file": md_path.name,
        "sha256": sha256_bytes(raw_bytes),
        "bytes": len(raw_bytes),
        "licence_scope": "personal-research-only",
        "permitted_processor": processor_map.get(used_backend, "local-defuddle"),
        "status": "extracted-web" if used_backend in ("wechat-direct-html", "direct-html") else "verified-web",
    }
    if source_sha256:
        prov_record["source_sha256"] = source_sha256
    if wechat_meta:
        prov_record["account_name"] = wechat_meta.get("nickname") or ""
        prov_record["published_at"] = wechat_meta.get("published_at") or ""
        prov_record["upstream_links_count"] = len(wechat_meta.get("upstream_links") or [])
    with writer_lock(md_path):
        if md_path.exists() and not overwrite:
            return {"url": clean_u, "slug": eff_slug, "status": "skipped_exists", "path": str(md_path)}
        try:
            atomic_write(md_path, raw_bytes, expected_sha256 if overwrite else "missing")
        except RuntimeError:
            return {"status": "conflict", "code": 409}
        append_provenance(out_dir / "_provenance.jsonl", prov_record)
    result_obj: dict[str, Any] = {
        "url": final_url,
        "slug": eff_slug,
        "status": "ok",
        "backend": used_backend,
        "path": str(md_path),
        "chars": len(content),
    }
    if wechat_meta:
        result_obj["upstream_links"] = wechat_meta.get("upstream_links") or []
        result_obj["published_at"] = wechat_meta.get("published_at") or ""
    return result_obj


@boundary
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Acquire public non-PDF web essays/interviews as clean Markdown (`lj-search`).")
    ap.add_argument("--url", action="append", default=[], help="Public HTTP/HTTPS URL to fetch (repeatable)")
    ap.add_argument("--manifest", default="", help="Optional lj-search manifest.json (processes items where kind == 'web')")
    ap.add_argument("--out-dir", default=default_web_dir(), help="Target web corpus directory (default: $LJ_PAPERS_DIR/../web or ./web)")
    ap.add_argument("--backend", choices=["auto", "deepseek", "defuddle", "direct"], default="defuddle", help="Fetcher (mp.weixin.qq.com uses direct #js_content HTML by default; external provider requires --allow-agent)")
    ap.add_argument("--timeout", type=int, default=35, help="Per-URL timeout in seconds (default: 35)")
    ap.add_argument("--overwrite", action="store_true", help="Replace one reviewed web extract")
    ap.add_argument("--expected-sha256", help="Digest captured at review time for --overwrite")
    ap.add_argument("--workers", type=int, default=min(6, recommended_io_workers()))
    external_args(ap, agents=True)
    args = ap.parse_args(argv)
    if args.workers < 1:
        ap.error("--workers must be positive")

    require_external(args, agent=args.backend in {"auto", "deepseek"})

    tasks: list[dict[str, Any]] = []
    for u in args.url or []:
        if u.strip():
            tasks.append({"url": u.strip()})
    if args.manifest:
        raw = public_json(Path(args.manifest).read_bytes())
        rows = raw if isinstance(raw, list) else raw.get("papers", [])
        for r in rows:
            if isinstance(r, dict) and (r.get("kind") or "").lower() == "web":
                u = (r.get("known_oa_url") or r.get("source_url") or r.get("url") or "").strip()
                if u:
                    tasks.append({
                        "url": u,
                        "slug": r.get("slug") or "",
                        "title_hint": r.get("title") or "",
                        "authors_year": r.get("authors_year") or "",
                        "year": r.get("year"),
                    })

    if not tasks:
        ap.error("Provide --url <https://...> and/or --manifest <manifest.json> with kind=='web' items.")

    if args.overwrite and (len(tasks) != 1 or not re.fullmatch("[0-9a-f]{64}", args.expected_sha256 or "")):
        ap.error("--overwrite requires one destination and its reviewed --expected-sha256")
    out_dir = Path(args.out_dir)

    def fetch(t):
        if is_unsafe_or_forbidden_url(t["url"]):
            return {"url": "", "status": "blocked", "error": "forbidden or invalid URL"}
        try:
            # Streaming backends (`wechat` / `direct`) own pacing inside `transport().download_stream`;
            # non-streaming backends (`deepseek` / `defuddle`) pace inside `fetch_web_item`.
            return fetch_web_item(
                **t,
                out_dir=out_dir,
                backend=args.backend,
                overwrite=args.overwrite,
                expected_sha256=args.expected_sha256,
                timeout=args.timeout,
            )
        except TimeoutError:
            return {"url": redact_source_url(t["url"]), "status": "failed", "error": "host pacing timeout"}

    with ThreadPoolExecutor(max_workers=min(args.workers, len(tasks))) as workers:
        results = list(workers.map(fetch, tasks))
    print(json.dumps({"out_dir": str(out_dir), "results": results}, ensure_ascii=False, indent=2))
    ok_cnt = sum(1 for r in results if r["status"] in ("ok", "skipped_exists"))
    if any(r["status"] == "conflict" for r in results):
        return 49
    return 0 if ok_cnt == len(results) else 11 if ok_cnt else 1


if __name__ == "__main__":
    raise SystemExit(main())
