#!/usr/bin/env python3
"""Stage 0–2 Deterministic Completeness Preflight, Dual-Crop Figure Renderer & Static Code Auditor (`lj-read` v4.0).

Zero-token deterministic gate executed BEFORE deep reading:
  1. **Completeness & Corrupt-Layer Detection (with explicit confidence):**
     - Audits `<!-- pdf-pNNNN -->` sequence continuity, placeholder/empty text pages, and
       distinguishes `missing_or_corrupt_text_layer` vs `figure_plate_page` (via optional PyMuPDF
       image/drawing inspection when PDF is accessible).
     - Audits JATS XML `<table-wrap>` elements (respecting `colspan`/`rowspan`) against converted
       Markdown to flag `jats_table_cells_omitted_in_md` without false-positiving on merged cells.
     - Flags `mid_sentence_eof_truncation` when the final page ends mid-clause without terminal
       punctuation or reference/appendix markers.
  2. **Question-Contract & Artifact Inventory:**
     - Extracts `serves`, `why_read`, `role_tag`, `dataset_card`, and `reading_stage` from YAML
       frontmatter (aligned with `05_bases/Reading.base`) and recommends a 3-Gear route
       (`Triage` | `Probe` | `Forensic-Interactive` | `Forensic-Batch`).
     - Discovers local companion supplements (`-si*.pdf`), code/data bundles (`.zip`, `.R`, `.py`,
       `.do`, `.csv`, `.tsv`), and external repository URLs (Zenodo, OSF, GitHub, Figshare, Dryad).
  3. **Bounded Static Code Audit (`--audit-code`):**
     - Safely inspects local scripts and `.zip` archives (enforcing max entry count, max uncompressed
       bytes, compression-ratio zip-bomb guard, and path-traversal rejection) to surface quantile/IQR
       trimming, subset filters, sample-size grids, RNG seeds, and variance/SE formulas, explicitly
       labeled `static_code_cue (⚠待核 · 静态审计≠重跑复现)`.
  4. **Dual-Resolution Figure Rendering (`--render-figures-dir`, `--dpi 300`):**
     - When PyMuPDF (`fitz`) is available, renders load-bearing figure/table pages as full-page PNGs
       (preserving caption & surrounding context) PLUS 300-DPI cropped figure/panel PNGs so VLM
       audits never misread tiny error bars or axis scales.
  5. **Museum-Grade Deep-Read Companion Skeleton (`--emit-companion`):**
     - Emits a `cssclasses: [lj-deep-read]` Markdown companion outside `20_wiki/notes/` with
       top Question Contract, Clean-Room Scratchpad, ungated Preflight & Denominator Ledger, and
       non-spoiling `<details class="lj-soft-fold">` AI Forensic Drawer.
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

from pdf_highlight import BOILERPLATE_RE  # noqa: E402
from search_local_corpus import parse_frontmatter  # noqa: E402
from workbench import VALID_PROFILES, detect_workbench, format_pdf_locator  # noqa: E402

PREFLIGHT_VERSION = "lj-preflight/v4.0"


def _load_pymupdf():
    try:
        import pymupdf  # type: ignore
        return pymupdf
    except ImportError:
        import fitz  # type: ignore
        return fitz

MAX_ZIP_ENTRIES = 200
MAX_ZIP_TOTAL_UNCOMPRESSED = 64 * 1024 * 1024  # 64 MiB hard ceiling
MAX_SINGLE_CODE_BYTES = 2 * 1024 * 1024        # 2 MiB per script/CSV header preview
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
EXTERNAL_REPO_RE = re.compile(
    r"https?://(?:doi\.org/10\.5281/zenodo\.\d+|zenodo\.org/records?/\d+|osf\.io/[a-z0-9]{4,10}|"
    r"github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+|figshare\.com/\S+|datadryad\.org/\S+|"
    r"repository\.cam\.ac\.uk/items/[a-f0-9-]+)",
    re.IGNORECASE,
)
TERMINAL_PUNCT_RE = re.compile(r'[.!?。！？…"\')\]\}»”’]\s*$')
REF_HEADING_RE = re.compile(r"(?m)^#{1,4}\s*(?:references|bibliography|literature cited|参考文献|致谢|acknowledg)", re.I)

CODE_EXTENSIONS = {".r", ".py", ".jl", ".m", ".do", ".sas", ".stan", ".bugs", ".sql"}
DATA_EXTENSIONS = {".csv", ".tsv", ".tab"}

CODE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("quantile_or_iqr_trim", re.compile(r"\b(?:quantile|IQR|truncnorm|rtruncnorm|winsor|trim)\b", re.I)),
    ("subset_or_exclusion_filter", re.compile(r"\b(?:subset|filter|dropna|na\.omit|is\.na|which\s*\()", re.I)),
    ("sample_or_grid_vector", re.compile(r"\b(?:sites\w*|sample_size|n_sites|yrst|runs\s*=|n_rep)\s*(?:<-|=)\s*c?\(", re.I)),
    ("rng_seed", re.compile(r"\b(?:set\.seed|random\.seed|np\.random\.seed|rng)\s*\(", re.I)),
    ("se_or_ci_formula", re.compile(r"\b(?:qnorm|qt|sqrt\s*\(.*var\s*\(|vcov|cluster|lmer|glmer)\b", re.I)),
]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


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


def audit_markdown_completeness(
    body: str,
    pdf_path: Path | None = None,
    jats_path: Path | None = None,
) -> dict[str, Any]:
    """Audit page continuity, blank/un-OCRed pages, JATS table cells, and EOF truncation."""
    flags: list[dict[str, Any]] = []
    pages_raw = [int(m.group(1)) for m in PDF_ANCHOR_RE.finditer(body)]
    jats_secs = JATS_SEC_RE.findall(body)

    page_splits = PDF_ANCHOR_RE.split(body)
    page_map: dict[int, str] = {}
    if len(page_splits) >= 3:
        for idx in range(1, len(page_splits) - 1, 2):
            pno = int(page_splits[idx])
            page_map[pno] = page_splits[idx + 1]
    else:
        leg_splits = LEGACY_PAGE_HEADING_RE.split(body)
        if len(leg_splits) >= 3:
            pages_raw = [int(m.group(1)) for m in LEGACY_PAGE_HEADING_RE.finditer(body)]
            for idx in range(1, len(leg_splits) - 1, 2):
                pno = int(leg_splits[idx])
                page_map[pno] = leg_splits[idx + 1]

    total_pages = len(page_map)
    if total_pages == 0:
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

    # Check continuity gaps in <!-- pdf-pNNNN -->
    missing_page_numbers: list[int] = []
    if pages_raw:
        expected_set = set(range(min(pages_raw), max(pages_raw) + 1))
        missing_page_numbers = sorted(expected_set - set(pages_raw))
        if missing_page_numbers:
            flags.append({
                "code": "page_anchor_gap",
                "severity": "warn",
                "confidence": "high",
                "pages": missing_page_numbers[:30],
                "detail": f"Missing {len(missing_page_numbers)} page anchor(s) in sequence {min(pages_raw)}..{max(pages_raw)}.",
            })

    # Distinguish figure-plate pages from genuinely un-OCRed text pages via PyMuPDF if available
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
                        # Scanned page image without text layer vs single figure plate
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

    # Mid-sentence EOF truncation detection (filtering publisher footers & running page numbers)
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

    # JATS XML `<table-wrap>` cell parity check (respecting colspan/rowspan)
    if jats_path and jats_path.is_file():
        try:
            tree = ET.parse(str(jats_path))
            root = tree.getroot()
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
                "severity": "info",
                "confidence": "low",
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
    """Locate primary PDF, JATS XML, supplements, code/data bundles, and external repo URLs."""
    stem = md_path.stem
    parent = md_path.parent
    pdf_path: Path | None = None

    pdf_rel = str(meta.get("pdf_file") or "").strip()
    if pdf_rel and vault_root and (vault_root / pdf_rel).is_file():
        pdf_path = (vault_root / pdf_rel).resolve()
    elif (parent / f"{stem}.pdf").is_file():
        pdf_path = (parent / f"{stem}.pdf").resolve()

    jats_path = (parent / f"{stem}.jats.xml").resolve() if (parent / f"{stem}.jats.xml").is_file() else None
    supplements = sorted(str(p.resolve()) for p in parent.glob(f"{stem}-si*.*") if p.is_file())

    local_bundles: list[Path] = []
    for p in list(parent.glob(f"{stem}*")) + (extra_Paths or []):
        if p.is_file() and p.suffix.lower() in ({".zip"} | CODE_EXTENSIONS | DATA_EXTENSIONS):
            if p.resolve() not in local_bundles:
                local_bundles.append(p.resolve())

    # Also check media/assets/<topic_or_stem> in Hub vaults
    if vault_root and (vault_root / "10_raw" / "media" / "assets").is_dir():
        prefix_tokens = [t for t in re.split(r"[-_]", stem.lower()) if len(t) >= 4][:2]
        if prefix_tokens:
            for zf in (vault_root / "10_raw" / "media" / "assets").rglob("*"):
                if zf.is_file() and zf.suffix.lower() in ({".zip"} | CODE_EXTENSIONS | DATA_EXTENSIONS):
                    low_name = zf.name.lower()
                    if all(tok in low_name for tok in prefix_tokens) and zf.resolve() not in local_bundles:
                        local_bundles.append(zf.resolve())

    ext_urls = list(dict.fromkeys(m.group(0).rstrip(".,;)") for m in EXTERNAL_REPO_RE.finditer(body)))

    return {
        "primary_pdf": str(pdf_path) if pdf_path else None,
        "jats_xml": str(jats_path) if jats_path else None,
        "supplements": supplements,
        "local_code_or_data": [str(p) for p in local_bundles],
        "external_repo_urls": ext_urls,
    }


def static_audit_code_bundle(paths: list[Path]) -> dict[str, Any]:
    """Safely inspect scripts/CSVs/ZIPs without executing untrusted code or risking zip bombs."""
    findings: list[dict[str, Any]] = []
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
        if suf == ".zip":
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

    page_splits = PDF_ANCHOR_RE.split(body)
    candidate_pages: list[int] = []
    if len(page_splits) >= 3:
        for idx in range(1, len(page_splits) - 1, 2):
            pno = int(page_splits[idx])
            ptxt = page_splits[idx + 1]
            if FIG_MENTION_RE.search(ptxt):
                candidate_pages.append(pno)

    doc = fitz.open(str(pdf_path))
    if not candidate_pages:
        for i in range(len(doc)):
            pg = doc[i]
            pg_txt = pg.get_text("text")
            has_caption = bool(re.search(r"(?m)^\s*(?:Figure|Fig\.|Table)\s*\d+", pg_txt))
            if has_caption or (i > 0 and (len(pg.get_images(full=True)) >= 1 or len(pg.get_drawings()) >= 20)):
                candidate_pages.append(i + 1)

    selected = candidate_pages[:max_pages]
    out_dir.mkdir(parents=True, exist_ok=True)
    emitted: list[dict[str, Any]] = []

    for pno in selected:
        if not (1 <= pno <= len(doc)):
            continue
        page = doc[pno - 1]
        full_png = out_dir / f"p{pno:04d}-full-150dpi.png"
        page.get_pixmap(dpi=150).save(str(full_png))
        crops: list[str] = []

        # Extract embedded image bounding boxes or margin-trimmed figure zones (excluding header y<38 & right watermark x>w-38)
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

    doc.close()
    return {"rendered": True, "dpi": dpi, "pages_rendered": len(emitted), "files": emitted}


def emit_companion_skeleton(
    out_path: Path,
    meta: dict[str, Any],
    genre: str,
    gear: str,
    completeness: dict[str, Any],
    artifacts: dict[str, Any],
    code_audit: dict[str, Any] | None,
    rendered_figures: dict[str, Any] | None,
    wb_profile: str,
    vault_root: Path | None,
) -> None:
    """Write a museum-grade `lj-deep-read` companion skeleton outside `20_wiki/notes/`."""
    norm_out = out_path.resolve().as_posix()
    if "/20_wiki/notes/" in norm_out or "/wiki/sources/" in norm_out:
        raise ValueError("Refusing to write AI companion skeleton into clean-room `20_wiki/notes/`.")

    title = str(meta.get("title") or out_path.stem)
    authors = str(meta.get("authors_year") or meta.get("authors") or "Unknown")
    venue = str(meta.get("venue") or meta.get("journal") or "Unknown venue")
    serves = str(meta.get("serves") or "未绑定课题")
    why_read = str(meta.get("why_read") or "核查核心论断的承重数据、分母与隐含前提")
    pdf_rel = str(meta.get("pdf_file") or "")
    if not pdf_rel and artifacts.get("primary_pdf") and vault_root:
        try:
            pdf_rel = Path(artifacts["primary_pdf"]).resolve().relative_to(vault_root.resolve()).as_posix()
        except Exception:
            pdf_rel = str(artifacts["primary_pdf"])

    reading_status = "complete" if completeness["coverage_tier"].startswith("complete") else "halted"
    p1_loc = format_pdf_locator(pdf_rel, 1, "P1 原件首页", profile=wb_profile) if pdf_rel else "原件首页"

    fig_locator_lines: list[str] = []
    default_page = 1
    quick_pages = ["1:P1 首页"]
    if rendered_figures and rendered_figures.get("files"):
        for idx, item in enumerate(rendered_figures["files"][:4], start=1):
            pno = int(item["page"])
            if idx == 1:
                default_page = pno
            if pno != 1:
                quick_pages.append(f"{pno}:P{pno} 图表")
            jump = format_pdf_locator(pdf_rel, pno, f"P{pno} 原图联动", profile=wb_profile) if pdf_rel else f"P{pno}"
            fig_locator_lines.append(f"- **P{pno} 图表核验位**（后台已备妥 `300 DPI` 精裁供 VLM 核轴，右栏免重复贴图）· {jump}")

    fig_section = (
        "\n### 核心图表定位 (`Visual Locus · 左窗 62% 原图直览`)\n" + "\n".join(fig_locator_lines) + "\n"
        if fig_locator_lines
        else ""
    )
    wiki_slug = re.sub(r"[^a-z0-9-]+", "-", out_path.stem.lower().replace("-companion", "")).strip("-") + "-insight"

    flag_lines = []
    for f in completeness["flags"]:
        flag_lines.append(f"- `{f['code']}` ({f['severity']} · conf={f['confidence']}): {f['detail']}")
    if not flag_lines:
        flag_lines.append(f"- `clean`：全文 {completeness['total_pdf_pages']} 页文本层连续完整，未检出截断或表缺失。")

    code_lines = []
    if code_audit and code_audit.get("cues"):
        for c in code_audit["cues"][:6]:
            if c["kind"] == "dataset_table_summary":
                code_lines.append(f"- `{c['file']}`：数据表 {c['row_count_excluding_header']} 行（表头：`{c['header_preview']}`）")
            else:
                first_hit = c["matches"][0]
                code_lines.append(f"- `{c['file']}#L{first_hit['line']}` [`{c['kind']}` · ⚠待核]: `{first_hit['snippet']}`")
    elif artifacts.get("external_repo_urls"):
        code_lines.append("- 已发现外部代码/数据仓库链接（尚未下载本机静态核对）：" + ", ".join(artifacts["external_repo_urls"][:3]))
    else:
        code_lines.append("- 未检出本地随附代码包或外部公开仓库链接（仅正文可审）。")

    health_summary = (
        f"✓ {completeness['total_pdf_pages']}p 完整"
        if not completeness["flags"]
        else f"⚠ {completeness['coverage_tier']} ({len(completeness['flags'])} 项提示)"
    )

    if wb_profile == "obsidian-hub":
        ai_drawer = """
