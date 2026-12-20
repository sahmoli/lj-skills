"""Normalize public HTTP URLs and remove access material from saved URLs."""
import re
from urllib.parse import unquote, urlsplit, urlunsplit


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


def redact_urls(value):
    """Sanitize URL values in nested export records without modifying input rows."""
    if isinstance(value, dict):
        return {key: redact_urls(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_urls(item) for item in value]
    if isinstance(value, str) and value.lower().startswith(("http://", "https://")):
        return redact_url(value)
    return value
