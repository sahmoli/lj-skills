"""Append acquisition evidence without persisting request or response secrets."""
import datetime as dt
import hashlib
import json
import re
import threading
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from _lj.store import writer_lock


def canonical_url(url):
    try:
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


def redact_url(url):
    parts = urlsplit(canonical_url(url))
    path = parts.path
    # Archive paths can embed an entire URL. Never persist embedded userinfo.
    path = re.sub(r"(?i)(https?://)[^/]*@", r"\1", path)
    path = re.sub(r"(?i)(/(?:token|session|auth|signature|password|credential)[=/])[^/]+", r"\1redacted", path)
    return urlunsplit(parts._replace(path=path, query=""))[:2048]


def candidate_id(url):
    return hashlib.sha256(canonical_url(url).encode()).hexdigest()[:24] if url else None


def merge_candidates(existing, incoming):
    """Keep the first route and all source labels for each normalized URL."""
    by_url = {canonical_url(candidate["url"]): candidate for candidate in existing}
    for candidate in incoming:
        key = canonical_url(candidate["url"])
        if not key:
            continue
        sources = candidate.get("discovered_by") or [candidate["source_api"]]
        if key in by_url:
            retained = by_url[key]
            retained["discovered_by"] = list(dict.fromkeys(retained["discovered_by"] + sources))
            if not retained.get("source_kind") and candidate.get("source_kind"):
                retained["source_kind"] = candidate["source_kind"]
            if candidate.get("strict_public") and not retained.get("headers"):
                retained["strict_public"] = True
            continue
        retained = {**candidate, "discovered_by": list(sources)}
        existing.append(retained)
        by_url[key] = retained


class AttemptLedger:
    def __init__(self, path):
        self.path = Path(path)
        self.run_id = uuid.uuid4().hex
        self.retry_hints = {}
        self.lock = threading.Lock()

    def record_retry(self, item_key, source, deadline):
        with self.lock:
            key = (item_key, source)
            self.retry_hints[key] = max(self.retry_hints.get(key, ""), deadline)

    def next_retry_at(self, item_key, sources):
        with self.lock:
            return max((self.retry_hints.get((key, source), "") for key in (item_key, "batch") for source in sources),
                       default="")

    def append(self, *, item_key, phase, source, operation, url="", parent_candidate_id=None,
               attempt=1, http_status=None, outcome="", retryable=False, retry_after_s=0.0,
               elapsed_ms=0, access_basis=None, artifact_sha256=None, verification=None,
               discovered_by=(), wayback=None):
        safe_url = redact_url(url)
        parts = urlsplit(safe_url)
        event = dict(schema="lj-acquisition-event/v1",
                     ts=dt.datetime.now(dt.timezone.utc).isoformat(), run_id=self.run_id,
                     item_key=item_key[:512], candidate_id=candidate_id(url),
                     parent_candidate_id=parent_candidate_id, phase=phase, source=source,
                     operation=operation, origin=f"{parts.scheme}://{parts.netloc}" if parts.hostname else None,
                     url_redacted=safe_url or None, attempt=attempt, http_status=http_status, outcome=outcome,
                     retryable=retryable, retry_after_s=retry_after_s, elapsed_ms=elapsed_ms,
                     access_basis=access_basis, artifact_sha256=artifact_sha256,
                     verification={key: verification[key] for key in (
                         "status", "role", "doi_found", "jav_version", "citation_ready")
                         if key in verification} if verification else None,
                     discovered_by=list(discovered_by))
        if wayback:
            event.update(wayback_original_url=redact_url(wayback["original_url"]),
                         wayback_timestamp=wayback["timestamp"],
                         wayback_archive_url=redact_url(wayback["archive_url"]),
                         wayback_digest=wayback["digest"], wayback_mimetype=wayback["mimetype"])
        with writer_lock(self.path), self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(event, ensure_ascii=True) + "\n")


def project_state(store, key, outcome, **receipt):
    state = outcome["legacy_state"]
    if outcome["retry_pending"] and state not in {"timeout_retryable", "rate_limited"}:
        state = "timeout_retryable"
    return store.update(key, state, outcome=outcome, **receipt)
