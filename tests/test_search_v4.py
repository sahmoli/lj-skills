"""Offline CI regression tests for `lj-search` v4 (Multi-Search, Unicode dedup, stratified RRF, Chinese/CNKI & editorial HTML cockpit)."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

SUITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUITE / "_shared"))
sys.path.insert(0, str(SUITE / "lj-search" / "scripts"))

import analyze_landscape  # noqa: E402
import corpus_index  # noqa: E402
import corpus_schema  # noqa: E402
import discover_sources  # noqa: E402
import multi_frame  # noqa: E402
import semantic_screen  # noqa: E402


class SearchV4Tests(unittest.TestCase):
    def test_provenance_only_transcripts_refresh_local_roles_and_keep_acquisition(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw, cache = Path(tmp) / "raw", Path(tmp) / "cache"
            papers = raw / "papers"
            papers.mkdir(parents=True)
            study = papers / "study.md"
            study.write_text("# Independent forest census\n\nField detection.\n", encoding="utf-8")
            title = "Forest census field detection"
            rows = []
            for number in range(85):
                slug = f"episode-{number}"
                caption_title = title if number == 0 else f"{title} episode {number}"
                # The ledger key may be the frontmatter slug or the file stem.
                filename = "recording" if number == 0 else slug
                (papers / f"{filename}.md").write_text(
                    f"---\nslug: {slug}\ntitle: {caption_title}\n---\n{caption_title}\n", encoding="utf-8")
                label = {"role": "transcript"} if number == 0 else {"source_kind": "youtube_captions"}
                rows.append({"slug": slug, "title": caption_title, **label})
            rows.append({"slug": "recording", "title": title, "kind": "paper"})

            ledger = papers / "_provenance.jsonl"

            def write_ledger(entries):
                ledger.write_text("\n".join(json.dumps(row) for row in entries) + "\n", encoding="utf-8")

            write_ledger(rows)
            terms = ["forest census", "field detection"]
            paper = {"title": title, "doi": "10.1000/detection", "work_type": "journal-article"}
            with (
                mock.patch.object(corpus_index, "cache_home", return_value=cache),
                mock.patch("local_cache.cache_home", return_value=cache),
            ):
                # Build the old snapshot against these same ledger and Markdown timestamps.
                legacy_path = cache / "corpus-fts-v2.sqlite"
                with (
                    mock.patch.object(corpus_index, "CORPUS_DB_NAME", legacy_path.name),
                    mock.patch.object(corpus_index, "is_scholarly_source", return_value=True),
                ):
                    stale = corpus_index.recall_all_media_fts(raw, terms, 40, scholarly=True)
                self.assertEqual(len(stale), 40)
                self.assertNotIn(str(study), {item["local_path"] for item in stale})
                with closing(sqlite3.connect(legacy_path)) as db:
                    db.execute("ALTER TABLE sources DROP COLUMN scholarly")
                    db.commit()

                with mock.patch.object(discover_sources, "_recall_local", side_effect=AssertionError("FTS bypassed")):
                    refreshed = discover_sources.recall_local_all_media(raw, terms, 40)
                self.assertEqual([Path(item["local_path"]) for item in refreshed], [study])
                self.assertTrue((cache / corpus_index.CORPUS_DB_NAME).is_file())
                self.assertTrue(legacy_path.is_file())

                with mock.patch.object(corpus_index, "recall_all_media_fts", side_effect=sqlite3.OperationalError):
                    fallback = discover_sources.recall_local_all_media(raw, terms, 40)
                self.assertEqual([Path(item["local_path"]) for item in fallback], [study])
                for heads in (None, {}):
                    with self.subTest(fallback=heads is not None):
                        records = [dict(paper)]
                        discover_sources.mark_local_holdings(records, papers, raw, heads=heads)
                        self.assertFalse(records[0]["in_local_corpus"])
                        self.assertEqual([row["doi"] for row in discover_sources.build_fetch_manifest(records)["papers"]],
                                         [paper["doi"]])

                # On a warm v3 cache, changing only the ledger must update eligibility.
                write_ledger([{"slug": rows[0]["slug"], "title": title}, *rows[1:]])
                with mock.patch.object(corpus_index, "_source", side_effect=AssertionError("body re-indexed")):
                    updated = corpus_index.recall_all_media_fts(raw, terms, 40, scholarly=True)
                    self.assertEqual({Path(item["local_path"]) for item in updated}, {study, papers / "recording.md"})
                    write_ledger(rows)
                    records = [dict(paper)]
                    discover_sources.mark_local_holdings(records, papers, raw)
                    self.assertFalse(records[0]["in_local_corpus"])

    def test_local_recall_scopes_both_pools_before_ranking_and_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            papers, transcripts = raw / "papers", raw / "media/transcripts"
            papers.mkdir(parents=True)
            transcripts.mkdir(parents=True)
            paper = papers / "study.md"
            paper.write_text("---\ntitle: Forest census study\n---\nField detection.", encoding="utf-8")
            for number in range(85):
                content = (
                    f"---\ntitle: Forest census field detection transcript {number}\n"
                    "source_format: audio_asr\n---\nForest census field detection.\n"
                )
                (transcripts / f"transcript-{number}.md").write_text(content, encoding="utf-8")
                (papers / f"misfiled-{number}.md").write_text(content, encoding="utf-8")

            terms = ["forest census", "field detection"]
            with (
                mock.patch.object(corpus_index, "cache_home", return_value=Path(tmp) / "cache"),
                mock.patch.object(discover_sources, "_recall_local", side_effect=AssertionError("FTS bypassed")),
            ):
                academic = discover_sources.recall_local_all_media(raw, terms, 40)
                self.assertEqual([Path(record["local_path"]) for record in academic], [paper])
                opted_in = discover_sources.recall_local_all_media(raw, terms, 40, include_media=True)
                self.assertEqual(Path(opted_in[0]["local_path"]), paper)
                self.assertEqual(len(opted_in), 41)
                self.assertTrue(all(Path(record["local_path"]).parent == transcripts for record in opted_in[1:]))

            with mock.patch.object(corpus_index, "recall_all_media_fts", side_effect=sqlite3.OperationalError):
                academic = discover_sources.recall_local_all_media(raw, terms, 40)
                self.assertEqual([Path(record["local_path"]) for record in academic], [paper])
                opted_in = discover_sources.recall_local_all_media(raw, terms, 40, include_media=True)
                self.assertEqual(Path(opted_in[0]["local_path"]), paper)
                self.assertEqual(len(opted_in), 41)
                self.assertTrue(all(Path(record["local_path"]).parent == transcripts for record in opted_in[1:]))

    def test_matching_transcript_never_marks_scholarly_manifest_work_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            papers, transcripts = raw / "papers", raw / "media/transcripts"
            papers.mkdir(parents=True)
            transcripts.mkdir(parents=True)
            title = "Forest census field detection"
            content = f"---\ntitle: {title}\nsource_format: youtube_captions\n---\n{title}\n"
            (transcripts / "talk.md").write_text(content, encoding="utf-8")
            (papers / "misfiled.md").write_text(content, encoding="utf-8")
            (papers / "_provenance.jsonl").write_text(
                "\n".join(json.dumps({"slug": name, "title": title}) for name in ("misfiled", "orphan")) + "\n",
                encoding="utf-8")
            (papers / "local-study.md").write_text(
                "---\ntitle: Independent forest study\n---\nForest census.\n", encoding="utf-8")

            paper = {"title": title, "doi": "10.1000/field-detection", "work_type": "journal-article",
                     "routes": ["fixture"], "is_retracted": False}
            owned = {"title": "Independent forest study", "work_type": "journal-article"}
            with mock.patch.object(corpus_index, "cache_home", return_value=Path(tmp) / "cache"):
                for heads in (None, {}):
                    with self.subTest(fallback=heads is not None):
                        records = [dict(paper), dict(owned)]
                        discover_sources.mark_local_holdings(records, papers, raw, heads=heads)
                        self.assertFalse(records[0]["in_local_corpus"])
                        self.assertTrue(records[1]["in_local_corpus"])
                        self.assertEqual(discover_sources.build_fetch_manifest(records)["papers"][0]["doi"], paper["doi"])

                manifest, ledger = Path(tmp) / "manifest.json", Path(tmp) / "ledger.json"
                report = {"source": "europepmc", "route": "fixture", "http_status": 200, "count": 1}
                with mock.patch.object(discover_sources, "search_europepmc", return_value=([dict(paper)], report)):
                    code = discover_sources.main([
                        "--query", title, "--sources", "europepmc", "--online", "--privacy", "published",
                        "--local-raw-root", str(raw), "--local-dir", str(papers), "--no-relevance-filter",
                        "--out", str(ledger), "--manifest-out", str(manifest),
                        "--media-manifest-out", str(Path(tmp) / "media.json"),
                    ])
                self.assertEqual(code, 0)
                hits = [row for row in json.loads(ledger.read_bytes())["results"] if row["title"] == title]
                self.assertEqual({row["work_type"]: row["in_local_corpus"] for row in hits},
                                 {"journal-article": False, "podcast-interview": True})
                self.assertEqual([row["doi"] for row in json.loads(manifest.read_bytes())["papers"]], [paper["doi"]])

    def test_unicode_multilingual_title_normalization_and_alias_back_registration(self):
        # Russian Cyrillic, Japanese Kana+Kanji, French diacritics must NOT be stripped empty!
        ru = corpus_schema.normalize_title_key("Монгольская империя и улус Джучи")
        ja = corpus_schema.normalize_title_key("モンゴル帝国の駅伝制")
        fr = corpus_schema.normalize_title_key("Équilibres du territoire et pastoralisme")
        self.assertIn("монгольская", ru)
        self.assertIn("モンゴル帝国の駅伝制", ja)
        self.assertIn("équilibres", fr)

        # Deduplicate must retain non-DOI Russian work AND back-register newly discovered published_doi
        recs = [
            {
                "title": "Монгольская империя и улус Джучи",
                "authors": ["Иван Иванов"],
                "year": 2018,
                "venue": "Вопросы истории",
                "doi": None,
                "published_doi": None,
                "arxiv_id": None,
                "cited_by_count": 12,
                "is_retracted": False,
                "work_type": "journal-article",
                "routes": ["openalex:search"],
                "matched_queries": [],
            },
            # Record 1: preprint with arxiv_id only
            {
                "title": "Adaptive Coexistence Modeling",
                "authors": ["Jane Doe"],
                "year": 2024,
                "venue": "arXiv",
                "doi": "10.48550/arXiv.2401.12345",
                "published_doi": None,
                "arxiv_id": "2401.12345",
                "cited_by_count": 1,
                "is_retracted": False,
                "work_type": "preprint",
                "routes": ["arxiv:search"],
                "matched_queries": [],
            },
            # Record 2: bridge record with BOTH arxiv_id and published_doi
            {
                "title": "Adaptive Coexistence Modeling",
                "authors": ["Jane Doe"],
                "year": 2025,
                "venue": "Conservation Biology",
                "doi": "10.1111/cobi.99999",
                "published_doi": "10.1111/cobi.99999",
                "arxiv_id": "2401.12345",
                "cited_by_count": 9,
                "is_retracted": False,
                "work_type": "journal-article",
                "routes": ["s2:search"],
                "matched_queries": [],
            },
            # Record 3: arrives later with ONLY published_doi and a slightly extended subtitle
            {
                "title": "Adaptive Coexistence Modeling: Extended Empirical Synthesis",
                "authors": ["Jane Doe"],
                "year": 2025,
                "venue": "Conservation Biology",
                "doi": "10.1111/cobi.99999",
                "published_doi": "10.1111/cobi.99999",
                "arxiv_id": None,
                "cited_by_count": 14,
                "is_retracted": False,
                "work_type": "journal-article",
                "routes": ["crossref:search"],
                "matched_queries": [],
            },
        ]
        deduped = discover_sources.deduplicate(recs)
        self.assertEqual(len(deduped), 2)
        ru_hit = next(r for r in deduped if "Монгольская" in r["title"])
        self.assertEqual(ru_hit["year"], 2018)
        merged = next(r for r in deduped if r["doi"] == "10.1111/cobi.99999")
        self.assertEqual(merged["cited_by_count"], 14)
        self.assertIn("crossref:search", merged["routes"])

    def test_query_hygiene_and_blind_four_lineage_plan_compilation(self):
        self.assertEqual(multi_frame.clean_search_phrase("元代杂剧研究"), "元代杂剧")
        self.assertEqual(multi_frame.clean_search_phrase("study of wildlife compensation"), "wildlife compensation")
        self.assertEqual(multi_frame.clean_search_phrase("craft of research"), "craft of research")
        self.assertEqual(multi_frame.clean_search_phrase("瓷器", topic_anchor="元朝"), "元朝 瓷器")

        frames = [
            {
                "lineage": "primary", "model": "fixture", "status": "ok", "elapsed_sec": 3.1,
                "frame": {
                    "coordinate_axes": ["Compensation moral hazard", "Shepherd labor stress"],
                    "regional_languages": ["en", "fr", "zh"],
                    "queries": [
                        {"phrases": ["livestock compensation moral hazard"], "lang": "en", "bucket": "C", "granularity": "macro", "family": "moral_hazard"},
                        {"phrases": ["effets loup sante bergers"], "lang": "fr", "bucket": "B", "granularity": "micro", "family": "alps_shepherds"},
                    ],
                    "cnki_terms": ["食肉动物家畜共存研究", "生态补偿"],
                    "book_or_primary_leads": ["IUCN Canid Specialist Group Occasional Papers"],
                },
            },
            {
                "lineage": "codex", "model": "fixture·medium", "status": "ok", "elapsed_sec": 4.2,
                "frame": {
                    "coordinate_axes": ["Compensation moral hazard", "Performance payments"],
                    "regional_languages": ["en", "sv"],
                    "queries": [
                        {"phrases": ["livestock compensation moral hazard", "wildlife damage payment crowding out"], "lang": "en", "bucket": "C", "granularity": "macro", "family": "moral_hazard"},
                        {"phrases": ["conservation performance payment wolverine"], "lang": "en", "bucket": "A", "granularity": "micro", "family": "perf_pay"},
                    ],
                    "cnki_terms": ["人兽冲突补偿"],
                    "book_or_primary_leads": ["Swedish Sami village compensation archives"],
                },
            },
            {
                "lineage": "grok", "model": "ResearchCheck", "status": "skipped", "error": "desktop closed", "frame": None,
            },
            {
                "lineage": "deepseek", "model": "deepseek/deepseek-chat", "status": "ok", "elapsed_sec": 2.8,
                "frame": {
                    "coordinate_axes": ["青藏高原雪豹与牧民共存"],
                    "regional_languages": ["zh", "en"],
                    "queries": [
                        {"phrases": ["雪豹 家畜 补偿 共存研究"], "lang": "zh", "bucket": "A", "granularity": "micro", "family": "tibetan_coexist"},
                    ],
                    "cnki_terms": ["青藏高原雪豹", "家畜损失补偿"],
                    "book_or_primary_leads": ["三江源社区共管评估报告"],
                },
            },
        ]
        plan = multi_frame.compile_query_plan("食肉动物与家畜共存", frames, max_queries=12)
        self.assertTrue(any(q["lang"] == "fr" and "hal" in q["target_sources"] for q in plan["queries"]))
        self.assertTrue(any(q["lang"] == "zh" and "crossref" in q["target_sources"] for q in plan["queries"]))
        self.assertTrue(any(len(q["framers"]) == 2 for q in plan["queries"]))
        self.assertTrue(len(plan["cnki_queries"]) >= 1)
        self.assertIn("SU='食肉动物家畜共存'", plan["cnki_queries"][0]["syntax"])

    def test_source_query_adapter_and_stratified_rrf_prevents_english_flooding(self):
        # Semantic Scholar strips Boolean syntax; OpenAlex preserves OR grouping
        s2_q = discover_sources.compile_source_query(["wolf predation", "livestock guarding"], "s2")
        oa_q = discover_sources.compile_source_query(["wolf predation", "livestock guarding"], "openalex")
        self.assertNotIn(" OR ", s2_q)
        self.assertIn(" OR ", oa_q)

        # 5 near-duplicate English queries in SAME family vs 1 Rank-1 French hit
        en_dup = {
            "title": "Generic English Compensation Paper",
            "language": "en",
            "routes": ["openalex:search"],
            "matched_queries": [
                {"query_id": f"Q0{i}", "lang": "en", "bucket": "A", "family": "en:comp_dup", "framers": ["primary"], "rank": 15}
                for i in range(1, 6)
            ],
        }
        fr_gem = {
            "title": "Effets du loup sur le travail des bergers",
            "language": "fr",
            "routes": ["hal:search"],
            "matched_queries": [
                {"query_id": "Q09", "lang": "fr", "bucket": "B", "family": "fr:alps", "framers": ["primary"], "rank": 1}
            ],
        }
        discover_sources.compute_stratified_rrf([en_dup, fr_gem])
        self.assertGreater(fr_gem["rrf_score"], en_dup["rrf_score"], "Family-capped RRF must not let 5 duplicate English queries beat 1 Rank-1 French hit")
        self.assertTrue(fr_gem["is_blindspot_gem"])

    def test_analyze_landscape_emits_valid_markdown_and_editorial_html_cockpit(self):
        sample_ledger = {
            "schema_version": "lj-search-ledger/v4",
            "generated_at": "2026-11-26T11:30:00+00:00",
            "mode": "landscape",
            "query": "Carnivore-Livestock Coexistence / 食肉动物与家畜共存",
            "plan_meta": {
                "framers": [
                    {"lineage": "primary", "model": "fixture", "status": "ok"},
                    {"lineage": "codex", "model": "fixture·medium", "status": "ok"},
                    {"lineage": "grok", "model": "ResearchCheck", "status": "ok"},
                    {"lineage": "deepseek", "model": "deepseek/deepseek-chat", "status": "ok"},
                ],
                "cnki_queries": [
                    {"label": "知网核心主题宽进式", "syntax": "SU='食肉动物' OR SU='雪豹家畜共存'"}
                ],
                "book_or_primary_leads": ["Rigg (2001) IUCN Livestock Guarding Dogs Occasional Paper"],
            },
            "global_landscape": {
                "total_indexed": 4200,
                "by_year": [
                    {"key": str(y), "count": c}
                    for y, c in [(2016, 12), (2017, 14), (2018, 15), (2019, 18), (2020, 20), (2021, 22), (2022, 48), (2023, 52), (2024, 58), (2025, 61), (2026, 29)]
                ],
            },
            "query_ledger": [
                {"query_id": "Q01", "phrases": ["livestock compensation moral hazard"], "lang": "en", "bucket": "C", "framers": ["primary", "codex"], "fetched_total": 15, "clusters_hit": 10, "unique_clusters_contributed": 3, "runs": [{"source": "openalex", "status": "truncated", "count": 15, "total_available": 4200}]},
                {"query_id": "Q02", "phrases": ["effets loup sante bergers"], "lang": "fr", "bucket": "B", "framers": ["primary"], "fetched_total": 5, "clusters_hit": 4, "unique_clusters_contributed": 4, "runs": [{"source": "hal", "status": "ok", "count": 5, "total_available": 5}]},
                {"query_id": "Q03", "phrases": ["雪豹 家畜 共存"], "lang": "zh", "bucket": "A", "framers": ["deepseek", "grok"], "fetched_total": 8, "clusters_hit": 6, "unique_clusters_contributed": 5, "runs": [{"source": "crossref", "status": "truncated", "count": 8, "total_available": 140}]},
            ],
            "results": [
                {
                    "slug": "2015-persson-wolverine", "title": "Paying for an Endangered Predator Leads to Population Recovery",
                    "authors": ["Jens Persson", "Guillaume Chapron"], "year": 2015, "venue": "Conservation Letters",
                    "doi": "10.1111/conl.12171", "cited_by_count": 210, "is_retracted": False, "work_type": "journal-article",
                    "language": "en", "topics": ["Performance Payments", "Pastoral Labor Ergonomics"], "in_local_corpus": True,
                    "rrf_score": 0.048, "matched_framers": ["primary", "codex", "grok"], "matched_buckets": ["A", "C"],
                    "matched_langs": ["en"], "is_blindspot_gem": False, "routes": ["openalex:search", "openalex:cocited(n=6)"],
                    "matched_queries": [{"query_id": "Q01", "lang": "en", "bucket": "C", "framers": ["primary", "codex"]}],
                },
                {
                    "slug": "2022-nicolas-berger", "title": "Effets de la présence du loup sur le travail et la santé des bergers",
                    "authors": ["Nicolas"], "year": 2022, "venue": "HAL INRAE", "doi": None, "cited_by_count": 4,
                    "is_retracted": False, "work_type": "repository", "language": "fr", "topics": ["Pastoral Labor Ergonomics"],
                    "in_local_corpus": False, "rrf_score": 0.031, "matched_framers": ["primary"], "matched_buckets": ["B"],
                    "matched_langs": ["fr"], "is_blindspot_gem": True, "routes": ["hal:search"],
                    "matched_queries": [{"query_id": "Q02", "lang": "fr", "bucket": "B", "framers": ["primary"]}],
                },
                {
                    "slug": "2025-li-snow-leopard", "title": "青藏高原三江源雪豹与牧民家畜损失补偿机制评估",
                    "authors": ["李明", "王华"], "year": 2025, "venue": "生态学报", "doi": "10.5846/stxb20250101",
                    "cited_by_count": 2, "is_retracted": False, "work_type": "journal-article", "language": "zh",
                    "topics": ["Tibetan Plateau Pastoralism", "Pastoral Labor Ergonomics"], "in_local_corpus": False,
                    "rrf_score": 0.029, "matched_framers": ["deepseek", "grok"], "matched_buckets": ["A"],
                    "matched_langs": ["zh"], "is_blindspot_gem": True, "routes": ["crossref:search"],
                    "matched_queries": [{"query_id": "Q03", "lang": "zh", "bucket": "A", "framers": ["deepseek", "grok"]}],
                },
                {
                    "slug": "2001-rigg-lgd", "title": "Livestock Guarding Dogs: Their Current Use World Wide",
                    "authors": ["Robin Rigg"], "year": 2001, "venue": "IUCN", "doi": None, "cited_by_count": 320,
                    "is_retracted": False, "work_type": "book", "language": "en", "topics": ["Livestock Guarding Dogs"],
                    "in_local_corpus": False, "rrf_score": 0.025, "matched_framers": ["codex"], "matched_buckets": ["GENRE"],
                    "matched_langs": ["en"], "is_blindspot_gem": False, "routes": ["doab:monograph"],
                    "matched_queries": [],
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "ledger.json"
            mp = Path(tmp) / "landscape.md"
            hp = Path(tmp) / "landscape.html"
            lp.write_text(json.dumps(sample_ledger, ensure_ascii=False), encoding="utf-8")
            rc = analyze_landscape.main(["--ledger", str(lp), "--md-out", str(mp), "--html-out", str(hp)])
            self.assertEqual(rc, 0)
            md_txt = mp.read_text(encoding="utf-8")
            html_txt = hp.read_text(encoding="utf-8")
            self.assertIn("候选拐点", md_txt)
            self.assertIn("SU='食肉动物'", md_txt)
            self.assertIn("Pastoral Labor Ergonomics", md_txt)
            # Editorial visual tokens & zero white-card rule
            self.assertIn("#FBF9F6", html_txt)
            self.assertIn('name="jl-carrier" content="web"', html_txt)
            self.assertNotIn("#ffffff", html_txt.lower())
            self.assertIn("exportManifest('fetch')", html_txt)
            self.assertIn("exportManifest('transcribe')", html_txt)

    def test_v41_relevance_gate_redaction_and_media_manifest(self):
        self.assertNotIn("SECRET", discover_sources._redact_url("https://api.openalex.org/works?search=test&api_key=SECRET&per-page=5"))
        recs = [
            {
                "title": "后张法预应力施工的关键技术及常见问题分析",
                "authors": ["Anon"], "year": 2025, "venue": "工程", "work_type": "journal-article",
                "routes": ["crossref:search"], "matched_framers": ["codex"], "is_blindspot_gem": True,
            },
            {
                "title": "从自然科学基金项目申请看科学问题的凝练",
                "authors": ["温明章"], "year": 2006, "venue": "科学通报", "work_type": "journal-article",
                "routes": ["crossref:search"], "matched_framers": ["codex"], "is_blindspot_gem": True,
            },
            {
                "title": "Night Science: How to ask a great scientific question",
                "authors": ["Itai Yanai"], "year": 2023, "venue": "Night Science Podcast",
                "work_type": "podcast-interview", "media_url": "https://example.org/ep1.mp3",
                "routes": ["itunes:podcast"], "matched_framers": [],
            },
            {
                "title": "How to Choose a Good Scientific Problem",
                "authors": ["Uri Alon"], "year": 2009, "venue": "Molecular Cell",
                "work_type": "journal-article", "routes": ["openalex:search"], "matched_framers": ["primary"],
            },
            {
                "title": "The Craft of Research, Fourth Edition",
                "authors": ["Wayne C. Booth"], "year": 2016, "venue": "本地专著",
                "work_type": "book", "in_local_corpus": True, "routes": ["local:books"],
            },
            {
                "title": "The Craft of Research",
                "authors": ["Wayne C. Booth"], "year": 1995, "venue": "University of Chicago Press",
                "work_type": "book", "routes": ["openlibrary:book"],
            },
        ]
        ded = discover_sources.deduplicate(recs)
        self.assertEqual(len(ded), 5, "Local Fourth Edition and OpenLibrary Craft of Research must collapse into 1 book")
        craft = next(r for r in ded if "Craft of Research" in r["title"])
        self.assertTrue(craft.get("in_local_corpus"))
        discover_sources.apply_relevance_gate(ded, "如何问一个好的科学问题 (How to choose a good scientific problem)", ["科学问题凝练", "good scientific question"])
        by_t = {r["title"]: r for r in ded}
        self.assertTrue(by_t["后张法预应力施工的关键技术及常见问题分析"]["is_noise"])
        self.assertFalse(by_t["后张法预应力施工的关键技术及常见问题分析"]["is_blindspot_gem"])
        self.assertFalse(by_t["从自然科学基金项目申请看科学问题的凝练"]["is_noise"])
        self.assertFalse(by_t["Night Science: How to ask a great scientific question"]["is_noise"])
        self.assertFalse(by_t["How to Choose a Good Scientific Problem"]["is_noise"], "Topic-aware stoplist must keep 'scientific problem'!")
        mm = discover_sources.build_media_manifest(ded)
        self.assertEqual(len(mm["items"]), 1)
        self.assertEqual(mm["items"][0]["audio_url"], "https://example.org/ep1.mp3")

    def test_v50_deep_research_seed_semantic_screening_and_facet_balanced_t1(self):
        md_seed = (
            "# Deep Research Report\n"
            "- Seminal essay: [You and Your Research](https://www.cs.virginia.edu/~robins/YouAndYourResearch.html)\n"
            "- Podcast: [Night Science Episode on Good Questions](https://podcasts.apple.com/us/podcast/night-science/id1555555555)\n"
            "- Root link to ignore: [Google](https://google.com/)\n"
            "- Key DOI: https://doi.org/10.1016/j.molcel.2009.09.013 and *Ignorance: How It Drives Science* by Stuart Firestein.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "dr-seed.md"
            sp.write_text(md_seed, encoding="utf-8")
            recs, dois, books = discover_sources.parse_seed_report(sp)
        self.assertIn("10.1016/j.molcel.2009.09.013", dois)
        self.assertTrue(any("Ignorance: How It Drives Science" in b for b in books))
        urls = [r.get("source_url") for r in recs]
        self.assertNotIn("https://google.com/", urls)
        self.assertTrue(any(r["work_type"] == "podcast-interview" and "deep-research:report" in r["routes"] for r in recs))

        # Semantic screener JSON extraction & prompt builder
        extracted = semantic_screen._extract_json_payload('```json\n{"scores":[{"id":0,"score":3,"facet":"monograph","reason":"经典选题专著"}]}\n```')
        self.assertIsNotNone(extracted)
        self.assertEqual(extracted["scores"][0]["score"], 3)
        prompt = semantic_screen.build_screening_prompt("如何问好科学问题", "Exclude subfield question lists", [{"idx": 0, "title": "How to Choose a Good Scientific Problem", "work_type": "journal-article"}])
        self.assertIn("Exclude subfield question lists", prompt)
        self.assertIn("How to Choose a Good Scientific Problem", prompt)

        # Facet-balanced T1 + nonbinding low-score triage
        results = []
        for i in range(8):
            results.append({
                "slug": f"p{i}", "title": f"Core Metascience Paper {i}", "authors": ["A"], "year": 2020,
                "venue": "Nature", "cited_by_count": 500 - i * 10, "work_type": "journal-article",
                "semantic_score": 3, "semantic_reason": "核心科学选题元研究", "routes": ["openalex:search"],
            })
        results.extend([
            {
                "slug": "b1", "title": "The Craft of Research", "authors": ["Booth"], "year": 2016,
                "venue": "本地专著", "cited_by_count": 0, "work_type": "book", "in_local_corpus": True,
                "semantic_score": 3, "semantic_reason": "经典研究方法专著", "routes": ["local:books"],
            },
            {
                "slug": "m1", "title": "Stuart Firestein Interview on Ignorance", "authors": ["Firestein"], "year": 2024,
                "venue": "Mindscape", "cited_by_count": 0, "work_type": "podcast-interview",
                "semantic_score": 3, "semantic_reason": "高质量无知深度访谈", "routes": ["deep-research:report"],
            },
            {
                "slug": "n1", "title": "Fundamental research questions in subterranean biology", "authors": ["X"], "year": 2020,
                "venue": "Biol Rev", "cited_by_count": 116, "work_type": "journal-article",
                "semantic_score": 0, "semantic_reason": "窄领域问题清单非方法论", "routes": ["openalex:search"],
            },
            {
                "slug": "t3", "title": "General philosophy of logic", "authors": ["Y"], "year": 2019,
                "venue": "Synthese", "cited_by_count": 30, "work_type": "journal-article",
                "semantic_score": 1, "semantic_reason": "仅边缘背景相关", "routes": ["openalex:search"],
            },
        ])
        stats = analyze_landscape.analyze_ledger({"query": "如何问一个好的科学问题", "results": results})
        t1_papers = [r for r in stats["tier1"] if r["work_type"] == "journal-article"]
        t1_slugs = {r["slug"] for r in stats["tier1"]}
        noise_slugs = {r["slug"] for r in stats["noise_filtered"]}
        t3_slugs = {r["slug"] for r in stats["tier3_excluded"]}
        self.assertEqual(len(t1_papers), 6, "Facet cap must limit papers in T1 to 6 so books & interviews aren't crowded out")
        self.assertIn("b1", t1_slugs)
        self.assertIn("m1", t1_slugs)
        self.assertIn("DR种子", next(r for r in stats["tier1"] if r["slug"] == "m1")["triage_reason"])
        self.assertNotIn("n1", noise_slugs)
        self.assertIn("n1", t3_slugs)
        self.assertNotIn("n1", t1_slugs)
        self.assertIn("t3", t3_slugs)

    def test_v51_seed_first_yaml_aliases_and_url_local_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw_root = Path(tmp) / "10_raw"
            txt_dir = raw_root / "media" / "texts" / "good-scientific-questions"
            txt_dir.mkdir(parents=True)
            (txt_dir / "2004-07-01-MichaelNielsen-长文-有效研究的原则.md").write_text(
                '---\ntitle: "Principles of Effective Research"\naliases: ["有效研究的原则", "Principles of Effective Research"]\nurl: "https://michaelnielsen.org/blog/principles-of-effective-research/"\n---\n# 有效研究的原则\n',
                encoding="utf-8",
            )
            recs = [
                {"title": "Principles of Effective Research", "authors": ["Michael Nielsen"], "year": 2004, "work_type": "talk-essay"},
                {"title": "有效研究的原则", "authors": ["Michael Nielsen"], "year": 2004, "work_type": "talk-essay"},
                {"title": "Brand New Unowned Paper", "authors": ["Jane Roe"], "year": 2025, "work_type": "journal-article"},
            ]
            discover_sources.mark_local_holdings(recs, None, raw_root)
            self.assertTrue(recs[0]["in_local_corpus"], "English title must match YAML title in Chinese filename .md")
            self.assertTrue(recs[1]["in_local_corpus"], "Chinese alias must match YAML aliases list")
            self.assertFalse(recs[2]["in_local_corpus"])


if __name__ == "__main__":
    unittest.main()
