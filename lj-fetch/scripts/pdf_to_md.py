#!/usr/bin/env python3
"""Convert local PDFs into page-anchored Obsidian Markdown with auto local OCR (`lj-fetch` v3.0).

Compatible with Obsidian PDF++ (`[[10_raw/papers/<slug>.pdf#page=N|...]]`), stable physical-page
HTML anchors (`<!-- pdf-p0001 -->`), and SHA-256 provenance.

Engines & OCR:
  - `pymupdf` (default): fast CPU extraction + automatic zero-cost local `RapidOCR` fallback on
    scanned pages (`<80` extracted chars/page when `--ocr auto`, or all pages when `--ocr always`).
  - `docling` (optional): IBM Docling for dense multi-page tables or equations.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SCRIPT_DIR), str(SHARED_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from cpu_guard import (  # noqa: E402
    OCR_RUN_LOCK,
    apply_cpu_guard,
    get_shared_rapidocr,
    recommended_num_threads,
)


def default_papers_dir() -> str:
    env_dir = os.environ.get("LJ_PAPERS_DIR", "").strip()
    if env_dir:
        return env_dir
    return str(Path.cwd() / "papers")


from corpus_schema import sha256_file
from file_cas import atomic_write


def complete_markdown(raw, pdf_sha):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    body, marker, tail = text.rpartition("\n<!-- lj-pdf-md-sha256: ")
    if not marker or tail != hashlib.sha256(body.encode()).hexdigest() + " -->\n":
        return False
    front = body.split("\n---\n", 1)[0]
    if not re.search(r'(?m)^pdf_sha256: "' + re.escape(pdf_sha) + r'"$', front):
        return False
    declared = re.search(r"(?m)^page_count: (\d+)$", front)
    anchors = re.findall(r"(?m)^<!-- pdf-p(\d+) -->$", body)
    return bool(declared and anchors and len(anchors) == int(declared[1]) and
                all(int(number) == index for index, number in enumerate(anchors, 1)))


def _init_rapidocr():
    return get_shared_rapidocr()


def extract_pages_pymupdf(pdf_path: Path, ocr_mode: str = "auto", max_ocr_pages: int = 40) -> tuple[list[str], str, int]:
    apply_cpu_guard()
    try:
        import pymupdf  # type: ignore
    except ImportError:
        print(
            "ERROR: PyMuPDF (`pymupdf`) is not installed in this Python interpreter.\n"
            "Use the isolated evidence venv, e.g.:\n"
            r"  <venv-python> pdf_to_md.py ...",
            file=sys.stderr,
        )
        raise SystemExit(2)

    doc = pymupdf.open(pdf_path)
    n_pages = len(doc)
    use_to_markdown = (n_pages <= 60) and hasattr(doc, "to_markdown")
    methods: set[str] = set()
    pages: list[str] = []
    ocr_engine = None
    ocr_tried = False
    ocr_pages = 0

    for i in range(n_pages):
        text = ""
        method = ""
        page = doc[i]
        if ocr_mode != "always":
            # Fast text-layer probe first: skip heavy neural layout (doc.to_markdown) on scanned/empty pages,
            # while preserving the JSTOR/scanned-overlay fallback when to_markdown drops invisible OCR text.
            raw_plain = (page.get_text("text") or "").strip()
            raw_non_ws = len(re.sub(r"\s+", "", raw_plain))
            if use_to_markdown and raw_non_ws >= 80:
                try:
                    try:
                        md = doc.to_markdown(pages=[i], use_ocr=False)
                    except TypeError:
                        md = doc.to_markdown(pages=[i])
                    if isinstance(md, str) and md.strip():
                        text = md.strip()
                        method = f"pymupdf-{pymupdf.__version__}:Document.to_markdown"
                except Exception:
                    pass
            if raw_non_ws > 0 and ((not text) or (len(raw_plain) >= 300 and len(text) < len(raw_plain) * 0.45)):
                blocks = page.get_text("blocks", sort=True)
                paras: list[str] = []
                for b in blocks:
                    if len(b) >= 5 and isinstance(b[4], str):
                        txt = re.sub(r"[ \t]+\n", "\n", b[4].strip())
                        txt = re.sub(r"(?<!\n)\n(?!\n)", " ", txt)
                        if txt:
                            paras.append(txt)
                if paras:
                    text = "\n\n".join(paras)
                    method = f"pymupdf-{pymupdf.__version__}:blocks-sort"
                elif raw_plain:
                    text = raw_plain
                    method = f"pymupdf-{pymupdf.__version__}:text"

        non_ws = len(re.sub(r"\s+", "", text))
        under_ocr_cap = (max_ocr_pages <= 0) or (ocr_pages < max_ocr_pages)
        has_raster_scan = bool(page.get_images())
        should_ocr = under_ocr_cap and (
            ocr_mode == "always"
            or (ocr_mode == "auto" and non_ws < 80 and has_raster_scan)
        )
        if should_ocr:
            if not ocr_tried:
                ocr_engine = _init_rapidocr()
                ocr_tried = True
            if ocr_engine is not None:
                try:
                    pix = page.get_pixmap(dpi=200, alpha=False)
                    png_bytes = pix.tobytes("png")
                    with OCR_RUN_LOCK:
                        ocr_res, _ = ocr_engine(png_bytes)
                    if ocr_res:
                        ocr_lines = [str(row[1]).strip() for row in ocr_res if len(row) >= 2 and str(row[1]).strip()]
                        if ocr_lines:
                            ocr_txt = "\n".join(ocr_lines)
                            if len(re.sub(r"\s+", "", ocr_txt)) > non_ws:
                                text = ocr_txt
                                method = "rapidocr-onnxruntime:200dpi"
                                ocr_pages += 1
                except Exception:
                    pass

        methods.add(method or f"pymupdf-{pymupdf.__version__}:empty")
        pages.append(text)
    doc.close()
    return pages, ", ".join(sorted(methods)), ocr_pages


def extract_pages_docling(pdf_path: Path) -> tuple[list[str], str, int]:
    apply_cpu_guard()
    try:
        import torch  # type: ignore

        torch.set_num_threads(recommended_num_threads())
    except Exception:
        pass
    try:
        from docling.document_converter import DocumentConverter  # type: ignore
    except ImportError:
        print(
            "ERROR: `--engine docling` requested, but `docling` is not installed in this venv.\n"
            "Install it on demand in the isolated evidence venv:\n"
            r"  <venv-python> -m pip install docling",
            file=sys.stderr,
        )
        raise SystemExit(2)

    converter = DocumentConverter()
    result = converter.convert(str(pdf_path))
    doc = result.document
    import pymupdf
    with pymupdf.open(pdf_path) as physical:
        expected = list(range(1, len(physical)+1))
    page_nos = sorted(doc.pages) if getattr(doc, "pages", None) else []
    if not expected or page_nos != expected:
        raise ValueError("Docling could not establish complete physical page mapping")
    pages: list[str] = []
    for pno in page_nos:
        # Whole-document export cannot supply a physical-page receipt.
        md = doc.export_to_markdown(page_no=pno)
        pages.append((md or "").strip())
    return pages, "docling:DocumentConverter", 0


def yaml_quote(val: str) -> str:
    escaped = (val or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'


def convert_one(
    pdf_path: Path,
    meta: dict[str, Any],
    rel_prefix: str = "",
    overwrite: bool = False,
    engine: str = "pymupdf",
    ocr_mode: str = "auto",
    max_ocr_pages: int = 40,
) -> dict[str, Any]:
    slug = meta.get("slug") or pdf_path.stem
    md_path = pdf_path.with_suffix(".md")
    original = md_path.read_bytes() if md_path.exists() else None
    expected = hashlib.sha256(original).hexdigest() if original is not None else "missing"
    pdf_sha = sha256_file(pdf_path)
    identity = [engine, ocr_mode, max_ocr_pages, rel_prefix, {k: meta.get(k) for k in
                ("slug", "title", "authors_year", "venue", "doi", "serves", "why_read")}]
    profile = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if original and not overwrite and (f"conversion_profile: {profile}\n".encode() in original
                                       and complete_markdown(original, pdf_sha)):
        return {"slug": slug, "status": "skipped", "md_path": str(md_path)}
    if (original and not overwrite and b"source_format: pdf" not in original
            and b"<!-- pdf-p" not in original):
        raise ValueError("Existing Markdown has no converter provenance; explicit overwrite required")
    if not rel_prefix:
        rel_prefix = "10_raw/books" if pdf_path.parent.name == "books" else "10_raw/papers"

    if engine == "docling":
        pages, converter_str, ocr_pages = extract_pages_docling(pdf_path)
    else:
        pages, converter_str, ocr_pages = extract_pages_pymupdf(pdf_path, ocr_mode=ocr_mode, max_ocr_pages=max_ocr_pages)

    page_count = len(pages)
    total_chars = sum(len(re.sub(r"\s+", "", p)) for p in pages)
    avg_chars = (total_chars / page_count) if page_count else 0.0
    needs_ocr_check = page_count > 0 and avg_chars < 120
    rel_pdf = f"{rel_prefix}/{pdf_path.name}"
    page_sections: list[str] = []
    for i, text in enumerate(pages):
        pno = i + 1
        page_sections.append(
            f"## Page {pno} · [[{rel_pdf}#page={pno}|打开原版 PDF 第 {pno} 页]]\n"
            f"<!-- pdf-p{pno:04d} -->\n\n"
            f"{text or '*(本页无可提取文本，可能为扫描图或纯图形页，请直接核对原版 PDF)*'}\n"
        )

    title = meta.get("title") or slug
    authors_year = meta.get("authors_year") or ""
    venue = meta.get("venue") or ""
    doi = meta.get("doi") or ""
    serves = meta.get("serves") or "research"
    why_read = meta.get("why_read") or ""
    today = dt.date.today().isoformat()

    fm_lines = [
        "---",
        f"slug: {slug}",
        f"title: {yaml_quote(title)}",
        f"authors_year: {yaml_quote(authors_year)}",
        f"venue: {yaml_quote(venue)}",
        f"doi: {yaml_quote(doi)}",
        "source_format: pdf",
        f"conversion_profile: {profile}",
        f"serves: {serves}",
        "read_status: ready",
        "provenance: source",
        "privacy: private",
        f"pdf_file: {yaml_quote(rel_pdf)}",
        f"note_file: {yaml_quote(f'20_wiki/notes/{slug}.md')}",
        f"page_count: {page_count}",
        f"ocr_pages: {ocr_pages}",
        f"pdf_sha256: {yaml_quote(pdf_sha)}",
        f"converter: {yaml_quote(converter_str)}",
        f"updated: {today}",
    ]
    if needs_ocr_check:
        fm_lines.append("needs_ocr_check: true")
    if why_read:
        fm_lines.append(f"why_read: {yaml_quote(why_read)}")
    fm_lines.append("---")

    header = [
        f"# {authors_year + ' · ' if authors_year else ''}{title}",
        "",
        f"> - 原版文件：[[{rel_pdf}|打开原版 PDF]]（`DOI: {doi or '无'}`，共 {page_count} 页，`SHA-256: {pdf_sha[:12]}`）",
        f"> - 我的笔记：[[20_wiki/notes/{slug}|✍️ 打开 / 新建我的精读笔记]]（按住 Ctrl 点击可右侧分屏配 `PDF++`）",
        "> - **检索视图提醒**：本 Markdown 仅用于全文检索与定位；引用关键数字、分母、图注与限定语前，请点上方页码直链回原版 PDF 视觉复核。",
        "",
        "---",
        "",
    ]

    full_md = "\n".join(fm_lines) + "\n\n" + "\n".join(header) + "\n".join(page_sections)
    if not page_count or sha256_file(pdf_path) != pdf_sha:
        raise RuntimeError("Source PDF changed or conversion produced zero pages")
    footer = hashlib.sha256(full_md.encode()).hexdigest()
    rendered = (full_md + f"\n<!-- lj-pdf-md-sha256: {footer} -->\n").encode()
    if not complete_markdown(rendered, pdf_sha):
        raise ValueError("Page-anchor verification failed")
    atomic_write(md_path, rendered, expected)
    print(f"[CONV]  {md_path.name} ({page_count} pages, ocr_pages={ocr_pages}, {converter_str})")
    if needs_ocr_check and engine != "docling" and ocr_pages == 0:
        print(f"[HINT]  {md_path.name}: low text density ({avg_chars:.0f} chars/page) — install `rapidocr_onnxruntime` or pass `--engine docling --overwrite`")
    return {
        "slug": slug,
        "status": "converted",
        "md_path": str(md_path),
        "page_count": page_count,
        "ocr_pages": ocr_pages,
        "avg_chars_per_page": round(avg_chars, 1),
        "needs_ocr_check": needs_ocr_check,
        "pdf_sha256": pdf_sha,
        "converter": converter_str,
        "extracted_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }


def main(argv: list[str] | None = None) -> int:
    apply_cpu_guard()
    ap = argparse.ArgumentParser(description="Convert local PDFs into page-anchored Obsidian Markdown with auto local OCR.")
    ap.add_argument("--pdf", action="append", default=[], help="PDF path to convert (repeatable)")
    ap.add_argument("--manifest", help="Optional JSON manifest matching fetch_oa.py schema")
    ap.add_argument("--papers-dir", default=default_papers_dir(), help="Papers directory (default: $LJ_PAPERS_DIR or ./papers)")
    ap.add_argument("--engine", choices=["pymupdf", "docling"], default="pymupdf", help="Extraction engine (default: pymupdf)")
    ap.add_argument("--ocr", choices=["auto", "always", "off"], default="auto", help="Local RapidOCR policy for low-text pages (default: auto)")
    ap.add_argument("--max-ocr-pages", type=int, default=40, help="Max pages to OCR per file when --ocr auto/always (0=unlimited, default: 40)")
    ap.add_argument("--overwrite", action="store_true", help="Overwrite existing .md files")
    args = ap.parse_args(argv)

    papers_dir = Path(args.papers_dir)
    ledger = papers_dir / "_provenance.jsonl"
    results: list[dict[str, Any]] = []

    if args.manifest:
        raw = json.loads(Path(args.manifest).read_text(encoding="utf-8-sig"))
        items = raw if isinstance(raw, list) else raw.get("papers", [])
        for item in items:
            slug = item.get("slug")
            if not slug:
                continue
            pdf_path = papers_dir / f"{slug}.pdf"
            if pdf_path.exists():
                res = convert_one(pdf_path, item, overwrite=args.overwrite, engine=args.engine, ocr_mode=args.ocr, max_ocr_pages=args.max_ocr_pages)
                results.append(res)
                if res["status"] == "converted":
                    ledger.parent.mkdir(parents=True, exist_ok=True)
                    with ledger.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps({"event": "pdf_to_md", **res}, ensure_ascii=False) + "\n")

    for p in args.pdf:
        pdf_path = Path(p)
        if pdf_path.exists():
            res = convert_one(pdf_path, {"slug": pdf_path.stem}, overwrite=args.overwrite, engine=args.engine, ocr_mode=args.ocr, max_ocr_pages=args.max_ocr_pages)
            results.append(res)

    print(f"\nConverted={sum(1 for r in results if r['status'] == 'converted')}, Skipped={sum(1 for r in results if r['status'] == 'skipped')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
