"""Unit tests for official DeepSeek Search/Fetch/Web-Tools integration across lj-search & lj-fetch."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SUITE = Path(__file__).resolve().parents[1]
for _rel in ("_shared", "lj-search/scripts", "lj-fetch/scripts"):
    _p = str(SUITE / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

import deepseek_tools  # noqa: E402
import discover_sources  # noqa: E402
import fetch_oa  # noqa: E402
import fetch_web  # noqa: E402
import multi_frame  # noqa: E402
import run_local_seeds  # noqa: E402


class DeepSeekToolsIntegrationTests(unittest.TestCase):
    def test_compress_search_query_enforces_128_chars_and_strips_filetype(self):
        long_q = (
            '"Evaluating Long-Term Effectiveness of Community-Based Conservation Interventions '
            'for Snow Leopards Across High-Altitude Pastoralist Landscapes in Central Asia" '
            'filetype:pdf lang:en after:2020 -site:researchgate.net'
        )
        out = deepseek_tools.compress_search_query(long_q)
        self.assertLessEqual(len(out), 128)
        self.assertNotIn("filetype:", out.lower())
        self.assertIn("lang:en", out)
        self.assertEqual(out.count('"') % 2, 0)

    def test_build_paper_search_query_fits_128_and_excludes_piracy(self):
        q = deepseek_tools.build_paper_search_query(
            title="A Very Long Ecological Paper Title: Including a Detailed Subtitle About Trophic Cascades in Alpine Grasslands Worldwide",
            authors_year="Li, Zhang & Wang (2025)",
            doi="10.1000/test.2025",
        )
        self.assertLessEqual(len(q), 128)
        self.assertIn("pdf", q.lower())
        self.assertIn("-site:researchgate.net", q)
        self.assertNotIn("filetype:", q.lower())

    def test_extract_pdf_links_from_markdown_resolves_relative_and_filters_piracy(self):
        md = (
            "## Full text\n"
            "- [Download PDF](/bitstreams/abc-123/download)\n"
            "- [Pirate](https://sci-hub.se/10.1000/bad)\n"
            "- [Mirror](https://ora.ox.ac.uk/objects/uuid:1/files/paper.pdf)\n"
        )
        links = deepseek_tools.extract_pdf_links_from_markdown(md, base_url="https://irgrid.ac.cn/handle/1471x/1")
        self.assertIn("https://irgrid.ac.cn/bitstreams/abc-123/download", links)
        self.assertIn("https://ora.ox.ac.uk/objects/uuid:1/files/paper.pdf", links)
        self.assertTrue(all("sci-hub" not in u for u in links))
        self.assertEqual(deepseek_tools._clean_result_url("https://example.org/a.pdf#4#8#4"), "https://example.org/a.pdf")
        self.assertEqual(deepseek_tools._clean_result_url("https://example.org/page.html#1"), "https://example.org/page.html")

    def test_hunt_single_item_deepseek_api_uses_search_and_repo_landing_fetch(self):
        fake_search_res = {
            "ok": True,
            "status": "ok",
            "http_status": 200,
            "query_sent": "snow leopard pdf",
            "results": [
                {"title": "Pirate", "url": "https://sci-hub.se/10.1/x", "rerank_score": 2.9, "authority": 4},
                {"title": "Oxford Repo", "url": "https://ora.ox.ac.uk/objects/uuid:999", "rerank_score": 2.2, "authority": 4},
            ],
            "elapsed_sec": 0.5,
            "error": "",
        }
        fake_fetch_res = {
            "ok": True,
            "status": "ok",
            "http_status": 200,
            "title": "Oxford Repo",
            "content": "Download [Author Accepted Manuscript](/objects/uuid:999/files/aam.pdf)",
            "elapsed_sec": 1.1,
            "error": "",
        }
        with mock.patch.object(fetch_oa, "has_deepseek_api_key", return_value=True), \
             mock.patch.object(fetch_oa, "deepseek_search", return_value=fake_search_res), \
             mock.patch.object(fetch_oa, "deepseek_fetch", return_value=fake_fetch_res):
            urls = fetch_oa.hunt_single_item_deepseek_api(
                title="Snow Leopard Conservation",
                authors_year="Li (2024)",
                doi="",
            )
        self.assertEqual(urls[0], "https://ora.ox.ac.uk/objects/uuid:999/files/aam.pdf")
        self.assertTrue(all("sci-hub" not in u for u in urls))

    def test_discover_sources_deepseek_web_adapter_and_privacy_gate(self):
        fake_res = {
            "ok": True,
            "status": "ok",
            "http_status": 200,
            "query_sent": "雪豹保护 lang:zh",
            "results": [
                {
                    "title": "三江源雪豹种群调查报告",
                    "url": "https://www.shanshui.org/report-2025.pdf",
                    "snippet": "报告摘要",
                    "summary": "详细报告摘要内容。",
                    "site_name": "山水自然保护中心",
                    "date": "2025-10-23T00:00:00+00:00",
                    "rerank_score": 2.4,
                    "authority": 4,
                },
                {
                    "title": "低质量广告页",
                    "url": "https://spam.example.com/ad",
                    "snippet": "low",
                    "summary": "low",
                    "rerank_score": 0.4,
                    "authority": 0,
                },
            ],
            "elapsed_sec": 0.7,
            "error": "",
        }
        with mock.patch.object(discover_sources, "has_deepseek_api_key", return_value=True), \
             mock.patch.object(discover_sources, "deepseek_search", return_value=fake_res):
            recs, log = discover_sources.search_deepseek_web("雪豹保护", year_from=2020, limit=10, lang_filter="zh")
        self.assertEqual(log["status"], "ok")
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["year"], 2025)
        self.assertEqual(recs[0]["oa_pdf_url"], "https://www.shanshui.org/report-2025.pdf")
        self.assertEqual(recs[0]["routes"], ["deepseek:search"])

    def test_multi_frame_routes_zh_and_bucket_c_to_deepseek_when_enabled(self):
        frames = [{
            "lineage": "hydrogen",
            "model": "test",
            "status": "ok",
            "frame": {
                "coordinate_axes": ["Snow leopard"],
                "regional_languages": ["en", "zh"],
                "queries": [
                    {"phrases": ["雪豹 栖息地"], "lang": "zh", "bucket": "A", "granularity": "macro", "genre_hint": "any"},
                    {"phrases": ["conservation intervention failure"], "lang": "en", "bucket": "C", "granularity": "macro", "genre_hint": "any"},
                    {"phrases": ["snow leopard diet"], "lang": "en", "bucket": "A", "granularity": "macro", "genre_hint": "article"},
                ],
            },
        }]
        plan = multi_frame.compile_query_plan("snow leopard", frames, include_deepseek_search=True)
        by_lang_b = {(q["lang"], q["bucket"]): q["target_sources"] for q in plan["queries"]}
        self.assertIn("deepseek", by_lang_b[("zh", "A")])
        self.assertIn("deepseek", by_lang_b[("en", "C")])
        self.assertNotIn("deepseek", by_lang_b[("en", "A")])

    def test_run_deepseek_seed_api_backend_writes_seed_report(self):
        fake_chat = {
            "ok": True,
            "status": "ok",
            "http_status": 200,
            "text": (
                "## 一、中文与跨文化语境独有机制及盲区\n"
                "- 机制一：高海拔牧民社区共管与人兽冲突补偿的动态反馈机制。\n"
                "- 机制二：跨边界保护地廊道连通性与政策尺度错配。\n\n"
                "## 二、高信号中文与跨文化一手文献及访谈种子清单\n"
                "**山水自然保护中心. 2025. 《三江源地区雪豹种群调查报告》. 青海省林草局. https://www.shanshui.org/report.pdf** — 系统性基线调查。\n"
                "**迟翔文等. 2019. 《三江源国家公园雪豹和岩羊生境适宜性分析》. 兽类学报.** — 定量生境模型分析。\n"
            ),
            "reasoning": "",
            "annotations": [],
            "usage": {},
            "elapsed_sec": 4.2,
            "error": "",
        }
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            with mock.patch.object(run_local_seeds, "has_deepseek_api_key", return_value=True), \
                 mock.patch.object(run_local_seeds, "deepseek_web_chat", return_value=fake_chat):
                r = run_local_seeds.run_deepseek_seed("雪豹保护", "", td, "snow-leopard", "lab-internal", "opencode-go/deepseek-v4.1-flash", 60, backend="api")
            self.assertEqual(r["status"], "ok")
            self.assertEqual(r["backend"], "deepseek-api-web-search")
            self.assertTrue((td / "dr-deepseek-seed.md").is_file())

    def test_fetch_web_refuses_pdfs_and_saves_public_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            pdf_res = fetch_web.fetch_web_item(url="https://example.org/paper.pdf", out_dir=td)
            self.assertEqual(pdf_res["status"], "skipped_pdf")

            fake_fetch = {
                "ok": True,
                "status": "ok",
                "http_status": 200,
                "title": "Public Conservation Essay",
                "content": "# Public Conservation Essay\n\n" + ("Detailed field notes on alpine conservation. " * 6),
                "elapsed_sec": 1.2,
                "error": "",
            }
            with mock.patch.object(fetch_web, "has_deepseek_api_key", return_value=True), \
                 mock.patch.object(fetch_web, "deepseek_fetch", return_value=fake_fetch):
                ok_res = fetch_web.fetch_web_item(
                    url="https://example.org/essays/alpine-conservation",
                    out_dir=td,
                    slug="alpine-essay",
                    backend="deepseek",
                )
            self.assertEqual(ok_res["status"], "ok")
            self.assertTrue((td / "alpine-essay.md").is_file())
            self.assertTrue((td / "_provenance.jsonl").is_file())


if __name__ == "__main__":
    unittest.main()