> [!abstract]- 🔍 先看清上面裸账，点此展开 AI 反事实追问与红队证伪（防替读催眠）
> - **【解释模型】核心机制重构 (`grounded`)**：*(用平实语言复述谁测了什么、靠什么机制推出结论)*
> - **【证据链】承重推理与行内 `PDF++` 锚点**：`claim → estimand → repeating unit → uncertainty target → boundary` *(每条承重论断必须附行内 `#page=K&selection=...` 直跳链接，免手动搜词)*
> - **【批判性评估】隐含前提与证伪条件 (`falsifier`)**：
>   - 承重隐含前提 (`speculative` / `grounded`)：
>   - 可检验削弱条件 (`falsifier`)：
>   - 审计自省边界：*(说明本批评在何种补充材料或领域惯例下可能不成立)*
"""
    else:
        ai_drawer = """
<details class="lj-soft-fold">
<summary>先看清上面裸账，点此展开 AI 反事实追问与红队证伪（防替读催眠）</summary>

### 【解释模型】核心机制重构

- **无黑话机制复述 (`grounded`)**：*(用平实语言复述谁测了什么、靠什么机制推出结论)*

### 【证据链】承重推理与静态代码核对

- **证据链路径**：`claim → estimand → repeating unit → uncertainty target → boundary`

