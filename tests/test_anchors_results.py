"""Frozen bytes, movable selectors, and result-label conservation."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), *(str(ROOT / f"lj-{n}" / "scripts") for n in ("read", "write", "synthesis"))]
from _lj.anchors import locate, replay
from _lj.bindings import check_bindings
from _lj.ledger import compute_canonical_ledger_hash, validate_ledger
from build_matrix import build_matrix, render_markdown
from check_drift import compare_texts
from extract_rcs import verify_and_pack_llm_claims
from reading_surfaces import upsert_verified_row
from validate_claims import validate_claim_file


class TextAnchors(unittest.TestCase):
    def test_transport_and_frozen_byte_interval(self):
        raw = "\ufeff第一行\r\n<!-- pdf-p0003 -->\r\n测量 9 m²\nat site A.\r\nNext".encode()
        quote = "测量 9 m²\nat site A."
        mark = locate(raw, source_id="W", claim_id="C", exact=quote, scope={"page": 3})
        snap = mark["snapshot"]
        self.assertEqual(raw[snap["byte_start"]:snap["byte_end"]].decode(), quote)
        self.assertTrue(replay(raw, mark)["quote_matched"])
        with self.assertRaises(ValueError):
            replay(raw, {**mark, "snapshot": {**snap, "byte_end": snap["byte_end"] - 1}})
        modified = raw.replace("第一行".encode(), "第一行。".encode())
        with self.assertRaisesRegex(RuntimeError, "409"):
            replay(modified, mark)
        moved = replay(modified, mark, relocate=True)
        self.assertEqual(moved["anchor"]["claim_id"], "C")
        self.assertEqual(moved["anchor"]["snapshot"]["byte_start"], snap["byte_start"] + 3)
        self.assertTrue(moved["relocated"])
        self.assertEqual(moved["interpretation"], "needs_review")
        self.assertEqual(moved["use_permission"], "not_granted")
        with self.assertRaises(ValueError):
            replay(raw.replace("²".encode(), b"2"), mark, relocate=True)
        for text in ("测量 9 m²\r\nat site A.", "测量 9 m²\nat site A."):
            b = ("\ufeff\n\r\n\n" + text + "\r\nZ").encode()
            span = locate(b, source_id="A", exact=quote)["snapshot"]
            self.assertEqual(b[span["byte_start"]:span["byte_end"]], text.encode())

    def test_context_scope_and_ambiguity(self):
        raw = b"---\ntitle: fake supporting quote\n---\n# A\nfirst SAME.\n# B\nsecond SAME.\n"
        for kwargs in ({"exact": "SAME"}, {"exact": "fake supporting quote"},
                       {"exact": "SAME", "scope": {"page": 2}}, {"exact": "same"}):
            with self.assertRaises(ValueError):
                locate(raw, source_id="work", **kwargs)
        a = locate(raw, source_id="work", exact="SAME", scope={"section": "B"})
        b = locate(raw, source_id="work", exact="SAME", prefix="second ", suffix=".")
        self.assertEqual(a["snapshot"], b["snapshot"])
        with self.assertRaises(ValueError):
            locate(b"aaa", source_id="work", exact="aa")
        with self.assertRaises(ValueError):
            locate(b"<!-- pdf-p0001 -->\nA\n<!-- pdf-p0001 -->\nB", source_id="w", exact="B", scope={"page": 1})
        locate(b"<!-- audio-t00:59:59 -->\nA", source_id="tape", exact="A", scope={"time": "00:59:59"})

    def test_matrix_replays_source_and_never_infers_independence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paper, data = root / "work.md", root / "evidence.jsonl"
            quote = "The study did not report an increase in land area."
            claim = dict(verbatim_quote=quote, claim_summary="Land area increased.", study_cluster_id="sample-a",
                         role="seed", page=1, material_state="inspected", support_verdict="verified")
            paper.write_text("<!-- pdf-p0001 -->\n" + quote)
            cards, errors = verify_and_pack_llm_claims(paper, [claim])
            self.assertEqual(errors, [])
            self.assertIn("negation_review", cards[0]["checks"]["flags"])
            self.assertTrue(verify_and_pack_llm_claims(paper, [{**claim, "verbatim_quote": quote.upper()}])[1])
            data.write_text(json.dumps(cards[0]) + "\n")
            current = build_matrix([data], source_root=root)
            self.assertIn("[matched]", render_markdown(current))
            self.assertNotIn("Land area increased.", render_markdown(current))
            self.assertIn("[candidate]", render_markdown(build_matrix([data])))
            paper.write_text("<!-- pdf-p0001 -->\nModified source.")
            self.assertEqual(build_matrix([data], source_root=root)["failed_replays"], 1)
            data.write_text("".join(json.dumps(dict(cards[0], work_cluster_id=k)) + "\n" for k in ("a", "b")))
            two = build_matrix([data])
            self.assertEqual((two["unique_work_clusters"], two["study_clusters_declared"]), (2, 1))
            self.assertIsNone(two["independent_studies"])
            self.assertEqual(two["study_roles"]["sample-a"], ["seed"])
            note = root / "c01.md"
            note.write_text("---\nclaim_id: c01\nstatus: supported\ndoc_count: 1\nn_eff: 2\n"
                            "study_cluster_ids: [a, b]\n---\nTwo experiments.\n")
            self.assertFalse(any("doc_count" in e for e in validate_claim_file(note, vault_root=root)["errors"]))

    def test_projection_keeps_human_annotations(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            row = dict(slug="study", locator="page 1", row_id="x", estimate=1)
            out, base = root / "table.jsonl", root / "table.base"
            upsert_verified_row(out, row, base_out=base)
            note = root / "rows" / "x.md"
            note.write_bytes(note.read_bytes() + b"Human judgement")
            before = out.read_bytes()
            with self.assertRaisesRegex(RuntimeError, "409"):
                upsert_verified_row(out, dict(row, estimate=2), base_out=base)
            self.assertEqual(out.read_bytes(), before)
            self.assertTrue(note.read_bytes().endswith(b"Human judgement"))
            with self.assertRaises(ValueError):
                upsert_verified_row(out, dict(row, row_id="../unsafe"), base_out=base)


class KeyedResults(unittest.TestCase):
    def setUp(self):
        self.model = dict(model_id="m", paradigm="frequentist", n_raw=12, n_analysis=10, n_clusters=10,
                          cluster_unit="site", detection_or_effort_handling="standardized",
                          attrition_steps=[dict(dropped=2, reason="no visit")],
                          sanity_probe=dict(method="null", passed=True),
                          estimates=[dict(term=k.lower(), label=k, estimate=x, interval=[x-.1, x+.1], unit="kg")
                                     for k, x in (("North", .23), ("South", .72))])
        self.ledger = dict(schema_version="lj-results-ledger/v4", stage="confirmatory",
                           claim_ceiling="observational_adjusted", data_sha256="a"*64, script_sha256="b"*64,
                           models=[self.model])
        self.ledger["ledger_sha256"] = compute_canonical_ledger_hash(self.ledger)
        self.original = "North 0.23 kg. South 0.72 kg."
        self.swapped = "North 0.72 kg. South 0.23 kg."
        self.bindings = dict(schema="lj-bindings/v1", ledger_sha256=self.ledger["ledger_sha256"],
                             source_id="draft", bindings=[
                                 dict(claim_id=k, model_id="m", term=k.lower(), field="estimate",
                                      digits=2, n=10, unit="kg", exact=f"{k} {v} kg")
                                 for k, v in [("North", "0.23"), ("South", "0.72")]])

    def test_strict_parsing_seal_and_explicit_ratio_precision(self):
        from _lj.jsonio import loads
        from _lj.ledger import validate_ledger, ratio_error
        for encoded in (b'{"outer":{"estimate":1,"estimate":2}}', b'NaN', b'-Infinity', b'1e999'):
            with self.assertRaises(ValueError):
                loads(encoded)
        self.assertTrue(validate_ledger(self.ledger, {"cluster_unit": "site"})[0])
        design = dict(schema_version="lj-design-spec/v3", stage="confirmatory", cluster_unit="site",
                      estimand="contrast", hypothesis_primary="increase", hypothesis_rival="decline",
                      decisive_contrast="paired", forbidden_circular_covariates=[])
        self.assertEqual(validate_ledger(self.ledger, design)[0], [])
        frac = dict(numerator=137, denominator=250, unit="proportion", estimate=0.548)
        self.assertIsNone(ratio_error(frac, legacy=False))
        self.assertIsNone(ratio_error(dict(frac, estimate=0.55, digits=2), legacy=False))
        self.assertIsNone(ratio_error(dict(frac, estimate=54.8, unit="%"), legacy=False))
        for edit in (dict(estimate=54.8), dict(estimate=0.549), dict(denominator=0), dict(estimate=True),
                     dict(numerator=251, estimate=1.004), dict(estimate=0.54, digits=2)):
            self.assertIsNotNone(ratio_error({**frac, **edit}, legacy=False))

    def test_rerun_unit_or_label_swap_does_not_pass_with_unchanged_numbers(self):
        from _lj.audit_handoff import compare_outputs
        import copy
        for field in ("unit", "label", "interval_level"):
            other = copy.deepcopy(self.model)
            other["estimates"][0][field] = "changed"
            self.assertTrue(compare_outputs(self.model, other, 0))

    def test_permutation_is_not_an_edit_or_rounding(self):
        for ledger in (self.ledger, None):
            self.assertTrue(compare_texts(self.original, "South 0.72 kg. North 0.23 kg.", ledger)["ok"])
            self.assertIn("group_value_swap", compare_texts(self.original, self.swapped, ledger))
        self.assertEqual(len(check_bindings(self.original.encode(), self.ledger, self.bindings)), 2)
        for bad in (self.swapped, self.original.replace("kg", "kg²"), self.original.replace("North", "FarNorth"),
                    self.original.replace("0.23", "0.239")):
            with self.assertRaises(ValueError):
                check_bindings(bad.encode(), self.ledger, self.bindings)
        for edit in (dict(n=11), dict(unit="mg"), dict(scale=100), dict(term="south"), dict(digits=1)):
            rows = [{**self.bindings["bindings"][0], **edit}]
            with self.assertRaises(ValueError):
                check_bindings(self.original.encode(), self.ledger, dict(self.bindings, bindings=rows))

    def test_duplicate_model_keys_bad_counts_and_missing_files(self):
        self.assertFalse(validate_ledger(self.ledger)[0])
        for edit in (dict(n_raw=True), dict(n_clusters=True), dict(estimates=self.model["estimates"] * 2),
                     dict(attrition_steps=[dict(dropped=True, reason="missing")])):
            self.assertTrue(validate_ledger(dict(self.ledger, models=[{**self.model, **edit}]))[0])
        self.assertTrue(validate_ledger(dict(self.ledger, models=[self.model, self.model]))[0])
        ledger = dict(self.ledger, data_path="nonexistent-input.csv")
        ledger["ledger_sha256"] = compute_canonical_ledger_hash(ledger)
        self.assertFalse(compare_texts(self.original, self.original, ledger)["ok"])


if __name__ == "__main__":
    unittest.main()
