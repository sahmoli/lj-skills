"""Offline regression coverage for the public acquisition pipeline."""
import contextlib
from email.message import Message
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "_shared"), str(ROOT / "lj-search/scripts")]

import book_leads
import discover_sources
import fetch_oa as fetch
import verify_pdf
import wayback_cdx
from _lj.policy import Denied
from acquisition_policy import circuit_key, classify_item_outcome, resolve_openrxiv_route
from attempt_ledger import AttemptLedger, merge_candidates
from pdf_facts import scan_stream
from retrieval_leads import load_leads
from transport import PublisherCircuitBreaker, StreamResult, Transport, host_policy
from test_fetch_v4_and_transcribe import make_pdf_bytes


DOI = "10.1234/example"
PAPER_TITLE = "Ecological Communities and Disturbance Recovery"
REPOSITORY = "https://zenodo.org/records/10/files/paper.pdf"
GRANT = ["--online", "--privacy", "published", "--email", "", "--workers", "1", "--no-jats-fallback"]


def event_rows(root):
    return [json.loads(line) for line in (root / "_acquisition/acquisition-events.jsonl").read_text("utf-8").splitlines()]


def fake_registries(url, **kwargs):
    parts = urlsplit(url)
    payloads = {
        "api.openalex.org": {"results": []},
        "api.semanticscholar.org": [None],
        "pmc.ncbi.nlm.nih.gov": {"records": []},
        "api.crossref.org": {"message": {"type": "journal-article"}},
        "api.openaire.eu": {"results": []},
        "api.archives-ouvertes.fr": {"response": {"docs": []}},
        "www.ebi.ac.uk": {"resultList": {"result": []}},
        "directory.doabooks.org": [],
        "library.oapen.org": [],
        "archive.org": {"response": {"docs": []}},
        "openlibrary.org": {"docs": []},
    }
    return 200, payloads[parts.hostname], None


