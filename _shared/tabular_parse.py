#!/usr/bin/env python3
"""Pure-stdlib multi-format tabular & DOCX supplement parser (`lj-skills` v5).

Zero third-party dependencies (Python 3.11+ stdlib only). Handles:
  - `.xlsx` workbooks: sharedStrings + inlineStr, formula cells (`has_formula`),
    style-aware percentage & Excel serial date display strings, `<mergeCells>`
    propagation, hidden row/sheet flags, sparse 1-based row/col & Excel cell
    coordinates (`A1`..`ZZ999`).
  - `.csv` / `.tsv` / `.tab`: UTF-8 BOM + UTF-8 + cp1252 fallback, deterministic
    delimiter detection (no `csv.Sniffer`), RFC-4180 quoting, 1-based coordinates.
  - `.docx` documents: `<w:tbl>` tables with `w:gridSpan` / `w:vMerge`, nested
    tables, and tracked-deletion (`w:del`) exclusion.
  - `.zip` bundles: bounded depth-1 inspection of contained supported files.

Security guards:
  - Magic-byte & `[Content_Types].xml` validation (rejects HTML disguised as XLSX/DOCX).
  - Zip-bomb limits: entry cap, cumulative uncompressed ceiling, max ratio, depth <= 1.
  - Bounded XML element count to prevent entity/complexity DoS.
  - Legacy binary `.xls` is explicitly rejected as unsupported by pure stdlib.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import re
import xml.etree.ElementTree as ET
import xml.parsers.expat as expat
import zipfile
from pathlib import Path
from typing import Any

MAX_ZIP_ENTRIES = 200
MAX_ZIP_TOTAL_UNCOMPRESSED = 64 * 1024 * 1024  # 64 MiB cumulative ceiling
MAX_XML_BYTES = 48 * 1024 * 1024
MAX_XML_ELEMENTS = 1_500_000
MAX_XML_DEPTH = 64
MAX_EXPANDED_CELLS = 200_000
MAX_GRID_SPAN = 256
MAX_COL_INDEX = 1024
MAX_COMPRESSION_RATIO = 120.0
MAX_CSV_BYTES = 32 * 1024 * 1024

HTML_MARKERS = (b"<!doctype html", b"<html", b"<head", b"<body")
CELL_REF_RE = re.compile(r"^([A-Z]+)(\d+)$")
SUPPORTED_TABULAR_EXTS = frozenset({".xlsx", ".csv", ".tsv", ".tab", ".docx"})
UNSUPPORTED_BINARY_EXTS = frozenset({".xls"})

# Built-in Excel numFmtIds for dates/times and percentages (ECMA-376)
BUILTIN_PERCENT_IDS = frozenset({9, 10})
BUILTIN_DATE_IDS = frozenset({14, 15, 16, 17, 18, 19, 20, 21, 22, 45, 46, 47})


class TabularParseError(ValueError):
    """Raised when a file fails format, security, or structural validation."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def col_index_to_letters(col_idx: int) -> str:
    """Convert 1-based column index (1 -> 'A', 27 -> 'AA') to Excel letters."""
    if col_idx < 1:
        raise ValueError(f"col_idx must be >= 1, got {col_idx}")
    out: list[str] = []
    n = col_idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out.append(chr(ord("A") + rem))
    return "".join(reversed(out))


def letters_to_col_index(letters: str) -> int:
    """Convert Excel column letters ('A' -> 1, 'AA' -> 27) to 1-based index."""
    n = 0
    for ch in letters.upper():
        if not ("A" <= ch <= "Z"):
            raise ValueError(f"Invalid column letters: {letters!r}")
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n


def _is_html_head(raw: bytes) -> bool:
    head = raw[:1024].lstrip().lower()
    return any(marker in head for marker in HTML_MARKERS)


def _safe_xml_fromstring(raw_xml: bytes) -> ET.Element:
    """Streaming XML pre-check (rejects DTDs in any encoding including UTF-16, bounds elements & depth) before tree build."""
    if len(raw_xml) > MAX_XML_BYTES:
        raise TabularParseError(f"XML member exceeds byte limit ({len(raw_xml)} > {MAX_XML_BYTES})")
    # Streaming Expat guard BEFORE building ElementTree (handles UTF-8, UTF-16 LE/BE, BOMs natively)
    elem_count = 0
    depth = 0

    def _on_doctype(*_args: Any) -> None:
        raise TabularParseError("Disallowed DTD/ENTITY declaration in XML")

    def _on_entity(*_args: Any) -> None:
        raise TabularParseError("Disallowed ENTITY declaration in XML")

    def _on_start(_name: str, _attrs: Any) -> None:
        nonlocal elem_count, depth
        elem_count += 1
        depth += 1
        if elem_count > MAX_XML_ELEMENTS:
            raise TabularParseError(f"XML complexity exceeds element limit ({MAX_XML_ELEMENTS})")
        if depth > MAX_XML_DEPTH:
            raise TabularParseError(f"XML nesting depth exceeds limit ({MAX_XML_DEPTH})")

    def _on_end(_name: str) -> None:
        nonlocal depth
        depth = max(0, depth - 1)

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = _on_doctype
    parser.EntityDeclHandler = _on_entity
    parser.UnparsedEntityDeclHandler = _on_entity
    parser.StartElementHandler = _on_start
    parser.EndElementHandler = _on_end
    try:
        parser.Parse(raw_xml, True)
    except TabularParseError:
        raise
    except expat.ExpatError as exc:
        raise TabularParseError(f"Malformed XML: {exc}") from exc

    try:
        return ET.fromstring(raw_xml)
    except ET.ParseError as exc:
        raise TabularParseError(f"Malformed XML: {exc}") from exc


