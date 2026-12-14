#!/usr/bin/env python3
"""Extract local PDFs into portable UTF-8 Markdown with physical page anchors."""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from contextlib import redirect_stdout
from functools import partial
from statistics import median
from pathlib import Path
from urllib.parse import quote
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
    recommended_pdf_workers,
    pdf_pool_options,
)


def default_papers_dir() -> str:
    env_dir = os.environ.get("LJ_PAPERS_DIR", "").strip()
    if env_dir:
        return env_dir
    return str(Path.cwd() / "papers")


from corpus_schema import append_provenance, sha256_file
from file_cas import atomic_write
from _lj.jsonio import loads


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


def _xy_order(blocks, page_width):
    """Order a clean two-column band without moving interleaved full-width text."""
    by_y = lambda b: (b["bbox"][1], b["bbox"][0])
    mid, margin = page_width / 2, page_width * .025
    full, left, right = [], [], []
    for block in blocks:
        x0, _, x1, _ = block["bbox"]
        if x1 - x0 > .58 * page_width or (x0 < mid - margin and x1 > mid + margin):
            full.append(block)
        elif x1 <= mid + margin and (x0 + x1) / 2 < mid:
            left.append(block)
        elif x0 >= mid - margin:
            right.append(block)
        else:
            return sorted(blocks, key=by_y)
    if min(len(left), len(right)) < 2:
        return sorted(blocks, key=by_y)
    top = min(b["bbox"][1] for b in left + right)
    bottom = max(b["bbox"][3] for b in left + right)
    prefix, suffix = [], []
    for b in full:
        if b["bbox"][3] <= top + 2:
            prefix.append(b)
        elif b["bbox"][1] >= bottom - 2:
            suffix.append(b)
        else:
            return sorted(blocks, key=by_y)
    return [b for group in (prefix, left, right, suffix) for b in sorted(group, key=by_y)]


def _fast_page(page, flags):
    blocks = [b for b in page.get_text("dict", flags=flags).get("blocks", []) if b.get("lines")]
    # PyMuPDF can put separate columns at the same y coordinate in one block.
    mid, margin = page.rect.width / 2, page.rect.width * .025
    split_blocks = []
    for block in blocks:
        lines = block["lines"]
        left = [line for line in lines if line.get("bbox") and line["bbox"][2] <= mid - margin]
        right = [line for line in lines if line.get("bbox") and line["bbox"][0] >= mid + margin]
        if left and right and len(left) + len(right) == len(lines):
            for side in (left, right):
                boxes = [line["bbox"] for line in side]
                split_blocks.append({"lines": side, "bbox": (
                    min(b[0] for b in boxes), min(b[1] for b in boxes),
                    max(b[2] for b in boxes), max(b[3] for b in boxes))})
        else:
            split_blocks.append(block)
    blocks = split_blocks
    sizes = [s["size"] for b in blocks for line in b["lines"] for s in line["spans"] if s["text"].strip()]
    baseline = median(sizes) if sizes else 0
    paragraphs = []
    for block in _xy_order(blocks, page.rect.width):
        buffer = ""
        for line in block["lines"]:
            spans = [s for s in line["spans"] if s["text"].strip()]
            text = "".join(s["text"] for s in line["spans"]).strip()
            if not text:
                continue
            size = median(s["size"] for s in spans)
            bold = all(s.get("flags", 0) & 16 for s in spans)
            if baseline and len(text) <= 100 and (size >= 1.18 * baseline or bold and size >= 1.08 * baseline):
                if buffer:
                    paragraphs.append(buffer)
                    buffer = ""
                paragraphs.append(("## " if size >= 1.35 * baseline else "### ") + text)
            elif re.search(r"[^\W\d_][\-\u00ad]$", buffer) and text[0].islower():
                buffer = buffer[:-1] + text
            else:
                buffer = (buffer + " " + text).strip()
        if buffer:
            paragraphs.append(buffer)
    return "\n\n".join(paragraphs)


