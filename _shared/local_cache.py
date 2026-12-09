"""Disposable local projections of term counts and validated public metadata."""
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def cache_home():
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "lj-skills-cache"


class SampleCache:
    def __init__(self):
        self.db = None

    def __enter__(self):
        try:
            directory = cache_home()
            directory.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(directory / "corpus-v1.sqlite", timeout=.15, isolation_level=None)
            # Switching journal mode can return BUSY immediately during
            # simultaneous cold opens, even with SQLite's busy timeout set.
            for attempt in range(8):
                try:
                    self.db.execute("PRAGMA journal_mode=WAL")
                    break
                except sqlite3.OperationalError as exc:
                    if attempt == 7 or not any(word in str(exc) for word in ("locked", "busy")):
                        raise
                    time.sleep(.025 * (attempt + 1))
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.execute("CREATE TABLE IF NOT EXISTS samples (key TEXT PRIMARY KEY, counts TEXT, sha TEXT)")
        except (OSError, sqlite3.Error):
            if self.db:
                self.db.close()
            self.db = None
        return self

    def __exit__(self, *_):
        if self.db:
            try:
                self.db.commit()
            except sqlite3.Error:
                self.db.rollback()
            finally:
                self.db.close()

    def term_counts(self, raw, terms):
        digest = hashlib.sha256(raw).hexdigest()
        key = hashlib.sha256(json.dumps([1, digest, terms], ensure_ascii=False).encode()).hexdigest()
        if self.db:
            try:
                row = self.db.execute("SELECT counts, sha FROM samples WHERE key=?", (key,)).fetchone()
                if row and hashlib.sha256((key + row[0]).encode()).hexdigest() == row[1]:
                    counts = json.loads(row[0])
                    if len(counts) == len(terms) and all(type(x) is int and 0 <= x <= 5 for x in counts):
                        return counts
            except (ValueError, TypeError, sqlite3.Error):
                pass
        text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        if len(text) > 180000:
            mid = len(text) // 2
            text = text[:60000] + "\n" + text[mid - 30000:mid + 30000] + "\n" + text[-60000:]
        text = text.lower()
        counts = [min(text.count(term), 5) for term in terms]
        if self.db:
            value = json.dumps(counts)
            try:
                self.db.execute("INSERT OR REPLACE INTO samples VALUES (?,?,?)",
                                (key, value, hashlib.sha256((key + value).encode()).hexdigest()))
            except sqlite3.Error:
                pass
        return counts


PRIVATE_FIELD = re.compile(
    r"(?:\b(?:authorization|bearer|cookie|password|credential|signature|access[_-]?token|api[_-]?key|"
    r"refresh[_-]?token|secret|sessionid|x-amz-|x-goog-signature)\b|[?&](?:sig|token|key)=)", re.I)
# Match credential/presigned-URL syntax inside public response bodies without
# falsely rejecting scientific prose containing words like "signature" or "secret".
PRIVATE_BODY_FIELD = re.compile(
    r"(?:[?&](?:sig|signature|token|key|api[_-]?key|access[_-]?token|x-amz-[^=&]+|x-goog-[^=&]+)=|"
    r"\b(?:x-amz-signature|x-amz-credential|x-amz-security-token|x-goog-signature|"
    r"access_token|refresh_token|api_key|sessionid)\b|"
    r"\bBearer\s+[A-Za-z0-9._\-]{8,})", re.I)

PUBLIC_SCHOLARLY_CACHE_HOSTS = frozenset({
    "api.openalex.org", "api.semanticscholar.org", "api.crossref.org",
    "api.datacite.org", "www.ebi.ac.uk", "api.archives-ouvertes.fr",
    "openlibrary.org", "itunes.apple.com", "directory.doabooks.org",
    "api.openaire.eu", "api.unpaywall.org", "api.fatcat.wiki",
    "pmc.ncbi.nlm.nih.gov", "eutils.ncbi.nlm.nih.gov", "export.arxiv.org",
})
ENTITY_TTL = 604800
SEARCH_TTL = 21600
_connections = threading.local()
_initialized_dbs: set[tuple[str, int, int]] = set()
_init_lock = threading.Lock()


def _identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino


@contextmanager
def _metadata_db():
    path = cache_home().resolve() / "metadata-v2.sqlite"
    if os.name == "nt":
        # SQLite's Windows file handles may deny unlink. Reuse the session
        # but detach the on-disk WAL between operations so it stays disposable.
        db = getattr(_connections, "session", None)
        if db is None:
            db = _connections.session = sqlite3.connect(":memory:", timeout=1, isolation_level=None)
        path.parent.mkdir(parents=True, exist_ok=True)
        attached = False
        try:
            try:
                db.execute("ATTACH DATABASE ? AS metadata", (str(path),))
            except sqlite3.OperationalError:
                try:
                    db.execute("DETACH DATABASE metadata")
                except sqlite3.Error:
                    pass
                db.execute("ATTACH DATABASE ? AS metadata", (str(path),))
            attached = True
            try:
                ident = (str(path), *_identity(path))
            except OSError:
                ident = None
            if ident is None or ident not in _initialized_dbs:
                db.execute("PRAGMA metadata.journal_mode=WAL")
                db.execute("CREATE TABLE IF NOT EXISTS metadata.responses (key TEXT PRIMARY KEY, body BLOB, sha TEXT, expires REAL)")
                try:
                    with _init_lock:
                        _initialized_dbs.add((str(path), *_identity(path)))
                except OSError:
                    pass
            yield db
        finally:
            if attached:
                try:
                    db.execute("DETACH DATABASE metadata")
                except sqlite3.Error:
                    pass
        return
    cached = getattr(_connections, "entry", None)
    try:
        identity = _identity(path)
    except FileNotFoundError:
        identity = None
    if cached and (cached[:2] != (path, identity) or identity is None):
        cached[2].close()
        _connections.entry = cached = None
    if cached:
        yield cached[2]
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=1, isolation_level=None)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, body BLOB, sha TEXT, expires REAL)")
        _connections.entry = (path, _identity(path), db)
        yield db
    finally:
        if getattr(_connections, "entry", None) is None:
            db.close()


