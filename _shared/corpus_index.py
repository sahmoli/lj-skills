"""Incremental, disposable index of explicitly selected local corpus directories."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path

from corpus_schema import clean_doi
from local_cache import cache_home

FOLDERS = {
    "books": ("book", "本地专著"),
    "media/texts": ("talk-essay", "本地经典长文"),
    "media/transcripts": ("podcast-interview", "本地访谈/播客"),
    "media/courses": ("podcast-interview", "本地课程"),
    "papers": ("journal-article", "本地论文"),
    "web": ("talk-essay", "本地网页长文"),
}
SCHOLARLY_FOLDERS = ("books", "papers")
MEDIA_FOLDERS = tuple(folder for folder in FOLDERS if folder not in SCHOLARLY_FOLDERS)
MEDIA_WORK_TYPES = frozenset({"podcast-interview", "video-talk", "audio"})
NON_SCHOLARLY_TYPES = MEDIA_WORK_TYPES | {"talk-essay", "web-guide", "web", "transcript", "caption"}
NON_SCHOLARLY_FORMATS = {"audio_asr", "youtube_captions", "bilibili_audio_asr", "bilibili_subtitles", "vtt", "srt"}
ROLE_FIELDS = ("role", "text_role", "kind", "work_type", "source_format", "source_kind")
NON_SCHOLARLY_LABELS = NON_SCHOLARLY_TYPES | NON_SCHOLARLY_FORMATS | {"catalog", "abstract", "guide"}
PROVENANCE_FIELDS = ("title", "doi", "year", "authors", "source_url", *ROLE_FIELDS)
# Separate the cache from older clients that index roles using frontmatter alone.
CORPUS_DB_NAME = "corpus-fts-v3.sqlite"
SCHOLARLY_SQL = """AND EXISTS(SELECT 1 FROM sources WHERE sources.root_key = files.root_key
                              AND sources.path = files.path AND sources.scholarly)"""
HAN = re.compile(r"[\u4e00-\u9fff]+")
WORDS = re.compile(r"[\u4e00-\u9fff]+|[^\W_\u4e00-\u9fff]+", re.UNICODE)


def is_scholarly_source(*metadata):
    """An explicit capture or reference-only role in either source excludes the file."""
    labels = {str(source.get(field) or "").strip().lower()
              for source in metadata for field in ROLE_FIELDS}
    return not (labels & NON_SCHOLARLY_LABELS)


def norm_title(title):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", title.lower())))


def title_core(title):
    t = unicodedata.normalize("NFKC", title.lower())
    t = re.split(r"[:：—–(（]", t, maxsplit=1)[0]
    t = re.sub(r"\b(?:\d+(?:st|nd|rd|th)|first|second|third|fourth|fifth)\s+ed(?:ition)?\b", "", t)
    return " ".join(re.findall(r"[^\W_]+", re.sub(r"第[一二三四五六七八九十\d]+版", "", t))[:5])


def norm_url(url):
    return re.sub(r"^https?://(?:www\.)?", "", url.strip().lower()).rstrip("/")


def _bigrams(word):
    return [word[i:i+2] for i in range(len(word)-1)] or [word]


def _expand(text):
    return HAN.sub(lambda m: " " + " ".join(_bigrams(m[0])) + " ", text)


def _fts_term(term):
    words = [bigram for w in WORDS.findall(term) for bigram in (_bigrams(w) if HAN.fullmatch(w) else [w])]
    return '"' + " ".join(words) + '"' if words else ""


@contextmanager
def _db(*, readonly=False):
    root = cache_home()
    path = root / CORPUS_DB_NAME
    if readonly:
        with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            yield db
        return
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS files (
                root_key TEXT, path TEXT, mtime_ns INTEGER, size INTEGER, folder TEXT,
                work_type TEXT, venue_label TEXT, slug TEXT, doi TEXT, title TEXT,
                title_norm TEXT, title_core TEXT, url_norm TEXT, year INTEGER,
                authors_json TEXT, aliases_json TEXT, PRIMARY KEY(root_key, path)
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
                root_key UNINDEXED, path UNINDEXED, slug, title, body, tokenize='unicode61'
            );
            CREATE TABLE IF NOT EXISTS snapshots (
                root_key TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, records TEXT
            );
            CREATE TABLE IF NOT EXISTS sources (
                root_key TEXT, path TEXT, meta TEXT, fts_rowid INTEGER,
                scholarly INTEGER NOT NULL, PRIMARY KEY(root_key, path)
            );
        """)
        for key in ("doi", "slug", "title_norm", "title_core", "url_norm"):
            db.execute(f"CREATE INDEX IF NOT EXISTS files_{key} ON files(root_key,{key})")
        yield db