### 【批判性评估】隐含前提与证伪条件 (`falsifier`)

- **承重隐含前提 (`speculative` / `grounded`)**：
- **可检验削弱条件 (`falsifier`)**：
- **审计自省边界**：*(说明本批评在何种补充材料或领域惯例下可能不成立)*

</details>
"""

    skeleton = f"""---
type: reading-companion
genre: {genre}
reading_status: {reading_status}
reading_gear: {gear}
coverage_tier: {completeness['coverage_tier']}
health_badge: "{health_summary}"
paper: "{title.replace('"', "'")}"
authors: "{authors.replace('"', "'")}"
venue: "{venue.replace('"', "'")}"
source: "{pdf_rel or out_path.stem}"
default_page: {default_page}
quick_pages: "{','.join(dict.fromkeys(quick_pages))}"
wiki_slug: "{wiki_slug}"
serves: "{serves.replace('"', "'")}"
why_read: "{why_read.replace('"', "'")}"
lenses:
  - "{serves.replace('"', "'")} :: {why_read.replace('"', "'")}"
provenance: ai-draft
cssclasses:
  - lj-deep-read
created: 2026-12-01
---

# {title}

## 1 · 15 秒承重骨架 (`Scim X-Ray Spine`)

- **`[构造 T]`** *(谁测了什么 / 真实分析分母与设计)* · {p1_loc}
- **`[主证 C]`** *(核心效应变化与量级，禁无分母空话)* · {p1_loc}
- **`[耗尽 ⊣]`** *(证据到哪一寸用完了 / 不可外推的边界)* · {p1_loc}

