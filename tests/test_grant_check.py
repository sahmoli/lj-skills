import json
from datetime import date, datetime, timezone
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "lj-grant" / "scripts" / "grant_check.py"
TODAY = datetime.now(timezone.utc).date().isoformat()


class GrantCheckTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, value):
        path = self.root / name
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False)
        path.write_text(value, encoding="utf-8", newline="\n")
        return path

    def cli(self, command, *args, status="PASS", stdin=None):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), command, *map(str, args)],
                              input=None if stdin is None else stdin.encode("utf-8"),
                              capture_output=True, cwd=self.root, timeout=15)
        self.assertEqual(proc.stderr, b"", proc.stderr.decode("utf-8", errors="replace"))
        report = json.loads(proc.stdout)
        self.assertEqual(report["status"], status, report)
        self.assertEqual(report["command"], command)
        self.assertEqual(set(report), {"command", "status", "checks", "failures", "not_checked"})
        self.assertEqual(proc.returncode != 0, status == "FAIL")
        self.assertEqual(bool(report["failures"]), status == "FAIL")
        self.assertIn("visual PDF pagination and layout", report["not_checked"])
        self.assertIn("official solicitation currency and terms", report["not_checked"])
        return report

    def test_english_word_cap_from_unicode_path(self):
        path = self.write("申请文件.md", "An evidence-based reader’s guide")
        report = self.cli("count", "--file", path, "--mode", "en-words", "--max", 4)
        self.assertEqual(report["checks"][0]["count"], 4)

    def test_bilingual_word_boundary_and_supplementary_han(self):
        report = self.cli("count", "--file", "-", "--max", 9, stdin="AI生态field-test，𠀀カ한!")
        self.assertEqual(report["checks"][0]["count"], 7)

    def test_cjk_counts_letters_and_han_without_punctuation(self):
        report = self.cli("count", "--file", "-", "--mode", "cjk-chars", "--max", 3, stdin="CN. 调査、한")
        self.assertEqual(report["checks"][0]["count"], 3)

    def test_nsfc_plain_count(self):
        report = self.cli("count", "--file", "-", "--mode", "nsfc-plain", "--max", 5, stdin="\ufeff事实， A。\t\r\n")
        self.assertEqual(report["checks"][0]["count"], 5)

    def test_whitespace_and_crlf_count(self):
        report = self.cli("count", "--file", "-", "--mode", "chars-with-spaces", "--max", 4, stdin="甲 乙\r\n")
        self.assertEqual(report["checks"][0]["count"], 4)

    def test_brief_cap_cannot_be_bypassed_by_english_mode(self):
        report = self.cli("count", "--file", "-", "--mode", "en-words", "--brief-check", "--max", 1,
                          stdin="A" + "测" * 1500, status="FAIL")
        self.assertEqual(report["checks"][1]["count"], 1501)

    def test_exact_brief_cap_passes(self):
        self.cli("count", "--file", "-", "--brief-check", stdin="A" + "测" * 1499)

    def test_count_without_cap_is_unverified(self):
        report = self.cli("count", "--file", "-", stdin="one two", status="UNVERIFIED")
        self.assertIn("count limit (none supplied)", report["not_checked"])

    def test_cli_usage_error_is_json(self):
        self.cli("count", "--max", -1, status="FAIL")

    @staticmethod
    def budget_data():
        return {
            "items": [{"category": "field", "year": 1, "units": "3", "rate": "0.10", "subtotal": "0.30"},
                      {"category": "equipment", "year": 2, "units": 1, "rate": "5.01", "subtotal": "5.01",
                       "indirect_exempt": True}],
            "category_totals": {"field": "0.30", "equipment": "5.01"}, "year_totals": {"1": "0.30", "2": "5.01"},
            "direct_total": "5.31", "indirect": {"base": "0.30", "rate": "0.05", "amount": "0.02"},
            "total": "5.33", "ceiling": "5.33",
        }

    def test_budget_decimal_arithmetic_exemption_and_half_up_rounding(self):
        data = self.budget_data()
        data["items"][0]["rate"] = 0.1
        report = self.cli("budget", "--file", self.write("budget.json", data))
        self.assertEqual(report["checks"][0], {"items": 2, "direct": "5.31", "indirect": "0.02", "total": "5.33"})

    def test_valid_toml_budget(self):
        path = self.write("budget.toml", """direct_total = 0.3
total = 0.315
ceiling = 0.315
category_totals = {field = 0.3}
year_totals = {"1" = 0.3}
indirect = {base = 0.3, rate = 0.05, amount = 0.015, decimal_places = 3}
[[items]]
category = "field"
year = 1
units = 3
rate = 0.1
subtotal = 0.3
""")
        self.cli("budget", "--file", path)

    def test_budget_fails_item_arithmetic(self):
        data = self.budget_data()
        data["items"][0]["units"] = 4
        report = self.cli("budget", "--file", self.write("budget.json", data), status="FAIL")
        self.assertTrue(any("units × rate" in f for f in report["failures"]))

    def test_budget_totals_ceiling_and_indirect_base_each_checked(self):
        data = self.budget_data()
        data["category_totals"]["field"] = 0
        data["year_totals"]["2"] = "5.00"
        data["indirect"]["base"] = "5.31"
        data["indirect"]["amount"] = "0.01"
        data["ceiling"] = "5.32"
        report = self.cli("budget", "--file", self.write("budget.json", data), status="FAIL")
        for label in ("category_totals", "year_totals", "indirect.base", "indirect.amount", "award ceiling"):
            self.assertTrue(any(label in f for f in report["failures"]))

    def test_budget_rejects_bad_numeric_fields(self):
        for value in (None, "NaN", True, "1e100", [1], "1_000", -1):
            with self.subTest(value=value):
                data = self.budget_data()
                data["items"][0]["units"] = value
                self.cli("budget", "--file", self.write("budget.json", data), status="FAIL")

    def test_missing_numeric_field(self):
        data = self.budget_data()
        del data["indirect"]["rate"]
        self.cli("budget", "--file", self.write("budget.json", data), status="FAIL")

    def test_malformed_json_and_duplicate_keys(self):
        for source in ("{", '{"items": [], "items": []}', '{"items": [], "ignored": NaN}'):
            with self.subTest(source=source):
                self.cli("budget", "--file", self.write("budget.json", source), status="FAIL")

    def test_malformed_toml(self):
        self.cli("budget", "--file", self.write("budget.toml", "items = ["), status="FAIL")

    def test_draft_hygiene_reports_markers_and_redacts_coordinate(self):
        path = self.write("proposal.md", "补充TODO。\n[TBD-PI]\n[Draft only]\nlat: 21.04321, lon: -108.98765\n")
        report = self.cli("hygiene", path, status="FAIL")
        self.assertEqual(len(report["failures"]), 4)
        self.assertIn("coordinates", report["failures"][3])
        self.assertNotIn("21.04321", str(report))

    def test_draft_hygiene_simple_signed_pair_and_clean_file(self):
        path = self.write("proposal.md", "The satellite reported 1.340 km and 2.140 km.")
        self.cli("hygiene", "--file", path)
        path = self.write("proposal.md", "External appendix (40.123456, -120.456789).")
        self.cli("hygiene", "--file", path, status="FAIL")

    def test_bank_json_pending_and_superseded(self):
        self.write("ledger.json", {"records": [{"status": s, "as_of": TODAY} for s in ("pending", "superseded")]})
        report = self.cli("hygiene", "--bank", self.root, status="FAIL")
        for state in ("pending", "superseded"):
            self.assertTrue(any(state in failure for failure in report["failures"]))

    def test_bank_markdown_stale_date_and_fenced_template(self):
        self.write("entries.md", """~~~markdown
| status | as_of |
| --- | --- |
| pending | |
~~~
status | as_of | value
:--- | ---: | ---
`verified` | `2000-01-01` | A \\| B
""")
        report = self.cli("hygiene", "--bank", self.root, status="FAIL")
        self.assertEqual(report["checks"][0]["bank_records"], 1)
        self.assertTrue(report["failures"][0].endswith("stale as_of"))

    def test_bank_toml_native_date_and_empty_json(self):
        self.write("empty.json", {"records": []})
        self.write("entries.toml", f'[[records]]\nstatus = "verified"\nas_of = {TODAY}\n')
        self.write("README.md", "Document potential [TBD-PI] gaps, not actual records.")
        report = self.cli("hygiene", "--bank", self.root, "--max-age-days", 0)
        self.assertEqual(report["checks"][0], {"drafts": 0, "bank_ledgers": 2, "bank_records": 1})

    def test_bank_missing_invalid_and_future_dates(self):
        stamps = (None, "2024-02-30", "2999-01-01", date(2024, 1, 1).isoformat())
        self.write("dates.json", [{"status": "verified", "as_of": s} for s in stamps])
        report = self.cli("hygiene", "--bank", self.root, "--max-age-days", 0, status="FAIL")
        self.assertEqual(len(report["failures"]), 4)
        for problem in ("missing", "invalid", "future", "stale"):
            self.assertTrue(any(problem in failure for failure in report["failures"]))

    def test_bank_unsupported_file_does_not_pass(self):
        self.write("legacy.yaml", "records: []")
        report = self.cli("hygiene", "--bank", self.root, status="UNVERIFIED")
        self.assertIn("unsupported bank file: legacy.yaml", report["not_checked"])

    def make_bundle(self):
        self.write("letter.md", "sample_n: 18\n")
        self.write("plan.json", {"sample_n": 18})
        return self.write("manifest.json", {"files": ["letter.md", "plan.json"],
                                            "shared_numbers": {"sample_n": ["letter.md", "plan.json"]}})

    def test_bundle_shared_values_and_lock_tamper(self):
        manifest = self.make_bundle()
        lock = self.root / "approved.json"
        self.cli("bundle", "--manifest", manifest, "--write-lock", lock)
        self.cli("bundle", "--manifest", manifest, "--verify-lock", lock)
        self.write("letter.md", "sample_n: 18\nChanged framing.")
        report = self.cli("bundle", "--manifest", manifest, "--verify-lock", lock, status="FAIL")
        self.assertIn("SHA-256 lock differs", report["failures"][0])

    def test_manifest_changes_also_break_lock(self):
        manifest = self.make_bundle()
        self.cli("bundle", "--manifest", manifest, "--write-lock", "approved.json")
        with manifest.open("ab") as stream:
            stream.write(b"\n")
        self.cli("bundle", "--manifest", manifest, "--verify-lock", "approved.json", status="FAIL")

    def test_bundle_rejects_inconsistent_or_ambiguous_shared_number(self):
        manifest = self.make_bundle()
        for text in ("sample_n: 81", "sample_n: 18\nsample_n: 18", "Missing the shared number."):
            with self.subTest(text=text):
                self.write("letter.md", text)
                self.cli("bundle", "--manifest", manifest, "--write-lock", "approved.json", status="FAIL")
                self.assertFalse((self.root / "approved.json").exists())

    def test_toml_manifest_and_decimal_equality(self):
        self.write("letter.md", "amount = 18.00")
        self.write("plan.toml", "amount = 1.8e1")
        manifest = self.write("manifest.toml", 'files = ["letter.md", "plan.toml"]\n'
                              'shared_numbers = {amount = ["letter.md", "plan.toml"]}\n')
        self.cli("bundle", "--manifest", manifest)

    def test_bundle_presence_only_explicitly_skips_number_and_lock(self):
        self.write("attachment.md", "OK")
        report = self.cli("bundle", "--dir", self.root, "--files", "attachment.md")
        self.assertIn("cross-file numbers (none declared)", report["not_checked"])
        self.assertIn("SHA-256 lock (none requested)", report["not_checked"])

    def test_bundle_missing_and_outside_attachment(self):
        for name in ("missing.md", "../outside.md", "path/../file.md", "/absolute.md"):
            with self.subTest(name=name):
                self.cli("bundle", "--dir", self.root, "--files", name, status="FAIL")

    def test_bundle_does_not_overwrite_an_existing_lock(self):
        manifest = self.make_bundle()
        lock = self.write("approved.json", "original")
        self.cli("bundle", "--manifest", manifest, "--write-lock", lock, status="FAIL")
        self.assertEqual(lock.read_text(encoding="utf-8"), "original")


if __name__ == "__main__":
    unittest.main()
