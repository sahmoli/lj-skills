#!/usr/bin/env python3
"""Local-first full-text evidence search across anchored Markdown corpus (`_shared` v3.0).

Zero third-party dependencies (Python stdlib only).
Searches local Markdown conversions (default: $LJ_PAPERS_DIR or ./papers, plus optional
`--extra-dir` or `--all-raw` across `10_raw/{papers,books,media}` while physically isolating
`30_work/life/` and ignoring `*dossier.md` / `*wanted*.md` self-echo files):
  - Physical PDF page anchors (`<!-- pdf-p0001 -->`) -> exact page + Obsidian PDF++ link
  - JATS XML semantic anchors (`<!-- jats-sec:methods -->`) -> section locator (NEVER fabricates PDF page 1)
  - Unanchored Markdown -> explicit `locator_type: "unanchored"`, `page: null`, empty `pdf_link`
  - Optional `--use-qmd` hybrid lexical+vector recall boost when `qmd-win.exe` / `qmd` is installed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

PAGE_ANCHOR_RE = re.compile(r"<!--\s*pdf-p(\d{4})\s*-->")
JATS_ANCHOR_RE = re.compile(r"<!--\s*jats-([a-z0-9_.:-]+)\s*-->", re.IGNORECASE)
TEXT_ANCHOR_RE = re.compile(r"<!-- text-(para|cue):(\d+) -->")


def default_papers_dir() -> str:
    env_dir = os.environ.get("LJ_PAPERS_DIR", "").strip()
    if env_dir:
        return env_dir
    return str(Path.cwd() / "papers")


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    norm = text.lstrip("\ufeff")
    if not norm.startswith("---"):
        return {}, text
    end = norm.find("\n---", 3)
    if end == -1:
        return {}, text
    raw_fm = norm[3:end].strip()
    body = norm[end + 4 :]
    meta: dict[str, str] = {}
    for line in raw_fm.splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, body


def split_sections(body: str) -> list[dict[str, Any]]:
    """Split body into anchored chunks without ever fabricating PDF page numbers."""
    pdf_matches = list(PAGE_ANCHOR_RE.finditer(body))
    jats_matches = list(JATS_ANCHOR_RE.finditer(body))
    text_matches = list(TEXT_ANCHOR_RE.finditer(body))
    if text_matches:
        markers = sorted([*pdf_matches, *jats_matches, *text_matches], key=lambda marker: marker.start())
        out = []
        native = None
        for i, marker in enumerate(markers):
            if marker.re != TEXT_ANCHOR_RE:
                native = marker
                continue
            section = native[1] if native and native.re == JATS_ANCHOR_RE else ""
            page = int(native[1]) if native and native.re == PAGE_ANCHOR_RE else None
            end = markers[i + 1].start() if i + 1 < len(markers) else len(body)
            out.append({
                "locator_type": "caption-cue" if marker[1] == "cue" else "text-paragraph",
                "page": page,
                "section": section,
                "anchor": marker[0],
                "source_anchor": native[0] if native else "",
                "text": body[marker.end():end].strip(),
            })
        return out
    if pdf_matches:
        out: list[dict[str, Any]] = []
        for idx, m in enumerate(pdf_matches):
            pno = int(m.group(1))
            start = m.end()
            end = pdf_matches[idx + 1].start() if idx + 1 < len(pdf_matches) else len(body)
            out.append({
                "locator_type": "pdf-page",
                "page": pno,
                "section": "",
                "anchor": f"<!-- pdf-p{pno:04d} -->",
                "text": body[start:end].strip(),
            })
        return out

    if jats_matches:
        out = []
        for idx, m in enumerate(jats_matches):
            sec = m.group(1)
            start = m.end()
            end = jats_matches[idx + 1].start() if idx + 1 < len(jats_matches) else len(body)
            out.append({
                "locator_type": "jats-section",
                "page": None,
                "section": sec,
                "anchor": f"<!-- jats-{sec} -->",
                "text": body[start:end].strip(),
            })
        return out

    return [{
        "locator_type": "unanchored",
        "page": None,
        "section": "",
        "anchor": "",
        "text": body.strip(),
    }]


def tokenize_query(query: str) -> tuple[str, list[str]]:
    phrase = re.sub(r"\s+", " ", query.strip().lower())
    terms = [t for t in re.findall(r"[a-z0-9\u4e00-\u9fff]+", phrase) if len(t) >= 2]
    if not terms and phrase:
        terms = [phrase]
    return phrase, list(dict.fromkeys(terms))


def make_snippet(text: str, terms: list[str], phrase: str, max_chars: int = 340) -> str:
    flat = re.sub(r"\s+", " ", text).strip()
    low = flat.lower()
    pos = low.find(phrase) if phrase else -1
    if pos == -1:
        for t in terms:
            p = low.find(t)
            if p != -1:
                pos = p
                break
    if pos == -1:
        pos = 0
    start = max(0, pos - 110)
    end = min(len(flat), start + max_chars)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(flat) else ""
    return f"{prefix}{flat[start:end].strip()}{suffix}"


def _is_excluded_md(md_path: Path) -> bool:
    name_low = md_path.name.lower()
    if (name_low.startswith("_") or name_low.endswith("dossier.md") or "wanted" in name_low
            or name_low in {"readme.md", "index.md"}):
        return True
    posix = md_path.as_posix().lower()
    if "/30_work/life/" in posix or "/_rejected/" in posix or "/_needs_review/" in posix:
        return True
    return False


def _iter_md_files(dirs: list[Path], recursive: bool = False) -> list[Path]:
    seen: set[Path] = set()
    out: list[Path] = []
    for d in dirs:
        if not d.is_dir():
            continue
        it = sorted(d.rglob("*.md")) if recursive else sorted(d.glob("*.md"))
        for p in it:
            if _is_excluded_md(p):
                continue
            rp = p.resolve()
            if rp not in seen and not _is_excluded_md(rp) and rp.is_relative_to(d.resolve()):
                seen.add(rp)
                out.append(p)
    return out


def _qmd_boost_slugs(query: str, hub_root: Path | None) -> set[str]:
    candidates = []
    if hub_root:
        candidates.append(hub_root / "_system" / "runtime" / "qmd-win.exe")
    env_qmd = os.environ.get("LJ_QMD_BIN", "").strip()
    if env_qmd:
        candidates.insert(0, Path(env_qmd))
    which_qmd = shutil.which("qmd") or shutil.which("qmd-win.exe")
    if which_qmd:
        candidates.append(Path(which_qmd))
    qmd_bin = next((c for c in candidates if c.is_file()), None)
    if not qmd_bin:
        return set()
    try:
        proc = subprocess.run(
            [str(qmd_bin), "query", f"lex: {query}\nvec: {query}", "--no-rerank", "-n", "20"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=12,
            check=False,
        )
        if proc.returncode != 0:
            return set()
        return {Path(m).stem.lower() for m in re.findall(r"([A-Za-z0-9_./\\-]+\.md)", proc.stdout)}
    except Exception:
        return set()


def search_corpus(
    corpus_dir: Path,
    query: str,
    limit: int = 12,
    slug_filter: str = "",
    extra_dirs: list[Path] | None = None,
    recursive: bool = False,
    use_qmd: bool = False,
    *, isolated: bool = False,
    source_file: Path | None = None,
) -> list[dict[str, Any]]:
    phrase, terms = tokenize_query(query)
    if not terms:
        return []
    dirs = [corpus_dir] + list(extra_dirs or [])
    hub_root = corpus_dir.parent.parent if (corpus_dir.name in {"papers", "books", "media"} and corpus_dir.parent.name == "10_raw") else None
    qmd_slugs = _qmd_boost_slugs(query, hub_root) if use_qmd and not isolated else set()

    hits: list[dict[str, Any]] = []
    candidates = []
    # Confidential lookups must never refresh a shared database with corpus text.
    if source_file is not None:
        if not isolated or source_file.resolve().parent != corpus_dir.resolve():
            raise ValueError("exact file retrieval needs an isolated corpus path")
        candidates = [source_file]
    elif not isolated:
        import sqlite3
        from corpus_index import search_fts_pages
        try:
            candidates = search_fts_pages(dirs, query, limit=max(limit * 3, 30),
                                          slug_filter=slug_filter, recursive=recursive, refresh=True)
        except (OSError, sqlite3.Error):
            pass
    if not candidates:
        candidates = _iter_md_files(dirs, recursive=recursive)
    for md_path in candidates:
        if slug_filter and slug_filter.lower() not in md_path.stem.lower():
            continue
        try:
            raw = md_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        meta, body = parse_frontmatter(raw)
        if meta.get("privacy") == "private" and "/30_work/life/" in md_path.as_posix().lower():
            continue
        slug = meta.get("slug") or md_path.stem
        pdf_file = meta.get("pdf_file") or ""
        has_pdf = bool(pdf_file) or md_path.with_suffix(".pdf").exists()
        if not pdf_file and has_pdf:
            rel_folder = "10_raw/books" if md_path.parent.name == "books" else "10_raw/papers"
            pdf_file = f"{rel_folder}/{slug}.pdf"
        source_format = meta.get("source_format") or ("pdf" if has_pdf else "markdown")
        qmd_bonus = 3.0 if slug.lower() in qmd_slugs else 0.0

        for chunk in split_sections(body):
            chunk_text = chunk["text"]
            low = chunk_text.lower()
            matched_terms = [t for t in terms if t in low]
            if not matched_terms:
                continue
            tf_score = sum(min(low.count(t), 5) for t in matched_terms)
            coverage_bonus = (len(matched_terms) / len(terms)) * 5.0
            phrase_bonus = 6.0 if (len(terms) > 1 and phrase in low) else 0.0
            score = round(tf_score + coverage_bonus + phrase_bonus + qmd_bonus, 2)

            pno = chunk["page"]
            pdf_link = f"[[{pdf_file}#page={pno}]]" if (chunk["locator_type"] == "pdf-page" and pno is not None and has_pdf) else ""
            hit = {
                "score": score,
                "slug": slug,
                "title": meta.get("title") or slug,
                "authors_year": meta.get("authors_year") or "",
                "doi": meta.get("doi") or "",
                "source_format": source_format,
                "locator_type": chunk["locator_type"],
                "page": pno,
                "section": chunk["section"],
                "anchor": chunk["anchor"],
                "pdf_link": pdf_link,
                "md_path": str(md_path),
                "matched_terms": matched_terms,
                "snippet": make_snippet(chunk_text, matched_terms, phrase),
            }
            if chunk.get("source_anchor"):
                hit["source_anchor"] = chunk["source_anchor"]
            hits.append(hit)
    hits.sort(key=lambda h: (h["score"], len(h["matched_terms"])), reverse=True)
    return hits[:limit]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Search local anchored Markdown corpus before hitting external APIs.")
    ap.add_argument("--query", required=True, help="Search terms or exact phrase")
    ap.add_argument("--dir", default=default_papers_dir(), help="Primary directory of .md files (default: $LJ_PAPERS_DIR or ./papers)")
    ap.add_argument("--extra-dir", action="append", default=[], help="Additional corpus directory to scan (repeatable)")
    ap.add_argument("--all-raw", action="store_true", help="Also scan sibling books/ and media/ folders when --dir is under 10_raw/")
    ap.add_argument("--use-qmd", action="store_true", help="Apply optional qmd hybrid lexical+vector boost when available")
    ap.add_argument("--slug", default="", help="Optional substring filter on filename/slug")
    ap.add_argument("--limit", type=int, default=12, help="Max hits to return (default: 12)")
    ap.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown")
    args = ap.parse_args(argv)

    corpus_dir = Path(args.dir)
    if not corpus_dir.is_dir():
        print(f"Corpus directory not found: {corpus_dir}", file=sys.stderr)
        return 2

    extra = [Path(p) for p in args.extra_dir]
    recursive = False
    if args.all_raw and corpus_dir.parent.name == "10_raw":
        for sib in ("books", "media/texts", "media/transcripts", "media/courses", "web"):
            cand = corpus_dir.parent / sib
            if cand.is_dir() and cand != corpus_dir:
                extra.append(cand)
        recursive = True

    hits = search_corpus(
        corpus_dir,
        args.query,
        limit=args.limit,
        slug_filter=args.slug,
        extra_dirs=extra,
        recursive=recursive,
        use_qmd=args.use_qmd,
    )
    if args.json:
        print(json.dumps({"query": args.query, "corpus_dir": str(corpus_dir), "hits": hits}, ensure_ascii=False, indent=2))
        return 0

    if not hits:
        print(f"No local corpus hits for `{args.query}` in `{corpus_dir}`.")
        return 0

    print(f"### Local Corpus Hits for `{args.query}` ({len(hits)} matches)\n")
    for h in hits:
        doi_str = f" · `DOI: {h['doi']}`" if h["doi"] else ""
        if h["locator_type"] == "pdf-page" and h["page"] is not None:
            loc = f"p.{h['page']}"
            link = f" {h['pdf_link']}" if h["pdf_link"] else ""
        elif h["locator_type"] == "jats-section":
            loc = f"jats:{h['section']} (no PDF page)"
            link = ""
        else:
            loc = "unanchored (no PDF page)"
            link = ""
        print(f"- **{h['slug']}** ({loc}, score={h['score']}){link}{doi_str}")
        print(f"  > {h['snippet']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
