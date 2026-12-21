"""Offline regression fixtures for the Wave 1 fast paths."""
from contextlib import contextmanager
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
for name in ("_shared", "lj-fetch/scripts"):
    sys.path.insert(0, str(ROOT / name))

import corpus_index as index
import fetch_oa as fetch
from corpus_schema import FetchStateStore, sha256_file
from cpu_guard import recommended_io_workers, recommended_pdf_workers
from local_cache import metadata_get
from oa_assets import ARXIV_GCS, PMC_S3, arxiv_pdf, pmc_assets, xml_sections
from pdf_to_md import _fast_page
from transport import PublisherCircuitBreaker, transport


class WaveOne(unittest.TestCase):
    def test_worker_budgets_include_memory(self):
        with patch.dict("os.environ", {"LJ_IO_WORKERS": "", "LJ_PDF_WORKERS": ""}), \
                patch("cpu_guard.available_memory_mb", return_value=4096), patch("os.cpu_count", return_value=32):
            self.assertEqual(recommended_pdf_workers(), 2)
            self.assertEqual(recommended_io_workers(), 8)

    def test_cache_normalizes_allowlisted_credentials_and_never_stores_an_echo(self):
        with tempfile.TemporaryDirectory() as tmp, patch("local_cache.cache_home", return_value=Path(tmp)):
            host = "https://api.openalex.org/works"
            calls = []

            def retrieve():
                calls.append(1)
                return 200, b'{"results":[]}', None

            metadata_get("test", host + "?search=forest&api_key=fixture-a&mailto=a@invalid",
                         {"Authorization": "Bearer fixture-a"}, retrieve)
            metadata_get("test", host + "?search=forest&api_key=fixture-b&email=b@invalid",
                         {"X-Api-Key": "fixture-b"}, retrieve)
            self.assertEqual(len(calls), 1)
            for _ in range(2):
                metadata_get("test", host + "?api_key=fixture-echo", {},
                             lambda: (calls.append(1) or 200, b'{"id":"fixture-echo"}', None))
            self.assertEqual(len(calls), 3)
            self.assertFalse(any(b"fixture-" in p.read_bytes() for p in Path(tmp).glob("*.sqlite*")))

    def test_fts_incremental_cjk_holdings_and_deletion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "10_raw"
            papers = root / "papers"
            papers.mkdir(parents=True)
            doc = papers / "test.md"
            doc.write_text("---\ntitle: Forest response\ndoi: 10.1000/test\n---\n"
                           "forest response and biodiversity\n\u751f\u7269\u591a\u6837\u6027\u7814\u7a76", encoding="utf-8")
            (papers / "research-wanted.md").write_text("# Forest response", encoding="utf-8")
            with patch.object(index, "cache_home", return_value=Path(tmp) / "cache"):
                try:
                    index.sync_raw_root(root)
                except sqlite3.OperationalError as exc:
                    if "fts5" in str(exc):
                        self.skipTest("SQLite build does not include FTS5")
                    raise
                with patch.object(index, "_source", side_effect=AssertionError("unchanged file was re-read")):
                    self.assertEqual(index.search_fts_pages([papers], "\u591a\u6837\u6027", recursive=True), [doc])
                    self.assertEqual(index.lookup_holdings_maps([papers])[0]["10.1000/test"], str(doc))
                    self.assertEqual(len(index.recall_all_media_fts(root, ["forest response"])), 1)
                doc.unlink()
                self.assertFalse(index.search_fts_pages([papers], "forest", recursive=True, refresh=True))
                self.assertFalse(index.lookup_holdings_maps([papers])[0])

    def test_deferred_state_migrates_and_projects_all_writers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fetch-state.json"
            path.write_text(json.dumps({"items": {"a": {"state": "no_oa"}}}), encoding="utf-8")
            writer = FetchStateStore(path, defer_json_flush=True)
            writer.update("b", "no_oa")
            self.assertEqual(set(json.loads(path.read_bytes())["items"]), {"a"})
            other = FetchStateStore(path, defer_json_flush=True)
            self.assertEqual(other.get("b")["state"], "no_oa")
            other.update("c", "no_oa")
            writer.flush()
            self.assertEqual(set(json.loads(path.read_bytes())["items"]), {"a", "b", "c"})

    def test_stream_cookies_credentials_and_validation_on_every_hop(self):
        hop_headers, validated = [], []
        yes = Message()
        yes["Set-Cookie"] = "public_session=one; Path=/"
        yes["Location"] = "/next"
        jump = Message()
        jump["Location"] = "https://elsewhere.invalid/file"
        pdf = b"%PDF-1.7\n%%EOF"
        done = Message()
        done["Content-Length"] = str(len(pdf))
        fixtures = iter([(302, yes, b""), (302, jump, b""), (200, done, pdf)])

        @contextmanager
        def fake_response(req, timeout):
            hop_headers.append(dict(req.header_items()))
            status, headers, body = next(fixtures)
            yield status, headers, BytesIO(body)

        t = transport()
        with tempfile.TemporaryDirectory() as tmp, patch.object(t, "_stream_response", fake_response):
            dest = Path(tmp) / "paper"
            result = t.download_stream("https://first.invalid/", dest_path=dest,
                headers={"Authorization": "Bearer fixture", "X-ELS-APIKey": "fixture"},
                url_validator=lambda url: validated.append(url) or True)
            self.assertEqual(result.status, 200)
            self.assertEqual(dest.read_bytes(), pdf)
            self.assertTrue(result.facts.magic and result.facts.eof)
        self.assertEqual(len(validated), 3)
        self.assertIn("public_session=one", hop_headers[1]["Cookie"])
        self.assertNotIn("Cookie", hop_headers[2])
        self.assertNotIn("Authorization", hop_headers[2])
        self.assertNotIn("X-els-apikey", hop_headers[2])

    def test_publisher_circuit_does_not_count_repository_failures(self):
        breaker = PublisherCircuitBreaker(cooldown=10)
        prefix = "10.1000"
        for _ in range(4):
            breaker.record(prefix, 403, is_primary=False)
        self.assertTrue(breaker.available(prefix))
        for status in (403, "waf-html", 429):
            breaker.record(prefix, status)
        self.assertFalse(breaker.available(prefix))
        self.assertGreater(breaker.wait_hint(prefix), 0)

    def test_registry_batches_and_stage0_rejects_forged_receipt(self):
        needs_registry = {"10.1000/99"}

        def responses(url, **kwargs):
            if "openalex" in url:
                values = parse_qs(urlsplit(url).query)["filter"][0].removeprefix("doi:").split("|")
                self.assertLessEqual(len(values), 75)
                return 200, {"results": [{"doi": d, "id": "W1", "display_name": "Example",
                                             "has_content": {"pdf": d not in needs_registry},
                                             "locations": [{"pdf_url": "https://example.org/paper.pdf", "is_oa": True}]}
                                            for d in values]}, None
            if urlsplit(url).netloc == "pmc.ncbi.nlm.nih.gov":
                query = parse_qs(urlsplit(url).query)
                self.assertEqual(query["idtype"], ["doi"])
                self.assertEqual(set(query["ids"][0].split(",")), needs_registry)
                return 200, {"records": [{"doi": "10.1000/99", "pmcid": "PMC123", "pmid": "123"}]}, None
            self.fail("Unexpected registry request for the fixture")

        items = [{"doi": f"10.1000/{i}"} for i in range(100)]
        with patch.dict("os.environ", {"OPENALEX_API_KEY": "fixture"}), \
                patch.object(fetch, "openalex_quota_available", return_value=True), \
                patch.object(fetch, "http_get_json", side_effect=responses) as request:
            result = fetch.batch_enrich_items(items, "")
        self.assertEqual(request.call_count, 3)
        self.assertTrue(all(i["discovery_hints"]["has_content"]["pdf"] for i in result[:-1]))
        self.assertEqual(result[-1]["discovery_hints"]["pmcid"], "PMC123")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            slug = "local-paper"
            pdf = root / f"{slug}.pdf"
            pdf.write_bytes(b"verified fixture")
            state = FetchStateStore(root / "_acquisition" / "fetch-state.json")
            doi = "10.1000/test"
            state.update(doi, "verified_main", doi=doi, slug=slug, artifact_path=str(pdf), sha256=sha256_file(pdf))
            # Recomputing a hash of non-PDF bytes must never assert identity.
            # Stop before the real registry. The valid PDF case lives in FetchTests.
            with patch.object(fetch, "batch_enrich_items", return_value=[]) as enrich:
                self.assertEqual(fetch.main(["--online", "--privacy", "published", "--doi", doi, "--out-dir", tmp]), 0)
                self.assertEqual(enrich.call_args.args[0][0]["doi"], doi)
                report = json.loads((root / "_acquisition" / "acquisition-report.json").read_bytes())
                self.assertEqual(report["summary"]["existing_verified"], 0)
                self.assertEqual(pdf.read_bytes(), b"verified fixture")

    def test_cloud_versions_and_complete_xml_tables(self):
        def listing(url, **kwargs):
            prefix = parse_qs(urlsplit(url).query)["prefix"][0]
            if url.startswith(ARXIV_GCS):
                keys = [prefix + v + ".pdf" for v in ("v2", "v11", "v3")]
            else:
                keys = ["PMC100.2/PMC100.2.pdf", "PMC100.11/PMC100.11.pdf",
                        "PMC100.11/PMC100.11.xml", "PMC100.11/supplement.pdf"]
            return ("<ListBucketResult>" + "".join(f"<Contents><Key>{k}</Key></Contents>" for k in keys)
                    + "</ListBucketResult>").encode()

        self.assertTrue(arxiv_pdf("hep-th/9901001", listing).endswith("hep-th/pdf/9901/9901001v11.pdf"))
        assets = pmc_assets("PMC100", listing)
        self.assertEqual(assets["pdf"], PMC_S3 + "PMC100.11/PMC100.11.pdf")
        self.assertEqual(len(assets["supplementary_pdfs"]), 1)
        jats = """<article><body><sec><title>Results</title><table-wrap><table>
            <thead><tr><th>Metric</th><th>Value</th></tr></thead>
            <tbody><tr><td>Yield</td><td>3</td></tr></tbody>
            </table></table-wrap></sec></body></article>"""
        elsevier = """<full-text-retrieval-response xmlns:ce="urn:ce"><ce:sections><ce:section>
            <ce:section-title>Results</ce:section-title><ce:table><tgroup><thead><row>
            <entry>Metric</entry><entry>Value</entry></row></thead>
            <tbody><row><entry>Yield</entry><entry>3</entry></row></tbody>
            </tgroup></ce:table></ce:section></ce:sections></full-text-retrieval-response>"""
        for xml in (jats, elsevier):
            section = xml_sections(ET.fromstring(xml))[0]
            self.assertEqual(section[1], "Results")
            self.assertIn("| Metric | Value |\n| --- | --- |\n| Yield | 3 |", section[2])

    def test_fast_pdf_reads_columns_before_advancing_column(self):
        def block(text, bbox, size=10):
            return {"bbox": bbox, "lines": [{"spans": [{"text": text, "size": size, "flags": 0}]}]}

        class Page:
            rect = type("Rect", (), {"width": 600})()

            def get_text(self, kind, flags):
                return {"blocks": [block("Title", (30, 20, 570, 40), 15),
                                   block("One", (30, 60, 270, 75)), block("Three", (320, 60, 570, 75)),
                                   block("Two", (30, 100, 270, 125)), block("Four", (320, 100, 570, 125))]}

        self.assertEqual(_fast_page(Page(), 1), "## Title\n\nOne\n\nTwo\n\nThree\n\nFour")
