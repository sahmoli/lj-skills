"""Run the documented two-step evidence handoff from an empty project."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXTRACT = ROOT / "lj-read/scripts/extract_rcs.py"
MATRIX = ROOT / "lj-synthesis/scripts/build_matrix.py"


class PortableFlow(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.sources = self.base / "sources"
        self.sources.mkdir()
        self.paper = self.sources / "paper.md"
        self.cards = self.base / "cards.jsonl"
        self.quote = "We sampled 12 sites."
        self.extract = (EXTRACT, "--md", "sources/paper.md", "--verify-claims", "proposals.json",
                        "--out", "cards.jsonl")
        self.replay = (MATRIX, "cards.jsonl", "--source-root", "sources")

    def cli(self, *args, want=0, with_site=False):
        isolated = ["-I"] if with_site else ["-I", "-S"]
        res = subprocess.run([sys.executable, *isolated, "-B", "-X", "utf8", *args],
                             cwd=self.base, capture_output=True, encoding="utf-8", timeout=25)
        self.assertEqual(res.returncode, want, res.stderr + res.stdout)
        return res.stdout

    def propose(self, **scope):
        proposal = dict(claim_id="C1", material_state="inspected", support_verdict="conditional",
                        verbatim_quote=self.quote, **scope)
        (self.base / "proposals.json").write_text(json.dumps([proposal]), encoding="utf-8")

    def test_pdf_bytes_are_rechecked_after_conversion_and_before_synthesis(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest("PDF integration requires PyMuPDF")
        converter = ROOT / "lj-search/scripts/pdf_to_md.py"
        pdf = self.paper.with_suffix(".pdf")
        with pymupdf.open() as source:
            source.new_page().insert_text((45, 60), "Introduction")
            source.new_page().insert_text((45, 60), self.quote)
            source.save(pdf)
        self.cli(converter, "--pdf", "sources/paper.pdf", "--pdf", "missing.pdf",
                 "--ocr", "off", want=11, with_site=True)
        self.propose(page=2)
        self.cli(*self.extract, with_site=True)
        self.assertEqual(json.loads(self.cards.read_bytes())["match_basis"], "pdf_page")
        self.assertIn("[matched]", self.cli(*self.replay, with_site=True))
        pdf.write_bytes(pdf.read_bytes() + b"\n% another edition\n")
        self.cli(*self.replay, want=11, with_site=True)

    def test_replay_across_media_and_reject_mutated_locations(self):
        for key, marker, value, field in (
            ("page", "<!-- pdf-p0003 -->", 3, "page"),
            ("jats_section", "<!-- jats-sec:results -->", "results", "jats_section"),
            ("audio_timecode", "<!-- audio-t01:05:02 -->", "01:05:02", "audio_timecode"),
            ("section", "## Results", "Results", "section_heading"),
        ):
            with self.subTest(key=key):
                self.paper.write_text(f"{self.quote}\n{marker}\n{self.quote}\n", encoding="utf-8")
                self.propose(**{key: value})
                self.cli(*self.extract)
                row = json.loads(self.cards.read_bytes())
                self.assertEqual(row[field], value)
                self.assertIn("[matched]", self.cli(*self.replay))
                row[field] = "other"
                self.cards.write_text(json.dumps(row), encoding="utf-8")
                self.cli(*self.replay, want=11)
                self.cards.unlink()

    def test_reject_missing_ambiguous_and_changed_sources_and_preserve_prior_outputs(self):
        self.paper.write_text("<!-- jats-sec:results -->\n" + self.quote, encoding="utf-8")
        self.propose(jats_section="results")
        self.cli(*self.extract)
        original = self.cards.read_bytes()
        self.cli(EXTRACT, "--md", "missing.md", "--question", "sites", "--incremental",
                 "--out", "cards.jsonl", want=2)
        self.cli(EXTRACT, "--md", "sources/paper.md", "--question", "sites", "--incremental",
                 "--out", "cards.jsonl", want=49)
        self.cli(EXTRACT, "--md", "sources/paper.md", "--question", "sites",
                 "--out", "human.md", want=2)
        self.assertFalse((self.base / "human.md").exists())
        shadow = self.sources / "sources" / "paper.md"
        shadow.parent.mkdir()
        shadow.write_bytes(self.paper.read_bytes())
        self.cli(*self.replay, want=11)
        shadow.unlink()
        self.paper.write_text("New preamble.\n<!-- jats-sec:results -->\n" + self.quote, encoding="utf-8")
        self.cli(*self.replay, want=11)
        self.cli(*self.extract, want=49)
        self.assertEqual(self.cards.read_bytes(), original)
