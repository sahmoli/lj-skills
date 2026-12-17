"""Optional literal corroboration against an actual companion PDF. Never infer meaning."""
from __future__ import annotations

import re
from pathlib import Path

from .store import sha256_file


def companion(md: Path, declared="", vault_root: Path | None = None) -> Path | None:
    """Resolve portable sibling companions or sources in the declared vault's corpus."""
    name = str(declared or md.with_suffix(".pdf").name).replace("\\", "/")
    parts = name.split("/")
    if (not name.lower().endswith(".pdf") or re.search(r'[:*?"<>|#%\x00-\x1f]', name)
            or any(not part or part.startswith(".") or part.endswith((" ", ".")) or Path(part).is_reserved()
                   for part in parts)):
        return None
    try:
        local = md.resolve(strict=True).parent
        if len(parts) >= 3 and parts[:2] in (["10_raw", "papers"], ["10_raw", "books"]):
            root = vault_root.resolve(strict=True) if vault_root else next(
                (directory for directory in (local, *local.parents)
                 if (directory / "10_raw").is_dir() and (directory / "30_work").is_dir()), None)
            if root is None and list(local.parts[-2:]) == parts[:2]:
                root = local.parent.parent
            if root is None or not local.is_relative_to(root):
                return None
            pdf = root.joinpath(*parts)
        else:
            if len(parts) > 1 and tuple(local.parts[-len(parts)+1:]) != tuple(parts[:-1]):
                return None
            pdf = local / parts[-1]
            if not declared and pdf.stem.casefold() != md.stem.casefold():
                return None
        return pdf if pdf.resolve(strict=True) == pdf and pdf.is_file() else None
    except (OSError, ValueError, RuntimeError):
        return None


def page_bytes(versions, page: int):
    """Use the normal selector with a physical page marker and one unmerged extraction order."""
    header = f"<!-- pdf-p{page:04d} -->\n"
    return [(header + version).encode("utf-8") for version in versions if version.strip()]


def page_anchor(versions, page: int, **selector):
    from .anchors import locate

    for raw in page_bytes(versions, page):
        try:
            return locate(raw, scope={"page": page}, **selector)
        except ValueError:
            continue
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
