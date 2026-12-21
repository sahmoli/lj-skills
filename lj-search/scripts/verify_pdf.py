#!/usr/bin/env python3
"""Dual-axis (Identity x Role) semantic PDF verifier for `lj-fetch` (v3.0).

Prevents false successes (Cloudflare HTML, truncated downloads, publisher media kits,
GDPR takedown stubs, standalone 76-page Supporting Information files masquerading as
the main article, and correction/retraction notices) WITHOUT falsely discarding valid
1-to-3 page short communications (*Science*, *Current Biology*, *FEE*), bound Main+SI PDFs,
or scanned legacy PDFs.

Outcomes (`status` + `role`):
  - `verified`        (`role: main` | `main_with_bound_si`): valid PDF + identity match + main article present.
  - `verified-si`     (`role: supplement`): valid PDF matching target identity, but standalone Supporting
                      Information / Supplementary Material without main-article body. Caller files as `{slug}-si-N.pdf`.
  - `verified-review` (`role: peer_review`): valid PDF matching target identity, but standalone Open Peer Review
                      History / Decision Letter / Referee Report. Caller files as `{slug}-peer-review.pdf`.
  - `needs-review`    (`role: low_text_scan` | `notice_or_stub` | `uncertain`): valid PDF needing OCR or human check.
  - `rejected`        (`role: rejected`): not a PDF, <20 KB, missing `%%EOF`, media kit, GDPR removal stub,
                      or clear wrong article.

Exit codes:
  0 -> verified
  2 -> verified-si
  3 -> needs-review
  4 -> verified-review
  1 -> rejected
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SCRIPT_DIR), str(SHARED_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from pdf_facts import PdfFacts, scan_stream
from console import console_print as print
from corpus_schema import clean_doi, strict_doi
from cpu_guard import OCR_RUN_LOCK, apply_cpu_guard, get_shared_rapidocr  # noqa: E402

STOPWORDS = {
    "the", "a", "an", "of", "on", "in", "for", "and", "to", "is", "are", "was", "were",
    "with", "from", "by", "at", "as", "or", "via", "into", "their", "its", "this", "that",
    "using", "study", "analysis", "effects", "effect", "review", "towards", "toward",
}

CORRECTION_RE = re.compile(
    r"(?:^|\n|\s)(?:author\s+correction|publisher\s+correction|corrigendum|erratum|"
    r"retraction\s+note|retraction\s+notice|expression\s+of\s+concern|addendum\s+to)\b",
    re.IGNORECASE,
)

MEDIA_KIT_RE = re.compile(
    r"\b(?:media\s+kit|advertising\s+rates|rate\s+card|sponsorship\s+opportunities|"
    r"editorial\s+calendar|circulation\s+and\s+readership)\b",
    re.IGNORECASE,
)

GDPR_TAKEDOWN_RE = re.compile(
    r"\b(?:removed\s+for\s+data\s+protection|gdpr\s+compliance\s+notice|"
    r"this\s+file\s+has\s+been\s+withdrawn\s+from\s+pure|"
    r"full\s+text\s+is\s+currently\s+under\s+embargo\s+until)\b",
    re.IGNORECASE,
)

STANDALONE_SI_HEAD_RE = re.compile(
    r"(?:^\s*|\n\s*)(?:supporting\s+information|supplementary\s+(?:information|materials?|data|text|appendix|figures?|tables?)|"
    r"electronic\s+supplementary\s+material|online\s+supporting\s+information|appendix\s+s1)\b",
    re.IGNORECASE,
)

PEER_REVIEW_HEAD_RE = re.compile(
    r"(?:^\s*|\n\s*|\b)(?:open\s+peer\s+review|peer\s+review\s+(?:history|file|report|comments)|"
    r"review\s+history|decision\s+letter|editorial\s+decision\s+letter|transparent\s+peer\s+review|"
    r"referee\s+report(?:s)?|reviewers?\s+comments?\s+to\s+author)\b",
    re.IGNORECASE,
)

MAIN_BODY_CUE_RE = re.compile(
    r"\b(?:abstract|summary|introduction|keywords|key\s+words|significance\s+statement)\b",
    re.IGNORECASE,
)

BOOK_REVIEW_RE = re.compile(
    r"(?:\bbook\s+reviews?\b|\breviewed\s+work\(s\)\s*:|\bbook\s+review\s+section\b)",
    re.IGNORECASE,
)

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>\]\)]+", re.IGNORECASE)


def normalize_text(text: str) -> str:
    """NFKC-normalize, heal line-break hyphenations, and lowercase alphanumerics."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text)
    s = s.replace("\u00ad", "").replace("\u2010", "-").replace("\u2011", "-")
    s = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", s)
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", s.lower()).strip()


