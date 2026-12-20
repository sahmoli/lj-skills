"""Regression tests for WF02 v6.0 speed, concurrency, subprocess isolation & security hardening."""
from __future__ import annotations

import concurrent.futures
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SUITE = Path(__file__).resolve().parents[1]
for _rel in ("_shared", "lj-search/scripts", "lj-search/scripts", "lj-read/scripts", "lj-synthesis/scripts"):
    _p = str(SUITE / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

import batch_deep_read  # noqa: E402
import cli_runner  # noqa: E402
import discover_sources  # noqa: E402
import extract_rcs  # noqa: E402
import fetch_oa  # noqa: E402
import run_local_seeds  # noqa: E402
import semantic_screen  # noqa: E402
import verify_synthesis  # noqa: E402


class Wf02V6HardeningTests(unittest.TestCase):
    def test_run_isolated_cli_kills_grandchild_without_pipe_deadlock(self):
        # Verify CREATE_SUSPENDED + ResumeThread normal execution first
        ok_res = cli_runner.run_isolated_cli([sys.executable, "-c", "print('hello_suspended')"], timeout_sec=10)
        self.assertEqual(ok_res["returncode"], 0)
        self.assertIn("hello_suspended", ok_res["stdout"])

        # Spawn a Python child that spawns a grandchild sleeping 30s with inherited stdout,
        # while timeout_sec=1. Must return within <4s without hanging!
        code = (
            "import subprocess, sys, time; "
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
            "time.sleep(30)"
        )
        t0 = time.monotonic()
        res = cli_runner.run_isolated_cli([sys.executable, "-c", code], timeout_sec=1)
        elapsed = time.monotonic() - t0
        self.assertTrue(res["timed_out"])
        self.assertEqual(res["returncode"], 124)
        self.assertLess(elapsed, 5.0, "Grandchild process must never hang temp-file/Job-Object runner")

    def test_run_isolated_cli_concurrent_threadpool_zero_suspend_deadlock(self):
        def _worker(idx: int):
            return idx, cli_runner.run_isolated_cli([sys.executable, "-c", f"print('ok-{idx}')"], timeout_sec=10)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(_worker, range(16)))

        for idx, res in results:
            self.assertFalse(res["timed_out"], f"Concurrent worker {idx} froze/timed out: {res}")
            self.assertEqual(res["returncode"], 0, f"Worker {idx} failed: {res}")
            self.assertEqual(res["stdout"].strip(), f"ok-{idx}")

    @unittest.skipUnless(os.name == "nt", "Windows CREATE_SUSPENDED fail-fast check")
    def test_run_isolated_cli_resume_failure_fails_fast_without_hanging(self):
        with mock.patch.object(cli_runner, "_resume_windows_process", return_value=False):
            t0 = time.monotonic()
            res = cli_runner.run_isolated_cli([sys.executable, "-c", "import time; time.sleep(15)"], timeout_sec=15)
            elapsed = time.monotonic() - t0
        self.assertFalse(res["timed_out"])
        self.assertEqual(res["returncode"], 1)
        self.assertLess(elapsed, 4.0)
        self.assertIn("resume", res["stderr"].lower())

    def test_grok_runner_enforces_strict_tool_allowlist_and_denies_shell_read_write(self):
        captured: dict[str, object] = {}

        def fake_iso(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["stdin_text"] = kwargs.get("stdin_text")
            return {"returncode": 0, "timed_out": False, "elapsed_sec": 1.2, "stdout": "## 1. Signals\nOk", "stderr": ""}

        with mock.patch.object(cli_runner, "resolve_grok_bin", return_value="grok"), \
             mock.patch.object(cli_runner, "run_isolated_cli", side_effect=fake_iso):
            res = cli_runner.run_grok_prompt("Test topic", model="fixture", search_only=True, effort="low")

        self.assertTrue(res["ok"])
        self.assertEqual(res["model"], "fixture")
        cmd = captured["cmd"]
        self.assertIn("-p", cmd)
        self.assertIn("fixture", cmd)
        self.assertNotIn("fixture-build-fast", cmd)
        self.assertNotIn("--add-dir", cmd)
        # Must strictly lock tools to web_search AND explicitly deny Bash/Edit/Write/Read/WebFetch/MCPTool
        tools_idx = cmd.index("--tools")
        self.assertEqual(cmd[tools_idx + 1], "web_search")
        for forbidden in ("Bash", "Edit", "Write", "Read", "Grep", "WebFetch", "MCPTool"):
            self.assertIn(forbidden, cmd)

    @mock.patch.dict(os.environ, {"LJ_LOCAL_METRICS": "1"})
    def test_telemetry_never_logs_prompts_or_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            with mock.patch("local_cache.cache_home", return_value=td / "cache"):
                cli_runner.log_stage_telemetry(
                    td,
                    stage="local-seed",
                    engine="deepseek",
                    model="deepseek/deepseek-chat",
                    status="ok",
                    elapsed_sec=12.345,
                    items_count=18,
                )
                raw = (td / "cache/telemetry/_telemetry.jsonl").read_text(encoding="utf-8").strip()
            rec = json.loads(raw)
            self.assertEqual(set(rec.keys()), {"ts", "stage", "engine", "model", "status", "elapsed_sec", "items_count"})

    def test_parse_seed_report_accepts_bulleted_citations_and_rejects_bold_headings(self):
        md = (
            "# Seed Report\n"
            "- **1. The 2020 Replication Turn**\n"
            "- **Section 2: 2024 AI Benchmarks**\n"
            "- **Hamming, R. W. 1986. \"You and Your Research\". Bell Communications Research Seminar.** — Classic talk.\n"
            "1. **严耕望. 2007. 《治史三书》. 上海人民出版社** — 治史门径与证据尺度。\n"
            "- **Si, Yang, and Hashimoto. 2024. \"Can LLMs Generate Novel Research Ideas?\". arXiv:2409.04109** — Empirical study.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            rp = Path(tmp) / "dr-chatgpt-seed.md"
            rp.write_text(md, encoding="utf-8")
            recs, dois, books = discover_sources.parse_seed_report(rp)

        titles = [r["title"] for r in recs]
        self.assertIn("You and Your Research", titles)
        self.assertIn("治史三书", titles)
        self.assertIn("Can LLMs Generate Novel Research Ideas?", titles)
        self.assertEqual(len(recs), 3, "Bold section headings with years must NOT be misparsed as citations")

    def test_semantic_screen_batch_id_isolation_and_no_unapproved_fallback(self):
        records = [
            {"title": "Paper Zero", "work_type": "journal-article", "routes": ["openalex:seed"]},
            {"title": "Paper One", "work_type": "journal-article", "routes": ["openalex:seed"]},
        ]

        # A bad batch cannot trigger an implicit change of processor.
        def fake_llm_batch(prompt, model, backend, timeout):
            if backend == "opencode":
                return {"scores": [{"id": 999, "score": 0, "facet": "off_topic", "reason": "injected"}]}, "ok"
            return {
                "scores": [
                    {"id": 0, "score": 3, "facet": "meta_theory", "reason": "核心命中"},
                    {"id": 1, "score": 0, "facet": "off_topic", "reason": "无关噪音"},
                ]
            }, "ok"

        # Non-ASCII superscript digit "²" must NEVER crash _filter_valid_batch_rows
        rows_sup = semantic_screen._filter_valid_batch_rows({"scores": [{"id": "²", "score": 3}, {"id": "1", "score": 2}]}, {0, 1})
        self.assertEqual(len(rows_sup), 1)
        self.assertEqual(rows_sup[0]["id"], 1)

        with mock.patch.object(semantic_screen, "_run_llm_batch", side_effect=fake_llm_batch):
            blocked = semantic_screen.screen_records(records, topic="科研品味", batch_size=25,
                                                       backend="opencode", model="fixture")
            self.assertEqual(blocked["screened_count"], 0)
            self.assertEqual(blocked["unscreened_count"], 2)
            summary = semantic_screen.screen_records(records, topic="科研品味", batch_size=25,
                                                     backend="agent", model="fixture")

        self.assertEqual(summary["screened_count"], 2)
        self.assertEqual(records[0]["semantic_score"], 3)
        self.assertFalse(records[0]["suggest_exclusion"])
        self.assertEqual(records[1]["semantic_score"], 0)
        self.assertTrue(records[1]["suggest_exclusion"])
        self.assertNotIn("is_noise", records[1])
        self.assertFalse(summary["eligibility_decided"])
        self.assertTrue(all(st.startswith("agent:") for st in summary["batch_statuses"]))

    def test_fetch_oa_skips_closed_books_in_hunter_caps_budget_and_disambiguates_slugs(self):
        with tempfile.TemporaryDirectory() as tmp:
            papers_dir = Path(tmp) / "papers"
            papers_dir.mkdir()
            manifest = Path(tmp) / "m.json"
            wanted_out = Path(tmp) / "wanted.md"
            manifest.write_text(json.dumps([
                {"slug": "dup-slug", "doi": "10.1000/a", "kind": "book", "title": "Closed Commercial Monograph", "year": 1990},
                {"slug": "dup-slug", "doi": "10.1000/b", "kind": "paper", "title": "Older Closed Paper", "year": 1998},
                {"slug": "recent-waf", "doi": "10.1000/c", "kind": "paper", "title": "Recent WAF Paper", "year": 2024},
            ]), encoding="utf-8")

            hunted_titles: list[str] = []

            def fake_discover(doi="", **kwargs):
                if doi == "10.1000/c":
                    return {"doi": doi}, [{"url": "https://example.org/waf", "source_api": "unpaywall", "priority": 20, "version": "", "license": "", "oa_status": "", "headers": {}}]
                return {"doi": doi}, []

            def fake_download(url, **kwargs):
                return None, "waf-html", "waf-html", []

            def fake_hunt(title, authors_year, doi, timeout_sec=45):
                hunted_titles.append(title)
                return fetch_oa.HunterResult("empty")

            with mock.patch.dict("os.environ", {"DEEPSEEK_API_KEY": "fixture"}), \
                 mock.patch.object(fetch_oa, "discover_oa_candidates", side_effect=fake_discover), \
                 mock.patch.object(fetch_oa, "discover_title_twin_candidates", return_value=[]), \
                 mock.patch.object(fetch_oa, "try_download_pdf", side_effect=fake_download), \
                 mock.patch.object(fetch_oa, "hunt_single_item_deepseek", side_effect=fake_hunt):
                rc = fetch_oa.main(["--online", "--privacy", "published", "--allow-agent",
                    "--manifest", str(manifest),
                    "--out-dir", str(papers_dir),
                    "--wanted-out", str(wanted_out),
                    "--hunter", "deepseek",
                    "--hunter-max-items", "1",
                    "--hunter-timeout", "30",
                ])

            self.assertEqual(rc, 0)
            # Book skipped; between 2 papers with max-items=1, Recent WAF Paper (2024 + waf) must win priority!
            self.assertEqual(hunted_titles, ["Recent WAF Paper"])
            wtxt = wanted_out.read_text(encoding="utf-8")
            self.assertIn("`dup-slug.pdf`", wtxt)
            self.assertIn("`dup-slug-2.pdf`", wtxt)
            self.assertIn("`recent-waf.pdf`", wtxt)

    def test_extract_rcs_incremental_sha256_cache_reuses_unchanged_and_invalidates_on_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            md1 = td / "doc1.md"
            md2 = td / "doc2.md"
            out = td / "rcs.jsonl"
            md1.write_text("---\nslug: doc1\ntitle: Research Taste\npdf_file: doc1.pdf\n---\n<!-- pdf-p0001 -->\nResearch taste guides problem choice in science (n = 42).\n", encoding="utf-8")
            md2.write_text("---\nslug: doc2\ntitle: Calibration\npdf_file: doc2.pdf\n---\n<!-- pdf-p0002 -->\nCalibration of research taste requires negative feedback.\n", encoding="utf-8")

            rc1 = extract_rcs.main(["--dir", str(td), "--question", "research taste", "--incremental", "--out", str(out)])
            self.assertEqual(rc1, 0)
            rows1 = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual(len(rows1), 2)

            # Corrupt/null JSONL line must be ignored cleanly without crashing incremental loader
            out.write_text("null\n" + out.read_text(encoding="utf-8"), encoding="utf-8")

            # Second run with unchanged files must reuse both without calling extract_rcs_from_md!
            with mock.patch.object(extract_rcs, "extract_rcs_from_md", wraps=extract_rcs.extract_rcs_from_md) as spy:
                rc2 = extract_rcs.main(["--dir", str(td), "--question", "research taste", "--incremental", "--out", str(out)])
                self.assertEqual(rc2, 0)
                self.assertEqual(spy.call_count, 0, "Unchanged files must hit SHA-256 incremental cache")

            # Editing md2 must re-extract ONLY md2 (call_count == 1)
            md2.write_text(md2.read_text(encoding="utf-8") + "\nAdditional anomaly paragraph on research taste.\n", encoding="utf-8")
            with mock.patch.object(extract_rcs, "extract_rcs_from_md", wraps=extract_rcs.extract_rcs_from_md) as spy2:
                rc3 = extract_rcs.main(["--dir", str(td), "--question", "research taste", "--incremental", "--out", str(out)])
                self.assertEqual(rc3, 0)
                self.assertEqual(spy2.call_count, 1)

    def test_run_local_seeds_rejects_prose_with_zero_parsed_citations(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            fake_res = {"ok": True, "status": "ok", "elapsed_sec": 2.1, "text": "## 一、说明\n" + ("这是一段没有任何粗体引文的长文字说明。" * 18), "error": "", "bin": "oc"}
            with mock.patch.object(run_local_seeds, "run_opencode_prompt", return_value=fake_res):
                r = run_local_seeds.run_deepseek_seed("科研品味", "", td, "taste", "published", "m", 30)
            self.assertEqual(r["status"], "error")
            self.assertFalse((td / "dr-deepseek-seed.md").exists(), "Must not write seed file when 0 citations parsed")

    def test_agy_runner_routes_large_prompts_via_add_dir_file_and_enforces_sandbox(self):
        captured: dict[str, object] = {}

        def fake_iso(cmd, **kwargs):
            captured["cmd"] = cmd
            idx = cmd.index("--add-dir")
            add_dir = Path(cmd[idx + 1])
            pfile = add_dir / "agent-prompt.md"
            captured["staged_exists"] = pfile.is_file()
            captured["staged_text"] = pfile.read_text(encoding="utf-8") if pfile.is_file() else ""
            return {"returncode": 0, "timed_out": False, "elapsed_sec": 1.5, "stdout": "OK_STAGED", "stderr": ""}

        big_prompt = "Header\n" + ("Empirical data line.\n" * 600)
        with mock.patch.object(cli_runner, "resolve_agy_bin", return_value="agy.exe"), \
             mock.patch.object(cli_runner, "run_isolated_cli", side_effect=fake_iso):
            res = cli_runner.run_agy_prompt(big_prompt, model="mock-map", timeout_sec=90)

        self.assertTrue(res["ok"])
        self.assertEqual(res["text"], "OK_STAGED")
        cmd = captured["cmd"]
        self.assertIn("--sandbox", cmd)
        self.assertIn("--mode", cmd)
        self.assertIn("plan", cmd)
        self.assertIn("--disable-slash-commands", cmd)
        self.assertTrue(any(str(a).startswith("-p=Read the entire file") for a in cmd))
        self.assertTrue(captured["staged_exists"])
        self.assertEqual(captured["staged_text"], big_prompt)

    def test_batch_deep_read_splits_giant_files_routes_supplied_models_preserves_lock_and_caches_incrementally(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            raw = td / "raw"
            raw.mkdir()
            out_dir = td / "batches"
            reduce_out = td / "dossier.md"

            # Giant anchored book (~2800 chars with batch_chars=1100) + small paper -> must split cleanly at page anchors
            pages = [f"<!-- pdf-p{i:04d} -->\nEcological evidence paragraph {i}: " + ("measurement " * 28) + "\n" for i in range(1, 7)]
            book_md = raw / "a_big_book.md"
            book_md.write_text("---\nslug: a-big-book\ntitle: Big Ecology Book\n---\n" + "".join(pages), encoding="utf-8")
            paper_md = raw / "b_paper.md"
            paper_md.write_text("---\nslug: b-paper\ntitle: Empirical Test\n---\n<!-- pdf-p0001 -->\nSample n = 48 lizards.\n", encoding="utf-8")

            # Seed existing dossier with human-written Author Lock that MUST survive Reduce intact!
            existing_lock = (
                "## 我的直觉、困惑与主线草稿 (Author Lock)\n"
                "<!-- Human authorship lock: AI and scripts must preserve byte-for-byte -->\n"
                "- 初始问题与直觉：不能丢掉这段人手直觉。"
            )
            reduce_out.write_text(
                "---\nkind: dossier\nmode: dossier\ntopic: t\ntitle: T\nprovenance: ai-draft\nprivacy: lab-internal\nsource_count: 1\nupdated: 2026-11-26\n---\n\n"
                + existing_lock + "\n\n## Changelog\n- old\n",
                encoding="utf-8",
            )

            parts = batch_deep_read.split_large_source(book_md.read_text(encoding="utf-8"), 1100, header_prefix="slug: a-big-book")
            self.assertGreaterEqual(len(parts), 2)
            self.assertTrue(all(len(p) <= 1100 for p in parts))
            self.assertTrue(any("<!-- pdf-p0004 -->" in p for p in parts))

            import hashlib
            grant = ["--privacy", "published", "--allow-agent", "--map-model", "mock-map",
                     "--reduce-model", "mock-reduce", "--expect-reduce-sha256",
                     hashlib.sha256(reduce_out.read_bytes()).hexdigest()]
            calls: list[tuple[str, int]] = []

            def fake_agy(prompt, *, model="mock-map", timeout_sec=180, **kwargs):
                calls.append((model, len(prompt)))
                if model == "mock-reduce":
                    return {
                        "ok": True, "status": "ok", "elapsed_sec": 2.0, "error": "", "bin": "agy",
                        "text": "# T · Cross-Source Synthesis Dossier\n\n## 我的直觉、困惑与主线草稿 (Author Lock)\n- OVERWRITTEN_DRAFT\n\n## 一、全景坐标与核心张力\n\n核心张力实测 (`n = 48`)。\n",
                    }
                return {"ok": True, "status": "ok", "elapsed_sec": 1.0, "error": "", "bin": "agy", "text": "## 精读摘记\n- Measured `n = 48` (`p.1`)."}

            with mock.patch.object(batch_deep_read, "run_agy_prompt", side_effect=fake_agy):
                rc1 = batch_deep_read.main([*grant,
                    "--dir", str(raw), "--question", "ecology taste", "--out-dir", str(out_dir),
                    "--reduce-out", str(reduce_out), "--batch-chars", "1100", "--workers", "2",
                ])
            self.assertEqual(rc1, 0)
            map_calls = [m for m, _ in calls if m == "mock-map"]
            reduce_calls = [m for m, _ in calls if m == "mock-reduce"]
            self.assertGreaterEqual(len(map_calls), 3)
            self.assertEqual(len(reduce_calls), 1)

            dossier_txt = reduce_out.read_text(encoding="utf-8")
            self.assertIn("不能丢掉这段人手直觉", dossier_txt)
            self.assertNotIn("OVERWRITTEN_DRAFT", dossier_txt)
            self.assertEqual(verify_synthesis.managed_privacy(dossier_txt), "lab-internal")
            vres = verify_synthesis.verify_content(dossier_txt, reduce_out, td)
            self.assertTrue(vres["ok"], f"Generated dossier must pass verify_synthesis: {vres['errors']}")

            # Second incremental run without changes must reuse ALL Map batches (0 Map calls)!
            calls.clear()
            with mock.patch.object(batch_deep_read, "run_agy_prompt", side_effect=fake_agy):
                rc2 = batch_deep_read.main([*grant,
                    "--dir", str(raw), "--question", "ecology taste", "--out-dir", str(out_dir), "--batch-chars", "1100",
                ])
            self.assertEqual(rc2, 0)
            self.assertEqual(len(calls), 0, "Unchanged batches must hit SHA-256 batch-index.json cache")


if __name__ == "__main__":
    unittest.main()