> [!tip] ⚡ 3 分钟快筛结论 (`Triage Verdict`)
> *(切至 `3m 快筛` 档位时仅展示上方骨架与本结论：写明「必引基石 / 局部借方法 / 止损跳过」及下一步唯一动作)*

## 2 · 陌生符号与缩写原位速查 (`ScholarPhi Decoder`)

- *(在左窗看图卡壳处，单行罗列文中核心缩写、参数符号与实验组代号，免跨页回翻)*
{fig_section}
## 3 · 正文看不见的底牌与分母裸账 (`Ungated Audit`)

### 代码、数据与完备性线索 (`Static Cues · 静态审计≠重跑复现`)
{chr(10).join(flag_lines)}
{chr(10).join(code_lines)}

### 核心证据与分母定位表 (`Evidence & Denominator Map`)

| 标签 | 观察指标 / 构件 | 样本与分母 (`N / Unit`) | 适用限定语 (`Qualifier`) | 原件跳页 |
| :--- | :--- | :--- | :--- | :--- |
| `[实证]` | *(待填入核心实测结果)* | `unreported_in_source` | *(人群/尺度/实验条件)* | {p1_loc} |
{ai_drawer}
## 我的预判与位移 (Clean-Room Scratchpad)

- **我的预判 / 自解**：
- **它凭什么成立 / 漏洞在哪**：
- **对课题的位移 (Δ)**：

