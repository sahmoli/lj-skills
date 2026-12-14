import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "lj-review/scripts/venues.py"
ALIAS = ROOT / "lj-journal/scripts/venues.py"


class VenueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.catalog = Path(tmp.name) / "venues.json"
        self.data = {
            "schema": "lj-venues/v1", "checked_at": "2026-12-13",
            "source": {"health": "partial", "url": "https://example.org/catalog"},
            "items": [{"id": "nature", "name_en": "Nature", "rules_verified": "2026-11-20",
                       "jif_year": "2025", "article_types_list": [{"name": "Letter"}]},
                      {"id": "not-in-cards", "name_en": "Outside the cards"}],
            "meta": {"open_cfps": [
                {"topic_zh": "生态学", "journal_id": "nature", "due": "2026-12-14",
                 "url": "https://example.org/today", "urgent": False},
                {"topic_en": "Late", "journal_id": "nature", "due": "2026-12-13",
                 "url": "https://example.org/closed"},
                {"topic_en": "Nature Collection", "scope": "collection", "due": "2027-01-01",
                 "url": "https://example.org/all"},
                {"topic_en": "Check", "due": None, "url": "https://example.org/check"},
            ]},
        }

    def cli(self, *args, alias=False, offline=False, error=False):
        raw = json.dumps(self.data, ensure_ascii=False).encode()
        self.catalog.write_bytes(raw)
        env = os.environ.copy()
        env.pop("LJ_JOURNAL_CATALOG", None)
        if not offline:
            env["LJ_JOURNAL_CATALOG"] = str(self.catalog)
        run = subprocess.run([sys.executable, "-I", "-S", "-B", str(ALIAS if alias else CLI),
                              "--as-of", "2026-12-14", *args], cwd=self.catalog.parent, env=env,
                             capture_output=True, timeout=20)
        self.assertEqual(run.returncode, 2 if error else 0, run.stderr)
        self.assertEqual(raw, self.catalog.read_bytes())
        if error:
            self.assertFalse(run.stdout)
            self.assertNotIn(b"Traceback", run.stderr)
            return
        out = json.loads(run.stdout)
        if not offline:
            self.assertEqual(out["catalog"]["sha256"], hashlib.sha256(raw).hexdigest())
        return out

    def test_alias_and_independent_dates(self):
        result = self.cli("--journal", "nature", alias=True)
        self.assertEqual(result, self.cli("--journal", "nature"))
        row, = result["journals"]
        self.assertEqual(row["card"], "journals/nature.yaml")
        self.assertEqual((row["jif_year"], row["rules_verified"]), ("2025", "2026-11-20"))
        self.assertEqual(result["catalog"]["age_days"], 1)
        self.assertEqual(result["catalog"]["source"]["health"], "partial")
        self.assertEqual([c["status"] for c in result["calls"]], ["due_today"])

    def test_separate_scopes_and_expiry(self):
        calls = self.cli("--calls")["calls"]
        self.assertEqual([c["scope"] for c in calls], ["journal", "collection", "unlinked"])
        self.assertEqual([c["days"] for c in calls], [0, 18, None])
        self.assertEqual(self.cli("--calls", "--query", "生态")["call_count"], 1)
        self.assertEqual(self.cli("--calls", "--include-closed", "--limit", "1")["call_count"], 4)

    def test_cards_and_missing_feeds(self):
        row, = self.cli("--journal", "not-in-cards")["journals"]
        self.assertIsNone(row["card"])
        self.assertFalse(self.cli("--calls", offline=True)["catalog"]["calls_available"])
        self.assertTrue(self.cli("--journal", "nature", offline=True)["journals"][0]["card"])
        del self.data["meta"]
        self.assertFalse(self.cli("--calls")["catalog"]["calls_available"])
        self.cli("--journal", "../nature", error=True)

    def test_rejects_misleading_input(self):
        calls = self.data["meta"]["open_cfps"]
        for key, wrong in [("url", "javascript:alert(1)"), ("url", "https://secret@example.org/"),
                           ("due", "2026-02-29"), ("journal_id", "unknown"), ("scope", "collection")]:
            with self.subTest(key=key, wrong=wrong):
                saved = calls[0]
                calls[0] = {**saved, key: wrong}
                self.cli("--calls", error=True)
                calls[0] = saved
        calls.append(calls[0])
        self.cli("--calls", error=True)
        calls.pop()
        self.cli("--as-of", "2026-12-10", error=True)
        self.data["items"].append(self.data["items"][0])
        self.cli("--calls", error=True)
