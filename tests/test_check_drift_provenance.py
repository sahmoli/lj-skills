import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("lj_check_drift", SUITE / "lj-write/scripts/check_drift.py")
check_drift = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_drift)


class CheckDriftProvenanceTests(unittest.TestCase):
    def _seal(self, ledger: dict) -> dict:
        out = dict(ledger)
        out["ledger_sha256"] = check_drift._canonical_ledger_hash(out)
        return out

    def test_catches_stale_script_hash_in_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "analyze.py"
            script.write_text("print(54.8)\n", encoding="utf-8")
            old_sha = hashlib.sha256(script.read_bytes()).hexdigest()
            ledger_path = root / "results-ledger.json"
            ledger = self._seal({
                "stage": "analyze",
                "claim_ceiling": "observational_adjusted",
                "script_path": "analyze.py",
                "script_sha256": old_sha,
                "models": [{"n_analysis": 250, "estimates": [{"term": "rate", "numerator": 137, "denominator": 250, "estimate": 54.8}]}],
            })
            # Modify analysis script without regenerating ledger
            script.write_text("print(49.4)\n", encoding="utf-8")
            res = check_drift.compare_texts("Rate is 54.8%.", "Rate is 54.8%.", ledger=ledger, ledger_path=ledger_path)
            self.assertFalse(res["ok"])
            self.assertTrue(any("stale ledger" in e for e in res["ledger_integrity_error"]["added"]))

    def test_catches_numerator_denominator_ratio_mismatch(self):
        ledger = self._seal({
            "stage": "analyze",
            "claim_ceiling": "observational_adjusted",
            "models": [{"n_analysis": 250, "estimates": [{"term": "share", "numerator": 137, "denominator": 250, "estimate": 49.4}]}],
        })
        res = check_drift.compare_texts("Share is 49.4%.", "Share is 49.4%.", ledger=ledger)
        self.assertFalse(res["ok"])
        self.assertTrue(any("ratio mismatch" in e for e in res["ledger_integrity_error"]["added"]))

    def test_catches_concurrent_draft_version_conflict(self):
        res = check_drift.compare_texts(
            "Updated draft: 54.8% (n = 250).",
            "Updated draft: 54.8% (n = 250).",
            expect_before_sha256="0" * 64,
        )
        self.assertFalse(res["ok"])
        self.assertIn("draft_version_conflict", res)


if __name__ == "__main__":
    unittest.main()
