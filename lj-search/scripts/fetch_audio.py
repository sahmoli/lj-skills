#!/usr/bin/env python3
"""Legal public podcast/lecture resolver & local GPU ASR pipeline (`lj-search` v1.1).

Resolves public captions (YouTube, Bilibili via optional `bilibili-cli` / `yt-dlp`) or public audio
(Bilibili public audio via optional `yt-dlp`, Xiaoyuzhou og:audio/CDN, Apple iTunes API ->
RSS enclosure, direct RSS/audio URL, or local audio file), downloads cleanly, runs local GPU
`faster-whisper` ASR with anti-hallucination filtering & CJK punctuation normalization, emits
timecode-anchored Markdown (`<!-- audio-tHH:MM:SS -->`) + `.txt` + `.srt` + `.segments.jsonl`,
and logs normalized records to `_provenance.jsonl`.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import html as htmlmod
import http.client
import ipaddress
import json
import math
import os
import re
import shutil
import site
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.policy import boundary, external_args, require_external
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SCRIPT_DIR), str(SHARED_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from corpus_schema import append_provenance, normalize_title_key, sha256_file  # noqa: E402
from cpu_guard import apply_cpu_guard, recommended_num_threads
from _lj.store import atomic_write, copy_frozen, digest_or_missing, report_conflicts
from _lj.jsonio import loads

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

HALLUCINATION_RE = re.compile(
    r"(请使用规范的中文标点|请不吝点赞|明镜与点点|字幕由.{0,16}提供|字幕志愿者|"
    r"Amara\.org|以下是普通话播客|节目中提到的名字有|感谢收看|订阅本频道|谢谢观看|"
    r"Subscribe\s+to\s+the\s+channel|Thanks\s+for\s+watching)",
    re.IGNORECASE,
)


def default_transcripts_dir() -> str:
    env_dir = os.environ.get("LJ_TRANSCRIPTS_DIR", "").strip()
    if env_dir:
        return env_dir
    return str(Path.cwd() / "transcripts")


BILIBILI_HOSTS = frozenset({"bilibili.com", "www.bilibili.com", "m.bilibili.com"})
B23_HOSTS = frozenset({"b23.tv"})
_BVID_RE = re.compile(r"^BV1[1-9A-HJ-NP-Za-km-z]{9}$")
_FORBIDDEN_BIN_EXTS = frozenset({
    ".cmd", ".bat", ".ps1", ".vbs", ".js", ".jse", ".wsf", ".wsh", ".com", ".scr",
})
_WIN_RESERVED_STEMS = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
    "com\u00b9", "com\u00b2", "com\u00b3",
    "lpt\u00b9", "lpt\u00b2", "lpt\u00b3",
})
_ALLOWED_BILI_ERROR_CODES = frozenset({
    "bili_unavailable", "not_authenticated", "not_found", "rate_limited",
    "network_error", "invalid_input", "upstream_error", "internal_error",
    "invalid_json", "no_subtitles", "timeout", "exec_error", "bili_failed",
    "invalid_bvid", "bvid_mismatch", "output_limit", "skipped_multipart",
})
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_BENCH_NET = ipaddress.ip_network("198.18.0.0/15")
_MAX_CLI_OUTPUT_BYTES = 16 * 1024 * 1024
_MAX_SUBTITLE_FILE_BYTES = 8 * 1024 * 1024
_MAX_YTDLP_AUDIO_BYTES = 260 * 1024 * 1024
_CREDENTIAL_SANITIZE_RE = re.compile(
    r"(SESSDATA|bili_jct|DedeUserID|DedeUserID__ckMd5|buvid3|ac_time_value|cookie|authorization|bearer|token)"
    r"(\s*[:=]\s*|\s+)[^\s;,&'\"\}]+",
    re.IGNORECASE,
)


def _is_safe_portable_slug(slug: str) -> bool:
    if not slug or not re.fullmatch(r"[\w-]+", slug):
        return False
    stem = slug.split(".", 1)[0].lower()
    return stem not in _WIN_RESERVED_STEMS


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


def is_unsafe_url(url: str, resolve_dns: bool = False) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme.lower() not in ("http", "https"):
            return True
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port  # validates numeric port
        if (
            parsed.username is not None
            or parsed.password is not None
            or not host
            or host in ("localhost", "127.0.0.1", "::1")
            or host.endswith((".local", ".internal"))
        ):
            return True
        try:
            ipaddress.ip_address(host)
            return _is_non_public_ip(host)
        except ValueError:
            if resolve_dns:
                try:
                    infos = socket.getaddrinfo(host, port or (443 if parsed.scheme.lower() == "https" else 80), type=socket.SOCK_STREAM)
                    return (not infos) or any(i[4] and _is_non_public_ip(str(i[4][0])) for i in infos)
                except OSError:
                    return True
        return False
    except Exception:
        return True


def format_timecode(sec: float) -> str:
    s_int = max(0, int(sec))
    h = s_int // 3600
    m = (s_int % 3600) // 60
    s = s_int % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def format_srt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    whole = int(sec)
    ms = int(round((sec - whole) * 1000))
    if ms >= 1000:
        whole += 1
        ms -= 1000
    h = whole // 3600
    m = (whole % 3600) // 60
    s = whole % 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def clean_cjk_punctuation(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"(?<=[\u4e00-\u9fff]),(?=[\u4e00-\u9fff\"'“”‘’])", "，", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff])\?(?=[\u4e00-\u9fff\"'“”‘’]?)", "？", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff])!(?=[\u4e00-\u9fff\"'“”‘’]?)", "！", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff]):(?=[\u4e00-\u9fff\"'“”‘’])", "：", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff]);(?=[\u4e00-\u9fff\"'“”‘’])", "；", t)
    t = re.sub(r"\s{2,}", " ", t)
    return t.strip()


def is_hallucination_segment(text: str, glossary_terms: list[str] | None = None) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if HALLUCINATION_RE.search(t):
        return True
    # Prompt-echo guard: segment consists almost entirely of concatenated glossary terms
    if glossary_terms and len(glossary_terms) >= 3:
        hits = sum(1 for g in glossary_terms if g and g in t)
        if hits >= 3 and len(t) <= sum(len(g) for g in glossary_terms) + 20:
            return True
    # Decoder repetition loop: short clause repeated 3+ times dominating segment
    parts = [p.strip() for p in re.split(r"[，。！？、,.!?]+", t) if len(p.strip()) >= 3]
    if len(parts) >= 3:
        top_clause, count = collections.Counter(parts).most_common(1)[0]
        if count >= 3 and count >= len(parts) - 1:
            return True
    return False


def apply_term_replacements(text: str, replace_map: dict[str, str] | None) -> str:
    if not replace_map:
        return text
    out = text
    for wrong, right in replace_map.items():
        if wrong:
            out = out.replace(wrong, right)
    return out


def extract_youtube_id(url: str) -> str | None:
    if not url:
        return None
    m = re.search(r"(?:youtube\.com/watch\?[^#\s]*v=|youtu\.be/|youtube\.com/shorts/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def extract_bilibili_bvid(url: str) -> str | None:
    """Extract a validated Bilibili BV ID from an official bilibili.com video URL."""
    if not url:
        return None
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if port not in (None, 80, 443):
        return None
    host = (parsed.hostname or "").lower().rstrip(".")
    if host not in BILIBILI_HOSTS:
        return None
    m = re.match(r"^/video/(BV1[1-9A-HJ-NP-Za-km-z]{9})(?:/|$)", parsed.path or "")
    if not m:
        return None
    bvid = m.group(1)
    return bvid if _BVID_RE.fullmatch(bvid) else None


def _extract_bilibili_part(url: str) -> int | None:
    qs = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query, keep_blank_values=True)
    if "p" not in qs:
        return None
    vals = qs["p"]
    if len(vals) != 1:
        raise ValueError("duplicate Bilibili part parameter")
    raw_p = (vals[0] or "").strip()
    if not raw_p.isdigit():
        raise ValueError("invalid Bilibili part parameter")
    p_val = int(raw_p)
    if not (1 <= p_val <= 9999):
        raise ValueError("out-of-range Bilibili part parameter")
    return p_val


def canonical_bilibili_url(bvid: str, part: int | None = None) -> str:
    if not _BVID_RE.fullmatch(bvid or ""):
        raise ValueError("invalid Bilibili BV identifier")
    if part is not None and part > 1:
        return f"https://www.bilibili.com/video/{bvid}?p={int(part)}"
    return f"https://www.bilibili.com/video/{bvid}"


_SENSITIVE_QUERY_KEYS = frozenset({
    "token", "access_token", "auth", "key", "api_key", "apikey",
    "sig", "signature", "sessdata", "bili_jct", "cookie",
    "pass_ticket", "exportkey", "chksm", "ticket", "secret",
})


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


def is_b23_short_url(url: str) -> bool:
    """Return True strictly for public b23.tv short URLs without credentials, sensitive queries, or odd ports."""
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
    if _has_sensitive_query(url):
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    return host in B23_HOSTS and bool((parsed.path or "").strip("/"))


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _resolve_public_addresses(url: str) -> tuple[str, ...]:
    """Validate URL safety, reject unvetted proxies, and return public IPs for DNS pinning."""
    if is_unsafe_url(url, resolve_dns=False):
        raise ValueError("blocked non-public redirect hop")
    if _has_ambient_proxy(url):
        raise ValueError("blocked unvetted proxy route for redirect hop")
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        ipaddress.ip_address(host)
        if _is_non_public_ip(host):
            raise ValueError("blocked non-public redirect hop")
        return (host,)
    except ValueError as exc:
        if "blocked non-public" in str(exc):
            raise
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("DNS resolution failed for redirect hop") from exc
    addrs = tuple(dict.fromkeys(str(i[4][0]) for i in infos if i[4]))
    if not addrs or any(_is_non_public_ip(a) for a in addrs):
        raise ValueError("blocked non-public redirect hop")
    return addrs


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
            raise ValueError("blocked unpinned or proxied redirect hop")
        return self.do_open(_make_pinned_conn_factory(http.client.HTTPConnection, self._addresses), req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, addresses: tuple[str, ...]):
        super().__init__()
        self._addresses = addresses

    def https_open(self, req):
        if req.has_proxy() or not self._addresses:
            raise ValueError("blocked unpinned or proxied redirect hop")
        return self.do_open(
            _make_pinned_conn_factory(http.client.HTTPSConnection, self._addresses),
            req,
            context=self._context,
        )


def _probe_redirect_once(url: str, timeout: int = 15) -> tuple[int, str]:
    """Perform a single non-following, DNS-pinned HTTP probe on a validated public URL."""
    addrs = _resolve_public_addresses(url)
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _PinnedHTTPHandler(addrs),
        _PinnedHTTPSHandler(addrs),
        _NoRedirectHandler(),
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200))
            location = (resp.headers.get("Location") or "") if getattr(resp, "headers", None) else ""
            return status, location
    except urllib.error.HTTPError as exc:
        with exc:
            location = (exc.headers.get("Location") or "") if exc.headers else ""
            return int(exc.code), location


def expand_b23_url(url: str, timeout: int = 15, max_redirects: int = 5) -> str:
    """Safely expand a `b23.tv` short link, strictly requiring a public HTTPS `bilibili.com` target."""
    clean_u = (url or "").strip()
    if not is_b23_short_url(clean_u) or is_unsafe_url(clean_u, resolve_dns=True):
        raise ValueError("blocked or invalid b23.tv short URL")
    if _has_ambient_proxy(clean_u):
        raise ValueError("blocked unvetted proxy route for b23.tv redirect")
    require_https = urllib.parse.urlsplit(clean_u).scheme.lower() == "https"
    current = clean_u
    for _ in range(max_redirects):
        status, location = _probe_redirect_once(current, timeout=timeout)
        if status not in (301, 302, 303, 307, 308) or not location.strip():
            break
        target = urllib.parse.urljoin(current, location.strip())
        try:
            parsed = urllib.parse.urlsplit(target)
            port = parsed.port
        except ValueError as exc:
            raise ValueError("blocked malformed b23.tv redirect destination") from exc
        if parsed.username is not None or parsed.password is not None or _has_sensitive_query(target):
            raise ValueError("blocked credential-bearing b23.tv redirect destination")
        if is_unsafe_url(target, resolve_dns=True):
            raise ValueError("blocked non-public b23.tv redirect destination")
        target_scheme = parsed.scheme.lower()
        target_host = (parsed.hostname or "").lower().rstrip(".")
        if target_host in BILIBILI_HOSTS:
            if target_scheme != "https" or port not in (None, 443):
                raise ValueError("blocked non-HTTPS bilibili.com redirect destination")
            bvid = extract_bilibili_bvid(target)
            if bvid:
                return canonical_bilibili_url(bvid, _extract_bilibili_part(target))
            require_https = True
            current = target
            continue
        if target_host in B23_HOSTS:
            if require_https and target_scheme != "https":
                raise ValueError("blocked HTTPS downgrade on b23.tv redirect hop")
            if target_scheme not in ("http", "https") or port not in (None, 80, 443):
                raise ValueError("blocked unsafe b23.tv redirect hop")
            if target_scheme == "https":
                require_https = True
            current = target
            continue
        raise ValueError("blocked non-Bilibili b23.tv redirect destination")
    raise ValueError("blocked or unresolved b23.tv redirect destination")


def _sanitize_cli_error(msg: str) -> str:
    cleaned = _CREDENTIAL_SANITIZE_RE.sub(r"\1=[REDACTED]", msg or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:200]


def _is_trusted_executable(path: Path) -> bool:
    if not path.is_absolute() or not path.is_file():
        return False
    if path.suffix.lower() in _FORBIDDEN_BIN_EXTS:
        return False
    return True


def _resolve_optional_bin(env_var: str, candidates: tuple[str, ...]) -> str | None:
    env_val = os.environ.get(env_var, "").strip()
    if env_val:
        p = Path(env_val)
        if not p.is_absolute():
            return None
        resolved = p.resolve()
        return str(resolved) if _is_trusted_executable(resolved) else None
    for name in candidates:
        found = shutil.which(name)
        if found:
            resolved = Path(found).resolve()
            if _is_trusted_executable(resolved):
                return str(resolved)
    return None


def discover_bili_bin() -> str | None:
    """Discover optional `bilibili-cli` (`bili`) native binary via absolute `$LJ_BILI_BIN` or `$PATH`."""
    return _resolve_optional_bin("LJ_BILI_BIN", ("bili", "bili.exe"))


def discover_ytdlp_bin() -> str | None:
    """Discover optional `yt-dlp` native binary via absolute `$LJ_YTDLP_BIN` or `$PATH`."""
    return _resolve_optional_bin("LJ_YTDLP_BIN", ("yt-dlp", "yt-dlp.exe"))


def _minimal_child_env(temp_home: Path | None = None, *, preserve_home: bool = False) -> dict[str, str]:
    """Build a minimal sanitized environment for optional CLI children (strips API keys & proxies)."""
    keep = (
        "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC",
        "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE",
        "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
        "PYTHONUTF8", "PYTHONIOENCODING",
    )
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if preserve_home:
        for k in ("HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "XDG_CONFIG_HOME", "APPDATA", "LOCALAPPDATA"):
            if k in os.environ:
                env[k] = os.environ[k]
    elif temp_home is not None:
        home_str = str(temp_home)
        env["HOME"] = home_str
        env["USERPROFILE"] = home_str
        env["XDG_CONFIG_HOME"] = str(temp_home / ".config")
        env["APPDATA"] = str(temp_home / "appdata")
        env["LOCALAPPDATA"] = str(temp_home / "localappdata")
    return env


def _dir_bytes(path: Path) -> int:
    total = 0
    try:
        for item in path.rglob("*"):
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _run_bounded_subprocess(
    cmd: list[str],
    *,
    timeout: int,
    env: dict[str, str],
    max_output_bytes: int = _MAX_CLI_OUTPUT_BYTES,
    watch_dir: Path | None = None,
    max_dir_bytes: int | None = None,
) -> dict[str, Any]:
    """Run a child process with wall-clock deadline, pipe byte quotas, and optional live disk quota."""
    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": env,
    }
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(cmd, **popen_kwargs)
    except OSError:
        return {"returncode": -1, "stdout": b"", "stderr": b"", "status": "exec_error"}

    def _terminate_tree() -> None:
        try:
            if os.name != "nt" and hasattr(os, "killpg"):
                os.killpg(proc.pid, 9)
            else:
                proc.kill()
        except OSError:
            try:
                proc.kill()
            except OSError:
                pass

    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    overflow = threading.Event()
    disk_overflow = threading.Event()

    def _drain(pipe, sink: list[bytes], limit: int) -> None:
        total = 0
        try:
            while True:
                chunk = pipe.read(16384)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    overflow.set()
                    _terminate_tree()
                    break
                sink.append(chunk)
        except OSError:
            pass
        finally:
            try:
                pipe.close()
            except OSError:
                pass

    t_out = threading.Thread(target=_drain, args=(proc.stdout, out_chunks, max_output_bytes), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, err_chunks, min(max_output_bytes, 1024 * 1024)), daemon=True)
    t_out.start()
    t_err.start()
    timed_out = False
    deadline = time.monotonic() + timeout
    while proc.poll() is None:
        if watch_dir is not None and max_dir_bytes is not None and _dir_bytes(watch_dir) > max_dir_bytes:
            disk_overflow.set()
            _terminate_tree()
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            timed_out = True
            _terminate_tree()
            break
        try:
            proc.wait(timeout=min(0.25, remaining))
            break
        except subprocess.TimeoutExpired:
            continue
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    t_out.join(timeout=5)
    t_err.join(timeout=5)
    # Final post-exit aggregate quota check so fast writers cannot slip past the polling interval
    if watch_dir is not None and max_dir_bytes is not None and _dir_bytes(watch_dir) > max_dir_bytes:
        disk_overflow.set()
    if overflow.is_set() or disk_overflow.is_set():
        return {"returncode": proc.returncode if proc.returncode is not None else -1, "stdout": b"", "stderr": b"", "status": "output_limit"}
    if timed_out:
        return {"returncode": proc.returncode if proc.returncode is not None else -1, "stdout": b"", "stderr": b"", "status": "timeout"}
    return {
        "returncode": int(proc.returncode if proc.returncode is not None else -1),
        "stdout": b"".join(out_chunks),
        "stderr": b"".join(err_chunks),
        "status": "ok",
    }


def extract_xiaoyuzhou_audio_from_html(html_text: str) -> dict[str, str]:
    """Extract public audio URL and metadata from Xiaoyuzhou Next.js SSR HTML."""
    audio_url = ""
    m_og = re.search(
        r'<meta[^>]+property=["\']og:audio["\'][^>]+content=["\']([^"\']+)["\']|'
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:audio["\']',
        html_text,
        re.I,
    )
    if m_og:
        audio_url = htmlmod.unescape((m_og.group(1) or m_og.group(2) or "").strip())
    if not audio_url:
        m_cdn = re.search(r'https://media\.xyzcdn\.net/[^\s"\'<>]+\.(?:m4a|mp3|wav)(?:\?[^\s"\'<>]*)?', html_text, re.I)
        if m_cdn:
            audio_url = htmlmod.unescape(m_cdn.group(0))
    title = ""
    m_title = re.search(
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']|<title>(.*?)</title>',
        html_text,
        re.I | re.S,
    )
    if m_title:
        title = htmlmod.unescape(re.sub(r"\s+", " ", (m_title.group(1) or m_title.group(2) or "")).strip())
    return {"audio_url": audio_url, "title": title}


def parse_rss_episodes(xml_bytes: bytes) -> list[dict[str, str]]:
    """Parse standard podcast RSS XML into episode dicts with enclosure audio URLs."""
    root = ET.fromstring(xml_bytes)
    channel = root.find("channel")
    show_title = ""
    if channel is not None:
        t_el = channel.find("title")
        show_title = (t_el.text or "").strip() if t_el is not None else ""
    episodes: list[dict[str, str]] = []
    for item in root.findall(".//item"):
        title = ((item.findtext("title") or "")).strip()
        enc = item.find("enclosure")
        audio_url = (enc.attrib.get("url") or "").strip() if enc is not None else ""
        link = (item.findtext("link") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        dur = ""
        for child in item:
            if child.tag.lower().endswith("duration") and child.text:
                dur = child.text.strip()
                break
        if audio_url:
            episodes.append({
                "show": show_title,
                "title": title,
                "audio_url": audio_url,
                "page_url": link,
                "pub_date": pub_date,
                "duration_label": dur,
            })
    return episodes


def match_rss_episode(episodes: list[dict[str, str]], query: str) -> dict[str, str] | None:
    if not episodes:
        return None
    if not (query or "").strip():
        return episodes[0]
    q_norm = normalize_title_key(query)
    q_toks = [t for t in q_norm.split() if t]
    best_score = -1.0
    best_ep: dict[str, str] | None = None
    for ep in episodes:
        t_raw = ep.get("title") or ""
        t_norm = normalize_title_key(t_raw)
        if q_norm and q_norm in t_norm:
            return ep
        if q_toks:
            hits = sum(1 for tok in q_toks if tok in t_norm)
            score = hits / len(q_toks)
        else:
            score = 0.0
        if score > best_score:
            best_score = score
            best_ep = ep
    return best_ep if best_score >= 0.35 else None


class _PublicMediaRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if is_unsafe_url(newurl, resolve_dns=True):
            raise ValueError("blocked non-public media redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_media(url, timeout):
    if is_unsafe_url(url, resolve_dns=True):
        raise ValueError("blocked non-public media source")
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
    return urllib.request.build_opener(_PublicMediaRedirect()).open(req, timeout=timeout)


def resolve_itunes_rss(show_name: str, timeout: int = 20) -> str:
    url = f"https://itunes.apple.com/search?term={urllib.parse.quote(show_name)}&entity=podcast&limit=5"
    with _open_media(url, timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    for res in data.get("results") or []:
        feed = (res.get("feedUrl") or "").strip()
        if feed and not is_unsafe_url(feed):
            return feed
    return ""


def fetch_url_bytes(url: str, timeout: int = 30) -> bytes:
    with _open_media(url, timeout) as resp:
        return resp.read(25 * 1024 * 1024)


def resolve_media_source(
    url: str = "",
    show: str = "",
    episode: str = "",
    audio_file: str = "",
) -> dict[str, str]:
    """Resolve public URL / show+episode / local file into an actionable media descriptor."""
    if audio_file:
        p = Path(audio_file)
        if not p.is_file():
            raise FileNotFoundError(f"audio file not found: {audio_file}")
        return {
            "kind": "local_audio",
            "local_audio": str(p.resolve()),
            "audio_url": "",
            "page_url": "",
            "show": show,
            "title": episode or p.stem,
        }

    if url:
        raw_host = ""
        try:
            raw_host = (urllib.parse.urlsplit(url.strip()).hostname or "").lower().rstrip(".")
        except ValueError:
            raise ValueError("malformed media URL")
        if raw_host in B23_HOSTS or raw_host.endswith(".b23.tv"):
            if not is_b23_short_url(url):
                raise ValueError("invalid or unsafe b23.tv URL")
            expanded = expand_b23_url(url)
            bvid = extract_bilibili_bvid(expanded)
            if not bvid:
                raise ValueError("blocked or non-Bilibili b23.tv redirect destination")
            part = _extract_bilibili_part(expanded)
            return {
                "kind": "bilibili",
                "video_id": bvid,
                "part": part,
                "page_url": expanded,
                "audio_url": "",
                "show": show or "Bilibili",
                "title": episode or (f"{bvid}-p{part}" if part and part > 1 else bvid),
            }
        if raw_host in BILIBILI_HOSTS or raw_host.endswith(".bilibili.com"):
            bvid = extract_bilibili_bvid(url)
            if not bvid or is_unsafe_url(url):
                raise ValueError("invalid or unsafe Bilibili URL")
            part = _extract_bilibili_part(url)
            canonical = canonical_bilibili_url(bvid, part)
            return {
                "kind": "bilibili",
                "video_id": bvid,
                "part": part,
                "page_url": canonical,
                "audio_url": "",
                "show": show or "Bilibili",
                "title": episode or (f"{bvid}-p{part}" if part and part > 1 else bvid),
            }
        yt_id = extract_youtube_id(url)
        if yt_id:
            return {"kind": "youtube", "video_id": yt_id, "page_url": url, "audio_url": "", "show": show or "YouTube", "title": episode or yt_id}
        low = url.lower()
        if re.search(r"\.(?:mp3|m4a|wav|ogg|opus|flac)(?:\?|$)", low):
            return {"kind": "direct_audio", "audio_url": url, "page_url": url, "show": show, "title": episode or Path(urllib.parse.urlparse(url).path).stem}
        if "xiaoyuzhoufm.com/episode/" in low:
            raw = fetch_url_bytes(url).decode("utf-8", errors="replace")
            info = extract_xiaoyuzhou_audio_from_html(raw)
            if not info.get("audio_url"):
                raise RuntimeError(f"could not extract public og:audio/CDN URL from {url}")
            return {
                "kind": "xiaoyuzhou",
                "audio_url": info["audio_url"],
                "page_url": url,
                "show": show or "小宇宙",
                "title": episode or info.get("title") or Path(urllib.parse.urlparse(url).path).name,
            }
        # Treat as RSS feed XML
        raw_bytes = fetch_url_bytes(url)
        if b"<rss" in raw_bytes[:4000].lower() or b"<feed" in raw_bytes[:4000].lower():
            eps = parse_rss_episodes(raw_bytes)
            ep = match_rss_episode(eps, episode)
            if not ep:
                raise RuntimeError(f"no RSS episode matched query={episode!r} in {url}")
            return {
                "kind": "rss_enclosure",
                "audio_url": ep["audio_url"],
                "page_url": ep.get("page_url") or url,
                "show": show or ep.get("show") or "",
                "title": ep.get("title") or episode,
                "duration_label": ep.get("duration_label") or "",
            }
        raise RuntimeError(f"unsupported or non-RSS URL: {url}")

    if show:
        feed_url = resolve_itunes_rss(show)
        if not feed_url:
            raise RuntimeError(f"could not locate public RSS feed for show={show!r} via iTunes API")
        eps = parse_rss_episodes(fetch_url_bytes(feed_url))
        ep = match_rss_episode(eps, episode)
        if not ep:
            raise RuntimeError(f"no episode matched {episode!r} in RSS {feed_url}")
        return {
            "kind": "itunes_rss",
            "audio_url": ep["audio_url"],
            "page_url": ep.get("page_url") or feed_url,
            "show": show or ep.get("show") or "",
            "title": ep.get("title") or episode,
            "duration_label": ep.get("duration_label") or "",
        }

    raise ValueError("must provide --url, --show, --audio-file, or --manifest")


def try_fetch_youtube_captions(video_id: str, languages: tuple[str, ...] = ("zh-Hans", "zh-CN", "zh-Hant", "zh", "en")) -> list[dict[str, Any]] | None:
    """Short-circuit YouTube transcription when official/existing captions are available."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore
    except ImportError:
        return None
    try:
        api = YouTubeTranscriptApi()
        if hasattr(api, "fetch"):
            fetched = api.fetch(video_id, languages=list(languages))
            return [
                {"start": round(float(s.start), 2), "end": round(float(s.start + s.duration), 2), "text": clean_cjk_punctuation(s.text)}
                for s in fetched
                if (s.text or "").strip()
            ]
        raw = YouTubeTranscriptApi.get_transcript(video_id, languages=list(languages))
        return [
            {"start": round(float(s["start"]), 2), "end": round(float(s["start"] + s.get("duration", 0.0)), 2), "text": clean_cjk_punctuation(s["text"])}
            for s in raw
            if (s.get("text") or "").strip()
        ]
    except Exception:
        return None


