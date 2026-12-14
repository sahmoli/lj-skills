import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for folder in ("_shared", "lj-search/scripts", "lj-synthesis/scripts"):
    sys.path.insert(0, str(ROOT / folder))
import fetch_oa as fetch
import batch_deep_read as batch
import verify_synthesis as verify
from file_cas import atomic_write, render_revision, sha256_file
from note_hygiene import run_anchor_check, run_ledger_lint


class Correctness(unittest.TestCase):
    def test_probe_failures_remain_retryable_across_cli_runs(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(fetch, "http_get_json", return_value=(503, None, "busy")):
            root = Path(temp)
            for attempt in range(2):
                fetch.main(["--online", "--privacy", "published", "--doi", "10.1000/test", "--out-dir", temp, "--max-retries", "1"])
            summary = json.loads(next(root.rglob("acquisition-report.json")).read_bytes())
            self.assertEqual(len(summary["retry_pending"]), 1)
            self.assertFalse(summary["wanted"])

    def test_invalid_response_shape_and_twin_version(self):
        fetch._probe_state.observations = []
        with patch.object(fetch, "http_get_json", return_value=(200, {"results": "busy"}, None)):
            fetch.probe_json("https://api.openaire.eu/graph/v3/research-products")
        self.assertEqual(fetch._probe_state.observations[0][1], "invalid_response")
        twin = dict(url="https://example.org/p.pdf", source_api="twin", priority=50,
                    version="acceptedVersion", license="", oa_status="green", twin_doi="10.1000/test")
        with patch.object(fetch, "discover_title_twin_candidates", return_value=[twin]), patch.object(fetch, "probe_fatcat_doab_ia", return_value=[]):
            _, candidates = fetch.discover_oa_candidates(title="a test work")
        self.assertTrue(candidates[0]["from_twin_search"])
        self.assertEqual(candidates[0]["twin_doi"], twin["twin_doi"])

    def test_failed_batch_never_reuses_preceding_note(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            md = root / "source.md"
            md.write_text("A version", encoding="utf8")
            args = ["--allow-agent", "--privacy", "published", "--map-model", "fixture", "--md", str(md), "--out-dir", str(root / "out"), "--question", "which?"]
            response = dict(ok=True, status="ok", text="a map", error="", elapsed_sec=0)
            with patch.object(batch, "run_agy_prompt", return_value=response):
                self.assertEqual(batch.main(args), 0)
            index = root / "out/batch-index.json"
            receipt = json.loads(index.read_bytes())["batches"]["batch-01"]
            md.write_text("B version", encoding="utf8")
            with patch.object(batch, "run_agy_prompt", return_value={**response, "text": " "}):
                self.assertEqual(batch.main(args), 1)
                self.assertEqual(batch.main(args), 1)
            self.assertEqual(receipt, json.loads(index.read_bytes())["batches"]["batch-01"])
            self.assertEqual(receipt["note_sha256"], sha256_file(Path(receipt["note_path"])))

    def test_cas_preserves_original_mixed_endings_and_bom(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "n.md"
            original = b"\xef\xbb\xbfA\r\nB\nC\r\n"
            path.write_bytes(original)
            digest = sha256_file(path)
            updated = render_revision(original, "A\nB\nC\nD\n")
            self.assertTrue(updated.startswith(original))
            path.write_bytes(b"concurrent edit")
            with self.assertRaisesRegex(RuntimeError, "409"):
                atomic_write(path, updated, digest)
            self.assertEqual(path.read_bytes(), b"concurrent edit")

    def test_missing_anchor_empty_ledger_and_wrong_quote_page(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.md"
            source.write_text("paper.pdf p. 0\n", encoding="utf8")
            self.assertFalse(run_anchor_check(source)["ok"])
            source.write_text("| date | observer | unit | site | denominator | effort |\n|---|---|---|---|---|---|\n", encoding="utf8")
            self.assertFalse(run_ledger_lint(source)["ok"])
            source.write_text("<!-- pdf-p0001 -->\ntrue words", encoding="utf8")
            for clause in ("source.md#p=2 | true words", "source.md#p=1 | ", "source.md | true words"):
                result = verify.verify_content(f"<!-- quote-check: {clause} -->", root/"d.md", root, check_quotes=True)
                self.assertTrue(any("quote-check" in e.lower() or "unverified_page" in e for e in result["errors"]))