def _excluded(path):
    parts = tuple(p.lower() for p in path.parts)
    return (any(p in {"_rejected", "_needs_review"} for p in parts)
            or any(parts[i:i+2] == ("30_work", "life") for i in range(len(parts)-1)))


def _scan(folder, recursive):
    try:
        with os.scandir(folder) as stream:
            entries = sorted(stream, key=lambda e: e.name.casefold())
    except FileNotFoundError:
        return
    for entry in entries:
        low = entry.name.lower()
        if low.startswith("_") or "wanted" in low or low.endswith("dossier.md") or low in {"readme.md", "index.md"}:
            continue
        if recursive and entry.is_dir(follow_symlinks=False) and not getattr(entry, "is_junction", lambda: False)():
            # Python before 3.12 lacks is_junction on DirEntry and Path.
            stat = entry.stat(follow_symlinks=False)
            if not getattr(stat, "st_file_attributes", 0) & 0x400:
                yield from _scan(entry.path, recursive)
        elif low.endswith((".md", ".pdf")) and entry.is_file(follow_symlinks=False):
            try:
                yield Path(entry.path), entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue


def _provenance_stamp(path):
    try:
        if not path.is_symlink():
            stat = path.stat()
            return stat.st_mtime_ns, stat.st_size
    except FileNotFoundError:
        pass
    return (0, 0)


def read_provenance(path):
    """Read the per-slug metadata used by local discovery and holdings."""
    entries = {}
    if path.is_symlink():
        return entries
    try:
        with path.open(encoding="utf-8-sig", errors="replace") as reader:
            for line in reader:
                try:
                    value = json.loads(line)
                    slug = str(value.get("slug") or "")
                    if slug:
                        entry = entries.setdefault(slug.lower(), {})
                        entry.update({key: value[key] for key in PROVENANCE_FIELDS if value.get(key)})
                        entry["slug"] = slug
                except (ValueError, AttributeError):
                    continue
    except FileNotFoundError:
        pass
    return entries


def matched_provenance(entries, path, metadata):
    slug = str(metadata.get("slug") or "").lower()
    keys = dict.fromkeys((path.stem.lower(), slug))
    return tuple(entries[key] for key in keys if key in entries)


def _provenance(path, row):
    stamp = _provenance_stamp(path)
    if row and tuple(row)[:2] == stamp:
        return stamp, json.loads(row[2]), False
    return stamp, read_provenance(path), True


def _source(raw):
    from search_local_corpus import parse_frontmatter

    meta, body = parse_frontmatter(raw)
    h1 = re.search(r"(?m)^#\s+(.+)$", body[:4000])
    meta["heading"] = h1[1].strip() if h1 else ""
    aliases = meta.get("aliases", "")
    meta["aliases"] = [a.strip().strip("\"'") for a in aliases.strip("[]").split(",") if a.strip()]
    return meta, body


