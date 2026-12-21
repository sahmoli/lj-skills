"""Offline integration and regression tests for bounded discovery and acquisition."""
from contextlib import closing, contextmanager
from email.message import Message
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
for rel in ("_shared", "lj-search/scripts", "lj-fetch/scripts"):
    sys.path.insert(0, str(ROOT / rel))

import corpus_index as index
from corpus_schema import FetchStateStore, sha256_file
import cpu_guard
import url_policy
from provider_tools import JSONChatError, deepseek_json_chat, gemini_json_chat, openai_json_chat
import discover_sources as discovery
import fetch_oa as fetch
from local_cache import metadata_get
import multi_frame as framing
from oa_assets import ARXIV_GCS, PMC_S3, arxiv_pdf, pmc_assets
from pdf_to_md import complete_markdown, convert_one
from search_local_corpus import search_corpus
import semantic_screen as screen
from transport import PublisherCircuitBreaker, transport


def query_of(url):
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


def payload(obj):
    return 200, json.dumps(obj), None


class RuntimeTests(unittest.TestCase):
    def test_worker_limits_on_large_and_low_memory_hosts(self):
        self.assertIsInstance(cpu_guard.available_memory_mb(), int)
        self.assertGreater(cpu_guard.available_memory_mb(), 0)
        with patch.dict(os.environ, {"LJ_IO_WORKERS": "", "LJ_PDF_WORKERS": ""}), patch("os.cpu_count", return_value=1024):
            for mb, pdf, io in [(256, 1, 4), (4096, 2, 8), (128 * 1024, 4, 16)]:
                with self.subTest(mb=mb), patch.object(cpu_guard, "available_memory_mb", return_value=mb):
                    self.assertEqual(cpu_guard.recommended_pdf_workers(), pdf)
                    self.assertEqual(cpu_guard.recommended_io_workers(), io)

    def test_registry_cache_hits_without_storing_keys_and_bypasses_other_hosts(self):
        with tempfile.TemporaryDirectory() as tmp, patch("local_cache.cache_home", return_value=Path(tmp)):
            fixtures = [
                ("https://api.openalex.org/works?search=forest", "&api_key=SECRET", {}, b'{"results":[]}'),
                ("https://api.semanticscholar.org/graph/v1/paper/search?query=forest", "",
                 {"x-api-key": "SECRET"}, b'{"data":[]}'),
                ("https://example.org/search?query=forest", "", {"Authorization": "Bearer SECRET"}, b'{"data":[]}'),
            ]
            for url, suffix, headers, body in fixtures:
                with self.subTest(url=url), patch("time.sleep"):
                    calls = []
                    def get():
                        calls.append(1)
                        return 200, body, None
                    self.assertEqual(metadata_get("t", url + suffix, headers, get)[1], body)
                    self.assertEqual(metadata_get("t", url + suffix, headers, get)[1], body)
                    self.assertEqual(len(calls), 2 if "example.org" in url else 1)
            self.assertTrue(list(Path(tmp).glob("*.sqlite*")))
            self.assertFalse(any(b"SECRET" in f.read_bytes() for f in Path(tmp).rglob("*") if f.is_file()))

    def test_fts_refreshes_edits_deletes_and_preserves_exact_anchors(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(index, "cache_home", return_value=Path(tmp) / "cache"):
            raw = Path(tmp) / "raw"
            papers = raw / "papers"
            papers.mkdir(parents=True)
            doc = papers / "forest.md"
            doc.write_text("---\ntitle: Forest resilience\ndoi: 10.1000/forest\n---\n"
                           "<!-- pdf-p0001 -->\nForest resilience and \u751f\u7269\u591a\u6837\u6027.", encoding="utf-8")
            try:
                index.sync_raw_root(raw)
            except sqlite3.OperationalError as exc:
                if "fts5" in str(exc):
                    self.skipTest("SQLite FTS5 not available")
                raise
            with patch.object(index, "_source", side_effect=AssertionError("unchanged file re-indexed")):
                for term in ("forest", "\u591a\u6837\u6027"):
                    self.assertEqual(index.search_fts_pages([papers], term, recursive=True), [doc])
                hits = search_corpus(papers, "forest resilience", limit=1, recursive=True)
                self.assertEqual(hits[0]["page"], 1)
                self.assertEqual(index.lookup_holdings_maps([papers])[0]["10.1000/forest"], str(doc))
            self.assertEqual(discovery.recall_local_all_media(raw, ["forest resilience"])[0]["doi"], "10.1000/forest")
            heads = {}
            discovery.recall_local_all_media(raw, ["forest resilience"], heads=heads)
            self.assertIn(doc, heads)
            stamp = doc.stat().st_mtime_ns
            doc.write_text("---\ntitle: Prairie\ndoi: 10.1000/grass\n---\nPrairie", encoding="utf-8")
            os.utime(doc, ns=(stamp, stamp + 2_000_000_000))
            self.assertEqual(index.search_fts_pages([papers], "prairie", recursive=True, refresh=True), [doc])
            self.assertNotIn("10.1000/forest", index.lookup_holdings_maps([papers])[0])
            doc.unlink()
            self.assertEqual(index.search_fts_pages([papers], "prairie", recursive=True, refresh=True), [])
            self.assertEqual(index.lookup_holdings_maps([papers])[0], {})

    def test_audit_regressions_tun_ssrf_cache_ttl_corrupt_checkpoint_and_fresh_fts(self):
        # 1. TUN fake-IP (198.18.0.0/15) allowed for public domains; literal IPs & private DNS still blocked.
        url_policy._dns_cache.clear()
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("198.18.0.42", 443))]):
            self.assertEqual(fetch.public_url_validator("https://arxiv.org/pdf/2407.20666.pdf"), ("198.18.0.42",))
        self.assertFalse(fetch.public_url_validator("http://198.18.0.42/test.pdf"))
        url_policy._dns_cache.clear()
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("169.254.169.254", 80))]):
            self.assertFalse(fetch.public_url_validator("https://evil.example.com/meta"))

        # 2. Scientific prose words ("signature", "secret") do not disable scholarly metadata caching.
        with tempfile.TemporaryDirectory() as tmp, patch("local_cache.cache_home", return_value=Path(tmp)):
            calls = []
            body = b'{"results":[{"title":"Genomic signature of secret adaptation"}]}'
            def get_sci():
                calls.append(1)
                return 200, body, None
            self.assertEqual(metadata_get("t", "https://api.openalex.org/works?search=sig&api_key=K1", {}, get_sci)[1], body)
            self.assertEqual(metadata_get("t", "https://api.openalex.org/works?search=sig&api_key=K1", {}, get_sci)[1], body)
            self.assertEqual(len(calls), 1)

        # 3. S2 /paper/search uses SEARCH_TTL (6h), not ENTITY_TTL (7d).
        ttls = []
        with patch.object(discovery, "metadata_get", side_effect=lambda *a, **kw: (ttls.append(kw.get("ttl")), (200, b"{}", None))[1]):
            discovery._http_get("https://api.semanticscholar.org/graph/v1/paper/search?query=forest", cache_dir=Path("default"))
            discovery._http_get("https://api.semanticscholar.org/graph/v1/paper/DOI:10.1000/x", cache_dir=Path("default"))
        self.assertEqual(ttls, [discovery.SEARCH_TTL, discovery.ENTITY_TTL])

        # 4. Corrupt newline-terminated checkpoint line is skipped cleanly.
        with tempfile.TemporaryDirectory() as tmp:
            cp = Path(tmp) / "cp.jsonl"
            cp.write_bytes(b'{"key":"k1","row":{"id":0,"score":3}}\nnot-json\n{"key":"k2","row":{"id":1,"score":2}}\n')
            with cp.open("a+b") as fh:
                fh.seek(0)
                loaded = screen._load_checkpoint(fh)
            self.assertEqual(set(loaded), {"k1", "k2"})

        # 5. search_corpus sees newly added .md files immediately after prior FTS sync.
        with tempfile.TemporaryDirectory() as tmp, patch.object(index, "cache_home", return_value=Path(tmp) / "cache"):
            papers = Path(tmp) / "papers"
            papers.mkdir()
            (papers / "a.md").write_text("<!-- pdf-p0001 -->\nalpha baseline", encoding="utf-8")
            self.assertEqual(len(search_corpus(papers, "alpha")), 1)
            (papers / "b.md").write_text("<!-- pdf-p0002 -->\nzebra freshly added", encoding="utf-8")
            hits = search_corpus(papers, "zebra")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["page"], 2)

    def test_empty_fts_candidates_fall_back_to_exact_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "paper.md").write_text("<!-- pdf-p0003 -->\nC++ implementations.", encoding="utf-8")
            with patch.object(index, "search_fts_pages", return_value=[]):
                self.assertEqual(search_corpus(root, "C++")[0]["page"], 3)


