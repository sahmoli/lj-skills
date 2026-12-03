from contextlib import closing
import concurrent.futures
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_shared"))
from local_cache import SampleCache, metadata_get
from transport import retry_after, transport


class TransportContracts(unittest.TestCase):
    def test_retry_after_date_and_concurrent_cooldown(self):
        now = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(retry_after("Thu, 01 Jan 2026 00:02:00 GMT", now), 120)
        calls = []
        def attempt(req, timeout):
            calls.append(time.monotonic())
            return (429, None, .12) if len(calls) == 1 else (200, b"ok", 0)
        with patch.object(transport(), "attempt", side_effect=attempt):
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                result = list(pool.map(lambda _: transport().get("https://fixture.invalid/rate",
                                  retries=0, interval=.03), range(2)))
        self.assertEqual(sorted(item[0] for item in result), [200, 429])
        self.assertGreaterEqual(calls[1]-calls[0], .115)

    def test_half_open_recovers(self):
        t = transport()
        with patch.object(t, "attempt", side_effect=[(503, None, .001)]*3 + [(200, b"ok", 0)]) as attempt:
            for _ in range(4):
                t.get("https://outage.invalid/", retries=0, interval=0)
            self.assertEqual(attempt.call_count, 3)
            t.hosts["outage.invalid"]["until"] = 0
            self.assertEqual(t.get("https://outage.invalid/", retries=0, interval=0)[0], 200)

    def test_cache_deletion_and_no_credentials_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp, patch("local_cache.cache_home", return_value=Path(tmp)):
            from unittest.mock import Mock
            read = Mock(return_value=(200, b'{"results":[]}', None))
            def get(url, headers=None):
                return metadata_get("fixture", url, headers or {}, read)
            self.assertEqual(get("https://example.org/a"), get("https://example.org/a"))
            self.assertEqual(read.call_count, 1)
            next(Path(tmp).glob("*.sqlite")).unlink()
            self.assertEqual(get("https://example.org/a")[0], 200)
            self.assertEqual(read.call_count, 2)
            read.return_value = (200, b'{"url":"https://example.org/?token=secret-fixture"}', None)
            get("https://example.org/b")
            get("https://example.org/c", {"Authorization": "Bearer secret-fixture"})
            for p in Path(tmp).iterdir():
                self.assertNotIn(b"secret-fixture", p.read_bytes())

    def test_simultaneous_writers(self):
        with tempfile.TemporaryDirectory() as base:
            code = ("import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);"
                    "import local_cache as c;c.cache_home=lambda:Path(sys.argv[2]);"
                    "db=c.SampleCache();db.__enter__();"
                    "assert db.term_counts(sys.argv[3].encode(), ['foo']) == [2];db.__exit__()")
            processes = [subprocess.Popen([sys.executable, "-B", "-c", code, str(ROOT/"_shared"), base, value]) for value in ("foo foo a", "foo foo b")]
            self.assertEqual([p.wait(timeout=10) for p in processes], [0, 0])
            import sqlite3
            with closing(sqlite3.connect(Path(base)/"corpus-v1.sqlite")) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM samples").fetchone()[0], 2)