def _validate_zip_bounds(zf: zipfile.ZipFile, *, require_ooxml: bool = False) -> None:
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise TabularParseError(f"ZIP entry count exceeds limit ({len(infos)} > {MAX_ZIP_ENTRIES})")
    total_uncompressed = 0
    names = set()
    for info in infos:
        names.add(info.filename)
        if info.file_size < 0:
            raise TabularParseError(f"Negative ZIP file_size for {info.filename!r}")
        total_uncompressed += info.file_size
        if total_uncompressed > MAX_ZIP_TOTAL_UNCOMPRESSED:
            raise TabularParseError(
                f"Cumulative uncompressed size exceeds limit ({total_uncompressed} > {MAX_ZIP_TOTAL_UNCOMPRESSED})"
            )
        if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_COMPRESSION_RATIO:
            raise TabularParseError(
                f"ZIP compression ratio exceeds limit for {info.filename!r}"
            )
        if info.compress_size == 0 and info.file_size > 1024 * 1024:
            raise TabularParseError(f"Suspicious zero-compressed large member {info.filename!r}")
    if require_ooxml and "[Content_Types].xml" not in names:
        raise TabularParseError("Invalid OOXML archive: missing [Content_Types].xml")


def _read_zip_member_bounded(zf: zipfile.ZipFile, member: str, max_bytes: int = MAX_XML_BYTES) -> bytes:
    info = zf.getinfo(member)
    if info.file_size > max_bytes:
        raise TabularParseError(f"ZIP member {member!r} exceeds limit ({info.file_size} > {max_bytes})")
    out = bytearray()
    with zf.open(info, "r") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            out.extend(chunk)
            if len(out) > max_bytes:
                raise TabularParseError(f"ZIP member {member!r} stream exceeded limit ({max_bytes})")
    return bytes(out)


def validate_office_zip_bytes(raw: bytes, kind: str) -> tuple[bool, str]:
    """Validate that raw bytes are a real OOXML .xlsx/.docx or safe .zip (never HTML)."""
    if not raw:
        return False, "empty file"
    if _is_html_head(raw):
        return False, "HTML page disguised as binary/office file"
    if not raw.startswith(b"PK\x03\x04"):
        return False, "missing ZIP magic header"
    try:
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            _validate_zip_bounds(zf, require_ooxml=(kind in ("xlsx", "docx")))
            names = set(zf.namelist())
            if kind in ("xlsx", "docx"):
                ct_root = _safe_xml_fromstring(_read_zip_member_bounded(zf, "[Content_Types].xml"))
                if ct_root.tag.rsplit("}", 1)[-1] != "Types":
                    return False, "invalid [Content_Types].xml root element"
            if kind == "xlsx":
                if not any(n.startswith("xl/") for n in names):
                    return False, "OOXML archive missing xl/ directory"
                if "xl/workbook.xml" in names:
                    wb_root = _safe_xml_fromstring(_read_zip_member_bounded(zf, "xl/workbook.xml"))
                    if wb_root.tag.rsplit("}", 1)[-1] != "workbook":
                        return False, "invalid xl/workbook.xml root element"
            if kind == "docx":
                if "word/document.xml" not in names:
                    return False, "OOXML archive missing word/document.xml"
                doc_root = _safe_xml_fromstring(_read_zip_member_bounded(zf, "word/document.xml"))
                if doc_root.tag.rsplit("}", 1)[-1] != "document":
                    return False, "invalid word/document.xml root element"
    except (zipfile.BadZipFile, TabularParseError) as exc:
        return False, str(exc)
    return True, "ok"