def _safe_cue_times(raw_start: Any, raw_end: Any) -> tuple[float, float] | None:
    try:
        start = float(raw_start)
        end = float(raw_end if raw_end is not None else start)
    except (TypeError, ValueError, OverflowError):
        return None
    if not (math.isfinite(start) and math.isfinite(end)):
        return None
    if start < 0.0 or end < start:
        return None
    return round(start, 2), round(end, 2)


def parse_bilibili_cli_json(raw_text: str, *, expected_bvid: str = "") -> dict[str, Any]:
    """Parse structured JSON output from `bili video <bvid> --subtitle-timeline --json`."""
    try:
        payload = json.loads(raw_text)
    except (TypeError, ValueError):
        return {"ok": False, "status": "invalid_json", "segments": [], "title": "", "uploader": "", "error": "invalid_json"}
    if not isinstance(payload, dict):
        return {"ok": False, "status": "invalid_json", "segments": [], "title": "", "uploader": "", "error": "invalid_json"}
    if payload.get("ok") is False:
        err_obj = payload.get("error")
        raw_code = str((err_obj.get("code") if isinstance(err_obj, dict) else None) or payload.get("code") or "bili_failed")
        safe_code = raw_code if raw_code in _ALLOWED_BILI_ERROR_CODES else "bili_failed"
        return {
            "ok": False,
            "status": safe_code,
            "segments": [],
            "title": "",
            "uploader": "",
            "error": safe_code,
        }

    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    video = data.get("video") if isinstance(data.get("video"), dict) else {}
    returned_bvid = str(video.get("bvid") or "").strip()
    if expected_bvid and returned_bvid != expected_bvid:
        return {"ok": False, "status": "bvid_mismatch", "segments": [], "title": "", "uploader": "", "error": "bvid_mismatch"}
    owner = video.get("owner") if isinstance(video.get("owner"), dict) else {}
    title = str(video.get("title") or "").strip()
    uploader = str(owner.get("name") or owner.get("uname") or "").strip()

    sub = data.get("subtitle") if isinstance(data.get("subtitle"), dict) else {}
    raw_items = sub.get("items") if isinstance(sub.get("items"), list) else []
    segments: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        raw_txt = item.get("content") if "content" in item else item.get("text")
        txt = clean_cjk_punctuation(str(raw_txt or ""))
        if not txt:
            continue
        raw_start = item.get("from") if "from" in item else item.get("start")
        raw_end = item.get("to") if "to" in item else item.get("end")
        if raw_start is None:
            continue
        times = _safe_cue_times(raw_start, raw_end)
        if times is None:
            continue
        start, end = times
        segments.append({"start": start, "end": end, "text": txt})

    if segments:
        return {"ok": True, "status": "ok", "segments": segments, "title": title, "uploader": uploader, "error": ""}

    return {
        "ok": False,
        "status": "no_subtitles",
        "segments": [],
        "title": title,
        "uploader": uploader,
        "error": "no_subtitles",
    }


