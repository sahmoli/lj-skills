"""Disposable local projections. Store digests and numeric term counts only."""
import hashlib
import json
import os
import sqlite3
import time
from urllib.parse import urlsplit
import re
from pathlib import Path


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
            self.db.execute("PRAGMA journal_mode=WAL")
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
                if row and hashlib.sha256((key+row[0]).encode()).hexdigest() == row[1]:
                    counts = json.loads(row[0])
                    if len(counts) == len(terms) and all(type(x) is int and 0 <= x <= 5 for x in counts):
                        return counts
            except (ValueError, TypeError, sqlite3.Error):
                pass
        text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        if len(text) > 180000:
            mid = len(text) // 2
            text = text[:60000] + "\n" + text[mid-30000:mid+30000] + "\n" + text[-60000:]
        text = text.lower()
        counts = [min(text.count(term), 5) for term in terms]
        if self.db:
            value = json.dumps(counts)
            try:
                self.db.execute("INSERT OR REPLACE INTO samples VALUES (?,?,?)",
                                (key, value, hashlib.sha256((key+value).encode()).hexdigest()))
            except sqlite3.Error:
                pass
        return counts


PRIVATE_FIELD = re.compile(
    r"(?:\b(?:authorization|bearer|cookie|password|credential|signature|access[_-]?token|api[_-]?key|"
    r"refresh[_-]?token|secret|sessionid|x-amz-|x-goog-signature)\b|[?&](?:sig|token|key)=)", re.I)


def metadata_get(namespace, url, headers, retrieve):
    """The opt-in public metadata cache is disposable; headers and URLs stay in memory."""
    if namespace is None or PRIVATE_FIELD.search(url) or any(
            k.lower() not in {"accept", "user-agent"} for k in headers):
        return retrieve()
    key = hashlib.sha256(json.dumps([str(namespace), url, sorted(headers.items())]).encode()).hexdigest()
    db = None
    try:
        root = cache_home()
        root.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(root / "metadata-v2.sqlite", timeout=1)
        db.execute("CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, body BLOB, sha TEXT, expires REAL)")
        row = db.execute("SELECT body, sha FROM responses WHERE key=? AND expires>?", (key, time.time())).fetchone()
        if row and isinstance(row[0], bytes) and hashlib.sha256(row[0]).hexdigest() == row[1]:
            db.close()
            return 200, row[0], None
    except (OSError, sqlite3.Error):
        if db:
            db.close()
        db = None
    try:
        status, body, error = retrieve()
        if db and status == 200 and body:
            text = body.decode("utf-8", errors="replace")
            valid = False
            try:
                if text.lstrip().startswith("<"):
                    from xml.etree.ElementTree import fromstring
                    valid = fromstring(body).tag.rsplit("}", 1)[-1] == "feed"
                else:
                    payload = json.loads(body)
                    host = urlsplit(url).hostname
                    fields = {"api.openalex.org": ("results", "id", "group_by"),
                              "api.crossref.org": ("message",), "api.datacite.org": ("data",),
                              "api.semanticscholar.org": ("data",), "www.ebi.ac.uk": ("resultList",),
                              "api.archives-ouvertes.fr": ("response",), "openlibrary.org": ("docs",),
                              "itunes.apple.com": ("results",)}
                    valid = (isinstance(payload, dict) and not {"error", "errors"}.intersection(payload)
                             and any(k in payload and isinstance(payload[k], (str, list, dict))
                                     for k in fields.get(host, ("results",))))
                    if host == "directory.doabooks.org":
                        valid = isinstance(payload, list) and all(isinstance(r, dict) for r in payload)
            except (ValueError, SyntaxError):
                pass
            if valid and not PRIVATE_FIELD.search(text):
                try:
                    db.execute("INSERT OR REPLACE INTO responses VALUES (?,?,?,?)",
                               (key, body, hashlib.sha256(body).hexdigest(), time.time() + 3600))
                    db.commit()
                except sqlite3.Error:
                    pass
        return status, body, error
    finally:
        if db:
            db.close()
