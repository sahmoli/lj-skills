"""Optional literal corroboration against an actual companion PDF. Never infer meaning."""
from __future__ import annotations

from pathlib import Path

from .store import sha256_file


def companion(md: Path, declared="") -> Path | None:
    """Resolve a sibling only, without following a link supplied by document text."""
    name = str(declared or md.with_suffix(".pdf").name).replace("\\", "/")
    if ":" in name or name.startswith("/") or ".." in name.split("/") or not name.lower().endswith(".pdf"):
        return None
    local = md.resolve().parent
    parts = Path(name).parts
    if not parts or (len(parts) > 1 and Path(*local.parts[-len(parts)+1:]) != Path(*parts[:-1])):
        return None  # a different declared directory cannot authorize a same-name sibling
    pdf = local / parts[-1]
    if pdf.stem.casefold() != md.stem.casefold():
        return None
    try:
        return pdf if pdf.is_file() and not pdf.is_symlink() and pdf.resolve().parent == local else None
    except (OSError, ValueError, RuntimeError):
        return None


def inspect_pages(pdf, pages):
    """Return file digest and alternative extraction orders per page. Keep them separate."""
    if pdf is None:
        return None, {}
    before = sha256_file(pdf)
    texts = {}
    try:
        import pymupdf
        with pymupdf.open(pdf) as doc:
            if doc.is_pdf and not doc.needs_pass:
                for n in pages:
                    if type(n) is int and 1 <= n <= len(doc):
                        page = doc[n - 1]
                        texts[n] = tuple(page.get_text("text", sort=order) for order in (False, True))
                    elif type(n) is int:
                        texts[n] = ()  # distinct from missing text layer or unreadable PDF
    except (ImportError, RuntimeError, ValueError, OSError):
        texts = {}
    if before != sha256_file(pdf):
        raise RuntimeError("409: PDF changed during inspection")
    return before, texts


def corroborated(versions, exact: str) -> bool:
    # Do not remove spaces, casefold, normalize units or mix text orders.
    from .anchors import locate
    for text in versions:
        try:
            locate(text.encode("utf-8"), source_id="pdf-page", exact=exact)
            return True
        except ValueError:
            continue
    return False


def page_observation(texts: dict, page: int, quote: str) -> str:
    if page not in texts:
        return "unavailable"
    versions = texts[page]
    if not versions:
        raise ValueError(f"page {page} outside physical PDF")
    if not any(text.strip() for text in versions):
        return "empty"
    return "matched" if corroborated(versions, quote) else "conflict"


def page_count(pdf_path: Path) -> int | None:
    try:
        import pymupdf  # type: ignore

        with pymupdf.open(pdf_path) as doc:
            return len(doc) if doc.is_pdf and not doc.needs_pass else None
    except Exception:
        pass
    try:
        import pypdf  # type: ignore

        return len(pypdf.PdfReader(str(pdf_path)).pages)
    except Exception:
        pass
    # A companion's page_count cannot repair an unreadable or replaced PDF.
    return None


def within(root, relative):
    """Resolve a local document reference, refusing absolute paths and symlink escapes."""
    from urllib.parse import unquote
    path = unquote(relative).replace("\\", "/")
    base = root.resolve()
    if not path or path.startswith("/") or ":" in path or "\0" in path or ".." in path.split("/"):
        raise ValueError("invalid relative document path")
    target = (base / path).resolve()
    if not target.is_relative_to(base):
        raise ValueError("document outside authorized directory")
    return target