def title_tokens(title: str) -> list[str]:
    normed = normalize_text(title)
    toks = [w for w in normed.split() if len(w) > 4 and w not in STOPWORDS]
    if not toks:
        toks = [w for w in normed.split() if len(w) >= 3 and w not in STOPWORDS]
    return list(dict.fromkeys(toks))


def extract_author_surname(authors_year: str) -> str:
    s = (authors_year or "").strip()
    if not s:
        return ""
    first = re.split(r"\s+et\s+al\.?|[,(&\d]", s, maxsplit=1)[0].strip()
    parts = [p for p in normalize_text(first).split() if len(p) >= 2]
    return parts[-1] if parts else ""


def extract_year(authors_year: str, year: str | int | None = None) -> str:
    if year:
        m = re.search(r"\b(18|19|20)\d{2}\b", str(year))
        if m:
            return m.group(0)
    m = re.search(r"\b(18|19|20)\d{2}\b", authors_year or "")
    return m.group(0) if m else ""


def extract_pdf_head_info(pdf: Path) -> dict[str, Any]:
    """Extract first-3-page text, tail SI cues, and embedded DOI/title candidates."""
    info: dict[str, Any] = {
        "pages": 0,
        "head_text": "",
        "first_page_top": "",
        "first_page_text": "",
        "tail_top": "",
        "sampled_pages": [],
        "extracted_chars": 0,
        "detected_dois": [],
        "pdf_title_meta": "",
        "error": "",
    }
    try:
        import pymupdf  # type: ignore
    except ImportError:
        info["error"] = "pymupdf-missing"
        return info

    try:
        doc = pymupdf.open(pdf)
        n_pages = len(doc)
        info["pages"] = n_pages
        meta = doc.metadata or {}
        info["pdf_title_meta"] = (meta.get("title") or "").strip()
        meta_doi_str = " ".join(str(meta.get(k) or "") for k in ("title", "subject", "doi", "keywords"))
        chunks: list[str] = []
        for i in range(min(3, n_pages)):
            txt = doc[i].get_text("text") or ""
            chunks.append(txt)
            if i == 0:
                info["first_page_top"] = txt[:900]
                info["first_page_text"] = txt
        if n_pages > 3:
            tail = doc[-1].get_text("text") or ""
            info["tail_top"] = tail[:600]
        else:
            tail = ""
        interior_proofs = {}
        for index in range(3, min(n_pages - 1, 53)):
            for marker, evidence in _proof_evidence(doc[index].get_text("text") or "").items():
                interior_proofs.setdefault(marker, evidence)
            if len(interior_proofs) == len(PROOF_MARKERS):
                break
        info["interior_proofs"] = interior_proofs
        head = "\n".join(chunks)
        info["metadata_dois"] = [clean_doi(m.group()) for m in DOI_RE.finditer(meta_doi_str)]
        extracted_chars = len(re.sub(r"\s+", "", head))
        # Fast 1-2 page local RapidOCR probe for scanned classic PDFs with 0 embedded text
        if extracted_chars < 80 and n_pages >= 2:
            try:
                ocr = get_shared_rapidocr()
                if ocr is not None:
                    ocr_chunks: dict[int, str] = {}
                    for pi in range(min(2, n_pages)):
                        if not doc[pi].get_images():
                            continue
                        pix = doc[pi].get_pixmap(dpi=150, alpha=False)
                        png_bytes = pix.tobytes("png")
                        with OCR_RUN_LOCK:
                            res, _ = ocr(png_bytes)
                        if res:
                            ptxt = "\n".join(str(r[1]).strip() for r in res if len(r) >= 2 and str(r[1]).strip())
                            if ptxt:
                                ocr_chunks[pi] = ptxt
                                if pi == 0 and not info["first_page_top"].strip():
                                    info["first_page_top"] = ptxt[:900]
                                    info["first_page_text"] = ptxt
                                if len(re.sub(r"\s+", "", "\n".join(ocr_chunks.values()))) >= 200:
                                    break
                    if ocr_chunks:
                        for page_index, text in ocr_chunks.items():
                            chunks[page_index] = (chunks[page_index] + "\n" + text).strip()
                        head = "\n".join(chunks)
                        extracted_chars = len(re.sub(r"\s+", "", head))
            except Exception:
                pass
        doc.close()
        info["sampled_pages"] = [*chunks, tail] if n_pages > 3 else chunks
        info["head_text"] = head
        info["extracted_chars"] = extracted_chars
        found_dois = [clean_doi(m.group(0)) for m in DOI_RE.finditer(head + "\n" + meta_doi_str)]
        info["detected_dois"] = list(dict.fromkeys(d for d in found_dois if d))
    except Exception as exc:
        info["error"] = f"unreadable: {exc}"
    return info


