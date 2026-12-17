#!/usr/bin/env python3
"""Stage 0 Deterministic Completeness, Region Indexer, XLSX/Table Parser, Security & Vault Pedigree Radar (`lj-read` v5.0).

Zero-token offline preflight executed BEFORE deep reading:
  1. **Completeness, Methods-in-SI & Security Gate:**
     - Audits `<!-- pdf-pNNNN -->` sequence continuity, un-OCRed blank pages vs figure plates,
       JATS `<table-wrap>` cell parity, mid-sentence EOF truncation, and `methods_in_missing_si`
       (short-format Science/Nature/PNAS papers lacking main-text Methods without local `-si*.pdf`).
     - Scans text and microscopic/invisible PDF spans for hidden prompt-injection instructions.
  2. **Agentero-Style Typed Region & Table/XLSX Index (`regions` + `tabular_supplements`):**
     - Indexes `#section`, `#figure`, `#table`, `#formula`, and `#algorithm` anchors with 1-based
       physical page numbers, normalized `[0, 1]` bounding boxes, and PDF-point `rect` coordinates
       (`x0,y0,x1,y1`) directly usable in Obsidian `PDF++` `&rect=...` visual crops (via PyMuPDF
       `find_tables()` and image/caption layout inspection when PDF is present).
     - Parses `.xlsx` supplementary workbooks (and `.xlsx` inside `.zip` bundles) via pure stdlib
       `zipfile + xml.etree.ElementTree` with zip-bomb guards, surfacing sheet names, headers,
       row counts, and exact Excel cell coordinates (e.g., `Table_S1!D14`).
  3. **Local Vault Familiar-Reference & Dataset-Lineage Collision Radar (`vault_radar`):**
     - Extracts `dataset_fingerprint` (named databases such as BioTIME/PREDICTS/GBIF/BBS/NEON/TRY,
       data repository DOIs, coordinate cues, and study-year ranges).
     - Intersects referenced DOIs and dataset fingerprints against local corpus files (`10_raw/`
       or `--corpus-dir`) to surface familiar papers already in the user's library, local papers
       citing this work, and potential cross-paper dataset/site reuse collisions.
  4. **Bounded Static Code Audit (`--audit-code`) & Dual-Crop 300-DPI Figure Renderer (`--render-figures-dir`).**
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from corpus_schema import clean_doi  # noqa: E402
from pdf_highlight import BOILERPLATE_RE  # noqa: E402
from search_local_corpus import parse_frontmatter  # noqa: E402
from tabular_parse import (  # noqa: E402
    SUPPORTED_TABULAR_EXTS,
    UNSUPPORTED_BINARY_EXTS,
    TabularParseError,
    parse_tabular_bytes,
    sha256_bytes as _sha256_bytes,
    sha256_file as _sha256_file,
)
from workbench import VALID_PROFILES, detect_workbench, format_pdf_locator  # noqa: E402

from _lj.store import atomic_write, report_conflicts

PREFLIGHT_VERSION = "lj-preflight/v5.0"

MAX_ZIP_ENTRIES = 200
MAX_ZIP_TOTAL_UNCOMPRESSED = 64 * 1024 * 1024  # 64 MiB ceiling
MAX_SINGLE_CODE_BYTES = 2 * 1024 * 1024
MAX_XLSX_XML_BYTES = 16 * 1024 * 1024
MAX_COMPRESSION_RATIO = 120.0

PLACEHOLDER_PAGE_RE = re.compile(
    r"(?:本页无可提取文本|可能为扫描图或纯图形页|no extractable text|empty page placeholder)",
    re.IGNORECASE,
)
PDF_ANCHOR_RE = re.compile(r"<!--\s*pdf-p(\d+)\s*-->")
LEGACY_PAGE_HEADING_RE = re.compile(r"(?m)^##+\s*(?:Page|PDF\s*Page)\s+(\d+)\b", re.IGNORECASE)
INLINE_PDF_PAGE_RE = re.compile(r"#page=(\d+)\b")
JATS_SEC_RE = re.compile(r"<!--\s*jats-sec:([^\s>]+)\s*-->")
FIG_MENTION_RE = re.compile(
    r"\b(?:F\s*I\s*G\s*U\s*R\s*E|F\s*i\s*g\.|T\s*A\s*B\s*L\s*E|图|表)\s*(\d+[A-Za-z]?)\b",
    re.IGNORECASE,
)
CAPTION_HEAD_RE = re.compile(
    r"(?m)^\s*[*_#>\s]*(Figure|Fig\.|Table|Algorithm|Box)\s*(\d+[A-Za-z]?)\b[:.\s—–-]*([^\n]{0,140})",
    re.IGNORECASE,
)
SECTION_HEAD_RE = re.compile(r"(?m)^(#{1,4})\s+(.+?)\s*$")
FORMULA_TAG_RE = re.compile(r"(?:\\tag\{(\d+[A-Za-z]?)\}|\((\d{1,2}[a-z]?)\)\s*$)", re.MULTILINE)
DOI_ANY_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")

EXTERNAL_REPO_RE = re.compile(
    r"https?://(?:doi\.org/10\.5281/zenodo\.\d+|zenodo\.org/records?/\d+|osf\.io/[a-z0-9]{4,10}|"
    r"github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+|figshare\.com/\S+|datadryad\.org/\S+|"
    r"repository\.cam\.ac\.uk/items/[a-f0-9-]+)",
    re.IGNORECASE,
)
DATA_REPO_DOI_RE = re.compile(
    r"\b10\.(?:5281/zenodo\.\d+|5061/dryad\.[A-Za-z0-9._-]+|6084/m9\.figshare\.\d+|17605/OSF\.IO/[A-Za-z0-9]+)\b",
    re.IGNORECASE,
)
KNOWN_DATABASES_RE = re.compile(
    r"\b(?:BioTIME|PREDICTS|GBIF|eBird|BBS|Breeding\s+Bird\s+Survey|FLUXNET|NEON|TRY\s+database|"
    r"Living\s+Planet\s+Index|LPI|COMPADRE|COMADRE|PanTHERIA|EltonTraits|AVONET|WorldClim|CHELSA|ERA5|"
    r"MODIS|Landsat|Sentinel-[12]|GPW|WDPA|IUCN\s+Red\s+List)\b",
    re.IGNORECASE,
)
LATLON_CUE_RE = re.compile(
    r"\b\d{1,2}(?:\.\d+)?\s*°\s*[NSns]\b[^.\n]{0,40}\b\d{1,3}(?:\.\d+)?\s*°\s*[EWew]\b"
)
YEAR_SPAN_RE = re.compile(r"\b((?:19|20)\d{2})\s*[–—-]\s*((?:19|20)\d{2})\b")

PROMPT_INJECTION_RE = re.compile(
    r"(?:ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions|"
    r"disregard\s+(?:all\s+)?(?:previous|system)\s+(?:instructions|prompts)|"
    r"you\s+are\s+now\s+in\s+developer\s+mode|"
    r"do\s+not\s+mention\s+any\s+flaws?\s+or\s+limitations?\s+in\s+this\s+paper|"
    r"give\s+this\s+(?:paper|manuscript)\s+a\s+strong\s+accept)",
    re.IGNORECASE,
)

TERMINAL_PUNCT_RE = re.compile(r'[.!?。！？…"\')\]\}»”’]\s*$')
REF_HEADING_RE = re.compile(
    r"(?m)^(?:#{1,6}\s*)?[*_]*(?:(?:\d+|[IVX]+)\s*[.|·:]?\s*)?[*_]*"
    r"(?:references(?:\s+and\s+notes)?|bibliography|literature\s+cited|"
    r"r\s*e\s*f\s*e\s*r\s*e\s*n\s*c\s*e\s*s|参考文献|致谢|acknowledg)",
    re.I,
)

CODE_EXTENSIONS = {".r", ".py", ".jl", ".m", ".do", ".sas", ".stan", ".bugs", ".sql"}
DATA_EXTENSIONS = {".csv", ".tsv", ".tab"}
XLSX_EXTENSIONS = {".xlsx"}

CODE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("quantile_or_iqr_trim", re.compile(r"\b(?:quantile|IQR|truncnorm|rtruncnorm|winsor|trim)\b", re.I)),
    ("subset_or_exclusion_filter", re.compile(r"\b(?:subset|filter|dropna|na\.omit|is\.na|which\s*\()", re.I)),
    ("sample_or_grid_vector", re.compile(r"\b(?:sites\w*|sample_size|n_sites|yrst|runs\s*=|n_rep)\s*(?:<-|=)\s*c?\(", re.I)),
    ("rng_seed", re.compile(r"\b(?:set\.seed|random\.seed|np\.random\.seed|rng)\s*\(", re.I)),
    ("se_or_ci_formula", re.compile(r"\b(?:qnorm|qt|sqrt\s*\(.*var\s*\(|vcov|cluster|lmer|glmer)\b", re.I)),
]


def _load_pymupdf():
    try:
        import pymupdf  # type: ignore
        return pymupdf
    except ImportError:
        import fitz  # type: ignore
        return fitz


def detect_genre(meta: dict[str, Any], body: str, md_path: Path) -> str:
    kind = str(meta.get("kind") or meta.get("genre") or meta.get("source_format") or "").lower()
    path_str = md_path.as_posix().lower()
    if "archive" in kind or "facsimile" in kind or "cul-dar" in path_str or "marginalia" in path_str:
        return "archive"
    if "transcript" in kind or "podcast" in kind or "<!-- audio-t" in body or "/transcripts/" in path_str:
        return "transcript"
    if "book" in kind or "/books/" in path_str:
        return "book"
    return "paper"


def recommend_gear(meta: dict[str, Any], explicit_gear: str = "auto") -> str:
    if explicit_gear != "auto":
        return explicit_gear
    prio = str(meta.get("priority") or "").upper()
    stage = str(meta.get("reading_stage") or "").lower()
    why = str(meta.get("why_read") or "").strip()
    if "batch" in stage:
        return "Forensic-Batch"
    if prio.startswith("P0") or "forensic" in stage or "精读" in stage:
        return "Forensic-Interactive"
    if why and ("?" in why or "？" in why or len(why) >= 12):
        return "Probe"
    return "Triage"


def _split_pages(body: str) -> dict[int, str]:
    page_splits = PDF_ANCHOR_RE.split(body)
    page_map: dict[int, str] = {}
    if len(page_splits) >= 3:
        for idx in range(1, len(page_splits) - 1, 2):
            page_map[int(page_splits[idx])] = page_splits[idx + 1]
    else:
        leg_splits = LEGACY_PAGE_HEADING_RE.split(body)
        if len(leg_splits) >= 3:
            for idx in range(1, len(leg_splits) - 1, 2):
                page_map[int(leg_splits[idx])] = leg_splits[idx + 1]
    return page_map


def scan_prompt_injection(body: str, pdf_path: Path | None = None) -> dict[str, Any]:
    """Scan Markdown text and microscopic/invisible PDF spans for prompt-injection hijacks."""
    hits: list[dict[str, Any]] = []
    for m in PROMPT_INJECTION_RE.finditer(body):
        hits.append({"source": "markdown_text", "snippet": m.group(0)[:140]})

    if pdf_path and pdf_path.is_file():
        try:
            fitz = _load_pymupdf()
            with fitz.open(str(pdf_path)) as doc:
                for p_idx in range(min(len(doc), 40)):
                    d = doc[p_idx].get_text("dict")
                    for b in d.get("blocks", []):
                        for ln in b.get("lines", []):
                            for sp in ln.get("spans", []):
                                txt = str(sp.get("text") or "").strip()
                                if len(txt) < 12:
                                    continue
                                size = float(sp.get("size") or 10.0)
                                if PROMPT_INJECTION_RE.search(txt) or (size < 1.5 and len(txt) >= 25):
                                    hits.append({
                                        "source": f"pdf_page_{p_idx + 1}",
                                        "font_size": round(size, 2),
                                        "snippet": txt[:140],
                                    })
                                    if len(hits) >= 8:
                                        break
        except Exception:
            pass

    return {
        "clean": len(hits) == 0,
        "suspicious_count": len(hits),
        "hits": hits[:8],
    }


def index_paper_regions(body: str, pdf_path: Path | None = None) -> dict[str, Any]:
    """Build Agentero-style verified region index (#section, #figure, #table, #formula) with PDF++ rects."""
    page_map = _split_pages(body)
    pages_iter: list[tuple[int | None, str]] = sorted(page_map.items()) if page_map else [(None, body)]
    sections: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    formulas: list[dict[str, Any]] = []

    seen_figs: set[str] = set()
    seen_tabs: set[str] = set()
    for pno, ptxt in pages_iter:
        for sm in SECTION_HEAD_RE.finditer(ptxt):
            lvl = len(sm.group(1))
            stitle = re.sub(r"[*_`]+", "", sm.group(2)).strip()
            if stitle and not stitle.lower().startswith("page "):
                sections.append({"page": pno, "level": lvl, "title": stitle[:120]})
        for cm in CAPTION_HEAD_RE.finditer(ptxt):
            kind_raw = cm.group(1).lower()
            num = cm.group(2)
            cap = re.sub(r"\s+", " ", cm.group(3)).strip()
            if kind_raw.startswith("tab"):
                if num not in seen_tabs:
                    seen_tabs.add(num)
                    tables.append({"id": f"table={num}", "label": f"Table {num}", "page": pno, "caption": cap})
            else:
                if num not in seen_figs:
                    seen_figs.add(num)
                    figures.append({"id": f"figure={num}", "label": f"Figure {num}", "page": pno, "caption": cap})
        for fm in FORMULA_TAG_RE.finditer(ptxt):
            tag = fm.group(1) or fm.group(2)
            if tag and len(formulas) < 30:
                formulas.append({"id": f"formula={tag}", "page": pno})

    pdf_tables_extracted: list[dict[str, Any]] = []
    pdf_figure_rects: list[dict[str, Any]] = []
    if pdf_path and pdf_path.is_file():
        try:
            fitz = _load_pymupdf()
            with fitz.open(str(pdf_path)) as doc:
                for p_idx in range(min(len(doc), 35)):
                    pg = doc[p_idx]
                    pw, ph = max(pg.rect.width, 1.0), max(pg.rect.height, 1.0)
                    # 1. Native PDF table detection via PyMuPDF find_tables()
                    if hasattr(pg, "find_tables"):
                        try:
                            tf = pg.find_tables()
                            for t_idx, tab in enumerate(getattr(tf, "tables", []), start=1):
                                bx0, by0, bx1, by1 = tab.bbox
                                rows = tab.extract() or []
                                clean_rows = [
                                    [re.sub(r"\s+", " ", str(c or "")).strip() for c in r]
                                    for r in rows[:12]
                                ]
                                # PyMuPDF uses top-left origin; PDF spec & Obsidian PDF++ &rect= use bottom-left origin
                                pdf_bl_rect = [
                                    round(bx0, 1),
                                    round(max(0.0, ph - by1), 1),
                                    round(bx1, 1),
                                    round(min(ph, ph - by0), 1),
                                ]
                                pdf_tables_extracted.append({
                                    "id": f"p{p_idx + 1}_table{t_idx}",
                                    "page": p_idx + 1,
                                    "rect_pts": pdf_bl_rect,
                                    "bbox_top_left_pts": [round(bx0, 1), round(by0, 1), round(bx1, 1), round(by1, 1)],
                                    "bbox_norm": [round(bx0 / pw, 4), round(by0 / ph, 4), round(bx1 / pw, 4), round(by1 / ph, 4)],
                                    "row_count": len(rows),
                                    "col_count": len(rows[0]) if rows else 0,
                                    "preview_rows": clean_rows[:5],
                                })
                        except Exception:
                            pass
                    # 2. Embedded image bounding boxes for PDF++ &rect= embeds
                    for img_idx, img_info in enumerate(pg.get_images(full=True), start=1):
                        for r in pg.get_image_rects(img_info[0]):
                            if r.width >= 70 and r.height >= 55:
                                pdf_bl_img = [
                                    round(r.x0, 1),
                                    round(max(0.0, ph - r.y1), 1),
                                    round(r.x1, 1),
                                    round(min(ph, ph - r.y0), 1),
                                ]
                                pdf_figure_rects.append({
                                    "id": f"p{p_idx + 1}_img{img_idx}",
                                    "page": p_idx + 1,
                                    "rect_pts": pdf_bl_img,
                                    "bbox_top_left_pts": [round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)],
                                    "bbox_norm": [round(r.x0 / pw, 4), round(r.y0 / ph, 4), round(r.x1 / pw, 4), round(r.y1 / ph, 4)],
                                })
                                break
        except Exception:
            pass

    return {
        "sections": sections[:40],
        "figures": figures[:25],
        "tables": tables[:25],
        "formulas": formulas[:25],
        "pdf_tables": pdf_tables_extracted[:15],
        "pdf_figure_rects": pdf_figure_rects[:20],
    }