def try_fetch_bilibili_cli_subtitles(
    bvid: str,
    *,
    timeout: int = 45,
    allow_auth: bool = False,
) -> dict[str, Any]:
    """Tier 1 Bilibili subtitle fetch via optional `bili` CLI.

    By default (`allow_auth=False`), runs `bili` inside an empty isolated temporary HOME so it
    never opens local credential files or triggers browser cookie scanning. Passing
    `allow_auth=True` explicitly opts into the user's pre-authenticated `bilibili-cli` session.
    """
    if not _BVID_RE.fullmatch(bvid or ""):
        return {"ok": False, "status": "invalid_bvid", "segments": [], "title": "", "uploader": "", "error": "invalid_bvid"}
    bili_bin = discover_bili_bin()
    if not bili_bin:
        return {
            "ok": False,
            "status": "bili_unavailable",
            "segments": [],
            "title": "",
            "uploader": "",
            "error": "bili_unavailable",
        }
    cmd = [bili_bin, "video", bvid, "--subtitle-timeline", "--json"]
    with tempfile.TemporaryDirectory() as iso_home:
        env = _minimal_child_env(Path(iso_home), preserve_home=allow_auth)
        run_res = _run_bounded_subprocess(cmd, timeout=timeout, env=env)
    if run_res["status"] != "ok":
        return {"ok": False, "status": run_res["status"], "segments": [], "title": "", "uploader": "", "error": run_res["status"]}

    stdout = run_res["stdout"].decode("utf-8", errors="replace").strip()
    if stdout:
        parsed = parse_bilibili_cli_json(stdout, expected_bvid=bvid)
        if parsed["ok"] or run_res["returncode"] == 0 or parsed["status"] != "invalid_json":
            return parsed
    return {
        "ok": False,
        "status": "bili_failed",
        "segments": [],
        "title": "",
        "uploader": "",
        "error": f"bili_exit_{run_res['returncode']}",
    }


