"""Unit tests for `_shared/note_hygiene.py` (anchor-check, ledger-lint, supersede, cleanroom-guard)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "_shared"))

import note_hygiene as nh  # noqa: E402


class TestNoteHygiene(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self._tmp.name)
        (self.vault / "10_raw" / "papers").mkdir(parents=True)
        (self.vault / "20_wiki" / "notes").mkdir(parents=True)
        (self.vault / "30_work" / "proj").mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_anchor_check_flags_unanchored_and_passes_anchored(self) -> None:
        p = self.vault / "30_work" / "proj" / "notes.md"
        p.write_text(
            "---\ntitle: test\n---\n\n"
            "- Xu & Signer (2026) found paraphrasing loses provenance.\n"
            "- Schmidt (2016) documented sparse indexes ([[10_raw/papers/2016-schmidt.pdf#page=18|P18]]).\n",
            encoding="utf-8",
        )
        res = nh.run_anchor_check(p)
        self.assertFalse(res["ok"])
        self.assertEqual(res["checked_source_lines"], 2)
        self.assertEqual(res["unanchored_count"], 1)

    def test_ledger_lint_checks_six_fields_and_zero_vs_na(self) -> None:
        bad = self.vault / "30_work" / "proj" / "bad-ledger.md"
        bad.write_text(
            "---\ndate_precision: day\nunit: individuals\n---\n\n"
            "| date | species | count |\n| --- | --- | --- |\n| 2026-04-01 | Woodcock | - |\n",
            encoding="utf-8",
        )
        res_bad = nh.run_ledger_lint(bad)
        self.assertFalse(res_bad["ok"])
        self.assertIn("site_or_frame", res_bad["missing_required_fields"])
        self.assertIn("observer", res_bad["missing_required_fields"])
        self.assertIn("denominator", res_bad["missing_required_fields"])
        self.assertIn("effort", res_bad["missing_required_fields"])
        self.assertEqual(res_bad["ambiguous_total"], 1)

        good = self.vault / "30_work" / "proj" / "good-ledger.md"
        good.write_text(
            "---\ndate_precision: day\nsite_or_frame: Sauk (b) fixed transect\nobserver: AL\n"
            "unit: rabbits/hr\ndenominator: 1 hr\neffort: 1 hr walk\n---\n\n"
            "| date | count | visited |\n| --- | --- | --- |\n| 1941-04-26 | 0 | NA |\n",
            encoding="utf-8",
        )
        res_good = nh.run_ledger_lint(good)
        self.assertTrue(res_good["ok"])

    def test_supersede_dry_run_apply_cas_and_cycle_block(self) -> None:
        old_n = self.vault / "20_wiki" / "notes" / "old-idea.md"
        new_n = self.vault / "20_wiki" / "notes" / "new-idea.md"
        old_n.write_text("---\nid: n001\ntitle: Old\n---\n\nOriginal text.\n", encoding="utf-8")
        new_n.write_text("---\nid: n002\ntitle: New\n---\n\nRevised text.\n", encoding="utf-8")

        sha = nh.sha256_file(old_n)
        # Dry run does not mutate
        code, res = nh.run_supersede(old_n, new_n, apply=False, expected_sha256=sha, vault_root=self.vault)
        self.assertEqual(code, 0)
        self.assertEqual(res["mode"], "dry-run")
        self.assertEqual(nh.sha256_file(old_n), sha)

        # Wrong SHA triggers 409 Conflict (exit 49)
        code_bad, _ = nh.run_supersede(old_n, new_n, apply=True, expected_sha256="deadbeef", vault_root=self.vault)
        self.assertEqual(code_bad, nh.EXIT_CONFLICT)

        # Apply succeeds and preserves body + immutable ID
        code_ok, _ = nh.run_supersede(old_n, new_n, apply=True, expected_sha256=sha, vault_root=self.vault)
        self.assertEqual(code_ok, 0)
        txt = old_n.read_text(encoding="utf-8")
        self.assertIn("status: superseded", txt)
        self.assertIn('superseded_by: "[[new-idea]]"', txt)
        self.assertIn("id: n001", txt)
        self.assertIn("Original text.", txt)

        # Reverse supersede blocked as cycle
        code_cyc, res_cyc = nh.run_supersede(new_n, old_n, apply=False, vault_root=self.vault)
        self.assertEqual(code_cyc, 1)
        self.assertIn("cycle", res_cyc["error"].lower())

        # Mutating 10_raw forbidden
        raw_f = self.vault / "10_raw" / "papers" / "paper.md"
        raw_f.write_text("raw", encoding="utf-8")
        code_raw, _ = nh.run_supersede(raw_f, new_n, apply=True, vault_root=self.vault)
        self.assertEqual(code_raw, nh.EXIT_FORBIDDEN)

    def test_cleanroom_guard_preserves_my_take_and_blocks_disallowed_sections(self) -> None:
        note = self.vault / "20_wiki" / "notes" / "concept.md"
        note.write_text(
            "---\ntitle: Test\n---\n\n## 我的判断 (My Take)\nJuan wrote this verbatim.\n\n## Changelog\n- 2026-12-01 init\n",
            encoding="utf-8",
        )
        blk = self.vault / "30_work" / "proj" / "socratic.md"
        blk.write_text("- What falsifier would flip this claim?\n", encoding="utf-8")

        # Forbidden section blocked
        code_forb, _ = nh.run_cleanroom_guard(
            note, section="我的判断 (My Take)", write_block=blk, apply=True, vault_root=self.vault
        )
        self.assertEqual(code_forb, nh.EXIT_FORBIDDEN)

        # Allowed AI section succeeds & preserves My Take byte-for-byte
        sha = nh.sha256_file(note)
        code_ok, res = nh.run_cleanroom_guard(
            note, section="AI 苏格拉底追问", write_block=blk, apply=True, expected_sha256=sha, vault_root=self.vault
        )
        self.assertEqual(code_ok, 0)
        self.assertTrue(res["human_locks_preserved"])
        after = note.read_text(encoding="utf-8")
        self.assertIn("Juan wrote this verbatim.", after)
        self.assertIn("## AI 苏格拉底追问\n- What falsifier would flip this claim?", after)


if __name__ == "__main__":
    unittest.main()