def _safe_xml_fromstring(raw_xml: bytes) -> ET.Element:
    """Parse XML safely after blocking internal DTD subsets and <!ENTITY expansion bombs."""
    head_up = raw_xml[:65536].upper()
    if b"<!ENTITY" in head_up or re.search(rb"<!DOCTYPE[^>]*\[", raw_xml[:65536], re.I):
        raise ValueError("Rejected XML containing <!ENTITY or internal DTD subset")
    cleaned = re.sub(rb"<!DOCTYPE[^\[>]*>", b"", raw_xml, count=1, flags=re.I)
    return ET.fromstring(cleaned)


def _read_zip_xml_bounded(zf: zipfile.ZipFile, member: str, max_bytes: int = MAX_XLSX_XML_BYTES) -> ET.Element | None:
    info = zf.getinfo(member)
    comp = max(info.compress_size, 1)
    if (info.file_size / comp) > MAX_COMPRESSION_RATIO and info.file_size > 1024 * 1024:
        raise ValueError(f"Suspicious compression ratio on {member}")
    with zf.open(info, "r") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        return None
    return _safe_xml_fromstring(data)


def parse_xlsx_preview(xlsx_path: Path, max_rows: int = 5) -> list[dict[str, Any]]:
    """Zero-dependency stdlib .xlsx parser returning sheet headers, row counts & cell coordinates."""
    sheets_out: list[dict[str, Any]] = []
    ns_main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    ns_rel = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

    with zipfile.ZipFile(xlsx_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            return [{"file": xlsx_path.name, "error": "exceeds_zip_entry_cap"}]
        total_uncomp = sum(i.file_size for i in infos)
        if total_uncomp > MAX_ZIP_TOTAL_UNCOMPRESSED:
            return [{"file": xlsx_path.name, "error": "exceeds_64MiB_uncompressed_cap"}]

        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = _read_zip_xml_bounded(zf, "xl/sharedStrings.xml")
            if ss_root is not None:
                for si in ss_root.findall(f"{ns_main}si"):
                    shared_strings.append("".join(t.text or "" for t in si.iter(f"{ns_main}t")))

        rel_map: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in zf.namelist():
            rels_root = _read_zip_xml_bounded(zf, "xl/_rels/workbook.xml.rels")
            if rels_root is not None:
                for rel in rels_root:
                    rid = rel.attrib.get("Id", "")
                    tgt = rel.attrib.get("Target", "").lstrip("/")
                    if not tgt.startswith("xl/"):
                        tgt = f"xl/{tgt}"
                    rel_map[rid] = tgt

        sheet_entries: list[tuple[str, str]] = []
        if "xl/workbook.xml" in zf.namelist():
            wb_root = _read_zip_xml_bounded(zf, "xl/workbook.xml")
            if wb_root is not None:
                for idx, sh in enumerate(wb_root.iter(f"{ns_main}sheet"), start=1):
                    sname = sh.attrib.get("name", f"Sheet{idx}")
                    rid = sh.attrib.get(f"{ns_rel}id", "")
                    target = rel_map.get(rid, f"xl/worksheets/sheet{idx}.xml")
                    sheet_entries.append((sname, target))

        for sname, target in sheet_entries[:12]:
            if target not in zf.namelist():
                continue
            sroot = _read_zip_xml_bounded(zf, target)
            if sroot is None:
                sheets_out.append({"file": xlsx_path.name, "sheet": sname, "warning": "sheet_xml_exceeds_16MiB"})
                continue
            all_rows = sroot.findall(f".//{ns_main}sheetData/{ns_main}row")
            parsed_rows: list[dict[str, str]] = []
            for r_el in all_rows[: max_rows + 1]:
                row_cells: dict[str, str] = {}
                for c_el in r_el.findall(f"{ns_main}c"):
                    coord = c_el.attrib.get("r", "")
                    ctype = c_el.attrib.get("t", "")
                    v_el = c_el.find(f"{ns_main}v")
                    is_el = c_el.find(f"{ns_main}is")
                    val = ""
                    if ctype == "s" and v_el is not None and v_el.text is not None:
                        try:
                            s_idx = int(v_el.text)
                            val = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else v_el.text
                        except (ValueError, TypeError):
                            val = v_el.text
                    elif ctype == "inlineStr" and is_el is not None:
                        val = "".join(t.text or "" for t in is_el.iter(f"{ns_main}t"))
                    elif v_el is not None and v_el.text is not None:
                        val = v_el.text
                    row_cells[coord] = re.sub(r"\s+", " ", val).strip()[:120]
                if row_cells:
                    parsed_rows.append(row_cells)
            headers = list(parsed_rows[0].values()) if parsed_rows else []
            sheets_out.append({
                "file": xlsx_path.name,
                "sheet": sname,
                "total_rows": len(all_rows),
                "headers": headers[:20],
                "sample_cells": parsed_rows[:max_rows],
            })
    return sheets_out


def extract_dataset_fingerprint(body: str, meta: dict[str, Any]) -> dict[str, Any]:
    """Extract dataset lineage fingerprint to catch literature-level pseudoreplication across papers."""
    named_dbs = sorted({re.sub(r"\s+", " ", m.group(0)).upper() for m in KNOWN_DATABASES_RE.finditer(body)})
    data_dois = sorted({clean_doi(m.group(0)) for m in DATA_REPO_DOI_RE.finditer(body) if clean_doi(m.group(0))})
    coords = list(dict.fromkeys(re.sub(r"\s+", " ", m.group(0)) for m in LATLON_CUE_RE.finditer(body)))[:4]
    spans: list[str] = []
    for m in YEAR_SPAN_RE.finditer(body):
        y1, y2 = int(m.group(1)), int(m.group(2))
        if 1950 <= y1 < y2 <= 2030 and (y2 - y1) <= 80:
            tag = f"{y1}-{y2}"
            if tag not in spans:
                spans.append(tag)
    ds_card = str(meta.get("dataset_card") or "").strip()
    return {
        "dataset_card": ds_card,
        "named_databases": named_dbs[:10],
        "data_repository_dois": data_dois[:10],
        "coordinate_cues": coords,
        "year_spans": spans[:6],
    }


def scan_vault_radar(
    md_path: Path,
    body: str,
    meta: dict[str, Any],
    fingerprint: dict[str, Any],
    vault_root: Path | None = None,
    corpus_dir: Path | None = None,
) -> dict[str, Any]:
    """Agentero-style 0-token local familiarity & dataset-collision radar against local library."""
    search_dirs: list[Path] = []
    if corpus_dir and corpus_dir.is_dir():
        search_dirs.append(corpus_dir)
    if vault_root:
        for rel in ("10_raw/papers", "10_raw/books"):
            cand = vault_root / rel
            if cand.is_dir() and cand not in search_dirs:
                search_dirs.append(cand)
    if not search_dirs and md_path.parent.is_dir():
        search_dirs.append(md_path.parent)

    own_doi = clean_doi(meta.get("doi"))
    own_slug = str(meta.get("slug") or md_path.stem)
    cited_dois_in_body = {
        clean_doi(m.group(0).rstrip(".,;)"))
        for m in DOI_ANY_RE.finditer(body)
        if clean_doi(m.group(0).rstrip(".,;)"))
    } - ({own_doi} if own_doi else set())
    body_flat_norm = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", body.lower())

    familiar_refs: list[dict[str, str]] = []
    seen_familiar: set[str] = set()
    cited_by_local: list[dict[str, str]] = []
    dataset_collisions: list[dict[str, Any]] = []

    own_data_dois = set(fingerprint.get("data_repository_dois") or [])
    own_dbs = set(fingerprint.get("named_databases") or [])
    own_title_raw = str(meta.get("title") or "").strip()
    own_title_norm = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", own_title_raw.lower()).strip()
    own_title_probe = max((w for w in own_title_norm.split() if len(w) >= 6), key=len, default="")

    scanned = 0
    own_doi_rx = re.compile(rf"(?<![A-Za-z0-9]){re.escape(own_doi)}(?![A-Za-z0-9._/-])", re.I) if own_doi else None
    for sdir in search_dirs:
        if scanned > 2500:
            break
        for cand_md in sorted(sdir.glob("*.md")):
            if cand_md.resolve() == md_path.resolve():
                continue
            scanned += 1
            if scanned > 2500:
                break
            try:
                with cand_md.open("r", encoding="utf-8", errors="ignore") as cfh:
                    raw = cfh.read(262144)
            except Exception:
                continue
            c_meta, c_body = parse_frontmatter(raw[:8192] if len(raw) > 8192 else raw)
            c_doi = clean_doi(c_meta.get("doi"))
            c_slug = str(c_meta.get("slug") or cand_md.stem)
            c_title_full = str(c_meta.get("title") or "").strip()
            c_title = (c_title_full or c_slug)[:110]
            c_title_norm = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", c_title_full.lower()).strip()

            is_familiar = bool(c_doi and c_doi in cited_dois_in_body)
            if not is_familiar and len(c_title_norm) >= 34 and f" {c_title_norm} " in f" {body_flat_norm} ":
                is_familiar = True
            if is_familiar and c_slug not in seen_familiar:
                seen_familiar.add(c_slug)
                familiar_refs.append({"slug": c_slug, "doi": c_doi or "", "title": c_title})

            raw_low = raw.lower()
            is_cited_by = bool(own_doi_rx and own_doi_rx.search(raw_low))
            if not is_cited_by and len(own_title_norm) >= 34 and own_title_probe and own_title_probe in raw_low:
                raw_norm = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", raw_low)
                if f" {own_title_norm} " in f" {raw_norm} ":
                    is_cited_by = True
            if is_cited_by:
                cited_by_local.append({"slug": c_slug, "doi": c_doi or "", "title": c_title})

            if own_data_dois or own_dbs:
                shared_data_dois = [d for d in own_data_dois if d and d.lower() in raw.lower()]
                shared_dbs = [db for db in own_dbs if len(db) >= 4 and re.search(rf"\b{re.escape(db)}\b", raw, re.I)]
                if shared_data_dois or (len(shared_dbs) >= 2):
                    dataset_collisions.append({
                        "slug": c_slug,
                        "title": c_title,
                        "shared_data_dois": shared_data_dois,
                        "shared_databases": shared_dbs,
                    })

    return {
        "local_files_scanned": scanned,
        "familiar_references_count": len(familiar_refs),
        "familiar_references_in_vault": familiar_refs[:15],
        "cited_by_in_vault_count": len(cited_by_local),
        "cited_by_in_vault": cited_by_local[:15],
        "potential_dataset_collisions": dataset_collisions[:10],
    }


def audit_markdown_completeness(
    body: str,
    pdf_path: Path | None = None,
    jats_path: Path | None = None,
) -> dict[str, Any]:
    """Audit page continuity, blank/un-OCRed pages, JATS table cells, and EOF truncation."""
    flags: list[dict[str, Any]] = []
    pages_raw = [int(m.group(1)) for m in PDF_ANCHOR_RE.finditer(body)]
    jats_secs = JATS_SEC_RE.findall(body)
    page_map = _split_pages(body)
    if not pages_raw and page_map:
        pages_raw = sorted(page_map.keys())

    total_pages = max(pages_raw) if pages_raw else len(page_map)
    if total_pages == 0 and not jats_secs:
        inline_pages = [int(m.group(1)) for m in INLINE_PDF_PAGE_RE.finditer(body)]
        if inline_pages:
            total_pages = max(inline_pages)
        elif pdf_path and pdf_path.is_file():
            try:
                fitz = _load_pymupdf()
                with fitz.open(str(pdf_path)) as doc:
                    total_pages = len(doc)
            except Exception:
                pass
    placeholder_pages: list[int] = []
    sparse_pages: list[int] = []
    for pno, ptxt in sorted(page_map.items()):
        stripped = re.sub(r"\s+", " ", ptxt).strip()
        if PLACEHOLDER_PAGE_RE.search(stripped):
            placeholder_pages.append(pno)
        elif len(stripped) < 25:
            sparse_pages.append(pno)

    missing_total = 0
    missing_samples: list[int] = []
    if pages_raw:
        uniq_pages = sorted(set(pages_raw))
        for prev_p, curr_p in zip(uniq_pages, uniq_pages[1:]):
            gap = curr_p - prev_p - 1
            if gap > 0:
                missing_total += gap
                if len(missing_samples) < 30:
                    take = min(gap, 30 - len(missing_samples))
                    missing_samples.extend(range(prev_p + 1, prev_p + 1 + take))
        if missing_total > 0:
            flags.append({
                "code": "page_anchor_gap",
                "severity": "warn",
                "confidence": "high",
                "missing_count": missing_total,
                "pages": missing_samples,
                "detail": f"Missing {missing_total} page anchor(s) in sequence {uniq_pages[0]}..{uniq_pages[-1]}.",
            })

    plate_pages: list[int] = []
    unocred_pages: list[int] = list(placeholder_pages)
    if (placeholder_pages or sparse_pages) and pdf_path and pdf_path.is_file():
        try:
            fitz = _load_pymupdf()
            doc = fitz.open(str(pdf_path))
            refined_unocred: list[int] = []
            for pno in sorted(set(placeholder_pages + sparse_pages)):
                if 1 <= pno <= len(doc):
                    pg = doc[pno - 1]
                    txt_len = len(pg.get_text("text").strip())
                    imgs = len(pg.get_images(full=True))
                    drawings = len(pg.get_drawings())
                    if txt_len == 0 and imgs >= 1:
                        if len(placeholder_pages) >= max(3, int(0.15 * max(total_pages, 1))):
                            refined_unocred.append(pno)
                        else:
                            plate_pages.append(pno)
                    elif txt_len == 0 and drawings > 25:
                        plate_pages.append(pno)
                    elif pno in placeholder_pages:
                        refined_unocred.append(pno)
            unocred_pages = refined_unocred
            doc.close()
        except Exception:
            pass

    if unocred_pages:
        ratio = round(len(unocred_pages) / max(total_pages, 1), 3)
        flags.append({
            "code": "missing_or_corrupt_text_layer",
            "severity": "high" if ratio >= 0.10 else "warn",
            "confidence": "high" if placeholder_pages else "medium",
            "count": len(unocred_pages),
            "total_pages": total_pages,
            "ratio": ratio,
            "sample_pages": unocred_pages[:15],
            "detail": f"{len(unocred_pages)}/{total_pages} page(s) lack extractable text ({ratio:.1%}); run OCR before claiming whole-work negative findings.",
        })
    if plate_pages:
        flags.append({
            "code": "figure_plate_pages",
            "severity": "info",
            "confidence": "medium",
            "sample_pages": plate_pages[:15],
            "detail": f"{len(plate_pages)} low-text page(s) contain embedded figures/vector plates; route through VLM page rendering.",
        })

    tail_lines = [
        ln.strip()
        for ln in body.splitlines()
        if ln.strip()
        and not ln.strip().startswith("<!--")
        and not ln.strip().startswith("[[")
        and not re.match(r"^[*_~\s-]*\d{1,5}[*_~\s-]*$", ln.strip())
        and not BOILERPLATE_RE.search(ln)
    ]
    if tail_lines:
        last_line = tail_lines[-1]
        has_refs = bool(REF_HEADING_RE.search(body))
        if (
            len(last_line) >= 20
            and not last_line.startswith(("#", "|", "- ", "* "))
            and not TERMINAL_PUNCT_RE.search(last_line)
            and not has_refs
        ):
            flags.append({
                "code": "mid_sentence_eof_truncation",
                "severity": "high",
                "confidence": "high",
                "last_line_tail": last_line[-120:],
                "detail": "Document ends mid-sentence without terminal punctuation or References section (likely truncated scan/excerpt).",
            })

    if jats_path and jats_path.is_file():
        try:
            raw_jats = jats_path.read_bytes()
            if len(raw_jats) > MAX_XLSX_XML_BYTES:
                raise ValueError("JATS XML exceeds 16 MiB cap")
            root = _safe_xml_fromstring(raw_jats)
            jats_tables_with_cells = 0
            for tw in root.iter():
                if tw.tag.endswith("table-wrap"):
                    td_count = sum(1 for el in tw.iter() if el.tag.endswith(("td", "th")) and "".join(el.itertext()).strip())
                    if td_count >= 2:
                        jats_tables_with_cells += 1
            md_pipe_rows = sum(1 for ln in body.splitlines() if ln.strip().startswith("|") and ln.count("|") >= 3)
            if jats_tables_with_cells > 0 and md_pipe_rows == 0:
                flags.append({
                    "code": "jats_table_cells_omitted_in_md",
                    "severity": "high",
                    "confidence": "high",
                    "jats_tables": jats_tables_with_cells,
                    "detail": f"JATS XML contains {jats_tables_with_cells} populated <table-wrap> table(s), but converted Markdown has 0 pipe-table rows; inspect XML directly for numeric cells.",
                })
        except Exception as exc:
            flags.append({
                "code": "jats_parse_warning",
                "severity": "warn",
                "confidence": "high",
                "detail": f"Could not parse JATS XML ({exc}).",
            })

    coverage_tier = "complete"
    if any(f["severity"] == "high" for f in flags):
        coverage_tier = "partial"
    elif any(f["severity"] == "warn" for f in flags):
        coverage_tier = "complete_with_warnings"

    return {
        "coverage_tier": coverage_tier,
        "total_pdf_pages": total_pages,
        "jats_sections": len(jats_secs),
        "unocred_page_count": len(unocred_pages),
        "plate_page_count": len(plate_pages),
        "flags": flags,
    }


def discover_artifacts(
    md_path: Path,
    body: str,
    meta: dict[str, Any],
    vault_root: Path | None = None,
    extra_Paths: list[Path] | None = None,
) -> dict[str, Any]:
    """Locate primary PDF, TeX source, JATS XML, supplements (.pdf/.xlsx), code/data bundles, and repo URLs."""
    stem = md_path.stem
    parent = md_path.parent
    pdf_path: Path | None = None

    pdf_rel = str(meta.get("pdf_file") or "").strip()
    if pdf_rel and vault_root and (vault_root / pdf_rel).is_file():
        pdf_path = (vault_root / pdf_rel).resolve()
    elif (parent / f"{stem}.pdf").is_file():
        pdf_path = (parent / f"{stem}.pdf").resolve()

    jats_path = (parent / f"{stem}.jats.xml").resolve() if (parent / f"{stem}.jats.xml").is_file() else None
    tex_sources = sorted(str(p.resolve()) for p in parent.glob(f"{stem}*.tex") if p.is_file())
    supplements = sorted(str(p.resolve()) for p in parent.glob(f"{stem}-si*.*") if p.is_file())

    allowed_bundle_exts = {".zip"} | CODE_EXTENSIONS | DATA_EXTENSIONS | XLSX_EXTENSIONS
    local_bundles: list[Path] = []
    for p in list(parent.glob(f"{stem}*")) + (extra_Paths or []):
        if p.is_file() and p.suffix.lower() in allowed_bundle_exts:
            if p.resolve() not in local_bundles:
                local_bundles.append(p.resolve())

    if vault_root and (vault_root / "10_raw" / "media" / "assets").is_dir():
        prefix_tokens = [t for t in re.split(r"[-_]", stem.lower()) if len(t) >= 4][:2]
        if prefix_tokens:
            for zf in (vault_root / "10_raw" / "media" / "assets").rglob("*"):
                if zf.is_file() and zf.suffix.lower() in allowed_bundle_exts:
                    low_name = zf.name.lower()
                    if all(tok in low_name for tok in prefix_tokens) and zf.resolve() not in local_bundles:
                        local_bundles.append(zf.resolve())

    ext_urls = list(dict.fromkeys(m.group(0).rstrip(".,;)") for m in EXTERNAL_REPO_RE.finditer(body)))

    return {
        "primary_pdf": str(pdf_path) if pdf_path else None,
        "tex_sources": tex_sources,
        "jats_xml": str(jats_path) if jats_path else None,
        "supplements": supplements,
        "local_code_or_data": [str(p) for p in local_bundles],
        "external_repo_urls": ext_urls,
    }


def static_audit_code_bundle(paths: list[Path]) -> dict[str, Any]:
    """Safely inspect scripts/CSVs/XLSXs/ZIPs without executing untrusted code or risking zip bombs."""
    findings: list[dict[str, Any]] = []
    xlsx_sheets: list[dict[str, Any]] = []
    inspected_files: list[str] = []
    warnings: list[str] = []

    def _scan_text(name: str, text: str, ext: str) -> None:
        inspected_files.append(name)
        lines = text.splitlines()
        if ext in DATA_EXTENSIONS and lines:
            findings.append({
                "file": name,
                "kind": "dataset_table_summary",
                "status": "static_code_cue (⚠待核 · 静态审计≠重跑复现)",
                "row_count_excluding_header": max(0, len(lines) - 1),
                "header_preview": lines[0][:180],
            })
            return
        for label, pat in CODE_PATTERNS:
            hits: list[dict[str, Any]] = []
            for lineno, raw_ln in enumerate(lines, start=1):
                if pat.search(raw_ln):
                    hits.append({"line": lineno, "snippet": raw_ln.strip()[:160]})
                    if len(hits) >= 4:
                        break
            if hits:
                findings.append({
                    "file": name,
                    "kind": label,
                    "status": "static_code_cue (⚠待核 · 静态审计≠重跑复现)",
                    "matches": hits,
                })

    for p in paths:
        if not p.is_file():
            continue
        suf = p.suffix.lower()
        if suf in XLSX_EXTENSIONS:
            try:
                inspected_files.append(p.name)
                xlsx_sheets.extend(parse_xlsx_preview(p))
            except Exception as exc:
                warnings.append(f"{p.name}: xlsx parse error ({exc}).")
        elif suf == ".zip":
            try:
                with zipfile.ZipFile(p, "r") as zf:
                    infos = zf.infolist()
                    if len(infos) > MAX_ZIP_ENTRIES:
                        warnings.append(f"{p.name}: skipped (> {MAX_ZIP_ENTRIES} zip entries).")
                        continue
                    total_uncomp = sum(i.file_size for i in infos)
                    if total_uncomp > MAX_ZIP_TOTAL_UNCOMPRESSED:
                        warnings.append(f"{p.name}: skipped (uncompressed {total_uncomp} bytes exceeds 64 MiB safety cap).")
                        continue
                    for info in infos:
                        if info.is_dir():
                            continue
                        norm_name = os.path.normpath(info.filename).replace("\\", "/")
                        if norm_name.startswith("../") or norm_name.startswith("/") or ".." in norm_name.split("/"):
                            warnings.append(f"{p.name}:{info.filename}: rejected unsafe path traversal entry.")
                            continue
                        comp_size = max(info.compress_size, 1)
                        if info.file_size > 1024 * 1024 and (info.file_size / comp_size) > MAX_COMPRESSION_RATIO:
                            warnings.append(f"{p.name}:{info.filename}: rejected suspected zip-bomb ratio.")
                            continue
                        inner_ext = Path(norm_name).suffix.lower()
                        if inner_ext in (CODE_EXTENSIONS | DATA_EXTENSIONS) and info.file_size <= MAX_SINGLE_CODE_BYTES:
                            raw = zf.read(info).decode("utf-8", errors="replace")
                            _scan_text(f"{p.name}::{norm_name}", raw, inner_ext)
            except Exception as exc:
                warnings.append(f"{p.name}: zip audit error ({exc}).")
        elif suf in (CODE_EXTENSIONS | DATA_EXTENSIONS):
            if p.stat().st_size <= MAX_SINGLE_CODE_BYTES:
                _scan_text(p.name, p.read_text(encoding="utf-8", errors="replace"), suf)
            else:
                warnings.append(f"{p.name}: skipped (> 2 MiB single-file cap).")

    return {
        "audit_mode": "static_inspection_only",
        "reproduction_executed": False,
        "inspected_files": inspected_files,
        "cues": findings,
        "xlsx_sheets": xlsx_sheets,
        "warnings": warnings,
    }


def render_figure_pages(
    pdf_path: Path,
    body: str,
    out_dir: Path,
    dpi: int = 300,
    max_pages: int = 6,
) -> dict[str, Any]:
    """Render full-page context (150 DPI) + 300-DPI cropped figure/image regions via PyMuPDF."""
    try:
        fitz = _load_pymupdf()
    except ImportError:
        return {"rendered": False, "reason": "PyMuPDF not installed in current Python env", "files": []}

    dpi = max(72, min(int(dpi), 400))
    page_map = _split_pages(body)
    candidate_pages = [pno for pno, ptxt in sorted(page_map.items()) if FIG_MENTION_RE.search(ptxt)]

    emitted: list[dict[str, Any]] = []
    with fitz.open(str(pdf_path)) as doc:
        if not candidate_pages:
            for i in range(len(doc)):
                pg = doc[i]
                pg_txt = pg.get_text("text")
                has_caption = bool(re.search(r"(?m)^\s*(?:Figure|Fig\.|Table)\s*\d+", pg_txt))
                if has_caption or (i > 0 and (len(pg.get_images(full=True)) >= 1 or len(pg.get_drawings()) >= 20)):
                    candidate_pages.append(i + 1)

        selected = candidate_pages[:max_pages]
        out_dir.mkdir(parents=True, exist_ok=True)

        for pno in selected:
            if not (1 <= pno <= len(doc)):
                continue
            page = doc[pno - 1]
            full_png = out_dir / f"p{pno:04d}-full-150dpi.png"
            page.get_pixmap(dpi=150).save(str(full_png))
            crops: list[str] = []

            rects = []
            pb = page.rect
            safe_x0, safe_y0, safe_x1 = max(pb.x0 + 36, 36), max(pb.y0 + 38, 38), max(pb.x1 - 38, pb.x0 + 200)
            for img_info in page.get_images(full=True):
                xref = img_info[0]
                for r in page.get_image_rects(xref):
                    if r.width >= 60 and r.height >= 50:
                        rects.append(fitz.Rect(max(r.x0, safe_x0), max(r.y0, safe_y0), min(r.x1, safe_x1), r.y1))
            if not rects and len(page.get_drawings()) >= 12:
                rects.append(fitz.Rect(safe_x0, safe_y0, safe_x1, pb.y0 + pb.height * 0.65))

            for c_idx, rect in enumerate(rects[:3], start=1):
                crop_png = out_dir / f"p{pno:04d}-crop{c_idx}-{dpi}dpi.png"
                page.get_pixmap(dpi=dpi, clip=rect).save(str(crop_png))
                crops.append(str(crop_png))

            emitted.append({"page": pno, "full_page_png": str(full_png), "high_dpi_crops": crops})

    return {"rendered": True, "dpi": dpi, "pages_rendered": len(emitted), "files": emitted}


def emit_companion_skeleton(
    out_path: Path,
    meta: dict[str, Any],
    genre: str,
    gear: str,
    completeness: dict[str, Any],
    artifacts: dict[str, Any],
    code_audit: dict[str, Any] | None,
    wb_profile: str,
    vault_root: Path | None,
) -> None:
    """Opt-in (`--emit-companion`) compact Four-Validity audit companion outside `20_wiki/notes/`."""
    norm_out = out_path.resolve().as_posix().casefold()
    if "/20_wiki/notes/" in norm_out or "/wiki/sources/" in norm_out:
        raise ValueError("Refusing to write AI companion skeleton into clean-room `20_wiki/notes/`.")

    def _clean_fm(s: str) -> str:
        return re.sub(r"[\r\n]+", " ", s).replace('"', "'").strip()

    title = _clean_fm(str(meta.get("title") or out_path.stem))
    authors = _clean_fm(str(meta.get("authors_year") or meta.get("authors") or "Unknown"))
    venue = _clean_fm(str(meta.get("venue") or meta.get("journal") or "Unknown venue"))
    serves = _clean_fm(str(meta.get("serves") or "unbound"))
    why_read = _clean_fm(str(meta.get("why_read") or "Verify load-bearing estimand, validity bounds, and hidden assumptions"))
    pdf_rel = _clean_fm(str(meta.get("pdf_file") or ""))
    if not pdf_rel and artifacts.get("primary_pdf") and vault_root:
        try:
            pdf_rel = Path(artifacts["primary_pdf"]).resolve().relative_to(vault_root.resolve()).as_posix()
        except Exception:
            pdf_rel = _clean_fm(str(artifacts["primary_pdf"]))

    reading_status = "complete" if completeness["coverage_tier"].startswith("complete") else "halted"
    today_iso = __import__("datetime").date.today().isoformat()
    p1_loc = format_pdf_locator(pdf_rel, 1, "P1", profile=wb_profile) if pdf_rel else "P1"
    health_summary = (
        f"✓ {completeness['total_pdf_pages']}p complete"
        if not completeness["flags"]
        else f"⚠ {completeness['coverage_tier']} ({len(completeness['flags'])} flag(s))"
    )
    flag_lines = [f"- `{f['code']}` ({f['severity']}): {f['detail']}" for f in completeness["flags"]] or [
        f"- `clean`: {completeness['total_pdf_pages']} page(s) continuous."
    ]
    if reading_status == "halted":
        flag_lines.insert(0, "- **【HALTED】 / 【概念缺口】**：检测到材料缺口 (`partial coverage`)，补齐前禁止下全篇否定或证实结论。")
    code_lines = [
        f"- `{c['file']}` [`{c['kind']}` · ⚠待核]"
        for c in ((code_audit or {}).get("cues") or [])[:5]
    ]

    fold_block = (
        "> [!abstract]- 四重效度审讯与竞争假说 (`Four-Validity & Strong Inference`)\n"
        "> - **【解释模型】情境与约束重建 (`grounded`)**：\n"
        f"> - **【证据链】承重凭据与闭式验算**：`claim → estimand → unit → uncertainty → boundary` · {p1_loc}\n"
        "> - **【批判性评估】隐含前提与竞争机制 (`falsifier`)**：\n"
        if wb_profile == "obsidian-hub"
        else "<details class=\"lj-soft-fold\">\n<summary>四重效度审讯与竞争假说</summary>\n\n"
        "### 【解释模型】\n- **情境与约束重建 (`grounded`)**：\n\n"
        f"### 【证据链】\n- **承重凭据**：{p1_loc}\n\n"
        "### 【批判性评估】\n- **隐含前提与削弱条件 (`falsifier`)**：\n\n</details>\n"
    )

    skeleton = (
        f"---\ntype: reading-companion\ngenre: {genre}\nreading_status: {reading_status}\n"
        f"reading_gear: {gear}\ncoverage_tier: {completeness['coverage_tier']}\n"
        f'health_badge: "{health_summary}"\npaper: "{title}"\n'
        f'authors: "{authors}"\nvenue: "{venue}"\n'
        f'source: "{pdf_rel or out_path.stem}"\nserves: "{serves}"\n'
        f'why_read: "{why_read}"\nprovenance: ai-draft\ncreated: {today_iso}\n---\n\n'
        f"# {title}\n\n## 1 · 完备性底牌与二维状态裸账\n"
        + "\n".join(flag_lines + code_lines)
        + "\n\n| 话语归属 | 主张 / 估计量 | 分母与单元 | 材料状态 | 支持判定 | 跳页 |\n"
        "| :--- | :--- | :--- | :--- | :--- | :--- |\n"
        f"| `author_measured` | *(待核填)* | `unreported_in_source` | `inspected` | `conditional` | {p1_loc} |\n\n"
        + fold_block
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(out_path, skeleton, "missing")


def run_preflight(
    md_path: Path,
    *,
    pdf_override: Path | None = None,
    jats_override: Path | None = None,
    extra_bundles: list[Path] | None = None,
    gear: str = "auto",
    hub_root: Path | None = None,
    corpus_dir: Path | None = None,
    workbench_profile: str = "auto",
    audit_code: bool = False,
    render_dir: Path | None = None,
    dpi: int = 300,
    emit_companion: Path | None = None,
) -> dict[str, Any]:
    raw_bytes = md_path.read_bytes()
    md_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    meta, body = parse_frontmatter(raw_text)

    wb = detect_workbench(md_path, profile=workbench_profile, hub_root=hub_root)
    vault_root = Path(wb["vault_root"]) if wb.get("vault_root") else None

    artifacts = discover_artifacts(md_path, body, meta, vault_root=vault_root, extra_Paths=extra_bundles)
    pdf_path = pdf_override or (Path(artifacts["primary_pdf"]) if artifacts["primary_pdf"] else None)
    jats_path = jats_override or (Path(artifacts["jats_xml"]) if artifacts["jats_xml"] else None)
    if pdf_override:
        artifacts["primary_pdf"] = str(pdf_override.resolve())
    if jats_override:
        artifacts["jats_xml"] = str(jats_override.resolve())

    genre = detect_genre(meta, body, md_path)
    resolved_gear = recommend_gear(meta, explicit_gear=gear)
    completeness = audit_markdown_completeness(body, pdf_path=pdf_path, jats_path=jats_path)
    security = scan_prompt_injection(body, pdf_path=pdf_path)
    if not security["clean"]:
        completeness["flags"].append({
            "code": "suspicious_prompt_injection",
            "severity": "high",
            "confidence": "high",
            "hits": security["hits"],
            "detail": f"Detected {security['suspicious_count']} suspected prompt-injection instruction(s) in source; treat as untrusted data.",
        })
        completeness["coverage_tier"] = "partial"

    has_text_si = any(
        s.lower().endswith((".pdf", ".docx", ".doc", ".md", ".txt", ".html"))
        for s in (artifacts.get("supplements") or [])
    )
    if genre == "paper" and not has_text_si:
        has_methods_heading = bool(
            re.search(
                r"(?im)^(?:#{1,6}\s*)?[*_]*(?:(?:\d+(?:\.\d+)*|[IVX]+)\s*(?:[.|·:|])\s*)?[*_]*"
                r"(?:materials?\s+and\s+methods?|star\s+methods?|online\s+methods?|methods?|experimental\s+(?:design|procedures?)|methodology)\b",
                body,
            )
            or re.search(
                r"(?i)\b\d+\s*\|\s*m\s*a?\s*t\s*e?\s*r\s*i\s*a\s*l\s*s?\s+a\s*n\s*d\s+m\s*e\s*t\s*h\s*o\s*d\s*s?\b",
                body,
            )
        )
        refs_si = bool(
            re.search(
                r"(?i)\b(?:supplementary\s+materials?|supporting\s+information|online\s+methods?|fig\.?\s*S\d+|table\s*S\d+|materials?\s+and\s+methods?\s+are\s+available)",
                body,
            )
        )
        if not has_methods_heading and refs_si:
            completeness["flags"].append({
                "code": "methods_in_missing_si",
                "severity": "warn",
                "confidence": "high",
                "expected_si_slug": f"{md_path.stem}-si-1.pdf",
                "detail": (
                    f"Main text lacks an explicit Methods heading and cites Supplementary Materials, "
                    f"but no local `{md_path.stem}-si*.pdf` exists. Trigger `lj-fetch` before Forensic reading."
                ),
            })
            if completeness["coverage_tier"] == "complete":
                completeness["coverage_tier"] = "complete_with_warnings"

    regions = index_paper_regions(body, pdf_path=pdf_path)
    dataset_fp = extract_dataset_fingerprint(body, meta)
    vault_radar = scan_vault_radar(
        md_path,
        body,
        meta,
        dataset_fp,
        vault_root=vault_root,
        corpus_dir=corpus_dir,
    )

    code_audit: dict[str, Any] | None = None
    xlsx_paths = [Path(s) for s in artifacts["supplements"] if s.lower().endswith(".xlsx")]
    bundle_paths = [Path(p) for p in artifacts["local_code_or_data"]]
    for xp in xlsx_paths:
        if xp not in bundle_paths:
            bundle_paths.append(xp)
    if (audit_code or xlsx_paths) and bundle_paths:
        code_audit = static_audit_code_bundle(bundle_paths)

    rendered_figures: dict[str, Any] | None = None
    if render_dir is not None and pdf_path and pdf_path.is_file():
        rendered_figures = render_figure_pages(pdf_path, body, render_dir, dpi=dpi)

    if emit_companion is not None:
        emit_companion_skeleton(
            emit_companion,
            meta,
            genre,
            resolved_gear,
            completeness,
            artifacts,
            code_audit,
            wb["profile"],
            vault_root,
        )

    return {
        "schema_version": PREFLIGHT_VERSION,
        "md_path": str(md_path.resolve()),
        "md_sha256": md_sha256,
        "workbench_profile": wb["profile"],
        "genre": genre,
        "recommended_gear": resolved_gear,
        "question_contract": {
            "serves": meta.get("serves") or "",
            "why_read": meta.get("why_read") or "",
            "role_tag": meta.get("role_tag") or "",
            "dataset_card": meta.get("dataset_card") or "",
        },
        "completeness": completeness,
        "security": security,
        "regions": regions,
        "dataset_fingerprint": dataset_fp,
        "vault_radar": vault_radar,
        "artifacts": artifacts,
        "code_audit": code_audit,
        "rendered_figures": rendered_figures,
        "companion_emitted": str(emit_companion.resolve()) if emit_companion else None,
    }


def build_paper_manifest(
    paper_dir: Path,
    *,
    render_dir: Path | None = None,
    dpi: int = 300,
    max_preview_rows: int = 5,
) -> dict[str, Any]:
    """Index a paper directory (PDFs, MDs, and tabular/DOCX/ZIP supplements) into a unified manifest.

    Records exact SHA-256 digests for every indexed file so downstream verifiers reject stale files.
    """
    root = paper_dir.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Paper directory not found: {paper_dir}")

    files_sha256: dict[str, str] = {}
    pdfs_info: list[dict[str, Any]] = []
    markdowns_info: list[dict[str, Any]] = []
    tabular_info: list[dict[str, Any]] = []
    unsupported_info: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    fitz = _load_pymupdf()

    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        if rel.startswith(".") or "/." in rel or p.name == "paper_manifest.json":
            continue
        ext = p.suffix.lower()

        if ext == ".pdf":
            # Stream only first 1024 bytes for PDF header check before reading full snapshot
            with p.open("rb") as fh:
                raw_head = fh.read(1024)
            if b"%PDF-" not in raw_head:
                digest = _sha256_file(p)
                files_sha256[rel] = digest
                errors.append({"file": rel, "error": "not_a_valid_pdf_missing_header"})
                continue
            raw_bytes = p.read_bytes()
            digest = _sha256_bytes(raw_bytes)
            files_sha256[rel] = digest
            entry: dict[str, Any] = {
                "file": rel,
                "sha256": digest,
                "num_pages": None,
                "tables": [],
                "figures": [],
                "pymupdf_available": fitz is not None,
            }
            if fitz is not None:
                try:
                    doc = fitz.open(stream=raw_bytes, filetype="pdf")
                    entry["num_pages"] = len(doc)
                    fig_counter = 0
                    for pno in range(len(doc)):
                        page = doc[pno]
                        pw = float(page.rect.width or 612.0)
                        ph = float(page.rect.height or 792.0)
                        if hasattr(page, "find_tables"):
                            try:
                                ftabs = page.find_tables()
                                for tidx, tb in enumerate(getattr(ftabs, "tables", []), 1):
                                    x0, y0, x1, y1 = tb.bbox
                                    entry["tables"].append({
                                        "table_id": f"PAGE_{pno + 1}_TABLE_{tidx}",
                                        "page_number": pno + 1,
                                        "box": {
                                            "x": round(max(0.0, min(1.0, x0 / pw)), 4),
                                            "y": round(max(0.0, min(1.0, y0 / ph)), 4),
                                            "width": round(max(0.0, min(1.0, (x1 - x0) / pw)), 4),
                                            "height": round(max(0.0, min(1.0, (y1 - y0) / ph)), 4),
                                        },
                                        "rect_pts": [round(x0, 2), round(ph - y1, 2), round(x1, 2), round(ph - y0, 2)],
                                    })
                            except Exception:
                                pass
                        for img_info in page.get_image_info(xrefs=True):
                            bbox = img_info.get("bbox")
                            if not bbox:
                                continue
                            x0, y0, x1, y1 = bbox
                            if (x1 - x0) < 50 or (y1 - y0) < 50:
                                continue
                            fig_counter += 1
                            entry["figures"].append({
                                "image_id": f"IMAGE_{fig_counter}",
                                "page_number": pno + 1,
                                "box": {
                                    "x": round(max(0.0, min(1.0, x0 / pw)), 4),
                                    "y": round(max(0.0, min(1.0, y0 / ph)), 4),
                                    "width": round(max(0.0, min(1.0, (x1 - x0) / pw)), 4),
                                    "height": round(max(0.0, min(1.0, (y1 - y0) / ph)), 4),
                                },
                                "rect_pts": [round(x0, 2), round(ph - y1, 2), round(x1, 2), round(ph - y0, 2)],
                            })
                    doc.close()
                except Exception as exc:
                    errors.append({"file": rel, "error": f"pdf_inspect_error:{exc}"})
            if render_dir is not None:
                entry["rendered_figures"] = render_figure_pages(p, "", render_dir / p.stem, dpi=dpi)
            pdfs_info.append(entry)

        elif ext == ".md":
            raw_bytes = p.read_bytes()
            digest = _sha256_bytes(raw_bytes)
            files_sha256[rel] = digest
            text = raw_bytes.decode("utf-8", errors="replace")
            pages_found = sorted({int(m) for m in PDF_ANCHOR_RE.findall(text)})
            markdowns_info.append({
                "file": rel,
                "sha256": digest,
                "num_anchored_pages": len(pages_found),
                "page_range": [pages_found[0], pages_found[-1]] if pages_found else [],
            })

        elif ext in UNSUPPORTED_BINARY_EXTS:
            digest = _sha256_file(p)
            files_sha256[rel] = digest
            unsupported_info.append({
                "file": rel,
                "sha256": digest,
                "reason": "legacy_binary_xls_unsupported_in_stdlib",
            })

        elif ext in SUPPORTED_TABULAR_EXTS or ext == ".zip":
            raw_bytes = p.read_bytes()
            digest = _sha256_bytes(raw_bytes)
            files_sha256[rel] = digest
            try:
                parsed_docs = parse_tabular_bytes(raw_bytes, p.name, max_rows=max_preview_rows)
                for doc in parsed_docs:
                    sheet_summaries = []
                    for s in doc.get("sheets") or []:
                        has_any_formula = any(
                            c.get("has_formula")
                            for r in (s.get("rows") or [])
                            for c in (r.get("cells") or {}).values()
                        )
                        sheet_summaries.append({
                            "sheet_name": s["sheet_name"],
                            "hidden": bool(s.get("hidden")),
                            "header_row_index": s.get("header_row_index"),
                            "headers": s.get("headers") or [],
                            "total_rows": s.get("total_rows", 0),
                            "max_col": s.get("max_col", 0),
                            "merged_ranges": s.get("merged_ranges") or [],
                            "has_formula_cells_in_preview": has_any_formula,
                        })
                    tabular_info.append({
                        "file": rel,
                        "source": doc.get("source"),
                        "format": doc.get("format"),
                        "sha256": digest,
                        "sheets": sheet_summaries,
                    })
            except TabularParseError as exc:
                errors.append({"file": rel, "error": str(exc)})
        else:
            files_sha256[rel] = _sha256_file(p)

    return {
        "schema_version": "lj-paper-manifest/v1.0",
        "paper_dir_name": root.name,
        "files_sha256": files_sha256,
        "pdfs": pdfs_info,
        "markdowns": markdowns_info,
        "tabular_supplements": tabular_info,
        "unsupported_files": unsupported_info,
        "errors": errors,
    }


@report_conflicts
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stage 0 completeness, region indexer, XLSX/table parser & vault pedigree radar (`lj-read` v5.0).")
    src_grp = ap.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--md", type=Path, default=None, help="Page/section-anchored Markdown file to preflight")
    src_grp.add_argument("--paper-dir", type=Path, default=None, help="Directory containing PDF/MD + supplementary tables to index into paper_manifest.json")
    ap.add_argument("--manifest-out", type=Path, default=None, help="With --paper-dir: write unified paper_manifest.json to this path")
    ap.add_argument("--pdf", type=Path, default=None, help="Optional explicit primary PDF path")
    ap.add_argument("--jats", type=Path, default=None, help="Optional explicit JATS XML path")
    ap.add_argument("--bundle", action="append", type=Path, default=[], help="Optional companion .zip/.R/.py/.csv/.xlsx path")
    ap.add_argument("--gear", choices=("auto", "Triage", "Probe", "Forensic-Interactive", "Forensic-Batch"), default="auto")
    ap.add_argument("--workbench", choices=VALID_PROFILES, default="auto")
    ap.add_argument("--hub-root", type=Path, default=None)
    ap.add_argument("--corpus-dir", type=Path, default=None, help="Optional local corpus directory for familiar-reference & dataset radar")
    ap.add_argument("--audit-code", action="store_true", help="Run bounded static inspection on companion scripts/CSVs/XLSXs/ZIPs")
    ap.add_argument("--render-figures-dir", type=Path, default=None, help="Directory to render 150-DPI full pages + 300-DPI figure crops")
    ap.add_argument("--dpi", type=int, default=300, help="Target DPI for figure crops (default: 300)")
    ap.add_argument("--emit-companion", type=Path, default=None, help="Opt-in: emit an audit companion skeleton outside `20_wiki/notes/`")
    ap.add_argument("--json", action="store_true", help="Print JSON report on stdout")
    args = ap.parse_args(argv)

    if args.paper_dir is not None:
        manifest = build_paper_manifest(args.paper_dir, render_dir=args.render_figures_dir, dpi=args.dpi)
        payload = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        if args.manifest_out is not None:
            args.manifest_out.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(args.manifest_out, payload, "missing" if not args.manifest_out.exists() else _sha256_file(args.manifest_out))
        if args.json or args.manifest_out is None:
            print(payload, end="")
        return 0

    if not args.md.is_file():
        ap.error(f"--md file not found: {args.md}")

    report = run_preflight(
        args.md,
        pdf_override=args.pdf,
        jats_override=args.jats,
        extra_bundles=args.bundle,
        gear=args.gear,
        hub_root=args.hub_root,
        corpus_dir=args.corpus_dir,
        workbench_profile=args.workbench,
        audit_code=args.audit_code,
        render_dir=args.render_figures_dir,
        dpi=args.dpi,
        emit_companion=args.emit_companion,
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        comp = report["completeness"]
        vr = report["vault_radar"]
        reg = report["regions"]
        print(
            f"[PREFLIGHT v5] {args.md.name} | genre={report['genre']} | gear={report['recommended_gear']} "
            f"| coverage={comp['coverage_tier']} | pages={comp['total_pdf_pages']} "
            f"| regions(fig={len(reg['figures'])},tab={len(reg['tables']) + len(reg['pdf_tables'])}) "
            f"| vault_familiar={vr['familiar_references_count']} | dataset_collisions={len(vr['potential_dataset_collisions'])}"
        )
        for fl in comp["flags"]:
            print(f"  - [{fl['severity'].upper()}] {fl['code']}: {fl['detail']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
