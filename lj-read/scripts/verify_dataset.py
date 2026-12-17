#!/usr/bin/env python3
"""Deterministic cell-level dataset provenance verifier (`lj-read` v5).

Pure Python 3.11+ stdlib core (optional PyMuPDF for direct binary PDF bbox grounding).
Design invariants:
  1. Three explicit outcomes: `verified`, `rejected`, `unverifiable`.
     ONLY `verified` records are emitted to the verified output file.
  2. Strict path confinement inside `--corpus-dir` (blocks `..` traversal and escaping symlinks).
  3. Stale-file SHA-256 check against `--manifest paper_manifest.json` or `provenance.file_sha256`.
  4. Rejects ambiguous duplicate matches on a page or sheet (requires unique row+column anchor).
  5. Separates verbatim `target_text` from normalized analytical values and deterministically
     audits safe normalizations (sign, thousands, % <-> fraction, declared SI unit prefixes).
  6. A `pdf_figure` box establishes location only, never numerical correctness (`unverifiable`).
  7. Writes byte-identical deterministic JSON/JSONL output plus side-by-side
     `<output>.verification_report.json` containing `output_sha256`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
SUITE_DIR = SCRIPT_DIR.parent.parent
for _p in (str(SHARED_DIR), str(SUITE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _lj.store import atomic_write, digest_or_missing  # noqa: E402
from tabular_parse import (  # noqa: E402
    SUPPORTED_TABULAR_EXTS,
    TabularParseError,
    lookup_cell,
    parse_tabular_bytes,
    sha256_bytes,
)

VERIFY_SCHEMA_VERSION = "lj-dataset-verify/v1.0"
VALID_SOURCE_TYPES = frozenset({
    "pdf_text",
    "pdf_table",
    "pdf_figure",
    "md_text",
    "xml_text",
    "supplement_table",
    "supplement_text",
})
PDF_ANCHOR_RE = re.compile(r"<!--\s*pdf-p(\d+)\s*-->")
_DASH_MAP = str.maketrans("−–—", "---")
_NUM_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?$")

# Exact decimal SI / ecological unit scale factors to canonical base units per dimension
UNIT_DIMENSIONS: dict[str, tuple[str, Decimal]] = {
    # mass -> grams
    "ug": ("mass", Decimal("1e-6")),
    "µg": ("mass", Decimal("1e-6")),
    "μg": ("mass", Decimal("1e-6")),
    "mg": ("mass", Decimal("1e-3")),
    "g": ("mass", Decimal("1")),
    "kg": ("mass", Decimal("1e3")),
    "t": ("mass", Decimal("1e6")),
    "tonne": ("mass", Decimal("1e6")),
    "tonnes": ("mass", Decimal("1e6")),
    # length -> meters
    "mm": ("length", Decimal("1e-3")),
    "cm": ("length", Decimal("1e-2")),
    "m": ("length", Decimal("1")),
    "km": ("length", Decimal("1e3")),
    # area -> m2
    "m2": ("area", Decimal("1")),
    "ha": ("area", Decimal("1e4")),
    "km2": ("area", Decimal("1e6")),
    "100km2": ("area", Decimal("1e8")),
    # density -> ind/m2
    "ind/m2": ("density", Decimal("1")),
    "ind/ha": ("density", Decimal("1e-4")),
    "ind/km2": ("density", Decimal("1e-6")),
    "ind/100km2": ("density", Decimal("1e-8")),
    "individuals/km2": ("density", Decimal("1e-6")),
    "individuals/100km2": ("density", Decimal("1e-8")),
    # concentration/ratio
    "pct": ("ratio", Decimal("0.01")),
    "%": ("ratio", Decimal("0.01")),
    "proportion": ("ratio", Decimal("1")),
    "fraction": ("ratio", Decimal("1")),
}


def _norm_ws_and_dash(text: str) -> str:
    return " ".join(str(text).translate(_DASH_MAP).split())


def _parse_decimal(text: Any) -> Decimal | None:
    if isinstance(text, bool) or text is None:
        return None
    s = _norm_ws_and_dash(str(text)).strip()
    s = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", s)
    s = re.sub(r"^([+-])\s+(?=\d|\.)", r"\1", s)
    if not _NUM_RE.fullmatch(s):
        return None
    try:
        d = Decimal(s)
        return d if d.is_finite() else None
    except InvalidOperation:
        return None


def _decimals_exact_or_rel(a: Decimal, b: Decimal, rel_tol: Decimal = Decimal("1e-9")) -> bool:
    """Compare decimals without treating tiny nonzero values as zero."""
    if a == b:
        return True
    if a == 0 or b == 0:
        return False
    return abs(a - b) <= rel_tol * max(abs(a), abs(b))


def _norm_unit(u: str | None) -> str:
    if not u:
        return ""
    s = str(u).strip().lower().replace("²", "2").replace(" ", "")
    return s


def audit_normalization(
    verbatim_text: str,
    top_value: Any,
    *,
    source_unit: str | None = None,
    target_unit: str | None = None,
) -> tuple[str, str]:
    """Deterministically check whether `top_value` matches `verbatim_text`.

    Validates declared units FIRST so e.g. `1 kg -> 1 g` is NEVER falsely accepted.
    Uses exact decimal equality for zero so small nonzero values never match 0.
    Returns `(status, detail)` where status is `"exact"`, `"derived_verified"`, or `"unverified"`.
    """
    if top_value is None:
        return "exact", "null_value"
    v_str = _norm_ws_and_dash(verbatim_text).strip()
    t_str = _norm_ws_and_dash(str(top_value)).strip()
    su = _norm_unit(source_unit)
    tu = _norm_unit(target_unit)
    has_unit_change = bool(su and tu and su != tu)

    if not has_unit_change and (v_str == t_str or v_str.casefold() == t_str.casefold()):
        return "exact", "string_match"

    # Parse numeric values (including trailing '%' on verbatim or top_value)
    v_is_pct = v_str.endswith("%")
    t_is_pct = t_str.endswith("%")
    v_num = _parse_decimal(v_str[:-1] if v_is_pct else v_str)
    t_num = _parse_decimal(t_str[:-1] if t_is_pct else t_str)

    if v_num is not None and t_num is not None:
        # 1. If explicit different units are declared, MUST satisfy exact dimensional conversion!
        if has_unit_change:
            if su in UNIT_DIMENSIONS and tu in UNIT_DIMENSIONS:
                dim_s, fac_s = UNIT_DIMENSIONS[su]
                dim_t, fac_t = UNIT_DIMENSIONS[tu]
                if dim_s == dim_t:
                    expected_t = (v_num * fac_s) / fac_t
                    if _decimals_exact_or_rel(expected_t, t_num):
                        return "derived_verified", f"unit_conversion:{su}->{tu}"
            return "unverified", f"unit_mismatch_or_unsupported:{v_str!r}({su})->{t_str!r}({tu})"

        # 2. Same or unspecified units: exact canonical numeric match
        if not v_is_pct and not t_is_pct and _decimals_exact_or_rel(v_num, t_num):
            return "exact" if v_str == t_str else "derived_verified", "numeric_canonical"
        if v_is_pct and t_is_pct and _decimals_exact_or_rel(v_num, t_num):
            return "derived_verified", "percent_canonical"

        # 3. Explicit percent <-> fraction conversion ("5%" <-> 0.05, "−5%" <-> -0.05)
        if v_is_pct and not t_is_pct:
            if _decimals_exact_or_rel(v_num / Decimal("100"), t_num) and tu in ("", "proportion", "fraction"):
                return "derived_verified", "percent_to_fraction"
            if _decimals_exact_or_rel(v_num, t_num) and tu in ("%", "pct"):
                return "derived_verified", "percent_strip_symbol"
        if not v_is_pct and t_is_pct:
            if _decimals_exact_or_rel(v_num * Decimal("100"), t_num) and su in ("", "proportion", "fraction"):
                return "derived_verified", "fraction_to_percent"

    return "unverified", f"cannot_derive:{v_str!r}->{t_str!r}"


def _confine_path(raw_path: str, corpus_dir: Path) -> Path:
    """Resolve `raw_path` strictly inside `corpus_dir`, rejecting `..` traversal and escaping symlinks."""
    if not raw_path or not isinstance(raw_path, str):
        raise ValueError("empty file_path")
    root = corpus_dir.resolve()
    p = Path(raw_path)
    if ".." in p.parts:
        raise ValueError(f"path_traversal_rejected:{raw_path}")
    cand = p if p.is_absolute() else (root / p)
    # Check every path component for symlinks escaping root
    if cand.is_symlink():
        target = cand.resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"symlink_escape_rejected:{raw_path}") from exc
    resolved = cand.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"path_outside_corpus_rejected:{raw_path}") from exc
    if not resolved.is_file():
        raise FileNotFoundError(f"file_not_found:{raw_path}")
    return resolved


def _read_confined_snapshot(raw_path: str, corpus_dir: Path) -> tuple[Path, bytes, str]:
    """Confine `raw_path` inside `corpus_dir` and read a single verified non-symlink snapshot."""
    resolved = _confine_path(raw_path, corpus_dir)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(resolved), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"not_a_regular_file:{raw_path}")
        if resolved.is_symlink():
            raise ValueError(f"symlink_replaced_rejected:{raw_path}")
        with os.fdopen(fd, "rb") as fh:
            fd = -1
            data = fh.read()
    finally:
        if fd >= 0:
            os.close(fd)
    return resolved, data, sha256_bytes(data)


_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")


def _boundary_find_all(needle: str, haystack: str) -> list[tuple[int, int]]:
    """Find all boundary-safe, sign-preserving, comma-grouped-number-safe matches of `needle` in `haystack`."""
    n = _norm_ws_and_dash(needle).strip()
    h = _norm_ws_and_dash(haystack)
    if not n:
        return []
    # Never let "24" match "124", "-24", "24.5", or "234" inside "1,234" or "234,000"!
    left = r"(?<![A-Za-z0-9.+-])(?<!\d,)" if n[0].isdigit() else r"(?<![A-Za-z0-9.])"
    right = r"(?!,\d)(?![A-Za-z0-9]|\.\d)" if n[-1].isdigit() else r"(?![A-Za-z0-9])"
    pat = re.compile(left + re.escape(n) + right, re.IGNORECASE)
    return [(m.start(), m.end()) for m in pat.finditer(h)]


def _split_anchored_pages(md_text: str) -> dict[int, str]:
    matches = list(PDF_ANCHOR_RE.finditer(md_text))
    if not matches:
        return {}
    pages: dict[int, str] = {}
    for i, m in enumerate(matches):
        pno = int(m.group(1))
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(md_text)
        pages[pno] = md_text[start:end]
    return pages


def _load_pymupdf():
    try:
        import fitz  # type: ignore
        return fitz
    except Exception:
        return None


def _verify_text_scope(
    scope_text: str,
    target_text: str,
    *,
    row_anchor: str | None = None,
    col_anchor: str | None = None,
) -> tuple[str, str]:
    """Verify `target_text` uniquely in `scope_text`, enforcing table-local column alignment whenever `col_anchor` is given."""
    hits = _boundary_find_all(target_text, scope_text)
    if not hits:
        return "rejected", "target_text_not_found"
    if len(hits) == 1 and not row_anchor and not col_anchor:
        return "verified", "unique_match"

    if not row_anchor:
        return "rejected", f"ambiguous_multiple_matches:{len(hits)}_occurrences_without_row_anchor"

    lines = scope_text.splitlines()
    matching_idxs = [idx for idx, ln in enumerate(lines) if _boundary_find_all(row_anchor, ln)]
    if not matching_idxs:
        return "rejected", f"row_anchor_not_found:{row_anchor!r}"
    if len(matching_idxs) > 1:
        return "rejected", f"ambiguous_row_anchor:{len(matching_idxs)}_lines"

    row_idx = matching_idxs[0]
    row_line = lines[row_idx]
    row_hits = _boundary_find_all(target_text, row_line)
    if not row_hits:
        return "rejected", "target_text_not_in_anchored_row"

    # Whenever col_anchor is specified on a Markdown pipe table, enforce exact table-local header alignment
    # strictly using the header row directly above the `| --- |` separator line (never preceding data rows!)
    if col_anchor:
        if "|" in row_line:
            tbl_start = row_idx
            while tbl_start > 0 and "|" in lines[tbl_start - 1]:
                tbl_start -= 1
            table_block = lines[tbl_start:row_idx]
            sep_pos = [i for i, ln in enumerate(table_block) if _MD_TABLE_SEP_RE.match(ln)]
            if not sep_pos or sep_pos[0] == 0:
                return "rejected", f"missing_markdown_table_header_separator:{col_anchor!r}"
            hdr_line = table_block[sep_pos[0] - 1]
            hdr_cells = [c.strip() for c in hdr_line.strip().strip("|").split("|")]
            row_cells = [c.strip() for c in row_line.strip().strip("|").split("|")]
            col_idxs = [i for i, hc in enumerate(hdr_cells) if _boundary_find_all(col_anchor, hc)]
            if len(col_idxs) != 1 or col_idxs[0] >= len(row_cells):
                return "rejected", f"table_local_col_index_invalid:{col_anchor!r}"
            cell_txt = row_cells[col_idxs[0]]
            cell_hits = _boundary_find_all(target_text, cell_txt)
            if len(cell_hits) == 1:
                return "verified", "unique_markdown_table_cell"
            return "rejected", "target_text_not_in_anchored_column"
        elif not _boundary_find_all(col_anchor, scope_text):
            return "rejected", f"col_anchor_not_found:{col_anchor!r}"

    if len(row_hits) > 1:
        return "rejected", f"ambiguous_multiple_matches_in_row:{len(row_hits)}"
    return "verified", "unique_anchored_row_match"


def _cell_matches_verbatim(cell: dict[str, Any], target_text: str) -> bool:
    """Compare target_text against BOTH raw stored value and formatted display value."""
    t_norm = _norm_ws_and_dash(target_text).strip()
    for candidate in (cell.get("display", ""), cell.get("raw", "")):
        c_norm = _norm_ws_and_dash(str(candidate)).strip()
        if not c_norm:
            continue
        if c_norm == t_norm or c_norm.casefold() == t_norm.casefold():
            return True
        # Exact numeric equivalence on raw or display (e.g., "−5%" vs "-5%" or "0.05" vs "0.050")
        t_pct = t_norm.endswith("%")
        c_pct = c_norm.endswith("%")
        t_dec = _parse_decimal(t_norm[:-1] if t_pct else t_norm)
        c_dec = _parse_decimal(c_norm[:-1] if c_pct else c_norm)
        if t_dec is not None and c_dec is not None:
            if t_pct == c_pct and _decimals_exact_or_rel(t_dec, c_dec):
                return True
    return False


def _verify_single_field(
    col_name: str,
    top_val: Any,
    f_prov: dict[str, Any],
    rec_prov: dict[str, Any],
    *,
    corpus_dir: Path,
    manifest_hashes: dict[str, str],
    manifest_figures: dict[str, list[dict[str, Any]]],
    bytes_cache: dict[Path, tuple[bytes, str]],
    tabular_cache: dict[Path, list[dict[str, Any]]],
    text_cache: dict[Path, str],
    allow_unverified_norm: bool,
) -> tuple[str, dict[str, Any], list[dict[str, Any]], list[str]]:
    """Verify one field entry against a single securely-opened hashed snapshot (zero TOCTOU)."""
    failures: list[dict[str, Any]] = []
    warnings: list[str] = []

    cross_file = bool(f_prov.get("file_path")) and (f_prov.get("file_path") != rec_prov.get("file_path"))
    raw_file = f_prov.get("file_path") if cross_file else (f_prov.get("file_path") or rec_prov.get("file_path"))
    source_type = f_prov.get("source_type") if cross_file else (f_prov.get("source_type") or rec_prov.get("source_type"))
    page_number = f_prov.get("page_number") if cross_file else (f_prov.get("page_number") if f_prov.get("page_number") is not None else rec_prov.get("page_number"))
    table_loc = f_prov.get("table_locator") if cross_file else (f_prov.get("table_locator") or rec_prov.get("table_locator"))
    row_anchor = f_prov.get("row_anchor") if cross_file else (f_prov.get("row_anchor") or rec_prov.get("row_anchor"))
    col_anchor = f_prov.get("col_anchor") or f_prov.get("column_header")
    expected_sha = f_prov.get("file_sha256") if cross_file else (f_prov.get("file_sha256") or rec_prov.get("file_sha256"))
    target_text = f_prov.get("target_text")

    if source_type not in VALID_SOURCE_TYPES:
        failures.append({"field": col_name, "code": "invalid_source_type", "reason": f"invalid source_type: {source_type!r}"})
        return "rejected", f_prov, failures, warnings

    try:
        resolved = _confine_path(str(raw_file or ""), corpus_dir)
        if resolved not in bytes_cache:
            _, snap, digest = _read_confined_snapshot(str(raw_file or ""), corpus_dir)
            bytes_cache[resolved] = (snap, digest)
    except (ValueError, FileNotFoundError, OSError) as exc:
        failures.append({"field": col_name, "code": "invalid_file_path", "reason": str(exc)})
        return "rejected", f_prov, failures, warnings

    rel_key = resolved.relative_to(corpus_dir.resolve()).as_posix()
    raw_bytes, actual_sha = bytes_cache[resolved]

    if expected_sha and expected_sha != actual_sha:
        failures.append({"field": col_name, "code": "stale_file_hash_mismatch", "reason": f"{rel_key} sha256 changed"})
        return "rejected", f_prov, failures, warnings
    if rel_key in manifest_hashes and manifest_hashes[rel_key] != actual_sha:
        failures.append({"field": col_name, "code": "stale_manifest_hash_mismatch", "reason": f"{rel_key} differs from paper_manifest.json"})
        return "rejected", f_prov, failures, warnings

    enriched = dict(f_prov)
    enriched["file_sha256"] = actual_sha

    # 1. PDF Figure claims: box establishes location ONLY, never numeric correctness!
    if source_type == "pdf_figure":
        img_id = f_prov.get("image_id") or rec_prov.get("image_id")
        figs = manifest_figures.get(rel_key, [])
        loc_ok = False
        for fg in figs:
            if (img_id and fg.get("image_id") == img_id) or (page_number is not None and fg.get("page_number") == page_number):
                loc_ok = True
                enriched["box"] = fg.get("box")
                enriched["rect_pts"] = fg.get("rect_pts")
                break
        enriched["location_verified"] = loc_ok
        failures.append({
            "field": col_name,
            "code": "figure_location_only_numeric_unverified",
            "reason": "Figure bounding box confirms location only; numeric values from plots are unverifiable automatically",
        })
        return "unverifiable", enriched, failures, warnings

    if not target_text or not isinstance(target_text, str) or not target_text.strip():
        failures.append({"field": col_name, "code": "missing_target_text", "reason": "verbatim target_text is required"})
        return "rejected", enriched, failures, warnings

    # 2. Tabular supplement grounding (.xlsx, .csv, .tsv, .tab, .docx tables) from hashed snapshot
    if source_type == "supplement_table":
        if not isinstance(table_loc, dict):
            failures.append({"field": col_name, "code": "missing_table_locator", "reason": "supplement_table requires table_locator"})
            return "rejected", enriched, failures, warnings
        sheet_name = table_loc.get("sheet_name") or table_loc.get("table_id")
        row_index = table_loc.get("row_index")
        if not sheet_name or not isinstance(row_index, int) or row_index < 1:
            failures.append({"field": col_name, "code": "invalid_table_locator", "reason": "table_locator requires sheet_name and row_index >= 1"})
            return "rejected", enriched, failures, warnings

        if resolved.suffix.lower() not in SUPPORTED_TABULAR_EXTS:
            failures.append({"field": col_name, "code": "unsupported_tabular_format", "reason": f"unsupported extension {resolved.suffix}"})
            return "unverifiable", enriched, failures, warnings

        try:
            if resolved not in tabular_cache:
                tabular_cache[resolved] = parse_tabular_bytes(raw_bytes, resolved.name)
            parsed_docs = tabular_cache[resolved]
            if not parsed_docs:
                raise TabularParseError("no sheets/tables parsed")
            cell = lookup_cell(
                parsed_docs[0],
                sheet_name=str(sheet_name),
                row_index=row_index,
                col_index=f_prov.get("col_index"),
                column_header=col_anchor,
                cell_coord=f_prov.get("cell_coord"),
            )
        except TabularParseError as exc:
            failures.append({"field": col_name, "code": "tabular_lookup_failed", "reason": str(exc)})
            return "rejected", enriched, failures, warnings

        if row_anchor:
            row_joined = " | ".join(
                f"{c.get('display', '')} {c.get('raw', '')}"
                for c in (cell.get("row_cells") or {}).values()
            )
            if not _boundary_find_all(str(row_anchor), row_joined):
                failures.append({"field": col_name, "code": "row_anchor_mismatch", "reason": f"row_anchor {row_anchor!r} not in row {row_index}"})
                return "rejected", enriched, failures, warnings

        if not _cell_matches_verbatim(cell, target_text):
            failures.append({
                "field": col_name,
                "code": "cell_value_mismatch",
                "reason": f"cell {cell['coord']} has raw={cell['raw']!r}/display={cell['display']!r}, expected {target_text!r}",
            })
            return "rejected", enriched, failures, warnings

        enriched["cell_coord"] = cell["coord"]
        enriched["col_index"] = cell["col_index"]
        enriched["column_header"] = cell["header"]
        if cell.get("has_formula"):
            enriched["has_formula"] = True
            warnings.append(f"{col_name}@{cell['coord']}:formula_cell_cached_value")
        if cell.get("merged_from"):
            enriched["merged_from"] = cell["merged_from"]
            warnings.append(f"{col_name}@{cell['coord']}:merged_from_{cell['merged_from']}")
        if cell.get("row_hidden") or cell.get("sheet_hidden"):
            warnings.append(f"{col_name}@{cell['coord']}:hidden_row_or_sheet")

    # 3. Text / Markdown / XML grounding from hashed snapshot
    elif source_type in ("md_text", "xml_text", "supplement_text") or (source_type in ("pdf_text", "pdf_table") and resolved.suffix.lower() != ".pdf"):
        if resolved not in text_cache:
            text_cache[resolved] = raw_bytes.decode("utf-8", errors="replace")
        full_text = text_cache[resolved]
        scope_text = full_text
        if page_number is not None:
            if not isinstance(page_number, int) or page_number < 1:
                failures.append({"field": col_name, "code": "invalid_page_number", "reason": f"invalid page_number: {page_number!r}"})
                return "rejected", enriched, failures, warnings
            pages = _split_anchored_pages(full_text)
            if not pages:
                failures.append({"field": col_name, "code": "unanchored_markdown_missing_page_anchors", "reason": f"page_number={page_number} requested but file has no <!-- pdf-pNNNN --> anchors"})
                return "rejected", enriched, failures, warnings
            if page_number not in pages:
                failures.append({"field": col_name, "code": "page_not_found", "reason": f"page {page_number} not in anchored markdown"})
                return "rejected", enriched, failures, warnings
            scope_text = pages[page_number]

        st, reason = _verify_text_scope(scope_text, target_text, row_anchor=row_anchor, col_anchor=col_anchor)
        if st != "verified":
            failures.append({"field": col_name, "code": reason.split(":")[0], "reason": reason})
            return "rejected", enriched, failures, warnings

    # 4. Direct binary PDF grounding from hashed snapshot (optional PyMuPDF; fail-closed `unverifiable` when absent)
    elif source_type in ("pdf_text", "pdf_table") and resolved.suffix.lower() == ".pdf":
        if not isinstance(page_number, int) or page_number < 1:
            failures.append({"field": col_name, "code": "invalid_page_number", "reason": "PDF claim requires page_number >= 1"})
            return "rejected", enriched, failures, warnings
        fitz = _load_pymupdf()
        if fitz is None:
            failures.append({"field": col_name, "code": "pymupdf_unavailable", "reason": "PyMuPDF not installed; cannot ground binary PDF directly"})
            return "unverifiable", enriched, failures, warnings
        try:
            doc = fitz.open(stream=raw_bytes, filetype="pdf")
            if page_number > len(doc):
                doc.close()
                failures.append({"field": col_name, "code": "page_out_of_range", "reason": f"page {page_number} > {len(doc)}"})
                return "rejected", enriched, failures, warnings
            page = doc[page_number - 1]
            page_text = page.get_text("text")
            st, reason = _verify_text_scope(page_text, target_text, row_anchor=row_anchor, col_anchor=col_anchor)
            if st != "verified":
                doc.close()
                failures.append({"field": col_name, "code": reason.split(":")[0], "reason": reason})
                return "rejected", enriched, failures, warnings
            rects = page.search_for(target_text)
            pw = float(page.rect.width or 612.0)
            ph = float(page.rect.height or 792.0)
            if len(rects) == 1:
                r = rects[0]
                enriched["box"] = {
                    "x": round(max(0.0, min(1.0, r.x0 / pw)), 4),
                    "y": round(max(0.0, min(1.0, r.y0 / ph)), 4),
                    "width": round(max(0.0, min(1.0, (r.x1 - r.x0) / pw)), 4),
                    "height": round(max(0.0, min(1.0, (r.y1 - r.y0) / ph)), 4),
                }
                enriched["rect_pts"] = [round(r.x0, 2), round(ph - r.y1, 2), round(r.x1, 2), round(ph - r.y0, 2)]
            doc.close()
        except Exception as exc:
            failures.append({"field": col_name, "code": "pdf_parse_error", "reason": str(exc)})
            return "rejected", enriched, failures, warnings

    # 5. Deterministic Normalization Audit (verbatim target_text vs top-level normalized value)
    norm_status, norm_detail = audit_normalization(
        target_text,
        top_val,
        source_unit=f_prov.get("source_unit"),
        target_unit=f_prov.get("target_unit"),
    )
    enriched["normalization"] = norm_status
    enriched["normalization_detail"] = norm_detail
    if norm_status == "unverified" and not allow_unverified_norm:
        failures.append({
            "field": col_name,
            "code": "unverified_normalization",
            "reason": norm_detail,
        })
        return "rejected", enriched, failures, warnings

    return "verified", enriched, failures, warnings


def verify_records(
    records: list[dict[str, Any]],
    *,
    corpus_dir: Path,
    manifest_path: Path | None = None,
    allow_unverified_norm: bool = False,
    exempt_fields: frozenset[str] = frozenset({"provenance"}),
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Verify a list of dataset records against local source files under `corpus_dir`."""
    manifest_hashes: dict[str, str] = {}
    manifest_figures: dict[str, list[dict[str, Any]]] = {}
    if manifest_path is not None:
        if not manifest_path.is_file():
            raise FileNotFoundError(f"Explicit --manifest not found: {manifest_path}")
        mdata = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        manifest_hashes = dict(mdata.get("files_sha256") or {})
        for pdf_entry in mdata.get("pdfs") or []:
            rel = pdf_entry.get("file")
            if rel:
                manifest_figures[rel] = pdf_entry.get("figures") or []

    bytes_cache: dict[Path, tuple[bytes, str]] = {}
    tabular_cache: dict[Path, list[dict[str, Any]]] = {}
    text_cache: dict[Path, str] = {}

    verified_out: list[dict[str, Any]] = []
    rejected_count = 0
    unverifiable_count = 0
    ungrounded_field_counts: dict[str, int] = {}
    failure_log: list[dict[str, Any]] = []
    warning_log: list[dict[str, Any]] = []

    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            rejected_count += 1
            failure_log.append({"record_index": idx, "status": "rejected", "failures": [{"field": "_record", "code": "not_an_object", "reason": "record must be a JSON object"}]})
            continue
        prov = rec.get("provenance")
        if not isinstance(prov, dict):
            rejected_count += 1
            failure_log.append({"record_index": idx, "status": "rejected", "failures": [{"field": "provenance", "code": "missing_provenance", "reason": "record lacks mandatory provenance object"}]})
            continue
        fields_map = prov.get("fields")
        if not isinstance(fields_map, dict) or not fields_map:
            rejected_count += 1
            failure_log.append({"record_index": idx, "status": "rejected", "failures": [{"field": "provenance.fields", "code": "missing_field_provenance", "reason": "provenance.fields must map extracted columns to verbatim sources"}]})
            continue

        rec_status = "verified"
        rec_failures: list[dict[str, Any]] = []
        rec_warnings: list[str] = []
        new_fields: dict[str, Any] = {}

        # Check for ungrounded non-null top-level data fields omitted from provenance.fields (including explicit False booleans!)
        for top_k, top_v in sorted(rec.items()):
            if top_k in exempt_fields or top_k == "provenance":
                continue
            if top_v is None or top_v == "":
                continue
            if top_k not in fields_map:
                rec_status = "rejected"
                rec_failures.append({
                    "field": top_k,
                    "code": "ungrounded_top_level_field",
                    "reason": f"non-empty top-level field {top_k!r} missing from provenance.fields",
                })
                ungrounded_field_counts[top_k] = ungrounded_field_counts.get(top_k, 0) + 1

        # Verify every declared field in provenance.fields
        for col_name, f_prov in sorted(fields_map.items()):
            if not isinstance(f_prov, dict):
                rec_status = "rejected"
                rec_failures.append({"field": col_name, "code": "invalid_field_prov", "reason": "field provenance must be an object"})
                ungrounded_field_counts[col_name] = ungrounded_field_counts.get(col_name, 0) + 1
                continue
            top_val = rec.get(col_name)
            st, enr_f, fls, wrns = _verify_single_field(
                col_name,
                top_val,
                f_prov,
                prov,
                corpus_dir=corpus_dir,
                manifest_hashes=manifest_hashes,
                manifest_figures=manifest_figures,
                bytes_cache=bytes_cache,
                tabular_cache=tabular_cache,
                text_cache=text_cache,
                allow_unverified_norm=allow_unverified_norm,
            )
            new_fields[col_name] = enr_f
            rec_warnings.extend(wrns)
            if st == "rejected":
                rec_status = "rejected"
                rec_failures.extend(fls)
                ungrounded_field_counts[col_name] = ungrounded_field_counts.get(col_name, 0) + 1
            elif st == "unverifiable":
                if rec_status != "rejected":
                    rec_status = "unverifiable"
                rec_failures.extend(fls)
                ungrounded_field_counts[col_name] = ungrounded_field_counts.get(col_name, 0) + 1

        if rec_status == "verified":
            clean_rec = dict(rec)
            new_prov = dict(prov)
            new_prov["fields"] = new_fields
            new_prov["verification_status"] = "verified"
            clean_rec["provenance"] = new_prov
            verified_out.append(clean_rec)
            if rec_warnings:
                warning_log.append({"record_index": idx, "warnings": rec_warnings})
        elif rec_status == "unverifiable":
            unverifiable_count += 1
            failure_log.append({"record_index": idx, "status": "unverifiable", "failures": rec_failures})
        else:
            rejected_count += 1
            failure_log.append({"record_index": idx, "status": "rejected", "failures": rec_failures})

    report = {
        "schema_version": VERIFY_SCHEMA_VERSION,
        "total_input_records": len(records),
        "verified_records": len(verified_out),
        "rejected_records": rejected_count,
        "unverifiable_records": unverifiable_count,
        "ungrounded_field_counts": dict(sorted(ungrounded_field_counts.items())),
        "failures": failure_log,
        "warnings": warning_log,
    }
    return verified_out, report


