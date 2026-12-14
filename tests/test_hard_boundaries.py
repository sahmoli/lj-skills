"""Regression cases are factual counterexamples, independent of prompt wording."""
import contextlib
import io
import json
import math
from pathlib import Path
import random
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "_shared")]
for name in ("read", "cite", "synthesis", "search", "review", "question"):
    sys.path.insert(0, str(ROOT / f"lj-{name}" / "scripts"))

from _lj import store
import batch_deep_read as batch
import check_guideline_pdf as guideline
import corpus_schema
import resolve_citation as resolver
import validate_design_spec as design
import extract_citations
import verify_claims as cite
import verify_numerics as stats
import verify_pdf as pdf

try:
    import pymupdf
except ImportError:
    pymupdf = None


def invoke(fn, args):
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        return fn([str(x) for x in args])


class HardBoundary(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)

    def test_verified_copy_is_bounded_by_source_and_never_clobbers(self):
        src, dest = self.d / "source", self.d / "dest"
        src.write_bytes(b"verified source")
        expected = store.sha256_file(src)
        self.assertEqual(store.copy_frozen(src, dest, expected), expected)
        self.assertEqual(store.copy_frozen(src, dest, expected), expected)
        src.write_bytes(b"new file")
        with self.assertRaisesRegex(RuntimeError, "409"):
            store.copy_frozen(src, dest, store.sha256_file(src))
        new = self.d / "second"
        with self.assertRaisesRegex(RuntimeError, "409"):
            store.copy_frozen(src, new, expected)
        self.assertFalse(new.exists())
        self.assertEqual(store.sha256_file(dest), expected)

    def test_two_writers_one_original_snapshot(self):
        doc = self.d / "file.md"
        doc.write_bytes(b"original")
        previous = store.sha256_file(doc)
        script = (
            "from _lj.store import atomic_write; import sys; from pathlib import Path\n"
            "try: atomic_write(Path(sys.argv[1]), sys.argv[2], sys.argv[3])\n"
            "except RuntimeError as exc:\n"
            "    if '409' not in str(exc): raise\n"
            "    sys.exit(49)\n"
        )
        jobs = [subprocess.Popen([sys.executable, "-B", "-c", script, str(doc), name, previous],
                                 cwd=ROOT) for name in ("first", "second")]
        self.assertEqual(sorted(j.wait(timeout=20) for j in jobs), [0, 49])
        self.assertIn(doc.read_bytes(), [b"first", b"second"])
        with self.assertRaisesRegex(RuntimeError, "409"):
            store.atomic_write(doc, b"different", "missing")

    def test_wanted_race_and_bom(self):
        doc = self.d / "list.md"
        raw = b"\xef\xbb\xbfTitle\r\n- [ ] " + bytes([96]) + b"item.pdf" + bytes([96]) + b"\r\n  doi:10.9999/a\nEnd"
        doc.write_bytes(raw)

        self.assertFalse(corpus_schema.atomic_check_off_wanted(doc, "item", ""))
        self.assertEqual(doc.read_bytes(), raw)

        def intervening_write(path, data, digest):
            doc.write_bytes(raw + b"\nHuman")
            return store.atomic_write(path, data, digest)

        with patch.object(corpus_schema, "atomic_write", intervening_write):
            with self.assertRaisesRegex(RuntimeError, "409"):
                corpus_schema.atomic_check_off_wanted(doc, "item", "10.9999/a")
        self.assertEqual(doc.read_bytes(), raw + b"\nHuman")
        self.assertTrue(corpus_schema.atomic_check_off_wanted(doc, "item", "10.9999/a"))
        self.assertEqual(doc.read_bytes(), raw.replace(b"[ ]", b"[x]") + b"\nHuman")

    def test_no_registry_or_claim_leak(self):
        src, report = self.d / "r.json", self.d / "out.json"
        args = [src, "--out", report, "--corpus-dir", self.d]
        src.write_text(json.dumps([dict(doi="10.9999/a", claim="Secret", title="Secret", privacy="private")]))
        with patch.object(cite, "resolve_one") as resolve:
            self.assertEqual(invoke(cite.main, [*args, "--confidential"]), 0)
            self.assertNotIn("Secret", report.read_text(encoding="utf8"))
            self.assertEqual(invoke(cite.main, [*args, "--confidential", "--online"]), 13)
            self.assertEqual(invoke(cite.main, [*args, "--online"]), 13)
            resolve.assert_not_called()
        with patch.object(resolver, "_fetch") as net, patch.object(
                cite, "search_corpus", return_value=[{"doi": "10.9999/b"}]):
            self.assertEqual(invoke(cite.main, args), 0)
            self.assertEqual(json.loads(report.read_bytes())[0]["local_passage_candidates"], [])
            net.assert_not_called()

    def test_confidential_references_never_enter_or_refresh_shared_indexes(self):
        draft, refs, out = self.d / "manuscript.md", self.d / "refs.json", self.d / "audit.json"
        papers = self.d / "papers"
        papers.mkdir()
        (papers / "smith.md").write_text("---\ndoi: 10.9999/a\n---\nWetlands retain water.", encoding="utf8")
        for head, opt in (("---\nprivacy: private\n---\n\n", []), ("", ["--confidential"])):
            draft.write_text(head + "Wetlands retain water (Smith 2020).", encoding="utf8")
            self.assertEqual(invoke(extract_citations.main, [draft, "--out", refs, *opt]), 0)
            items = json.loads(refs.read_bytes())
            self.assertTrue(items)
            self.assertTrue(all(r.get("local_only") is True for r in items))
            refs.unlink()
        items[0].update(doi="10.9999/a", author="Smith", claim="Wetlands retain water.")
        refs.write_text(json.dumps([*items, {"doi": "10.9999/b", "claim": "Other sensitive passage"}]))
        args = [refs, "--corpus-dir", papers, "--out", out]
        with (patch("sqlite3.connect", side_effect=AssertionError("shared index")) as db,
              patch("search_local_corpus._qmd_boost_slugs", side_effect=AssertionError("QMD")),
              patch.object(cite, "resolve_one", side_effect=AssertionError("registry")),
              patch.object(resolver, "resolve_one", side_effect=AssertionError("cache"))):
            self.assertEqual(invoke(cite.main, [*args, "--online"]), 13)
            self.assertEqual(invoke(resolver.main, [refs, "--out", out, "--from-cache-only"]), 13)
            self.assertFalse(out.exists())
            self.assertEqual(invoke(cite.main, args), 0)
            rows = json.loads(out.read_bytes())
            self.assertTrue(rows[0]["local_passage_candidates"])
            self.assertTrue(all(row["verdict"] == "offline-unresolved" and "REDACTED" in row["claim"] for row in rows))
            db.assert_not_called()
            out.write_bytes(b"human annotations")
            self.assertEqual(invoke(cite.main, args), 49)
            self.assertEqual(out.read_bytes(), b"human annotations")

    def test_no_agent_boundary_on_protected_or_ambiguous_inputs(self):
        src = self.d / "source.md"
        args = ["--md", src, "--out-dir", self.d / "work", "--question", "What?", "--map-model", "fixture"]
        with patch.object(batch, "run_agy_prompt") as agent:
            for extra in ([], ["--allow-agent", "--privacy", "private"], ["--privacy", "published"]):
                with patch.object(batch, "collect_source_files") as collect:
                    self.assertEqual(invoke(batch.main, args + extra), 13)
                    collect.assert_not_called()
            for header in ("privacy: private", "privacy: lab-internal", "privacy: public-candidate\nprivacy: private",
                           "permitted_processor: local_or_private_session_only", "{privacy: private}",
                           "allow_external: false", "confidential: true", "privacy: unknown"):
                src.write_bytes(("\ufeff---\r\n" + header + "\r\n---\r\nSensitive").encode())
                self.assertEqual(invoke(batch.main, args + ["--allow-agent", "--privacy", "published"]), 13, header)
            src.write_text("Sensitive")
            manifest = self.d / "manifest.json"
            for row in (dict(privacy="private", md_file=src.name), dict(md_file="../source.md")):
                manifest.write_text(json.dumps({"items": [row]}))
                self.assertEqual(invoke(batch.main, args[2:] + ["--allow-agent", "--privacy", "published",
                                                              "--manifest", manifest]), 13)
            agent.assert_not_called()
        self.assertFalse((self.d / "work").exists())

    def test_lineage_requires_metadata_for_the_same_record(self):
        best = dict(service="crossref", doi="10.9999/a", title="Same")
        other = dict(service="pubmed", doi="10.9999/b", title="Same", pmid="1", is_retracted=True)
        oa = dict(service="openalex", doi=best["doi"], pmid="1", registry_lineage="openalex+pubmed/oa")
        for rows in ([best, oa, other], [other, oa, best]):
            info = resolver._summarize_integrity(rows, best)
            self.assertEqual(info["independent_registries"], ["crossref"])
            self.assertFalse(info["is_retracted"])
        records = [{"http_status": 200, "body": row} for row in [
            {"message": {"title": ["Same"], "DOI": best["doi"]}},
            {"esearchresult": {"idlist": ["1"]}},
            {"result": {"1": {"uid": "1", "title": "Same",
                               "articleids": [{"idtype": "doi", "value": "10.9999/b"}]}}},
        ]]
        for matched in (False, True):
            if matched:
                records[-1]["body"]["result"]["1"]["articleids"][0]["value"] = best["doi"]
            with patch.object(resolver, "query_service", side_effect=records):
                res = resolver.resolve_one(best, ["crossref", "pubmed"], "private@example.test", None, False, 0, [0])
            self.assertEqual(res["verdict"], "resolved")
            self.assertNotIn("private@example", json.dumps(res))
            self.assertEqual(res["integrity"]["independent_registries"], ["crossref", "pubmed"] if matched else ["crossref"])
        with patch.object(resolver, "query_service", return_value=records[0]):
            for item in ({"title": "Same"}, {"doi": "10.9999/b", "title": "Same"},
                         {"doi": "10.9999/a", "title": "A different article"}):
                res = resolver.resolve_one(item, ["crossref"], None, None, True, 0, [0])
                self.assertNotEqual(res["verdict"], "resolved")
                self.assertEqual(resolver.render_bibtex([res]), "")

    @unittest.skipIf(pymupdf is None, "PDF extras absent")
    def test_wrong_or_absent_identity_and_fake_guideline(self):
        paper = self.d / "test.pdf"
        title = "Aquatic habitat from repeated observations of synthetic ponds"
        args = [paper, "--journal", "Example", "--source-url", "https://example.org/guide.pdf"]
        paper.write_bytes(b"%PDF-1.7\n%%EOF")
        self.assertNotEqual(invoke(guideline.main, args), 0)
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((35, 80), title + "\nNemo 2026 doi:10.9999/b\n" +
                             "A synthetic paper containing a competing primary identifier.\n" * 4 +
                             "References\n10.9999/a\n")
            paper.write_bytes(doc.tobytes())
        self.assertFalse(pdf.validate(paper, min_bytes=1)["ok"])
        self.assertFalse(pdf.validate(paper, min_bytes=1, title=title, doi="10.9999/a")["ok"])
        self.assertTrue(pdf.validate(paper, min_bytes=1, title=title, doi="10.9999/b")["ok"])
        self.assertNotEqual(invoke(guideline.main, args), 0)
        args += ["--sha256", store.sha256_file(paper), "--retrieved-date", guideline.dt.date.today().isoformat()]
        self.assertNotEqual(invoke(guideline.main, args + ["--publisher-host", "example.com"]), 0)
        self.assertEqual(invoke(guideline.main, args + ["--publisher-host", "example.org"]), 0)
        with pymupdf.open() as doc:
            doc.new_page().insert_text((35, 80), title + "\nNemo 2026\n" + "Accepted manuscript. " * 12)
            paper.write_bytes(doc.tobytes())
        copy = pdf.validate(paper, min_bytes=1, title=title, doi="10.9999/a", authors_year="Nemo 2026")
        self.assertEqual(copy["status"], "needs-review")

    def test_signed_tails_missing_direction_and_unsupported_inputs(self):
        # Student t with one degree of freedom is Cauchy.
        for value in (-2, 0, 1, 3):
            upper = 0.5 - math.atan(value) / math.pi
            self.assertAlmostEqual(stats.p_from_t(value, 1, alternative="greater"), upper, places=11)
            self.assertAlmostEqual(stats.p_from_t(value, 1, alternative="less"), 1 - upper, places=11)
            self.assertAlmostEqual(stats.p_from_z(value, alternative="greater"), 0.5 * math.erfc(value / math.sqrt(2)))
        check = dict(check="statcheck_p", stat_type="z", stat_value=-2.0, alternative="greater", p_reported=0.97725)
        self.assertEqual(stats.check_stat(check)["verdict"], "consistent")
        self.assertTrue(stats.check_stat(dict(check, alternative="less"))["gross_significance_flip"])
        for bad in (dict(alternative=None, two_tailed=False), dict(two_tailed=True), dict(p_reported=1.1),
                    dict(stat_value=True), dict(stat_value=float("nan")), dict(stat_type="r", df=10)):
            self.assertEqual(stats.run_batch([{**check, **bad}])["unverified"], 1)
        self.assertEqual(invoke(stats.main, ["--inline-json", "[]", "--fail-on-discrepancy"]), 11)

    def test_tail_probabilities_against_closed_forms(self):
        # Independent special cases exercise both branches of the general
        # continued fractions without installing a second statistics library.
        rng = random.Random(421)
        for _ in range(300):
            x = rng.uniform(-15, 15)
            for df, upper in ((1, .5 - math.atan(x) / math.pi), (2, .5 - x / (2 * math.sqrt(x*x + 2)))):
                for tail, p in (("greater", upper), ("less", 1 - upper), ("two-sided", 2 * min(upper, 1 - upper))):
                    self.assertAlmostEqual(stats.p_from_t(x, df, alternative=tail), p, delta=1e-10)
            f = 10 ** rng.uniform(-4, 2)
            for n in (2, 8, 30, 100):
                self.assertAlmostEqual(stats.p_from_f(f, 2, n), (1 + 2*f/n) ** (-n/2), delta=1e-10)
                surv = math.exp(-f/2) * math.fsum((f/2)**k / math.factorial(k) for k in range(n//2))
                self.assertAlmostEqual(stats.p_from_chi2(f, n), surv, delta=1e-10)

    def test_feasible_integer_summaries_are_never_declared_impossible(self):
        rng = random.Random(7341)
        for _ in range(1200):
            values = [rng.randint(-15, 60) for _ in range(rng.randint(2, 79))]
            digits = rng.randint(2, 6)
            check = {"n": len(values), "mean_str": f"{statistics.mean(values):.{digits}f}",
                     "sd_str": f"{statistics.stdev(values):.{digits}f}"}
            self.assertEqual(stats.check_grim_grimmer(check)["verdict"], "consistent", check)

    def test_exact_counts_and_explicit_rounding_have_different_bounds(self):
        check = dict(check="partition_and_scale", parts=[33, 33, 33], reported_total=100,
                     mutually_exclusive=True, same_observation_unit=True)
        report = stats.run_batch([check, dict(check, is_percentage=True), dict(check, parts=[1, 99])])
        self.assertEqual(report["confirmed_discrepancies"], 1)
        self.assertEqual(report["results"][0]["diff"], -1)
        self.assertEqual(report["unverified"], 0)
        for change in (dict(is_percentage="no"), dict(parts=[1.5, 98.5]), dict(parts=[True, 99]),
                       dict(tolerance=3), dict(mutually_exclusive="false"), dict(parts=[])):
            self.assertEqual(stats.run_batch([{**check, **change}])["unverified"], 1)
        self.assertEqual(invoke(stats.main, ["--inline-json", '{"checks":[],"checks":[]}']), 2)

    def test_numerical_diagnoses_require_the_design_and_do_not_prove_a_cause(self):
        df = dict(check="df_sample_audit", n_declared=100, df_reported=88, design="two_group_t")
        examples = [df, dict(df, design="welch"), dict(df, df_reported=83.4),
                    dict(check="se_vs_sd_trap", mean1=1, mean2=2, n1=20, n2=20, spread1=1, spread2=2),
                    dict(check="statcheck_p", stat_type="z", stat_value=1.23, stat_str="2.00", p_reported=0.2)]
        report = stats.run_batch(examples)
        self.assertEqual(report["confirmed_discrepancies"], 0)
        self.assertEqual(report["unverified"], len(examples))
        self.assertEqual(report["results"][0]["n_implied_by_df"], 90)
        self.assertIsNone(report["results"][1]["n_implied_by_df"])
        self.assertEqual(stats.check_grim_grimmer({"n": 2, "mean_str": "-1.50", "sd_str": "0.71"})["verdict"],
                         "consistent")

    def test_design_rejects_wrong_types_and_versions(self):
        spec = {k: k for k in design.REQUIRED_KEYS}
        spec.update(schema_version="lj-design-spec/v3", stage="confirmatory", forbidden_circular_covariates=[])
        self.assertFalse(design.validate_spec(spec))
        for edit in (dict(schema_version="unrecognized"), dict(forbidden_circular_covariates=[42]), dict(estimand=1)):
            self.assertTrue(design.validate_spec({**spec, **edit}))


if __name__ == "__main__":
    unittest.main()
