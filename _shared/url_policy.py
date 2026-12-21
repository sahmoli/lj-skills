"""Normalize public HTTP URLs and remove access material from saved URLs."""
import ipaddress
import re
import socket
import threading
import time
import urllib.request
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit


def scholar_host(host):
    return bool(re.fullmatch(r"(?:[a-z0-9-]+\.)*scholar\.google\.[a-z0-9-]+(?:\.[a-z0-9-]+)*",
                             (host or "").lower().rstrip(".")))


def canonical_url(url):
    try:
        if not isinstance(url, str) or not url or any(ord(ch) <= 32 or ord(ch) == 127 for ch in url):
            return ""
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
            return ""
        host = parts.hostname.rstrip(".").lower()
        host = f"[{host}]" if ":" in host else host
        if parts.port and parts.port != (443 if parts.scheme == "https" else 80):
            host += f":{parts.port}"
        return urlunsplit((parts.scheme, host, parts.path or "/", parts.query, ""))
    except ValueError:
        return ""


_ACCESS_PATH = re.compile(
    r"(?:^|[/;])(?:access[-_]?token|refresh[-_]?token|id[-_]?token|token|auth(?:orization)?|"
    r"sig(?:nature)?|signed|session(?:id)?|jsessionid|phpsessid|credential|password|"
    r"api[-_]?key|jwt|oauth|bearer|x-amz-[a-z-]+|x-goog-[a-z-]+)(?:[/;=]|$)", re.I)


def credential_path(path):
    """Check decoded path segments, including opaque credentials in replay URLs."""
    for _ in range(5):
        if "?" in path or "#" in path or _ACCESS_PATH.search(path) or re.search(r"(?i)https?://[^/]*@", path):
            return True
        decoded = unquote(path)
        if decoded == path:
            return False
        path = decoded
    return True


def redact_url(url):
    parts = urlsplit(canonical_url(url))
    if not parts.hostname or credential_path(parts.path):
        return ""
    return urlunsplit(parts._replace(query=""))[:2048]


_RESOURCE_QUERY_FIELDS = {
    ("europepmc.org", "/backend/ptpmcrender.fcgi"): {"accid", "blobtype"},
    ("journals.plos.org", "/plosone/article/file"): {"id", "type"},
    ("youtube.com", "/watch"): {"v"},
    ("drive.google.com", "/open"): {"id"},
}
_PUBLIC_QUERY_VALUE = re.compile(r"[A-Za-z0-9_./:-]{1,256}")


def executable_url(url):
    """Keep an intact public resource URL or omit it when its query is opaque."""
    normalized = canonical_url(url)
    parts = urlsplit(normalized)
    if not parts.hostname or credential_path(parts.path) or scholar_host(parts.hostname):
        return ""
    if not parts.query:
        return normalized
    host = parts.hostname.removeprefix("www.")
    allowed = _RESOURCE_QUERY_FIELDS.get((host, parts.path))
    if not allowed and host == "journals.plos.org" and re.fullmatch(r"/plos[a-z]+/article/file", parts.path):
        allowed = {"id", "type"}
    if not allowed and host == "bilibili.com" and parts.path.startswith("/video/"):
        allowed = {"p"}
    if not allowed:
        return ""
    try:
        fields = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True,
                           errors="strict", max_num_fields=len(allowed))
    except ValueError:
        return ""
    names = {name for name, _ in fields}
    if len(fields) != len(names) or not names <= allowed or any(not _PUBLIC_QUERY_VALUE.fullmatch(value) for _, value in fields):
        return ""
    return normalized


def redact_urls(value, *, url_redactor=redact_url):
    """Sanitize URL values in nested export records without modifying input rows."""
    if isinstance(value, dict):
        return {key: redact_urls(item, url_redactor=url_redactor) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_urls(item, url_redactor=url_redactor) for item in value]
    if isinstance(value, str) and value.lower().startswith(("http://", "https://")):
        return url_redactor(value)
    return value