def _load_input_records(path: Path) -> tuple[str, dict[str, Any] | None, list[dict[str, Any]]]:
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".jsonl":
        recs = [json.loads(ln) for ln in raw.splitlines() if ln.strip()]
        return "jsonl", None, recs
    data = json.loads(raw)
    if isinstance(data, list):
        return "list", None, data
    if isinstance(data, dict) and isinstance(data.get("answer"), list):
        return "wrapper", data, data["answer"]
    raise ValueError("Input must be a JSON list, JSONL, or {'status': ..., 'answer': [...]} object")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic cell-level dataset provenance verifier (`lj-read` v5).")
    ap.add_argument("--input", required=True, type=Path, help="Input raw curated JSON or JSONL file")
    ap.add_argument("--output", required=True, type=Path, help="Output path for verified records only")
    ap.add_argument("--corpus-dir", required=True, type=Path, help="Root directory confining all referenced source files")
    ap.add_argument("--manifest", type=Path, default=None, help="Optional paper_manifest.json for stale-file SHA-256 & figure checks")
    ap.add_argument("--allow-unverified-normalization", action="store_true", help="Do not reject unverified unit/value normalizations (still tagged unverified)")
    ap.add_argument("--exempt-fields", default="", help="Comma-separated metadata field names exempt from provenance.fields requirement")
    ap.add_argument("--fail-on-rejected", action="store_true", help="Exit 1 if any record is rejected or unverifiable")
    args = ap.parse_args(argv)

    kind, wrapper, recs = _load_input_records(args.input)
    exempt = frozenset({"provenance"} | {s.strip() for s in args.exempt_fields.split(",") if s.strip()})
    verified, report = verify_records(
        recs,
        corpus_dir=args.corpus_dir,
        manifest_path=args.manifest,
        allow_unverified_norm=args.allow_unverified_normalization,
        exempt_fields=exempt,
    )

    if kind == "jsonl":
        out_text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n" for r in verified)
    elif kind == "wrapper" and wrapper is not None:
        out_obj = dict(wrapper)
        out_obj["answer"] = verified
        out_text = json.dumps(out_obj, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    else:
        out_text = json.dumps(verified, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"

    out_bytes = out_text.encode("utf-8")
    out_sha = hashlib.sha256(out_bytes).hexdigest()
    report["output_path"] = args.output.name
    report["output_sha256"] = out_sha

    args.output.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(args.output, out_bytes, digest_or_missing(args.output))

    rep_path = Path(str(args.output) + ".verification_report.json")
    rep_text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    atomic_write(rep_path, rep_text.encode("utf-8"), digest_or_missing(rep_path))

    print(json.dumps({
        "verified_records": report["verified_records"],
        "rejected_records": report["rejected_records"],
        "unverifiable_records": report["unverifiable_records"],
        "output_sha256": out_sha,
        "report": str(rep_path),
    }, ensure_ascii=False))

    if args.fail_on_rejected and (report["rejected_records"] > 0 or report["unverifiable_records"] > 0):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
