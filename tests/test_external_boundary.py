"""Offline negative controls for every optional external entry point."""
import contextlib
import hashlib
import io
import json
import platform
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "_shared"), str(ROOT / "lj-search/scripts"),
               str(ROOT / "lj-fetch/scripts"), str(ROOT / "lj-capture/scripts"), str(ROOT / "lj-panel/scripts")]
import discover_sources
import book_leads
import fetch_audio
import fetch_oa
import fetch_web
import lineage_focus
import multi_frame
import panel
import resolve_citation
import run_local_seeds
import semantic_screen
from _lj.policy import Denied, public_json

GRANT = ["--online", "--privacy", "published"]


class Boundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Windows may spawn `ver` once to cache its OS version while a local dependency loads.
        platform.uname()

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.src = self.root / "source.json"
        self.out = self.root / "out.json"
        self.leaks = [stack.enter_context(patch(target, side_effect=AssertionError(target)))
                      for target in ("socket.getaddrinfo", "socket.socket.connect", "subprocess.Popen",
                                     "urllib.request.urlopen", "webbrowser.open")]

    def call(self, module, *args, code=13):
        log = io.StringIO()
        with self.subTest(module=module.__name__), contextlib.redirect_stderr(log), contextlib.redirect_stdout(log):
            self.assertEqual(module.main(list(map(str, args))), code, log.getvalue())
            self.assertNotIn("SECRET", log.getvalue())
            for fn in self.leaks:
                fn.assert_not_called()

    def test_no_scope_or_nonpublic_scope_never_starts_fetch_or_agent(self):
        routes = [
            (discover_sources, "--query", "SECRET"),
            (fetch_oa, "--doi", "10.9999/SECRET", "--dry-run", "--out-dir", self.root),
            (fetch_oa, "--leads", self.src, "--wayback", "verified-oa", "--out-dir", self.root),
            (book_leads, "--title", "SECRET"),
            (fetch_web, "--url", "https://example.invalid/SECRET", "--out-dir", self.root),
            (fetch_audio, "--url", "https://example.invalid/SECRET", "--resolve-only"),
            (lineage_focus, "--doi", "10.9999/SECRET"),
            (multi_frame, "--topic", "SECRET", "--lineages", "codex", "--out", self.out),
            (semantic_screen, "--ledger", self.src),
            (run_local_seeds, "--topic", "SECRET", "--out-dir", self.root),
        ]
        for module, *args in routes:
            for grant in ([], ["--privacy", "published"], ["--online", "--privacy", "private"],
                          ["--online", "--privacy", "lab-internal"]):
                self.call(module, *args, *grant)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_restricted_leads_are_denied_before_candidate_processing(self):
        self.src.write_text(json.dumps({"schema_version": "lj-retrieval-leads/v1", "privacy": "private", "leads": [
            {"doi": "10.9999/example", "url": "https://example.org/SECRET.pdf"},
        ]}))
        self.call(fetch_oa, "--leads", self.src, "--out-dir", self.out, *GRANT)
        self.assertFalse(self.out.exists())

    def test_no_model_grant(self):
        self.call(discover_sources, "--query", "SECRET", "--sources", "openalex,deepseek", *GRANT)
        self.call(semantic_screen, "--ledger", self.src, *GRANT)
        self.call(fetch_oa, "--doi", "10.9999/example", "--hunter", "deepseek", *GRANT)
        self.call(fetch_web, "--url", "https://example.invalid", "--backend", "auto", *GRANT)

    def test_entire_payload_checked_before_first_call(self):
        for spec in ({"privacy": "private"}, {"local-only": True}, {"confidential": "false\nother: no"},
                     {"provenance": {"permitted_processor": "local_or_private_session_only"}},
                     {"confidential": []}, {"allow_external": False}):
            rows = [{"doi": "10.9999/public"}, {"title": "SECRET", **spec}]
            self.src.write_text(json.dumps({"papers": rows, "privacy": "published"}))
            self.call(fetch_oa, "--manifest", self.src, *GRANT)
            self.call(fetch_web, "--manifest", self.src, *GRANT)
            self.call(discover_sources, "--query", "A", "--query-plan", self.src, *GRANT)
            self.call(semantic_screen, "--ledger", self.src, "--allow-agent", *GRANT)
            self.src.write_text(json.dumps(rows))
            self.call(resolve_citation, self.src, "--out", self.out, "--online")
        with self.assertRaises(Denied):
            public_json('{"privacy":"private","privacy":"published"}')
        self.assertFalse(self.out.exists())

    def test_restricted_markdown_not_reclassified_by_its_consumer(self):
        for header in ("privacy: private", "privacy: 'published#fake'", "local_only: true",
                       "privacy: lab-internal\nprivacy: public-candidate", '"privacy": private'):
            self.src.write_text(f"---\n{header}\n---\n- [ ] SECRET 10.9999/example\n")
            self.call(fetch_oa, "--wanted-note", self.src, *GRANT)
            self.call(discover_sources, "--query", "A", "--seed-report", self.src, *GRANT)
            self.call(resolve_citation, "--from-text", self.src, "--out", self.out, "--online")

    def test_primary_frame_is_local_and_stays_local(self):
        self.src.write_text(json.dumps({"queries": [{"phrases": ["forest"], "lang": "en", "bucket": "A"}]}))
        self.call(multi_frame, "--topic", "tree", "--primary-frame", self.src,
                  "--lineages", "primary", "--out", self.out, code=0)
        self.assertEqual(json.loads(self.out.read_bytes())["privacy"], "private")
        self.call(discover_sources, "--query-plan", self.out, *GRANT)

    def test_offline_video_complete_local_model_coverage_and_no_overwrite(self):
        video = self.root / "video.mp4"
        video.write_bytes(b"fixture")
        model = self.root / "model"
        model.mkdir()
        args = ["--offline", "--audio-file", video, "--out-dir", self.root, "--model", model, "--slug", "note"]
        for name in ("model.bin", "config.json"):
            (model / name).touch()
        segments = [SimpleNamespace(start=start, end=end, text="Example lecture audio")
                    for start, end in [(0, 5), (3, 7)]]
        driver = Mock()
        driver.BatchedInferencePipeline.return_value.transcribe.return_value = segments, SimpleNamespace(duration=10)
        driver.WhisperModel.side_effect = [RuntimeError("no GPU"), object()]
        with patch.dict(sys.modules, faster_whisper=driver):
            self.call(fetch_audio, *args, code=12)
            driver.WhisperModel.assert_not_called()
            (model / "tokenizer.json").touch()
            self.call(fetch_audio, *args, code=0)
            self.assertEqual(driver.WhisperModel.call_count, 2)
            for invocation in driver.WhisperModel.call_args_list:
                self.assertIs(invocation.kwargs["local_files_only"], True)
            note = self.root / "note.md"
            self.assertIn("speech_coverage: 0.7", note.read_text("utf-8"))
            self.assertIn(hashlib.sha256(video.read_bytes()).hexdigest(), note.read_text("utf-8"))
            note.write_bytes(b"handwritten")
            self.call(fetch_audio, *args, code=49)
            self.assertEqual(note.read_bytes(), b"handwritten")

    def test_captions_do_not_claim_media_duration_or_full_speech_coverage(self):
        caps = [{"start": 5.0, "end": 6.0, "text": "One caption."}]
        with patch.object(fetch_audio, "try_fetch_youtube_captions", return_value=caps):
            self.call(fetch_audio, "--url", "https://www.youtube.com/watch?v=abcdefghijk", *GRANT,
                      "--out-dir", self.root, "--slug", "subtitles", code=0)
        output = (self.root / "subtitles.md").read_text("utf-8")
        self.assertIn("speech_coverage: null", output)
        self.assertIn("duration_sec: null", output)
        self.assertNotIn("asr_unproofread", output)
        record = json.loads((self.root / "_provenance.jsonl").read_bytes())
        self.assertIsNone(record["speech_coverage"])
        self.assertIsNone(record["duration_sec"])

    def test_media_is_staged_and_bound_to_the_local_worker_result(self):
        model = self.root / "model"
        model.mkdir()
        for name in ("model.bin", "config.json", "tokenizer.json"):
            (model / name).touch()
        url = "https://example.invalid/episode.mp3"
        args = ["--url", url, "--show", "Episode", "--model", model, "--out-dir", self.root, *GRANT]

        def response(data):
            stream = io.BytesIO(data)
            stream.headers = {"Content-Length": "5"}
            stream.status = 200
            return stream

        duration = 8
        data = b"audio"
        target = self.root / "_audio/episode.mp3"
        result = {"segments": [{"start": 0, "end": 4, "text": "A lecture."}],
                  "audio_sha256": hashlib.sha256(data).hexdigest(), "speech_coverage": 0.5,
                  "duration_sec": duration, "elapsed_sec": 1, "dropped_hallucinations": 0,
                  "asr_engine": "test"}
        child = SimpleNamespace(returncode=0, stdout=json.dumps(result).encode("utf-8"))
        with (patch.object(fetch_audio, "_open_media", side_effect=[response(b"bad"), response(data), response(b"other")]),
              patch.dict(sys.modules, faster_whisper=None),
              patch.object(fetch_audio, "discover_asr_python", return_value="fixture-python"),
              patch.object(fetch_audio.subprocess, "run", return_value=child) as worker):
            with self.assertRaises(ValueError):
                fetch_audio.download_audio(url, target)
            self.assertFalse(target.exists())
            self.call(fetch_audio, *args, code=0)
            command = worker.call_args.args[0]
            self.assertIn("--offline", command)
            self.assertNotIn("--show", command)
            self.assertNotIn(url, command)
            record = json.loads((self.root / "_provenance.jsonl").read_bytes())
            self.assertEqual(record["source_url"], url)
            self.assertEqual(record["show"], "Episode")
            with self.assertRaisesRegex(RuntimeError, "CAS 409"):
                fetch_audio.download_audio(url, target)
            self.assertEqual(target.read_bytes(), data)

    def test_blind_briefs_and_duplicate_review_receipts(self):
        spec = dict(question="Which measurement distinguishes the two?", roles={"a": "rival", "b": "test"},
                    privacy="published", baseline_sha256="a"*64, evidence_sha256="b"*64)
        for extra in ({"privacy": "lab-internal"}, {"referee": True}, {"local_only": True}):
            with self.assertRaises(PermissionError):
                panel.prepare({**spec, **extra})
        briefs = panel.prepare(spec)
        self.assertNotIn("baseline_sha256", briefs[0])
        rows = [dict(slot=b["slot"], panel=b["panel"], evidence_sha256=b["evidence_sha256"],
                     lineage=b["slot"], review_sha256="c"*64) for b in briefs]
        self.assertEqual(panel.collect(spec, rows)["status"], "partial")
        rows[1]["review_sha256"] = "d"*64
        self.assertEqual(panel.collect(spec, rows)["status"], "need_human")
        with self.assertRaises(RuntimeError):
            panel.collect({**spec, "baseline_sha256": "e"*64}, rows)
