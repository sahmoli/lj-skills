"""Offline counterexamples at the PDF -> RCS -> synthesis boundary."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for directory in ("_shared", "lj-read/scripts", "lj-synthesis/scripts", "lj-write/scripts"):
    sys.path.insert(0, str(ROOT / directory))

import build_matrix as matrix_tool
from build_matrix import build_matrix, render_markdown
from check_drift import compare_texts, extract_signals
from evidence_contract import read_checks, sha256_file
from _lj.pages import companion as _companion_pdf
from extract_rcs import extract_rcs_from_md, verify_and_pack_llm_claims
from reading_surfaces import crystallize_margin_pin
from validate_claims import validate_claim_file

QUOTE = "Over 2004–2009, across 24 samples, zinc changed by −0.42 μg/L; t(20)=1.70, p = 0.03."
STAT = dict(check="statcheck_p", stat_type="t", stat_value=1.70, stat_str="1.70",
            df=20, p_operator="=", p_reported=0.03, p_str="0.03")
CLAIM = dict(page=1, verbatim_quote=QUOTE, support_verdict="contradicted", material_state="inspected",
             subject="zinc", time_window="2004-2009", denominator_and_unit="n = 24 samples (ug/L)",
             estimate="-0.42", claimed_direction="decrease")


class ReadingEvidence(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.paper = self.root / "30_work" / "research" / "demo" / "read" / "source.md"
        self.paper.parent.mkdir(parents=True)
        self.pin = self.paper.with_name("pins.md")
        self.pdf = self.root / "10_raw" / "papers" / "study.pdf"
        self.pdf.parent.mkdir(parents=True)
        self.ref = "10_raw/papers/study.pdf"

    def put_pdf(self):
        import pymupdf
        with pymupdf.open() as doc:
            doc.new_page().insert_text((30, 50), "An entirely different passage on page one.")
            doc.new_page().insert_text((30, 50), "The comparison included twelve independent forest sites.")
            doc.save(self.pdf)

    def test_cross_folder_fallback_uses_real_page_and_refuses_aliases(self):
        self.put_pdf()
        text = "The comparison included twelve independent forest sites."
        self.paper.with_name("study.pdf").write_bytes(b"wrong sibling")
        for prefix in ("<!-- pdf-p0002 -->\n", ""):
            self.paper.write_text("---\npdf_file: "+self.ref+"\n---\n"+prefix+"Bad transcription.",encoding="utf-8")
            cards, errors = verify_and_pack_llm_claims(self.paper, [dict(CLAIM,page=2,verbatim_quote=text)])
            self.assertFalse(errors)
            self.assertEqual(cards[0]["match_basis"], "pdf_page")
            self.assertEqual(cards[0]["pdf_sha256"], sha256_file(self.pdf))
            result = crystallize_margin_pin(self.paper, self.pin, page=2, verbatim_quote=text,
                                            note=prefix or "observation", hub_root=self.root)
            self.assertEqual(result["match_basis"], "pdf_page")
            self.assertIn(sha256_file(self.pdf), self.pin.read_text(encoding="utf-8"))
        for ref in ("../study.pdf", "10_raw/papers/../study.pdf", "30_work/life/study.pdf",
                    "C:/outside/study.pdf", "//host/share/study.pdf", "10_raw/papers/missing/study.pdf",
                    "10_raw/papers/study.pdf:stream.pdf", "10_raw/papers/%2e%2e/study.pdf"):
            self.assertIsNone(_companion_pdf(self.paper,ref), ref)
        self.assertIsNone(_companion_pdf(self.paper,self.ref,self.root/"30_work"))
        self.assertEqual(_companion_pdf(self.paper,self.ref.replace("/","\\")),self.pdf)
        self.pdf.unlink()
        self.assertIsNone(_companion_pdf(self.paper,self.ref))

    def test_no_fake_pages_or_silent_pin_overwrite(self):
        self.paper.write_text(QUOTE,encoding="utf8")
        def pin(page, **kw):
            return crystallize_margin_pin(self.paper,self.pin,page=page,verbatim_quote=QUOTE,note="review",**kw)
        for invalid in (True,0,-1,1,99):
            with self.assertRaises(ValueError):
                pin(invalid)
        self.assertFalse(self.pin.exists())
        self.paper.write_text("<!-- pdf-p0001 -->\n"+QUOTE,encoding="utf8")
        result = pin(1)
        self.assertEqual(result["match_basis"], "markdown_page")
        self.assertIsNone(result["pdf_sha256"])
        original = self.pin.read_bytes()
        with self.assertRaisesRegex(RuntimeError,"409"):
            pin(1, expected_sha256="bad")
        self.assertEqual(pin(1)["status"],"already_present")
        self.paper.write_bytes(self.paper.read_bytes()+b"\n")
        with self.assertRaisesRegex(RuntimeError,"409"):
            pin(1)
        self.assertEqual(original,self.pin.read_bytes())
        self.put_pdf()
        self.paper.write_text("---\npdf_file: "+self.ref+"\n---\n<!-- pdf-p0099 -->\n"+QUOTE,encoding="utf8")
        with self.assertRaises(ValueError):
            pin(99)
        self.assertEqual(original,self.pin.read_bytes())
        cards, errors = verify_and_pack_llm_claims(self.paper, [dict(CLAIM, page=99)])
        self.assertFalse(cards)
        self.assertIn("outside physical PDF", errors[0])

    def test_unbound_direction_cannot_silence_a_short_opposite_clause(self):
        quote = "Species richness declined by 42% in abandoned paddies."
        meta = dict(material_state="inspected",denominator="abandoned paddies",
                    claim_summary="Species richness increased by 42%.",claimed_direction="increase")
        for supplied in ({},{"estimate":None},{"comparison_arms":[]},{"arm1":{}, "arm2":{}}):
            c = read_checks(quote,dict(meta,**supplied))
            self.assertIn("claimed_direction_unbound", c["flags"])
            self.assertIn("direction_conflict", c["flags"])
            self.assertEqual(c["interpretation"],"needs_review")
        c = read_checks("As grazing increased, species richness declined in abandoned paddies.",meta)
        self.assertEqual(c["flags"], ["claimed_direction_unbound"])
        self.assertNotIn("claimed_direction_unbound", read_checks(QUOTE,CLAIM)["flags"])

    def test_textless_scan_needs_exact_transcript_anchor_and_both_hashes(self):
        import pymupdf
        with pymupdf.open() as doc:
            doc.new_page().insert_text((20,30),"Different text with a real text layer.")
            doc.new_page().draw_rect(pymupdf.Rect(20,20,30,40))
            doc.save(self.pdf)
        header = "---\npdf_file: "+self.ref+"\n---\n"
        def pin(page):
            return crystallize_margin_pin(self.paper,self.pin,page=page,verbatim_quote=QUOTE,note="review")
        self.paper.write_text(header+"<!-- pdf-p0001 -->\n"+QUOTE,encoding="utf8")
        for n in (1,2,99):
            with self.assertRaises(ValueError):
                pin(n)
        self.assertFalse(self.pin.exists())
        self.paper.write_text(header+"<!-- pdf-p0002 -->\n"+QUOTE,encoding="utf8")
        receipt = pin(2)
        self.assertEqual(receipt["match_basis"],"markdown_page")
        self.assertEqual(receipt["pdf_text_layer"],"empty")
        self.assertIn("扫描页无文字层 · 仅转录页锚点",receipt["locator"])
        self.assertEqual(pin(2)["status"],"already_present")
        content = self.pin.read_text(encoding="utf8")
        for p in (self.paper,self.pdf):
            self.assertIn(sha256_file(p),content)
        self.paper.write_bytes(self.paper.read_bytes()+b"\n")
        with self.assertRaisesRegex(RuntimeError,"409"):
            pin(2)
        self.pdf.write_bytes(b"unreadable")
        with self.assertRaises(ValueError):
            pin(2)
        self.assertEqual(content,self.pin.read_text(encoding="utf8"))

    def test_dashes_signs_digits_denominator_and_units(self):
        for dash in "-−–—":
            proposed = dict(CLAIM, estimate=dash+"0.42", time_window="2004"+dash+"2009")
            self.assertEqual(read_checks(QUOTE, proposed)["flags"], [])
            self.assertEqual(extract_signals(dash+"0.42")["numbers"],extract_signals("-0.42")["numbers"])
        self.assertNotEqual(extract_signals("−0.42")["numbers"],extract_signals("0.42")["numbers"])
        for change, flag in [
            ({"estimate":"0.42"},"estimate_unanchored"),
            ({"estimate":"-0.4"},"estimate_unanchored"),
            ({"claimed_direction":"increase"},"estimate_direction_conflict"),
            ({"denominator_and_unit":"n = 2 samples (ug/L)"},"denominator_and_unit_unanchored"),
            ({"denominator_and_unit":"n = 24 samples (mg/L)"},"unit_unanchored"),
            ({"time_window":"2004–2008"},"time_window_unanchored"),
        ]:
            self.assertIn(flag, read_checks(QUOTE,dict(CLAIM,**change))["flags"])
        ratio=read_checks("Relative risk 0.72 in 24 participants.",dict(
            material_state="inspected",denominator_and_unit="24 participants",estimate=0.72,
            effect_scale="ratio",claimed_direction="increase"))
        self.assertIn("estimate_direction_conflict",ratio["flags"])

    def test_complex_prose_never_enters_an_approved_state(self):
        for q in ("Species richness declined by 42% without traditional mowing.",
                  "As grazing increased, richness declined."):
            result=read_checks(q+" We examined 12 sites.",dict(material_state="inspected",
                claim_summary="Richness increased.",denominator_and_unit="12 sites",
                checks={"interpretation":"approved","use_permission":"approved","reproduction":"verified"}))
            self.assertIn(result["interpretation"], {"pending_review", "needs_review"})
            self.assertEqual(result["use_permission"],"not_granted")
            self.assertEqual(result["reproduction"],"not_run")
            self.assertEqual(result["numeric_audit"]["status"],"not_run")

    def test_arms_reference_subject_and_time_must_agree(self):
        def compare(first,second,**overrides):
            cl=dict(arm1=first,arm2=second,comparison_type="before_after",material_state="inspected",
                    denominator_and_unit="12 sites",claimed_direction="decrease")
            return read_checks(first["excerpt"]+" "+second["excerpt"],{**cl,**overrides})["flags"]
        a=dict(subject="North",time_window="2004",denominator="12 sites",value=4755,unit="mg/L",
               outcome="zinc",excerpt="North 2004, 12 sites, zinc 4,755 mg/L.")
        b=dict(a,subject="South",time_window="2009",value=167,excerpt="South 2009, 12 sites, zinc 167 mg/L.")
        self.assertIn("before_after_subject_changed",compare(a,b))
        b.update(subject="North",excerpt=b["excerpt"].replace("South","North"))
        self.assertFalse(compare(a,b))
        self.assertIn("comparison_denominator_mismatch",compare(a,b,unit="Mg/L"))
        self.assertIn("comparison_outcome_mismatch",compare(a,b,outcome="lead"))
        self.assertIn("comparison_direction_conflict",compare(a,b,claimed_direction="increase"))
        self.assertIn("before_after_time_order",compare(b,a))
        self.assertIn("comparison_outcome_unanchored",compare(a,dict(b,outcome="lead")))
        self.assertIn("comparison_denominator_changed",compare(a,dict(b,unit="ug/L")))
        self.assertIn("comparison_value_unanchored",compare(a,dict(b,value=16)))
        self.assertIn("comparison_excerpts_overlap",compare(a,a))
        for borrowed in (2009, 12):
            self.assertIn("comparison_value_ambiguous",compare(a,dict(b,value=borrowed)))
        self.assertIn("comparison_excerpt_unanchored",read_checks(a["excerpt"]+" "+b["excerpt"],
            dict(arm1=a,arm2=dict(b,excerpt=b["excerpt"].replace("mg/L","Mg/L"),unit="Mg/L")))["flags"])

    def test_local_numerical_checks_reject_borrowed_or_unusable_values(self):
        examples=[
            ("In 25 plots the mean = 10, SD = 2, and 95% CI [5.87,14.13].",
             dict(check="se_vs_sd_trap",reported_spread_label="SD",mean=10,spread=2,n=25,
                  ci95_low=5.87,ci95_high=14.13),"review_possible_se_as_sd"),
            ("There were 120 visits at 12 sites; df=118.",
             dict(check="df_sample_audit",design="two_group_t",df_reported=118,n_declared=120,n_independent_clusters=12),
             "review_cluster_dependence"),
            ("In 7 observations the integer mean was 3.45.",
             dict(check="grim_grimmer",n=7,mean_str="3.45"),"confirmed_grim_impossible_mean"),
            (QUOTE,STAT,"confirmed_gross_decision_error"),
        ]
        for quote,item,verdict in examples:
            r=read_checks(quote,dict(CLAIM,numeric_checks=[item]))
            self.assertEqual(r["numeric_audit"]["results"][0]["verdict"],verdict)
            if verdict.startswith("confirmed_"):
                self.assertIn("numeric_discrepancy", r["flags"])
            else:
                self.assertEqual(r["numeric_audit"]["status"], "needs_review")
            self.assertEqual(r["reproduction"],"not_run")
            self.assertEqual(r["use_permission"],"not_granted")
        for bad in (dict(STAT,p_operator="<"),dict(STAT,df=21),dict(STAT,p_str="0.05"),
                    dict(STAT,stat_value=-1.7),dict(STAT,stat_value="NaN"),dict(STAT,excerpt="somewhere else"),
                    dict(check="unavailable"),dict(check="df_sample_audit",df_reported=20),None):
            result=read_checks(QUOTE,dict(CLAIM,numeric_checks=[bad]))
            self.assertEqual(result["numeric_audit"]["status"],"needs_review",bad)
            self.assertIn("numeric_needs_review",result["flags"])

    def test_signed_and_case_sensitive_quotations_survive_into_the_draft(self):
        text = "−\n0.42 mg/L was reported in twelve samples."
        self.paper.write_text("<!-- pdf-p0001 -->\n"+text, encoding="utf8")
        def pack(q):
            return verify_and_pack_llm_claims(self.paper, [dict(CLAIM, verbatim_quote=q)])
        negative = text.replace("−\n", "-")
        positive = negative[1:]
        self.assertFalse(pack(text)[1])
        for q in (positive, negative, text.replace("mg/", "Mg/")):
            self.assertTrue(pack(q)[1])
        self.assertTrue(compare_texts(negative, text)["ok"])
        drift = compare_texts(negative, positive)
        self.assertFalse(drift["ok"])
        self.assertEqual(drift["checks"]["reproduction"], "not_run")
        self.assertEqual(drift["checks"]["use_permission"], "not_granted")

    def test_statistics_bind_roles_precision_and_exact_subrow(self):
        q = QUOTE.replace("0.03", "0.1046")
        correct = dict(STAT, p_reported=0.1046, p_str="0.1046")
        def check(quote, item):
            result = read_checks(quote, dict(CLAIM, numeric_checks=[item]))
            self.assertEqual(result["reproduction"], "not_run")
            self.assertEqual(result["use_permission"], "not_granted")
            return result["numeric_audit"]["status"]
        self.assertEqual(check(q,correct), "consistent")
        for changed in (dict(df=24), dict(stat_value=24,stat_str="24"), dict(stat_type="z"),
                        dict(p_str="0.104600"),dict(p_operator=">"),dict(tolerance=999)):
            self.assertEqual(check(q,dict(correct,**changed)), "needs_review",changed)
        extra = q+" Another test was t(24)=1.73, p=0.3."
        self.assertEqual(check(extra, correct), "needs_review")
        self.assertEqual(check(extra, dict(correct,excerpt=q)), "consistent")
        partition = dict(check="partition_and_scale", parts=[12, 15], reported_total=35,
                         mutually_exclusive=True, same_observation_unit=True)
        source = "Across 35 samples, 12 and 15 were assigned."
        self.assertEqual(check(source,partition), "discrepancy")
        self.assertEqual(check(source,dict(partition,tolerance=100)), "needs_review")
        self.assertEqual(check(source,dict(partition,mutually_exclusive=False)), "needs_review")

    def test_matrix_output_preserves_intervening_writes(self):
        data, target = self.root/"rcs.jsonl", self.root/"matrix.md"
        data.write_text("",encoding="utf8")
        target.write_text("old",encoding="utf8")
        def concurrent_change(*args, **kwargs):
            target.write_text("author edit",encoding="utf8")
            return build_matrix(*args,**kwargs)
        with patch.object(matrix_tool, "build_matrix", concurrent_change):
            self.assertEqual(matrix_tool.main([str(data),"--md-out",str(target),"--expect-md-sha256",
                                              hashlib.sha256(b"old").hexdigest(),"--workbench","plain"]), 49)
        self.assertEqual(target.read_text(encoding="utf8"),"author edit")
        self.assertFalse(list(target.parent.glob("*.cas-lock")))

    def test_unresolved_reanalysis_cannot_increase_independent_count(self):
        self.put_pdf()
        packet = self.root/"claim.md"
        source = """---
