"""Check the installed prompt contract, not model behaviour."""
import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / "lj-question"


class QuestionSelection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entry = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        cls.guide = (ROOT / "references/selection-check.md").read_text(encoding="utf-8")

    def test_discoverable_before_design(self):
        self.assertIn("撞库", self.entry.split("---", 2)[1])
        link = "(references/selection-check.md)"
        self.assertEqual(self.entry.count(link), 1)
        self.assertLess(self.entry.index(link), self.entry.index("Match the design"))
        self.assertIn("across turns", self.entry)

    def test_exploration_and_explicit_narrowing_survive(self):
        self.assertRegex(self.entry, r"unranked|[Dd]o not rank")
        self.assertIn("explicit request to narrow", self.guide)
        self.assertIn("without a total score", self.guide)

    def test_question_change_and_data_failure_are_distinct(self):
        self.assertIn("change of question", self.entry)
        self.assertIn("different evidence route", self.guide)
        self.assertRegex(self.guide, r"measurement.{0,50}prerequisite")
        self.assertIn("reopening condition", self.guide)
        self.assertIn("long-term choice", self.guide)

    def test_handoff_requires_runnable_evidence(self):
        block = re.search(r"## Test readiness[^#]+", self.guide).group()
        for term in ("real comparison", "independent units", "reproducible command",
                     "original prediction", "provisional"):
            with self.subTest(term=term):
                self.assertIn(term, block)
