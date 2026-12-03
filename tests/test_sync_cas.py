"""Offline regression coverage for the three workbench writers and Hub note routing."""
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sync = runpy.run_path(str(ROOT / "lj-sync/scripts/sync_workbench.py"))
notes = runpy.run_path(str(ROOT / "_shared/save_note.py"))


class HubCAS(unittest.TestCase):
    def test_all_targets_preserve_concurrent_human_edits(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            inbox = root / "00_inbox"
            inbox.mkdir()
            for path, update, args in (
                (root / "STATUS.md", "update_status_md", ["decision"]),
                (root / "TASKS.md", "append_task_dedup", ["sample", "task"]),
                (inbox / "agy-sync-queue.md", "stage_unconfirmed", ["sample", "idea"]),
            ):
                with self.subTest(target=path.name):
                    path.write_bytes(b"original")
                    expected = sync["sha256_file"](path)
                    path.write_bytes(b"human revision")
                    target = root if update == "stage_unconfirmed" else path
                    with self.assertRaisesRegex(RuntimeError, "409"):
                        sync[update](target, *args, expected_sha=expected)
                    self.assertEqual(path.read_bytes(), b"human revision")
                    sync[update](target, *args)
                    self.assertIn(b"human revision", path.read_bytes())

    def test_nested_project_and_explicit_note_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            project = root / "30_work/research/_incubate/different-slug"
            project.mkdir(parents=True)
            (root / "00_inbox").mkdir()
            status = project / "STATUS.md"
            status.write_text("---\nproject_id: sample\n---\n", encoding="utf-8")
            self.assertEqual(sync["status_for"](root, "sample", None), status)
            with self.assertRaises(RuntimeError):
                sync["status_for"](root, "unknown", None)
            with patch.dict(os.environ, {"LJ_WORKBENCH_DIR": str(root)}):
                with self.assertRaisesRegex(ValueError, "explicit"):
                    notes["default_directory"]()
