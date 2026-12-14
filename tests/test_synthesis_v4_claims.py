"""Unit tests for `lj-synthesis v4.0` deterministic claim-packet validator (`validate_claims.py`)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYNTH_SCRIPTS = ROOT / "lj-synthesis" / "scripts"
sys.path.insert(0, str(SYNTH_SCRIPTS))

import validate_claims as vc  # noqa: E402
import verify_synthesis as vs  # noqa: E402


VALID_BASE = """filters:
  and:
    - file.inFolder("claims")
    - file.ext == "md"
views:
  - type: table
    name: Contested Claims
    filters:
      or:
        - status == "contested"
        - status == "underdetermined"
    order:
      - claim_id
      - title
      - status
      - n_eff
"""


class TestSynthesisV4Claims(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.claims_dir = self.root / "claims"
        self.claims_dir.mkdir(parents=True)
        (self.root / "10_raw" / "papers").mkdir(parents=True)
        import pymupdf
        with pymupdf.open() as doc:
            for _ in range(12):
                doc.new_page()
            doc.save(self.root / "10_raw" / "papers" / "2026-demo.pdf")
        (self.root / "10_raw" / "papers" / "2026-demo.md").write_text(
            "---\npage_count: 12\n---\n\n<!-- pdf-p0005 -->\nDemo text.\n",
            encoding="utf-8",
        )
        (self.root / "claims.base").write_text(VALID_BASE, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write_claim(self, name: str, content: str) -> Path:
        p = self.claims_dir / name
        p.write_text(content, encoding="utf-8")
        return p

    def test_valid_v4_claim_packets_and_base_pass(self) -> None:
        self._write_claim(
            "c1-valid-supported.md",
            """---
claim_id: "C1"
title: "Scale transformation resolves apparent diversity conflict"
status: "supported"
work_id:
  - "levin1992"
  - "chase2018"
study_cluster_id:
  - "cluster:levin-1992-theory"
  - "cluster:chase-2018-sad"
doc_count: 2
n_eff: 2
counterexample_search_bound: "Searched Ecology Letters & Trends in Ecology 2010-2025 for scale-invariant counterexamples; 0 found"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=5|Demo P5]]"
---

# C1

Verified across two independent clusters → [[10_raw/papers/2026-demo.pdf#page=5|P5]].
""",
        )
        self._write_claim(
            "c2-valid-contested.md",
            """---
claim_id: "C2"
title: "Contested baseline shift under unaligned sampling frames"
status: "contested"
study_cluster_id: "cluster:andes-baseline"
doc_count: 3
n_eff: 1
counterexample_search_bound: "Checked both Morueta-Holme 2015 and Moret 2019; follow-up replies pending"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=8|Demo P8]]"
---

# C2

Three documents share one historical baseline cluster, so `n_eff` is honestly 1.
""",
        )
        self._write_claim(
            "c3-valid-underdetermined.md",
            """---
claim_id: "C3"
title: "Underdetermined long-term AI wiki drift"
status: "underdetermined"
study_cluster_id: "cluster:community-self-reports"
doc_count: 2
n_eff: 1
counterexample_search_bound: "Checked CHI/CSCW/arXiv 2024-2026; no controlled longitudinal audit exists yet"
primary_anchor: "[[10_raw/papers/2026-demo.md|JATS/MD anchor]]"
---

# C3

Evidence stops at community self-reports (`p. 4`).
""",
        )

        report = vc.validate_claims_dir(
            self.claims_dir,
            vault_root=self.root,
            strict_status=True,
        )
        self.assertTrue(report["ok"], msg=f"Expected PASS, got: {report}")
        self.assertEqual(report["checked_claims"], 3)
        self.assertEqual(report["failed_claims"], 0)
        self.assertTrue(report["base"]["ok"])

    def test_same_cluster_evidence_laundering_must_fail(self) -> None:
        # Case A: 3 works in the same cluster list, but n_eff claims 3
        p_list = self._write_claim(
            "bad-launder-list.md",
            """---
claim_id: "L1"
title: "Laundered 3 papers from 1 lab as n_eff=3"
status: "supported"
work_id: ["p1", "p2", "p3"]
study_cluster_id:
  - "cluster:lab-alpha"
  - "cluster:lab-alpha"
  - "cluster:lab-alpha"
doc_count: 3
n_eff: 3
counterexample_search_bound: "Searched PubMed 2000-2025 for independent labs"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=3|P3]]"
---