def _parse_subtitle_timestamp(ts: str) -> float:
    clean = (ts or "").strip().replace(",", ".")
    parts = clean.split(":")
    if len(parts) == 3:
        val = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    elif len(parts) == 2:
        val = int(parts[0]) * 60 + float(parts[1])
    else:
        val = float(clean)
    if not math.isfinite(val) or val < 0.0:
        raise ValueError("non-finite or negative timestamp")
    return val


def parse_srt_or_vtt(text: str) -> list[dict[str, Any]]:
    """Parse SRT or WebVTT subtitle text into normalized timecode segments."""
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    blocks = re.split(r"\n{2,}", cleaned)
    segments: list[dict[str, Any]] = []
    ts_re = re.compile(
        r"^\s*((?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*((?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{1,3})(?:\s+.*)?$"
    )
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        head = lines[0].upper()
        if head.startswith(("WEBVTT", "NOTE", "STYLE", "REGION", "KIND:", "LANGUAGE:")):
            continue
        ts_idx = -1
        match = None
        for idx, ln in enumerate(lines[:2]):
            m = ts_re.match(ln)
            if m:
                ts_idx = idx
                match = m
                break
        if match is None:
            continue
        try:
            start = _parse_subtitle_timestamp(match.group(1))
            end = _parse_subtitle_timestamp(match.group(2))
        except ValueError:
            continue
        if end < start:
            continue
        start, end = round(start, 2), round(end, 2)
        body_lines = lines[ts_idx + 1:]
        raw_text = " ".join(body_lines)
        raw_text = re.sub(r"<[^>]+>", "", raw_text)
        txt = clean_cjk_punctuation(htmlmod.unescape(raw_text))
        if not txt:
            continue
        if segments and segments[-1]["text"] == txt and abs(segments[-1]["end"] - start) <= 1.0:
            segments[-1]["end"] = max(segments[-1]["end"], end)
            continue
        segments.append({"start": start, "end": end, "text": txt})
    return segments


