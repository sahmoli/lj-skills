"""Offline deterministic regression tests for Bilibili (`fetch_audio.py`) and WeChat (`fetch_web.py`)."""
from __future__ import annotations

from email.message import Message
import gzip
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for _rel in ("", "_shared", "lj-capture/scripts"):
    _p = str(ROOT / _rel) if _rel else str(ROOT)
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fetch_audio  # noqa: E402
import fetch_web  # noqa: E402


def _public_dns_addrinfo(host, port, *args, **kwargs):
    return [(2, 1, 6, "", ("93.184.216.34", port or 443))]


class BilibiliFetchAudioTests(unittest.TestCase):
    def test_extract_bilibili_bvid_and_reject_spoofed_or_unsafe_urls(self):
        self.assertEqual(
            fetch_audio.extract_bilibili_bvid("https://www.bilibili.com/video/BV1xx411c7mD?spm_id_from=333&p=2"),
            "BV1xx411c7mD",
        )
        self.assertEqual(
            fetch_audio.extract_bilibili_bvid("https://m.bilibili.com/video/BV1ab411c7XY/"),
            "BV1ab411c7XY",
        )
        for bad in (
            "https://bilibili.com.evil.example/video/BV1xx411c7mD",
            "https://user:pass@www.bilibili.com/video/BV1xx411c7mD",
            "https://www.bilibili.com:8443/video/BV1xx411c7mD",
            "file:///video/BV1xx411c7mD",
            "https://www.bilibili.com/video/--inject-flag",
            "https://www.bilibili.com/video/BV1",
            "https://www.bilibili.com/video/BV1000000000",  # '0' is invalid in Base58
        ):
            self.assertIsNone(fetch_audio.extract_bilibili_bvid(bad), bad)

    def test_malformed_bilibili_or_b23_or_bad_part_never_fall_through_to_rss(self):
        with mock.patch.object(fetch_audio, "fetch_url_bytes", side_effect=AssertionError("must not fall through to RSS")):
            for bad in (
                "https://www.bilibili.com/not-a-video/123",
                "https://www.bilibili.com:8443/video/BV1xx411c7mD",
                "https://b23.tv/",
                "https://user:pass@b23.tv/abc",
                "https://b23.tv/abc?token=leak123",
                "https://www.bilibili.com/video/BV1xx411c7mD?p=abc",
                "https://www.bilibili.com/video/BV1xx411c7mD?p=1&p=2",
                "https://www.bilibili.com/video/BV1xx411c7mD?p=0",
            ):
                with self.subTest(url=bad):
                    with self.assertRaises(ValueError):
                        fetch_audio.resolve_media_source(url=bad)

    def test_b23_redirect_expansion_accepts_public_https_bilibili(self):
        with mock.patch.object(fetch_audio.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
             mock.patch.object(fetch_audio.urllib.request, "getproxies", return_value={}), \
             mock.patch.object(
                 fetch_audio,
                 "_probe_redirect_once",
                 return_value=(302, "https://www.bilibili.com/video/BV1xx411c7mD?share_source=copy_web&p=3"),
             ):
            resolved = fetch_audio.resolve_media_source(url="https://b23.tv/abc1234")
        self.assertEqual(resolved["kind"], "bilibili")
        self.assertEqual(resolved["video_id"], "BV1xx411c7mD")
        self.assertEqual(resolved["part"], 3)
        self.assertEqual(resolved["page_url"], "https://www.bilibili.com/video/BV1xx411c7mD?p=3")
        self.assertEqual(resolved["title"], "BV1xx411c7mD-p3")

    def test_b23_redirect_rejects_ssrf_https_downgrade_proxy_and_non_bilibili(self):
        malicious_targets = [
            "http://127.0.0.1/video/BV1xx411c7mD",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::ffff:127.0.0.1]/video/BV1xx411c7mD",
            "https://evil.example/video/BV1xx411c7mD",
            "https://bilibili.com.evil.example/video/BV1xx411c7mD",
            "http://www.bilibili.com/video/BV1xx411c7mD",
            "http://b23.tv/downgraded-hop",
            "https://www.bilibili.com:8443/video/BV1xx411c7mD",
            "https://user:secret@www.bilibili.com/video/BV1xx411c7mD",
        ]
        for target in malicious_targets:
            with self.subTest(target=target), \
                 mock.patch.object(fetch_audio.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
                 mock.patch.object(fetch_audio.urllib.request, "getproxies", return_value={}), \
                 mock.patch.object(fetch_audio, "_probe_redirect_once", return_value=(302, target)):
                with self.assertRaises(ValueError):
                    fetch_audio.expand_b23_url("https://b23.tv/malicious")

        # Ambient proxy must fail closed rather than dropping IP pinning
        with mock.patch.object(fetch_audio.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
             mock.patch.object(fetch_audio.urllib.request, "getproxies", return_value={"https": "http://127.0.0.1:7890"}), \
             mock.patch.object(fetch_audio.urllib.request, "proxy_bypass", return_value=False):
            with self.assertRaises(ValueError):
                fetch_audio.expand_b23_url("https://b23.tv/proxied")

        # Private / CGNAT / RFC2544 DNS resolution on destination host must be rejected
        for private_ip in ("10.0.0.9", "100.64.1.5", "198.18.0.5", "::ffff:127.0.0.1"):
            def fake_dns(host, port, *args, ip=private_ip, **kwargs):
                if host == "b23.tv":
                    return [(2, 1, 6, "", ("93.184.216.34", port or 443))]
                return [(2, 1, 6, "", (ip, port or 443))]

            with self.subTest(ip=private_ip), \
                 mock.patch.object(fetch_audio.socket, "getaddrinfo", side_effect=fake_dns), \
                 mock.patch.object(fetch_audio.urllib.request, "getproxies", return_value={}), \
                 mock.patch.object(
                     fetch_audio,
                     "_probe_redirect_once",
                     return_value=(302, "https://www.bilibili.com/video/BV1xx411c7mD"),
                 ):
                with self.assertRaises(ValueError):
                    fetch_audio.expand_b23_url("https://b23.tv/private-dns")

    def test_executable_discovery_rejects_batch_wrappers_and_relative_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            cmd_wrapper = td / "bili.cmd"
            cmd_wrapper.write_text("@echo off\n", encoding="utf-8")
            bat_wrapper = td / "bili.bat"
            bat_wrapper.write_text("@echo off\n", encoding="utf-8")
            native_bin = td / "bili.exe"
            native_bin.write_bytes(b"MZ")

            with mock.patch.dict(os.environ, {"LJ_BILI_BIN": str(cmd_wrapper)}, clear=False):
                self.assertIsNone(fetch_audio.discover_bili_bin())
            with mock.patch.dict(os.environ, {"LJ_BILI_BIN": str(bat_wrapper)}, clear=False):
                self.assertIsNone(fetch_audio.discover_bili_bin())
            with mock.patch.dict(os.environ, {"LJ_BILI_BIN": "relative/bili.exe"}, clear=False):
                self.assertIsNone(fetch_audio.discover_bili_bin())
            with mock.patch.dict(os.environ, {"LJ_BILI_BIN": str(native_bin)}, clear=False):
                self.assertEqual(fetch_audio.discover_bili_bin(), str(native_bin.resolve()))

    def test_bili_default_mode_isolates_credential_store_and_strips_secrets(self):
        captured_envs: list[dict[str, str]] = []

        def fake_run(cmd, *, timeout, env, max_output_bytes=fetch_audio._MAX_CLI_OUTPUT_BYTES, **kwargs):
            captured_envs.append(dict(env))
            return {"returncode": 0, "stdout": b'{"ok":true,"data":{"video":{"bvid":"BV1xx411c7mD"},"subtitle":{"items":[]}}}', "stderr": b"", "status": "ok"}

        with tempfile.TemporaryDirectory() as fake_home:
            cred_file = Path(fake_home) / ".bilibili-cli" / "credential.json"
            cred_file.parent.mkdir(parents=True)
            cred_file.write_text('{"SESSDATA": "top-secret-session"}', encoding="utf-8")
            with mock.patch.dict(
                os.environ,
                {
                    "HOME": fake_home,
                    "USERPROFILE": fake_home,
                    "DEEPSEEK_API_KEY": "sk-secret-key",
                    "HTTPS_PROXY": "http://127.0.0.1:8888",
                },
                clear=False,
            ), \
                 mock.patch.object(fetch_audio, "discover_bili_bin", return_value="/usr/bin/bili"), \
                 mock.patch.object(fetch_audio, "_run_bounded_subprocess", side_effect=fake_run):
                fetch_audio.try_fetch_bilibili_cli_subtitles("BV1xx411c7mD", allow_auth=False)
                fetch_audio.try_fetch_bilibili_cli_subtitles("BV1xx411c7mD", allow_auth=True)

        self.assertEqual(len(captured_envs), 2)
        iso_env, auth_env = captured_envs
        self.assertNotEqual(iso_env["HOME"], fake_home)
        self.assertNotEqual(iso_env["USERPROFILE"], fake_home)
        self.assertFalse((Path(iso_env["HOME"]) / ".bilibili-cli" / "credential.json").exists())
        self.assertNotIn("DEEPSEEK_API_KEY", iso_env)
        self.assertNotIn("HTTPS_PROXY", iso_env)
        self.assertEqual(auth_env["HOME"], fake_home)
        self.assertNotIn("DEEPSEEK_API_KEY", auth_env)
        self.assertNotIn("HTTPS_PROXY", auth_env)

    def test_bounded_subprocess_enforces_pipe_and_live_disk_quotas(self):
        env = fetch_audio._minimal_child_env(preserve_home=False)
        res = fetch_audio._run_bounded_subprocess(
            [sys.executable, "-c", "print('A' * 65536)"],
            timeout=10,
            env=env,
            max_output_bytes=1024,
        )
        self.assertEqual(res["status"], "output_limit")
        self.assertEqual(res["stdout"], b"")

        # Live + post-exit disk quota kills/rejects child writing oversized file even if fast-exiting
        with tempfile.TemporaryDirectory() as tmp:
            watch = Path(tmp)
            writer = (
                "import pathlib; "
                f"pathlib.Path({str(watch / 'blob.bin')!r}).write_bytes(b'x' * 8192)"
            )
            res_disk = fetch_audio._run_bounded_subprocess(
                [sys.executable, "-c", writer],
                timeout=10,
                env=env,
                watch_dir=watch,
                max_dir_bytes=1024,
            )
            self.assertEqual(res_disk["status"], "output_limit")

    def test_bilibili_privacy_gate_and_reserved_slugs_block_before_network(self):
        with mock.patch.object(fetch_audio, "expand_b23_url", side_effect=AssertionError("must not expand")), \
             mock.patch.object(fetch_audio, "try_fetch_bilibili_cli_subtitles", side_effect=AssertionError("must not call bili")):
            for extra in ([], ["--privacy", "published"], ["--online", "--privacy", "private"]):
                buf = io.StringIO()
                with mock.patch("sys.stderr", buf):
                    rc = fetch_audio.main(["--url", "https://b23.tv/abc1234", *extra])
                self.assertEqual(rc, 13)
            for bad_slug in ("CON", "com\u00b9", "LPT\u00b2"):
                with self.subTest(slug=bad_slug), self.assertRaises(SystemExit) as cm:
                    with mock.patch("sys.stderr", io.StringIO()):
                        fetch_audio.main(["--online", "--privacy", "published", "--url", "https://b23.tv/abc1234", "--slug", bad_slug])
                self.assertEqual(cm.exception.code, 2)

    def test_bilibili_tier1_bili_cli_subtitles_and_provenance(self):
        cli_payload = {
            "ok": True,
            "schema_version": "1",
            "data": {
                "video": {
                    "bvid": "BV1xx411c7mD",
                    "title": "雪豹栖息地保护专题讲座",
                    "duration_seconds": 620,
                    "owner": {"id": "42", "name": "高原生态组"},
                },
                "subtitle": {
                    "available": True,
                    "format": "timeline",
                    "text": "第一句,测试? 第二句。",
                    "items": [
                        {"from": 0.0, "to": 4.2, "content": "大家好,欢迎来到雪豹栖息地讲座!"},
                        {"from": 65.5, "to": 71.0, "content": "红外相机监测显示种群分布稳定。"},
                    ],
                },
                "warnings": [],
            },
        }
        captured_cmd: list[str] = []

        def fake_run(cmd, *, timeout, env, max_output_bytes=fetch_audio._MAX_CLI_OUTPUT_BYTES, **kwargs):
            captured_cmd.extend(cmd)
            return {
                "returncode": 0,
                "stdout": json.dumps(cli_payload, ensure_ascii=False).encode("utf-8"),
                "stderr": b"",
                "status": "ok",
            }

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "transcripts"
            with mock.patch.object(fetch_audio, "discover_bili_bin", return_value="/usr/bin/bili"), \
                 mock.patch.object(fetch_audio, "_run_bounded_subprocess", side_effect=fake_run), \
                 mock.patch.object(fetch_audio, "try_fetch_ytdlp_subtitles", side_effect=AssertionError("should not hit Tier 2")):
                rc = fetch_audio.main([
                    "--online", "--privacy", "published",
                    "--url", "https://www.bilibili.com/video/BV1xx411c7mD",
                    "--slug", "bili-snow-leopard",
                    "--out-dir", str(out_dir),
                ])

            self.assertEqual(rc, 0)
            self.assertEqual(captured_cmd, ["/usr/bin/bili", "video", "BV1xx411c7mD", "--subtitle-timeline", "--json"])
            md_txt = (out_dir / "bili-snow-leopard.md").read_text(encoding="utf-8")
            self.assertIn("<!-- audio-t00:00:00 -->", md_txt)
            self.assertIn("大家好，欢迎来到雪豹栖息地讲座！", md_txt)
            self.assertIn("雪豹栖息地保护专题讲座", md_txt)
            self.assertIn("duration_sec: null", md_txt)
            self.assertIn("speech_coverage: null", md_txt)
            self.assertTrue((out_dir / "bili-snow-leopard.txt").is_file())
            self.assertTrue((out_dir / "bili-snow-leopard.srt").is_file())
            self.assertTrue((out_dir / "bili-snow-leopard.segments.jsonl").is_file())
            prov = json.loads((out_dir / "_provenance.jsonl").read_text(encoding="utf-8").strip())
            self.assertEqual(prov["source_kind"], "bilibili_subtitles")
            self.assertEqual(prov["source_format"], "bilibili_subtitles")
            self.assertEqual(prov["asr_engine"], "bilibili-cli")

    def test_multipart_video_skips_bili_tier1_and_uses_distinct_slug(self):
        captured_cmds: list[list[str]] = []

        def fake_run(cmd, *, timeout, env, max_output_bytes=fetch_audio._MAX_CLI_OUTPUT_BYTES, **kwargs):
            captured_cmds.append(list(cmd))
            out_tmpl = cmd[cmd.index("-o") + 1]
            sub_path = Path(out_tmpl).parent / "BV1xx411c7mD_p3.zh-Hans.vtt"
            sub_path.write_text("WEBVTT\n\n00:00:02.000 --> 00:00:05.000\n第三分P的独立字幕内容。\n", encoding="utf-8")
            return {"returncode": 0, "stdout": b"", "stderr": b"", "status": "ok"}

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "transcripts"
            with mock.patch.object(fetch_audio, "try_fetch_bilibili_cli_subtitles", side_effect=AssertionError("must skip Tier 1 for p>1")), \
                 mock.patch.object(fetch_audio, "discover_ytdlp_bin", return_value="/usr/bin/yt-dlp"), \
                 mock.patch.object(fetch_audio.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
                 mock.patch.object(fetch_audio.urllib.request, "getproxies", return_value={}), \
                 mock.patch.object(fetch_audio, "_run_bounded_subprocess", side_effect=fake_run):
                rc = fetch_audio.main([
                    "--online", "--privacy", "published",
                    "--url", "https://www.bilibili.com/video/BV1xx411c7mD?p=3",
                    "--out-dir", str(out_dir),
                ])

            self.assertEqual(rc, 0)
            self.assertTrue((out_dir / "bv1xx411c7md-p3.md").is_file())
            self.assertIn("https://www.bilibili.com/video/BV1xx411c7mD?p=3", captured_cmds[0])

    def test_malformed_cues_missing_or_mismatched_bvid_overflow_and_nonlist_body(self):
        # Missing OR mismatched BVID must fail closed
        for bad_video in ({}, {"bvid": "BV1ab411c7XY"}):
            mm = fetch_audio.parse_bilibili_cli_json(
                json.dumps({"ok": True, "data": {"video": bad_video, "subtitle": {"items": [{"from": 0, "to": 1, "content": "hi"}]}}}),
                expected_bvid="BV1xx411c7mD",
            )
            self.assertFalse(mm["ok"])
            self.assertEqual(mm["status"], "bvid_mismatch")

        # Untimed text-only payload must NOT fabricate [00:00:00]
        untimed = fetch_audio.parse_bilibili_cli_json(
            json.dumps({"ok": True, "data": {"video": {"bvid": "BV1xx411c7mD"}, "subtitle": {"available": True, "text": "Untimed only", "items": []}}}),
            expected_bvid="BV1xx411c7mD",
        )
        self.assertFalse(untimed["ok"])
        self.assertEqual(untimed["status"], "no_subtitles")

        # Malformed timestamps (huge int OverflowError, NaN, negative, reversed) skipped safely
        huge_int = 10 ** 400
        bad_cues = fetch_audio.parse_bilibili_cli_json(
            json.dumps({
                "ok": True,
                "data": {
                    "video": {"bvid": "BV1xx411c7mD"},
                    "subtitle": {
                        "items": [
                            {"from": huge_int, "to": 2.0, "content": "overflow"},
                            {"from": "nan", "to": 2.0, "content": "bad nan"},
                            {"from": 5.0, "to": 2.0, "content": "reversed"},
                            {"from": -1.0, "to": 2.0, "content": "negative"},
                            {"from": 1.0, "to": 3.5, "content": "valid cue"},
                        ]
                    },
                },
            }),
            expected_bvid="BV1xx411c7mD",
        )
        self.assertTrue(bad_cues["ok"])
        self.assertEqual(len(bad_cues["segments"]), 1)
        self.assertEqual(bad_cues["segments"][0]["text"], "valid cue")

        # Non-list `body` in .json subtitle file must not raise TypeError
        with tempfile.TemporaryDirectory() as tmp:
            bad_json = Path(tmp) / "bad.json"
            bad_json.write_text('{"body": 12345}', encoding="utf-8")
            self.assertEqual(fetch_audio.parse_subtitle_file(bad_json), [])

        # Unanchored arrow inside dialogue text must not be mistaken for a timestamp line
        vtt = (
            "WEBVTT\n\n"
            "00:00:01.000 --> 00:00:04.000\n"
            "Speaker notes 00:01:00 --> 00:02:00 inside text.\n"
        )
        segs = fetch_audio.parse_srt_or_vtt(vtt)
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0]["start"], 1.0)
        self.assertEqual(segs[0]["end"], 4.0)

    def test_bilibili_tier2_ytdlp_subtitles_fallback_when_bili_absent(self):
        captured_cmds: list[list[str]] = []

        def fake_run(cmd, *, timeout, env, max_output_bytes=fetch_audio._MAX_CLI_OUTPUT_BYTES, **kwargs):
            captured_cmds.append(list(cmd))
            out_tmpl = cmd[cmd.index("-o") + 1]
            sub_path = Path(out_tmpl).parent / "BV1xx411c7mD.zh-Hans.vtt"
            sub_path.write_text(
                "WEBVTT\n\n"
                "00:00:01.000 --> 00:00:04.500\n"
                "这是公开的 Bilibili 字幕回退测试。\n\n"
                "00:01:02.000 --> 00:01:05.000\n"
                "包含时间码与中文标点!\n",
                encoding="utf-8",
            )
            return {"returncode": 0, "stdout": b"", "stderr": b"", "status": "ok"}

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "transcripts"
            with mock.patch.object(fetch_audio, "discover_bili_bin", return_value=None), \
                 mock.patch.object(fetch_audio, "discover_ytdlp_bin", return_value="/usr/bin/yt-dlp"), \
                 mock.patch.object(fetch_audio.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
                 mock.patch.object(fetch_audio.urllib.request, "getproxies", return_value={}), \
                 mock.patch.object(fetch_audio, "_run_bounded_subprocess", side_effect=fake_run):
                rc = fetch_audio.main([
                    "--online", "--privacy", "published",
                    "--url", "https://www.bilibili.com/video/BV1xx411c7mD",
                    "--slug", "bili-ytdlp-sub",
                    "--out-dir", str(out_dir),
                ])

            self.assertEqual(rc, 0)
            self.assertEqual(len(captured_cmds), 1)
            cmd = captured_cmds[0]
            self.assertIn("--ignore-config", cmd)
            self.assertIn("--no-plugin-dirs", cmd)
            self.assertIn("--no-cookies", cmd)
            self.assertIn("--no-cookies-from-browser", cmd)
            self.assertIn("--write-subs", cmd)
            self.assertIn("--write-auto-subs", cmd)
            self.assertIn("--skip-download", cmd)
            md_txt = (out_dir / "bili-ytdlp-sub.md").read_text(encoding="utf-8")
            self.assertIn("<!-- audio-t00:00:01 -->", md_txt)
            self.assertIn("包含时间码与中文标点！", md_txt)
            prov = json.loads((out_dir / "_provenance.jsonl").read_text(encoding="utf-8").strip())
            self.assertEqual(prov["source_kind"], "bilibili_subtitles")
            self.assertEqual(prov["asr_engine"], "yt-dlp-subtitles")

    def test_bilibili_tier2_ytdlp_audio_fallback_validates_model_before_download_and_runs_asr(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(fetch_audio, "discover_bili_bin", return_value=None), \
                 mock.patch.object(fetch_audio, "discover_ytdlp_bin", return_value="/usr/bin/yt-dlp"), \
                 mock.patch.object(fetch_audio, "try_fetch_ytdlp_subtitles", return_value={"ok": False, "status": "no_subtitles", "segments": [], "error": "no_subtitles"}), \
                 mock.patch.object(fetch_audio, "download_audio_via_ytdlp", side_effect=AssertionError("must validate whisper model first")), \
                 mock.patch("sys.stderr", io.StringIO()):
                rc = fetch_audio.main([
                    "--online", "--privacy", "published",
                    "--url", "https://www.bilibili.com/video/BV1xx411c7mD",
                    "--slug", "bili-no-model",
                    "--model", str(root / "missing-model"),
                    "--out-dir", str(root / "transcripts"),
                ])
            self.assertEqual(rc, 12)
            self.assertFalse((root / "transcripts").exists())

        captured_cmds: list[list[str]] = []

        def fake_run(cmd, *, timeout, env, max_output_bytes=fetch_audio._MAX_CLI_OUTPUT_BYTES, **kwargs):
            captured_cmds.append(list(cmd))
            if "--skip-download" in cmd:
                return {"returncode": 0, "stdout": b"", "stderr": b"", "status": "ok"}
            out_tmpl = cmd[cmd.index("-o") + 1]
            audio_file = Path(out_tmpl).parent / "BV1xx411c7mD.m4a"
            audio_file.write_bytes(b"fake-m4a-audio-bytes")
            return {"returncode": 0, "stdout": b"", "stderr": b"", "status": "ok"}

        fake_asr = {
            "segments": [{"start": 0.0, "end": 5.0, "text": "本地语音识别转写成功。"}],
            "dropped_hallucinations": 0,
            "duration_sec": 10.0,
            "speech_coverage": 0.5,
            "elapsed_sec": 0.3,
            "asr_engine": "faster-whisper/mock/cpu/int8",
            "model_path": "mock",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "transcripts"
            model_dir = root / "whisper"
            model_dir.mkdir()
            for fname in ("model.bin", "config.json", "tokenizer.json"):
                (model_dir / fname).touch()
            fake_fw = SimpleNamespace()
            with mock.patch.object(fetch_audio, "discover_bili_bin", return_value=None), \
                 mock.patch.object(fetch_audio, "discover_ytdlp_bin", return_value="/usr/bin/yt-dlp"), \
                 mock.patch.object(fetch_audio.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
                 mock.patch.object(fetch_audio.urllib.request, "getproxies", return_value={}), \
                 mock.patch.object(fetch_audio, "_run_bounded_subprocess", side_effect=fake_run), \
                 mock.patch.dict(sys.modules, {"faster_whisper": fake_fw}), \
                 mock.patch.object(fetch_audio, "transcribe_local_faster_whisper", return_value=fake_asr):
                rc = fetch_audio.main([
                    "--online", "--privacy", "published",
                    "--url", "https://www.bilibili.com/video/BV1xx411c7mD",
                    "--slug", "bili-asr-fallback",
                    "--model", str(model_dir),
                    "--out-dir", str(out_dir),
                ])

            self.assertEqual(rc, 0)
            self.assertEqual(len(captured_cmds), 2)
            self.assertIn("--max-filesize", captured_cmds[1])
            self.assertTrue((out_dir / "_audio" / "bili-asr-fallback.m4a").is_file())
            prov = json.loads((out_dir / "_provenance.jsonl").read_text(encoding="utf-8").strip())
            self.assertEqual(prov["source_kind"], "bilibili_audio_asr")
            self.assertEqual(prov["source_format"], "audio_asr")

    def test_bilibili_honest_failure_when_neither_bili_nor_ytdlp_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "transcripts"
            err_buf = io.StringIO()
            with mock.patch.object(fetch_audio, "discover_bili_bin", return_value=None), \
                 mock.patch.object(fetch_audio, "discover_ytdlp_bin", return_value=None), \
                 mock.patch("sys.stderr", err_buf):
                rc = fetch_audio.main([
                    "--online", "--privacy", "published",
                    "--url", "https://www.bilibili.com/video/BV1xx411c7mD",
                    "--slug", "bili-none",
                    "--out-dir", str(out_dir),
                ])
            self.assertEqual(rc, 2)
            self.assertIn("fetch_status=unavailable", err_buf.getvalue())
            self.assertFalse(out_dir.exists())


class WeChatFetchWebTests(unittest.TestCase):
    def _build_large_wechat_html(self, pad_bytes: int = 3_400_000) -> bytes:
        boilerplate = "/* " + ("w" * pad_bytes) + " */"
        doc = (
            "<!doctype html><html><head>"
            '<meta charset="utf-8">'
            '<meta property="og:title" content="三江源雪豹种群监测进展与社区共管">'
            '<meta name="author" content="林间观察员">'
            "<title>三江源雪豹种群监测进展与社区共管</title>"
            f"<style>{boilerplate}</style>"
            "<script>"
            'var nickname = htmlDecode("高原保护通讯");'
            'var ct = "1730000000";'
            'var msg_source_url = "https://www.shanshui.org/reports/2024-snow-leopard";'
            "</script>"
            "</head><body>"
            '<div id="js_content">'
            "<h2>一、核心监测发现</h2>"
            "<p>过去五年间，研究团队在三江源地区布设了 <strong>320 台</strong>红外相机，"
            "累计识别出独立雪豹个体 84 只。即便在讨论网络数据的滑块验证问题时，正文仍应完整保留。"
            "并且字面文本 &lt;script&gt;alert(1)&lt;/script&gt; 和 [假链接](https://evil.test) 必须保持转义。</p>"
            "<ul>"
            '<li>论文原始链接：<a href="https://doi.org/10.1016/j.biocon.2024.110001">Biological Conservation (2024)</a></li>'
            '<li>开源脚本：<a href="https://github.com/example/snow-leopard-occupancy">Occupancy Repo</a></li>'
            '<li>带密钥的链接应脱敏丢弃：<a href="https://example.org/private?token=supersecret">Signed Link</a></li>'
            '<li>非法镜像应过滤：<a href="https://sci-hub.se/10.1016/bad">Pirate</a></li>'
            "</ul>"
            "<table><tr><th>区域</th><th>密度</th></tr><tr><td>杂多</td><td>2.4/100km2</td></tr></table>"
            '<p><a href="https://example.org/unclosed">未闭合链接段落。</p>'
            "<p>后续独立段落不能被吞进前一个未闭合链接。</p>"
            "</div>"
            "</body></html>"
        )
        return doc.encode("utf-8")

    def test_domain_html_size_caps_pinned_connection_and_defuddle_batch_rejection(self):
        self.assertEqual(fetch_web.max_html_bytes_for_url("https://mp.weixin.qq.com/s/test123"), 8 * 1024 * 1024)
        self.assertEqual(fetch_web.max_html_bytes_for_url("https://example.org/article"), 2 * 1024 * 1024)
        self.assertEqual(fetch_web.max_html_bytes_for_url("https://mp.weixin.qq.com.evil.org/s/test"), 2 * 1024 * 1024)

        # Ambient proxy must fail closed on strict address resolution
        with mock.patch.object(fetch_web.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
             mock.patch.object(fetch_web.urllib.request, "getproxies", return_value={"https": "http://127.0.0.1:7890"}), \
             mock.patch.object(fetch_web.urllib.request, "proxy_bypass", return_value=False):
            self.assertEqual(fetch_web._strict_public_addresses("https://example.org/page"), ())

        # Verify _PinnedHTTPHandler refuses proxied requests and connects strictly to pinned IP
        handler = fetch_web._PinnedHTTPHandler(("93.184.216.34",))
        proxied_req = fetch_web.urllib.request.Request("http://example.org/")
        proxied_req.set_proxy("127.0.0.1:8080", "http")
        with self.assertRaises(ValueError):
            handler.http_open(proxied_req)

        connected_targets: list[tuple[str, int]] = []

        def fake_create_conn(target, timeout, source_address=None):
            connected_targets.append(target)
            raise OSError("sentinel-stop")

        factory = fetch_web._make_pinned_conn_factory(fetch_web.http.client.HTTPConnection, ("93.184.216.34",))
        conn = factory("example.org", timeout=5)
        with mock.patch.object(fetch_web.socket, "create_connection", side_effect=fake_create_conn):
            with self.assertRaises(OSError):
                conn._create_connection(("example.org", 80), 5)
        self.assertEqual(connected_targets, [("93.184.216.34", 80)])

        # Defuddle refuses arbitrary .cmd batch wrappers, and resolves valid npm .cmd -> [node, cli.js]
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            fake_cmd = td / "defuddle.cmd"
            fake_cmd.write_text("@echo off\n", encoding="utf-8")
            self.assertIsNone(fetch_web._is_trusted_native_bin(str(fake_cmd)))
            with mock.patch.object(fetch_web.shutil, "which", return_value=str(fake_cmd)):
                ok, _, _, err = fetch_web._fetch_via_defuddle("https://example.org/post")
            self.assertFalse(ok)
            self.assertIn("batch", err.lower())

            node_exe = td / "node.exe"
            node_exe.write_bytes(b"MZ")
            cli_js = td / "node_modules" / "defuddle" / "dist" / "cli.js"
            cli_js.parent.mkdir(parents=True)
            cli_js.write_text("// cli\n", encoding="utf-8")
            npm_cmd = td / "defuddle.cmd"
            npm_cmd.write_text('"%dp0%\\node_modules\\defuddle\\dist\\cli.js" %*\n', encoding="utf-8")

            def fake_which(name):
                if name in ("node", "node.exe"):
                    return str(node_exe)
                if name in ("defuddle", "defuddle.cmd"):
                    return str(npm_cmd)
                return None

            with mock.patch.object(fetch_web.shutil, "which", side_effect=fake_which):
                resolved_cmd = fetch_web._resolve_defuddle_command()
            self.assertEqual(resolved_cmd, [str(node_exe.resolve()), str(cli_js.resolve())])

        # IPv4-mapped IPv6, CGNAT, and RFC 2544 fake-IP must all be rejected
        for ip in ("127.0.0.1", "10.1.2.3", "100.64.1.2", "198.18.0.10", "::ffff:127.0.0.1"):
            self.assertTrue(fetch_web._is_non_public_ip(ip), ip)

    def test_wechat_3mb_plus_html_envelope_extraction_sanitization_and_provenance(self):
        raw_html = self._build_large_wechat_html(pad_bytes=3_400_000)
        self.assertGreater(len(raw_html), 3 * 1024 * 1024)
        hdrs = Message()
        hdrs["Content-Type"] = "text/html; charset=utf-8"
        hdrs["Content-Length"] = str(len(raw_html))

        def fake_hop(url, headers, timeout, addresses):
            self.assertEqual(addresses, ("93.184.216.34",))
            return 200, hdrs, io.BytesIO(raw_html)

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(fetch_web, "_open_pinned_hop", side_effect=fake_hop), \
             mock.patch.object(fetch_web.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
             mock.patch.object(fetch_web.urllib.request, "getproxies", return_value={}):
            out_dir = Path(tmp) / "web"
            res = fetch_web.fetch_web_item(
                url="https://mp.weixin.qq.com/s/abcXYZ123#frag-ignored",
                out_dir=out_dir,
                slug="wx-snow-leopard",
                backend="defuddle",
            )
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["backend"], "wechat-direct-html")
            self.assertEqual(res["url"], "https://mp.weixin.qq.com/s/abcXYZ123")
            md_txt = (out_dir / "wx-snow-leopard.md").read_text(encoding="utf-8")
            self.assertIn('title: "三江源雪豹种群监测进展与社区共管"', md_txt)
            self.assertIn('account_name: "高原保护通讯"', md_txt)
            self.assertIn('author: "林间观察员"', md_txt)
            self.assertIn("published_ct: 1730000000", md_txt)
            self.assertIn("+08:00", md_txt)
            self.assertIn("**320 台**", md_txt)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", md_txt)
            self.assertIn("\\[假链接\\](https://evil.test)", md_txt)
            self.assertNotIn("<script>alert(1)</script>", md_txt)
            self.assertNotIn("supersecret", md_txt)
            self.assertNotIn("sci-hub.se", md_txt)
            self.assertIn("[未闭合链接段落。](https://example.org/unclosed)", md_txt)
            self.assertIn("\n\n后续独立段落不能被吞进前一个未闭合链接。", md_txt)
            self.assertIn("| 区域 | 密度 |", md_txt)
            self.assertIn("[Biological Conservation (2024)](https://doi.org/10.1016/j.biocon.2024.110001)", md_txt)
            self.assertIn("https://www.shanshui.org/reports/2024-snow-leopard", md_txt)
            self.assertIn("https://github.com/example/snow-leopard-occupancy", res["upstream_links"])
            self.assertTrue(all("sci-hub" not in u and "supersecret" not in u for u in res["upstream_links"]))
            prov = json.loads((out_dir / "_provenance.jsonl").read_text(encoding="utf-8").strip())
            self.assertEqual(prov["source_api"], "wechat-direct-html")
            self.assertEqual(prov["permitted_processor"], "local-wechat-html")
            self.assertEqual(prov["status"], "extracted-web")
            self.assertEqual(prov["source_url"], "https://mp.weixin.qq.com/s/abcXYZ123")
            self.assertEqual(len(prov["source_sha256"]), 64)
            self.assertNotIn("upstream_links", prov)
            self.assertGreaterEqual(prov["upstream_links_count"], 3)

    def test_wechat_structural_wall_deleted_unsupported_and_short_legit_post(self):
        cases = [
            (
                "<html><head><title>验证</title></head><body><div class='weui-msg__title'>当前环境异常，完成验证后即可继续访问</div><a href='/secitptpage/verify'>去验证</a></body></html>",
                "verification_wall",
            ),
            (
                "<html><head><title>公众号</title></head><body><script src='wappoc_appmsgcaptcha.js'></script>滑块验证</body></html>",
                "verification_wall",
            ),
            (
                "<html><head><title>正常标题</title></head><body><div class='weui-msg__title'>该内容已被发布者删除</div></body></html>",
                "article_unavailable",
            ),
            (
                "<html><head><title>正常标题</title></head><body><div id='other'>没有正文容器</div></body></html>",
                "unsupported_layout",
            ),
            (
                "<html><head><title>正常标题</title></head><body><div id='js_content'>环境异常，请去验证</div></body></html>",
                "verification_wall",
            ),
        ]
        for idx, (wall_html, expected_reason) in enumerate(cases):
            raw = wall_html.encode("utf-8")
            hdrs = Message()
            hdrs["Content-Type"] = "text/html; charset=utf-8"
            hdrs["Content-Length"] = str(len(raw))

            def fake_hop(url, headers, timeout, addresses, data=raw, h=hdrs):
                return 200, h, io.BytesIO(data)

            with self.subTest(case=idx, expected=expected_reason), \
                 tempfile.TemporaryDirectory() as tmp, \
                 mock.patch.object(fetch_web, "_open_pinned_hop", side_effect=fake_hop), \
                 mock.patch.object(fetch_web.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
                 mock.patch.object(fetch_web.urllib.request, "getproxies", return_value={}), \
                 mock.patch.object(fetch_web, "_fetch_via_defuddle", side_effect=AssertionError("must not bypass wall")), \
                 mock.patch.object(fetch_web, "deepseek_fetch", side_effect=AssertionError("must not bypass wall")):
                out_dir = Path(tmp) / "web"
                res = fetch_web.fetch_web_item(
                    url="https://mp.weixin.qq.com/s/blocked_wall",
                    out_dir=out_dir,
                    slug="wx-blocked",
                    backend="auto",
                )
                self.assertEqual(res["status"], "blocked")
                self.assertEqual(res.get("block_reason"), expected_reason)
                self.assertFalse(out_dir.exists())

        # Short legitimate post inside #js_content must NOT be falsely rejected
        short_ok = fetch_web.extract_wechat_article(
            '<html><head><meta property="og:title" content="简讯"></head>'
            '<body><div id="js_content"><p>2026年春季监测启动。</p></div></body></html>'
        )
        self.assertTrue(short_ok["ok"])
        self.assertIn("2026年春季监测启动。", short_ok["content"])

        # Parser output truncation (chars or oversized tables) fails closed instead of silently dropping evidence
        tiny = fetch_web._HtmlDocumentParser(target_id="js_content", max_chars=20)
        tiny.feed('<div id="js_content"><p>' + ('A' * 100) + '</p></div>')
        tiny.close()
        self.assertTrue(tiny.truncated)

        wide_cells = "".join(f"<td>c{i}</td>" for i in range(40))
        wide_wx = fetch_web.extract_wechat_article(
            f'<html><body><div id="js_content"><table><tr>{wide_cells}</tr></table></div></body></html>'
        )
        self.assertFalse(wide_wx["ok"])
        self.assertEqual(wide_wx["status"], "failed")

        # Dynamic CommonMark fence prevents ``` inside <pre> from breaking out
        pre_wx = fetch_web.extract_wechat_article(
            '<html><head><meta property="og:title" content="Code [Test]"></head>'
            '<body><div id="js_content"><pre>line1\n```\n[injected](https://evil.test)\n</pre></div></body></html>'
        )
        self.assertTrue(pre_wx["ok"])
        self.assertIn("````\nline1\n```\n[injected](https://evil.test)\n````", pre_wx["content"])

        # Invalid calendar fallback date must be ignored safely
        self.assertEqual(fetch_web._parse_wechat_publish_time('var publish_time = "2024-02-31";'), (None, "", "", None))

    def test_compressed_responses_and_disguised_pdf_refusal(self):
        payload = b"<html><body><p>Valid gzipped content</p></body></html>"
        gz = gzip.compress(payload)
        self.assertEqual(fetch_web._bounded_decompress(gz, "gzip", 4096), payload)
        self.assertIsNone(fetch_web._bounded_decompress(gz[:-8], "gzip", 4096))
        self.assertIsNone(fetch_web._bounded_decompress(payload, "br", 4096))
        self.assertIsNone(fetch_web._bounded_decompress(gz, "gzip", 10))

        pdf_bytes = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF"
        hdrs = Message()
        hdrs["Content-Type"] = "text/html; charset=utf-8"
        hdrs["Content-Length"] = str(len(pdf_bytes))

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(fetch_web, "_open_pinned_hop", return_value=(200, hdrs, io.BytesIO(pdf_bytes))), \
             mock.patch.object(fetch_web.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
             mock.patch.object(fetch_web.urllib.request, "getproxies", return_value={}):
            res = fetch_web.fetch_web_item(
                url="https://mp.weixin.qq.com/s/disguised_file",
                out_dir=Path(tmp) / "web",
                slug="disguised",
                backend="defuddle",
            )
            self.assertEqual(res["status"], "skipped_pdf")

    def test_non_wechat_2mb_limit_monotonic_https_downgrade_and_redirect_secret_rejection(self):
        huge_non_wechat = (
            "<html><head><title>Huge Non-WeChat</title></head><body><p>"
            + ("A" * (2 * 1024 * 1024 + 50_000))
            + "</p></body></html>"
        ).encode("utf-8")
        hdrs = Message()
        hdrs["Content-Type"] = "text/html; charset=utf-8"
        hdrs["Content-Length"] = str(len(huge_non_wechat))

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(fetch_web, "_open_pinned_hop", return_value=(200, hdrs, io.BytesIO(huge_non_wechat))), \
             mock.patch.object(fetch_web.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
             mock.patch.object(fetch_web.urllib.request, "getproxies", return_value={}):
            out_dir = Path(tmp) / "web"
            res = fetch_web.fetch_web_item(
                url="https://example.org/huge-essay",
                out_dir=out_dir,
                slug="huge-non-wx",
                backend="direct",
            )
            self.assertEqual(res["status"], "failed")
            self.assertIn("limit", res["error"].lower())
            self.assertFalse(out_dir.exists())

        # Monotonic HTTPS: http -> https -> http downgrade MUST be blocked!
        hop1 = Message()
        hop1["Location"] = "https://example.org/secure"
        hop2 = Message()
        hop2["Location"] = "http://example.org/downgraded"
        hops = iter([(302, hop1, io.BytesIO(b"")), (302, hop2, io.BytesIO(b""))])

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(fetch_web, "_open_pinned_hop", side_effect=lambda *a, **k: next(hops)), \
             mock.patch.object(fetch_web.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
             mock.patch.object(fetch_web.urllib.request, "getproxies", return_value={}):
            res = fetch_web.fetch_web_item(
                url="http://example.org/start",
                out_dir=Path(tmp) / "web",
                slug="downgrade",
                backend="direct",
            )
            self.assertEqual(res["status"], "blocked")

        # Redirect introducing sensitive query token MUST be blocked!
        secret_redir = Message()
        secret_redir["Location"] = "https://mp.weixin.qq.com/s/item?pass_ticket=leak123"
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(fetch_web, "_open_pinned_hop", return_value=(302, secret_redir, io.BytesIO(b""))), \
             mock.patch.object(fetch_web.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
             mock.patch.object(fetch_web.urllib.request, "getproxies", return_value={}):
            res = fetch_web.fetch_web_item(
                url="https://mp.weixin.qq.com/s/start",
                out_dir=Path(tmp) / "web",
                slug="secret-redir",
                backend="defuddle",
            )
            self.assertEqual(res["status"], "blocked")

    def test_wechat_8mb_envelope_blocks_cross_host_redirect_and_explicit_deepseek(self):
        redir_hdrs = Message()
        redir_hdrs["Location"] = "https://example.org/huge-payload.html"

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(fetch_web, "_open_pinned_hop", return_value=(302, redir_hdrs, io.BytesIO(b""))), \
             mock.patch.object(fetch_web.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
             mock.patch.object(fetch_web.urllib.request, "getproxies", return_value={}):
            out_dir = Path(tmp) / "web"
            res = fetch_web.fetch_web_item(
                url="https://mp.weixin.qq.com/s/redirect_off_host",
                out_dir=out_dir,
                slug="wx-redir",
                backend="defuddle",
            )
            self.assertEqual(res["status"], "blocked")
            self.assertFalse(out_dir.exists())

            ds_res = fetch_web.fetch_web_item(
                url="https://mp.weixin.qq.com/s/article1",
                out_dir=out_dir,
                slug="wx-ds",
                backend="deepseek",
            )
            self.assertEqual(ds_res["status"], "blocked")

    def test_concurrent_same_host_wechat_batch_through_main_does_not_deadlock(self):
        raw_html = self._build_large_wechat_html(pad_bytes=50_000)
        hdrs = Message()
        hdrs["Content-Type"] = "text/html; charset=utf-8"
        hdrs["Content-Length"] = str(len(raw_html))

        def fake_hop(url, headers, timeout, addresses):
            return 200, hdrs, io.BytesIO(raw_html)

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(fetch_web, "_open_pinned_hop", side_effect=fake_hop), \
             mock.patch.object(fetch_web.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
             mock.patch.object(fetch_web.urllib.request, "getproxies", return_value={}):
            out_dir = Path(tmp) / "web"
            manifest = Path(tmp) / "m.json"
            manifest.write_text(json.dumps([
                {"kind": "web", "slug": "wx-batch-1", "url": "https://mp.weixin.qq.com/s/a1"},
                {"kind": "web", "slug": "wx-batch-2", "url": "https://mp.weixin.qq.com/s/a2"},
                {"kind": "web", "slug": "wx-batch-3", "url": "https://mp.weixin.qq.com/s/a3"},
            ]), encoding="utf-8")
            out_buf = io.StringIO()
            with mock.patch("sys.stdout", out_buf):
                rc = fetch_web.main([
                    "--online", "--privacy", "published",
                    "--manifest", str(manifest),
                    "--out-dir", str(out_dir),
                    "--workers", "3",
                    "--timeout", "10",
                ])
            self.assertEqual(rc, 0)
            payload = json.loads(out_buf.getvalue())
            self.assertEqual([r["status"] for r in payload["results"]], ["ok", "ok", "ok"])

    def test_wechat_respects_privacy_gate_pdf_refusal_and_reserved_slugs(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            pdf_res = fetch_web.fetch_web_item(url="https://mp.weixin.qq.com/s/doc.pdf", out_dir=td)
            self.assertEqual(pdf_res["status"], "skipped_pdf")

            for bad_slug in ("NUL", "COM\u00b9", "LPT\u00b3"):
                res_slug = fetch_web.fetch_web_item(url="https://mp.weixin.qq.com/s/abc", out_dir=td, slug=bad_slug)
                self.assertEqual(res_slug["status"], "blocked")

            err = io.StringIO()
            with mock.patch("sys.stderr", err):
                rc = fetch_web.main(["--url", "https://mp.weixin.qq.com/s/abc", "--privacy", "private", "--out-dir", str(td)])
            self.assertEqual(rc, 13)

            # Stale overwrite conflict MUST return HTTP-style code 409
            existing = td / "stale-doc.md"
            existing.write_text("existing", encoding="utf-8")
            raw_html = self._build_large_wechat_html(pad_bytes=1024)
            hdrs = Message()
            hdrs["Content-Type"] = "text/html; charset=utf-8"
            hdrs["Content-Length"] = str(len(raw_html))
            with mock.patch.object(fetch_web, "_open_pinned_hop", return_value=(200, hdrs, io.BytesIO(raw_html))), \
                 mock.patch.object(fetch_web.socket, "getaddrinfo", side_effect=_public_dns_addrinfo), \
                 mock.patch.object(fetch_web.urllib.request, "getproxies", return_value={}):
                conflict = fetch_web.fetch_web_item(
                    url="https://mp.weixin.qq.com/s/stale",
                    out_dir=td,
                    slug="stale-doc",
                    backend="defuddle",
                    overwrite=True,
                    expected_sha256="0" * 64,
                )
            self.assertEqual(conflict, {"status": "conflict", "code": 409})


if __name__ == "__main__":
    unittest.main()