def extract_pages_pymupdf(pdf_path: Path, ocr_mode: str = "auto", max_ocr_pages: int = 40,
                          profile: str = "fast") -> tuple[list[str], str, int]:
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
    use_to_markdown = profile == "forensic" and hasattr(doc, "to_markdown")
    methods: set[str] = set()
    pages: list[str] = []
    ocr_engine = None
    ocr_tried = False
    ocr_pages = 0

    try:
        for i in range(n_pages):
            text = ""
            method = ""
            page = doc[i]
            if ocr_mode != "always" and profile == "fast":
                # SEARCH deliberately excludes image bytes. Dict flags retain span
                # typography, which blocks/plain extraction would discard.
                text = _fast_page(page, pymupdf.TEXTFLAGS_SEARCH)
                method = f"pymupdf-{pymupdf.__version__}:fast-xy-dict"
            elif ocr_mode != "always":
                # Fast text-layer probe first: skip heavy neural layout (doc.to_markdown) on scanned/empty pages,
                # while preserving the JSTOR/scanned-overlay fallback when to_markdown drops invisible OCR text.
                raw_plain = (page.get_text("text") or "").strip()
                raw_non_ws = len(re.sub(r"\s+", "", raw_plain))
                if use_to_markdown and raw_non_ws >= 80:
                    try:
                        try:
                            md = doc.to_markdown(pages=[i], page_chunks=True, use_ocr=False)
                        except TypeError:
                            md = doc.to_markdown(pages=[i], use_ocr=False)
                        if isinstance(md, list) and md and isinstance(md[0], dict):
                            md = md[0].get("text")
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
            should_ocr = under_ocr_cap and (
                ocr_mode == "always"
                or (ocr_mode == "auto" and non_ws < 80 and bool(page.get_images()))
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
    finally:
        doc.close()
    return pages, ", ".join(sorted(methods)), ocr_pages


def extract_pages_docling(pdf_path: Path) -> tuple[list[str], str, int]:
    resources = os.environ.get("LJ_DOCLING_ARTIFACTS", "").strip()
    if not resources or not Path(resources).is_dir():
        raise RuntimeError("Docling needs an existing local LJ_DOCLING_ARTIFACTS directory")
    apply_cpu_guard()
    try:
        import torch  # type: ignore

        torch.set_num_threads(recommended_num_threads())
    except Exception:
        pass
    try:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption
    except ImportError as exc:
        raise RuntimeError("install the optional local Docling adapter first") from exc

    options = PdfPipelineOptions(artifacts_path=Path(resources).resolve(), enable_remote_services=False, do_ocr=False)
    if (not getattr(options, "artifacts_path", None) or getattr(options, "enable_remote_services", True)
            or getattr(options, "do_ocr", True)):
        raise RuntimeError("Docling lacks the required local pipeline options")
    converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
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
    profile: str = "fast",
) -> dict[str, Any]:
    slug = meta.get("slug") or pdf_path.stem
    md_path = pdf_path.with_suffix(".md")
    original = md_path.read_bytes() if md_path.exists() else None
    expected = hashlib.sha256(original).hexdigest() if original is not None else "missing"
    pdf_sha = sha256_file(pdf_path)
    for key in ("sha256", "pdf_sha256"):
        if key in meta and meta[key] != pdf_sha:
            raise RuntimeError("CAS 409: PDF bytes differ from the intake record")
    if engine == "docling" and ocr_mode == "always":
        raise ValueError("use the local PyMuPDF/RapidOCR path for forced OCR")
    identity = [engine, profile, ocr_mode, max_ocr_pages, rel_prefix, {k: meta.get(k) for k in
                ("slug", "title", "authors_year", "venue", "doi", "serves", "why_read")}]
    profile_hash = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if original and not overwrite and (f"conversion_profile: {profile_hash}\n".encode() in original
                                       and complete_markdown(original, pdf_sha)):
        return {"slug": slug, "status": "skipped", "md_path": str(md_path)}
    if engine == "docling":
        pages, converter_str, ocr_pages = extract_pages_docling(pdf_path)
    else:
        pages, converter_str, ocr_pages = extract_pages_pymupdf(pdf_path, ocr_mode=ocr_mode, max_ocr_pages=max_ocr_pages, profile=profile)

    page_count = len(pages)
    total_chars = sum(len(re.sub(r"\s+", "", p)) for p in pages)
    avg_chars = (total_chars / page_count) if page_count else 0.0
    needs_ocr_check = page_count > 0 and avg_chars < 120
    rel_pdf = f"{rel_prefix}/{pdf_path.name}" if rel_prefix else pdf_path.name
    href = quote(rel_pdf, safe="/")
    page_sections: list[str] = []
    for i, text in enumerate(pages):
        pno = i + 1
        page_sections.append(
            f"## Page {pno} · [Original page]({href}#page={pno})\n"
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
        f"slug: {yaml_quote(str(slug))}",
        f"title: {yaml_quote(title)}",
        f"authors_year: {yaml_quote(authors_year)}",
        f"venue: {yaml_quote(venue)}",
        f"doi: {yaml_quote(doi)}",
        "source_format: pdf",
        f"conversion_profile: {profile_hash}",
        f"serves: {yaml_quote(str(serves))}",
        "read_status: ready",
        "provenance: source",
        "privacy: private",
        f"pdf_file: {yaml_quote(rel_pdf)}",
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
        f"> [Original PDF]({href}) · {page_count} pages · SHA-256 {pdf_sha}",
        "> Check numbers, denominators and qualifiers on the original page before citing.",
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
    if original is not None and not rendered.startswith(original):
        # A genuine truncation is a byte prefix. A note, edited page or unknown
        # legacy conversion is not disposable, even with --overwrite.
        if not overwrite or not complete_markdown(original, pdf_sha):
            raise RuntimeError("CAS 409 Conflict: preserve the existing Markdown and review a separate extraction")
    atomic_write(md_path, rendered, expected)
    print(f"[CONV]  {md_path.name} ({page_count} pages, ocr_pages={ocr_pages}, {converter_str})")
    if needs_ocr_check and engine != "docling" and ocr_pages == 0:
        print(f"[HINT]  {md_path.name}: low text density ({avg_chars:.0f} chars/page) — install `rapidocr_onnxruntime` and review the original pages")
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


def _convert_task(task, **options):
    pdf_path, meta, from_manifest = task
    try:
        if from_manifest and (meta.get("title") or meta.get("doi")):
            from verify_pdf import validate
            found = validate(pdf_path, title=meta.get("title") or "", doi=meta.get("doi") or "",
                             authors_year=meta.get("authors_year") or "", year=meta.get("year"),
                             kind=meta.get("kind") or "paper")
            if found["status"] != "verified":
                raise ValueError("manifest identity or document role needs review")
            meta = {"pdf_sha256": found["sha256"], **meta}
            if meta["pdf_sha256"] != found["sha256"]:
                raise RuntimeError("CAS 409: manifest PDF digest differs from verified bytes")
        return convert_one(pdf_path, meta, **options)
    except (RuntimeError, ValueError, TypeError, OSError) as exc:
        return {"slug": pdf_path.stem, "status": "failed", "error": str(exc)}


def _serial_worker():
    """Limited child used when multiprocessing IPC is unavailable."""
    request = json.load(sys.stdin)
    results = []
    for name, meta, from_manifest in request["tasks"][:20]:
        try:
            with redirect_stdout(sys.stderr):
                result = _convert_task((Path(name), meta, from_manifest), **request["options"])
        except (Exception, SystemExit) as exc:
            result = {"status": "failed", "error": type(exc).__name__, "slug": Path(name).stem}
        results.append(result)
    print(json.dumps(results, ensure_ascii=True))


def convert_batch_isolated(tasks, **options):
    """Run one generation in a plain child without multiprocessing IPC."""
    if not 1 <= len(tasks) <= 20:
        raise ValueError("An isolated generation must contain 1–20 PDFs")
    payload = {"tasks": [(str(path.resolve()), meta, log) for path, meta, log in tasks], "options": options}
    run = subprocess.run([sys.executable, "-c", "from pdf_to_md import _serial_worker; _serial_worker()"],
                         cwd=SCRIPT_DIR, input=json.dumps(payload, ensure_ascii=True).encode(),
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    return json.loads(run.stdout)


def main(argv: list[str] | None = None) -> int:
    apply_cpu_guard()
    ap = argparse.ArgumentParser(description="Convert local PDFs into page-anchored Markdown with auto local OCR.")
    ap.add_argument("--pdf", action="append", default=[], help="PDF path to convert (repeatable)")
    ap.add_argument("--manifest", help="Optional JSON manifest matching fetch_oa.py schema")
    ap.add_argument("--papers-dir", default=default_papers_dir(), help="Papers directory (default: $LJ_PAPERS_DIR or ./papers)")
    ap.add_argument("--engine", choices=["pymupdf", "docling"], default="pymupdf", help="Extraction engine (default: pymupdf)")
    ap.add_argument("--ocr", choices=["auto", "always", "off"], default="auto", help="Local RapidOCR policy for low-text pages (default: auto)")
    ap.add_argument("--max-ocr-pages", type=int, default=40, help="Max pages to OCR per file when --ocr auto/always (0=unlimited, default: 40)")
    ap.add_argument("--overwrite", action="store_true", help="Regenerate an intact unmodified extraction of the same PDF")
    ap.add_argument("--profile", choices=("fast", "forensic"), default="fast")
    ap.add_argument("--workers", type=int, default=recommended_pdf_workers())
    args = ap.parse_args(argv)
    if args.workers < 1:
        ap.error("--workers must be positive")

    papers_dir = Path(args.papers_dir)
    ledger = papers_dir / "_provenance.jsonl"
    results: list[dict[str, Any]] = []

    tasks = {}
    missing = 0
    if args.manifest:
        try:
            raw = loads(Path(args.manifest).read_bytes())
        except (OSError, ValueError):
            ap.error("unreadable or ambiguous manifest")
        items = raw.get("papers") if isinstance(raw, dict) else raw
        if not isinstance(items, list) or not items:
            ap.error("expected a list of PDF records")
        slugs = set()
        for item in items:
            slug = item.get("slug") if isinstance(item, dict) else None
            if (not isinstance(slug, str) or not slug or slug in {".", ".."} or re.search(r'[/\\:\x00-\x1f]', slug)
                    or slug != slug.strip() or slug.casefold() in slugs):
                ap.error("invalid or duplicate manifest slug")
            slugs.add(slug.casefold())
            pdf_path = papers_dir / f"{slug}.pdf"
            if pdf_path.is_symlink() or pdf_path.resolve().parent != papers_dir.resolve():
                ap.error("manifest path leaves the corpus or is redirected")
            if pdf_path.is_file():
                tasks[pdf_path.resolve()] = (pdf_path, item, True)
            else:
                missing += 1
    for p in args.pdf:
        pdf_path = Path(p)
        if pdf_path.suffix.lower() != ".pdf":
            ap.error("expected a PDF path")
        if pdf_path.is_file():
            tasks.setdefault(pdf_path.resolve(), (pdf_path, {"slug": pdf_path.stem}, False))
        else:
            missing += 1

    options = dict(overwrite=args.overwrite, engine=args.engine, ocr_mode=args.ocr,
                   max_ocr_pages=args.max_ocr_pages, profile=args.profile)
    convert = partial(_convert_task, **options)

    def record(batch, output):
        for (_, _, log), res in zip(batch, output):
            results.append(res)
            if log and res["status"] == "converted":
                append_provenance(ledger, {"event": "pdf_to_md", **res})

    if not tasks and not missing:
        ap.error("no matching local PDF files")
    pending = list(tasks.values())
    if len(pending) <= 1:
        record(pending, map(convert, pending))
    else:
        # Bounded generations also avoid the CPython recycling deadlock when
        # a worker retires while the executor still has queued work.
        isolated = False
        for start in range(0, len(pending), 20):
            batch = pending[start:start+20]
            if not isolated:
                try:
                    executor = concurrent.futures.ProcessPoolExecutor(**pdf_pool_options(min(args.workers, len(batch))))
                except OSError:
                    isolated = True
                    print("[PDF] Process-pool IPC unavailable; using bounded serial children.", file=sys.stderr)
                else:
                    with executor:
                        record(batch, executor.map(convert, batch))
            if isolated:
                record(batch, convert_batch_isolated(batch, **options))

    print(f"\nConverted={sum(1 for r in results if r['status'] == 'converted')}, Skipped={sum(1 for r in results if r['status'] == 'skipped')}, Missing={missing}")
    failures = [r for r in results if r["status"] == "failed"]
    for result in failures:
        print(f"[CONV-FAIL] {result['slug']}: {result['error']}", file=sys.stderr)
    if failures:
        return 49 if any("409" in item["error"] for item in failures) else 1
    return 11 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