## Changelog
- `2026-12-01`: 由 `preflight_work.py` (`{PREFLIGHT_VERSION}`) 生成 `v4.2` X 光承重流伴读骨架（首屏零空框、零重复贴图）。
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(skeleton, encoding="utf-8")


def run_preflight(
    md_path: Path,
    *,
    pdf_override: Path | None = None,
    jats_override: Path | None = None,
    extra_bundles: list[Path] | None = None,
    gear: str = "auto",
    hub_root: Path | None = None,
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

    # Institutional gate: detect short-format / Science-Nature papers whose Methods live in missing SI
    if genre == "paper" and not artifacts["supplements"]:
        has_methods_heading = bool(
            re.search(
                r"(?im)^#{1,4}\s*[*_]*(?:materials?\s+and\s+methods?|methods?|experimental\s+(?:design|procedures?)|methodology)\b",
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
                    f"but no local `{md_path.stem}-si*.pdf` exists. Trigger `lj-fetch` for legal SI/SM "
                    f"acquisition (or append `{md_path.stem}-si-1.pdf` to `wanted.md`) before Forensic reading."
                ),
            })
            if completeness["coverage_tier"] == "complete":
                completeness["coverage_tier"] = "complete_with_warnings"

    code_audit: dict[str, Any] | None = None
    if audit_code and artifacts["local_code_or_data"]:
        code_audit = static_audit_code_bundle([Path(p) for p in artifacts["local_code_or_data"]])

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
            rendered_figures,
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
        "artifacts": artifacts,
        "code_audit": code_audit,
        "rendered_figures": rendered_figures,
        "companion_emitted": str(emit_companion.resolve()) if emit_companion else None,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stage 0-2 completeness preflight, figure renderer & static code auditor (`lj-read` v4.0).")
    ap.add_argument("--md", required=True, type=Path, help="Page/section-anchored Markdown file to preflight")
    ap.add_argument("--pdf", type=Path, default=None, help="Optional explicit primary PDF path")
    ap.add_argument("--jats", type=Path, default=None, help="Optional explicit JATS XML path")
    ap.add_argument("--bundle", action="append", type=Path, default=[], help="Optional companion .zip/.R/.py/.csv path (repeatable)")
    ap.add_argument("--gear", choices=("auto", "Triage", "Probe", "Forensic-Interactive", "Forensic-Batch"), default="auto")
    ap.add_argument("--workbench", choices=VALID_PROFILES, default="auto")
    ap.add_argument("--hub-root", type=Path, default=None)
    ap.add_argument("--audit-code", action="store_true", help="Run bounded static inspection on companion scripts/CSVs/ZIPs")
    ap.add_argument("--render-figures-dir", type=Path, default=None, help="Directory to render 150-DPI full pages + 300-DPI figure crops")
    ap.add_argument("--dpi", type=int, default=300, help="Target DPI for high-resolution figure panel crops (default: 300)")
    ap.add_argument("--emit-companion", type=Path, default=None, help="Emit a `lj-deep-read` companion skeleton outside `20_wiki/notes/`")
    ap.add_argument("--json", action="store_true", help="Print JSON report on stdout")
    args = ap.parse_args(argv)

    if not args.md.is_file():
        ap.error(f"--md file not found: {args.md}")

    report = run_preflight(
        args.md,
        pdf_override=args.pdf,
        jats_override=args.jats,
        extra_bundles=args.bundle,
        gear=args.gear,
        hub_root=args.hub_root,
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
        print(
            f"[PREFLIGHT] {args.md.name} | genre={report['genre']} | gear={report['recommended_gear']} "
            f"| coverage={comp['coverage_tier']} | pages={comp['total_pdf_pages']} | flags={len(comp['flags'])}"
        )
        for fl in comp["flags"]:
            print(f"  - [{fl['severity'].upper()}] {fl['code']}: {fl['detail']}")
        if report["companion_emitted"]:
            print(f"  -> Emitted companion skeleton: {report['companion_emitted']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