Laundered claim.
""",
        )
        res_a = vc.validate_claim_file(p_list, vault_root=self.root)
        self.assertFalse(res_a["ok"])
        self.assertTrue(any("laundering" in e.lower() for e in res_a["errors"]), msg=res_a["errors"])

        # Case B: single scalar study_cluster_id paired with n_eff: 4
        p_scalar = self._write_claim(
            "bad-launder-scalar.md",
            """---
claim_id: "L2"
title: "Single cluster scalar with inflated n_eff"
status: "supported"
study_cluster_id: "cluster:same-cohort"
doc_count: 4
n_eff: 4
counterexample_search_bound: "Checked 2 independent cohorts in OpenAlex"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=2|P2]]"
---

Inflated scalar cluster.
""",
        )
        res_b = vc.validate_claim_file(p_scalar, vault_root=self.root)
        self.assertFalse(res_b["ok"])
        self.assertTrue(any("laundering" in e.lower() for e in res_b["errors"]), msg=res_b["errors"])

        # Case C: evidence list of dicts with duplicate study_cluster_id
        p_ev = self._write_claim(
            "bad-launder-evidence.md",
            """---
claim_id: "L3"
title: "Evidence dict list laundering"
status: "supported"
n_eff: 2
evidence:
  - work_id: "preprint-v1"
    study_cluster_id: "cluster:zhou-2026"
  - work_id: "published-vor"
    study_cluster_id: "cluster:zhou-2026"
counterexample_search_bound: "Searched EMNLP/ACL 2025-2026 for null results"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=4|P4]]"
---

Preprint + VoR counted twice.
""",
        )
        res_c = vc.validate_claim_file(p_ev, vault_root=self.root)
        self.assertFalse(res_c["ok"])
        self.assertTrue(any("laundering" in e.lower() for e in res_c["errors"]), msg=res_c["errors"])

    def test_missing_or_placeholder_counterexample_bound_must_fail(self) -> None:
        p_missing = self._write_claim(
            "bad-no-bound.md",
            """---
claim_id: "B1"
title: "Missing counterexample search bound"
status: "supported"
study_cluster_id: "cluster:x1"
n_eff: 1
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=1|P1]]"
---

No counterexample boundary declared.
""",
        )
        res1 = vc.validate_claim_file(p_missing, vault_root=self.root)
        self.assertFalse(res1["ok"])
        self.assertTrue(any("counterexample_search_bound" in e for e in res1["errors"]), msg=res1["errors"])

        p_tbd = self._write_claim(
            "bad-tbd-bound.md",
            """---
claim_id: "B2"
title: "Placeholder counterexample bound"
status: "contested"
study_cluster_id: "cluster:x2"
n_eff: 1
counterexample_search_bound: "TBD"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=1|P1]]"
---

Placeholder boundary.
""",
        )
        res2 = vc.validate_claim_file(p_tbd, vault_root=self.root)
        self.assertFalse(res2["ok"])
        self.assertTrue(any("counterexample_search_bound" in e for e in res2["errors"]), msg=res2["errors"])

    def test_invalid_status_and_invalid_page_anchors_must_fail(self) -> None:
        p_bad = self._write_claim(
            "bad-status-anchor.md",
            """---
claim_id: "S1"
title: "Invalid status and out-of-bounds page"
status: "confirmed"
study_cluster_id: "cluster:s1"
n_eff: 1
counterexample_search_bound: "Searched OpenAlex & Crossref 2020-2026"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=99|P99]]"
---

Also bad zero page [[10_raw/papers/2026-demo.pdf#page=0|P0]] and fake md page [[10_raw/papers/2026-demo.md#Page 3|P3]].
""",
        )
        res = vc.validate_claim_file(p_bad, vault_root=self.root, strict_status=True)
        self.assertFalse(res["ok"])
        joined = "\n".join(res["errors"])
        self.assertIn("Invalid `status: confirmed`", joined)
        self.assertIn("page=99", joined)
        self.assertIn("page=0", joined)
        self.assertIn("Invalid `.md` heading anchor", joined)

    def test_verify_synthesis_hook_with_claims_dir(self) -> None:
        dossier = self.root / "dossier.md"
        dossier.write_text(
            """---
provenance: ai-draft
privacy: lab-internal
updated: 2026-12-01
---

# Demo Dossier

## 我的直觉、困惑与主线草稿 (Author Lock)
- Keep verbatim.

See [[10_raw/papers/2026-demo.pdf#page=5|P5]].

## Changelog
- `2026-12-01`: init.
""",
            encoding="utf-8",
        )
        self._write_claim(
            "c-ok.md",
            """---
claim_id: "C1"
status: "supported"
study_cluster_id: "cluster:demo"
n_eff: 1
counterexample_search_bound: "Searched 2020-2026 benchmark corpus; no counterexample found"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=5|P5]]"
---

Valid claim.
""",
        )
        rc_ok = vs.main([str(dossier), "--hub-root", str(self.root), "--claims-dir", str(self.claims_dir), "--json"])
        self.assertEqual(rc_ok, 0)

        # Adding a laundered claim causes verify_synthesis --claims-dir to fail
        self._write_claim(
            "c-bad.md",
            """---
claim_id: "C2"
status: "supported"
study_cluster_id: ["cluster:dup", "cluster:dup"]
n_eff: 2
counterexample_search_bound: "Checked 2020-2026 corpus"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=5|P5]]"
---