def classify_role(first_top: str, head_raw: str, tail_top: str, pages: int, target_title: str) -> str:
    """Classify verified identity document into `peer_review` | `supplement` | `main_with_bound_si` | `main`."""
    target_wants_si = bool(STANDALONE_SI_HEAD_RE.search(target_title or ""))
    target_wants_review = bool(PEER_REVIEW_HEAD_RE.search(target_title or ""))
    top_650 = first_top[:650]
    top_450 = first_top[:450]
    # Positive main-article evidence on page 1: explicit Abstract/Significance
    p1_has_abstract = bool(re.search(r"\b(?:abstract|significance\s+statement)\b", first_top, re.I))
    has_main_cue = bool(MAIN_BODY_CUE_RE.search(head_raw[:2500]))
    if not target_wants_review and PEER_REVIEW_HEAD_RE.search(top_650) and not p1_has_abstract:
        return "peer_review"
    si_banner_at_top = bool(STANDALONE_SI_HEAD_RE.search(top_450))
    if si_banner_at_top and not p1_has_abstract and not target_wants_si:
        return "supplement"
    if pages > 8 and bool(STANDALONE_SI_HEAD_RE.search(tail_top)) and has_main_cue:
        return "main_with_bound_si"
    return "main"


PROOF_MARKERS = {
    "uncorrected_proof": r"\bUNCORRECTED\s+PROOF\b",
    "corrected_proof": r"\bCORRECTED\s+PROOF\b",
    "journal_pre_proof": r"\bJournal\s+Pre[-\s]+proof\b",
    "galley_proof": r"\bGALLEY\s+PROOF\b",
    "author_query_form": r"\bAuthor\s+Query\s+Form\b",
}
VISIBLE_VERSIONS = {
    "AO": r"(?im)^\s*(?:article version:\s*)?(?:author[’']?s original|submitted manuscript|preprint)\s*$",
    "AM": r"(?im)^\s*(?:article version:\s*)?(?:author accepted manuscript|accepted manuscript)\s*$",
    "VoR": r"(?im)^\s*(?:article version:\s*)?version of record\s*$",
}


REFERENCE_HEADING = r"(?im)^\s*(?:references|bibliography|literature cited)\b"
_BODY_SECTIONS = ("abstract", "introduction", "summary", "background", "methods", "methodology",
                  "materials and methods", "results", "discussion", "conclusion", "conclusions")
_SECTION_LABEL = "|".join(r"\s+".join(r"\s*".join(word) for word in section.split())
                          for section in _BODY_SECTIONS)