def _sample_body(body: str, limit: int = 180000) -> str:
    if len(body) <= limit:
        return body
    third = limit // 3
    mid = len(body) // 2
    return body[:third] + "\n" + body[mid - third // 2:mid + third // 2] + "\n" + body[-third:]


def _sync(db, directory, recursive=True):
    folder = directory.resolve()
    if _excluded(folder):
        return None
    root = str(folder) + ("|tree" if recursive else "|flat")
    tag = "/".join(folder.parts[-2:]) if folder.parent.name == "media" else folder.name
    work_type, venue = FOLDERS.get(tag, ("journal-article", "本地论文"))
    # Fast read-only freshness check: avoid taking a write lock when the
    # directory tree and _provenance.jsonl are unchanged since last sync.
    scanned = list(_scan(folder, recursive))
    snapshot = db.execute("SELECT mtime_ns,size,records FROM snapshots WHERE root_key=?", (root,)).fetchone()
    prov_path = folder / "_provenance.jsonl"
    prov_stamp = _provenance_stamp(prov_path)
    if snapshot and tuple(snapshot)[:2] == prov_stamp:
        existing = {r["path"]: (r["mtime_ns"], r["size"]) for r in db.execute(
            "SELECT path, mtime_ns, size FROM files WHERE root_key=?", (root,))}
        if len(existing) == len(scanned) and all(
            existing.get(str(p)) == (st.st_mtime_ns, st.st_size) for p, st in scanned
        ):
            return root
    # Scan under the write transaction so an older filesystem snapshot cannot
    # overwrite another process's newer rows.
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = {r["path"]: r for r in db.execute(
            "SELECT path, mtime_ns, size FROM files WHERE root_key=?", (root,))}
        snapshot = db.execute("SELECT mtime_ns,size,records FROM snapshots WHERE root_key=?", (root,)).fetchone()
        stamp, provenance, prov_changed = _provenance(folder / "_provenance.jsonl", snapshot)
        if prov_changed or snapshot is None:
            db.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?)",
                       (root, *stamp, json.dumps(provenance, ensure_ascii=False)))
        for path, stat in _scan(folder, recursive):
            key = str(path)
            previous = old.pop(key, None)
            changed = not previous or (stat.st_mtime_ns, stat.st_size) != (previous["mtime_ns"], previous["size"])
            if not (changed or prov_changed):
                continue
            source = db.execute("SELECT meta,fts_rowid FROM sources WHERE root_key=? AND path=?", (root, key)).fetchone()
            body = None
            if changed or source is None:
                try:
                    base, body = _source(path.read_text(encoding="utf-8", errors="replace")) if path.suffix.lower() == ".md" else ({}, None)
                except OSError:
                    continue
            else:
                base = json.loads(source[0])
            slug = base.get("slug") or path.stem
            receipts = matched_provenance(provenance, path, base)
            prov = receipts[0] if receipts else {}
            title = str(prov.get("title") or base.get("title") or base.get("heading") or slug.replace("-", " "))
            doi = clean_doi(prov.get("doi") or base.get("doi")).lower()
            year = re.search(r"\b(?:19|20)\d\d\b", str(prov.get("year") or base.get("year") or slug))
            authors = prov.get("authors") or []
            if not isinstance(authors, list):
                authors = [str(authors)]
            aliases = list(dict.fromkeys(a for a in [path.stem, base.get("title"), base.get("heading"),
                                                    *base.get("aliases", [])] if a and a != title))
            db.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (root, key, stat.st_mtime_ns, stat.st_size, tag, work_type, venue, slug, doi, title,
                        norm_title(title), title_core(title), norm_url(base.get("url") or prov.get("source_url") or ""),
                        int(year[0]) if year else None, json.dumps(authors), json.dumps(aliases)))
            rowid = source[1] if source else None
            if body is not None:
                if rowid is not None:
                    db.execute("DELETE FROM docs_fts WHERE rowid=?", (rowid,))
                rowid = db.execute("INSERT INTO docs_fts VALUES (?,?,?,?,?)",
                                   (root, key, _expand(slug), _expand(title), _expand(_sample_body(body)))).lastrowid
            elif rowid is not None:
                db.execute("UPDATE docs_fts SET title=? WHERE rowid=? AND title<>?",
                           (_expand(title), rowid, _expand(title)))
            db.execute("INSERT OR REPLACE INTO sources VALUES (?,?,?,?,?)",
                       (root, key, json.dumps(base, ensure_ascii=False), rowid,
                        is_scholarly_source(base, *receipts)))
        for key in old:
            db.execute("DELETE FROM docs_fts WHERE rowid=(SELECT fts_rowid FROM sources WHERE root_key=? AND path=?)", (root, key))
            db.execute("DELETE FROM sources WHERE root_key=? AND path=?", (root, key))
            db.execute("DELETE FROM files WHERE root_key=? AND path=?", (root, key))
    return root


def sync_raw_root(raw_root: Path):
    with _db() as db:
        for folder in FOLDERS:
            _sync(db, raw_root / folder)


def _roots(db, dirs, recursive):
    roots = []
    for directory in dirs:
        root = _sync(db, directory, recursive)
        if root and root not in roots:
            roots.append(root)
    return roots


def _matches(db, roots, terms, limit, slug_filter="", include_body=False, *, scholarly=False):
    tokens = list(dict.fromkeys(x for t in terms if (x := _fts_term(t))))
    if not tokens or not roots or limit <= 0:
        return []
    placeholders = ",".join("?" for _ in roots)
    body_col = ", docs_fts.body AS fts_body" if include_body else ""
    scope = SCHOLARLY_SQL if scholarly else ""
    return db.execute(f"""
        SELECT * FROM (
            SELECT files.*{body_col}, bm25(docs_fts, 0,0,3,4,1) AS rank
            FROM docs_fts JOIN files USING(root_key,path)
            WHERE docs_fts MATCH ? AND docs_fts.root_key IN ({placeholders})
                AND instr(lower(files.path), ?) > 0 {scope}
            ORDER BY rank, files.path LIMIT ?
        )
    """, (" OR ".join(tokens), *roots, slug_filter.lower(), limit)).fetchall()