def parse_subtitle_file(path: Path) -> list[dict[str, Any]]:
    try:
        if path.stat().st_size > _MAX_SUBTITLE_FILE_BYTES:
            return []
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    if path.suffix.lower() in (".json", ".bcc"):
        try:
            obj = json.loads(raw)
        except ValueError:
            return []
        items = obj.get("body") if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
        if not isinstance(items, list):
            return []
        segs: list[dict[str, Any]] = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            txt = clean_cjk_punctuation(str(item.get("content") or item.get("text") or ""))
            if not txt:
                continue
            raw_start = item.get("from") if "from" in item else item.get("start")
            raw_end = item.get("to") if "to" in item else item.get("end")
            if raw_start is None:
                continue
            times = _safe_cue_times(raw_start, raw_end)
            if times is None:
                continue
            start, end = times
            segs.append({"start": start, "end": end, "text": txt})
        return segs
    return parse_srt_or_vtt(raw)


def _rank_subtitle_file(path: Path) -> tuple[int, int, str]:
    name = path.name.lower()
    lang_rank = 50
    for idx, tok in enumerate((".zh-hans.", ".zh-cn.", ".zh.", ".ai-zh.", ".zh-hant.", ".en.", ".en-us.")):
        if tok in name:
            lang_rank = idx
            break
    ext_rank = {".srt": 0, ".vtt": 1, ".json": 2, ".bcc": 3}.get(path.suffix.lower(), 9)
    return (lang_rank, ext_rank, name)


def _matches_expected_bvid(filename: str, expected_bvid: str) -> bool:
    if not expected_bvid:
        return True
    stem = filename.split(".", 1)[0]
    return stem == expected_bvid or stem.startswith(f"{expected_bvid}_")


def try_fetch_ytdlp_subtitles(
    url: str,
    *,
    languages: str = "zh-Hans,zh-CN,zh-Hant,zh,ai-zh,en.*,en",
    timeout: int = 90,
    expected_bvid: str = "",
) -> dict[str, Any]:
    """Tier 2a public subtitle fallback via optional `yt-dlp` (zero cookies, `--ignore-config`, `--no-plugin-dirs`)."""
    if is_unsafe_url(url, resolve_dns=True) or _has_ambient_proxy(url):
        return {"ok": False, "status": "blocked", "segments": [], "error": "blocked"}
    ytdlp_bin = discover_ytdlp_bin()
    if not ytdlp_bin:
        return {
            "ok": False,
            "status": "ytdlp_unavailable",
            "segments": [],
            "error": "ytdlp_unavailable",
        }
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        work_dir = tmp_dir / "out"
        home_dir = tmp_dir / "home"
        work_dir.mkdir()
        home_dir.mkdir()
        cmd = [
            ytdlp_bin,
            "--ignore-config",
            "--no-plugin-dirs",
            "--no-cookies",
            "--no-cookies-from-browser",
            "--no-playlist",
            "--playlist-items",
            "1",
            "--max-downloads",
            "1",
            "--no-warnings",
            "--write-subs",
            "--write-auto-subs",
            "--skip-download",
            "--sub-langs",
            languages,
            "--sub-format",
            "srt/vtt/best",
            "-o",
            str(work_dir / "%(id)s.%(ext)s"),
            "--",
            url,
        ]
        run_res = _run_bounded_subprocess(
            cmd,
            timeout=timeout,
            env=_minimal_child_env(home_dir, preserve_home=False),
            watch_dir=tmp_dir,
            max_dir_bytes=_MAX_SUBTITLE_FILE_BYTES * 2,
        )
        if run_res["status"] != "ok":
            return {"ok": False, "status": run_res["status"], "segments": [], "error": run_res["status"]}
        if run_res["returncode"] != 0:
            return {"ok": False, "status": "no_subtitles", "segments": [], "error": f"ytdlp_exit_{run_res['returncode']}"}

        sub_files = sorted(
            (
                p for p in work_dir.iterdir()
                if p.is_file()
                and p.suffix.lower() in (".srt", ".vtt", ".json", ".bcc")
                and _matches_expected_bvid(p.name, expected_bvid)
            ),
            key=_rank_subtitle_file,
        )
        for sf in sub_files:
            segs = parse_subtitle_file(sf)
            if segs:
                return {"ok": True, "status": "ok", "segments": segs, "error": ""}

        return {"ok": False, "status": "no_subtitles", "segments": [], "error": "no_subtitles"}


