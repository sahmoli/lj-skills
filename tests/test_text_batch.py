from contextlib import contextmanager, redirect_stderr, redirect_stdout
from email.message import Message
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lj-search" / "scripts"))
import fetch_text_batch as batch
from text_batch_formats import Held, has_coordinates, parse_source
from transport import Transport


class PublicTextBatch(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def run_cli(self, *arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = batch.main([str(value) for value in arguments])
        return code, stdout.getvalue(), stderr.getvalue()

    def local(self, name, payload, fmt="txt", **changes):
        raw = payload.encode("utf-8") if isinstance(payload, str) else payload
        filename = name + batch.FORMATS[fmt]
        (self.root / filename).write_bytes(raw)
        row = dict(id=name, title="雪地观察", role="body", privacy="published", role_basis="Reviewed source text",
                   body_anchor="雪地", credit="Example agency", language="zh", format=fmt,
                   license="public-domain", rights_url="https://example.org/rights",
                   rights_basis="Item text only", filename=filename, sha256=batch.sha256_bytes(raw),
                   source_url=f"https://example.org/{name}#source")
        if fmt in {"vtt", "srt"}:
            row["asset_url"] = f"https://example.org/{filename}"
        row.update(changes)
        return row

    def manifest(self, name, *rows):
        path = self.root / f"{name}.jsonl"
        path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8-sig")
        return path

    def test_isolated_lanes_resume_merge_and_readback(self):
        prose = "雪地里留下足印。\n\n沿森林边缘移动。"
        good = self.local("body-a", prose, doi="https://doi.org/10.5555/demo")
        duplicate = self.local("body-z", prose)
        abstract = self.local("abstract", "# Mammal report\n\nAbstract\n\n雪地摘要线索。")
        guide = self.local("guide", "导读：雪地阅读笔记。")
        timed = self.local("caption", "WEBVTT\n\nNOTE editor comment\n\norigin01\n"
                           "00:01.003 --> 00:02.023 align:start\n<v Observer>雪地足迹\n\n"
                           "00:01.980 --> 00:03.100\n合法重叠。\n", "vtt")
        coord = self.local("hold-location", "雪地里有 23°31′44.5″ N, 70°21′09″ E。")
        rights = self.local("hold-rights", "雪地 Rights exclusion", license="unknown")
        manifest_a = self.manifest("a", good, abstract, coord, rights)
        manifest_b = self.manifest("b", timed, duplicate, guide)
        lane_a, lane_b, out = self.root / "a.db", self.root / "b.db", self.root / "merged"
        capture = batch.capture

        def interrupted(row, *args):
            if row["id"] == "abstract":
                raise KeyboardInterrupt
            return capture(row, *args)

        with patch.object(batch, "capture", side_effect=interrupted), self.assertRaises(KeyboardInterrupt):
            self.run_cli("collect", "--manifest", manifest_a, "--lane", lane_a)
        self.assertEqual(self.run_cli("merge", "--lane", lane_a, "--out", out)[0], 2)
        with patch.object(batch, "capture", wraps=capture) as resumed, patch.object(batch, "fetch_direct") as remote:
            self.assertEqual(self.run_cli("collect", "--manifest", manifest_a, "--lane", lane_a)[0], 0)
            self.assertEqual(resumed.call_count, 3)
            self.assertEqual(self.run_cli("collect", "--manifest", manifest_b, "--lane", lane_b)[0], 0)
            remote.assert_not_called()
        merge_code, merge_out, merge_error = self.run_cli("merge", "--lane", lane_b, "--lane", lane_a, "--out", out)
        self.assertEqual(merge_code, 0, (merge_out, merge_error))
        ledger = (out / "batch.json").read_bytes()
        rows = {row["id"]: row for row in json.loads(ledger)["rows"]}
        self.assertEqual({key: row["status"] for key, row in rows.items()},
                         {"body-a": "body", "body-z": "duplicate", "abstract": "abstract", "guide": "guide",
                          "caption": "body", "hold-location": "held", "hold-rights": "catalog"})
        self.assertEqual(rows["body-z"]["duplicate_of"], "body-a")
        self.assertNotIn("hold-location.md", [path.name for path in out.rglob("*.md")])
        self.assertNotIn("23°", ledger.decode())
        document = (out / "corpus" / "caption.md").read_text(encoding="utf-8")
        self.assertIn("00:01.003 --> 00:02.023", document)
        self.assertIn("Source cue ID: origin01", document)
        self.assertIn("https://example.org/caption.vtt", document)
        self.assertNotIn("editor comment", document)
        self.assertEqual(self.run_cli("verify", "--out", out, "--query", "雪地足迹", "--expect-id",
                                      "caption", "--expect-anchor", "<!-- text-cue:0001 -->")[0], 0)
        self.assertEqual(self.run_cli("verify", "--out", out, "--query", "摘要线索", "--expect-id", "abstract")[0], 1)
        self.assertEqual(self.run_cli("verify", "--out", out, "--query", "摘要线索", "--expect-id",
                                      "abstract", "--reference")[0], 0)
        self.assertEqual(self.run_cli("merge", "--lane", lane_a, "--lane", lane_b, "--out", out)[0], 0)
        self.assertEqual((out / "batch.json").read_bytes(), ledger)
        (out / "corpus" / "caption.md").write_text("edited", encoding="utf-8")
        self.assertEqual(self.run_cli("verify", "--out", out)[0], 49)
        self.assertEqual(self.run_cli("merge", "--lane", lane_a, "--lane", lane_b, "--out", out)[0], 49)
        self.assertEqual((out / "corpus" / "caption.md").read_text(), "edited")

    def test_replay_keeps_conflicts_and_mismatched_local_files_out(self):
        first = self.local("first", "雪地 第一版本。", doi="10.1234/same")
        second = self.local("second", "雪地 第二版本。", doi="10.1234/same")
        edited = self.local("changed", "雪地 原始文字。")
        (self.root / edited["filename"]).write_text("替换", encoding="utf-8")
        manifest = self.manifest("inputs", first, second, edited)
        lane, out = self.root / "stage.db", self.root / "merged"
        self.assertEqual(self.run_cli("collect", "--manifest", manifest, "--lane", lane)[0], 0)
        self.assertEqual(self.run_cli("merge", "--lane", lane, "--out", out)[0], 0)
        rows = {row["id"]: row for row in json.loads((out / "batch.json").read_bytes())["rows"]}
        self.assertEqual(rows["changed"]["reason"], "local-source-digest-mismatch")
        self.assertEqual((rows["first"]["status"], rows["second"]["status"]), ("conflict", "conflict"))
        self.assertEqual(list(out.rglob("*.md")), [])
        self.manifest("inputs", first)
        self.assertEqual(self.run_cli("collect", "--manifest", manifest, "--lane", lane)[0], 49)

    def test_online_gate_batch_veto_and_retry(self):
        row = self.local("remote", "雪地已授权公开。")
        row.pop("filename")
        row.pop("sha256")
        row["asset_url"] = "https://example.org/official.txt"
        lane = self.root / "lane.db"
        manifest = self.manifest("remote", row)
        args = ("collect", "--manifest", manifest, "--lane", lane)
        online = ("--online", "--privacy", "published")
        with patch.object(batch, "fetch_direct") as remote:
            self.assertEqual(self.run_cli(*args)[0], 0)
            self.assertEqual(self.run_cli(*args, "--online")[0], 13)
            private = self.manifest("private", row, dict(row, id="private", privacy="private"))
            self.assertEqual(self.run_cli("collect", "--manifest", private, "--lane", lane, *online)[0], 13)
            remote.assert_not_called()
            remote.return_value = (None, {"reason": "http-503", "retryable": True})
            self.assertEqual(self.run_cli(*args, *online)[0], 0)
            self.assertEqual(self.run_cli(*args, *online)[0], 0)
            self.assertEqual(remote.call_count, 1)
            remote.return_value = ("雪地已授权公开。".encode(), {"resolved_asset_url": row["asset_url"]})
            self.assertEqual(self.run_cli(*args, *online, "--retry-failed")[0], 0)
            self.assertEqual(remote.call_count, 2)
        self.assertFalse(batch.direct_url("https://example.org/find.mp4", "vtt"))
        self.assertFalse(batch.direct_url("https://example.org/sub.vtt?api_key=example", "vtt"))

    def test_body_role_and_source_privacy(self):
        row = {"format": "md", "role": "body", "body_anchor": "trail"}
        for payload in ("Just a moment...\ntrail", '{"abstract":"trail"}', "Unverified trailer."):
            with self.subTest(payload=payload), self.assertRaises(Held):
                parse_source(payload.encode(), row)
        payload = b"---\nprivacy: private\n---\n\ntrail"
        with self.assertRaises(batch.Denied):
            parse_source(payload, row)
        role, rendered, _ = parse_source(b"<!-- pdf-p0042 -->\n\nA trail crosses the meadow.", row)
        self.assertEqual(role, "body")
        self.assertIn("<!-- pdf-p0042 -->", rendered)

    def test_structured_abstract_cannot_supply_a_body_anchor(self):
        row = {"format": "md", "role": "body", "body_anchor": "Heron observed"}
        for body in ("# Study\n\n## Abstract\n\nHeron observed.\n\n## Methods",
                     "# Study\n\n## Abstract\n\n### Results\n\nHeron observed.",
                     "# Study\n\n**Abstract**\n\nHeron observed.",
                     "# Study\n\n### *Abstract*\n\nHeron observed.",
                     "<h2>Abstract</h2>\n\nHeron observed.",
                     "Study\nPublisher\nAuthors\nVolume\nDate\nAbstract\nHeron observed.",
                     "## Abstract\nHeron observed.\n## Methods\n\n## Appendix\nHeron observed."):
            with self.subTest(body=body):
                self.assertEqual(parse_source(body.encode(), row)[0], "abstract")
        article = "## Abstract\nA short overview.\n\n## Methods\nHeron observed near a pond."
        self.assertEqual(parse_source(article.encode(), row)[0], "body")
        article = "<h2><em>Abstract</em></h2>\nA short overview.\n<h2>Methods</h2>\nHeron observed."
        self.assertEqual(parse_source(article.encode(), row)[0], "body")

    def test_coordinate_forms_and_caption_source_spans(self):
        for value in ("43°14′30.1″ N", "E 123º 12' 51''", "北纬４２度２１分", "43° 14.25' W",
                      "43.123, -52.123", "lat=4.65", "35T 427194 E 4761520 N",
                      "32&#176;20&#39;09&#34;", "53.245%2C%20110.987",
                      "18T WL 85611 11322", "23.31°; 70.34°", "23 degrees 31 minutes 44 seconds"):
            with self.subTest(value=value):
                self.assertTrue(has_coordinates(value))
        for value in ("Temperature 19 °C", "Temperature is 19 degrees", "00:00:04,231 --> 00:00:05,901", "R = 0.87",
                      "DOI 10.1371/journal.pone.1234567"):
            with self.subTest(value=value):
                self.assertFalse(has_coordinates(value))
        srt = "17\r\n00:00:04,231 --> 00:00:05,901\r\n雪兔 tracks.\r\n"
        role, output, _ = parse_source(srt.encode("utf-16"), {"format": "srt"})
        self.assertEqual(role, "body")
        self.assertIn("00:00:04,231 --> 00:00:05,901", output)
        self.assertIn("Source cue ID: 17", output)
        for bad in (srt.replace("04,231", "06,231"), srt.replace("17", "not a cue id")):
            with self.assertRaises(Held):
                parse_source(bad.encode(), {"format": "srt"})
        self.assertFalse(batch.direct_url("https://example.org/18T%20WL%2085611%2011322.txt", "txt"))
        self.assertEqual(parse_source(b"WEBVTT\n\n00:01.000 --> 00:02.000\n20.50 individuals per hectare.\n",
                                      {"format": "vtt"})[0], "body")

    def test_caption_text_and_locator_fidelity(self):
        srt = b"1\n00:00:01,000 --> 00:00:02,000\nFormula A < B > C and &copy;.\n"
        _, rendered, _ = parse_source(srt, {"format": "srt"})
        self.assertIn("Formula A &lt; B &gt; C and &amp;copy;.", rendered)
        choices = [f"WEBVTT\n\n{cue}\n00:01.000 --> 00:02.000\n<v {speaker}>Tracks."
                   for cue, speaker in [("a", "Observer"), ("b", "Narrator")]]
        first, second = [parse_source(choice.encode(), {"format": "vtt"}) for choice in choices]
        self.assertIn("Observer: Tracks.", first[1])
        self.assertNotEqual(first[2], second[2])
        malformed = b"WEBVTT\n00:01.000 --> 00:02.000\nFirst.\n\n00:02.000 --> 00:03.000\nSecond."
        with self.assertRaises(Held):
            parse_source(malformed, {"format": "vtt"})
        style_cue = b"WEBVTT\n\n00:01.000 --> 00:02.000\nFirst.\n\nSTYLE\n00:02.000 --> 00:03.000\nKeep second."
        self.assertIn("Keep second.", parse_source(style_cue, {"format": "vtt"})[1])

    def test_jats_requires_a_matching_actual_body(self):
        row = {"format": "jats", "role": "body", "doi": "10.1234/test", "license": "CC-BY-4.0"}
        xml = (b'<article><front><article-meta><article-id pub-id-type="doi">10.1234/test</article-id>'
               b'<permissions><license href="https://creativecommons.org/licenses/by/4.0/"/></permissions>'
               b'<abstract><p>Only the abstract.</p></abstract></article-meta></front>%s</article>')
        for content in (b"", b"<body><sec><title>Results</title><p>Only the abstract.</p></sec></body>",
                        b"<body><abstract><p>Nested abstract.</p></abstract></body>",
                        b'<body><sec sec-type="abstract"><title>Abstract</title><p>Only the abstract!</p></sec></body>'):
            self.assertEqual(parse_source(xml % content, row)[0], "abstract")
        role, text, _ = parse_source(xml % b'<body><sec id="results7"><p>Animal tracks appeared.</p></sec></body>', row)
        self.assertEqual(role, "body")
        self.assertNotIn("Only the abstract", text)
        self.assertIn("Source XML id: `results7`", text)
        for change in ({"doi": "10.1234/other"}, {"license": "CC-BY-NC-4.0"}):
            with self.assertRaises(Held):
                parse_source(xml % b"", dict(row, **change))
        component = (b"<body><p>Animal tracks appeared.<fig><caption>Nested exclusion</caption></fig> Again.</p>"
                     b"<fig><caption><p>Third-party caption</p></caption>"
                     b"<permissions><copyright-statement>All rights reserved</copyright-statement></permissions></fig>"
                     b"<table-wrap><table><tr><td>Separate third-party table</td></tr></table></table-wrap></body>")
        role, rendered, _ = parse_source(xml % component, row)
        self.assertEqual(role, "body")
        self.assertIn("Animal tracks appeared. Again.", rendered)
        for excluded in ("Nested exclusion", "Third-party caption", "Separate third-party table"):
            self.assertNotIn(excluded, rendered)
        closed = xml.replace(b'<license href="https://creativecommons.org/licenses/by/4.0/"/>',
                             b'<license license-type="closed"><license-p>All rights reserved. No reuse.'
                             b'</license-p></license>') % b"<body><p>Restricted main prose.</p></body>"
        for license_name in ("public-domain", "CC-BY-4.0"):
            with self.assertRaisesRegex(Held, "jats-license-unresolved"):
                parse_source(closed, dict(row, license=license_name))
        self.assertEqual(parse_source(closed, dict(row, license="documented-permission"))[0], "body")

    def test_lane_seal_and_complete_snapshot_tree(self):
        row = self.local("index", "雪地 preamble.\n\n<!-- pdf-p0042 -->\n\nSecond unique location.")
        manifest = self.manifest("inputs", row)
        lane, out = self.root / "stage.db", self.root / "merged"
        with sqlite3.connect(lane) as db:
            db.execute("CREATE TABLE unrelated (x TEXT)")
        db.close()
        before = lane.read_bytes()
        self.assertEqual(self.run_cli("collect", "--manifest", manifest, "--lane", lane)[0], 2)
        self.assertEqual(lane.read_bytes(), before)
        lane.unlink()
        self.assertEqual(self.run_cli("collect", "--manifest", manifest, "--lane", lane)[0], 0)
        self.assertEqual(self.run_cli("merge", "--lane", lane, "--out", out)[0], 0)
        for query, anchor in [("preamble", "<!-- text-para:0001 -->"), ("Second unique", "<!-- pdf-p0042 -->")]:
            self.assertEqual(self.run_cli("verify", "--out", out, "--query", query, "--expect-id", "index",
                                          "--expect-anchor", anchor)[0], 0)
        (out / "unexpected.md").write_text("extra", encoding="utf-8")
        self.assertEqual(self.run_cli("verify", "--out", out)[0], 49)
        (out / "unexpected.md").unlink()
        (out / "reference").rmdir()
        self.assertEqual(self.run_cli("merge", "--lane", lane, "--out", out)[0], 49)
        with sqlite3.connect(lane) as db:
            db.execute("DELETE FROM entries WHERE id = 'index'")
        db.close()
        self.assertEqual(self.run_cli("merge", "--lane", lane, "--out", self.root / "incomplete")[0], 2)

    def test_jats_article_rights_veto_reaches_the_merged_snapshot(self):
        rows = []
        for name, rights, license_name in (
            ("closed-statement", "<copyright-statement>All rights reserved. No reuse of this article text is permitted."
             "</copyright-statement>", "public-domain"),
            ("closed-license", '<license license-type="closed"><license-p>All rights reserved. No reuse.'
             '</license-p></license>', "public-domain"),
            ("closed-with-grant-url", '<copyright-statement>Reuse is not permitted.</copyright-statement>'
             '<license href="https://creativecommons.org/licenses/by/4.0/"/>', "CC-BY-4.0"),
            ("open-with-credit", '<copyright-statement>Copyright © the authors.</copyright-statement>'
             '<license href="https://creativecommons.org/licenses/by/4.0/"/>', "CC-BY-4.0"),
        ):
            xml = (f'<article><front><article-meta><article-id pub-id-type="doi">10.1234/{name}</article-id>'
                   f'<permissions>{rights}</permissions></article-meta></front>'
                   f'<body><p>Source text for {name}.</p></body></article>')
            rows.append(self.local(name, xml, "jats", doi=f"10.1234/{name}", license=license_name))
        manifest = self.manifest("rights", *rows)
        lane, out = self.root / "rights.db", self.root / "rights-merged"
        self.assertEqual(self.run_cli("collect", "--manifest", manifest, "--lane", lane)[0], 0)
        self.assertEqual(self.run_cli("merge", "--lane", lane, "--out", out)[0], 0)
        ledger = {row["id"]: row for row in json.loads((out / "batch.json").read_bytes())["rows"]}
        for key in ("closed-statement", "closed-license", "closed-with-grant-url"):
            self.assertEqual((ledger[key]["status"], ledger[key]["reason"]), ("held", "jats-license-unresolved"))
        self.assertEqual([path.name for path in (out / "corpus").iterdir()], ["open-with-credit.md"])

    def test_retrieval_finds_late_cue_and_merges_overlapping_manifest_ids(self):
        cue = "".join(f"00:{i:02}.000 --> 00:{i:02}.500\nShared token.\n\n" for i in range(50))
        row = self.local("same-id", "WEBVTT\n\n" + cue, "vtt")
        alternate = dict(row, title="Alternate contributor title")
        a, b = self.root / "a.db", self.root / "b.db"
        for lane, manifest in [(a, self.manifest("a", row)), (b, self.manifest("b", alternate))]:
            self.assertEqual(self.run_cli("collect", "--manifest", manifest, "--lane", lane)[0], 0)
        out = self.root / "late-cue"
        merge_code, merge_out, merge_error = self.run_cli("merge", "--lane", a, "--lane", b, "--out", out)
        self.assertEqual(merge_code, 0, (merge_out, merge_error))
        rows = json.loads((out / "batch.json").read_bytes())["rows"]
        self.assertEqual(sorted(row["status"] for row in rows), ["body", "duplicate"])
        winner = next(row["id"] for row in rows if row["status"] == "body")
        self.assertEqual(self.run_cli("verify", "--out", out, "--query", "Shared token", "--expect-id",
                                      winner, "--expect-anchor", "<!-- text-cue:0050 -->")[0], 0)

    def test_conflicting_redirect_versions_of_same_caption_asset_are_held(self):
        src = dict(status="body", language="en", format="vtt", asset_url="https://example.org/official.vtt",
                   text="test", license="public-domain")
        rows = [dict(src, id="first", resolved_asset_url="https://example.org/a.vtt", text_sha256="a"),
                dict(src, id="second", resolved_asset_url="https://example.org/b.vtt", text_sha256="b")]
        batch.adjudicate(rows)
        self.assertEqual([row["status"] for row in rows], ["conflict", "conflict"])

    def test_stream_header_veto_never_reads_media_or_redirect_body(self):
        reader = unittest.mock.Mock()
        transport = Transport.__new__(Transport)
        transport.pace = unittest.mock.MagicMock()
        seen = []

        @contextmanager
        def response(req, timeout):
            seen.append(req.full_url)
            headers = Message()
            if req.full_url.endswith("first.vtt"):
                headers["Location"] = "/second.vtt"
                headers["Content-Length"] = "4096"
                yield 302, headers, reader
            else:
                headers["Content-Type"] = "video/mp4"
                yield 200, headers, reader

        transport._stream_response = response
        result = transport.download_stream("https://example.org/first.vtt",
                                           accept_headers=lambda hdr: hdr.get("Content-Type") == "text/vtt")
        self.assertEqual(len(seen), 2)
        self.assertEqual(result.error, "response-type-rejected")
        reader.read.assert_not_called()

    def test_direct_download_rejects_ambiguous_headers_and_short_identity_stream(self):
        transport = Transport.__new__(Transport)
        transport.pace = unittest.mock.MagicMock()
        scenarios = (
            ([("Content-Type", "video/mp4")], "response-type-rejected"),
            ([("Content-Encoding", "identity"), ("Content-Encoding", "gzip")], "response-type-rejected"),
            ([("Content-Length", "22"), ("Content-Length", "500")], "response-type-rejected"),
            ([("Content-Encoding", "identity"), ("Content-Length", "500")], "network"),
        )
        for additions, reason in scenarios:
            with self.subTest(additions=additions):
                reader = unittest.mock.Mock(wraps=io.BytesIO(b"Rare heron observed.\n"))

                @contextmanager
                def response(req, timeout):
                    headers = Message()
                    headers["Content-Type"] = "text/plain"
                    for name, value in additions:
                        headers[name] = value
                    yield 200, headers, reader

                transport._stream_response = response
                with patch("transport.transport", return_value=transport), patch.object(batch, "public_url_validator", return_value=True):
                    body, receipt = batch.fetch_direct("https://example.org/source.txt", "txt")
                self.assertIsNone(body)
                self.assertEqual(receipt["reason"], reason)
                if reason == "response-type-rejected":
                    reader.read.assert_not_called()

    def test_sensitive_manifest_id_and_redirect_leave_no_coordinate_receipt(self):
        sensitive_id = "18t-wl-85611-11322"
        row = self.local("ordinary", "雪地 source.")
        original = self.manifest("unsafe-id", dict(row, id=sensitive_id))
        lane = self.root / "lane.db"
        result = self.run_cli("collect", "--manifest", original, "--lane", lane)
        self.assertEqual(result[0], 2)
        self.assertNotIn(sensitive_id, str(result))
        self.assertFalse(lane.exists())
        row.pop("filename")
        row.pop("sha256")
        row["asset_url"] = "https://example.org/start.txt"
        manifest = self.manifest("remote", row)
        transport = Transport.__new__(Transport)
        transport.pace = unittest.mock.MagicMock()
        destinations = ("https://18t-wl-85611-11322.example.org/next.txt", "/43.12345%C2%B0%20-52.12345%C2%B0.txt")
        for i, target in enumerate(destinations):
            seen = []
            reader = unittest.mock.Mock()

            @contextmanager
            def response(req, timeout):
                seen.append(req.full_url)
                headers = Message()
                headers["Location"] = target
                yield 302, headers, reader

            transport._stream_response = response
            lane = self.root / f"lane-{i}.db"
            with patch("transport.transport", return_value=transport), patch.object(batch, "public_url_validator", return_value=True):
                self.assertEqual(self.run_cli("collect", "--manifest", manifest, "--lane", lane,
                                              "--online", "--privacy", "published")[0], 0)
            self.assertEqual(seen, [row["asset_url"]])
            reader.read.assert_not_called()
            out = self.root / f"hold-{i}"
            self.assertEqual(self.run_cli("merge", "--lane", lane, "--out", out)[0], 0)
            ledger = (out / "batch.json").read_bytes()
            self.assertEqual(json.loads(ledger)["rows"], [{"id": row["id"], "status": "held",
                                                          "reason": "coordinate-review"}])
            for marker in (sensitive_id.encode(), b"43.12345"):
                self.assertNotIn(marker, ledger)
                self.assertNotIn(marker, lane.read_bytes())

    def test_snapshot_retries_windows_sharing_without_overwriting(self):
        target, stage = self.root / "output", self.root / "stage"
        error = PermissionError("simulated sharing lock")
        error.winerror = 5
        replace = batch.os.rename
        stage.mkdir()
        with patch.object(batch.os, "name", "nt"), patch.object(batch.time, "sleep") as delay, \
                patch.object(batch.os, "rename", side_effect=[error, None]) as move:
            batch.publish_snapshot(stage, target)
            self.assertEqual(move.call_count, 2)
            delay.assert_called_once_with(0.05)
        target.mkdir()
        with self.assertRaisesRegex(RuntimeError, "CAS 409"):
            batch.publish_snapshot(stage, target)
        self.assertIs(batch.os.rename, replace)


if __name__ == "__main__":
    unittest.main()
