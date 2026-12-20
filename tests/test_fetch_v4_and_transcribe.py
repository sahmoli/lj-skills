"""Offline CI replay regression tests for `lj-search` v4 and `lj-transcribe` v1.

Covers every SURF 2026 failure class (Khorozyan peer-review isolation, Baird DOI-vs-Title
mismatch safety, Persson/Banerjee 'block URL not work' twin fallback, HAL Anubis PoW +
HTTP 429 classification, Rigg book provenance ledger, parse_wanted_note italic-prefix bug,
npm opencode.exe resolution) plus `lj-transcribe` resolvers, anti-hallucination gate, and
timecode-anchored Markdown/provenance output.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fitz

SUITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUITE / "_shared"))
sys.path.insert(0, str(SUITE / "lj-search" / "scripts"))
sys.path.insert(0, str(SUITE / "lj-search" / "scripts"))

import corpus_schema  # noqa: E402
import fetch_audio  # noqa: E402
import fetch_oa  # noqa: E402
import verify_pdf  # noqa: E402


def make_pdf_bytes(pages_text: list[str], min_bytes: int = 24_000) -> bytes:
    """Create a valid, multi-page PyMuPDF document padded safely above 20 KB."""
    doc = fitz.open()
    for text in pages_text:
        page = doc.new_page()
        page.insert_text((50, 72), text, fontsize=10)
    raw = doc.tobytes()
    doc.close()
    if len(raw) < min_bytes:
        # Append inert PDF comment bytes BEFORE %%EOF so PDF stays strictly valid
        eof_idx = raw.rfind(b"%%EOF")
        pad = b"\n%" + (b"x" * (min_bytes - len(raw) + 256)) + b"\n"
        raw = raw[:eof_idx] + pad + raw[eof_idx:]
    return raw


class FetchV4RegressionTests(unittest.TestCase):
    def test_verify_pdf_isolates_open_peer_review_from_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            rev_pdf = Path(tmp) / "khorozyan-review.pdf"
            rev_pdf.write_bytes(make_pdf_bytes([
                "Open Peer Review History\nDecision Letter\n"
                "How long do anti-predator interventions remain effective? Patterns, thresholds and uncertainty\n"
                "Khorozyan & Waltert 2019\nDOI: 10.1098/rsos.190826\nReviewer 1 comments to author...",
                "Author response to reviewer comments.",
            ]))
            v_rev = verify_pdf.validate(
                rev_pdf,
                title="How long do anti-predator interventions remain effective? Patterns, thresholds and uncertainty",
                doi="10.1098/rsos.190826",
                authors_year="Khorozyan & Waltert (2019)",
            )
            self.assertEqual(v_rev["status"], "verified-review")
            self.assertEqual(v_rev["role"], "peer_review")
            self.assertFalse(v_rev["ok"])

            main_pdf = Path(tmp) / "khorozyan-main.pdf"
            main_pdf.write_bytes(make_pdf_bytes([
                "Royal Society Open Science\n"
                "How long do anti-predator interventions remain effective? Patterns, thresholds and uncertainty\n"
                "Igor Khorozyan and Matthias Waltert 2019\nDOI: 10.1098/rsos.190826\n"
                "Abstract\nAnti-predator interventions are widely used to reduce livestock losses.",
                "Introduction\nWe analysed longitudinal decay curves across interventions.",
            ]))
            v_main = verify_pdf.validate(
                main_pdf,
                title="How long do anti-predator interventions remain effective? Patterns, thresholds and uncertainty",
                doi="10.1098/rsos.190826",
                authors_year="Khorozyan & Waltert (2019)",
            )
            self.assertEqual(v_main["status"], "verified")
            self.assertEqual(v_main["role"], "main")
            self.assertTrue(v_main["ok"])

    def test_classify_html_detects_anubis_pow_and_http_429(self):
        anubis_html = "<!doctype html><html><head><title>Making sure you're not a bot!</title></head><body>Anubis challenge</body></html>"
        self.assertEqual(fetch_oa.classify_html(anubis_html, status_code=200), "waf-html")
        self.assertEqual(fetch_oa.classify_html("Too Many Requests", status_code=429), "rate-limited")
        self.assertEqual(fetch_oa.classify_html("<html><title>Normal paper</title></html>", status_code=200), "landing-html")

    def test_publisher_direct_registry_includes_royal_society_elife_peerj(self):
        rs = fetch_oa.publisher_direct_oa_candidates("10.1098/rsos.190826")
        self.assertTrue(any("royalsocietypublishing.org/doi/pdf/10.1098/rsos.190826" in u for u, *_ in rs))
        el = fetch_oa.publisher_direct_oa_candidates("10.7554/eLife.12345")
        self.assertTrue(any("elifesciences.org/articles/12345.pdf" in u for u, *_ in el))
        pj = fetch_oa.publisher_direct_oa_candidates("10.7717/peerj.9876")
        self.assertTrue(any("peerj.com/articles/9876.pdf" in u for u, *_ in pj))

    def test_doi_title_mismatch_double_gate_catches_baird_without_false_positive(self):
        is_mm, detail = fetch_oa.detect_doi_title_mismatch(
            "When the Money Runs Out: Do Cash Transfers Have Sustained Effects on Human Capital Accumulation?",
            "Baird, McIntosh & Ozler (2019)",
            "More We Die, The More We Sell? A Simple Test of the Home-Market Effect",
            ["Arnaud Costinot", "Dave Donaldson"],
        )
        self.assertTrue(is_mm)
        self.assertEqual(detail["author_match"], False)

        # Short/valid title with matching author must NOT false-trigger
        is_mm_ok, _ = fetch_oa.detect_doi_title_mismatch(
            "Motivation crowding in conservation",
            "Rode et al. (2015)",
            "Motivation crowding by economic incentives in conservation policy: A review of the empirical evidence",
            ["Julian Rode", "Erik Gomez-Baggethun"],
        )
        self.assertFalse(is_mm_ok)

    def test_parse_wanted_note_ignores_italic_prefix_tag(self):
        with tempfile.TemporaryDirectory() as tmp:
            note = Path(tmp) / "surf-wanted.md"
            note.write_text(
                "- [ ] *（可选版本补充）* **`2019-khorozyan-how-long.pdf`** — Khorozyan & Waltert (2019) · "
                "*How long do anti-predator interventions remain effective?* (RSOS)\n"
                "  - DOI：https://doi.org/10.1098/rsos.190826\n"
                "  - 浏览器直下：https://hal.inrae.fr/hal-03687507v1\n",
                encoding="utf-8",
            )
            parsed = corpus_schema.parse_wanted_note(note)
            self.assertEqual(len(parsed), 1)
            self.assertEqual(parsed[0]["slug"], "2019-khorozyan-how-long")
            self.assertEqual(parsed[0]["title"], "How long do anti-predator interventions remain effective?")
            self.assertEqual(parsed[0]["doi"], "10.1098/rsos.190826")
            self.assertEqual(parsed[0]["known_oa_url"], "https://hal.inrae.fr/hal-03687507v1")

    def test_offline_replay_surf_baird_persson_khorozyan_rigg_and_hal(self):
        """End-to-end offline replay of SURF 2026 failure modes through fetch_oa.main()."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "10_raw"
            papers_dir = root / "papers"
            books_dir = root / "books"
            papers_dir.mkdir(parents=True)
            books_dir.mkdir(parents=True)
            manifest = Path(tmp) / "surf-manifest.json"
            wanted_out = Path(tmp) / "remaining-wanted.md"

            manifest.write_text(json.dumps([
                {
                    "slug": "2019-baird-when-money-runs-out",
                    "doi": "10.1093/qje/qjz003",
                    "title": "When the Money Runs Out: Do Cash Transfers Have Sustained Effects on Human Capital Accumulation?",
                    "authors_year": "Baird, McIntosh & Ozler (2019)",
                    "venue": "QJE",
                },
                {
                    "slug": "2015-persson-wolverine",
                    "doi": "10.1111/conl.12171",
                    "title": "Paying for an Endangered Predator Leads to Population Recovery",
                    "authors_year": "Persson, Rauset & Chapron (2015)",
                    "venue": "Conservation Letters",
                },
                {
                    "slug": "2019-khorozyan-how-long",
                    "doi": "10.1098/rsos.190826",
                    "title": "How long do anti-predator interventions remain effective? Patterns, thresholds and uncertainty",
                    "authors_year": "Khorozyan & Waltert (2019)",
                    "venue": "RSOS",
                },
                {
                    "slug": "rigg-2001-lgd",
                    "kind": "book",
                    "title": "Livestock guarding dogs: their current use world wide",
                    "authors_year": "Rigg (2001)",
                    "known_oa_url": "https://repo.nina.no/rigg-2001.pdf",
                },
                {
                    "slug": "2022-nicolas-wolf-alps",
                    "title": "Effets de la presence du loup sur le travail et la sante des bergers",
                    "authors_year": "Nicolas (2022)",
                    "known_oa_url": "https://hal.inrae.fr/hal-03687507v1",
                },
            ]), encoding="utf-8")

            # Recovery must verify the repository copy's identity independently.
            persson_pdf = make_pdf_bytes([
                "Paying for an Endangered Predator Leads to Population Recovery\n"
                "Jens Persson, Geir Rune Rauset, Guillaume Chapron (2015)\nDOI: 10.1111/conl.12171\n"
                "Abstract\nConservation performance payments increased wolverine reproductions."
            ])
            khoro_rev_pdf = make_pdf_bytes([
                "Open Peer Review History\nDecision Letter\n"
                "How long do anti-predator interventions remain effective?\n10.1098/rsos.190826"
            ])
            khoro_main_pdf = make_pdf_bytes([
                "How long do anti-predator interventions remain effective? Patterns, thresholds and uncertainty\n"
                "Khorozyan & Waltert 2019\n10.1098/rsos.190826\nAbstract\nMeta-analysis of decay durations."
            ])
            rigg_pdf = make_pdf_bytes([
                "Livestock guarding dogs: their current use world wide\nRobin Rigg (2001)\nAbstract\nIUCN Canid Specialist Group report."
            ] + [f"Section {i}: Field survey results from Carpathian pastoralists." for i in range(2, 22)])

            def fake_discover(doi="", email=None, known_url=None, arxiv_id=None, title="", authors_year=""):
                if doi == "10.1093/qje/qjz003":
                    return {
                        "doi": doi,
                        "doi_resolved_title": "More We Die, The More We Sell? A Simple Test of the Home-Market Effect",
                        "doi_resolved_authors": ["Arnaud Costinot"],
                    }, []
                if doi == "10.1111/conl.12171":
                    return {"doi": doi, "title": title}, [
                        {"url": "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1111/conl.12171", "source_api": "unpaywall-publisher", "priority": 28, "version": "publishedVersion", "license": "cc-by", "oa_status": "gold", "headers": {}},
                    ]
                if doi == "10.1098/rsos.190826":
                    return {"doi": doi, "title": title}, [
                        {"url": "https://repo.example.org/khorozyan-review.pdf", "source_api": "openaire-repo", "priority": 20, "version": "publishedVersion", "license": "cc-by", "oa_status": "gold", "headers": {}},
                        {"url": "https://royalsocietypublishing.org/doi/pdf/10.1098/rsos.190826", "source_api": "royalsoc-direct", "priority": 26, "version": "publishedVersion", "license": "cc-by", "oa_status": "gold", "headers": {}},
                    ]
                if known_url:
                    return {"doi": "", "title": title}, [
                        {"url": known_url, "source_api": "explicit-legal-url", "priority": 5, "version": "author-or-repo", "license": "", "oa_status": "explicit", "headers": {}},
                    ]
                return {"doi": doi, "title": title}, []

            def fake_suggest(title, authors_year="", year=None, email=""):
                return {"doi": "10.1016/j.jdeveco.2019.04.004", "title": title, "venue": "Journal of Development Economics", "year": 2019}

            def fake_twins(title, authors_year="", year=None, exclude_doi="", email=""):
                if "Endangered Predator" in title:
                    return [{
                        "url": "https://wolverinefoundation.org/persson-2015.pdf",
                        "source_api": "openalex-title-twin",
                        "priority": 50,
                        "version": "acceptedVersion",
                        "license": "cc-by",
                        "oa_status": "green",
                        "headers": {},
                        "from_twin_search": True,
                        "twin_doi": "",
                    }]
                return []

            download_calls: list[str] = []

            def fake_download(url, timeout=40, referer="", extra_headers=None, retry_429=True):
                download_calls.append(url)
                if "wiley.com" in url:
                    return None, "waf-html", "waf-html (http=403)", []
                if "wolverinefoundation.org" in url:
                    return persson_pdf, "ok", "ok", []
                if "khorozyan-review.pdf" in url:
                    return khoro_rev_pdf, "ok", "ok", []
                if "royalsocietypublishing.org" in url:
                    return khoro_main_pdf, "ok", "ok", []
                if "repo.nina.no" in url:
                    return rigg_pdf, "ok", "ok", []
                if "hal.inrae.fr" in url:
                    return None, "waf-html", "waf-html (anubis)", []
                return None, "landing-html", "landing-html", []

            with mock.patch.object(fetch_oa, "discover_oa_candidates", side_effect=fake_discover), \
                 mock.patch.object(fetch_oa, "resolve_suggested_doi_by_metadata", side_effect=fake_suggest), \
                 mock.patch.object(fetch_oa, "discover_title_twin_candidates", side_effect=fake_twins), \
                 mock.patch.object(fetch_oa, "try_download_pdf", side_effect=fake_download):
                rc = fetch_oa.main(["--online", "--privacy", "published", "--allow-agent",
                    "--manifest", str(manifest),
                    "--out-dir", str(papers_dir),
                    "--wanted-out", str(wanted_out),
                    "--hunter", "off",
                ])

            self.assertEqual(rc, 0)
            # 1. Baird quarantined as doi_mismatch, never silently overwritten
            self.assertFalse((papers_dir / "2019-baird-when-money-runs-out.pdf").exists())
            # 2. Persson recovered via twin search AFTER Wiley WAF; Wiley URL tried only once!
            self.assertTrue((papers_dir / "2015-persson-wolverine.pdf").exists())
            self.assertEqual(sum(1 for u in download_calls if "wiley.com" in u), 1)
            # 3. Khorozyan saved BOTH peer-review separately AND main article
            self.assertTrue((papers_dir / "2019-khorozyan-how-long-peer-review.pdf").exists())
            self.assertTrue((papers_dir / "2019-khorozyan-how-long.pdf").exists())
            # 4. Rigg monograph routed to books/ AND books/_provenance.jsonl (NOT papers/_provenance.jsonl)
            self.assertTrue((books_dir / "rigg-2001-lgd.pdf").exists())
            books_prov = [json.loads(l) for l in (books_dir / "_provenance.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
            papers_prov = [json.loads(l) for l in (papers_dir / "_provenance.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual([r["slug"] for r in books_prov], ["rigg-2001-lgd"])
            self.assertNotIn("rigg-2001-lgd", [r["slug"] for r in papers_prov])
            persson_rec = next(r for r in papers_prov if r["slug"] == "2015-persson-wolverine")
            self.assertTrue(persson_rec["pagination_differs_from_vor"])
            self.assertEqual(persson_rec["vor_doi"], "10.1111/conl.12171")
            # 5. Wanted list includes clickable HAL Anubis URL + Baird DOI suggestion
            wtxt = wanted_out.read_text(encoding="utf-8")
            self.assertIn("https://hal.inrae.fr/hal-03687507v1", wtxt)
            self.assertIn("10.1016/j.jdeveco.2019.04.004", wtxt)

    def test_resolve_native_opencode_parses_windows_npm_cmd(self):
        if os.name != "nt":
            self.skipTest("Windows npm wrapper resolution test")
        with tempfile.TemporaryDirectory() as tmp:
            npm_dir = Path(tmp)
            exe_path = npm_dir / "node_modules" / "@opencode" / "cli" / "bin" / "opencode.exe"
            exe_path.parent.mkdir(parents=True)
            exe_path.write_bytes(b"MZ")
            cmd_path = npm_dir / "opencode.cmd"
            cmd_path.write_text('"%dp0%\\node_modules\\@opencode\\cli\\bin\\opencode.exe" %*\n', encoding="utf-8")

            def fake_which(name):
                return str(cmd_path) if name == "opencode.cmd" else None

            with mock.patch.dict(os.environ, {"OPENCODE_BIN": "", "LJ_OPENCODE_BIN": ""}, clear=False), \
                 mock.patch("cli_runner.shutil.which", side_effect=fake_which):
                from cli_runner import resolve_opencode_bin
                resolved = resolve_opencode_bin()
            self.assertEqual(Path(resolved).resolve(), exe_path.resolve())

    def test_hunt_single_item_deepseek_uses_archived_auto_json_and_filters_forbidden(self):
        captured: dict[str, object] = {}

        def fake_run(cmd, cwd=None, env=None, **kwargs):
            captured["cmd"] = cmd
            cfg_path = Path(kwargs["extra_env"]["OPENCODE_CONFIG"])
            captured["perm"] = json.loads(cfg_path.read_text(encoding="utf-8"))["permission"]
            stdout = "\n".join([
                json.dumps({"type": "step_start", "part": {"type": "step-start"}}),
                json.dumps({
                    "type": "text",
                    "part": {
                        "type": "text",
                        "text": json.dumps([
                            "https://sci-hub.se/10.5465/amr.2009.0188",
                            "https://www.researchgate.net/publication/228315181",
                            "http://libgen.is/book/123",
                            "https://www.scribd.com/document/999",
                            "https://4cities.eu/wp-content/uploads/2021/11/alvesson.pdf",
                            "https://portal.research.lu.se/en/publications/problematization",
                        ]),
                    },
                }),
            ])
            return dict(returncode=0, stdout=stdout, stderr="", elapsed_sec=0, timed_out=False)

        with mock.patch("cli_runner.resolve_opencode_bin", return_value="opencode.exe"), \
             mock.patch.dict(os.environ, {"LJ_OPENCODE_MODEL": "fixture"}), \
             mock.patch("cli_runner.run_isolated_cli", side_effect=fake_run):
            urls = fetch_oa.hunt_single_item_deepseek(
                mode="opencode",
                title="Generating Research Questions Through Problematization",
                authors_year="Alvesson & Sandberg 2011",
                doi="10.5465/amr.2009.0188",
            )

        cmd = captured["cmd"]
        self.assertNotIn("--standalone", cmd)
        self.assertIn("--archived", cmd)
        self.assertIn("--auto", cmd)
        self.assertIn("--format", cmd)
        self.assertIn("json", cmd)
        self.assertEqual(captured["perm"]["websearch"], "allow")
        for capability in ("*", "bash", "read", "edit", "write", "webfetch"):
            self.assertEqual(captured["perm"][capability], "deny")
        self.assertEqual(list(urls.urls), [
            "https://4cities.eu/wp-content/uploads/2021/11/alvesson.pdf",
            "https://portal.research.lu.se/en/publications/problematization",
        ])

    def test_verify_pdf_rejects_book_review_and_flags_short_book_excerpt(self):
        with tempfile.TemporaryDirectory() as tmp:
            rev_pdf = Path(tmp) / "kuhn-book-review.pdf"
            rev_pdf.write_bytes(make_pdf_bytes([
                "BOOK REVIEWS\n377\nThe Structure of Scientific Revolutions by Thomas S. Kuhn (1962)\n"
                "This book review examines Kuhn's account of paradigms.",
                "Continued review commentary.",
                "Conclusion of book review.",
            ]))
            v_rev = verify_pdf.validate(
                rev_pdf,
                title="The Structure of Scientific Revolutions",
                authors_year="Kuhn 1962",
                kind="book",
            )
            self.assertEqual(v_rev["status"], "rejected")
            self.assertEqual(v_rev["role"], "book_review")

            excerpt_pdf = Path(tmp) / "popper-excerpt.pdf"
            excerpt_pdf.write_bytes(make_pdf_bytes([
                "1 A SURVEY OF SOME FUNDAMENTAL PROBLEMS\nThe Logic of Scientific Discovery\nKarl Popper 1959\n"
                "A scientist puts forward statements and tests them step by step."
            ] + [f"Chapter 1 excerpt page {i}" for i in range(2, 11)]))
            v_ex = verify_pdf.validate(
                excerpt_pdf,
                title="The Logic of Scientific Discovery",
                authors_year="Popper 1959",
                kind="book",
            )
            self.assertEqual(v_ex["status"], "needs-review")
            self.assertEqual(v_ex["role"], "book_excerpt")

    def test_fetch_oa_hunter_only_parallel_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            papers_dir = Path(tmp) / "papers"
            papers_dir.mkdir(parents=True)
            manifest = Path(tmp) / "m.json"
            manifest.write_text(json.dumps([
                {"slug": "2010-sandberg-gap", "doi": "10.1177/1350508410372151", "title": "Ways of constructing research questions", "authors_year": "Sandberg 2010"},
                {"slug": "1998-kerr-harking", "doi": "10.1207/s15327957pspr0203_4", "title": "HARKing: Hypothesizing After the Results are Known", "authors_year": "Kerr 1998"},
            ]), encoding="utf-8")
            p1 = make_pdf_bytes(["Ways of constructing research questions\nSandberg 2010\n10.1177/1350508410372151\nAbstract\nGap-spotting vs problematization."])
            p2 = make_pdf_bytes(["HARKing: Hypothesizing After the Results are Known\nKerr 1998\n10.1207/s15327957pspr0203_4\nAbstract\nPost hoc hypothesizing."])

            def fake_hunt(title, authors_year, doi, timeout_sec=60):
                slug = "sandberg" if "Sandberg" in authors_year else "kerr"
                return fetch_oa.HunterResult("ok", (f"https://repo.example.org/{slug}.pdf",))

            def fake_dl(url, timeout=40, referer="", extra_headers=None, retry_429=True):
                return (p1 if "sandberg" in url else p2), "ok", "ok", []

            with mock.patch.dict("os.environ", {"DEEPSEEK_API_KEY": "fixture"}), \
                 mock.patch.object(fetch_oa, "discover_oa_candidates", side_effect=AssertionError("must skip Stage 1 in --hunter-only")), \
                 mock.patch.object(fetch_oa, "hunt_single_item_deepseek", side_effect=fake_hunt), \
                 mock.patch.object(fetch_oa, "try_download_pdf", side_effect=fake_dl):
                rc = fetch_oa.main(["--online", "--privacy", "published", "--allow-agent",
                    "--manifest", str(manifest),
                    "--out-dir", str(papers_dir),
                    "--hunter", "deepseek",
                    "--hunter-only",
                    "--workers", "2",
                    "--hunter-workers", "2",
                ])
            self.assertEqual(rc, 0)
            self.assertTrue((papers_dir / "2010-sandberg-gap.pdf").exists())
            self.assertTrue((papers_dir / "1998-kerr-harking.pdf").exists())

    def test_pdf_to_md_skips_ocr_on_blank_no_image_pages(self):
        import pdf_to_md
        with tempfile.TemporaryDirectory() as tmp:
            blank_pdf = Path(tmp) / "blank-dividers.pdf"
            blank_pdf.write_bytes(make_pdf_bytes(["Title Page", "", "Chapter 1\nMain body text with sufficient words."]))
            with mock.patch.object(pdf_to_md, "_init_rapidocr", side_effect=AssertionError("should not initialize OCR on non-image blank pages")):
                pages, _, ocr_pages = pdf_to_md.extract_pages_pymupdf(blank_pdf, ocr_mode="auto", max_ocr_pages=40)
            self.assertEqual(len(pages), 3)
            self.assertEqual(ocr_pages, 0)


class TranscribeV1Tests(unittest.TestCase):
    def test_xiaoyuzhou_and_rss_resolution_helpers(self):
        html_doc = (
            '<html><head><meta property="og:title" content="EP0 汉洋：挖坑与媒介枷锁" />'
            '<meta property="og:audio" content="https://media.xyzcdn.net/ep0.m4a" /></head></html>'
        )
        info = fetch_audio.extract_xiaoyuzhou_audio_from_html(html_doc)
        self.assertEqual(info["audio_url"], "https://media.xyzcdn.net/ep0.m4a")
        self.assertIn("汉洋", info["title"])

        rss = (
            b'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
            b'<title>Buzaichang</title>'
            b'<item><title>S2E7 Content Creator Dilemma</title>'
            b'<enclosure url="https://cdn.example.org/s2e7.mp3" type="audio/mpeg" /></item>'
            b'</channel></rss>'
        )
        eps = fetch_audio.parse_rss_episodes(rss)
        self.assertEqual(len(eps), 1)
        matched = fetch_audio.match_rss_episode(eps, "S2E7 Dilemma")
        self.assertIsNotNone(matched)
        self.assertEqual(matched["audio_url"], "https://cdn.example.org/s2e7.mp3")

    def test_anti_hallucination_punctuation_and_bundle_output(self):
        self.assertEqual(fetch_audio.clean_cjk_punctuation("你好,重轻?这是测试!"), "你好，重轻？这是测试！")
        self.assertTrue(fetch_audio.is_hallucination_segment("请不吝点赞订阅转发打赏支持明镜与点点栏目"))
        self.assertTrue(fetch_audio.is_hallucination_segment("请使用规范的中文标点。"))
        self.assertTrue(fetch_audio.is_hallucination_segment("这个词很关键，这个词很关键，这个词很关键，这个词很关键"))
        self.assertFalse(fetch_audio.is_hallucination_segment("重轻和汉洋聊了 The Creative Act 和 Pomplamoose。"))

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "transcripts"
            segs = [
                {"start": 0.0, "end": 4.5, "text": "欢迎来到本期节目，今天聊创意行为。"},
                {"start": 65.2, "end": 71.0, "text": "关于着力即差，Jack Conte 也有类似观察。"},
            ]
            res = fetch_audio.write_transcript_bundle(
                out_dir,
                "demo-ep",
                segs,
                {
                    "show": "测试播客",
                    "title": "EP1 测试",
                    "page_url": "https://example.org/ep1",
                    "audio_url": "https://cdn.example.org/ep1.m4a",
                    "asr_engine": "faster-whisper/large-v3/cuda/float16",
                    "duration_sec": 75.0,
                    "speech_coverage": 0.94,
                    "audio_sha256": "abc123",
                },
            )
            md_txt = Path(res["md_path"]).read_text(encoding="utf-8")
            self.assertIn("<!-- audio-t00:00:00 -->", md_txt)
            self.assertIn("verification_status: asr_unproofread", md_txt)
            self.assertTrue(Path(res["srt_path"]).is_file())
            self.assertTrue(Path(res["jsonl_path"]).is_file())
            prov_lines = (out_dir / "_provenance.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(prov_lines), 1)
            self.assertEqual(json.loads(prov_lines[0])["source_format"], "audio_asr")


class CpuGuardTests(unittest.TestCase):
    def test_cpu_guard_applies_thread_limits_and_windows_job_cap(self):
        import cpu_guard

        info = cpu_guard.apply_cpu_guard()
        self.assertGreaterEqual(info["num_threads"], 2)
        self.assertLessEqual(info["num_threads"], 6)
        self.assertGreaterEqual(info["ocr_threads"], 2)
        self.assertLessEqual(info["ocr_threads"], 4)
        self.assertEqual(os.environ.get("OMP_WAIT_POLICY"), "PASSIVE")
        self.assertEqual(os.environ.get("KMP_BLOCKTIME"), "0")
        if os.name == "nt":
            self.assertTrue(info["win_job_cap_applied"])

    def test_shared_rapidocr_passes_explicit_thread_caps(self):
        import cpu_guard

        calls = []

        class FakeRapidOCR:
            def __init__(self, **kwargs):
                calls.append(kwargs)

        fake_mod = type("FakeMod", (), {"RapidOCR": FakeRapidOCR})
        with mock.patch.dict(sys.modules, {"rapidocr_onnxruntime": fake_mod}), \
             mock.patch.object(cpu_guard, "_RAPIDOCR_SINGLETON", None), \
             mock.patch.object(cpu_guard, "_RAPIDOCR_INITIALIZED", False):
            a = cpu_guard.get_shared_rapidocr()
            b = cpu_guard.get_shared_rapidocr()
        self.assertIs(a, b)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["inter_op_num_threads"], 1)
        self.assertGreaterEqual(calls[0]["intra_op_num_threads"], 2)
        self.assertLessEqual(calls[0]["intra_op_num_threads"], 4)


if __name__ == "__main__":
    unittest.main()