def download_audio_via_ytdlp(
    url: str,
    dest_dir: Path,
    slug: str,
    *,
    timeout: int = 600,
    expected_bvid: str = "",
) -> tuple[Path | None, str]:
    """Tier 2b public audio download via optional `yt-dlp -f ba` into staged frozen audio file."""
    if is_unsafe_url(url, resolve_dns=True) or _has_ambient_proxy(url):
        return None, "blocked"
    if not _is_safe_portable_slug(slug):
        return None, "unsafe_slug"
    ytdlp_bin = discover_ytdlp_bin()
    if not ytdlp_bin:
        return None, "ytdlp_unavailable"
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest_dir) as tmp:
        tmp_dir = Path(tmp)
        work_dir = tmp_dir / "out"
        home_dir = tmp_dir / "home"
        work_dir.mkdir()
        home_dir.mkdir()
        cmd = [
            ytdlp_bin,
            "--ignore-config",
            "--no-plugin-dirs",
            "--no-cookies",
            "--no-cookies-from-browser",
            "--no-playlist",
            "--playlist-items",
            "1",
            "--max-downloads",
            "1",
            "--no-warnings",
            "--max-filesize",
            "250M",
            "-f",
            "ba/bestaudio/best",
            "-o",
            str(work_dir / "%(id)s.%(ext)s"),
            "--",
            url,
        ]
        run_res = _run_bounded_subprocess(
            cmd,
            timeout=timeout,
            env=_minimal_child_env(home_dir, preserve_home=False),
            watch_dir=tmp_dir,
            max_dir_bytes=_MAX_YTDLP_AUDIO_BYTES,
        )
        if run_res["status"] != "ok":
            return None, run_res["status"]
        if run_res["returncode"] != 0:
            return None, f"ytdlp_exit_{run_res['returncode']}"

        ignore_exts = {".part", ".ytdl", ".srt", ".vtt", ".json", ".bcc", ".description", ".jpg", ".png", ".webp"}
        candidates = [
            p for p in work_dir.iterdir()
            if p.is_file()
            and p.suffix.lower() not in ignore_exts
            and 0 < p.stat().st_size <= _MAX_YTDLP_AUDIO_BYTES
            and _matches_expected_bvid(p.name, expected_bvid)
        ]
        if len(candidates) != 1:
            return None, "no_audio_stream" if not candidates else "ambiguous_media_entries"
        staged = candidates[0]
        ext = staged.suffix.lower()
        if ext not in (".m4a", ".mp3", ".opus", ".ogg", ".wav", ".flac", ".webm", ".mp4", ".aac"):
            ext = ".m4a"
        dest_path = dest_dir / f"{slug}{ext}"
        copy_frozen(staged, dest_path, sha256_file(staged))
        return dest_path, ""


def download_audio(audio_url: str, dest_path: Path, timeout: int = 900) -> Path:
    """Never resume into an arbitrary pre-existing file based only on its name."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest_path.parent) as tmp:
        staged = Path(tmp) / "recording"
        with _open_media(audio_url, timeout) as resp, staged.open("xb") as fh:
            if resp.status != 200:
                raise ValueError("incomplete media response")
            expected = resp.headers.get("Content-Length")
            shutil.copyfileobj(resp, fh)
        size = staged.stat().st_size
        if not size or (expected and int(expected) != size):
            raise ValueError("incomplete media stream")
        copy_frozen(staged, dest_path, sha256_file(staged))
    return dest_path


def discover_local_whisper_model(model_name: str = "large-v3") -> str:
    env_dir = os.environ.get("LJ_WHISPER_MODEL_DIR", "").strip()
    candidates = [
        Path(model_name) if Path(model_name).is_dir() else None,
        Path(env_dir) if env_dir else None,
        Path.home() / ".cache" / "faster-whisper" / f"faster-whisper-{model_name}",
        Path.home() / ".cache" / "faster-whisper" / model_name,
    ]
    for c in candidates:
        if c and c.is_dir() and (c / "model.bin").is_file():
            return str(c)
    return model_name


def discover_asr_python() -> str | None:
    env_py = os.environ.get("LJ_ASR_PYTHON", "").strip()
    if env_py and Path(env_py).is_file():
        return env_py
    try:
        import faster_whisper  # noqa: F401
        return sys.executable
    except ImportError:
        pass
    for cand in (
        Path.home() / ".local" / "share" / "lj-skills" / "venvs" / "lj-asr" / "Scripts" / "python.exe",
        Path.home() / ".local" / "share" / "lj-skills" / "venvs" / "lj-asr" / "bin" / "python",
    ):
        if cand.is_file():
            return str(cand)
    return None


def _inject_windows_cuda_dlls() -> None:
    if os.name != "nt":
        return
    for sp in site.getsitepackages():
        for d in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(d)
            except OSError:
                pass
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


def transcribe_local_faster_whisper(
    audio_path: Path,
    *,
    language: str = "zh",
    model_name: str = "large-v3",
    beam_size: int = 5,
    batch_size: int = 16,
    glossary_terms: list[str] | None = None,
    replace_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run local GPU (or CPU fallback) faster-whisper with anti-hallucination & coverage QA."""
    apply_cpu_guard()
    _inject_windows_cuda_dlls()
    from faster_whisper import BatchedInferencePipeline, WhisperModel  # type: ignore

    model_path = discover_local_whisper_model(model_name)
    # A missing tokenizer can trigger a separate model-hub fallback.
    if not all((Path(model_path) / name).is_file() for name in ("model.bin", "config.json", "tokenizer.json")):
        raise FileNotFoundError("provide a local model directory including weights, config and tokenizer")
    t0 = time.time()
    device = "cuda"
    compute_type = "float16"
    cpu_threads = recommended_num_threads()
    try:
        model = WhisperModel(model_path, device=device, compute_type=compute_type, cpu_threads=cpu_threads, local_files_only=True)
    except Exception:
        device = "cpu"
        compute_type = "int8"
        model = WhisperModel(model_path, device=device, compute_type=compute_type, cpu_threads=cpu_threads, local_files_only=True)

    pipeline = BatchedInferencePipeline(model=model)
    prompt = ""
    if glossary_terms:
        joined = "、".join(dict.fromkeys(g.strip() for g in glossary_terms if g.strip()))
        if joined:
            prompt = f"以下是播客逐字稿，涉及专名：{joined}。"

    segments_iter, info = pipeline.transcribe(
        str(audio_path),
        language=language or None,
        beam_size=beam_size,
        batch_size=batch_size,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=700, speech_pad_ms=200),
        initial_prompt=prompt or None,
        condition_on_previous_text=False,
        temperature=[0.0, 0.2, 0.4, 0.6, 0.8, 1.0],
        compression_ratio_threshold=2.4,
        no_speech_threshold=0.6,
    )

    segments: list[dict[str, Any]] = []
    dropped = 0
    for seg in segments_iter:
        txt = clean_cjk_punctuation(seg.text)
        if is_hallucination_segment(txt, glossary_terms):
            dropped += 1
            continue
        txt = apply_term_replacements(txt, replace_map)
        segments.append({"start": round(float(seg.start), 2), "end": round(float(seg.end), 2), "text": txt})

    duration = float(getattr(info, "duration", 0.0) or 0.0)
    covered = end = 0.0
    for seg in sorted(segments, key=lambda x: x["start"]):
        stop = min(duration, seg["end"])
        covered += max(0.0, stop - max(end, seg["start"]))
        end = max(end, stop)
    coverage = round(covered / duration, 3) if duration > 0 else 0.0
    return {
        "segments": segments,
        "dropped_hallucinations": dropped,
        "duration_sec": round(duration, 2),
        "speech_coverage": coverage,
        "elapsed_sec": round(time.time() - t0, 1),
        "asr_engine": f"faster-whisper/{Path(model_name).name}/{device}/{compute_type}",
        "model_path": model_path,
    }