_SECTION_NUMBER = r"[\[(]?(?:\d+(?:\.\d+)*|[ivxlcdm]+)[\])]?"
_SECTION_PUNCTUATION = r".:|)\]/\u00b7\u2013\u2014\u2022-"
_SECTION_SEPARATOR = rf"[\s{_SECTION_PUNCTUATION}]+"
_BODY_HEADING = re.compile(
    rf"^[\t ]*(?!{DOI_RE.pattern})(?:(?:{_SECTION_NUMBER}{_SECTION_SEPARATOR})?(?:{_SECTION_LABEL})\b"
    rf"|\d+(?:\.\d+)+[\t {_SECTION_PUNCTUATION}]+\S)",
    re.I | re.M,
)
_CITATION_CONTEXT = re.compile(r"^[\t ]*(?:\[\d+\][\t ]+|(?:we cite|as cited in|cited by|see also|see e\.g\.)\b)", re.I | re.M)
_HEADER_DOI = re.compile(
    r"^[\t ]*(?:[\w .,'’&()-]{1,100}\b(?:19|20)\d{2}\)?[ \t]+(?=(?:article[ \t]+)?doi\b))?"
    r"(?:(?:article[\t ]+)?doi[\t ]*:[\t ]*)?(?:https?://(?:dx\.)?doi\.org/)?(" + DOI_RE.pattern + ")",
    re.I | re.M,
)


def _article_header(text, title):
    top = text[:900]
    # Some short articles use Summary as a banner above the title and article DOI.
    banner = re.match(
        r"(?im)\s*summary[^\S\n]*\n([^\n]+)\n[^\S\n]*doi:[^\S\n]*" rf"{DOI_RE.pattern}[^\S\n]*$",
        top,
    )
    if banner and title and normalize_text(banner[1]) == normalize_text(title):
        return banner[0]
    end = min((match.start() for pattern in (_BODY_HEADING, _CITATION_CONTEXT)
               if (match := pattern.search(top))), default=len(top))
    return top[:end]


def _proof_evidence(text):
    body = re.split(REFERENCE_HEADING, text, 1)[0]
    return {marker: " ".join(match[0].split()) for marker, pattern in PROOF_MARKERS.items()
            if (match := re.search(pattern, body, re.I))}