def _excel_serial_to_iso(serial: float, *, date1904: bool = False) -> str | None:
    if serial < 0 or serial > 2958465:  # year ~9999
        return None
    try:
        if date1904:
            base = dt.datetime(1904, 1, 1)
            target = base + dt.timedelta(days=serial)
        else:
            # Excel 1900 leap-year bug: serial 60 is 1900-02-29; shift >=61 by -1
            adj = serial - 1 if serial >= 60 else serial
            base = dt.datetime(1899, 12, 31)
            target = base + dt.timedelta(days=adj)
        if abs(serial - round(serial)) < 1e-6:
            return target.date().isoformat()
        return target.isoformat(timespec="seconds")
    except (OverflowError, ValueError):
        return None


def _classify_format_code(code: str) -> str:
    if not code:
        return "general"
    # Strip quoted literals and color/locale brackets
    cleaned = re.sub(r'"[^"]*"', "", code)
    cleaned = re.sub(r"\[[^\]]*\]", "", cleaned)
    if "%" in cleaned:
        return "percent"
    lower = cleaned.lower()
    if any(tok in lower for tok in ("yy", "dd", "mm/dd", "dd/mm", "yyyy-mm", "hh:mm")):
        return "date"
    return "general"


def _parse_xlsx_styles(zf: zipfile.ZipFile) -> dict[int, str]:
    """Map cellXfs style index -> 'percent' | 'date' | 'general'."""
    if "xl/styles.xml" not in zf.namelist():
        return {}
    try:
        root = _safe_xml_fromstring(_read_zip_member_bounded(zf, "xl/styles.xml"))
    except TabularParseError:
        return {}
    custom_fmts: dict[int, str] = {}
    for nf in root.iter():
        if nf.tag.endswith("}numFmt") or nf.tag == "numFmt":
            try:
                fid = int(nf.attrib.get("numFmtId", "-1"))
            except ValueError:
                continue
            custom_fmts[fid] = nf.attrib.get("formatCode", "")
    xf_map: dict[int, str] = {}
    for cell_xfs in root.iter():
        if cell_xfs.tag.endswith("}cellXfs") or cell_xfs.tag == "cellXfs":
            idx = 0
            for child in list(cell_xfs):
                if not (child.tag.endswith("}xf") or child.tag == "xf"):
                    continue
                try:
                    fid = int(child.attrib.get("numFmtId", "0"))
                except ValueError:
                    fid = 0
                if fid in BUILTIN_PERCENT_IDS:
                    xf_map[idx] = "percent"
                elif fid in BUILTIN_DATE_IDS:
                    xf_map[idx] = "date"
                elif fid in custom_fmts:
                    xf_map[idx] = _classify_format_code(custom_fmts[fid])
                else:
                    xf_map[idx] = "general"
                idx += 1
            break
    return xf_map


def _format_percent_display(raw_val: str) -> str | None:
    try:
        f = float(raw_val) * 100.0
    except ValueError:
        return None
    if abs(f - round(f)) < 1e-9:
        return f"{int(round(f))}%"
    return f"{f:.6g}%"


