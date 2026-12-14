"""Conservation tests at the handwritten-document and optional host boundaries."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for sub in ("_shared", "lj-synthesis/scripts", "lj-write/scripts", "lj-read/scripts"):
    sys.path.insert(0, str(ROOT / sub))

import batch_deep_read as batch
import check_drift
import compile_highlights
import preflight_work
import verify_synthesis as verify
import workbench

HEADER = "---\nprovenance: ai-draft\nprivacy: private\nupdated: 2026-01-03\n---\n\n"
TAIL = "\n\n## Evidence\nOriginal.\n\n## Changelog\n- Initial.\n"
LOCK = "## My Take\r\n初步判断。\n---\r\nMore.\r\n~~~md\n## Another heading\n~~~\r\n"


def run(main, args):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return main([str(arg) for arg in args])


class DocumentIntegrity(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.target = self.root / "dossier.md"
        self.draft = self.root / "review.md"
        self.before = (HEADER + LOCK + TAIL).encode("utf-8-sig")
        self.target.write_bytes(self.before)
        self.draft.write_text(HEADER + "## My Take\nImpostor." + TAIL.replace("Original", "Revised"),
                              encoding="utf-8")
        self.args = ["--target", self.target, "--write-from", self.draft]
        self.digest = ["--expected-sha256", hashlib.sha256(self.before).hexdigest()]

    def test_reviewed_update_keeps_exact_region_and_refuses_stale_or_forged_input(self):
        for flags, code in [([], 49), (["--expected-sha256", "0" * 64], 49), (self.digest, 43)]:
            self.assertEqual(run(verify.main, self.args + flags), code)
            self.assertEqual(self.target.read_bytes(), self.before)
        accepted = self.args + self.digest + ["--preserve-lock"]
        self.assertEqual(run(verify.main, accepted), 0)
        result = self.target.read_bytes()
        self.assertTrue(result.startswith(b"\xef\xbb\xbf"))
        self.assertIn(LOCK.encode(), result)
        self.assertIn(b"Revised.", result)
        self.assertNotIn(b"Impostor.", result)
        self.assertEqual(run(verify.main, accepted), 49)

    def test_ambiguous_author_or_upgraded_privacy_never_commits(self):
        base = self.draft.read_text(encoding="utf-8")
        for value in (base + "## 我的判断\nPretend.\n", base.replace("private", "published"),
                      base.replace("private", "public-candidate"), base.replace("ai-draft", "source"),
                      base.replace("private", "private\nprivacy: private")):
            self.draft.write_text(value, encoding="utf-8")
            self.assertEqual(run(verify.main, self.args + self.digest + ["--preserve-lock"]), 43)
            self.assertEqual(self.target.read_bytes(), self.before)
        self.target.write_text(HEADER + "## Evidence\nA human text." + TAIL, encoding="utf-8")
        args = ["--question", "test", "--out-dir", self.root / "batches", "--reduce-out", self.target,
                "--privacy", "published", "--allow-agent", "--expect-reduce-sha256",
                hashlib.sha256(self.target.read_bytes()).hexdigest()]
        with patch.object(batch, "run_agy_prompt") as remote:
            self.assertEqual(run(batch.main, args), 13)
            remote.assert_not_called()

    def test_reducer_does_not_assign_authorship_or_publish(self):
        forged = HEADER.replace("private", "published").replace("ai-draft", "signed")
        text = batch.ensure_dossier_contract(forged + "## My Take\nAgent wrote this." + TAIL,
                                             topic="topic", title='A"\nprivacy: published',
                                             privacy="private", source_count=3, updated="2026-01-05",
                                             map_model="x", reduce_model="y")
        self.assertEqual(verify.managed_privacy(text), "private")
        self.assertNotIn("Agent wrote", verify.author_section(text))

    def test_legacy_quote_check_preserves_units_sign_case_and_unique_position(self):
        src = self.root / "extract.md"
        exact = "Effect −2 m²"
        def check(phrase):
            doc = HEADER + LOCK + TAIL + f"<!-- quote-check: extract.md#p=1 | {phrase} -->"
            return verify.verify_content(doc, self.target, self.root, check_quotes=True)["ok"]
        src.write_text("<!-- pdf-p0001 -->\n" + exact, encoding="utf-8")
        self.assertTrue(check(exact))
        for phrase in ("Effect 2 m²", "Effect −2 m2", "effect −2 m²", "Effect -2 m²"):
            self.assertFalse(check(phrase))
        src.write_text("<!-- pdf-p0001 -->\n" + exact + "\n" + exact, encoding="utf-8")
        self.assertFalse(check(exact))
        src.write_text("<!-- pdf-p0001 -->\nEffect = −0.54 and n > 12. Total 9 m².", encoding="utf-8")
        self.assertTrue(check("Effect = −0.54 and n > 12."))
        for clipped in ("0.54", "54", "−0.5", "n < 12", "n 12", "2.", "9 m"):
            self.assertFalse(check(clipped), clipped)

    def test_rendering_and_companion_creation_do_not_reset_an_annotated_file(self):
        self.assertEqual(run(compile_highlights.main, ["--input", self.draft, "--out", self.target,
                                                       "--workbench", "plain"]), 49)
        self.assertEqual(run(preflight_work.main, ["--md", self.draft, "--emit-companion", self.target]), 49)
        self.assertEqual(self.target.read_bytes(), self.before)

    def test_style_advice_cannot_downgrade_a_swapped_estimate(self):
        self.target.write_text("North 0.23 kg. South 0.72 kg.")
        self.draft.write_text("North 0.72 kg. South 0.23 kg.")
        self.assertEqual(run(check_drift.main, ["--before", self.target, "--after", self.draft, "--advisory"]), 1)
        self.assertEqual(run(check_drift.main, ["--standalone", self.draft]), 0)

    def test_layout_is_host_independent_and_adapter_detects_intervening_update(self):
        for name in ("deep-read", "deep-read-wide", "synthesis"):
            response = subprocess.check_output([sys.executable, "-I", "-S", "-B", ROOT / "_lj/lj.py",
                                                "layout", name], cwd=self.root)
            info = json.loads(response)
            self.assertEqual(info["schema"], "lj-layout/v1")
            self.assertEqual(sum(row["width_percent"] for row in info["regions"]), 100)
            self.assertEqual(info["focus"], info["regions"][-1]["role"])
        config = self.root / ".obsidian/workspaces.json"
        config.parent.mkdir()
        config.write_text('{"workspaces": {}}')
        save = workbench.write_revision

        def race(path, text, expected):
            config.write_bytes(b'{"active":"someone-else"}')
            return save(path, text, expected)

        with patch.object(workbench, "write_revision", side_effect=race), self.assertRaisesRegex(RuntimeError, "409"):
            workbench.upsert_obsidian_workspace(self.root, "notes", "paper.md", [])
        self.assertEqual(json.loads(config.read_bytes())["active"], "someone-else")
        with self.assertRaises(ValueError):
            workbench.upsert_obsidian_workspace(self.root, "notes", "../outside.md", [])


if __name__ == "__main__":
    unittest.main()
