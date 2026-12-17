#!/usr/bin/env python3
"""Comprehensive offline release-blocker tests for the clean-room curation pipeline (`lj-skills` v5).

Covers:
  - _shared/tabular_parse.py (XLSX, CSV/BOM/cp1252, DOCX gridSpan/vMerge/nested/w:del, ZIP depth/bomb, HTML disguise)
  - lj-search/scripts/oa_assets.py + fetch_oa.py (PMC S3 supplementary_data allowlist, streaming cap, cross-host redirect)
  - lj-read/scripts/preflight_work.py --paper-dir (unified paper_manifest.json with SHA-256)
  - lj-read/scripts/verify_dataset.py (duplicate counterexample, path traversal, symlinks, U+2212 minus, %/SI normalization,
    stale manifest hash, figure unverifiable, missing PyMuPDF fallback, ungrounded top-level field)
  - lj-read/scripts/reading_surfaces.py row --verify
  - lj-synthesis/scripts/merge_curated.py (matching report+digest, conflicting values flagged, self-ingestion blocked,
    empty zero-mock paper, byte-identical deterministic reruns)
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

SUITE = Path(__file__).resolve().parents[1]
for rel in ("_shared", "lj-search/scripts", "lj-read/scripts", "lj-synthesis/scripts"):
    p = str(SUITE / rel)
    if p not in sys.path:
        sys.path.insert(0, p)
if str(SUITE) not in sys.path:
    sys.path.insert(0, str(SUITE))

import fetch_oa  # noqa: E402
import merge_curated  # noqa: E402
import oa_assets  # noqa: E402
import preflight_work  # noqa: E402
import reading_surfaces  # noqa: E402
import tabular_parse  # noqa: E402
import verify_dataset  # noqa: E402


def _make_xlsx_bytes() -> bytes:
    """Build a synthetic OOXML .xlsx exercising sharedStrings, inlineStr, formula, %, date, merged & hidden rows."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '</Types>',
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Table_S1" sheetId="1" r:id="rId1"/></sheets>'
            '</workbook>',
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '</Relationships>',
        )
        zf.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="6" uniqueCount="6">'
            '<si><t>Site</t></si>'
            '<si><t>ChangePct</t></si>'
            '<si><t>SurveyDate</t></si>'
            '<si><t>Density</t></si>'
            '<si><t>Chilla</t></si>'
            '<si><t>Sariska</t></si>'
            '</sst>',
        )
        zf.writestr(
            "xl/styles.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<cellXfs count="3">'
            '<xf numFmtId="0"/>'
            '<xf numFmtId="9"/>'
            '<xf numFmtId="14"/>'
            '</cellXfs>'
            '</styleSheet>',
        )
        # Row 1: headers; Row 2: Chilla, -0.05 (5% style -> -5%), 45292 (2024-01-01), formula=2+1 cached 3
        # Row 3: merged A2:A3 -> inherits Chilla, inlineStr "0.05", hidden="1"
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData>'
            '<row r="1">'
            '<c r="A1" t="s"><v>0</v></c>'
            '<c r="B1" t="s"><v>1</v></c>'
            '<c r="C1" t="s"><v>2</v></c>'
            '<c r="D1" t="s"><v>3</v></c>'
            '</row>'
            '<row r="2">'
            '<c r="A2" t="s"><v>4</v></c>'
            '<c r="B2" s="1"><v>-0.05</v></c>'
            '<c r="C2" s="2"><v>45292</v></c>'
            '<c r="D2"><f>2+1</f><v>3</v></c>'
            '</row>'
            '<row r="3" hidden="1">'
            '<c r="B3" t="inlineStr"><is><t>0.05</t></is></c>'
            '<c r="D3"><v>7.4</v></c>'
            '</row>'
            '<row r="4">'
            '<c r="A4" t="s"><v>5</v></c>'
            '<c r="B4"><v>0.05</v></c>'
            '<c r="D4"><v>0.05</v></c>'
            '</row>'
            '</sheetData>'
            '<mergeCells count="1"><mergeCell ref="A2:A3"/></mergeCells>'
            '</worksheet>',
        )
    return buf.getvalue()