BROWSER_ONLY = {"academia.edu", "researchgate.net"}
ARCHIVE_HOSTS = {"web.archive.org", "wayback.archive.org"}
FORBIDDEN_DOMAINS = (
    "sci-hub",
    "libgen",
    "annas-archive",
    "z-lib",
    "zlibrary",
    "scribd.com",
    "researchgate.net",
)


def public_ip_address(value):
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if address.is_site_local or address.scope_id is not None:
            return False
        if address.ipv4_mapped is not None:
            return public_ip_address(address.ipv4_mapped)
    return address.is_global and not (address.is_multicast or address.is_reserved or address.is_loopback
                                      or address.is_link_local or address.is_private)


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


_TUN_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")


def _is_tun_fake_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
        return isinstance(ip, ipaddress.IPv4Address) and ip in _TUN_FAKE_IP_NET
    except ValueError:
        return False


def _is_non_public_ip(ip_str: str) -> bool:
    return not public_ip_address(ip_str)


def is_unsafe_or_forbidden_url(url: str, resolve_dns: bool = False) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme.lower() not in ("http", "https"):
            return True
        host = (parsed.hostname or "").lower()
        if not canonical_url(url):
            return True
        low = url.lower()
        if (any(bad in low for bad in FORBIDDEN_DOMAINS + ("chndoi.org", "cnki.net", "cnki.com.cn"))
                or host_in(host, BROWSER_ONLY | ARCHIVE_HOSTS) or scholar_host(host)):
            return True
        if re.search(r"/(?:cdn-cgi/challenge-platform|anubis-challenge|captcha)(?:/|$)", parsed.path, re.I):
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
                    addrs = [str(info[4][0]) for info in infos if info[4]]
                    if not addrs:
                        return True
                    # Allow multi-label public domains routed through local TUN fake-IP (198.18.0.0/15)
                    if "." in host and all(_is_tun_fake_ip(a) for a in addrs):
                        return False
                    for addr in addrs:
                        if _is_non_public_ip(addr):
                            return True
                except OSError:
                    proxies = urllib.request.getproxies()
                    if "." in host and parsed.scheme.lower() in proxies and not urllib.request.proxy_bypass(host):
                        return False
                    return True
        return False
    except Exception:
        return True


_dns_cache = {}
_dns_lock = threading.Lock()


def public_url_validator(url):
    if is_unsafe_or_forbidden_url(url):
        return False
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    try:
        key = host, parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        return False
    now = time.monotonic()
    with _dns_lock:
        hit = _dns_cache.get(key)
    if hit and hit[0] > now:
        return hit[1]
    try:
        ipaddress.ip_address(host)
        is_ip_literal = True
    except ValueError:
        is_ip_literal = False
    try:
        infos = socket.getaddrinfo(*key, type=socket.SOCK_STREAM)
        addresses = tuple(dict.fromkeys(str(info[4][0]) for info in infos if info[4]))
    except (OSError, UnicodeError):
        addresses = ()
    if addresses and not any(_is_non_public_ip(a) for a in addresses):
        allowed: tuple[str, ...] | bool = addresses
    elif (not is_ip_literal and "." in host and addresses
          and all(_is_tun_fake_ip(a) for a in addresses)):
        # Local VPN/Clash TUN fake-IP pool (RFC 2544): keep IP pinning for TUN-only
        # (prevents DNS rebinding to loopback/metadata); transport skips pin when proxied.
        allowed = addresses
    elif (not is_ip_literal and "." in host and not addresses
          and parsed.scheme in urllib.request.getproxies()
          and not urllib.request.proxy_bypass(host)):
        allowed = True
    else:
        allowed = ()
    with _dns_lock:
        if len(_dns_cache) >= 512:
            _dns_cache.pop(next(iter(_dns_cache)))
        _dns_cache[key] = (now + (60 if allowed else 5), allowed)
    return allowed


def has_ambient_proxy(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    proxies = urllib.request.getproxies()
    if scheme not in proxies and "all" not in proxies:
        return False
    return not urllib.request.proxy_bypass(host)
