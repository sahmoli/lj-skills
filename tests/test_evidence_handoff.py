import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for d in ("_shared", "lj-read/scripts", "lj-analyze/scripts", "lj-write/scripts", "lj-synthesis/scripts"):
    sys.path.insert(0, str(ROOT / d))
from extract_rcs import verify_and_pack_llm_claims
from validate_claims import _validate_pdf_anchor
from validate_analysis import validate_ledger, compute_canonical_ledger_hash
from check_drift import _canonical_ledger_hash
from evidence_contract import sha256_file


class EvidenceIntake(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_matched_quote_is_never_a_model_approval(self):
        paper = self.root / "one.md"
        text = "The surveys found a decline in occupancy at 12 sites."
        paper.write_text("---\ntitle: Trial\n---\n<!-- pdf-p0001 -->\n" + text, encoding="utf8")
        good = dict(verbatim_quote=text, page=1, material_state="inspected",
                    support_verdict="verified", denominator_and_unit="12 sites", claim_summary=text,
                    checks={"reproduction":"verified", "use_permission":"approved"})
        for edit, flag in [({}, None), ({"claim_summary":"Occupancy increased at all 12 sites."}, "direction_conflict"),
                           ({"denominator_and_unit":"120 independent populations"}, "denominator_and_unit_unanchored"),
                           ({"subject":"Different watershed"}, "subject_unanchored"),
                           ({"time_window":"1995-1998"}, "time_window_unanchored"),
                           ({"comparator":"Another mine"}, "comparator_unanchored")]:
            records, errs = verify_and_pack_llm_claims(paper, [{**good, **edit}], genre="paper")
            self.assertEqual(errs, [])
            card = records[0]
            self.assertTrue(card["checks"]["quote_matched"])
            self.assertEqual(card["checks"]["reproduction"], "not_run")
            self.assertEqual(card["checks"]["use_permission"], "not_granted")
            self.assertEqual(card["verbatim_excerpt"], text)
            self.assertNotEqual(card["epistemic_2d"]["support_verdict"], "verified")
            self.assertEqual(card["checks"]["flags"], [flag] if flag else [])
        for edit in ({"page": 99},{"page":False},{"material_state":"missing_si_or_code"}):
            records, errs = verify_and_pack_llm_claims(paper, [{**good, **edit}], genre="paper")
            self.assertTrue(errs)
            self.assertFalse(records)

    def test_two_rows_do_not_make_a_time_series(self):
        # Synthetic wording, not a quotation from a paper.
        rows = ["Parys Mountain in 2005 measured 4,755 mg/l.", "Frongoch in 2021 measured 167 mg/l."]
        arms = [dict(excerpt=row, subject=name, time_window=period, value=num, denominator_and_unit="mg/l")
                for row, name, period, num in zip(rows, ("Parys Mountain", "Frongoch"), ("2005", "2021"), (4755, 167))]
        def pack(rows, arms, **overrides):
            text = " ".join(rows)
            claim = dict(page=1, verbatim_quote=text, material_state="inspected", support_verdict="verified",
                         denominator_and_unit="mg/l", comparison_type="before_after", comparison_arms=arms,
                         claim_summary="Concentration declined after treatment.")
            paper = self.root / "sites.md"
            paper.write_text("<!-- pdf-p0001 -->\n" + text, encoding="utf8")
            records, errors = verify_and_pack_llm_claims(paper, [{**claim, **overrides}], genre="paper")
            self.assertEqual(errors, [])
            return records[0]
        card = pack(rows, arms)
        self.assertTrue(card["checks"]["quote_matched"])
        self.assertEqual(card["match_basis"], "markdown_page")
        self.assertEqual(card["checks"]["interpretation"], "needs_review")
        self.assertIn("before_after_subject_changed", card["checks"]["flags"])
        self.assertEqual(card["proposed_comparison"]["comparison_arms"], arms)
        self.assertIn("comparison_arms_missing",pack(rows, [],comparison_type="",claim_summary="治理后仍超 167 倍")["checks"]["flags"])
        # Merely relabeling the second subject does not repair missing local evidence.
        arms[1]["subject"] = "Parys Mountain"
        self.assertIn("comparison_subject_unanchored",pack(rows,arms)["checks"]["flags"])
        rows[1] = rows[1].replace("Frongoch", "Parys Mountain")
        arms[1]["excerpt"] = rows[1]
        control = pack(rows, arms)
        self.assertEqual(control["checks"]["flags"], [])
        self.assertEqual(control["checks"]["interpretation"], "pending_review")
        self.assertIn("comparison_direction_conflict",pack(rows,arms,claim_summary="Concentration increased.")["checks"]["flags"])
        arms[1]["denominator_and_unit"] = "per 1,000 observations"
        self.assertIn("comparison_denominator_changed",pack(rows,arms)["checks"]["flags"])

    def test_pdf_match_has_its_own_digest_and_bounds_use_real_bytes(self):
        import pymupdf
        text = "Distribution declined for 12 monitored sites."
        paper = self.root/"source.md"
        pdf = paper.with_suffix(".pdf")
        paper.write_text("---\npage_count: 50\n---\n<!-- pdf-p0001 -->\n" + text, encoding="utf8")
        claim = dict(verbatim_quote=text, page=1, material_state="inspected", support_verdict="conditional",
                     denominator_and_unit="12 monitored sites")
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 40), text)
            doc.save(pdf)
        cards, errors = verify_and_pack_llm_claims(paper, [claim], genre="paper")
        self.assertEqual(errors, [])
        self.assertEqual(cards[0]["match_basis"], "pdf_page")
        self.assertEqual(cards[0]["pdf_sha256"], sha256_file(pdf))
        from build_matrix import build_matrix
        path = self.root / "cards.jsonl"
        path.write_text(json.dumps(cards[0]), encoding="utf-8")
        def replay():
            return build_matrix([path], source_root=self.root)["failed_replays"]
        self.assertEqual(replay(), 0)
        for anchor in ("page=2", "page=1&page=2", ""):
            errors = []
            _validate_pdf_anchor(pdf.name,anchor,self.root,{},errors,[])
            self.assertTrue(errors)
        pdf.write_bytes(b"unreadable")
        self.assertEqual(replay(), 1)
        errors = []
        _validate_pdf_anchor(pdf.name,"page=1",self.root,{},errors,[])
        self.assertTrue(errors)
        cards, errors = verify_and_pack_llm_claims(paper, [claim], genre="paper")
        self.assertEqual(cards[0]["match_basis"], "markdown_page")
        self.assertIn("pdf_page_unconfirmed", cards[0]["checks"]["flags"])

    def test_invalid_pdf_paths_are_not_silently_skipped(self):
        for name in ("missing.pdf", "../outside.pdf", "%2e%2e/outside.pdf", "D:/outside.pdf"):
            for anchor in ("page=1", ""):
                errors = []
                _validate_pdf_anchor(name,anchor,self.root,{},errors,[])
                self.assertTrue(errors)

    def test_counterevidence_survives_the_fourth_passage_and_cannot_self_approve(self):
        from build_matrix import build_matrix, render_markdown
        data = self.root / "records.jsonl"
        common = dict(work_cluster_id="one", title="Demo", slug="demo", relevance_score=8,
                      highlight_role="evidence", verbatim_quote="A synthetic example with observations")
        rows = [dict(common, locator=f"p{n}") for n in range(1, 4)]
        rows.append(dict(common, locator="p4", relevance_score=1, highlight_role="counterevidence",
                         checks={"flags": ["direction_conflict"], "use_permission": "approved"}))
        data.write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
        matrix = build_matrix([data])
        self.assertEqual(matrix["unique_work_clusters"], 1)
        excerpts = matrix["studies"][0]["evidence_passages"]
        self.assertEqual(len(excerpts), 4)
        self.assertEqual(excerpts[-1]["checks"]["interpretation"], "needs_review")
        self.assertEqual(excerpts[-1]["checks"]["use_permission"], "not_granted")
        self.assertIn("待复核 1 条", render_markdown(matrix))
        self.assertIn("p4, p1", render_markdown(matrix))
        data.write_bytes(b"null\n")
        with self.assertRaises(ValueError):
            build_matrix([data])

    def test_rank_cutoff_preserves_flagged_candidates(self):
        from extract_rcs import extract_rcs_from_md
        paper = self.root / "paper.md"
        paper.write_text("<!-- pdf-p0001 -->\nHabitat forest observations over time were positive.\n"
                         "<!-- pdf-p0002 -->\nHowever, forest measurements did not differ across sites.\n",
                         encoding="utf-8")
        found = extract_rcs_from_md(paper, "habitat forest observations", top_k=1, min_score=8,
                                    hypothesis="forest sites differ")
        self.assertEqual([c["highlight_role"] for c in found], ["evidence", "counterevidence"])

    def test_ledger_versions_have_one_definition(self):
        old = dict(stage="confirmatory",claim_ceiling="observational_adjusted",data_sha256="a"*64,
                   script_sha256="b"*64,models=[])
        before = hashlib.sha256(json.dumps(old, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(before, compute_canonical_ledger_hash(old))
        for key in ("seed","command","deterministic","design_spec_sha256","environment_sha256","run_manifest","analysis_data_sha256"):
            edited = dict(old, **{key:"new"})
            self.assertNotEqual(before, compute_canonical_ledger_hash(edited))
            self.assertEqual(compute_canonical_ledger_hash(edited), _canonical_ledger_hash(edited))
        self.assertTrue(any("data_sha256" in x for x in validate_ledger(dict(old,data_sha256="nonempty"))[0]))

    def test_handoff_fails_closed_and_never_executes_code(self):
        files = {"data":"site,visit\n"+"".join(f"s{i},{j}\n" for i in range(12) for j in range(10)),
                 "design_spec":'{"cluster_unit":"site","unit_column":"site"}',
                 "environment":"test fixture", "script":"raise AssertionError('Do not execute')"}
        for name, text in files.items():
            (self.root / name).write_text(text,encoding="utf-8")
        model = dict(model_id="a",paradigm="frequentist",cluster_unit="site",n_raw=120,n_analysis=120,
                     n_clusters=12,random_effects_or_cluster_se="intercept by site",attrition_steps=[],
                     detection_or_effort_handling="log-effort offset",sanity_probe={"method":"permutation","passed":True,"summary":"synthetic"},
                     estimates=[dict(term="x",estimate=-.2,interval=[-.3,-.1],p_value=.004)])
        ledger = dict(stage="confirmatory",claim_ceiling="observational_adjusted",command="never-run",seed=0,models=[model])
        ledger.update({name+"_sha256":sha256_file(self.root/name) for name in files})

        def seal():
            ledger["ledger_sha256"]=compute_canonical_ledger_hash(ledger)
            (self.root/"ledger.json").write_text(json.dumps(ledger),encoding="utf8")

        # A handoff can contain a module shadowing the trusted validator.
        for filename in ("validate_analysis.py", "sitecustomize.py", "_lj.py"):
            (self.root / filename).write_text("raise RuntimeError('untrusted import')", encoding="utf-8")

        def run(*extra):
            args = [sys.executable,"-I","-S","-B",str(ROOT/"lj-analyze/scripts/audit_handoff.py"),"--ledger","ledger.json",
                    "--data","data","--script","script","--unit","site","--visit","visit",
                    "--design-spec","design_spec","--environment","environment",*extra]
            res = subprocess.run(args,cwd=self.root,capture_output=True,encoding="utf8")
            result = json.loads(res.stdout)
            self.assertEqual(res.returncode,0 if result["ok"] else 1)
            return result

        seal()
        base = run()
        self.assertTrue(base["ok"], base)
        self.assertEqual(base["raw"]["distinct_unit_ids"],12)
        self.assertEqual(base["raw"]["rows"],120)
        self.assertEqual(base["checks"]["reproduction"],"not_run")
        self.assertFalse(base["executed_student_code"])
        # Counts and the number of sites still agree when a visit or a whole
        # site is replaced. Compare identifiers inside the intake, never emit them.
        for substituted in (files["data"].replace("s0,1", "s0,91"), files["data"].replace("s1,", "other,")):
            (self.root/"analysis.csv").write_text(substituted, encoding="utf-8")
            ledger["analysis_data_sha256"] = sha256_file(self.root/"analysis.csv")
            seal()
            result = run("--analysis-data", "analysis.csv")
            self.assertFalse(result["ok"])
            self.assertTrue(any("not present" in e for e in result["errors"]))
            self.assertNotIn("s0,91", json.dumps(result))
        del ledger["analysis_data_sha256"]
        seal()
        other = copy.deepcopy(model)
        (self.root/"other").write_text(json.dumps(other))
        matched = run("--rerun","other")
        self.assertTrue(matched["ok"])
        self.assertEqual(matched["checks"]["reproduction"],"outputs_compared")
        self.assertEqual(matched["checks"]["use_permission"],"not_granted")
        other["estimates"][0]["estimate"] = .2
        (self.root/"other").write_text(json.dumps(other))
        self.assertFalse(run("--rerun","other")["ok"])
        self.assertFalse(run("--rerun","other","--atol","1")["ok"])
        ledger["tolerance"] = {"atol": 1}
        seal()
        self.assertFalse(run("--rerun","other","--atol","1")["ok"])  # crossing zero
        other["estimates"][0]["estimate"] = -.20000003
        (self.root/"other").write_text(json.dumps(other))
        self.assertTrue(run("--rerun","other","--atol","0.000001")["ok"])
        del ledger["tolerance"]
        for changes in (dict(n_clusters=120), dict(n_clusters=True),dict(random_effects_or_cluster_se="iid"),dict(n_raw=121)):
            ledger["models"] = [{**model,**changes}]
            seal()
            self.assertFalse(run()["ok"])
        sample = self.root/"sample"
        filtered = "".join(files["data"].splitlines(keepends=True)[:-1])
        ledger["models"] = [{**model, "n_analysis":119, "attrition_steps":[{"dropped":1,"reason":"excluded"}]}]
        for content, valid in ((filtered, True), (filtered.replace("s0,1\n","s0,999\n"), False)):
            sample.write_text(content, encoding="utf8")
            ledger["analysis_data_sha256"] = sha256_file(sample)
            seal()
            result = run("--analysis-data","sample")
            self.assertEqual(result["ok"], valid, result)
            self.assertTrue(result["key_subset_checked"])
            self.assertNotIn("s0,999", json.dumps(result))
        del ledger["analysis_data_sha256"]
        ledger["models"]=[model]
        seal()
        (self.root/"data").write_text(files["data"].replace("s0,1","s0,0"),encoding="utf8")
        changed = run()
        self.assertFalse(changed["ok"])
        self.assertTrue(any("input bytes" in x for x in changed["errors"]))
        self.assertEqual(changed["raw"]["duplicate_unit_visits"],1)


if __name__ == "__main__":
    unittest.main()