class FetchTests(unittest.TestCase):
    def test_real_two_column_pdf_conversion_and_integrity_receipt(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest("optional PDF backend unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "columns.pdf"
            with pymupdf.open() as document:
                page = document.new_page(width=600, height=750)
                page.insert_text((40, 50), "Research Summary", fontsize=21, fontname="hebo")
                for x, y, label in [(40, 105, "Left first"), (330, 105, "Right first"),
                                    (40, 145, "Left last"), (330, 145, "Right last")]:
                    page.insert_text((x, y), label)
                document.new_page().insert_text((40, 50), "Second physical page")
                document.save(pdf)
            convert_one(pdf, {"title": "Column fixture"}, ocr_mode="off", profile="fast")
            data = pdf.with_suffix(".md").read_bytes()
            self.assertIn(b"## Research Summary", data)
            self.assertLess(data.index(b"Left last"), data.index(b"Right first"))
            self.assertEqual(re.findall(rb"<!-- pdf-p\d+ -->", data), [b"<!-- pdf-p0001 -->", b"<!-- pdf-p0002 -->"])
            self.assertTrue(complete_markdown(data, sha256_file(pdf)))
            self.assertFalse(complete_markdown(data[:-3], sha256_file(pdf)))

    def test_stage_zero_and_deferred_wal_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / "_acquisition" / "fetch-state.json"
            state = FetchStateStore(state_path, defer_json_flush=True)
            pdf = root / "known.pdf"
            doi = "10.1000/example"
            import pymupdf
            with pymupdf.open() as document:
                page = document.new_page()
                page.insert_text((40, 45), "Forest resilience in dry systems\nDOI: " + doi +
                                 "\nAbstract\n" + "Observed trees after a dry year.\n" * 8)
                data = document.tobytes()
            pdf.write_bytes(data.replace(b"%%EOF", b"%" + b"a"*22000 + b"\n%%EOF"))
            state.update(doi, "verified_main", doi=doi, slug="known", artifact_path=str(pdf), sha256=sha256_file(pdf))
            self.assertFalse(state_path.exists())
            with closing(sqlite3.connect(state.db_path)) as db:
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            state.flush()
            self.assertEqual(json.loads(state_path.read_bytes())["items"][doi]["state"], "verified_main")
            with patch.object(fetch, "batch_enrich_items", side_effect=AssertionError("network before disk")):
                self.assertEqual(fetch.main(["--online", "--privacy", "published", "--doi", doi, "--out-dir", tmp]), 0)

    def test_article_identifier_is_not_a_reference_and_notes_survive_retries(self):
        fixture = ("<article><front><article-meta><article-id pub-id-type='doi'>10.9999/other</article-id>"
                   "</article-meta></front><body><sec><title>Results</title><p>Data.</p></sec></body>"
                   "<back><ref-list><ref><doi>10.9999/target</doi></ref></ref-list></back></article>")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def render(body):
                return fetch.render_xml_markdown(body.encode(), {"doi": "10.9999/target"}, root,
                                                 "paper", "https://example.org", "fixture")
            self.assertIsNone(render(fixture))
            target = fixture.replace("other", "target")
            self.assertIsNone(render(target.replace("<article>", "<article article-type='correction'>")))
            self.assertTrue(render(target))
            md = root / "paper.md"
            annotated = md.read_bytes() + b"New annotation"
            md.write_bytes(annotated)
            self.assertIsNone(render(target))
            self.assertEqual(md.read_bytes(), annotated)

    def test_manifest_hints_skip_known_openalex_and_batch_only_missing(self):
        work = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1000/known",
                "title": "Known record", "authorships": [{"author": {"display_name": "A Test"}}],
                "ids": {"pmcid": "PMC100", "pmid": "12345"}, "has_content": {"pdf": True},
                "locations": [{"pdf_url": "https://example.org/open.pdf", "is_oa": True}]}
        record = discovery._openalex_to_record(work, "openalex:search")
        known = discovery.build_fetch_manifest([record])["papers"][0]
        hints = known["discovery_hints"]
        self.assertEqual(hints["doi_resolved_authors"], ["A Test"])
        self.assertEqual(hints["doi_resolved_title"], "Known record")
        self.assertEqual(hints["pmcid"], "PMC100")
        self.assertFalse(hints["is_retracted"])
        self.assertEqual(hints["oa_urls"][0]["url"], "https://example.org/open.pdf")
        self.assertTrue(record["oa_locations"])
        def replies(url, **kwargs):
            query = query_of(url)
            if urlsplit(url).netloc == "pmc.ncbi.nlm.nih.gov":
                self.assertEqual(query["ids"], "10.1000/new")
                self.assertEqual(query["idtype"], "doi")
                return 200, {"records": []}, None
            self.assertEqual(query["filter"], "doi:10.1000/new")
            return 200, {"results": [{"id": "W2", "doi": "https://doi.org/10.1000/new",
                                      "display_name": "New title", "has_content": {"pdf": False},
                                      "locations": [{"pdf_url": "https://example.org/new.pdf", "is_oa": True}]}]}, None
        with patch.dict(os.environ, {"OPENALEX_API_KEY": "fixture"}), \
                patch.object(fetch, "openalex_quota_available", return_value=True), \
                patch.object(fetch, "http_get_json", side_effect=replies) as request:
            enriched = fetch.batch_enrich_items([known, {"doi": "10.1000/new"}], "")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(enriched[0]["discovery_hints"], hints)
        self.assertEqual(enriched[1]["discovery_hints"]["openalex_id"], "W2")

    def test_cloud_lists_choose_latest_verified_artifact_names(self):
        def listing(url, **_):
            prefix = query_of(url)["prefix"]
            keys = ([prefix + "v2.pdf", prefix + "v12.pdf"] if url.startswith(ARXIV_GCS)
                    else ["PMC100.2/PMC100.2.pdf", "PMC100.11/PMC100.11.pdf", "PMC100.11/PMC100.11.xml"])
            return ("<ListBucketResult>" + "".join(f"<Contents><Key>{key}</Key></Contents>" for key in keys)
                    + "</ListBucketResult>").encode()
        self.assertTrue(arxiv_pdf("hep-th/9901001", listing).endswith("9901001v12.pdf"))
        self.assertEqual(pmc_assets("PMC100", listing)["xml"], PMC_S3 + "PMC100.11/PMC100.11.xml")

    def test_xml_sent_as_pdf_recovers_all_rows_and_has_section_anchor(self):
        xml = b"""<?xml version="1.0"?><article><body><sec><title>Study results</title>
         <table-wrap><table><thead><tr><th>Species</th><th>Count</th></tr></thead>
         <tbody><tr><td>Oak</td><td>9</td></tr><tr><td>Ash</td><td>13</td></tr></tbody>
         </table></table-wrap></sec></body></article>"""
        elsevier = b"""<full-text-retrieval-response xmlns:ce="urn:ce"><ce:sections><ce:section>
         <ce:section-title>Study results</ce:section-title><ce:table><tgroup>
         <thead><row><entry>Species</entry><entry>Count</entry></row></thead>
         <tbody><row><entry>Oak</entry><entry>9</entry></row><row><entry>Ash</entry><entry>13</entry></row></tbody>
         </tgroup></ce:table></ce:section></ce:sections></full-text-retrieval-response>"""
        headers = Message()
        headers["Content-Type"] = "application/pdf"

        @contextmanager
        def response(req, timeout):
            yield 200, headers, BytesIO(xml)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "response.pdf"
            with patch.object(transport(), "_stream_response", response), \
                    patch.object(fetch, "public_url_validator", return_value=True), \
                    patch.object(fetch._probe_state, "pdf_destination", dest, create=True):
                _, status, _, _ = fetch.try_download_pdf("https://api.elsevier.com/content/article/fixture")
            self.assertEqual(status, "tdm-xml")
            for i, body in enumerate((dest.read_bytes(), elsevier)):
                result = fetch.render_xml_markdown(body, {"title": "Fixture"}, root, f"xml-{i}",
                                                   "https://example.org/fixture.pdf", "fixture")
                md = Path(result["md_path"]).read_text(encoding="utf-8")
                self.assertIn("| Species | Count |\n| --- | --- |\n| Oak | 9 |\n| Ash | 13 |", md)
                self.assertNotIn("<!-- pdf-p", md)

    def test_publisher_breaker_ignores_third_party_forbidden(self):
        breaker = PublisherCircuitBreaker()
        for _ in range(5):
            breaker.record("10.1000", 403, is_primary=False)
        self.assertTrue(breaker.available("10.1000"))
        for status in (403, "waf-html", 403):
            breaker.record("10.1000", status)
        self.assertFalse(breaker.available("10.1000"))

class DiscoveryTests(unittest.TestCase):
    def test_openalex_cursor_select_cap_and_redaction(self):
        urls = []
        def request(url, **_):
            urls.append(url)
            start = 200 if query_of(url)["cursor"] == "next" else 0
            return payload({"meta": {"count": 5000, "next_cursor": "next"},
                            "results": [{"id": f"W{i}", "title": str(i)} for i in range(start, start + 200)]})
        with patch.object(discovery, "_http_get", side_effect=request), patch.dict(os.environ, {"OPENALEX_API_KEY": "SECRET"}):
            records, log = discovery.search_openalex("forest", None, None, 600, "relevance", None, max_results=205)
        self.assertEqual(len(records), 205)
        self.assertEqual([query_of(url)["cursor"] for url in urls], ["*", "next"])
        self.assertEqual(query_of(urls[0])["per-page"], "200")
        self.assertEqual(query_of(urls[0])["select"], discovery.OPENALEX_SELECT)
        self.assertNotIn("SECRET", log["url"])
        self.assertEqual(log["status"], "truncated")

    def test_openalex_semantic_keeps_negation_out_and_paces_positive_query(self):
        with patch.object(discovery, "_http_get", return_value=payload({"results": []})) as request:
            discovery.search_openalex("forest without fire", None, None, 20, "relevance", None, semantic=True)
            self.assertIn("search", query_of(request.call_args.args[0]))
            discovery.search_openalex("forest resilience", 2000, 2020, 60, "recent", None, semantic=True)
        params = query_of(request.call_args.args[0])
        self.assertEqual(params["search.semantic"], "forest resilience")
        self.assertEqual(params["per-page"], "50")
        self.assertNotIn("sort", params)
        self.assertEqual(request.call_args.kwargs["interval"], 1.0)

    def test_epmc_cursor_and_s2_unauthenticated_breaker(self):
        epmc = [
            payload({"hitCount": 5, "nextCursorMark": "more", "resultList": {"result": [{"title": "First"}]}}),
            payload({"hitCount": 5, "nextCursorMark": "more", "resultList": {"result": [{"title": "Second"}]}}),
        ]
        with patch.object(discovery, "_http_get", side_effect=epmc) as request:
            records, log = discovery.search_europepmc("forest", None, None, 1500, systematic=True)
        self.assertEqual([r["title"] for r in records], ["First", "Second"])
        self.assertEqual(log["pages"], 2)
        self.assertEqual(query_of(request.call_args.args[0])["pageSize"], "1000")
        self.assertEqual(query_of(request.call_args.args[0])["cursorMark"], "more")

        with patch.dict(os.environ, {"SEMANTIC_SCHOLAR_API_KEY": ""}), \
                patch.object(discovery, "_http_get", return_value=(429, None, "limited")) as request:
            breaker = discovery.S2RateBreaker()
            for _ in range(11):
                discovery.search_s2("forest", None, None, 5, breaker=breaker)
            self.assertEqual(request.call_count, 1)
            self.assertIn("/search/bulk", request.call_args.args[0])
            self.assertEqual(request.call_args.kwargs["retries"], 0)

    def test_s2_keyed_relevance_falls_back_to_bulk_on_429(self):
        with patch.dict(os.environ, {"SEMANTIC_SCHOLAR_API_KEY": "fixture"}), \
                patch.object(discovery, "_http_get", side_effect=[
                    (429, None, "limited"), payload({"total": 1, "data": [{"title": "Bulk result"}]})
                ]) as request:
            results, _ = discovery.search_s2("forest", None, None, 5)
        self.assertEqual(results[0]["title"], "Bulk result")
        self.assertTrue(urlsplit(request.call_args_list[0].args[0]).path.endswith("/paper/search"))
        self.assertTrue(urlsplit(request.call_args_list[1].args[0]).path.endswith("/paper/search/bulk"))

    def test_snowball_reuses_forward_page_for_cocitation(self):
        def request(url, **_):
            filt = query_of(url)["filter"]
            if filt == "cites:W1":
                return payload({"results": [{"id": f"W{i}", "referenced_works": ["W4"]} for i in (2, 3)]})
            self.assertEqual(filt, "openalex:W4")
            return payload({"results": [{"id": "W4", "title": "Co-cited work"}]})
        with patch.object(discovery, "_http_get", side_effect=request) as mock_request:
            _, records, _ = discovery.snowball_and_couple_openalex(
                ["10.1000/seed"], False, True, True, False, None, 2, None,
                resolved_seeds={"10.1000/seed": {"id": "W1"}})
        self.assertEqual(mock_request.call_count, 2)
        self.assertEqual([r["openalex_id"] for r in records], ["W2", "W3", "W4"])
        self.assertIn("openalex:cocited(n=2)", records[-1]["routes"])

    def test_main_overlaps_queries_and_local_stage_with_default_cache(self):
        barrier = threading.Barrier(3)
        def request(url, **kwargs):
            self.assertEqual(str(kwargs["cache_dir"]), "default")
            barrier.wait(timeout=3)
            return payload({"meta": {"count": 1}, "results": [{"title": query_of(url)["search"]}]})
        def local(*args):
            barrier.wait(timeout=3)
            return []
        with tempfile.TemporaryDirectory() as tmp, patch.object(discovery, "recommended_io_workers", return_value=3), \
                patch.object(discovery, "_http_get", side_effect=request), \
                patch.object(discovery, "recall_local_all_media", side_effect=local):
            root = Path(tmp)
            self.assertEqual(discovery.main(["--online", "--privacy", "published", "--query", "forest", "--query", "soil", "--sources", "openalex",
                                             "--local-raw-root", tmp, "--out", str(root / "ledger.json")]), 0)
            ledger = json.loads((root / "ledger.json").read_bytes())
            self.assertEqual([r["query_sent"] for r in ledger["search_log"][:2]], ["forest", "soil"])


class JudgeTests(unittest.TestCase):
    def test_direct_rest_payloads_use_json_mode_and_no_auth_in_url(self):
        obj = {"ready": True}
        envelope = {"choices": [{"message": {"content": json.dumps(obj)}}]}
        reply = (200, json.dumps(envelope).encode(), None)
        with patch.object(transport(), "get", return_value=reply) as post:
            for call in (deepseek_json_chat, openai_json_chat):
                self.assertEqual(call("Return JSON", "one", model="fixture", api_key="SECRET"), obj)
                self.assertNotIn("SECRET", post.call_args.args[0])
                body = json.loads(post.call_args.kwargs["data"])
                self.assertEqual(body["response_format"], {"type": "json_object"})
                self.assertEqual(body["messages"][0]["content"], "Return JSON")
                if call == deepseek_json_chat:
                    self.assertEqual(body["temperature"], 0)
                    self.assertEqual(body["thinking"], {"type": "disabled"})
        gemini = {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]}
        with patch.object(transport(), "get", return_value=(200, json.dumps(gemini).encode(), None)) as post:
            self.assertEqual(gemini_json_chat("Return JSON", "one", model="fixture", api_key="SECRET"), obj)
            self.assertEqual(json.loads(post.call_args.kwargs["data"])["generationConfig"]["responseMimeType"], "application/json")

    def test_systematic_screen_rest_resume_survives_torn_tail_and_reordered_ledger(self):
        def response(system, user, **_):
            ids = re.findall(r"(?m)^\[(\d+)\]", user)
            self.assertEqual(len(ids), 1)
            self.assertNotIn("Items to score", system)
            return {"scores": [{"id": int(ids[0]), "score": 3, "facet": "meta_theory"}]}
        items = [{"title": "First study", "doi": "10.1000/first"}, {"title": "Second study", "doi": "10.1000/second"}]
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fixture"}), \
                patch.object(screen, "deepseek_json_chat", side_effect=response) as call:
            journal = Path(tmp) / "scores.jsonl"
            args = dict(mode="systematic", checkpoint=journal, workers=2, backend="deepseek", model="fixture")
            summary = screen.screen_records(items, "Forest science", **args)
            self.assertEqual(summary["screened_count"], 2)
            self.assertEqual(call.call_args_list[0].args[0], call.call_args_list[1].args[0])
            with journal.open("ab") as f:
                f.write(b'{"torn"')
            summary = screen.screen_records(items[::-1], "Forest science", **args)
            self.assertEqual(summary["resumed_count"], 2)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(len(journal.read_bytes().splitlines()), 2)
            self.assertTrue(all(r["semantic_score"] == 3 for r in items))

    def test_screen_stops_queue_on_billing_or_auth_failure(self):
        for status in (401, 402):
            with self.subTest(status=status), patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fixture"}), \
                    patch.object(screen, "deepseek_json_chat", side_effect=JSONChatError(status, "fixture")) as call:
                summary = screen.screen_records([{"title": str(i)} for i in range(50)], "Forest",
                                                mode="systematic", workers=1, backend="deepseek", model="fixture")
                self.assertEqual(summary["fatal_error"], f"fatal:HTTP {status}")
                self.assertEqual(call.call_count, 1)

    def test_quorum_counts_primary_and_rest_and_does_not_wait_for_hung_cli(self):
        frame = {"queries": [{"phrases": ["forest resilience"], "lang": "en", "bucket": "A"}]}
        begun, release = threading.Event(), threading.Event()
        def slow(*_, **__):
            begun.set()
            release.wait(4)
            return {"lineage": "grok", "status": "error"}
        def direct(*_, **__):
            self.assertTrue(begun.wait(1))
            return frame
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fixture", "XAI_API_KEY": ""}), \
                patch.object(framing, "recommended_io_workers", return_value=4), \
                patch.object(framing, "deepseek_json_chat", side_effect=direct) as api, \
                patch.object(framing, "run_grok_prompt", side_effect=slow):
            root = Path(tmp)
            primary, out = root / "primary.json", root / "plan.json"
            primary.write_text(json.dumps(frame), encoding="utf-8")
            start = time.monotonic()
            try:
                self.assertEqual(framing.main(["--online", "--privacy", "published", "--allow-agent", "--topic", "forest resilience", "--primary-frame", str(primary),
                                               "--lineages", "deepseek,grok", "--timeout", "4",
                                               "--deepseek-model", "a", "--grok-model", "b",
                                               "--quorum-wait", "0.05", "--out", str(out)]), 0)
                self.assertLess(time.monotonic() - start, 2)
                self.assertIn("quorum-skipped", out.read_text(encoding="utf-8"))
                api.assert_called_once()
            finally:
                release.set()