def _parse_xlsx_bytes(raw: bytes, source_label: str, *, max_rows: int | None = None) -> dict[str, Any]:
    ok, reason = validate_office_zip_bytes(raw, "xlsx")
    if not ok:
        raise TabularParseError(f"{source_label}: {reason}")
    digest = sha256_bytes(raw)
    sheets_out: list[dict[str, Any]] = []

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        _validate_zip_bounds(zf, require_ooxml=True)
        names = set(zf.namelist())

        # Shared strings
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = _safe_xml_fromstring(_read_zip_member_bounded(zf, "xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [el.text or "" for el in si.iter() if el.tag.endswith("}t") or el.tag == "t"]
                    shared.append("".join(parts))

        # Styles + 1904 date system check
        xf_styles = _parse_xlsx_styles(zf)
        date1904 = False
        sheet_meta: list[tuple[str, str, bool]] = []  # (name, target_path, hidden)

        rel_map: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rel_root = _safe_xml_fromstring(_read_zip_member_bounded(zf, "xl/_rels/workbook.xml.rels"))
            for rel in rel_root.iter():
                if rel.tag.endswith("}Relationship") or rel.tag == "Relationship":
                    rid = rel.attrib.get("Id", "")
                    tgt = rel.attrib.get("Target", "").lstrip("/")
                    if rid and tgt:
                        rel_map[rid] = tgt if tgt.startswith("xl/") else f"xl/{tgt}"

        if "xl/workbook.xml" in names:
            wb_root = _safe_xml_fromstring(_read_zip_member_bounded(zf, "xl/workbook.xml"))
            for el in wb_root.iter():
                if el.tag.endswith("}workbookPr") or el.tag == "workbookPr":
                    if el.attrib.get("date1904") in ("1", "true", "TRUE"):
                        date1904 = True
                if el.tag.endswith("}sheet") or el.tag == "sheet":
                    sname = el.attrib.get("name", "Sheet")
                    hidden = el.attrib.get("state", "visible").lower() in ("hidden", "veryhidden")
                    rid = ""
                    for k, v in el.attrib.items():
                        if k.endswith("}id") or k == "r:id":
                            rid = v
                            break
                    tgt = rel_map.get(rid, "")
                    if tgt and tgt in names:
                        sheet_meta.append((sname, tgt, hidden))

        if not sheet_meta:
            for idx, m in enumerate(sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")), 1):
                sheet_meta.append((f"Sheet{idx}", m, False))

        for sname, spath, sheet_hidden in sheet_meta:
            ws_root = _safe_xml_fromstring(_read_zip_member_bounded(zf, spath))

            # Collect merged cell ranges first
            merged_ranges: list[tuple[int, int, int, int, str]] = []
            for mc in ws_root.iter():
                if mc.tag.endswith("}mergeCell") or mc.tag == "mergeCell":
                    ref = mc.attrib.get("ref", "")
                    if ":" in ref:
                        a, b = ref.split(":", 1)
                        ma, mb = CELL_REF_RE.match(a), CELL_REF_RE.match(b)
                        if ma and mb:
                            c1, r1 = letters_to_col_index(ma.group(1)), int(ma.group(2))
                            c2, r2 = letters_to_col_index(mb.group(1)), int(mb.group(2))
                            merged_ranges.append((r1, c1, r2, c2, a))

            # Parse rows preserving sparse coordinates
            raw_grid: dict[tuple[int, int], dict[str, Any]] = {}
            hidden_rows: set[int] = set()
            row_indices_seen: list[int] = []
            max_col_seen = 0

            for row_el in ws_root.iter():
                if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                    continue
                try:
                    r_idx = int(row_el.attrib.get("r", "0"))
                except ValueError:
                    r_idx = 0
                if r_idx <= 0:
                    r_idx = (row_indices_seen[-1] + 1) if row_indices_seen else 1
                row_indices_seen.append(r_idx)
                if row_el.attrib.get("hidden") in ("1", "true", "TRUE"):
                    hidden_rows.add(r_idx)

                next_col = 1
                for c_el in list(row_el):
                    if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                        continue
                    ref = c_el.attrib.get("r", "")
                    m = CELL_REF_RE.match(ref)
                    if m:
                        c_idx = letters_to_col_index(m.group(1))
                        r_cell = int(m.group(2))
                        coord = ref
                    else:
                        c_idx = next_col
                        r_cell = r_idx
                        coord = f"{col_index_to_letters(c_idx)}{r_cell}"
                    next_col = c_idx + 1
                    if c_idx > MAX_COL_INDEX:
                        raise TabularParseError(f"XLSX column index exceeds limit ({c_idx} > {MAX_COL_INDEX})")
                    max_col_seen = max(max_col_seen, c_idx)

                    ctype = c_el.attrib.get("t", "")
                    style_idx_str = c_el.attrib.get("s", "")
                    style_kind = "general"
                    if style_idx_str.isdigit():
                        style_kind = xf_styles.get(int(style_idx_str), "general")

                    formula_text = None
                    val_text = None
                    inline_parts: list[str] = []
                    for child in list(c_el):
                        if child.tag.endswith("}f") or child.tag == "f":
                            formula_text = "".join(child.itertext()).strip()
                        elif child.tag.endswith("}v") or child.tag == "v":
                            val_text = child.text if child.text is not None else ""
                        elif child.tag.endswith("}is") or child.tag == "is":
                            for t_el in child.iter():
                                if t_el.tag.endswith("}t") or t_el.tag == "t":
                                    inline_parts.append(t_el.text or "")

                    raw_str = ""
                    if ctype == "s":
                        if val_text is not None and val_text.isdigit():
                            si_i = int(val_text)
                            raw_str = shared[si_i] if 0 <= si_i < len(shared) else ""
                    elif ctype == "inlineStr":
                        raw_str = "".join(inline_parts)
                    elif ctype == "b":
                        raw_str = "TRUE" if val_text == "1" else "FALSE"
                    else:
                        raw_str = val_text if val_text is not None else ""

                    display_str = raw_str
                    if ctype not in ("s", "inlineStr", "str", "b", "e") and raw_str != "":
                        if style_kind == "percent":
                            pct = _format_percent_display(raw_str)
                            if pct is not None:
                                display_str = pct
                        elif style_kind == "date":
                            try:
                                iso = _excel_serial_to_iso(float(raw_str), date1904=date1904)
                                if iso is not None:
                                    display_str = iso
                            except ValueError:
                                pass

                    raw_grid[(r_cell, c_idx)] = {
                        "coord": coord,
                        "row_index": r_cell,
                        "col_index": c_idx,
                        "raw": raw_str,
                        "display": display_str,
                        "style": style_kind,
                        "has_formula": formula_text is not None,
                        "formula": formula_text,
                        "merged_from": None,
                        "hidden": (r_cell in hidden_rows) or sheet_hidden,
                    }

            # Propagate merged cell anchor values to covered cells (bounded to prevent range-expansion DoS)
            expanded_merged = 0
            for r1, c1, r2, c2, anchor_coord in merged_ranges:
                if r2 < r1 or c2 < c1:
                    continue
                if c2 > MAX_COL_INDEX:
                    raise TabularParseError(f"Merged cell column exceeds limit ({c2} > {MAX_COL_INDEX})")
                max_col_seen = max(max_col_seen, c2)
                span_cells = (r2 - r1 + 1) * (c2 - c1 + 1)
                if expanded_merged + span_cells > MAX_EXPANDED_CELLS:
                    raise TabularParseError(f"Merged cell range expansion exceeds limit ({MAX_EXPANDED_CELLS})")
                expanded_merged += span_cells
                anchor = raw_grid.get((r1, c1))
                if anchor is None:
                    continue
                for rr in range(r1, r2 + 1):
                    for cc in range(c1, c2 + 1):
                        if (rr, cc) == (r1, c1):
                            continue
                        existing = raw_grid.get((rr, cc))
                        if existing is None or (existing["raw"] == "" and existing["display"] == ""):
                            raw_grid[(rr, cc)] = {
                                "coord": f"{col_index_to_letters(cc)}{rr}",
                                "row_index": rr,
                                "col_index": cc,
                                "raw": anchor["raw"],
                                "display": anchor["display"],
                                "style": anchor["style"],
                                "has_formula": anchor["has_formula"],
                                "formula": anchor["formula"],
                                "merged_from": anchor_coord,
                                "hidden": (rr in hidden_rows) or sheet_hidden,
                            }

            all_rows_sorted = sorted({r for (r, _c) in raw_grid.keys()})
            headers: list[str] = []
            header_row_idx: int | None = None
            for r_idx in all_rows_sorted:
                row_vals = [
                    raw_grid[(r_idx, c)]["display"].strip()
                    for c in range(1, max_col_seen + 1)
                    if (r_idx, c) in raw_grid and raw_grid[(r_idx, c)]["display"].strip()
                ]
                if row_vals:
                    header_row_idx = r_idx
                    headers = [
                        (raw_grid[(r_idx, c)]["display"].strip() if (r_idx, c) in raw_grid else "")
                        for c in range(1, max_col_seen + 1)
                    ]
                    break

            rows_list: list[dict[str, Any]] = []
            for r_idx in all_rows_sorted:
                if max_rows is not None and len(rows_list) >= max_rows:
                    break
                cells_for_row: dict[int, dict[str, Any]] = {}
                for c in range(1, max_col_seen + 1):
                    if (r_idx, c) in raw_grid:
                        cells_for_row[c] = raw_grid[(r_idx, c)]
                if not any((v["raw"] or v["display"]) for v in cells_for_row.values()):
                    continue
                rows_list.append({
                    "row_index": r_idx,
                    "hidden": (r_idx in hidden_rows) or sheet_hidden,
                    "cells": cells_for_row,
                })

            sheets_out.append({
                "sheet_name": sname,
                "hidden": sheet_hidden,
                "header_row_index": header_row_idx,
                "headers": headers,
                "total_rows": len(all_rows_sorted),
                "max_col": max_col_seen,
                "merged_ranges": [f"{col_index_to_letters(c1)}{r1}:{col_index_to_letters(c2)}{r2}" for r1, c1, r2, c2, _ in merged_ranges],
                "rows": rows_list,
            })

    return {
        "format": "xlsx",
        "source": source_label,
        "sha256": digest,
        "sheets": sheets_out,
    }


def _detect_csv_delimiter(sample_lines: list[str], ext: str) -> str:
    if ext in (".tsv", ".tab"):
        return "\t"
    non_empty = [ln for ln in sample_lines if ln.strip()][:20]
    if not non_empty:
        return ","
    candidates = [",", "\t", ";"]
    best_delim = ","
    best_score = (-1, -1)
    for delim in candidates:
        counts = []
        for ln in non_empty:
            try:
                parsed = next(csv.reader([ln], delimiter=delim))
                counts.append(len(parsed))
            except csv.Error:
                counts.append(1)
        if not counts or max(counts) <= 1:
            continue
        consistent = sum(1 for c in counts if c == counts[0])
        score = (consistent, counts[0])
        if score > best_score:
            best_score = score
            best_delim = delim
    return best_delim


def _parse_csv_bytes(raw: bytes, source_label: str, ext: str, *, max_rows: int | None = None) -> dict[str, Any]:
    if len(raw) > MAX_CSV_BYTES:
        raise TabularParseError(f"{source_label}: CSV exceeds byte limit ({len(raw)} > {MAX_CSV_BYTES})")
    if _is_html_head(raw):
        raise TabularParseError(f"{source_label}: HTML page disguised as {ext}")
    digest = sha256_bytes(raw)
    encoding_used = "utf-8-sig"
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        encoding_used = "cp1252"
        text = raw.decode("cp1252", errors="replace")

    delim = _detect_csv_delimiter(text.splitlines(), ext.lower())
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim)

    rows_list: list[dict[str, Any]] = []
    headers: list[str] = []
    header_row_idx: int | None = None
    total_rows = 0
    max_col = 0

    for r_idx, raw_row in enumerate(reader, start=1):
        if not any(cell.strip() for cell in raw_row):
            continue
        total_rows += 1
        max_col = max(max_col, len(raw_row))
        if header_row_idx is None:
            header_row_idx = r_idx
            headers = [c.strip() for c in raw_row]
        if max_rows is None or len(rows_list) < max_rows:
            cells: dict[int, dict[str, Any]] = {}
            for c_idx, val in enumerate(raw_row, start=1):
                cells[c_idx] = {
                    "coord": f"{col_index_to_letters(c_idx)}{r_idx}",
                    "row_index": r_idx,
                    "col_index": c_idx,
                    "raw": val,
                    "display": val.strip(),
                    "style": "general",
                    "has_formula": False,
                    "formula": None,
                    "merged_from": None,
                    "hidden": False,
                }
            rows_list.append({"row_index": r_idx, "hidden": False, "cells": cells})

    return {
        "format": ext.lstrip(".").lower(),
        "source": source_label,
        "sha256": digest,
        "encoding": encoding_used,
        "delimiter": delim,
        "sheets": [{
            "sheet_name": Path(source_label).stem or "table_1",
            "hidden": False,
            "header_row_index": header_row_idx,
            "headers": headers,
            "total_rows": total_rows,
            "max_col": max_col,
            "merged_ranges": [],
            "rows": rows_list,
        }],
    }


def _docx_extract_text(elem: ET.Element) -> str:
    """Extract text from a WordprocessingML element, skipping tracked deletions (w:del)."""
    parts: list[str] = []

    def _walk(node: ET.Element) -> None:
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in ("del", "delText", "instrText"):
            return
        if tag == "t":
            if node.text:
                parts.append(node.text)
            return
        if tag == "tab":
            parts.append("\t")
            return
        if tag in ("br", "cr"):
            parts.append("\n")
            return
        for child in list(node):
            _walk(child)

    _walk(elem)
    return "".join(parts)


def _docx_cell_text_excluding_nested_tables(tc: ET.Element) -> str:
    """Extract direct paragraph text inside a <w:tc> without duplicating nested <w:tbl> text."""
    paras: list[str] = []
    for child in list(tc):
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            txt = _docx_extract_text(child).strip()
            if txt:
                paras.append(txt)
    return " ".join(paras)


def _parse_docx_table(tbl: ET.Element, table_name: str, *, max_rows: int | None = None) -> dict[str, Any]:
    """Parse one <w:tbl> handling w:gridSpan and w:vMerge cleanly."""
    grid: dict[tuple[int, int], dict[str, Any]] = {}
    vmerge_anchor: dict[int, tuple[int, str]] = {}  # col_idx -> (anchor_row, text)
    max_col = 0
    total_rows = 0

    direct_rows = [ch for ch in list(tbl) if ch.tag.rsplit("}", 1)[-1] == "tr"]
    total_expanded_cells = 0
    for r_idx, tr in enumerate(direct_rows, start=1):
        total_rows += 1
        c_idx = 1
        direct_cells = [ch for ch in list(tr) if ch.tag.rsplit("}", 1)[-1] == "tc"]
        for tc in direct_cells:
            grid_span = 1
            vmerge_state: str | None = None  # "restart" | "continue" | None
            for sub in list(tc):
                if sub.tag.rsplit("}", 1)[-1] == "tcPr":
                    for prop in list(sub):
                        ptag = prop.tag.rsplit("}", 1)[-1]
                        if ptag == "gridSpan":
                            for k, v in prop.attrib.items():
                                if k.endswith("}val") or k == "val":
                                    try:
                                        parsed_span = int(v)
                                    except ValueError:
                                        parsed_span = 1
                                    if parsed_span > MAX_GRID_SPAN:
                                        raise TabularParseError(f"DOCX w:gridSpan exceeds limit ({parsed_span} > {MAX_GRID_SPAN})")
                                    grid_span = max(1, parsed_span)
                        elif ptag == "vMerge":
                            val_attr = ""
                            for k, v in prop.attrib.items():
                                if k.endswith("}val") or k == "val":
                                    val_attr = v.lower()
                            vmerge_state = "restart" if val_attr == "restart" else "continue"
            total_expanded_cells += grid_span
            if total_expanded_cells > MAX_EXPANDED_CELLS or (c_idx + grid_span - 1) > MAX_COL_INDEX:
                raise TabularParseError(f"DOCX table expansion exceeds limit ({total_expanded_cells} cells)")
            txt = _docx_cell_text_excluding_nested_tables(tc)
            for span_off in range(grid_span):
                col_now = c_idx + span_off
                max_col = max(max_col, col_now)
                merged_from = None
                cell_val = txt
                if vmerge_state == "restart":
                    vmerge_anchor[col_now] = (r_idx, txt)
                elif vmerge_state == "continue" and col_now in vmerge_anchor:
                    anc_r, anc_txt = vmerge_anchor[col_now]
                    cell_val = anc_txt
                    merged_from = f"{col_index_to_letters(col_now)}{anc_r}"
                else:
                    vmerge_anchor.pop(col_now, None)
                if span_off > 0 and merged_from is None:
                    merged_from = f"{col_index_to_letters(c_idx)}{r_idx}"
                grid[(r_idx, col_now)] = {
                    "coord": f"{col_index_to_letters(col_now)}{r_idx}",
                    "row_index": r_idx,
                    "col_index": col_now,
                    "raw": cell_val,
                    "display": cell_val,
                    "style": "general",
                    "has_formula": False,
                    "formula": None,
                    "merged_from": merged_from,
                    "hidden": False,
                }
            c_idx += grid_span

    rows_list: list[dict[str, Any]] = []
    headers: list[str] = []
    header_row_idx: int | None = None
    for r_idx in range(1, total_rows + 1):
        cells = {c: grid[(r_idx, c)] for c in range(1, max_col + 1) if (r_idx, c) in grid}
        if not any(v["display"] for v in cells.values()):
            continue
        if header_row_idx is None:
            header_row_idx = r_idx
            headers = [cells[c]["display"] if c in cells else "" for c in range(1, max_col + 1)]
        if max_rows is None or len(rows_list) < max_rows:
            rows_list.append({"row_index": r_idx, "hidden": False, "cells": cells})

    return {
        "sheet_name": table_name,
        "hidden": False,
        "header_row_index": header_row_idx,
        "headers": headers,
        "total_rows": total_rows,
        "max_col": max_col,
        "merged_ranges": [],
        "rows": rows_list,
    }


def _parse_docx_bytes(raw: bytes, source_label: str, *, max_rows: int | None = None) -> dict[str, Any]:
    ok, reason = validate_office_zip_bytes(raw, "docx")
    if not ok:
        raise TabularParseError(f"{source_label}: {reason}")
    digest = sha256_bytes(raw)
    paragraphs: list[str] = []
    tables_out: list[dict[str, Any]] = []

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        _validate_zip_bounds(zf, require_ooxml=True)
        doc_root = _safe_xml_fromstring(_read_zip_member_bounded(zf, "word/document.xml"))
        # Collect top-level paragraphs (excluding table cells) and ALL tables (including nested!)
        body = None
        for el in doc_root.iter():
            if el.tag.rsplit("}", 1)[-1] == "body":
                body = el
                break
        if body is not None:
            for child in list(body):
                if child.tag.rsplit("}", 1)[-1] == "p":
                    t = _docx_extract_text(child).strip()
                    if t:
                        paragraphs.append(t)
        tbl_idx = 0
        for el in doc_root.iter():
            if el.tag.rsplit("}", 1)[-1] == "tbl":
                tbl_idx += 1
                tables_out.append(_parse_docx_table(el, f"table_{tbl_idx}", max_rows=max_rows))

    return {
        "format": "docx",
        "source": source_label,
        "sha256": digest,
        "paragraphs": paragraphs,
        "sheets": tables_out,
    }


def parse_tabular_bytes(
    raw: bytes,
    filename: str,
    *,
    max_rows: int | None = None,
    _zip_depth: int = 0,
) -> list[dict[str, Any]]:
    """Parse bytes of .xlsx, .csv, .tsv, .tab, .docx, or depth-1 .zip into unified sheet records."""
    ext = Path(filename).suffix.lower()
    if ext in UNSUPPORTED_BINARY_EXTS:
        raise TabularParseError(f"{filename}: legacy binary .xls is not supported by pure-stdlib parser")
    if ext == ".xlsx":
        return [_parse_xlsx_bytes(raw, filename, max_rows=max_rows)]
    if ext in (".csv", ".tsv", ".tab"):
        return [_parse_csv_bytes(raw, filename, ext, max_rows=max_rows)]
    if ext == ".docx":
        return [_parse_docx_bytes(raw, filename, max_rows=max_rows)]
    if ext == ".zip":
        if _zip_depth >= 1:
            raise TabularParseError(f"{filename}: nested ZIP depth exceeds limit (max depth=1)")
        ok, reason = validate_office_zip_bytes(raw, "zip")
        if not ok:
            raise TabularParseError(f"{filename}: {reason}")
        results: list[dict[str, Any]] = []
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            _validate_zip_bounds(zf, require_ooxml=False)
            for info in zf.infolist():
                if info.is_dir():
                    continue
                member_ext = Path(info.filename).suffix.lower()
                if member_ext == ".zip":
                    raise TabularParseError(f"{filename}::{info.filename}: nested ZIP inside ZIP exceeds depth=1")
                if member_ext not in SUPPORTED_TABULAR_EXTS:
                    continue
                mbytes = _read_zip_member_bounded(zf, info.filename, max_bytes=MAX_CSV_BYTES)
                results.extend(
                    parse_tabular_bytes(
                        mbytes,
                        f"{filename}::{info.filename}",
                        max_rows=max_rows,
                        _zip_depth=_zip_depth + 1,
                    )
                )
        return results
    raise TabularParseError(f"{filename}: unsupported tabular extension {ext!r}")


def parse_tabular_file(path: Path, *, max_rows: int | None = None) -> list[dict[str, Any]]:
    """Parse a local file (.xlsx, .csv, .tsv, .tab, .docx, or depth-1 .zip)."""
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    raw = path.read_bytes()
    return parse_tabular_bytes(raw, path.name, max_rows=max_rows)


def lookup_cell(
    parsed_doc: dict[str, Any],
    *,
    sheet_name: str,
    row_index: int,
    col_index: int | None = None,
    column_header: str | None = None,
    cell_coord: str | None = None,
) -> dict[str, Any]:
    """Deterministically resolve one cell from a parsed tabular document.

    Raises TabularParseError if the sheet/row/column cannot be uniquely resolved.
    """
    sheets = parsed_doc.get("sheets") or []
    sheet = None
    for s in sheets:
        if s.get("sheet_name") == sheet_name:
            sheet = s
            break
    if sheet is None:
        # Case-insensitive fallback ONLY if unique
        ci_matches = [s for s in sheets if str(s.get("sheet_name", "")).lower() == sheet_name.lower()]
        if len(ci_matches) == 1:
            sheet = ci_matches[0]
        else:
            raise TabularParseError(f"Sheet/table {sheet_name!r} not found")

    if cell_coord:
        m = CELL_REF_RE.match(cell_coord.strip().upper())
        if not m:
            raise TabularParseError(f"Invalid cell_coord: {cell_coord!r}")
        c_from_coord = letters_to_col_index(m.group(1))
        r_from_coord = int(m.group(2))
        if r_from_coord != row_index:
            raise TabularParseError(f"cell_coord {cell_coord} row {r_from_coord} != row_index {row_index}")
        if col_index is not None and col_index != c_from_coord:
            raise TabularParseError(f"cell_coord {cell_coord} col {c_from_coord} != col_index {col_index}")
        col_index = c_from_coord

    if col_index is None:
        if not column_header:
            raise TabularParseError("Must provide col_index, column_header, or cell_coord")
        hdrs = sheet.get("headers") or []
        norm_target = " ".join(column_header.strip().lower().split())
        matches = [
            idx for idx, h in enumerate(hdrs, start=1)
            if " ".join(str(h).strip().lower().split()) == norm_target
        ]
        if len(matches) == 0:
            raise TabularParseError(f"column_header {column_header!r} not found in {sheet_name!r}")
        if len(matches) > 1:
            raise TabularParseError(f"Ambiguous column_header {column_header!r} matched {len(matches)} columns")
        col_index = matches[0]
    elif column_header:
        # If both col_index and column_header are supplied, verify they agree!
        hdrs = sheet.get("headers") or []
        if 1 <= col_index <= len(hdrs):
            actual_h = " ".join(str(hdrs[col_index - 1]).strip().lower().split())
            expected_h = " ".join(column_header.strip().lower().split())
            if actual_h and actual_h != expected_h:
                raise TabularParseError(
                    f"column_header {column_header!r} disagrees with col_index {col_index} ({hdrs[col_index - 1]!r})"
                )

    target_row = None
    for r in sheet.get("rows") or []:
        if int(r["row_index"]) == int(row_index):
            target_row = r
            break
    if target_row is None:
        raise TabularParseError(f"row_index {row_index} not found in {sheet_name!r}")

    cells = target_row.get("cells") or {}
    cell = cells.get(col_index) or cells.get(str(col_index))
    if cell is None:
        raise TabularParseError(f"Cell {col_index_to_letters(col_index)}{row_index} is empty/absent in {sheet_name!r}")
    return {
        "sheet_name": sheet["sheet_name"],
        "header": (sheet["headers"][col_index - 1] if 1 <= col_index <= len(sheet["headers"]) else ""),
        "row_hidden": bool(target_row.get("hidden")),
        "sheet_hidden": bool(sheet.get("hidden")),
        "row_cells": cells,
        **cell,
    }
