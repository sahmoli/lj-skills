#!/usr/bin/env python3
"""Unified corpus, manifest, fetch-state, wanted-note & provenance schema (stdlib only).

Shared across `lj-search`, `lj-fetch`, `lj-read`, `lj-synthesis`, and `lj-cite`.
Enforces:
  1. Work-cluster deduplication (`work_cluster_id`) linking preprints (arXiv/bioRxiv)
     and published Versions of Record (`published_doi`) so syntheses never double-count.
  2. Per-item acquisition state machine (`fetch-state.json`) separating retryable transient
     states (`queued`, `timeout_retryable`) from terminal states (`verified_main`,
     `verified_si`, `fetched_jats`, `needs_review`, `waf_blocked`,
     `paywalled_institutional`, `no_oa`).
  3. Atomic `wanted.md` parsing, emission (gated on terminal state), and `[x]` checkoff.
  4. Append-only `_provenance.jsonl` with content SHA-256 and TDM/licence scope.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing
import re
import unicodedata
from pathlib import Path
from typing import Any

ARXIV_RE = re.compile(
    r"(?:arxiv:\s*|10\.48550/arxiv\.|arxiv\.org/(?:abs|pdf)/)"
    r"(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+/\d{7}(?:v\d+)?)",
    re.IGNORECASE,
)

STOPWORDS = {
    "the", "a", "an", "of", "on", "in", "for", "and", "to", "is", "are", "was", "were",
    "with", "from", "by", "at", "as", "or", "via", "into", "their", "its", "this", "that",
}

TERMINAL_FETCH_STATES = {
    "verified_main",
    "verified_si",
    "verified_review",
    "fetched_jats",
    "doi_mismatch",
    "needs_review",
    "waf_blocked",
    "paywalled_institutional",
    "no_oa",
    "no_doi",
}

RETRYABLE_FETCH_STATES = {
    "queued",
    "in_progress",
    "timeout_retryable",
    "network_retryable",
    "rate_limited",
}


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


from file_cas import atomic_write, sha256_file  # noqa: E402


def clean_doi(doi: str | None) -> str:
    s = (doi or "").strip()
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.I)
    s = re.sub(r"^doi:\s*", "", s, flags=re.I)
    return s.strip().rstrip(".,;)>]")


def strict_doi(value: str | None) -> str:
    """Normalize a standalone DOI or a credential-free DOI resolver URL."""
    from urllib.parse import unquote, urlsplit

    if value is None or value == "":
        return ""

    def unsafe(text):
        return any(ch in "?#\\" or ch.isspace() or unicodedata.category(ch) in {"Cc", "Cf"} for ch in text)

    if not isinstance(value, str) or unsafe(value):
        raise ValueError("Invalid DOI")
    if re.match(r"^https?://", value, re.I):
        parts = urlsplit(value)
        standard_port = 443 if parts.scheme == "https" else 80
        if (parts.hostname not in {"doi.org", "dx.doi.org"} or parts.username is not None
                or parts.port not in (None, standard_port)):
            raise ValueError("Invalid DOI resolver")
        value = unquote(parts.path.removeprefix("/"), errors="strict")
    else:
        value = re.sub(r"^doi:", "", value, flags=re.I)
    decoded = value
    for _ in range(5):
        if unsafe(decoded):
            raise ValueError("Invalid DOI")
        following = unquote(decoded, errors="strict")
        if following == decoded:
            break
        decoded = following
    else:
        raise ValueError("Invalid DOI")
    if not re.fullmatch(r"10\.[0-9]{4,9}/\S+", value):
        raise ValueError("Invalid DOI")
    return value


def extract_arxiv_id(text: str | None) -> str | None:
    if not text:
        return None
    m = ARXIV_RE.search(text)
    if m:
        return m.group(1)
    bare = re.fullmatch(r"\s*(\d{4}\.\d{4,5}(?:v\d+)?)\s*", text)
    return bare.group(1) if bare else None


def normalize_title_key(title: str | None) -> str:
    if not title:
        return ""
    s = unicodedata.normalize("NFKC", title).lower()
    # Preserve all Unicode letters/digits (Latin diacritics, Cyrillic, Kana, Hangul, Han, Arabic)
    words = [w for w in re.findall(r"[^\W_]+", s, re.UNICODE) if w not in STOPWORDS]
    return " ".join(words)


def extract_first_author_key(authors: list[str] | str | None) -> str:
    raw = ""
    if isinstance(authors, list) and authors:
        raw = str(authors[0] or "")
    elif isinstance(authors, str):
        raw = re.split(r"\s+et\s+al\.?|[,;&\d(]", authors, maxsplit=1)[0]
    raw = unicodedata.normalize("NFKC", raw).lower()
    parts = [p for p in re.findall(r"[^\W_\d]+", raw, re.UNICODE) if len(p) >= 2]
    return parts[-1] if parts else "anon"


def compute_work_cluster_id(rec: dict[str, Any]) -> str:
    """Stable work-level ID collapsing a preprint and its published VoR into one cluster."""
    pub_doi = clean_doi(rec.get("published_doi"))
    if pub_doi:
        return f"doi:{pub_doi.lower()}"
    tkey = normalize_title_key(rec.get("title"))
    akey = extract_first_author_key(rec.get("authors") or rec.get("authors_year"))
    if tkey and len(tkey) >= 16 and akey != "anon":
        digest = hashlib.sha1(f"{akey}|{tkey}".encode("utf-8")).hexdigest()[:12]
        return f"work:{akey}-{digest}"
    doi = clean_doi(rec.get("doi"))
    if doi and not doi.lower().startswith("10.48550/arxiv."):
        return f"doi:{doi.lower()}"
    aid = extract_arxiv_id(rec.get("arxiv_id") or doi)
    if aid:
        clean_aid = re.sub(r"v\d+$", "", aid.lower())
        return f"arxiv:{clean_aid}"
    if doi:
        return f"doi:{doi.lower()}"
    slug = (rec.get("slug") or "").strip().lower()
    return f"slug:{slug}" if slug else f"anon:{hashlib.sha1(json.dumps(rec, sort_keys=True, default=str).encode()).hexdigest()[:10]}"


def slugify_paper(year: int | str | None, first_author: str, short_title: str) -> str:
    yr_m = re.search(r"\b(18|19|20)\d{2}\b", str(year or ""))
    yr = yr_m.group(0) if yr_m else "nd"
    au = re.sub(r"[^a-z0-9]+", "-", extract_first_author_key(first_author)).strip("-") or "anon"
    words = [
        w
        for w in re.findall(r"[a-z0-9]+", (short_title or "").lower())
        if w not in STOPWORDS and len(w) >= 2
    ]
    tail = "-".join(words[:4]) or "paper"
    return f"{yr}-{au}-{tail}"[:64].rstrip("-")


def infer_licence_scope(license_str: str | None, oa_status: str | None, source_api: str = "") -> tuple[str, str]:
    """Return (licence_scope, permitted_processor) per RAISE/TDM governance."""
    lic = (license_str or "").strip().lower()
    st = (oa_status or "").strip().lower()
    if any(k in lic for k in ("cc-by", "cc0", "public-domain", "pdm")):
        return (lic or "open-cc"), "local_and_cloud_llm"
    if st in ("gold", "diamond") and not lic:
        return "oa-unspecified-verify-redistribution", "local_and_authorized_analysis"
    if "user" in st or source_api == "local-ingest":
        return "local-research-copy-no-redistribution", "local_or_private_session_only"
    return (lic or st or "personal-research-copy"), "local_or_private_session_only"


class FetchStateStore:
    """Crash-safe per-item acquisition state machine (`fetch-state.json`)."""

    def __init__(self, path: Path, defer_json_flush: bool = False):
        from file_cas import writer_lock

        self.path = path
        self.db_path = path.with_suffix(".sqlite")
        self.defer_json_flush = defer_json_flush
        self._last_flush = time.monotonic()
        with writer_lock(path), closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS items (key TEXT PRIMARY KEY, record TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS projection (mtime INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS cooldowns (scope TEXT PRIMARY KEY, next_retry_at TEXT NOT NULL)")
            with db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT mtime FROM projection").fetchone()
                if path.is_file() and path.stat().st_mtime_ns > (row[0] if row else 0):
                    try:
                        records = json.loads(path.read_text(encoding="utf-8-sig")).get("items", {})
                    except (ValueError, AttributeError):
                        records = {}
                    if isinstance(records, dict):
                        for key, rec in records.items():
                            if not isinstance(rec, dict):
                                continue
                            current = self._get(db, key)
                            if current is None or rec.get("updated_at", "") > current.get("updated_at", ""):
                                self._put(db, key, rec)
                    try:
                        cooldowns = json.loads(path.read_text(encoding="utf-8-sig")).get("cooldowns", {})
                    except (ValueError, AttributeError):
                        cooldowns = {}
                    if isinstance(cooldowns, dict):
                        for scope, deadline in cooldowns.items():
                            if isinstance(deadline, str):
                                self._put_cooldown(db, scope, deadline)
                    self._mark_projection(db)

    def _connect(self):
        return sqlite3.connect(self.db_path, timeout=15)

    def _mark_projection(self, db):
        db.execute("DELETE FROM projection")
        db.execute("INSERT INTO projection VALUES (?)", (self.path.stat().st_mtime_ns,))

    @staticmethod
    def _get(db, key):
        row = db.execute("SELECT record FROM items WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def _put(db, key, rec):
        from url_policy import redact_urls

        db.execute("INSERT OR REPLACE INTO items VALUES (?, ?)", (key, json.dumps(redact_urls(rec), ensure_ascii=False)))

    def get(self, key: str) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            return self._get(db, key)

    @property
    def data(self):
        with closing(self._connect()) as db:
            return self._project(db)

    @staticmethod
    def _project(db):
        return {"schema_version": "lj-fetch-state/v3", "updated_at": utc_now_iso(),
                "items": {key: json.loads(rec) for key, rec in db.execute("SELECT key,record FROM items ORDER BY key")},
                "cooldowns": dict(db.execute("SELECT scope,next_retry_at FROM cooldowns ORDER BY scope"))}

    @staticmethod
    def _put_cooldown(db, scope, deadline):
        db.execute("INSERT INTO cooldowns VALUES (?,?) ON CONFLICT(scope) DO UPDATE "
                   "SET next_retry_at = MAX(cooldowns.next_retry_at, excluded.next_retry_at)", (scope, deadline))

    def record_cooldown(self, scopes, deadline):
        with closing(self._connect()) as db, db:
            for scope in scopes:
                self._put_cooldown(db, scope, deadline)

    def cooldown(self, scopes, now):
        with closing(self._connect()) as db:
            return max((row[0] for scope in scopes for row in db.execute(
                "SELECT next_retry_at FROM cooldowns WHERE scope=? AND next_retry_at>?", (scope, now))), default="")

    def update(
        self,
        key: str,
        state: str,
        *,
        slug: str = "",
        doi: str = "",
        title: str = "",
        attempts: list[str] | None = None,
        artifact_path: str = "",
        si_paths: list[str] | None = None,
        sha256: str = "",
        retry_count: int | None = None,
        detail: str = "",
        outcome: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            prev = self._get(db, key) or {}
            rec = self._merge(prev, key, state, slug, doi, title, attempts, artifact_path,
                              si_paths, sha256, retry_count, detail)
            if outcome:
                rec.update(outcome)
            self._put(db, key, rec)
        if not self.defer_json_flush or time.monotonic() - self._last_flush >= 15:
            self.flush()
        return rec

    @staticmethod
    def _merge(prev, key, state, slug, doi, title, attempts, artifact_path,
               si_paths, sha256, retry_count, detail):
        rc = retry_count if retry_count is not None else int(prev.get("retry_count", 0))
        if state in ("timeout_retryable", "network_retryable", "rate_limited"):
            rc += 1
        merged_attempts = list(prev.get("attempts") or [])
        for att in attempts or []:
            if att not in merged_attempts:
                merged_attempts.append(att)
        merged_si = list(prev.get("si_paths") or [])
        for sp in si_paths or []:
            if sp not in merged_si:
                merged_si.append(sp)
        rec = {
            "key": key,
            "slug": slug or prev.get("slug", ""),
            "doi": doi or prev.get("doi", ""),
            "title": title or prev.get("title", ""),
            "state": state,
            "is_terminal": state in TERMINAL_FETCH_STATES,
            "retry_count": rc,
            "artifact_path": artifact_path or prev.get("artifact_path", ""),
            "si_paths": merged_si,
            "sha256": sha256 or prev.get("sha256", ""),
            "detail": detail or prev.get("detail", ""),
            "attempts": merged_attempts[-20:],
            "updated_at": utc_now_iso(),
        }
        return rec

    def flush(self) -> None:
        from file_cas import writer_lock

        # Serialize projections, not upserts. A concurrent upsert after the
        # snapshot remains in WAL and is included in the next projection.
        with writer_lock(self.path), closing(self._connect()) as db, db:
            payload = json.dumps(self._project(db), ensure_ascii=False, indent=2) + "\n"
            tmp = None
            try:
                with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent,
                                                 prefix=".fetch-state-", suffix=".tmp", delete=False) as tf:
                    tmp = Path(tf.name)
                    tf.write(payload)
                os.replace(tmp, self.path)
                self._mark_projection(db)
                self._last_flush = time.monotonic()
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)

    save = flush


def parse_wanted_note(note_path: Path, *, for_remote: bool = False) -> list[dict[str, Any]]:
    """Parse unchecked `- [ ]` entries from house-format `*wanted*.md` notes."""
    text = note_path.read_text(encoding="utf-8-sig")
    if for_remote:
        from urllib.parse import urlsplit
        from _lj.policy import Denied, check_agent_source
        check_agent_source(text)
        for url in re.findall(r"""https?://[^\s<>`"'\]]+""", text, re.I):
            try:
                host = urlsplit(url).hostname
            except ValueError:
                continue
            if host in {"doi.org", "dx.doi.org"}:
                try:
                    strict_doi(url)
                except ValueError:
                    raise Denied() from None
    lines = text.splitlines()
    items: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None

    for line in lines:
        m_item = re.match(r"^\s*-\s*\[\s*\]\s+(.*)$", line)
        if m_item:
            if cur:
                items.append(cur)
            rest = m_item.group(1)
            slug_m = re.search(r"`([^`]+?)(?:\.pdf)?`", rest, re.I)
            slug = slug_m.group(1).strip() if slug_m else ""
            kind_m = re.search(r"—\s*\[([^\]]+)\]", rest)
            kind_label = kind_m.group(1).strip() if kind_m else ""
            kind = "book" if kind_label in {"报告", "专著", "书籍", "book", "report"} else "paper"
            rest_after_dash = rest.split("—", 1)[1] if "—" in rest else rest
            rest_no_bold = re.sub(r"\*\*.*?\*\*", "", rest_after_dash)
            italic_matches = [
                m.group(1).strip()
                for m in re.finditer(r"(?<!\*)\*([^*]+)\*(?!\*)", rest_no_bold)
                if m.group(1).strip()
            ]
            # Ignore short parenthetical status prefixes like *(可选版本补充)*
            non_tag_italics = [
                it for it in italic_matches
                if not re.fullmatch(r"[（(][^()（）]{1,24}[）)]", it)
            ]
            title = (non_tag_italics[0] if non_tag_italics else (italic_matches[0] if italic_matches else ""))
            ay_m = re.search(r"—\s*(?:\[[^\]]+\]\s*)?([^·*]+?)(?:·|\*|$)", rest)
            authors_year = ay_m.group(1).strip() if ay_m else ""
            venue_m = re.search(r"\(([^()]+)\)\s*$", rest)
            venue = venue_m.group(1).strip() if venue_m else ""
            doi_inline = re.search(r"(10\.\d{4,9}/[^\s\])>`\"']+)", rest)
            cur = {
                "slug": slug,
                "kind": kind,
                "doi": clean_doi(doi_inline.group(1)) if doi_inline else "",
                "arxiv_id": "",
                "title": title,
                "authors_year": authors_year,
                "venue": venue,
                "why_read": "",
                "known_oa_url": "",
                "wanted_note": str(note_path),
            }
            continue

        if re.match(r"^\s*-\s*\[[xX]\]\s+", line) or line.lstrip().startswith("## "):
            if cur:
                items.append(cur)
                cur = None
            continue

        if cur and line.startswith(("  ", "\t")):
            if not cur["doi"]:
                dm = re.search(r"(10\.\d{4,9}/[^\s\])>`\"']+)", line)
                if dm:
                    cur["doi"] = clean_doi(dm.group(1))
            if not cur.get("arxiv_id"):
                aid = extract_arxiv_id(line)
                if aid:
                    cur["arxiv_id"] = aid
            wm = re.search(r"(?:用途|关注切面)[：:]\s*(.+)$", line)
            if wm:
                cur["why_read"] = wm.group(1).strip()
            if not cur.get("known_oa_url"):
                um = re.search(r"(?:浏览器直下|直链|OA\s*URL|pdf_url)[：:]\s*<?(https?://[^\s>)]+)>?", line, re.I)
                if um and "doi.org/" not in um.group(1).lower():
                    cur["known_oa_url"] = um.group(1).strip()
        elif cur and not line.strip():
            items.append(cur)
            cur = None

    if cur:
        items.append(cur)
    return items