def write_transcript_bundle(
    out_dir: Path,
    slug: str,
    segments: list[dict[str, Any]],
    meta: dict[str, Any],
) -> dict[str, Any]:
    """Write unified `.md` (`<!-- audio-tHH:MM:SS -->`), `.txt`, `.srt`, `.segments.jsonl`, and `_provenance.jsonl`."""
    if not re.fullmatch(r"[\w-]+", slug) or not segments:
        raise ValueError("require a safe slug and at least one transcript segment")
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / f"{slug}.md"
    txt_path = out_dir / f"{slug}.txt"
    srt_path = out_dir / f"{slug}.srt"
    jsonl_path = out_dir / f"{slug}.segments.jsonl"
    if any(digest_or_missing(p) != "missing" for p in (md_path, txt_path, srt_path, jsonl_path)):
        raise RuntimeError("CAS 409: choose a new transcript output or review the existing bundle")
    today = dt.date.today().isoformat()

    def yq(v: str) -> str:
        return '"' + (v or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'

    show = meta.get("show") or ""
    title = meta.get("title") or slug
    page_url = meta.get("page_url") or ""
    audio_url = meta.get("audio_url") or ""
    asr_engine = meta.get("asr_engine") or "faster-whisper"
    source_format = meta.get("source_format") or "audio_asr"
    ver_status = meta.get("verification_status") or "asr_unproofread"
    dur_sec = float(meta["duration_sec"]) if meta.get("duration_sec") else None
    duration_label = format_timecode(dur_sec) if dur_sec is not None else "未知"
    coverage = meta.get("speech_coverage")
    audio_sha = meta.get("audio_sha256") or ""

    txt_lines = [s["text"] for s in segments]
    srt_blocks = [
        f"{i}\n{format_srt_time(s['start'])} --> {format_srt_time(s['end'])}\n{s['text']}\n"
        for i, s in enumerate(segments, 1)
    ]
    md_lines = [
        "---",
        f"slug: {slug}",
        f"show: {yq(show)}",
        f"title: {yq(title)}",
        f"source_format: {source_format}",
        f"asr_engine: {yq(asr_engine)}",
        "diarized: false",
        f"verification_status: {ver_status}",
        f"duration_sec: {round(dur_sec, 1) if dur_sec is not None else 'null'}",
        f"speech_coverage: {coverage if coverage is not None else 'null'}",
        f"audio_sha256: {yq(audio_sha)}",
        f"page_url: {yq(page_url)}",
        "provenance: source",
        "privacy: private",
        f"updated: {today}",
        "---",
        "",
        f"# {show + '｜' if show else ''}{title}",
        "",
        f"> - 音源页：{page_url or audio_url or '本地音频'}",
        f"> - 时长：`{duration_label}` · 片段数：`{len(segments)}` · 转写引擎：`{asr_engine}`",
        f"> - **质量边界**：本逐字稿由自动语音识别或字幕提取生成（`{ver_status}`），未做逐句人工校对且未做说话人分离；引用前请按 `<!-- audio-tHH:MM:SS -->` 时间码回听原音核对，仅限个人研究使用。",
        "",
        "---",
        "",
    ]

    buf = ""
    para_start: float | None = None
    for s in segments:
        if para_start is None:
            para_start = float(s["start"])
        buf += s["text"]
        if len(buf) >= 220 and re.search(r"[。！？….!?]$", s["text"]):
            tc = format_timecode(para_start)
            md_lines.append(f"<!-- audio-t{tc} -->")
            md_lines.append(f"**[{tc}]** {buf}")
            md_lines.append("")
            buf = ""
            para_start = None
    if buf and para_start is not None:
        tc = format_timecode(para_start)
        md_lines.append(f"<!-- audio-t{tc} -->")
        md_lines.append(f"**[{tc}]** {buf}")
        md_lines.append("")

    atomic_write(txt_path, "\n".join(txt_lines) + "\n", "missing")
    atomic_write(srt_path, "\n".join(srt_blocks), "missing")
    atomic_write(jsonl_path, "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in segments), "missing")
    atomic_write(md_path, "\n".join(md_lines), "missing")

    prov = {
        "slug": slug,
        "title": title,
        "show": show,
        "source_format": source_format,
        "source_kind": meta.get("source_kind") or source_format,
        "asr_engine": asr_engine,
        "diarized": False,
        "verification_status": ver_status,
        "md_file": md_path.name,
        "segments_file": jsonl_path.name,
        "segments_count": len(segments),
        "chars": sum(len(s["text"]) for s in segments),
        "duration_sec": round(dur_sec, 2) if dur_sec is not None else None,
        "speech_coverage": coverage,
        "audio_sha256": audio_sha,
        "source_url": audio_url or page_url or "local-audio",
        "source_api": meta.get("kind") or source_format,
        "oa_status": "local-only" if meta.get("kind") == "local_audio" else "public-media-personal-research",
        "license": "personal-research-copy",
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "redistribution_note": "Local personal-research transcript only; copyright remains with original show/speaker.",
    }
    append_provenance(out_dir / "_provenance.jsonl", prov)
    return {
        "slug": slug,
        "md_path": str(md_path),
        "txt_path": str(txt_path),
        "srt_path": str(srt_path),
        "jsonl_path": str(jsonl_path),
        "segments": len(segments),
        "chars": prov["chars"],
        "speech_coverage": coverage,
    }


@boundary
@report_conflicts
def main(argv: list[str] | None = None) -> int:
    apply_cpu_guard()
    ap = argparse.ArgumentParser(description="Resolve public podcast/lecture audio and transcribe locally (`lj-search`).")
    ap.add_argument("--url", default="", help="Bilibili (bilibili.com/b23.tv), YouTube, Xiaoyuzhou, RSS XML, or direct audio URL")
    ap.add_argument("--show", default="", help="Podcast show name (resolved via Apple iTunes Search API -> RSS)")
    ap.add_argument("--episode", default="", help="Episode title filter (for RSS / iTunes lookup)")
    ap.add_argument("--audio-file", default="", help="Existing local audio or video to transcribe directly")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="Require local file and local model (default)")
    mode.add_argument("--online", action="store_true", help="Allow retrieval of a public audio source")
    ap.add_argument("--slug", default="", help="Output file slug (default: derived from title)")
    ap.add_argument("--out-dir", default=default_transcripts_dir(), help="Output directory (default: $LJ_TRANSCRIPTS_DIR or ./transcripts)")
    ap.add_argument("--audio-dir", default="", help="Directory for downloaded raw audio (default: <out-dir>/_audio)")
    ap.add_argument("--language", default="zh", help="ASR language code (default: zh; empty for auto-detect)")
    ap.add_argument("--model", default="large-v3", help="Whisper model name (default: large-v3)")
    ap.add_argument("--beam", type=int, default=5, help="Beam size (default: 5)")
    ap.add_argument("--batch-size", type=int, default=16, help="BatchedInferencePipeline batch size (default: 16)")
    ap.add_argument("--glossary", default="", help="Comma-separated proper nouns for initial_prompt biasing")
    ap.add_argument("--replace-map", default="", help="Optional JSON file mapping deterministic misrecognized terms -> canonical forms")
    ap.add_argument("--resolve-only", action="store_true", help="Resolve public audio/caption URL and print JSON without downloading/transcribing")
    ap.add_argument("--no-subtitles-first", action="store_true", help="Disable YouTube/Bilibili subtitle-first short-circuit")
    ap.add_argument(
        "--allow-bili-auth",
        action="store_true",
        help="Explicitly allow optional `bili` CLI to use its user-configured session for login-gated Bilibili subtitles (default: isolated anonymous mode)",
    )
    ap.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    external_args(ap, online=False)
    args = ap.parse_args(argv)

    if args._worker and (not args.offline or not args.audio_file or args.resolve_only):
        ap.error("ASR worker requires a local file and offline mode")
    if args.slug and not _is_safe_portable_slug(args.slug):
        ap.error("unsafe transcript slug")
    if not args.audio_file:
        require_external(args)
    elif args.online or args.url or args.show:
        print("denied: select a local file or a public remote source", file=sys.stderr)
        return 13
    info = resolve_media_source(url=args.url, show=args.show, episode=args.episode, audio_file=args.audio_file)
    if args.resolve_only:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    out_dir = Path(args.out_dir)
    slug = args.slug or re.sub(r"[^a-z0-9\u4e00-\u9fff-]+", "-", (info.get("title") or "transcript").lower()).strip("-")[:64] or "transcript"
    if not _is_safe_portable_slug(slug):
        ap.error("unsafe transcript slug")
    if any(digest_or_missing(out_dir / (slug + ext)) != "missing"
           for ext in (".md", ".txt", ".srt", ".segments.jsonl")):
        print("CAS 409: existing transcript", file=sys.stderr)
        return 49
    glossary_terms = [g.strip() for g in re.split(r"[,，;；]+", args.glossary or "") if g.strip()]
    replace_map: dict[str, str] = {}
    if args.replace_map and Path(args.replace_map).is_file():
        replace_map = json.loads(Path(args.replace_map).read_text(encoding="utf-8-sig"))

    # YouTube subtitle-first short-circuit
    if info["kind"] == "youtube" and not args.no_subtitles_first:
        caps = try_fetch_youtube_captions(info["video_id"])
        if caps:
            # A final caption supplies neither total media duration nor speech coverage.
            res = write_transcript_bundle(
                out_dir,
                slug,
                caps,
                {**info, "source_format": "youtube_captions", "source_kind": "youtube_captions",
                 "asr_engine": "youtube-transcript-api", "verification_status": "captions_unproofread",
                 "duration_sec": None, "speech_coverage": None},
            )
            print(f"[OK] YouTube captions -> {res['md_path']} ({res['segments']} segs, {res['chars']} chars)")
            return 0

    audio_path: Path | None = None
    # Bilibili 2-tier pipeline: Tier 1 optional `bili` CLI subtitles -> Tier 2 optional `yt-dlp` subtitles/audio
    if info["kind"] == "bilibili":
        bili_status = "skipped_by_flag"
        ytdlp_sub_status = "skipped_by_flag"
        part = info.get("part")
        if not args.no_subtitles_first:
            if part and int(part) > 1:
                bili_status = "skipped_multipart"
            else:
                bili_res = try_fetch_bilibili_cli_subtitles(info["video_id"], allow_auth=bool(args.allow_bili_auth))
                bili_status = bili_res.get("status") or "bili_failed"
                if bili_res.get("title") and not args.episode:
                    info["title"] = bili_res["title"]
                if bili_res.get("uploader") and not args.show:
                    info["show"] = f"Bilibili · {bili_res['uploader']}"
                if bili_res.get("ok") and bili_res.get("segments"):
                    segs = [
                        {**s, "text": apply_term_replacements(s["text"], replace_map)}
                        for s in bili_res["segments"]
                    ]
                    res = write_transcript_bundle(
                        out_dir,
                        slug,
                        segs,
                        {
                            **info,
                            "source_format": "bilibili_subtitles",
                            "source_kind": "bilibili_subtitles",
                            "asr_engine": "bilibili-cli",
                            "verification_status": "captions_unproofread",
                            "duration_sec": None,
                            "speech_coverage": None,
                        },
                    )
                    print(f"[OK] Bilibili subtitles (bilibili-cli) -> {res['md_path']} ({res['segments']} segs, {res['chars']} chars)")
                    return 0

            ytdlp_sub = try_fetch_ytdlp_subtitles(info["page_url"], expected_bvid=info["video_id"])
            ytdlp_sub_status = ytdlp_sub.get("status") or "no_subtitles"
            if ytdlp_sub.get("ok") and ytdlp_sub.get("segments"):
                segs = [
                    {**s, "text": apply_term_replacements(s["text"], replace_map)}
                    for s in ytdlp_sub["segments"]
                ]
                res = write_transcript_bundle(
                    out_dir,
                    slug,
                    segs,
                    {
                        **info,
                        "source_format": "bilibili_subtitles",
                        "source_kind": "bilibili_subtitles",
                        "asr_engine": "yt-dlp-subtitles",
                        "verification_status": "captions_unproofread",
                        "duration_sec": None,
                        "speech_coverage": None,
                    },
                )
                print(f"[OK] Bilibili subtitles (yt-dlp) -> {res['md_path']} ({res['segments']} segs, {res['chars']} chars)")
                return 0

        if not discover_ytdlp_bin():
            print(
                f"fetch_status=unavailable: Bilibili retrieval failed "
                f"(bili={bili_status}, yt-dlp-subs={ytdlp_sub_status}, yt-dlp-audio=ytdlp_unavailable). "
                "Install optional `bilibili-cli` (`bili`) for subtitles or `yt-dlp` for public audio fallback.",
                file=sys.stderr,
            )
            return 2

        # Validate local Whisper model BEFORE downloading audio so we never orphan `_audio/` files.
        pre_model_dir = Path(discover_local_whisper_model(args.model))
        if not all((pre_model_dir / f).is_file() for f in ("model.bin", "config.json", "tokenizer.json")):
            print("blocked: install a local faster-whisper model with its tokenizer", file=sys.stderr)
            return 12

        audio_dir = Path(args.audio_dir) if args.audio_dir else (out_dir / "_audio")
        dl_path, dl_err = download_audio_via_ytdlp(info["page_url"], audio_dir, slug, expected_bvid=info["video_id"])
        if dl_path is None:
            print(
                f"fetch_status=failed: Bilibili retrieval failed "
                f"(bili={bili_status}, yt-dlp-subs={ytdlp_sub_status}, yt-dlp-audio={dl_err}).",
                file=sys.stderr,
            )
            return 2
        audio_path = dl_path
        info["source_kind"] = "bilibili_audio_asr"

    # Ensure we have local audio file
    if audio_path is not None:
        pass
    elif info["kind"] == "local_audio":
        audio_path = Path(info["local_audio"])
    elif info.get("audio_url"):
        audio_dir = Path(args.audio_dir) if args.audio_dir else (out_dir / "_audio")
        ext = Path(urllib.parse.urlparse(info["audio_url"]).path).suffix.lower()
        if ext not in (".mp3", ".m4a", ".wav", ".ogg", ".opus", ".flac"):
            ext = ".m4a"
        audio_path = download_audio(info["audio_url"], audio_dir / f"{slug}{ext}")
    else:
        print("fetch_status=unavailable: No public captions or direct audio URL found (install yt-dlp for non-captioned video platforms).", file=sys.stderr)
        return 2

    model_dir = Path(discover_local_whisper_model(args.model))
    if not all((model_dir / f).is_file() for f in ("model.bin", "config.json", "tokenizer.json")):
        print("blocked: install a local faster-whisper model with its tokenizer", file=sys.stderr)
        return 12
    audio_sha = sha256_file(audio_path)
    # Keep provider metadata and all outputs with the parent. Only local ASR
    # runs in the optional second interpreter. Its pipe is private to the caller.
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        if args._worker:
            print("ERROR: faster_whisper not available in ASR worker environment.", file=sys.stderr)
            return 2
        asr_py = discover_asr_python()
        if not asr_py or Path(asr_py).resolve() == Path(sys.executable).resolve():
            print("ERROR: faster_whisper not installed and no local ASR venv found (set $LJ_ASR_PYTHON).", file=sys.stderr)
            return 2
        cmd = [
            asr_py, "-B", "-X", "utf8", str(Path(__file__).resolve()),
            "--audio-file", str(audio_path),
            "--slug", slug,
            "--out-dir", str(out_dir),
            "--language", args.language,
            "--model", str(model_dir.resolve()),
            "--beam", str(args.beam),
            "--batch-size", str(args.batch_size),
            "--glossary", args.glossary,
            "--replace-map", args.replace_map,
            "--offline", "--_worker",
        ]
        child = subprocess.run(cmd, stdout=subprocess.PIPE, check=False)
        if child.returncode:
            return child.returncode
        try:
            asr = loads(child.stdout)
            if not isinstance(asr, dict) or asr.get("audio_sha256") != audio_sha:
                raise ValueError("unbound worker output")
        except ValueError:
            print("invalid local ASR result", file=sys.stderr)
            return 2
    else:
        asr = transcribe_local_faster_whisper(
            audio_path, language=args.language, model_name=str(model_dir.resolve()),
            beam_size=args.beam, batch_size=args.batch_size, glossary_terms=glossary_terms,
            replace_map=replace_map,
        )
    if sha256_file(audio_path) != audio_sha:
        print("409: audio changed during transcription", file=sys.stderr)
        return 49
    if not asr["segments"]:
        print("incomplete: no usable segments", file=sys.stderr)
        return 11
    if args._worker:
        result = {**asr, "audio_sha256": audio_sha}
        result.pop("model_path", None)
        sys.stdout.write(json.dumps(result, ensure_ascii=True, allow_nan=False))
        return 0
    res = write_transcript_bundle(
        out_dir,
        slug,
        asr["segments"],
        {
            **info,
            "source_format": "audio_asr",
            "asr_engine": asr["asr_engine"],
            "verification_status": "asr_unproofread",
            "duration_sec": asr["duration_sec"],
            "speech_coverage": asr["speech_coverage"],
            "audio_sha256": audio_sha,
        },
    )
    print(
        f"[OK] {slug}.md ({res['segments']} segs, {res['chars']} chars, "
        f"dropped={asr['dropped_hallucinations']}, coverage={asr['speech_coverage']}, elapsed={asr['elapsed_sec']}s)"
    )
    if asr["speech_coverage"] < 0.50:
        print(f"[WARN] Low speech coverage ({asr['speech_coverage']}) for {slug}; inspect audio or VAD settings.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