def validate(
    pdf: Path,
    title: str = "",
    doi: str = "",
    authors_year: str = "",
    year: str | int | None = None,
    min_pages: int = 1,
    min_bytes: int = 20_000,
    kind: str = "paper",
    facts: PdfFacts | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "status": "rejected",  # verified | verified-si | needs-review | rejected
        "role": "rejected",    # main | main_with_bound_si | supplement | low_text_scan | notice_or_stub | uncertain | rejected
        "pdf": str(pdf),
        "bytes": 0,
        "pages": 0,
        "magic": False,
        "eof": False,
        "extracted_chars": 0,
        "doi_found": False,
        "title_coverage": None,
        "author_found": False,
        "year_found": False,
        "possible_correction": False,
        "short_paper": False,
        "detected_dois": [],
        "header_dois": [],
        "metadata_dois": [],
        "jav_scheme": "NISO-RP-8-2026",
        "jav_version": "",
        "coar_version": "",
        "version_confidence": "unknown",
        "version_evidence": [],
        "proof_markers": [],
        "text_layer_quality": "unknown",
        "citation_ready": False,
        "review_priority": "standard",
        "role_warning": "",
        "reason": "",
    }
    if not pdf.exists():
        result["reason"] = "missing-file"
        return result

    if facts is None:
        with pdf.open("rb") as stream:
            facts = scan_stream(stream)
    result.update(bytes=facts.size, magic=facts.magic, eof=facts.eof, sha256=facts.sha256)

    if not result["magic"]:
        result["reason"] = "not-pdf"
        return result
    if facts.size < min_bytes:
        result["reason"] = f"too-small ({facts.size} bytes)"
        return result
    if not result["eof"]:
        result["reason"] = "truncated-no-eof"
        return result

    head_info = extract_pdf_head_info(pdf)
    # A previous stream receipt does not authenticate a later file at that path.
    with pdf.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != facts.sha256:
            result["reason"] = "pdf-changed-after-scan"
            return result
    if head_info["error"]:
        result["reason"] = head_info["error"]
        return result

    pages = int(head_info["pages"])
    result["pages"] = pages
    result["extracted_chars"] = int(head_info["extracted_chars"])
    result["detected_dois"] = head_info["detected_dois"]
    result["short_paper"] = pages <= 3

    if pages < min_pages:
        result["reason"] = f"too-few-pages ({pages})"
        return result

    head_raw = head_info["head_text"]
    first_top = head_info["first_page_top"]
    first_page = head_info.get("first_page_text") or first_top
    visible = re.split(REFERENCE_HEADING, first_page, 1)[0]
    header = re.sub(r"-\s*\n\s*", "-", _article_header(visible, title))
    primary = {clean_doi(m[1]).lower() for m in _HEADER_DOI.finditer(header)} - {""}
    metadata = {d.lower() for d in head_info.get("metadata_dois", ()) if d}
    target_doi = clean_doi(doi).lower()
    result.update(header_dois=sorted(primary), primary_dois=sorted(primary), metadata_dois=sorted(metadata),
                  doi_found=bool(target_doi and target_doi in primary),
                  text_layer_quality="good" if result["extracted_chars"] >= 200 else "low")
    sampled = head_info.get("sampled_pages") or [head_raw, head_info["tail_top"]]
    proofs = dict(head_info.get("interior_proofs") or {})
    for page in sampled:
        proofs.update(_proof_evidence(page))
    for marker in PROOF_MARKERS:
        if marker in proofs:
            result["proof_markers"].append(marker)
            result["version_evidence"].append(proofs[marker])
    if result["proof_markers"]:
        result.update(jav_version="PF", coar_version="P", version_confidence="high")
    else:
        for version, pattern in VISIBLE_VERSIONS.items():
            if match := re.search(pattern, header[:900]):
                result.update(jav_version=version, coar_version=version, version_confidence="high",
                              version_evidence=[match[0].strip()])
                break
    if "author_query_form" in result["proof_markers"]:
        result["role_warning"] = "contains_author_query_form"

    if MEDIA_KIT_RE.search(first_top) and "media kit" not in (title or "").lower():
        result["reason"] = "wrong-article (publisher media kit)"
        return result

    if GDPR_TAKEDOWN_RE.search(head_raw[:1800]):
        result["reason"] = "wrong-article (GDPR/embargo takedown notice)"
        return result

    target_wants_review = "review" in (title or "").lower()
    if not target_wants_review and BOOK_REVIEW_RE.search(head_raw[:2000]) and (kind == "book" or pages <= 6):
        result["status"] = "rejected"
        result["role"] = "book_review"
        result["reason"] = "wrong-article (book review, not primary work)"
        return result

    if kind == "book" and pages < 20 and min_pages <= 1:
        result["status"] = "needs-review"
        result["role"] = "book_excerpt"
        result["reason"] = f"book-too-short ({pages}p < 20p; likely chapter excerpt or review)"
        return result

    if result["extracted_chars"] < 100:
        result["status"] = "needs-review"
        result["role"] = "low_text_scan"
        result["reason"] = f"needs-ocr-review (low text layer: {result['extracted_chars']} chars)"
        if target_doi in metadata and target_doi not in primary:
            result["reason"] += " (metadata-only-doi)"
        return result

    target_is_correction = bool(CORRECTION_RE.search(title or ""))
    if CORRECTION_RE.search(first_top[:600]) and not target_is_correction:
        result["possible_correction"] = True

    hn = normalize_text(head_raw + " " + head_info["pdf_title_meta"])
    toks = title_tokens(title)
    coverage: float | None = None
    if toks:
        hit = sum(1 for t in toks if t in hn)
        coverage = round(hit / len(toks), 3)
        result["title_coverage"] = coverage

    surname = extract_author_surname(authors_year)
    yr = extract_year(authors_year, year)
    if surname:
        result["author_found"] = surname in hn
    if yr:
        result["year_found"] = yr in hn

    if result["possible_correction"]:
        result["status"] = "needs-review"
        result["role"] = "notice_or_stub"
        result["reason"] = "possible-correction-notice (correction/erratum header detected on page 1)"
        return result

    role = classify_role(first_top, head_raw, head_info["tail_top"], pages, title)
    result["role"] = role
    if not (target_doi or toks or surname):
        result.update(status="needs-review", reason="structure-only (no independent identity supplied)")
        return result
    if target_doi and primary != {target_doi}:
        metadata_only = target_doi in metadata and target_doi not in primary
        result.update(status="needs-review" if not primary or result["doi_found"] or metadata_only else "rejected",
                      reason="metadata-only-doi" if metadata_only else "missing or conflicting primary DOI")
        visible = normalize_text(head_raw)
        if (not primary and toks and sum(t in visible for t in toks) / len(toks) >= 0.85
                and surname and surname in visible and yr and yr in visible
                and result["text_layer_quality"] == "good"):
            result["review_priority"] = "high_confidence_match"
        return result
    header_title = normalize_text(header)
    doi_pass = result["doi_found"] and (not toks or sum(t in header_title for t in toks) / len(toks) >= 0.55)
    metadata_pass = (not target_doi and not primary and coverage is not None and coverage >= 0.90
                     and result["author_found"] and result["year_found"] and len(toks) >= 3)

    if doi_pass or metadata_pass:
        if role == "peer_review":
            result["ok"] = False
            result["status"] = "verified-review"
            result["reason"] = "standalone-peer-review (Open Peer Review / Decision Letter; not main article)"
            return result
        if role == "supplement":
            result["ok"] = False
            result["status"] = "verified-si"
            result["reason"] = "standalone-supplement (Supporting Information header without main-text body)"
            return result
        result["ok"] = True
        result["status"] = "verified"
        result["reason"] = "ok"
        result["citation_ready"] = result["jav_version"] not in {"PF", "AO"}
        return result

    if result["doi_found"] or (coverage is not None and coverage >= 0.30) or (result["author_found"] and result["year_found"]):
        result["status"] = "needs-review"
        result["role"] = "uncertain"
        result["reason"] = (
            f"uncertain-identity (doi_found={result['doi_found']}, "
            f"title_coverage={coverage}, author={result['author_found']}, year={result['year_found']})"
        )
        return result

    result["status"] = "rejected"
    result["role"] = "rejected"
    result["reason"] = (
        f"wrong-article (doi_found={result['doi_found']}, "
        f"title_coverage={coverage if coverage is not None else 'n/a'})"
    )
    return result


sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.store import create_once, report_conflicts


@report_conflicts
def main(argv: list[str] | None = None) -> int:
    apply_cpu_guard()
    ap = argparse.ArgumentParser(description="Dual-axis (Identity x Role) semantic PDF verifier (`lj-fetch` v3.0).")
    ap.add_argument("--pdf", required=True, type=Path)
    ap.add_argument("--title", default="")
    ap.add_argument("--doi", default="")
    ap.add_argument("--authors-year", default="")
    ap.add_argument("--year", default="")
    ap.add_argument("--min-pages", type=int, default=1)
    ap.add_argument("--min-bytes", type=int, default=20_000)
    ap.add_argument("--kind", choices=["paper", "book"], default="paper")
    ap.add_argument("--json-out", type=Path)
    args = ap.parse_args(argv)
    try:
        args.doi = strict_doi(args.doi)
    except ValueError:
        ap.error("Invalid DOI")

    res = validate(
        args.pdf,
        title=args.title,
        doi=args.doi,
        authors_year=args.authors_year,
        year=args.year or None,
        min_pages=args.min_pages,
        min_bytes=args.min_bytes,
        kind=args.kind,
    )
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        create_once(args.json_out, text + "\n")
    print(text)
    if res["status"] == "verified":
        return 0
    if res["status"] == "verified-si":
        return 2
    if res["status"] == "needs-review":
        return 3
    if res["status"] == "verified-review":
        return 4
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