def _valid_metadata(host, body):
    try:
        if body.lstrip().startswith(b"<"):
            from xml.etree.ElementTree import fromstring
            return fromstring(body).tag.rsplit("}", 1)[-1] == "feed"
        payload = json.loads(body)
        if host in {"directory.doabooks.org", "api.semanticscholar.org"} and isinstance(payload, list):
            return all(r is None or isinstance(r, dict) for r in payload)
        fields = {
            "api.openalex.org": ("results", "id", "group_by"),
            "api.crossref.org": ("message",), "api.datacite.org": ("data",),
            "api.semanticscholar.org": ("data", "paperId", "title", "externalIds"),
            "www.ebi.ac.uk": ("resultList",), "api.archives-ouvertes.fr": ("response",),
            "openlibrary.org": ("docs",), "itunes.apple.com": ("results",),
            "api.unpaywall.org": ("doi", "best_oa_location"),
            "api.fatcat.wiki": ("ident", "release", "results", "files"),
            "pmc.ncbi.nlm.nih.gov": ("records",), "eutils.ncbi.nlm.nih.gov": ("result", "esearchresult"),
        }
        return (isinstance(payload, dict) and not {"error", "errors"}.intersection(payload)
                and any(isinstance(payload.get(k), (str, list, dict)) for k in fields.get(host, ("results",))))
    except (ValueError, SyntaxError):
        return False


def metadata_get(namespace, url, headers, retrieve, *, ttl=None):
    """Cache validated public metadata. Authentication is never persisted."""
    safe_headers = {"accept", "user-agent"}
    parsed = urlsplit(url)
    host = parsed.hostname
    # Userinfo and unknown credential query fields remain ineligible.
    if namespace is None or parsed.username is not None:
        return retrieve()
    secret_values = []
    if host in PUBLIC_SCHOLARLY_CACHE_HOSTS:
        drop = {"api_key", "mailto", "email"}
        params = parse_qsl(parsed.query, keep_blank_values=True)
        secret_values.extend(v for k, v in params if k.lower() in drop and v)
        secret_values.extend(v.split()[-1] for k, v in headers.items()
                             if k.lower() in {"authorization", "x-api-key"} and v.split())
        if any(k.lower() in {"cookie", "proxy-authorization"} for k in headers):
            return retrieve()
        query = [(k, v) for k, v in params if k.lower() not in drop]
        url = urlunsplit(parsed._replace(query=urlencode(query), fragment=""))
        if PRIVATE_FIELD.search(parsed.path) or any(
            PRIVATE_FIELD.search(k) or PRIVATE_BODY_FIELD.search("?" + k + "=" + v) for k, v in query
        ):
            return retrieve()
        # The registry user agent can carry the same mailto contact as the URL.
        headers = {k.lower(): re.sub(r"mailto:[^\s)]+", "mailto:", v, flags=re.I)
                   for k, v in headers.items() if k.lower() in safe_headers}
    elif PRIVATE_FIELD.search(url) or any(k.lower() not in safe_headers for k in headers):
        return retrieve()
    key = hashlib.sha256(json.dumps([str(namespace), url, sorted(headers.items())]).encode()).hexdigest()
    try:
        with _metadata_db() as db:
            row = db.execute("SELECT body, sha FROM responses WHERE key=? AND expires>?",
                             (key, time.time())).fetchone()
            if row and isinstance(row[0], bytes) and hashlib.sha256(row[0]).hexdigest() == row[1]:
                return 200, row[0], None
    except (OSError, sqlite3.Error):
        pass
    status, body, error = retrieve()
    if status == 200 and body:
        content = body.decode("utf-8", errors="replace")
    else:
        content = ""
    if (content and not PRIVATE_BODY_FIELD.search(content)
            and not any(v in content or json.dumps(v, ensure_ascii=True)[1:-1] in content for v in secret_values)
            and _valid_metadata(host, body)):
        try:
            with _metadata_db() as db:
                db.execute("INSERT OR REPLACE INTO responses VALUES (?,?,?,?)",
                           (key, body, hashlib.sha256(body).hexdigest(),
                            time.time() + (3600 if ttl is None else ttl)))
        except (OSError, sqlite3.Error):
            pass
    return status, body, error