class PipelineV5(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "out"
        self.manifest = self.root / "manifest.json"
        self.leads = self.root / "leads.json"
        self.log = io.StringIO()
        self.windows = contextlib.ExitStack()
        self.addCleanup(self.windows.close)
        for stream in (contextlib.redirect_stdout, contextlib.redirect_stderr):
            self.windows.enter_context(stream(self.log))
        self.windows.enter_context(patch.object(fetch, "apply_cpu_guard"))
        self.windows.enter_context(patch.object(fetch, "discover_title_twin_candidates", return_value=[]))
        self.windows.enter_context(patch.object(fetch, "openalex_quota_available", return_value=True))

    def run_fetch(self, *, retries=0, flags=(), options=None, client=None, registry=fake_registries):
        self.manifest.write_text(json.dumps([dict(doi=DOI, slug="fixture", title=PAPER_TITLE,
                                                 authors_year="Example 2023", **(options or {}))]), encoding="utf-8")
        client = client or Mock(download_stream=Mock(side_effect=AssertionError("unexpected download")))
        with patch.object(fetch, "http_get_json", side_effect=registry), patch.object(fetch, "transport", return_value=client):
            code = fetch.main(["--manifest", str(self.manifest), "--out-dir", str(self.out),
                               "--max-retries", str(retries), *GRANT, *flags])
        self.assertEqual(code, 0, self.log.getvalue())
        return json.loads((self.out / "_acquisition/acquisition-report.json").read_bytes())

    def write_leads(self, *rows):
        self.leads.write_text(json.dumps({"schema_version": "lj-retrieval-leads/v1", "privacy": "published", "leads": rows}), encoding="utf-8")

    def test_cshl_and_journal_articles_skip_openrxiv(self):
        lookup = Mock(side_effect=AssertionError("openRxiv request for journal article"))
        for doi in ("10.1101/SQB.1957.022.01.039", "10.1101/gad.123", "10.1101/gr.123", "10.1101/555555"):
            with self.subTest(doi=doi):
                metadata = {"type": "journal-article"} if doi.endswith("555555") else {}
                self.assertIsNone(resolve_openrxiv_route(doi, metadata, lookup))
                self.assertEqual(fetch.publisher_direct_oa_candidates(doi, metadata=metadata), [])
        lookup.assert_not_called()

    def test_openrxiv_uses_registry_host_and_official_api_without_guessing(self):
        biorxiv = "10.1101/2025.02.03.123456v2"
        lookup = Mock(return_value={"collection": [{"doi": "10.64898/2025.12.20.123", "server": "medrxiv"}]})
        route = resolve_openrxiv_route(biorxiv, {"landing_url": "https://www.biorxiv.org/content/fixture"}, lookup)
        self.assertEqual((route.server, route.version, route.jav_version), ("biorxiv", "submittedVersion", "AO"))
        self.assertIn(biorxiv, route.url)
        lookup.assert_not_called()
        route = resolve_openrxiv_route("10.64898/2025.12.20.123v1", lookup=lookup)
        self.assertEqual((route.server, route.version, route.jav_version), ("medrxiv", "submittedVersion", "AO"))
        self.assertTrue(lookup.call_args.args[0].endswith("/details/medrxiv/10.64898/2025.12.20.123"))
        self.assertIsNone(resolve_openrxiv_route(biorxiv, lookup=lambda _: {"collection": []}))

    def test_breaker_isolated_by_origin_and_service(self):
        breaker = PublisherCircuitBreaker(threshold=1)
        key = circuit_key("https://www.biorxiv.org/content/10.1101/123456.full.pdf", "publisher")
        breaker.record(key, 403)
        self.assertFalse(breaker.available(key))
        self.assertTrue(breaker.available(circuit_key("https://www.medrxiv.org/content/10.1101/123456.full.pdf", "publisher")))
        self.assertTrue(breaker.available((key[0], "tdm")))
        self.assertTrue(breaker.available("10.1101"))

    def test_publisher_denial_and_auxiliary_degradation_are_independent(self):
        for denial in ("paywall-html", "waf-html"):
            row = classify_item_outcome([("api.fatcat.wiki", "failed", 0), ("api.semanticscholar.org", "quota_exhausted", 429)],
                                        publisher_denial=denial)
            self.assertTrue(row["wanted"])
            self.assertFalse(row["retry_pending"])
            self.assertEqual(len(row["degraded_sources"]), 2)

    def test_core_outage_is_pending_across_runs_and_lineage_counts_once(self):
        for _ in range(2):
            report = self.run_fetch(registry=lambda *a, **k: (503, None, "fixture"))
            self.assertEqual(report["summary"]["wanted"], 0)
            self.assertEqual(report["retry_pending"][0]["discovery_coverage"], "insufficient")
        covered = classify_item_outcome([("api.openalex.org", "failed", 503),
                                         ("api.unpaywall.org", "valid_empty", 200)])
        self.assertEqual(covered["discovery_coverage"], "adequate")
        self.assertEqual(covered["access_state"], "no_oa_found")

    def test_paywall_and_retryable_repository_are_both_reported(self):
        publisher = "https://link.springer.com/article/example"

        def stream(url, **kwargs):
            return StreamResult(503 if url == REPOSITORY else 401, url, Message(),
                                preview=b"Access through your institution" if url == publisher else b"")

        self.write_leads(dict(doi=DOI, url=REPOSITORY, source_kind="open_archive"))
        report = self.run_fetch(options=dict(known_oa_url=publisher), flags=["--leads", str(self.leads)],
                                client=Mock(download_stream=Mock(side_effect=stream)))
        row = report["wanted"][0]
        self.assertTrue(row["retry_pending"])
        self.assertEqual(row["access_state"], "publisher_paywall")
        self.assertEqual(report["retry_pending"][0]["doi"], DOI)

    def test_retry_counts_retry_after_and_terminal_denials(self):
        for idx, (cap, status, body, count) in enumerate(((0, 503, b"", 1), (2, 503, b"", 3),
                (2, 429, b"", 3), (2, 403, b"", 1), (2, 404, b"", 1),
                (2, 503, b"cf-mitigated: challenge", 1), (2, 503, b"purchase pdf", 1))):
            with self.subTest(cap=cap, status=status, body=body):
                self.out = self.root / f"out-{idx}"
                headers = Message()
                headers["Retry-After"] = "2"
                client = Mock(download_stream=Mock(return_value=StreamResult(status, REPOSITORY, headers, preview=body)))
                with patch.object(fetch.time, "sleep") as sleep:
                    self.run_fetch(options=dict(known_oa_url=REPOSITORY), retries=cap, client=client)
                self.assertEqual(client.download_stream.call_count, count)
                self.assertEqual([call.args[0] for call in sleep.call_args_list], [2] * (count - 1))
                attempts = [r for r in event_rows(self.out) if r["operation"] == "download"]
                self.assertEqual([r["attempt"] for r in attempts], list(range(1, count + 1)))

    def test_missing_hunters_fail_locally_for_all_aliases(self):
        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": ""}), patch("cli_runner.resolve_opencode_bin", return_value=None), \
                patch.object(fetch, "http_get_json") as network, patch("socket.getaddrinfo") as dns:
            for name in ("deepseek", "deepseek-api", "deepseek-deep", "opencode"):
                self.assertEqual(fetch.main(["--doi", DOI, "--out-dir", str(self.out), *GRANT,
                                            "--allow-agent", "--hunter", name]), 2)
            network.assert_not_called()
            dns.assert_not_called()
            self.assertFalse(self.out.exists())
        self.assertIn("DEEPSEEK_API_KEY", self.log.getvalue())
        self.assertIn("OpenCode executable", self.log.getvalue())

    def test_lead_schema_and_public_ip_rechecked_on_redirect(self):
        invalid = [dict(url="file:///fixture.pdf"), dict(url="http://127.0.0.1/paper.pdf"),
                   dict(url="http://169.254.169.254/"), dict(url="http://[::1]/"),
                   dict(url="https://user:password@example.org/file"), dict(url="https://scholar.google.com/foo"),
                   dict(url=REPOSITORY, headers={"Authorization": "fixture"}), dict(url=REPOSITORY, instructions="fixture")]
        for row in invalid:
            self.write_leads(dict(doi=DOI, **row))
            with self.assertRaises(Denied):
                load_leads(self.leads, fetch.is_unsafe_or_forbidden_url)
        self.write_leads(dict(doi=DOI, url="https://www.academia.edu/work?token=fixture"))
        report = self.run_fetch(flags=["--leads", str(self.leads)])
        self.assertEqual(report["wanted"][0]["handoff"]["browser_only_leads"][0]["url"], "https://www.academia.edu/work")

        client = Transport()
        headers = Message()
        headers["Location"] = "https://private.example.org/paper.pdf"
        dns = lambda host, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (
            "10.0.0.1" if host == "private.example.org" else "93.184.215.14", 443))]
        with patch("socket.getaddrinfo", side_effect=dns), patch.object(client, "_stream_response") as request:
            request.return_value = contextlib.nullcontext((302, headers, io.BytesIO()))
            response = client.download_stream(REPOSITORY, strict_public=True, url_validator=fetch._untrusted_live_url)
        self.assertEqual(response.error, "forbidden-redirect")
        self.assertEqual(request.call_count, 1)

    def test_manifest_retains_closed_locations_and_the_preprint_identity(self):
        preprint_doi = "10.1101/123456"
        closed = {"pdf_url": "https://publisher.example.org/article.pdf", "is_oa": False,
                  "landing_page_url": "https://publisher.example.org/article", "doi": DOI,
                  "version": "publishedVersion", "source": {"type": "journal"}}
        preprint = {"pdf_url": "https://biorxiv.org/content/123456.full.pdf", "is_oa": True,
                    "version": "submittedVersion", "source": {"type": "repository"}}
        record = discover_sources._openalex_to_record({"doi": preprint_doi, "type": "preprint",
            "locations": [closed, preprint], "best_oa_location": preprint}, "fixture")
        self.assertEqual(record["all_locations"], [closed, preprint])
        self.assertEqual([row["url"] for row in record["oa_urls"]], [preprint["pdf_url"]])
        paper = discover_sources.build_fetch_manifest([record])["papers"][0]
        self.assertEqual(paper["doi"], DOI)
        self.assertNotIn("oa_urls", paper["discovery_hints"])
        self.assertEqual(paper["availability_state"], "oa_pdf_direct")
        leads = {row["url"]: row for row in paper["retrieval_leads"]}
        self.assertEqual(leads[preprint["pdf_url"]]["source_doi"], preprint_doi)
        self.assertEqual(leads[preprint["pdf_url"]]["version_hint"], "submittedVersion")
        self.assertEqual(leads[closed["pdf_url"]]["source_doi"], DOI)
        self.assertFalse(leads[closed["pdf_url"]]["is_oa"])
        record["title"] = PAPER_TITLE
        vor = dict(doi=DOI, work_type="article", title=PAPER_TITLE)
        merged = discover_sources.build_fetch_manifest(discover_sources.deduplicate([record, vor]))["papers"][0]
        self.assertEqual(merged["known_oa_url"], "")
        self.assertIn(preprint_doi, {lead["source_doi"] for lead in merged["retrieval_leads"]})

    def test_scans_and_metadata_only_doi_remain_in_review(self):
        pdf = self.root / "paper.pdf"
        visible = PAPER_TITLE + "\nExample 1957\n" + "Abstract and empirical results from the study.\n" * 10
        pdf.write_bytes(make_pdf_bytes([visible]))
        original = verify_pdf.extract_pdf_head_info(pdf)
        for metadata in [[], [DOI]]:
            with patch.object(verify_pdf, "extract_pdf_head_info", return_value={**original, "metadata_dois": metadata}):
                result = verify_pdf.validate(pdf, title=PAPER_TITLE, doi=DOI, authors_year="Example 1957")
            self.assertEqual(result["status"], "needs-review")
            self.assertFalse(result["doi_found"])
            self.assertEqual(result["review_priority"], "high_confidence_match")
            self.assertEqual(result["metadata_dois"], metadata)
            if metadata:
                self.assertIn("metadata-only-doi", result["reason"])

    def test_proofs_with_visible_doi_have_separate_version_diagnostics(self):
        pdf = self.root / "proof.pdf"
        for marker in ("UNCORRECTED PROOF", "CORRECTED PROOF", "Journal Pre-proof", "GALLEY PROOF", "Author Query Form"):
            text = f"{PAPER_TITLE}\n{DOI}\n{marker}\n" + "Example 2023 Abstract and ecological sampling data. " * 10
            pdf.write_bytes(make_pdf_bytes([text]))
            result = verify_pdf.validate(pdf, title=PAPER_TITLE, doi=DOI, authors_year="Example 2023")
            self.assertTrue(result["doi_found"])
            self.assertEqual((result["jav_version"], result["coar_version"]), ("PF", "P"))
            self.assertFalse(result["citation_ready"])
            if marker == "Author Query Form":
                self.assertEqual(result["role_warning"], "contains_author_query_form")

    def test_interruption_preserves_ledger_and_local_resume_does_not_duplicate(self):
        raw = self.paper_pdf()
        client = Mock(download_stream=Mock(side_effect=lambda url, **kw: self.pdf_response(url, raw, **kw)))
        options = dict(known_oa_url=REPOSITORY)
        with patch.object(fetch, "_validate_local_pdf", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_fetch(options=options, client=client)
        old = event_rows(self.out)
        self.assertTrue(old)
        self.assertFalse(list(self.out.glob("*.pdf")))
        self.run_fetch(options=options, client=client)
        report = self.run_fetch(options=options, client=client)
        self.assertEqual(client.download_stream.call_count, 2)
        self.assertEqual(report["summary"]["existing_verified"], 1)
        self.assertEqual(len(list(self.out.glob("*.pdf"))), 1)
        self.assertEqual(event_rows(self.out)[:len(old)], old)
        self.assertEqual(len(set(row["run_id"] for row in event_rows(self.out))), 3)

    def test_wayback_off_is_default_with_zero_archive_requests(self):
        client = Mock(download_stream=Mock(return_value=StreamResult(404, REPOSITORY, Message())))
        report = self.run_fetch(options=dict(known_oa_url=REPOSITORY), client=client)
        self.assertEqual(client.download_stream.call_count, 1)
        self.assertEqual(report["wanted"][0]["handoff"]["wayback_leads"], [])

    def test_wayback_query_filters_raw_url_and_provenance(self):
        for url in ("https://www.sciencedirect.com/paper.pdf", REPOSITORY + "?X-Amz-Signature=fixture"):
            self.assertFalse(wayback_cdx.eligible(dict(url=url, source_api="external-lead", source_kind="open_archive"), 404, "not-found"))
        for status, outcome in [(403, "waf-html"), (401, "paywall-html"), (451, "landing-html"), (404, "paywall-html")]:
            self.assertFalse(wayback_cdx.eligible(dict(url=REPOSITORY), status, outcome))
        timestamp = "20260102030405"
        archived = f"https://web.archive.org/web/{timestamp}id_/{REPOSITORY}"
        raw = self.paper_pdf()

        def stream(url, **kwargs):
            if url == REPOSITORY:
                return StreamResult(410, url, Message())
            if "/cdx/search/cdx" in url:
                query = parse_qs(urlsplit(url).query)
                self.assertEqual(query["limit"], ["-5"])
                self.assertEqual(query["filter"], ["statuscode:200", "mimetype:application/pdf"])
                self.assertTrue(kwargs["strict_public"])
                payload = [["timestamp", "original", "mimetype", "statuscode", "digest"],
                           [timestamp, REPOSITORY, "application/pdf", "200", "ABCDEF"]]
                return StreamResult(200, url, Message(), preview=json.dumps(payload).encode())
            self.assertEqual(url, archived)
            self.assertFalse(kwargs["url_validator"]("https://zenodo.org/reopened.pdf"))
            return self.pdf_response(url, raw, **kwargs)

        self.assertGreaterEqual(host_policy("web.archive.org")[1], 1.5)
        client = Mock(download_stream=Mock(side_effect=stream))
        report = self.run_fetch(options=dict(known_oa_url=REPOSITORY), flags=["--wayback", "leads"], client=client)
        self.assertEqual(client.download_stream.call_count, 2)
        self.assertEqual(report["wanted"][0]["handoff"]["wayback_leads"][0]["archive_url"], archived)
        report = self.run_fetch(options=dict(known_oa_url=REPOSITORY), flags=["--wayback", "verified-oa"], client=client)
        artifact = report["fetched"][0]
        self.assertEqual(artifact["wayback_original_url"], REPOSITORY)
        self.assertEqual(artifact["wayback_timestamp"], timestamp)
        self.assertEqual(artifact["wayback_archive_url"], archived)
        self.assertEqual(artifact["artifact_sha256"], artifact["sha256"])
        verification = next(row for row in reversed(event_rows(self.out)) if row["operation"] == "verify_pdf")
        self.assertEqual(verification["wayback_archive_url"], archived)
        self.assertEqual(verification["artifact_sha256"], artifact["sha256"])

    def test_book_catalog_state_and_full_pdf_verification(self):
        def registries(url, **kwargs):
            if "advancedsearch" in url:
                return 200, {"response": {"docs": [{"identifier": "edition1", "title": PAPER_TITLE,
                                                      "creator": "A. Example", "lending___status": "available"}]}}, None
            if "/metadata/" in url:
                raise AssertionError("borrow-only edition reached download metadata")
            return fake_registries(url, **kwargs)

        args = dict(title=PAPER_TITLE, author="Example", isbn="0-306-40615-2")
        self.assertEqual(book_leads.normalize_isbn(args["isbn"]), "9780306406157")
        book = book_leads.find_book_leads(args, registries)
        self.assertEqual(book["state"], "borrow_required")
        self.assertIn("edition1", book["routes"]["ia_borrow_url"])
        report = self.run_fetch(options=dict(kind="book"), registry=registries)
        self.assertEqual(report["wanted"][0]["book"]["state"], "borrow_required")
        self.assertEqual(book_leads.ia_book_state({"preview_only": True}), "preview_only")
        denied_book = book_leads.find_book_leads({**args, "publisher_url": "https://publisher.example.org/book"}, fake_registries)
        self.assertEqual(denied_book["state"], "institutional_or_purchase_required")
        self.assertEqual(book_leads.find_book_leads(args, fake_registries)["state"], "user_action_required")
        raw = self.paper_pdf(pages=20)
        client = Mock(download_stream=Mock(side_effect=lambda url, **kw: self.pdf_response(url, raw, **kw)))
        report = self.run_fetch(options=dict(kind="book", known_oa_url=REPOSITORY), client=client)
        self.assertEqual(report["fetched"][0]["book"]["state"], "verified_open_book")

    def test_auxiliary_outage_prevents_false_negative(self):
        healthy = [("api.openalex.org", "valid_empty", 200), ("api.unpaywall.org", "disabled", 0)]
        available = classify_item_outcome(healthy)
        self.assertTrue(available["wanted"])
        self.assertFalse(available["retry_pending"])
        self.assertEqual(available["access_state"], "no_oa_found")
        unresolved = classify_item_outcome(healthy + [("api.openaire.eu", "failed", 503)])
        self.assertFalse(unresolved["wanted"])
        self.assertTrue(unresolved["retry_pending"])

    def test_candidate_normalization_and_event_redaction(self):
        candidates = []
        merge_candidates(candidates, [{"url": "https://ZENODO.ORG:443/file#page=1", "source_api": "a"},
                                      {"url": "https://zenodo.org/file", "source_api": "b"}])
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["discovered_by"], ["a", "b"])
        ledger = AttemptLedger(self.root / "events.jsonl")
        ledger.append(item_key=DOI, phase="test", source="repo", operation="download",
                      url=REPOSITORY + "?access-token=fixture-private", outcome="ok")
        event = json.loads(ledger.path.read_bytes())
        self.assertEqual(event["url_redacted"], REPOSITORY)
        self.assertEqual(event["schema"], "lj-acquisition-event/v1")

    @staticmethod
    def paper_pdf(pages=1):
        text = f"{PAPER_TITLE}\n{DOI}\nExample 2023\n" + "Abstract and ecological sampling data. " * 10
        return make_pdf_bytes([text] + ["Chapter results and discussion"] * (pages - 1))

    @staticmethod
    def pdf_response(url, raw, dest_path, **kwargs):
        Path(dest_path).write_bytes(raw)
        return StreamResult(200, url, Message(), scan_stream(io.BytesIO(raw)), raw[:200])


if __name__ == "__main__":
    unittest.main()