def search_fts_pages(dirs: list[Path], query: str, limit: int = 12,
                     slug_filter: str = "", recursive: bool = False, *, refresh: bool = False) -> list[Path]:
    """Rank a synchronized snapshot, building missing roots on first use.

    Call after sync_raw_root for warm queries or request a fresh filesystem
    pass when the caller cannot establish the snapshot's freshness.
    """
    terms = WORDS.findall(query)

    def rank(db, roots):
        rows = _matches(db, roots, terms, limit * 2, slug_filter)
        return list(dict.fromkeys(Path(r["path"]) for r in rows
                                  if not slug_filter or slug_filter.lower() in Path(r["path"]).stem.lower()))[:limit]

    if not refresh:
        # An already-synced snapshot needs neither schema initialization nor
        # a filesystem walk. Consumers still handle missing candidates when
        # opening them, since a file can disappear after any query.
        folders = [d.resolve() for d in dirs]
        keys = list(dict.fromkeys(str(d) + ("|tree" if recursive else "|flat")
                                  for d in folders if not _excluded(d)))
        try:
            with _db(readonly=True) as db:
                if all(db.execute("SELECT 1 FROM snapshots WHERE root_key=?", (k,)).fetchone() for k in keys):
                    return rank(db, keys)
        except sqlite3.OperationalError:
            pass
    with _db() as db:
        return rank(db, _roots(db, dirs, recursive))


def lookup_holdings_maps(scan_dirs: list[Path], *, scholarly=False) -> tuple[dict, dict, dict, dict, dict]:
    maps = ({}, {}, {}, {}, {})
    scope = SCHOLARLY_SQL if scholarly else ""
    with _db() as db:
        for root in _roots(db, scan_dirs, True):
            for r in db.execute(f"SELECT * FROM files WHERE root_key=? {scope} ORDER BY path DESC", (root,)):
                path = r["path"]
                for m, val, length in zip(maps, (r["doi"], r["slug"].lower(), r["title_norm"],
                                                  r["title_core"], r["url_norm"]), (1,1,6,10,10)):
                    if len(val) >= length:
                        m.setdefault(val, path)
                maps[1].setdefault(Path(path).stem.lower(), path)
                for alias in json.loads(r["aliases_json"]):
                    for m, val, minimum in ((maps[2], norm_title(alias), 6), (maps[3], title_core(alias), 10)):
                        if len(val) >= minimum:
                            m.setdefault(val, path)
    return maps


def recall_all_media_fts(raw_root: Path, anchor_terms: list[str], max_items: int = 25,
                         *, scholarly: bool | None = None) -> list[dict]:
    """Rank all roots, or a selected scholarly or media pool."""
    terms = list(dict.fromkeys(t.strip().lower() for t in anchor_terms if len(t.strip()) >= 2))
    if not terms:
        return []
    term_specs = [(t, _expand(t).strip() if HAN.search(t) else t,
                   bool(" " in t or (len(t) >= 4 and HAN.search(t)))) for t in terms]
    folders = FOLDERS if scholarly is None else SCHOLARLY_FOLDERS if scholarly else MEDIA_FOLDERS
    with _db() as db:
        rows = _matches(db, _roots(db, [raw_root / folder for folder in folders], True), terms,
                        max(max_items * 2, 60), include_body=True, scholarly=scholarly)
    scored = []
    for r in rows:
        path = Path(r["path"])
        title, slug = r["title"], r["slug"]
        title_slug = (title + " " + slug).lower()
        body = (r["fts_body"] or "").lower()
        hits = []
        score = 0
        title_hit = False
        for t, expanded_t, is_compound in term_specs:
            if t in title_slug:
                hits.append(t)
                title_hit = True
                score += 8 if is_compound else 5
            elif expanded_t in body:
                hits.append(t)
                score += (3 if is_compound else 1) + min(body.count(expanded_t), 2)
        if not (title_hit or (len(hits) >= 2 and score >= 6)):
            continue
        uri = path.as_uri()
        scored.append((score, r["folder"], str(path), dict(
            title=title, authors=json.loads(r["authors_json"])[:4], year=r["year"], venue=r["venue_label"],
            doi=r["doi"] or None, published_doi=r["doi"] or None, arxiv_id=None, openalex_id=None,
            cited_by_count=0, is_retracted=False, work_type=r["work_type"], language="zh" if HAN.search(title) else "en",
            topics=[], oa_pdf_url=uri, source_url=uri, local_path=str(path), slug=slug, in_local_corpus=True,
            abstract_snippet="本地命中: " + ", ".join(hits[:5]), routes=["local:" + r["folder"].split("/")[-1]],
            matched_queries=[])))
    order = {name: i for i, name in enumerate(FOLDERS)}
    scored.sort(key=lambda x: (-x[0], order.get(x[1], len(order)), x[2]))
    return [rec for _, _, _, rec in scored[:max_items]]
