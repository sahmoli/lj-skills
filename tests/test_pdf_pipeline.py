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
for name in ("_shared", "lj-search/scripts"):
    sys.path.insert(0, str(ROOT/name))
from pdf_facts import scan_stream
from pdf_to_md import complete_markdown, convert_one, _convert_task, extract_pages_docling


class PdfPipeline(unittest.TestCase):
    def test_download_limit_inclusive_and_eof_spans_chunks(self):
        raw = b"%PDF-" + b"a"*(65534-5) + b"%%EOF"
        sink = io.BytesIO()
        facts = scan_stream(io.BytesIO(raw), sink, len(raw))
        self.assertTrue(facts.eof and facts.magic)
        self.assertEqual(facts.sha256, hashlib.sha256(raw).hexdigest())
        self.assertEqual(raw, sink.getvalue())
        with self.assertRaises(ValueError):
            scan_stream(io.BytesIO(raw+b"x"), io.BytesIO(), len(raw))

    def test_truncated_page_is_regenerated_failed_rebuild_preserves_prior(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp)/"example.pdf"
            md = pdf.with_suffix(".md")
            pdf.write_bytes(b"source edition A")
            with patch("pdf_to_md.extract_pages_pymupdf", return_value=(["A","B"],"fixture",0)) as extractor:
                convert_one(pdf, {})
                original = md.read_bytes()
                self.assertTrue(complete_markdown(original, hashlib.sha256(pdf.read_bytes()).hexdigest()))
                self.assertEqual(convert_one(pdf,{})["status"],"skipped")
                md.write_bytes(original.split(b"<!-- pdf-p0002 -->")[0])
                self.assertEqual(convert_one(pdf,{})["status"],"converted")
                self.assertEqual(extractor.call_count, 2)
            pdf.write_bytes(b"source edition B")
            def replace_source(*args, **kw):
                pdf.write_bytes(b"source edition C")
                return ["changed"],"fixture",0
            with patch("pdf_to_md.extract_pages_pymupdf", side_effect=replace_source), self.assertRaises(RuntimeError):
                convert_one(pdf,{})
            self.assertEqual(original, md.read_bytes())

    def test_manifest_identity_and_acquisition_digest_are_not_optional_when_supplied(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "paper.pdf"
            pdf.write_bytes(b"replacement")
            metadata = {"slug": "paper", "doi": "10.9999/example"}
            with patch("pdf_to_md.extract_pages_pymupdf") as extractor:
                with self.assertRaisesRegex(RuntimeError, "409"):
                    convert_one(pdf, {**metadata, "sha256": "0" * 64})
                for status in ("verified-si", "verified-review", "needs-review", "rejected"):
                    with patch("verify_pdf.validate", return_value={"status": status}):
                        self.assertEqual(_convert_task((pdf, metadata, True))["status"], "failed")
                with patch("verify_pdf.validate", return_value={"status": "verified", "sha256": "0" * 64}):
                    self.assertEqual(_convert_task((pdf, metadata, True))["status"], "failed")
                with patch.dict("os.environ", {"LJ_DOCLING_ARTIFACTS": ""}):
                    with self.assertRaisesRegex(RuntimeError, "local"):
                        extract_pages_docling(pdf)
                extractor.assert_not_called()
            self.assertFalse(pdf.with_suffix(".md").exists())

    def test_changed_markdown_is_not_a_disposable_extract(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "source with spaces.pdf"
            md = pdf.with_suffix(".md")
            pdf.write_bytes(b"source")
            with patch("pdf_to_md.extract_pages_pymupdf", return_value=(["A", "B"], "fixture", 0)):
                convert_one(pdf, {})
                original = md.read_bytes()
                self.assertIn(b"(source%20with%20spaces.pdf#page=2)", original)
                annotated = original + b"\nMy interpretation.\n"
                md.write_bytes(annotated)
                for overwrite in (False, True):
                    with self.assertRaisesRegex(RuntimeError, "409"):
                        convert_one(pdf, {}, overwrite=overwrite)
                    self.assertEqual(md.read_bytes(), annotated)

    def test_concurrent_state_processes_preserve_both_dois(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)/"fetch-state.json"
            code = ("import sys,time;from pathlib import Path;sys.path.insert(0,sys.argv[1]);"
                    "from corpus_schema import FetchStateStore;"
                    "s=FetchStateStore(Path(sys.argv[2]));time.sleep(.1);s.update(sys.argv[3],'no_oa')")
            procs = [subprocess.Popen([sys.executable,"-B","-c",code,str(ROOT/"_shared"),str(state),key])
                     for key in ("doi1","doi2")]
            self.assertEqual([p.wait(timeout=12) for p in procs], [0,0])
            self.assertEqual(set(json.loads(state.read_bytes())["items"]), {"doi1","doi2"})
