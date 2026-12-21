"""Offline regression coverage for the public acquisition pipeline."""
import contextlib
import copy
import datetime as dt
from email.message import Message
import io
import itertools
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
import urllib.request
from urllib.response import addinfourl

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "_shared"), str(ROOT / "lj-search/scripts"), str(ROOT / "lj-fetch/scripts")]

import book_leads
import discover_sources
import fetch_oa as fetch
import verify_pdf
import wayback_cdx
from _lj.policy import Denied
from acquisition_policy import circuit_key, classify_item_outcome, resolve_openrxiv_route
from attempt_ledger import AttemptLedger, candidate_id, merge_candidates
from pdf_facts import scan_stream
from retrieval_leads import load_leads
from transport import (PooledHTTP, PooledHTTPS, PublisherCircuitBreaker, SafeRedirect, StreamResult,
                       Transport, host_policy, public_ip_address)
from test_fetch_v4_and_transcribe import make_pdf_bytes


DOI = "10.1234/example"
PAPER_TITLE = "Ecological Communities and Disturbance Recovery"
REPOSITORY = "https://zenodo.org/records/10/files/paper.pdf"
GRANT = ["--online", "--privacy", "published", "--email", "", "--workers", "1", "--no-jats-fallback"]
DELIMITED_HEADINGS = (
    "1 | INTRODUCTION", "1. | INTRODUCTION", "1 | I N T R O D U C T I O N", "I | B A C K G R O U N D",
    "1 - Introduction", "I / Background", "1] Introduction", "II: Methods", "1 \u2013 Introduction",
    "1 \u2014 Background", "I | M A T E R I A L S  A N D  M E T H O D S",
)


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
        row = {"doi": DOI, "slug": "fixture", "title": PAPER_TITLE, "authors_year": "Example 2023", **(options or {})}
        self.manifest.write_text(json.dumps([row]), encoding="utf-8")
        client = client or Mock(download_stream=Mock(side_effect=AssertionError("unexpected download")))
        registry_patch = contextlib.nullcontext() if registry is None else patch.object(fetch, "http_get_json", side_effect=registry)
        with registry_patch, patch.object(fetch, "transport", return_value=client):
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
        vor = dict(doi=DOI, work_type="article", title=PAPER_TITLE, routes=["fixture-vor"])
        signatures = []
        for ordered in ([record, vor], [vor, record]):
            merged = discover_sources.build_fetch_manifest(discover_sources.deduplicate(copy.deepcopy(ordered)))["papers"][0]
            self.assertEqual(merged["known_oa_url"], "")
            self.assertEqual(merged["doi"], DOI)
            self.assertEqual({lead["source_doi"] for lead in merged["retrieval_leads"] if lead["url"] == preprint["pdf_url"]},
                             {preprint_doi})
            signatures.append(merged["retrieval_leads"])
        self.assertEqual(signatures[0], signatures[1])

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
        self.assertEqual(report["fetched"][0]["book"]["state"], "rights_unknown")
        self.assertFalse(report["fetched"][0]["open_access"])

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

    def test_site_local_and_mapped_ip_denied_on_entry_and_redirect(self):
        for address in ("fec0::1", "::ffff:127.0.0.1", "::ffff:169.254.169.254"):
            with self.subTest(address=address):
                self.assertFalse(public_ip_address(address))
                self.assertFalse(fetch._untrusted_live_url(f"https://[{address}]/paper.pdf"))
                self.assertTrue(fetch.is_unsafe_or_forbidden_url(f"https://[{address}]/paper.pdf"))
        self.assertTrue(public_ip_address("::ffff:93.184.215.14"))
        client = Transport()
        public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))
        private = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fec0::1", 443, 0, 0))
        with patch("socket.getaddrinfo", return_value=[public, private]), patch.object(client, "_stream_response") as wire:
            result = client.download_stream(REPOSITORY, url_validator=fetch._untrusted_live_url, strict_public=True)
        self.assertEqual(result.error, "forbidden-redirect")
        wire.assert_not_called()
        redirect = Message()
        redirect["Location"] = "https://[fec0::1]/paper.pdf"
        with patch("socket.getaddrinfo", return_value=[public]) as dns, patch.object(client, "_stream_response",
                return_value=contextlib.nullcontext((302, redirect, io.BytesIO()))) as wire:
            result = client.download_stream(REPOSITORY, url_validator=fetch._untrusted_live_url, strict_public=True)
        self.assertEqual(result.error, "forbidden-redirect")
        self.assertEqual(wire.call_count, 1)
        self.assertEqual(dns.call_count, 1)

    def test_unknown_hosts_and_tokenized_repository_paths_get_no_archive_requests(self):
        cases = ("https://www.thieme-connect.com/paper.pdf", "https://other-repository.example.org/paper.pdf",
                 REPOSITORY + ";j%73essionid=fixture", REPOSITORY.replace("/files/", "/access%255Ftoken/fixture/"))
        self.write_leads(*(dict(doi=DOI, url=url, source_kind="open_archive") for url in cases))
        client = Mock(download_stream=Mock(side_effect=lambda url, **kw: StreamResult(
            404 if url in cases[:2] else 410, url, Message())))
        report = self.run_fetch(client=client, flags=["--leads", str(self.leads), "--wayback", "verified-oa"])
        self.assertEqual([call.args[0] for call in client.download_stream.call_args_list], list(cases))
        self.assertFalse(report["wanted"][0]["handoff"]["wayback_leads"])

    def test_url_credentials_are_absent_from_every_persisted_output(self):
        marker = "synthetic-auth-marker"
        urls = [REPOSITORY + "?auth=" + marker,
                REPOSITORY + ";j%73essionid=" + marker,
                REPOSITORY.replace("paper.pdf", f"access%255ftoken/{marker}/review.pdf")]
        self.write_leads(*(dict(doi=DOI, url=url) for url in urls))
        raw = self.paper_pdf()
        client = Mock(download_stream=Mock(side_effect=lambda url, **kw: self.pdf_response(url, raw, **kw)))
        verdict = {"status": "needs-review", "reason": "fixture", "sha256": scan_stream(io.BytesIO(raw)).sha256, "pages": 1}
        wanted = self.root / "wanted.md"
        with patch.object(fetch, "_validate_local_pdf", side_effect=[
            verdict, {**verdict, "status": "verified-si"}, {**verdict, "status": "verified-review"},
        ]):
            report = self.run_fetch(client=client, flags=["--leads", str(self.leads), "--wanted-out", str(wanted)])
        self.assertEqual(report["needs_review"][0]["source_url"], REPOSITORY)
        self.assertEqual(report["si_saved"][0]["source_url"], "")
        self.assertEqual(report["review_saved"][0]["source_url"], "")
        for path in [wanted, *self.out.rglob("*.json"), *self.out.rglob("*.jsonl")]:
            self.assertNotIn(marker, path.read_text("utf-8"), path.name)

    def test_regional_google_scholar_blocks_first_hop_redirect_and_extracted_url(self):
        client = Transport()
        scholar = "https://scholar.google.co.uk/scholar"
        headers = Message()
        headers["Location"] = scholar
        for host in ("scholar.google.co.uk", "scholar.google.com.hk", "scholar.google.de", "scholar.google.fr",
                     "scholar.google.co.jp"):
            self.assertFalse(fetch._untrusted_live_url(f"https://{host}/scholar"))
        with patch.object(client, "_stream_response", return_value=contextlib.nullcontext((302, headers, io.BytesIO()))) as wire, \
                patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]):
            self.assertEqual(client.download_stream(scholar, strict_public=True).error, "forbidden-redirect")
            wire.assert_not_called()
            self.assertEqual(client.download_stream(REPOSITORY, strict_public=True).error, "forbidden-redirect")
        self.assertEqual(wire.call_count, 1)
        self.assertEqual(fetch.extract_pdf_links_from_html(f'<a href="{scholar}/paper.pdf">PDF</a>', REPOSITORY), [])
        fake_client = Mock(download_stream=Mock(side_effect=AssertionError("Scholar connected")))
        self.run_fetch(client=fake_client, options={"known_oa_url": scholar})
        fake_client.download_stream.assert_not_called()

    def test_metadata_waf_body_or_header_stops_single_owner_retries(self):
        for cap, marker, count in [(2, "header", 1), (2, "body", 1), (0, "", 1), (2, "", 3)]:
            with self.subTest(cap=cap, marker=marker):
                client = Transport()
                headers = Message()
                headers["Retry-After"] = "1"
                if marker == "header":
                    headers["CF-Mitigated"] = "challenge"
                body = b"Just a moment... challenge-platform" if marker == "body" else b"temporary outage"
                url = "https://registry.example.org/metadata"

                def error(*args, **kwargs):
                    raise HTTPError(url, 503, "fixture", headers, io.BytesIO(body))

                fetch._probe_state.run = (cap, None, "fixture", "fixture")
                try:
                    with patch.object(client.opener, "open", side_effect=error) as request, \
                            patch.object(fetch, "transport", return_value=client), \
                            patch.object(fetch, "metadata_get", side_effect=lambda tag, url, headers, call, **kw: call()), \
                            patch.object(fetch.time, "sleep"):
                        status, _, outcome = fetch.http_get_json(url)
                    self.assertEqual(status, 503)
                    self.assertEqual(request.call_count, count)
                    if marker:
                        self.assertEqual(outcome, "waf-html")
                finally:
                    fetch._probe_state.__dict__.clear()

    def test_retry_after_survives_resume_for_candidate_and_batched_metadata(self):
        now = dt.datetime(2026, 12, 21, tzinfo=dt.timezone.utc)
        headers = Message()
        headers["Retry-After"] = "3600"
        other = "https://osf.io/fixture.pdf"
        self.write_leads(dict(doi=DOI, url=REPOSITORY), dict(doi=DOI, url=other))
        client = Mock(download_stream=Mock(side_effect=lambda url, **kw: StreamResult(
            503 if url == REPOSITORY else 404, url, headers)))

        def metadata(url, *, response_headers, **kwargs):
            if urlsplit(url).hostname == "api.openalex.org":
                response_headers["retry-after"] = "3600"
                return 503, None, "deferred"
            status, payload, error = fake_registries(url)
            return status, json.dumps(payload).encode(), error

        client.get.side_effect = metadata
        with patch.object(fetch, "next_retry_iso", side_effect=lambda delay: (now + dt.timedelta(seconds=delay)).isoformat()), \
                patch.object(fetch, "metadata_get", side_effect=lambda tag, url, headers, call, **kw: call()):
            for _ in range(2):
                report = self.run_fetch(client=client, registry=None, flags=["--leads", str(self.leads)])
                self.assertEqual(report["retry_pending"][0]["next_retry_at"], "2026-12-21T01:00:00+00:00")
            self.assertEqual([call.args[0] for call in client.download_stream.call_args_list].count(REPOSITORY), 1)
            self.assertEqual([call.args[0] for call in client.download_stream.call_args_list].count(other), 2)
            self.assertEqual(sum(urlsplit(call.args[0]).hostname == "api.openalex.org" for call in client.get.call_args_list), 1)
            state = json.loads((self.out / "_acquisition/fetch-state.json").read_bytes())
            self.assertEqual(len(state["cooldowns"]), 2)
            now += dt.timedelta(hours=2)
            self.run_fetch(client=client, registry=None, flags=["--leads", str(self.leads)])
        self.assertEqual([call.args[0] for call in client.download_stream.call_args_list].count(REPOSITORY), 2)
        self.assertEqual(sum(urlsplit(call.args[0]).hostname == "api.openalex.org" for call in client.get.call_args_list), 2)

    def test_repository_waf_does_not_override_core_outage(self):
        client = Mock(download_stream=Mock(return_value=StreamResult(403, REPOSITORY, Message())))
        report = self.run_fetch(client=client, options={"known_oa_url": REPOSITORY},
                                registry=lambda *a, **k: (503, None, "fixture"))
        self.assertEqual(report["wanted"], [])
        row = report["retry_pending"][0]
        self.assertEqual(row["discovery_coverage"], "insufficient")
        self.assertEqual(row["handoff"]["waf_urls"], [REPOSITORY])
        self.assertTrue(any(obs["outcome"] == "repository_waf" for obs in row["source_observations"]))

    def test_body_and_second_page_ocr_doi_are_observations_only(self):
        pdf = self.root / "citation.pdf"
        body = f"{PAPER_TITLE}\nExample 2023\nAbstract\n" + "Ecological observations from the field study.\n" * 30
        pdf.write_bytes(make_pdf_bytes([body + f"For earlier results see {DOI} in the cited study."]))
        verdict = verify_pdf.validate(pdf, title=PAPER_TITLE, doi=DOI, authors_year="Example 2023")
        self.assertIn(DOI, verdict["detected_dois"])
        self.assertEqual(verdict["header_dois"], [])
        self.assertEqual(verdict["status"], "needs-review")

        import pymupdf
        doc = pymupdf.open()
        doc.new_page()
        page = doc.new_page()
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 30, 30), 0)
        pixmap.clear_with(255)
        page.insert_image(pymupdf.Rect(0, 0, 50, 50), pixmap=pixmap)
        scan = self.root / "scan.pdf"
        doc.save(scan)
        doc.close()
        ocr = Mock(return_value=([(None, f"{PAPER_TITLE}\nExample 2023\n{DOI}\n" + body)], 0))
        with patch.object(verify_pdf, "get_shared_rapidocr", return_value=ocr):
            verdict = verify_pdf.validate(scan, title=PAPER_TITLE, doi=DOI, authors_year="Example 2023", min_bytes=0)
        ocr.assert_called_once()
        self.assertIn(DOI, verdict["detected_dois"])
        self.assertEqual(verdict["header_dois"], [])
        self.assertEqual(verdict["status"], "needs-review")

    def test_four_page_query_form_and_visible_versions_override_candidate_version(self):
        first = f"{PAPER_TITLE}\n{DOI}\nExample 2023\n" + "Detailed ecological results.\n" * 7
        raw = make_pdf_bytes([first, "Methods", "Results", "Author Query Form"])
        client = Mock(download_stream=Mock(side_effect=lambda url, **kw: self.pdf_response(url, raw, **kw)))
        options = {"discovery_hints": {"oa_urls": [{"url": REPOSITORY, "version": "publishedVersion"}]}}
        for label, jav, coar, version in [("query form", "PF", "P", "proof"),
                                          ("Preprint", "AO", "AO", "submittedVersion"),
                                          ("Accepted Manuscript", "AM", "AM", "acceptedVersion")]:
            self.out = self.root / f"out-{jav}"
            if jav != "PF":
                raw = make_pdf_bytes([label + "\n" + first])
            report = self.run_fetch(client=client, options=options)
            record = report["fetched"][0]
            self.assertEqual(record["version"], version)
            diagnostic = record["verification"]
            self.assertEqual((diagnostic["jav_version"], diagnostic["coar_version"]), (jav, coar))
            if jav == "PF":
                self.assertEqual(diagnostic["role_warning"], "contains_author_query_form")
                self.assertFalse(diagnostic["citation_ready"])

    def test_wayback_pins_timestamp_and_keeps_multiple_review_snapshots(self):
        timestamps = ("20260103030405", "20260102030405", "20260101030405")
        replay = [f"https://web.archive.org/web/{ts}id_/{REPOSITORY}" for ts in timestamps]
        original = f"{PAPER_TITLE}\nExample 2023\n" + "Detailed ecological observations.\n" * 10
        pdfs = [make_pdf_bytes([original + variant]) for variant in ("Version one", "Version two")] + [self.paper_pdf()]

        def stream(url, **kwargs):
            if url == REPOSITORY:
                return StreamResult(404, url, Message())
            if "/cdx/search/cdx" in url:
                payload = [["timestamp", "original", "mimetype", "statuscode", "digest"], *(
                    [ts, REPOSITORY, "application/pdf", "200", "FIXTURE"] for ts in timestamps)]
                return StreamResult(200, url, Message(), preview=json.dumps(payload).encode())
            index = replay.index(url)
            allowed = kwargs["url_validator"]
            self.assertTrue(allowed(url))
            self.assertFalse(allowed(replay[(index + 1) % len(replay)]))
            self.assertFalse(allowed("https://zenodo.org/live.pdf"))
            return self.pdf_response(url, pdfs[index], **kwargs)

        client = Mock(download_stream=Mock(side_effect=stream))
        report = self.run_fetch(client=client, options={"known_oa_url": REPOSITORY}, flags=["--wayback", "verified-oa"])
        self.assertEqual(report["fetched"][0]["wayback_timestamp"], timestamps[-1])
        self.assertEqual(len(report["needs_review"]), 2)
        self.assertEqual(len(list((self.out / "_needs_review").glob("*.pdf"))), 2)
        self.assertEqual([call.args[0] for call in client.download_stream.call_args_list][-3:], replay)

    def test_book_open_rights_bound_to_catalogue_edition_and_artifact(self):
        ia_pdf = "https://archive.org/download/open-edition/open.pdf"
        open_license = "https://creativecommons.org/licenses/by/4.0/"

        def registries(url, **kwargs):
            if urlsplit(url).path == "/advancedsearch.php":
                return 200, {"response": {"docs": [{"identifier": "open-edition", "title": PAPER_TITLE,
                    "creator": "A. Example", "isbn": "9780306406157"}]}}, None
            if urlsplit(url).path == "/metadata/open-edition":
                return 200, {"metadata": {"licenseurl": open_license}, "files": [{"name": "open.pdf"}]}, None
            return fake_registries(url, **kwargs)

        raw = self.paper_pdf(pages=20)
        client = Mock(download_stream=Mock(side_effect=lambda url, **kw: self.pdf_response(url, raw, **kw)))
        opts = {"kind": "book", "isbn": "9780306406157", "year": 2023}
        report = self.run_fetch(client=client, options=opts, registry=registries)
        rec = report["fetched"][0]
        self.assertEqual(rec["source_url"], ia_pdf)
        self.assertEqual(rec["book"]["state"], "verified_open_book")
        self.assertEqual(rec["book_rights"]["license"], open_license)
        self.assertEqual(rec["book_rights"]["edition"]["isbn"], opts["isbn"])
        self.assertEqual(rec["book_rights"]["artifact_sha256"], rec["sha256"])
        local = self.run_fetch(options=opts)
        self.assertEqual(local["existing"][0]["book"]["state"], "verified_open_book")
        self.assertIsNone(book_leads.matching_book_rights({"doi": DOI, "title": PAPER_TITLE,
            "authors_year": "Example 2023", **opts, "isbn": "9780261103573"}, rec["sha256"], rec))
        local_path = self.out / "fixture.pdf"
        local_path.write_bytes(self.paper_pdf(pages=21))
        replaced = self.run_fetch(options=opts)
        self.assertFalse(replaced["existing"][0]["open_access"])
        self.assertEqual(replaced["existing"][0]["book"]["state"], "rights_unknown")

    def test_gbk_and_cp1252_consoles_keep_utf8_acquisition_reports(self):
        for encoding in ("gbk", "cp1252", "utf-8"):
            self.out = self.root / encoding
            client = Mock(download_stream=Mock(return_value=StreamResult(404, REPOSITORY, Message())))
            raw = io.BytesIO()
            with io.TextIOWrapper(raw, encoding=encoding, errors="strict") as stream, \
                    contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                report = self.run_fetch(client=client, options={"slug": "Łukasz", "known_oa_url": REPOSITORY})
                stream.flush()
                self.assertIn("Łukasz" if encoding == "utf-8" else r"\u0141ukasz", raw.getvalue().decode(encoding))
            self.assertEqual(report["wanted"][0]["slug"], "Łukasz")
            self.assertIn("Łukasz".encode(), (self.out / "_acquisition/acquisition-report.json").read_bytes())

    def test_first_run_and_cached_xml_and_pdf_share_state_and_verification_events(self):
        jats = f"""<article><front><article-meta><article-id pub-id-type="doi">{DOI}</article-id>
          </article-meta></front><body><sec><title>Results</title><p>Verified text.</p></sec></body></article>""".encode()
        tei = f"""<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader><fileDesc><titleStmt>
          <title>{PAPER_TITLE}</title><author><persName><surname>Example</surname></persName></author></titleStmt>
          <sourceDesc><biblStruct><analytic><title>{PAPER_TITLE}</title><idno type="DOI">{DOI}</idno>
          <author><persName><surname>Example</surname></persName></author></analytic></biblStruct></sourceDesc>
          </fileDesc></teiHeader><text><body><div><head>Results</head><p>Verified text.</p></div></body></text></TEI>""".encode()
        opts = {"discovery_hints": {"openalex_id": "W100", "has_content": {"grobid_xml": True}}}
        raw = self.paper_pdf()
        for state, saved, flags, options in (
            ("verified_main", "fetched", [], {"known_oa_url": REPOSITORY}),
            ("fetched_jats", "jats_saved", ["--prefer-xml", "--jats-fallback"],
             {"discovery_hints": {"pmcid": "PMC100"}}),
            ("fetched_tei", "jats_saved", ["--prefer-xml"], opts),
        ):
            with self.subTest(state=state):
                self.out = self.root / state
                client = Mock(download_stream=Mock(side_effect=lambda url, **kwargs:
                    self.pdf_response(url, tei if "grobid-xml" in url else raw, **kwargs)))
                with patch.dict("os.environ", {"OPENALEX_API_KEY": "fixture"}), \
                        patch.object(fetch, "resolve_pmc_s3_assets", return_value={}), \
                        patch.object(fetch, "fetch_jats_xml_markdown", side_effect=lambda pmc, meta, out, slug, **kw:
                                     fetch.render_xml_markdown(jats, meta, out, slug, "https://europepmc.org/a", "europepmc-jats")):
                    first = self.run_fetch(client=client, options=options, flags=flags)[saved][0]
                    cached = self.run_fetch(options=options, flags=flags)["existing"][0]
                for field in ("acquisition_state", "access_state", "discovery_coverage", "retry_pending",
                              "source_observations", "sha256", "source_url"):
                    self.assertEqual(first[field], cached[field], field)
                self.assertEqual(first["acquisition_state"], state)
                verifies = [row for row in event_rows(self.out) if row["operation"].startswith("verify_")]
                self.assertEqual(len(verifies), 2)
                self.assertEqual(verifies[0]["operation"], verifies[1]["operation"])
                self.assertEqual(verifies[0]["artifact_sha256"], verifies[1]["artifact_sha256"])
                self.assertEqual(verifies[1]["phase"], "local")

    def test_cshl_denies_openrxiv_direct_redirect_extraction_and_hunter(self):
        cshl = "10.1101/SQB.1957.022.01.039"
        openrxiv = "https://www.biorxiv.org/content/fixture.full.pdf"
        landing = "https://zenodo.org/records/10"
        self.write_leads(dict(doi=cshl, url=openrxiv), dict(doi=cshl, url=REPOSITORY), dict(doi=cshl, url=landing))
        redirect = Message()
        redirect["Location"] = openrxiv
        client = Transport()
        seen = []

        def response(req, timeout):
            seen.append(req.full_url)
            if req.full_url == REPOSITORY:
                return contextlib.nullcontext((302, redirect, io.BytesIO()))
            body = f'<meta name="citation_pdf_url" content="{openrxiv}">'.encode()
            return contextlib.nullcontext((200, Message(), io.BytesIO(body)))

        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "fixture"}), \
                patch.object(fetch, "hunt_single_item_deepseek", return_value=fetch.HunterResult("ok", (openrxiv,))), \
                patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]), \
                patch.object(client, "_stream_response", side_effect=response):
            self.run_fetch(client=client, options={"doi": cshl}, flags=[
                "--leads", str(self.leads), "--hunter", "deepseek", "--allow-agent"])
        self.assertEqual(seen, [REPOSITORY, landing])

    def test_later_registry_source_is_attributed_without_downloading_twice(self):
        self.write_leads(dict(doi=DOI, url=REPOSITORY))

        def registries(url, **kwargs):
            if urlsplit(url).hostname == "api.archives-ouvertes.fr":
                return 200, {"response": {"docs": [{"fileMain_s": REPOSITORY}]}}, None
            return fake_registries(url, **kwargs)

        client = Mock(download_stream=Mock(return_value=StreamResult(404, REPOSITORY, Message())))
        self.run_fetch(client=client, registry=registries, flags=["--leads", str(self.leads)])
        client.download_stream.assert_called_once()
        rows = event_rows(self.out)
        download = next(row for row in rows if row["operation"] == "download")
        evidence = next(row for row in rows if row["operation"] == "source_attribution")
        self.assertEqual(download["candidate_id"], evidence["candidate_id"])
        self.assertEqual(set(evidence["discovered_by"]), {"external-lead", "hal-repo"})

    def test_cn_tei_and_si_share_retry_owner(self):
        headers = Message()
        headers["Retry-After"] = "1"
        stream = Mock(side_effect=lambda url, **kwargs: StreamResult(503, url, headers))
        client = Mock(download_stream=stream)
        fetch._probe_state.run = (2, None, "fixture", "")
        try:
            with patch.object(fetch, "transport", return_value=client), patch.object(fetch.time, "sleep"):
                self.assertEqual(fetch.probe_cn_oa_pdf(DOI), (None, "network"))
                self.assertEqual(stream.call_count, 3)
                stream.reset_mock()
                self.assertIsNone(fetch.download_openalex_tei_xml("W100", "fixture", self.root, "fixture"))
                self.assertEqual(stream.call_count, 3)
        finally:
            fetch._probe_state.__dict__.clear()

        supplement = "https://pmc-oa-opendata.s3.amazonaws.com/fixture-si.pdf"
        pdf = self.paper_pdf()
        stream.reset_mock()
        stream.side_effect = lambda url, **kwargs: (StreamResult(503, url, headers) if url == supplement
                                                    else self.pdf_response(url, pdf, **kwargs))
        with patch.object(fetch, "resolve_pmc_s3_assets", return_value={"supplementary_pdfs": [supplement]}), \
                patch.object(fetch.time, "sleep"):
            self.run_fetch(client=client, retries=2, flags=["--fetch-si"],
                           options={"known_oa_url": REPOSITORY, "discovery_hints": {"pmcid": "PMC100"}})
        self.assertEqual(sum(call.args[0] == supplement for call in stream.call_args_list), 3)

    def test_registry_metadata_redirects_reject_cross_origin_before_a_second_request(self):
        original = "https://api.openalex.org/works/fixture"
        public_answer = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]

        class Wire:
            def __init__(self, destination):
                self.destination = destination
                self.requests = []

            def open(self, req):
                self.requests.append(req)
                headers = Message()
                initial = urlsplit(req.full_url).path == urlsplit(original).path
                if initial:
                    headers["Location"] = self.destination
                response = addinfourl(io.BytesIO(b"" if initial else b'{"id":"fixture"}'), headers,
                                      req.full_url, 302 if initial else 200)
                response.msg = "fixture"
                return response

        client = Transport()
        disallowed = ("http://127.0.0.1/private", "https://[::1]/private", "https://[fe80::1]/private",
                      "https://[fec0::1]/private", "https://web.archive.org/private",
                      "https://other.example.org/path", "http://api.openalex.org/downgrade")
        with patch.object(fetch, "transport", return_value=client), \
                patch.object(fetch, "metadata_get", side_effect=lambda tag, url, headers, call, **kw: call()):
            for target in (*disallowed, "https://api.openalex.org/works/fixture-normalized"):
                with self.subTest(target=target):
                    wire = Wire(target)
                    client.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                                PooledHTTP(wire), PooledHTTPS(wire), SafeRedirect())
                    with patch("socket.getaddrinfo", return_value=public_answer) as dns:
                        status, result, _ = fetch.http_get_json(original, headers={"Proxy-Authorization": "fixture"})
                    if target in disallowed:
                        self.assertEqual(status, 403)
                        self.assertEqual(len(wire.requests), 1)
                        dns.assert_not_called()
                    else:
                        self.assertEqual(status, 200)
                        self.assertEqual(result["id"], "fixture")
                        self.assertEqual(len(wire.requests), 2)
                        self.assertEqual(wire.requests[1]._lj_addresses, ("93.184.215.14",))
                        self.assertIsNone(wire.requests[1].get_header("Proxy-authorization"))
            wire = Wire("https://api.openalex.org/works/private-dns")
            client.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                        PooledHTTP(wire), PooledHTTPS(wire), SafeRedirect())
            with patch("socket.getaddrinfo", return_value=[*public_answer, (socket.AF_INET6, socket.SOCK_STREAM, 6,
                        "", ("fec0::1", 443, 0, 0))]):
                self.assertEqual(fetch.http_get_json(original)[0], 403)
            self.assertEqual(len(wire.requests), 1)

    def test_manifest_export_import_preserves_public_resource_queries_and_drops_signed_candidates(self):
        signed = REPOSITORY + "?X-Amz-Signature=fixture-signature"
        pmc = "https://europepmc.org/backend/ptpmcrender.fcgi?accid=PMC1234&blobtype=pdf"
        video = "https://www.youtube.com/watch?v=abcdefghijk"
        records = [
            dict(doi=DOI, title=PAPER_TITLE, work_type="article", oa_pdf_url=signed, routes=["fixture"]),
            dict(doi="10.1234/pmc", title="A separate record from Europe PMC", work_type="article",
                 oa_pdf_url=pmc, routes=["fixture"]),
            dict(title="Public talk", work_type="video-talk", source_url=video, routes=["fixture"]),
        ]
        for record in records:
            record["is_retracted"] = False
        media = self.root / "media.json"
        log = {"source": "europepmc", "route": "fixture", "http_status": 200, "status": "ok", "count": 3}
        with patch.object(discover_sources, "search_europepmc", return_value=(records, log)):
            code = discover_sources.main(["--online", "--privacy", "published", "--query", "fixture",
                                          "--sources", "europepmc", "--no-cache", "--no-relevance-filter",
                                          "--local-dir", "", "--manifest-out", str(self.manifest),
                                          "--media-manifest-out", str(media)])
        self.assertEqual(code, 0, self.log.getvalue())
        saved = json.loads(self.manifest.read_bytes())["papers"]
        rows = {row["doi"]: row for row in saved}
        self.assertFalse(rows[DOI]["known_oa_url"])
        self.assertEqual(rows[DOI]["retrieval_leads"], [])
        self.assertEqual(rows["10.1234/pmc"]["known_oa_url"], pmc)
        self.assertEqual(json.loads(media.read_bytes())["items"][0]["url"], video)
        client = Mock(download_stream=Mock(return_value=StreamResult(404, pmc, Message())))
        with patch.object(fetch, "http_get_json", side_effect=fake_registries), patch.object(fetch, "transport", return_value=client):
            code = fetch.main([*GRANT, "--manifest", str(self.manifest), "--out-dir", str(self.out),
                               "--wayback", "leads", "--max-retries", "0"])
        self.assertEqual(code, 0, self.log.getvalue())
        self.assertEqual([call.args[0] for call in client.download_stream.call_args_list], [pmc])
        self.assertEqual(parse_qs(urlsplit(client.download_stream.call_args.args[0]).query),
                         {"accid": ["PMC1234"], "blobtype": ["pdf"]})

    def test_generated_media_leads_and_sources_require_explicit_opt_in(self):
        plan_path = self.root / "query-plan.json"
        plan_path.write_text(json.dumps({
            "queries": [{"query_id": "Q1", "phrases": ["fixture"], "target_sources": ["europepmc", "itunes"]}],
            "media_or_talk_leads": ["An automatically suggested podcast"],
        }), encoding="utf-8")
        media_path = self.root / "media.json"
        base = ["--online", "--privacy", "published", "--query-plan", str(plan_path), "--no-cache",
                "--no-relevance-filter", "--local-dir", ""]

        def papers(*args, **kwargs):
            return [dict(doi=DOI, title=PAPER_TITLE, work_type="article", is_retracted=False,
                         routes=["fixture"])], {
                "source": "europepmc", "route": "fixture", "http_status": 200, "count": 1,
            }

        def media(*args, **kwargs):
            return [dict(title="Fixture interview", work_type="podcast-interview", routes=["fixture"],
                         source_url="https://example.org/interview", is_retracted=False)], {
                "source": "itunes", "route": "fixture", "http_status": 200, "count": 1,
            }

        with (
            patch.object(discover_sources, "search_europepmc", side_effect=papers),
            patch.object(discover_sources, "search_itunes_podcasts", side_effect=media) as podcast,
        ):
            self.assertEqual(discover_sources.main([*base, "--manifest-out", str(self.manifest)]), 0)
            podcast.assert_not_called()
            self.assertEqual(json.loads(self.manifest.read_bytes())["papers"][0]["doi"], DOI)

            self.assertEqual(discover_sources.main([*base, "--media-manifest-out", str(media_path)]), 0)
            podcast.assert_not_called()
            self.assertEqual(json.loads(media_path.read_bytes())["items"], [])

            explicit_media = self.root / "explicit-media.json"
            self.assertEqual(discover_sources.main([*base, "--podcast-query", "requested interview",
                             "--media-manifest-out", str(explicit_media)]), 0)
            podcast.assert_called_once_with("requested interview", limit=5, cache_dir=None)
            self.assertEqual(json.loads(explicit_media.read_bytes())["items"][0]["url"],
                             "https://example.org/interview")

            podcast.reset_mock()
            self.assertEqual(discover_sources.main([*base, "--sources", "itunes"]), 0)
            podcast.assert_called_once()

    def test_malformed_doi_entrypoints_cannot_leak_credentials_into_any_output(self):
        marker = "SECRET_MARKER"
        for bad in (
            f"https://doi.org/{DOI}?auth={marker}", f"https://doi.org/{DOI}#{marker}",
            f"https://{marker}@doi.org/{DOI}", f"{DOI}%253Fauth={marker}",
            "10.123/foo", "10.1234/embedded space", "10.1234/control\x7f",
        ):
            with self.subTest(bad=bad):
                self.write_leads(dict(doi=bad, url=REPOSITORY))
                self.manifest.write_text(json.dumps({"papers": [{"doi": DOI,
                    "retrieval_leads": [{"source_doi": bad, "url": REPOSITORY}]}]}), encoding="utf-8")
                with patch.object(fetch, "http_get_json") as network, patch.object(fetch, "transport") as client:
                    for flag, value in (("--leads", str(self.leads)), ("--doi", bad), ("--manifest", str(self.manifest))):
                        code = fetch.main([*GRANT, flag, value, "--out-dir", str(self.out),
                                           "--wanted-out", str(self.root / "wanted.md")])
                        self.assertEqual(code, 13)
                    network.assert_not_called()
                    client.assert_not_called()
                self.assertFalse(self.out.exists())
                self.assertFalse((self.root / "wanted.md").exists())
                self.assertNotIn(marker, self.log.getvalue())
        self.write_leads(dict(doi=f"https://doi.org/{DOI}", source_doi=f"https://dx.doi.org/{DOI}", url=REPOSITORY))
        self.assertEqual(load_leads(self.leads, fetch.is_unsafe_or_forbidden_url)[0]["source_doi"], DOI)

    def test_tei_retry_after_is_pending_on_first_run_and_resume(self):
        headers = Message()
        headers["Retry-After"] = "3600"
        endpoint = "https://content.openalex.org/works/W100.grobid-xml"
        client = Mock(download_stream=Mock(return_value=StreamResult(503, endpoint, headers)))
        opts = {"discovery_hints": {"openalex_id": "W100", "has_content": {"grobid_xml": True}}}
        at = dt.datetime(2026, 12, 21, tzinfo=dt.timezone.utc)
        with patch.dict("os.environ", {"OPENALEX_API_KEY": "fixture"}), patch.object(
            fetch, "next_retry_iso", side_effect=lambda seconds: (at + dt.timedelta(seconds=seconds)).isoformat()
        ):
            first, resume = [self.run_fetch(client=client, options=opts, flags=["--prefer-xml"]) for _ in range(2)]
        client.download_stream.assert_called_once()
        for report in first, resume:
            self.assertFalse(report["wanted"])
            row = report["retry_pending"][0]
            self.assertTrue(row["retry_pending"])
            self.assertEqual(row["next_retry_at"], "2026-12-21T01:00:00+00:00")
        self.assertTrue(json.loads((self.out / "_acquisition/fetch-state.json").read_bytes())["cooldowns"])

    def test_final_repository_service_transient_and_paywall_are_attributed_independently(self):
        publisher = "https://link.springer.com/article/example"
        resolver = f"https://doi.org/{DOI}"

        def stream(url, **kwargs):
            return StreamResult(401, publisher, Message()) if url == publisher else StreamResult(503, REPOSITORY, Message())

        self.write_leads(dict(doi=DOI, url=resolver))
        client = Mock(download_stream=Mock(side_effect=stream))
        report = self.run_fetch(client=client, options={"known_oa_url": publisher}, flags=["--leads", str(self.leads)])
        row = report["wanted"][0]
        self.assertEqual(row["access_state"], "publisher_paywall")
        self.assertTrue(row["retry_pending"])
        self.assertTrue(any(urlsplit(probe["source"]).hostname == "zenodo.org" and probe["outcome"] == "repository_transient"
                            for probe in row["source_observations"]))
        event = next(row for row in event_rows(self.out) if row.get("resolved_url_redacted"))
        self.assertEqual(event["resolved_origin"], "https://zenodo.org")

        self.out = self.root / "repository-only"
        client.download_stream.side_effect = None
        client.download_stream.return_value = StreamResult(401, REPOSITORY, Message())
        report = self.run_fetch(client=client, options={"known_oa_url": REPOSITORY})
        row = report["wanted"][0]
        self.assertEqual(row["access_state"], "no_oa_found")
        self.assertNotEqual(row["failure_class"], "waf_blocked")
        self.assertFalse(row["handoff"]["waf_urls"])
        self.assertEqual(row["handoff"]["browser_only_leads"][0]["source_kind"], "repository_paywall")

    def test_body_standalone_doi_remains_observational(self):
        pdf = self.root / "body-doi.pdf"
        for heading in (f"{PAPER_TITLE}\nExample 2023\nAbstract", f"Summary\n{PAPER_TITLE}"):
            with self.subTest(heading=heading):
                text = f"{heading}\nWe cite a different study below.\nDOI: {DOI}\n"
                pdf.write_bytes(make_pdf_bytes([text + "Published study observations and citations.\n" * 8]))
                verdict = verify_pdf.validate(pdf, title=PAPER_TITLE, doi=DOI, authors_year="Example 2023")
                self.assertIn(DOI, verdict["detected_dois"])
                self.assertEqual(verdict["header_dois"], [])
                self.assertEqual(verdict["status"], "needs-review")
                self.assertFalse(verdict["citation_ready"])

    def test_wrong_article_with_numbered_body_citation_stays_out_of_main_pdf(self):
        headings = ("1. Introduction", "1 Introduction", "I. Introduction", "1. Background", "1.1 Observations",
                    "Abstract:", "1.\nIntro\nduction", "II - Discussion", "We cite", *DELIMITED_HEADINGS)
        for index, heading in enumerate(headings):
            with self.subTest(heading=heading):
                self.out = self.root / f"article-{index}"
                text = (f"Marine geology in the northern shelf\nSmith 2025\n{heading}\n{PAPER_TITLE}\nDOI: {DOI}\n"
                        + "Sediment samples were collected in the region.\n" * 7)
                raw = make_pdf_bytes([text])

                def stream(url, dest_path, **options):
                    if url == REPOSITORY:
                        return self.pdf_response(url, raw, dest_path)
                    return StreamResult(404, url, Message())

                report = self.run_fetch(options={"known_oa_url": REPOSITORY}, client=Mock(download_stream=stream))
                self.assertFalse(report["fetched"])
                self.assertFalse((self.out / "fixture.pdf").exists())
                row, = report["needs_review"]
                verdict = verify_pdf.validate(Path(row["path"]), title=PAPER_TITLE, doi=DOI)
                self.assertEqual(verdict["header_dois"], [])
                self.assertIn(DOI, verdict["detected_dois"])
                self.assertFalse(verdict["citation_ready"])

    def test_article_header_doi_remains_verifiable_before_delimited_headings(self):
        pdf = self.root / "article.pdf"
        cited_doi = "10.1234/cited"
        for heading, doi_label in itertools.product(DELIMITED_HEADINGS, ("", "DOI: ")):
            with self.subTest(heading=heading, doi_label=doi_label):
                text = (f"{PAPER_TITLE}\nExample 2023\n{doi_label}{DOI}\n{heading}\n"
                        f"Sediment studies informed the analysis.\nDOI: {cited_doi}\n" + "Ecological results. " * 12)
                self.assertNotIn(cited_doi, verify_pdf._article_header(text, PAPER_TITLE))
                pdf.write_bytes(make_pdf_bytes([text]))
                verdict = verify_pdf.validate(pdf, title=PAPER_TITLE, doi=DOI)
                self.assertEqual(verdict["header_dois"], [DOI])
                self.assertIn(cited_doi, verdict["detected_dois"])
                self.assertEqual(verdict["status"], "verified")
                self.assertTrue(verdict["citation_ready"])

    def test_redirect_hops_respect_persisted_cooldown_in_all_candidate_orders(self):
        resolver = f"https://doi.org/{DOI}"
        alias_resolver = f"https://dx.doi.org/{DOI}"
        resolver_urls = {resolver, alias_resolver}
        other_doi = "10.1234/other"
        other_resolver = f"https://doi.org/{other_doi}"
        other_pdf = "https://osf.io/fixture.pdf"
        now = dt.datetime(2026, 12, 21, tzinfo=dt.timezone.utc)
        dns = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]
        other_bytes = make_pdf_bytes([f"{PAPER_TITLE}\nDOI: {other_doi}\nAbstract\n" + "Ecological results. " * 12])
        orders = ((resolver, REPOSITORY), (REPOSITORY, resolver), (resolver, alias_resolver, REPOSITORY))

        for test, (status, order) in enumerate(itertools.product((429, 503), orders)):
            with self.subTest(status=status, order=order):
                self.out = self.root / f"cooldown-{test}"
                self.write_leads(*(dict(doi=DOI, url=url) for url in order))
                calls = []

                def wire(req, timeout):
                    url = req.full_url
                    calls.append(url)
                    headers = Message()
                    if url in resolver_urls or url == other_resolver:
                        headers["Location"] = other_pdf if url == other_resolver else REPOSITORY
                        return contextlib.nullcontext((302, headers, io.BytesIO()))
                    if url == REPOSITORY:
                        headers["Retry-After"] = "3600"
                        return contextlib.nullcontext((status, headers, io.BytesIO()))
                    if url == other_pdf:
                        return contextlib.nullcontext((200, headers, io.BytesIO(other_bytes)))
                    return contextlib.nullcontext((404, headers, io.BytesIO()))

                flags = ["--leads", str(self.leads)]
                with patch("socket.getaddrinfo", return_value=dns), patch.object(Transport, "_stream_response", side_effect=wire), \
                        patch.object(fetch, "next_retry_iso", side_effect=lambda seconds: (now + dt.timedelta(seconds=seconds)).isoformat()):
                    first = self.run_fetch(client=Transport(), flags=flags)
                    self.assertEqual(calls.count(REPOSITORY), 1)
                    relevant = set(order)
                    expected_first = [order[0]]
                    if order[0] != REPOSITORY:
                        expected_first.append(REPOSITORY)
                    aliases = [url for url in order[1:] if url != REPOSITORY]
                    self.assertEqual([url for url in calls if url in relevant], expected_first + aliases)
                    checkpoint = len(calls)
                    resumed = self.run_fetch(client=Transport(), flags=flags)
                    self.assertEqual(calls.count(REPOSITORY), 1)
                    self.assertEqual([url for url in calls[checkpoint:] if url in relevant], aliases)
                    other = self.run_fetch(client=Transport(), options={"doi": other_doi, "slug": "other", "known_oa_url": other_resolver})
                events = event_rows(self.out)
                for report in (first, resumed):
                    self.assertEqual(report["retry_pending"][0]["next_retry_at"], "2026-12-21T01:00:00+00:00")
                    cooled = [row for row in events if row["run_id"] == report["run_id"] and row["outcome"] == "cooldown"]
                    for url in aliases:
                        event, = [row for row in cooled if row["url_redacted"] == url]
                        self.assertEqual(event["resolved_url_redacted"], REPOSITORY)
                        self.assertIsNone(event["http_status"])
                        self.assertTrue(event["retryable"])
                    if report is resumed or order[0] != REPOSITORY:
                        self.assertTrue(any(row["url_redacted"] == REPOSITORY and row["attempt"] == 0 for row in cooled))
                cooldowns = json.loads((self.out / "_acquisition/fetch-state.json").read_bytes())["cooldowns"]
                expected = {f"url:{candidate_id(order[0])}", f"url:{candidate_id(REPOSITORY)}"}
                if status == 429:
                    expected.add("host:zenodo.org")
                self.assertEqual(set(cooldowns), expected)
                self.assertEqual(set(cooldowns.values()), {"2026-12-21T01:00:00+00:00"})
                self.assertEqual(calls.count(other_resolver), 1)
                self.assertEqual(calls.count(other_pdf), 1)
                self.assertEqual(other["fetched"][0]["doi"], other_doi)

    def test_malformed_redirect_is_rejected_and_next_candidate_completes_batch(self):
        fallback = "https://osf.io/fixture.pdf"
        self.write_leads(dict(doi=DOI, url=REPOSITORY), dict(doi=DOI, url=fallback))
        raw = self.paper_pdf()
        dns = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]
        for index, invalid in enumerate(("https://zenodo.org:65536/paper.pdf", "https://[2606:4700::1/paper.pdf")):
            with self.subTest(invalid=invalid):
                self.assertIsNone(circuit_key(invalid, "publisher"))
                self.out = self.root / f"invalid-{index}"
                requests = []

                def wire(req, timeout):
                    requests.append(req.full_url)
                    headers = Message()
                    if req.full_url == REPOSITORY:
                        headers["Location"] = invalid
                        return contextlib.nullcontext((302, headers, io.BytesIO()))
                    self.assertEqual(req.full_url, fallback)
                    return contextlib.nullcontext((200, headers, io.BytesIO(raw)))

                client = Transport()
                with patch("socket.getaddrinfo", return_value=dns), patch.object(client, "_stream_response", side_effect=wire):
                    report = self.run_fetch(client=client, flags=["--leads", str(self.leads)])
                self.assertEqual(requests, [REPOSITORY, fallback])
                self.assertEqual(report["fetched"][0]["source_url"], fallback)
                rejected, = (row for row in event_rows(self.out) if row["outcome"] == "rejected")
                self.assertEqual(rejected["url_redacted"], REPOSITORY)
                self.assertNotIn("resolved_origin", rejected)

    def test_five_page_pdf_query_form_on_interior_page_is_proof(self):
        pdf = self.root / "interior-proof.pdf"
        first = f"{PAPER_TITLE}\n{DOI}\nExample 2023\nAbstract and ecological sampling data.\n" * 2
        pdf.write_bytes(make_pdf_bytes([first, "Methods", "Results", "Author Query Form", "Appendix"]))
        verdict = verify_pdf.validate(pdf, title=PAPER_TITLE, doi=DOI, authors_year="Example 2023")
        self.assertEqual(verdict["pages"], 5)
        self.assertEqual((verdict["jav_version"], verdict["coar_version"]), ("PF", "P"))
        self.assertFalse(verdict["citation_ready"])
        self.assertEqual(verdict["role_warning"], "contains_author_query_form")

    def test_doi_backfill_keeps_repository_lead_unbound_in_both_orders(self):
        known = {"doi": DOI, "title": PAPER_TITLE, "work_type": "article", "routes": ["registry"]}
        unknown = {"title": PAPER_TITLE, "work_type": "article", "oa_pdf_url": REPOSITORY, "routes": ["repo"]}
        manifests = []
        for rows in ((unknown, known), (known, unknown)):
            paper = discover_sources.build_fetch_manifest(discover_sources.deduplicate(copy.deepcopy(list(rows))))["papers"][0]
            self.assertEqual(paper["doi"], DOI)
            self.assertFalse(paper["known_oa_url"])
            self.assertEqual([(lead["url"], lead["source_doi"]) for lead in paper["retrieval_leads"]], [(REPOSITORY, "")])
            manifests.append(paper["retrieval_leads"])
        self.assertEqual(manifests[0], manifests[1])

    def test_ia_detail_edition_mismatch_blocks_public_domain_book_receipt(self):
        wanted_isbn, other_isbn = "9780306406157", "9780261103573"

        def registries(url, **kwargs):
            if urlsplit(url).path == "/rest/search":
                return 200, [{"metadata": [{"value": "missing catalog field name"}]}], None
            if urlsplit(url).path == "/advancedsearch.php":
                return 200, {"response": {"docs": [{"identifier": "edition", "title": PAPER_TITLE,
                    "creator": "A. Example", "isbn": wanted_isbn}]}}, None
            if urlsplit(url).path == "/metadata/edition":
                return 200, {"metadata": {"isbn": [other_isbn], "rights": "public domain"},
                             "files": [{"name": "open.pdf"}]}, None
            return fake_registries(url, **kwargs)

        self.assertEqual(book_leads.normalize_isbn(other_isbn), other_isbn)
        client = Mock(download_stream=Mock(side_effect=AssertionError("incorrect book edition downloaded")))
        report = self.run_fetch(client=client, options={"kind": "book", "isbn": wanted_isbn}, registry=registries)
        client.download_stream.assert_not_called()
        self.assertEqual(report["wanted"][0]["book"]["state"], "edition_mismatch")
        self.assertFalse(report["fetched"])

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