Laundered claim.
""",
        )
        rc_fail = vs.main([str(dossier), "--hub-root", str(self.root), "--claims-dir", str(self.claims_dir), "--json"])
        self.assertEqual(rc_fail, 1)

    def test_double_dipping_and_legacy_high_overlap_laundering_must_fail(self) -> None:
        p_dd = self._write_claim(
            "bad-double-dip.md",
            """---
claim_id: "DD1"
status: "supported"
n_eff: 2
evidence:
  - work_id: "seed-anomaly"
    study_cluster_id: "cluster:field-log-2024"
    role: "hypothesis-generating"
  - work_id: "independent-test"
    study_cluster_id: "cluster:independent-survey-2026"
    role: "confirmatory"
counterexample_search_bound: "Searched 2020-2026 regional surveys"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=5|P5]]"
---

Counts Night-Mode generating seed toward confirmatory n_eff=2.
""",
        )
        res_dd = vc.validate_claim_file(p_dd, vault_root=self.root)
        self.assertFalse(res_dd["ok"])
        self.assertTrue(any("double-dipping" in e.lower() for e in res_dd["errors"]), res_dd["errors"])

        p_leg = self._write_claim(
            "bad-legacy-overlap.md",
            """---
claim_id: "LEG1"
status: "supported"
dataset_cluster: "cluster:same-archive"
doc_count: 3
cluster_count: 3
overlap_sensitivity: "high (same underlying historical archive)"
counterexample_search_bound: "Checked archival catalogs 1900-2020"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=2|P2]]"
---

High overlap legacy cluster claiming 3 independent clusters.
""",
        )
        res_leg = vc.validate_claim_file(p_leg, vault_root=self.root)
        self.assertFalse(res_leg["ok"])
        self.assertTrue(any("laundering" in e.lower() for e in res_leg["errors"]), res_leg["errors"])

    def test_require_confronted_pre_outline_gate(self) -> None:
        p_unconf = self._write_claim(
            "c-unconfronted.md",
            """---
claim_id: "CF1"
status: "contested"
study_cluster_id: "cluster:cf-test"
doc_count: 2
n_eff: 1
counterexample_search_bound: "Searched 2020-2026 benchmarks"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=4|P4]]"
---

Contested claim not yet reopened.
""",
        )
        # Default mode passes
        self.assertTrue(vc.validate_claim_file(p_unconf, vault_root=self.root)["ok"])
        # Strict pre-outline G4 gate blocks unconfronted contested claim
        res_block = vc.validate_claim_file(p_unconf, vault_root=self.root, require_confronted=True)
        self.assertFalse(res_block["ok"])
        self.assertTrue(any("pre-outline gate" in e.lower() for e in res_block["errors"]), res_block["errors"])

        p_conf = self._write_claim(
            "c-confronted.md",
            """---
claim_id: "CF2"
status: "contested"
study_cluster_id: "cluster:cf-test-2"
doc_count: 2
n_eff: 1
counterexample_search_bound: "Searched 2020-2026 benchmarks"
primary_anchor: "[[10_raw/papers/2026-demo.pdf#page=4|P4]]"
confronted: true
confronted_note: "Reopened Pro/Con PDFs; scale grain flips from 4ha negative to regional positive"
---

Contested claim reopened with denominator caveat.
""",
        )
        res_pass = vc.validate_claim_file(p_conf, vault_root=self.root, require_confronted=True)
        self.assertTrue(res_pass["ok"], res_pass["errors"])
        self.assertTrue(res_pass["confronted"])


if __name__ == "__main__":
    unittest.main()