def _make_docx_bytes() -> bytes:
    """Build a synthetic .docx with gridSpan, vMerge, nested table, and tracked deletion w:del."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body>'
            '<w:p><w:r><w:t>Final density was </w:t></w:r>'
            '<w:del><w:r><w:delText>99.9</w:delText></w:r></w:del>'
            '<w:r><w:t>4.09 ind/100km2.</w:t></w:r></w:p>'
            '<w:tbl>'
            '<w:tr>'
            '<w:tc><w:p><w:r><w:t>Site</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr><w:p><w:r><w:t>Metric</w:t></w:r></w:p></w:tc>'
            '</w:tr>'
            '<w:tr>'
            '<w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr><w:p><w:r><w:t>Chitwan</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>2018</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>2.74</w:t></w:r></w:p></w:tc>'
            '</w:tr>'
            '<w:tr>'
            '<w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc>'
            '<w:tc><w:p><w:r><w:t>2022</w:t></w:r></w:p>'
            '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>NestedCell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
            '</w:tc>'
            '<w:tc><w:p><w:del><w:r><w:delText>8.88</w:delText></w:r></w:del><w:r><w:t>4.09</w:t></w:r></w:p></w:tc>'
            '</w:tr>'
            '</w:tbl>'
            '</w:body></w:document>',
        )
    return buf.getvalue()


class TestTabularParse(unittest.TestCase):
    def test_xlsx_styles_formulas_merged_inline_hidden(self):
        docs = tabular_parse.parse_tabular_bytes(_make_xlsx_bytes(), "Table_S1.xlsx")
        self.assertEqual(len(docs), 1)
        doc = docs[0]
        c_pct = tabular_parse.lookup_cell(doc, sheet_name="Table_S1", row_index=2, column_header="ChangePct")
        self.assertEqual(c_pct["raw"], "-0.05")
        self.assertEqual(c_pct["display"], "-5%")
        c_date = tabular_parse.lookup_cell(doc, sheet_name="Table_S1", row_index=2, column_header="SurveyDate")
        self.assertEqual(c_date["display"], "2024-01-01")
        c_form = tabular_parse.lookup_cell(doc, sheet_name="Table_S1", row_index=2, column_header="Density")
        self.assertTrue(c_form["has_formula"])
        self.assertEqual(c_form["raw"], "3")
        # Merged A2:A3 propagation + inlineStr B3 + hidden row 3
        c_merged = tabular_parse.lookup_cell(doc, sheet_name="Table_S1", row_index=3, col_index=1)
        self.assertEqual(c_merged["display"], "Chilla")
        self.assertEqual(c_merged["merged_from"], "A2")
        self.assertTrue(c_merged["row_hidden"])
        c_inline = tabular_parse.lookup_cell(doc, sheet_name="Table_S1", row_index=3, col_index=2)
        self.assertEqual(c_inline["display"], "0.05")

    def test_docx_gridspan_vmerge_nested_and_deletions(self):
        docs = tabular_parse.parse_tabular_bytes(_make_docx_bytes(), "supp.docx")
        doc = docs[0]
        self.assertIn("4.09 ind/100km2.", doc["paragraphs"][0])
        self.assertNotIn("99.9", doc["paragraphs"][0])  # w:del ignored!
        self.assertEqual(len(doc["sheets"]), 2)  # outer table_1 + nested table_2
        c_vm = tabular_parse.lookup_cell(doc, sheet_name="table_1", row_index=3, col_index=1)
        self.assertEqual(c_vm["display"], "Chitwan")
        self.assertEqual(c_vm["merged_from"], "A2")
        c_val = tabular_parse.lookup_cell(doc, sheet_name="table_1", row_index=3, col_index=3)
        self.assertEqual(c_val["display"], "4.09")
        self.assertNotIn("8.88", c_val["display"])
        c_nested = tabular_parse.lookup_cell(doc, sheet_name="table_2", row_index=1, col_index=1)
        self.assertEqual(c_nested["display"], "NestedCell")

    def test_csv_bom_cp1252_and_semicolon(self):
        bom_csv = "\ufeffSite;Density\nChilla;3.31\n".encode("utf-8")
        docs = tabular_parse.parse_tabular_bytes(bom_csv, "data.csv")
        self.assertEqual(docs[0]["delimiter"], ";")
        cell = tabular_parse.lookup_cell(docs[0], sheet_name="data", row_index=2, column_header="Density")
        self.assertEqual(cell["display"], "3.31")

        cp_csv = "Site,Note\nDo\xf1ana,1.25\n".encode("cp1252")
        docs2 = tabular_parse.parse_tabular_bytes(cp_csv, "latin.csv")
        self.assertEqual(docs2[0]["encoding"], "cp1252")
        c2 = tabular_parse.lookup_cell(docs2[0], sheet_name="latin", row_index=2, column_header="Site")
        self.assertEqual(c2["display"], "Doñana")

    def test_reject_html_disguised_and_xls_and_zip_bomb_and_nested_zip(self):
        html_fake = b"<!DOCTYPE html><html><body>403 Forbidden</body></html>"
        with self.assertRaises(tabular_parse.TabularParseError):
            tabular_parse.parse_tabular_bytes(html_fake, "fake.xlsx")
        with self.assertRaises(tabular_parse.TabularParseError):
            tabular_parse.parse_tabular_bytes(html_fake, "fake.docx")
        with self.assertRaises(tabular_parse.TabularParseError):
            tabular_parse.parse_tabular_bytes(html_fake, "fake.csv")
        with self.assertRaises(tabular_parse.TabularParseError):
            tabular_parse.parse_tabular_bytes(b"\xd0\xcf\x11\xe0", "legacy.xls")

        # High compression ratio zip bomb (2 MiB of zeros compresses to ~2 KiB -> ratio > 500x)
        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("zeros.csv", b"0" * (2 * 1024 * 1024))
        with self.assertRaises(tabular_parse.TabularParseError):
            tabular_parse.parse_tabular_bytes(bomb.getvalue(), "bomb.zip")

        # Nested zip depth > 1 rejected
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as izf:
            izf.writestr("a.csv", "x,y\n1,2\n")
        outer = io.BytesIO()
        with zipfile.ZipFile(outer, "w") as ozf:
            ozf.writestr("nested.zip", inner.getvalue())
        with self.assertRaises(tabular_parse.TabularParseError):
            tabular_parse.parse_tabular_bytes(outer.getvalue(), "outer.zip")

        # Malformed XML inside xlsx rejected
        bad_xlsx = io.BytesIO()
        with zipfile.ZipFile(bad_xlsx, "w") as zf:
            zf.writestr("[Content_Types].xml", "<Types/>")
            zf.writestr("xl/worksheets/sheet1.xml", "<worksheet><unclosed>")
        with self.assertRaises(tabular_parse.TabularParseError):
            tabular_parse.parse_tabular_bytes(bad_xlsx.getvalue(), "bad.xlsx")


class TestOaAssetsAndFetchDataSi(unittest.TestCase):
    def test_pmc_assets_backward_compat_and_allowlist(self):
        listing_xml = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
            b'<IsTruncated>false</IsTruncated>'
            b'<Contents><Key>PMC12345.1/PMC12345.1.pdf</Key></Contents>'
            b'<Contents><Key>PMC12345.1/PMC12345.1.xml</Key></Contents>'
            b'<Contents><Key>PMC12345.1/s001.pdf</Key></Contents>'
            b'<Contents><Key>PMC12345.1/s002.xlsx</Key></Contents>'
            b'<Contents><Key>PMC12345.1/s003.docx</Key></Contents>'
            b'<Contents><Key>PMC12345.1/s004.xls</Key></Contents>'
            b'<Contents><Key>PMC12345.1/s005.exe</Key></Contents>'
            b'</ListBucketResult>'
        )
        assets = oa_assets.pmc_assets("PMC12345", lambda _u, limit=0: listing_xml)
        self.assertTrue(assets["pdf"].endswith("PMC12345.1.pdf"))
        self.assertEqual(len(assets["supplementary_pdfs"]), 1)
        self.assertEqual(len(assets["supplementary_data"]), 2)
        self.assertTrue(any(u.endswith("s002.xlsx") for u in assets["supplementary_data"]))
        self.assertTrue(any(u.endswith("s003.docx") for u in assets["supplementary_data"]))
        self.assertFalse(any(u.endswith(".xls") or u.endswith(".exe") for u in assets["supplementary_data"]))

    def test_download_data_si_streaming_cap_and_host_rejection(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / "si.tmp"
            # Disallowed host rejected immediately offline
            ok, _, msg = fetch_oa.download_validated_data_supplement("https://evil.example.com/a.xlsx", tmp)
            self.assertFalse(ok)
            self.assertEqual(msg, "rejected_host_or_scheme")

            # Streaming cap enforced even without trusting Content-Length
            class FakeResp(io.BytesIO):
                def geturl(self):
                    return "https://pmc-oa-opendata.s3.amazonaws.com/PMC1.1/s1.csv"
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False

            class FakeOpener:
                def __init__(self, payload, final_url=None):
                    self.payload = payload
                    self.final_url = final_url
                def open(self, req, timeout=10):
                    r = FakeResp(self.payload)
                    if self.final_url:
                        r.geturl = lambda: self.final_url
                    return r

            ok, _, msg = fetch_oa.download_validated_data_supplement(
                "https://pmc-oa-opendata.s3.amazonaws.com/PMC1.1/s1.csv",
                tmp,
                max_bytes=100,
                opener=FakeOpener(b"a,b\n" + b"1,2\n" * 100),
            )
            self.assertFalse(ok)
            self.assertEqual(msg, "exceeded_streaming_byte_cap")

            # Cross-host redirect final URL rejected
            ok, _, msg = fetch_oa.download_validated_data_supplement(
                "https://pmc-oa-opendata.s3.amazonaws.com/PMC1.1/s1.csv",
                tmp,
                opener=FakeOpener(b"a,b\n1,2\n", final_url="https://other-host.example.com/s1.csv"),
            )
            self.assertFalse(ok)
            self.assertEqual(msg, "rejected_final_host")

            # Disguised HTML rejected even from allowlisted host
            ok, _, msg = fetch_oa.download_validated_data_supplement(
                "https://pmc-oa-opendata.s3.amazonaws.com/PMC1.1/s1.xlsx",
                tmp,
                opener=FakeOpener(b"<html><body>Access Denied</body></html>"),
            )
            self.assertFalse(ok)
            self.assertIn("invalid_format", msg)

    def test_tei_header_identity_sections_and_rate_limiter(self):
        # Good TEI with matching header DOI (even though <listBibl> cites a DIFFERENT DOI!)
        good_tei = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<TEI xmlns="http://www.tei-c.org/ns/1.0">'
            b'<teiHeader><fileDesc><titleStmt><title type="main">Recovery order in terrestrial food webs</title></titleStmt>'
            b'<sourceDesc><biblStruct><analytic><author><persName><surname>Harihar</surname></persName></author>'
            b'<idno type="DOI">10.1000/real-paper</idno></analytic></biblStruct></sourceDesc></fileDesc>'
            b'<profileDesc><abstract><p>Short abstract text.</p></abstract></profileDesc></teiHeader>'
            b'<text><body><div><head>Results</head><p>Leopard density changed.</p>'
            b'<figure type="table"><head>Table 1</head><table><row><cell>Year</cell><cell>Val</cell></row>'
            b'<row><cell>2004</cell><cell>9.76</cell></row></table></figure></div></body>'
            b'<back><listBibl><biblStruct><idno type="DOI">10.1000/wrong-bib-doi</idno></biblStruct></listBibl></back>'
            b'</text></TEI>'
        )
        hdr = oa_assets.extract_tei_header(good_tei)
        self.assertEqual(hdr["doi"], "10.1000/real-paper")
        self.assertEqual(hdr["first_surname"], "Harihar")
        ok, _ = oa_assets.validate_tei_identity(hdr, expected_doi="10.1000/real-paper", expected_title="Recovery order in terrestrial food webs")
        self.assertTrue(ok)
        # Bibliography DOI MUST NOT spoof identity!
        ok_spoof, _ = oa_assets.validate_tei_identity(hdr, expected_doi="10.1000/wrong-bib-doi", expected_title="Unrelated paper")
        self.assertFalse(ok_spoof)

        # Header without DOI requires BOTH title overlap AND first author surname
        no_doi_hdr = {"title": "Recovery order in terrestrial food webs", "doi": "", "first_surname": "Harihar"}
        ok_nd, _ = oa_assets.validate_tei_identity(no_doi_hdr, expected_title="Recovery order in terrestrial food webs", expected_authors_year="Harihar et al. 2011")
        self.assertTrue(ok_nd)
        ok_bad_auth, _ = oa_assets.validate_tei_identity(no_doi_hdr, expected_title="Recovery order in terrestrial food webs", expected_authors_year="Smith et al. 2011")
        self.assertFalse(ok_bad_auth)

        # Sections rendered with distinct tei-sec anchors & heuristic warning
        secs = oa_assets.tei_sections(good_tei)
        self.assertTrue(any(a.startswith("tei-sec:") for a, _, _ in secs))
        self.assertTrue(any("Heuristic Grobid Table" in txt for _, _, txt in secs))

        # DTD in TEI rejected by Expat guard
        dtd_tei = b'<?xml version="1.0"?><!DOCTYPE TEI><TEI/>'
        with self.assertRaises(Exception):
            oa_assets.extract_tei_header(dtd_tei)

        # Shared OpenAlex Content download budget cap + download_openalex_tei_xml offline test
        limiter = fetch_oa._HostRateLimiter(intervals={"content.openalex.org": 0.0}, max_openalex_downloads=1)
        with tempfile.TemporaryDirectory() as td:
            class FakeTeiResp(io.BytesIO):
                status = 200
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False

            class FakeTeiOpener:
                def open(self, req, timeout=10):
                    return FakeTeiResp(good_tei)

            res1 = fetch_oa.download_openalex_tei_xml(
                "W1234567", "fake-key", Path(td), "2011-harihar",
                expected_doi="10.1000/real-paper", expected_title="Recovery order in terrestrial food webs",
                rate_limiter=limiter, opener=FakeTeiOpener(),
            )
            self.assertIsNotNone(res1)
            self.assertEqual(res1["source_tier"], "grobid_tei_heuristic")
            self.assertTrue((Path(td) / "2011-harihar.tei.xml").is_file())
            self.assertIn("source_tier: \"grobid_tei_heuristic\"", (Path(td) / "2011-harihar.md").read_text(encoding="utf-8"))
            # Second call exceeds shared max_openalex_downloads=1 cap -> blocked cleanly!
            res2 = fetch_oa.download_openalex_tei_xml(
                "W1234568", "fake-key", Path(td), "2012-second",
                expected_doi="10.1000/real-paper", expected_title="Recovery order in terrestrial food webs",
                rate_limiter=limiter, opener=FakeTeiOpener(),
            )
            self.assertIsNone(res2)

            # Sol Sprint-2 hardening checks:
            # (a) max_openalex_downloads=0 means ZERO allowed (not unlimited!)
            zero_lim = fetch_oa._HostRateLimiter(max_openalex_downloads=0)
            self.assertFalse(zero_lim.reserve_openalex_download())

            # (b) Existing .md is preserved unless overwrite=True
            lim_ok = fetch_oa._HostRateLimiter(intervals={"content.openalex.org": 0.0}, max_openalex_downloads=5)
            res_exists = fetch_oa.download_openalex_tei_xml(
                "W1234567", "fake-key", Path(td), "2011-harihar",
                expected_doi="10.1000/real-paper", expected_title="Recovery order in terrestrial food webs",
                overwrite=False, rate_limiter=lim_ok, opener=FakeTeiOpener(),
            )
            self.assertEqual(res_exists["status"], "exists_skip")

            # (c) Unrelated DOI in <publicationStmt> is ignored; missing expected surname rejected
            pub_doi_tei = (
                b'<?xml version="1.0" encoding="UTF-8"?>'
                b'<TEI xmlns="http://www.tei-c.org/ns/1.0">'
                b'<teiHeader><fileDesc><titleStmt><title>Some Paper</title></titleStmt>'
                b'<publicationStmt><idno type="DOI">10.1000/unrelated-publisher-doi</idno></publicationStmt>'
                b'</fileDesc></teiHeader><text><body><div/></body></text></TEI>'
            )
            hdr_pub = oa_assets.extract_tei_header(pub_doi_tei)
            self.assertEqual(hdr_pub["doi"], "")
            ok_no_sur, _ = oa_assets.validate_tei_identity(no_doi_hdr, expected_title="Recovery order in terrestrial food webs", expected_authors_year="")
            self.assertFalse(ok_no_sur)


class TestVerifyDatasetAndMerger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.corpus = self.root / "corpus"
        self.corpus.mkdir()

        # Write real XLSX, DOCX, CSV, anchored MD, and minimal dummy PDF
        (self.corpus / "Table_S1.xlsx").write_bytes(_make_xlsx_bytes())
        (self.corpus / "supp.docx").write_bytes(_make_docx_bytes())
        (self.corpus / "paper.md").write_text(
            "<!-- pdf-p0001 -->\n"
            "| Species | Early | Late |\n"
            "| --- | --- | --- |\n"
            "| Tiger | 0.05 | 0.05 |\n"
            "| Leopard | 0.05 | 3.31 |\n"
            "<!-- pdf-p0002 -->\n"
            "Effect size was −5% across sites (n = 24).\n",
            encoding="utf-8",
        )
        # Minimal valid PDF header (for missing-PyMuPDF test)
        (self.corpus / "main.pdf").write_bytes(b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n")
        self.manifest_path = self.corpus / "paper_manifest.json"
        manifest = preflight_work.build_paper_manifest(self.corpus)
        # Inject a figure entry into manifest for figure-location test
        if manifest["pdfs"]:
            manifest["pdfs"][0]["figures"].append({
                "image_id": "IMAGE_1",
                "page_number": 1,
                "box": {"x": 0.1, "y": 0.2, "width": 0.5, "height": 0.3},
                "rect_pts": [60.0, 400.0, 360.0, 640.0],
            })
        self.manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_xlsx_percent_date_minus_si_and_duplicate_rejection(self):
        good_rec = {
            "site": "Chilla",
            "change_frac": -0.05,
            "survey_date": "2024-01-01",
            "density_100": 300,
            "provenance": {
                "paper_id": "P1",
                "file_path": "Table_S1.xlsx",
                "source_type": "supplement_table",
                "table_locator": {"sheet_name": "Table_S1", "row_index": 2},
                "row_anchor": "Chilla",
                "fields": {
                    "site": {"column_header": "Site", "target_text": "Chilla"},
                    "change_frac": {"column_header": "ChangePct", "target_text": "−5%"},
                    "survey_date": {"column_header": "SurveyDate", "target_text": "2024-01-01"},
                    "density_100": {
                        "column_header": "Density",
                        "target_text": "3",
                        "source_unit": "ind/km2",
                        "target_unit": "ind/100km2",
                    },
                },
            },
        }
        # Bad sign flip: −5% normalized to +0.05 MUST be rejected!
        bad_sign = json.loads(json.dumps(good_rec))
        bad_sign["change_frac"] = 0.05

        # Wrong row: row 4 is Sariska, not Chilla!
        wrong_row = json.loads(json.dumps(good_rec))
        wrong_row["provenance"]["table_locator"]["row_index"] = 4

        # Ungrounded top-level field omitted from provenance.fields -> REJECTED!
        sneaky_field = json.loads(json.dumps(good_rec))
        sneaky_field["hallucinated_extra"] = 999.0

        verified, rep = verify_dataset.verify_records(
            [good_rec, bad_sign, wrong_row, sneaky_field],
            corpus_dir=self.corpus,
            manifest_path=self.manifest_path,
        )
        self.assertEqual(rep["verified_records"], 1)
        self.assertEqual(rep["rejected_records"], 3)
        self.assertEqual(verified[0]["provenance"]["fields"]["change_frac"]["normalization"], "derived_verified")
        self.assertEqual(verified[0]["provenance"]["fields"]["density_100"]["normalization"], "derived_verified")
        self.assertTrue(verified[0]["provenance"]["fields"]["density_100"]["has_formula"])

    def test_duplicate_number_counterexample_on_page(self):
        # 0.05 appears 3 times on page 1; without row/col anchor it MUST fail!
        ambiguous = {
            "val": 0.05,
            "provenance": {
                "paper_id": "P1",
                "file_path": "paper.md",
                "source_type": "md_text",
                "page_number": 1,
                "fields": {"val": {"target_text": "0.05"}},
            },
        }
        # Tiger row STILL has 0.05 twice; without col_anchor it MUST fail!
        ambig_row = {
            "val": 0.05,
            "provenance": {
                "paper_id": "P1",
                "file_path": "paper.md",
                "source_type": "md_text",
                "page_number": 1,
                "row_anchor": "Tiger",
                "fields": {"val": {"target_text": "0.05"}},
            },
        }
        # Disambiguated with BOTH row_anchor='Tiger' AND col_anchor='Late' -> VERIFIED!
        disambig = {
            "val": 0.05,
            "provenance": {
                "paper_id": "P1",
                "file_path": "paper.md",
                "source_type": "md_text",
                "page_number": 1,
                "row_anchor": "Tiger",
                "fields": {"val": {"target_text": "0.05", "col_anchor": "Late"}},
            },
        }
        # U+2212 minus sign on page 2 -> VERIFIED!
        minus_rec = {
            "effect": -0.05,
            "provenance": {
                "paper_id": "P1",
                "file_path": "paper.md",
                "source_type": "md_text",
                "page_number": 2,
                "fields": {"effect": {"target_text": "−5%"}},
            },
        }
        verified, rep = verify_dataset.verify_records(
            [ambiguous, ambig_row, disambig, minus_rec],
            corpus_dir=self.corpus,
            manifest_path=self.manifest_path,
        )
        self.assertEqual(rep["verified_records"], 2)
        self.assertEqual(rep["rejected_records"], 2)

    def test_traversal_symlink_stale_hash_figure_and_missing_pymupdf(self):
        # 1. Path traversal blocked
        outside = self.root / "secret.txt"
        outside.write_text("top_secret 42", encoding="utf-8")
        trav = {
            "val": 42,
            "provenance": {
                "paper_id": "P1",
                "file_path": "../secret.txt",
                "source_type": "md_text",
                "fields": {"val": {"target_text": "42"}},
            },
        }
        # 2. Figure claim marked unverifiable (NOT verified!)
        fig_rec = {
            "val": 12.3,
            "provenance": {
                "paper_id": "P1",
                "file_path": "main.pdf",
                "source_type": "pdf_figure",
                "page_number": 1,
                "image_id": "IMAGE_1",
                "fields": {"val": {"target_text": "12.3"}},
            },
        }
        # 3. Missing PyMuPDF fallback -> unverifiable, never crashes or falsely passes!
        pdf_rec = {
            "val": 3.31,
            "provenance": {
                "paper_id": "P1",
                "file_path": "main.pdf",
                "source_type": "pdf_text",
                "page_number": 1,
                "fields": {"val": {"target_text": "3.31"}},
            },
        }
        with mock.patch.object(verify_dataset, "_load_pymupdf", return_value=None):
            verified, rep = verify_dataset.verify_records(
                [trav, fig_rec, pdf_rec],
                corpus_dir=self.corpus,
                manifest_path=self.manifest_path,
            )
        self.assertEqual(len(verified), 0)
        self.assertEqual(rep["rejected_records"], 1)
        self.assertEqual(rep["unverifiable_records"], 2)

        # 4. Symlink escaping corpus blocked (skip gracefully if OS denies unprivileged symlink)
        sym = self.corpus / "escape_link.txt"
        try:
            os.symlink(outside, sym)
            sym_rec = {
                "val": 42,
                "provenance": {
                    "paper_id": "P1",
                    "file_path": "escape_link.txt",
                    "source_type": "md_text",
                    "fields": {"val": {"target_text": "42"}},
                },
            }
            v_sym, r_sym = verify_dataset.verify_records([sym_rec], corpus_dir=self.corpus)
            self.assertEqual(r_sym["rejected_records"], 1)
        except OSError:
            pass

        # 5. Stale manifest hash mismatch rejected after file mutation
        (self.corpus / "paper.md").write_text("<!-- pdf-p0002 -->\nEffect size was −5% across sites (n = 24).\nMUTATED", encoding="utf-8")
        stale_rec = {
            "effect": -0.05,
            "provenance": {
                "paper_id": "P1",
                "file_path": "paper.md",
                "source_type": "md_text",
                "page_number": 2,
                "fields": {"effect": {"target_text": "−5%"}},
            },
        }
        v_stale, r_stale = verify_dataset.verify_records([stale_rec], corpus_dir=self.corpus, manifest_path=self.manifest_path)
        self.assertEqual(len(v_stale), 0)
        self.assertEqual(r_stale["rejected_records"], 1)
        self.assertEqual(r_stale["failures"][0]["failures"][0]["code"], "stale_manifest_hash_mismatch")

    def test_reading_surfaces_row_verify_and_merger_determinism_and_conflicts(self):
        # reading_surfaces.py row --verify integration
        row_good = {
            "slug": "2024-test",
            "locator": "p.2",
            "effect": -0.05,
            "provenance": {
                "paper_id": "P1",
                "file_path": "paper.md",
                "source_type": "md_text",
                "page_number": 2,
                "fields": {"effect": {"target_text": "−5%"}},
            },
        }
        out_jsonl = self.root / "harvest.jsonl"
        rc = reading_surfaces.main([
            "row", "--out", str(out_jsonl),
            "--inline-json", json.dumps(row_good),
            "--verify", "--corpus-dir", str(self.corpus),
        ])
        self.assertEqual(rc, 0)
        row_bad = json.loads(json.dumps(row_good))
        row_bad["effect"] = 999.0
        rc_bad = reading_surfaces.main([
            "row", "--out", str(out_jsonl),
            "--inline-json", json.dumps(row_bad),
            "--verify", "--corpus-dir", str(self.corpus),
        ])
        self.assertEqual(rc_bad, 1)

        # End-to-end verify_dataset -> merge_curated (conflicts, empty zero-mock paper, byte-identical reruns, no self-ingestion)
        stage = self.root / "verified"
        stage.mkdir()
        raw1 = stage / "p1.raw.json"
        raw2 = stage / "p2.raw.json"
        raw_empty = stage / "p3.raw.json"
        rec_a = {
            "site": "Chilla",
            "value": -0.05,
            "provenance": {
                "paper_id": "P1",
                "file_path": "Table_S1.xlsx",
                "source_type": "supplement_table",
                "table_locator": {"sheet_name": "Table_S1", "row_index": 2},
                "fields": {
                    "site": {"column_header": "Site", "target_text": "Chilla"},
                    "value": {"column_header": "ChangePct", "target_text": "-5%"},
                },
            },
        }
        # Same site 'Chilla', DIFFERENT value (3) -> MUST trigger conflict in merger!
        rec_conflict = {
            "site": "Chilla",
            "value": 3,
            "provenance": {
                "paper_id": "P2",
                "file_path": "Table_S1.xlsx",
                "source_type": "supplement_table",
                "table_locator": {"sheet_name": "Table_S1", "row_index": 2},
                "fields": {
                    "site": {"column_header": "Site", "target_text": "Chilla"},
                    "value": {"column_header": "Density", "target_text": "3"},
                },
            },
        }
        raw1.write_text(json.dumps([rec_a]), encoding="utf-8")
        raw2.write_text(json.dumps([rec_conflict]), encoding="utf-8")
        raw_empty.write_text("[]", encoding="utf-8")

        for r_in, v_out in [(raw1, stage / "p1.json"), (raw2, stage / "p2.json"), (raw_empty, stage / "p3.json")]:
            self.assertEqual(
                verify_dataset.main([
                    "--input", str(r_in),
                    "--output", str(v_out),
                    "--corpus-dir", str(self.corpus),
                    "--manifest", str(self.manifest_path),
                    "--fail-on-rejected",
                ]),
                0,
            )

        # Unverified file with no report MUST be skipped by default
        (stage / "rogue.json").write_text(json.dumps([rec_a]), encoding="utf-8")

        merged_out = stage / "merged.json"
        merged_csv = stage / "merged.csv"
        rc_m1 = merge_curated.main([
            "--input-dir", str(stage),
            "--output-json", str(merged_out),
            "--output-csv", str(merged_csv),
            "--id-fields", "site",
        ])
        self.assertEqual(rc_m1, 0)
        b1 = merged_out.read_bytes()
        audit1 = json.loads(Path(str(merged_out) + ".merge_audit.json").read_text(encoding="utf-8"))
        self.assertEqual(audit1["input_files_merged"], 3)
        self.assertEqual(audit1["empty_zero_mock_files"], 1)
        self.assertEqual(audit1["total_merged_records"], 2)  # both conflicting records preserved!
        self.assertEqual(audit1["conflict_count"], 1)
        self.assertEqual(len(audit1["skipped_unverified_files"]), 1)
        self.assertEqual(audit1["skipped_unverified_files"][0]["file"], "rogue.json")

        # Repeated run (with merged.json already inside stage!) must NOT self-ingest and MUST be byte-identical!
        rc_m2 = merge_curated.main([
            "--input-dir", str(stage),
            "--output-json", str(merged_out),
            "--output-csv", str(merged_csv),
            "--id-fields", "site",
        ])
        self.assertEqual(rc_m2, 0)
        self.assertEqual(b1, merged_out.read_bytes())

    def test_sol_audit_edge_cases(self):
        """Regression tests for every defect caught in GPT-6.2 Sol code review."""
        # 1. UTF-16 DTD rejected by streaming Expat guard
        utf16_dtd = '<?xml version="1.0" encoding="utf-16"?><!DOCTYPE foo><root/>'.encode("utf-16")
        with self.assertRaises(tabular_parse.TabularParseError):
            tabular_parse._safe_xml_fromstring(utf16_dtd)

        # 2. ZIP containing HTML inside word/document.xml rejected
        fake_docx_zip = io.BytesIO()
        with zipfile.ZipFile(fake_docx_zip, "w") as zf:
            zf.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            zf.writestr("word/document.xml", "<html><body>Paywall</body></html>")
        ok, _ = tabular_parse.validate_office_zip_bytes(fake_docx_zip.getvalue(), "docx")
        self.assertFalse(ok)

        # 3. Comma-grouped number: "234" MUST NOT match inside "1,234"
        self.assertEqual(verify_dataset._boundary_find_all("234", "Total count was 1,234 individuals."), [])
        self.assertEqual(len(verify_dataset._boundary_find_all("1,234", "Total count was 1,234 individuals.")), 1)

        # 4. Single hit in WRONG column of Markdown pipe table MUST be rejected!
        st_wrong, _ = verify_dataset._verify_text_scope(
            "| Species | Early | Late |\n| --- | --- | --- |\n| Leopard | 0.05 | 3.31 |\n",
            "3.31",
            row_anchor="Leopard",
            col_anchor="Early",
        )
        self.assertEqual(st_wrong, "rejected")

        # 5. Unit mismatch 1 kg -> 1 g MUST be rejected; tiny nonzero 1e-10 MUST NOT equal 0
        st_u, _ = verify_dataset.audit_normalization("1", 1, source_unit="kg", target_unit="g")
        self.assertEqual(st_u, "unverified")
        st_z, _ = verify_dataset.audit_normalization("1e-10", 0)
        self.assertEqual(st_z, "unverified")

        # 6. Explicit missing --manifest raises FileNotFoundError; ungrounded False boolean rejected!
        with self.assertRaises(FileNotFoundError):
            verify_dataset.verify_records([], corpus_dir=self.corpus, manifest_path=self.corpus / "does_not_exist.json")
        false_rec = {
            "effect": -0.05,
            "is_controlled": False,
            "provenance": {
                "paper_id": "P1",
                "file_path": "paper.md",
                "source_type": "md_text",
                "page_number": 2,
                "fields": {"effect": {"target_text": "−5%"}},
            },
        }
        v_f, r_f = verify_dataset.verify_records([false_rec], corpus_dir=self.corpus)
        self.assertEqual(r_f["rejected_records"], 1)

        # 7. Conflicting A, B, B deduplicates the second B cleanly (2 merged, 1 conflict, 1 deduped)!
        stage_abb = self.root / "abb"
        stage_abb.mkdir()
        a = {"site": "X", "v": 1, "provenance": {"paper_id": "A"}}
        b1 = {"site": "X", "v": 2, "provenance": {"paper_id": "B1"}}
        b2 = {"site": "X", "v": 2, "provenance": {"paper_id": "B2"}}
        (stage_abb / "p1.json").write_text(json.dumps([a, b1, b2]), encoding="utf-8")
        merged, audit = merge_curated.merge_curated_directory(stage_abb, id_fields=["site"], allow_unverified=True)
        self.assertEqual(len(merged), 2)
        self.assertEqual(audit["conflict_count"], 1)
        self.assertEqual(audit["deduplicated_exact_matches"], 1)

        # 8. Round-2 Sol hardening checks:
        # (a) Oversized DOCX gridSpan (>256) actually raises TabularParseError (not swallowed by ValueError!)
        bad_span = io.BytesIO()
        with zipfile.ZipFile(bad_span, "w") as zf:
            zf.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            zf.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:tbl><w:tr><w:tc><w:tcPr><w:gridSpan w:val="999"/></w:tcPr><w:p><w:r><w:t>x</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>',
            )
        with self.assertRaises(tabular_parse.TabularParseError):
            tabular_parse.parse_tabular_bytes(bad_span.getvalue(), "huge_span.docx")

        # (b) Unanchored Markdown + page_number MUST reject
        (self.corpus / "unanchored.md").write_text("Plain text with value 42.\n", encoding="utf-8")
        unanc_rec = {
            "val": 42,
            "provenance": {
                "paper_id": "P1",
                "file_path": "unanchored.md",
                "source_type": "md_text",
                "page_number": 3,
                "fields": {"val": {"target_text": "42"}},
            },
        }
        _, r_un = verify_dataset.verify_records([unanc_rec], corpus_dir=self.corpus)
        self.assertEqual(r_un["rejected_records"], 1)
        self.assertEqual(r_un["failures"][0]["failures"][0]["code"], "unanchored_markdown_missing_page_anchors")

        # (c) Preceding data row MUST NOT be accepted as a Markdown table column header
        st_data_hdr, _ = verify_dataset._verify_text_scope(
            "| Species | Early | Late |\n| --- | --- | --- |\n| Tiger | 0.05 | 9.99 |\n| Leopard | 0.05 | 3.31 |\n",
            "3.31",
            row_anchor="Leopard",
            col_anchor="9.99",
        )
        self.assertEqual(st_data_hdr, "rejected")

        # (d) CSV formula injection neutralized while keeping negative numbers intact
        csv_bytes = merge_curated._render_csv([
            {"formula": "=CMD|'/C calc'!A0", "num": -0.05, "provenance": {"paper_id": "P1", "file_path": "a.md", "source_type": "md_text"}}
        ])
        csv_txt = csv_bytes.decode("utf-8")
        self.assertIn("'=CMD|", csv_txt)
        self.assertIn(",-0.05,", csv_txt)


if __name__ == "__main__":
    unittest.main()