def atomic_check_off_wanted(note_path: Path, slug: str, doi: str) -> bool:
    """Atomically mark `- [ ]` -> `- [x]` for an exact verified DOI/slug match."""
    if not note_path.is_file():
        return False
    original = note_path.read_bytes()
    expected = hashlib.sha256(original).hexdigest()
    raw = original.decode("utf-8-sig")
    lines = raw.splitlines(keepends=True)
    changed = False
    target_doi = clean_doi(doi).lower()
    if not re.fullmatch(r"10\.\d{4,9}/\S+", target_doi):
        return False  # A filename alone does not establish identity.
    doi_pat = re.compile(rf"(?<![0-9A-Za-z.-]){re.escape(target_doi)}(?![0-9A-Za-z._/-])", re.I) if target_doi else None

    for i, line in enumerate(lines):
        if not re.match(r"^\s*-\s*\[\s*\]\s+", line):
            continue
        end = i + 1
        while end < len(lines) and not re.match(r"^\s*-\s*\[", lines[end]) and not lines[end].startswith("#"):
            end += 1
        block = "\n".join(lines[i:end])
        slug_hit = bool(slug and (f"`{slug.lower()}.pdf`" in line.lower() or f"`{slug.lower()}`" in line.lower() or f"**{slug.lower()}.pdf**" in line.lower()))
        doi_hit = bool(doi_pat and doi_pat.search(block))
        if doi_hit and (slug_hit or not slug):
            lines[i] = re.sub(r"^(\s*-\s*)\[\s*\]", r"\1[x]", line, count=1)
            changed = True
            break

    if not changed:
        return False

    prefix = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    atomic_write(note_path, prefix + "".join(lines).encode("utf-8"), expected)
    return True


def append_provenance(ledger_path: Path, record: dict[str, Any]) -> None:
    """Append a normalized provenance entry with TDM/licence scope and cluster ID."""
    enriched = dict(record)
    lic_scope, perm_proc = infer_licence_scope(
        enriched.get("license"), enriched.get("oa_status"), enriched.get("source_api", "")
    )
    enriched.setdefault("licence_scope", lic_scope)
    enriched.setdefault("permitted_processor", perm_proc)
    enriched.setdefault("work_cluster_id", compute_work_cluster_id(enriched))
    enriched.setdefault("logged_at", utc_now_iso())
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    from file_cas import writer_lock

    with writer_lock(ledger_path), ledger_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(enriched, ensure_ascii=False) + "\n")