claim_id: synthetic
status: contested
study_cluster_ids: [case-a, case-b, shared]
n_eff: 2
doc_count: 5
evidence:
  - work_id: alpha
    study_cluster_id: case-a
    role: confirmatory
  - work_id: beta
    study_cluster_id: case-b
    role: replication
  - work_id: review
    study_cluster_id: shared
    role: method-comparison
    overlap: unresolved
  - work_id: reanalysis
    study_cluster_id: shared
    role: method-comparison
  - work_id: commentary
    role: method-commentary
counterexample_search_bound: "Examined all five synthetic records"
primary_anchor: "[[10_raw/papers/study.pdf#page=2]]"
---
"""
        def evaluate(content):
            packet.write_text(content,encoding="utf8")
            return validate_claim_file(packet,vault_root=self.root,strict_status=True)
        self.assertTrue(evaluate(source)["ok"])
        inflated = source.replace("n_eff: 2","n_eff: 3")
        for ref in (inflated,inflated.replace("role: method-comparison","role: confirmatory")):
            self.assertTrue(any("double-dipping" in e for e in evaluate(ref)["errors"]))

    def test_weak_locator_only_hits_do_not_turn_into_integrity_alerts(self):
        self.paper.write_text("<!-- pdf-p0001 -->\n"+QUOTE,encoding="utf8")
        row = extract_rcs_from_md(self.paper,"zinc samples",min_score=0)[0]
        self.assertEqual(row["verification_mode"],"candidate_locator_prefilter")
        data = self.root/"rcs.jsonl"
        data.write_text(json.dumps(dict(row,relevance_score=1,highlight_role="evidence")), encoding="utf8")
        self.assertFalse(build_matrix([data],min_score=8)["studies"])
        candidate = build_matrix([data],min_score=1)["studies"][0]["evidence_passages"][0]
        self.assertIsNone(candidate["checks"]["quote_matched"])
        self.assertEqual(candidate["checks"]["flags"],["locator_candidate_only"])

    def test_matrix_leads_with_the_actual_opposing_excerpt(self):
        first = "The first study paragraph supports the initial proposal."
        self.paper.write_text("<!-- pdf-p0001 -->\n"+first+"\n"+QUOTE,encoding="utf8")
        packed,errors=verify_and_pack_llm_claims(self.paper,[
            dict(CLAIM,verbatim_quote=first,support_verdict="verified",relevance_score=10),
            dict(CLAIM,relevance_score=1,numeric_checks=[STAT])])
        self.assertFalse(errors)
        data=self.root/"rcs.jsonl"
        data.write_text("\n".join(json.dumps(row) for row in packed),encoding="utf8")
        result = build_matrix([data],min_score=9)
        self.assertEqual(len(result["studies"][0]["evidence_passages"]),2)
        md=render_markdown(result)
        self.assertIn(QUOTE,md)
        self.assertNotIn(first,md)
        self.assertIn("待核反证 1 条",md)

    def test_evidence_matrix_replays_numbers_and_retains_weak_counterevidence(self):
        self.paper.write_text("<!-- pdf-p0001 -->\n"+QUOTE,encoding="utf8")
        item=dict(CLAIM,highlight_role="evidence",relevance_score=1,numeric_checks=[STAT],
                  checks={"use_permission":"approved","numeric_audit":{"status":"consistent"}})
        packed,errors=verify_and_pack_llm_claims(self.paper,[item])
        self.assertFalse(errors)
        row=packed[0]
        self.assertEqual(row["epistemic_2d"]["support_verdict"], "conditional")
        self.assertEqual(row["proposed_support_verdict"], "contradicted")
        self.assertEqual(row["highlight_role"],"counterevidence")
        audit=row["checks"]["numeric_audit"]
        self.assertEqual(audit["source_sha256"],sha256_file(self.paper))
        self.assertEqual(audit["quote_sha256"],hashlib.sha256(QUOTE.encode()).hexdigest())
        self.assertEqual(audit["status"],"discrepancy")
        data=self.root/"rcs.jsonl"
        def replay():
            data.write_text(json.dumps(row),encoding="utf8")
            matrix=build_matrix([data],min_score=9)
            return matrix["studies"][0]["evidence_passages"][0],render_markdown(matrix)
        p,md=replay()
        self.assertIn("待核反证 1 条",md)
        self.assertIn("统计不一致 1 条",md)
        self.assertEqual(p["checks"]["numeric_audit"],audit)
        self.assertEqual(p["checks"]["use_permission"],"not_granted")
        work = row["work_cluster_id"]
        row["work_cluster_id"]="unrelated-study"
        self.assertIn("evidence_changed_or_unbound",replay()[0]["checks"]["flags"])
        row["work_cluster_id"]=work
        row["checks"]["numeric_audit"]={"status":"consistent"}
        p,_=replay()
        self.assertIn("numeric_receipt_changed",p["checks"]["flags"])
        self.assertEqual(p["checks"]["numeric_audit"]["status"],"discrepancy")
        row["numeric_checks"][0]["df"]=21
        self.assertEqual(item["numeric_checks"][0]["df"],20)
        p,_=replay()
        self.assertIn("evidence_changed_or_unbound",p["checks"]["flags"])
        self.assertIsNone(p["checks"]["quote_matched"])
