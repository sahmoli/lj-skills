import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


SUITE = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("lj_installer", SUITE / "scripts/install_skills.py")
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


class InstallProfileTests(unittest.TestCase):
    def run_cli(self, script, *args, cwd, expected=0):
        result = subprocess.run([sys.executable, "-I", "-S", "-B", str(script), *map(str, args)],
                                capture_output=True, text=True, encoding="utf-8", cwd=cwd, timeout=45)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def assert_local_links_resolve(self, dest):
        markdown = (
            list(dest.glob("lj-*/SKILL.md"))
            + list(dest.glob("lj-*/references/**/*.md"))
            + list((dest / "templates").glob("*.md"))
        )
        for document in markdown:
            text = document.read_text(encoding="utf-8")
            for raw in re.findall(r"\]\(([^)]+)\)", text):
                target = raw.split("#", 1)[0]
                if not target or "://" in target or target.startswith("#"):
                    continue
                self.assertTrue((document.parent / target).exists(),
                                f"broken installed link in {document}: {raw}")

    def test_inventory_profiles_are_exact_and_self_contained(self):
        data = installer.inventory()
        self.assertEqual(len(data["profiles"]["core"]), 12)
        self.assertEqual(len(data["profiles"]["full"]), 16)
        self.assertEqual(set(data["profiles"]["full"]),
                         set(data["profiles"]["core"]) | set(data["optional"]))
        self.assertNotIn("legacy", data["profiles"])
        with self.assertRaises(ValueError):
            installer.selected_names(data, "legacy", [])

    def test_core_copy_has_self_contained_entrypoints_and_templates(self):
        data = installer.inventory()
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "skills"
            installer.install_dest(dest, data["profiles"]["core"], "copy", False, False, data)
            entries = sorted(path.parent.name for path in dest.glob("lj-*/SKILL.md"))
            self.assertEqual(entries, sorted(data["profiles"]["core"]))
            for reference in ("funder-lenses.md", "evidence-bank-schema.md", "submission-checks.md"):
                self.assertTrue((dest / "lj-grant" / "references" / reference).is_file())
            self.assertTrue((dest / "lj-question/references/question-engine.md").is_file())
            self.assertTrue((dest / "lj-question/references/roam-engine.md").is_file())
            self.assertTrue((dest / "lj-search/scripts/discover_sources.py").is_file())
            self.assertTrue((dest / "lj-fetch/scripts/fetch_oa.py").is_file())
            self.assertFalse((dest / "lj-search/scripts/fetch_oa.py").exists())
            self.assertTrue((dest / "lj-fetch/SKILL.md").is_file())
            self.assertFalse((dest / "lj-capture").exists())
            self.assertTrue((dest / "_lj/lj.py").is_file())
            self.assertTrue((dest / "lj-fetch/scripts/pdf_to_md.py").is_file())
            self.assertTrue((dest / "lj-analyze/scripts/validate_analysis.py").is_file())
            self.assertTrue((dest / "lj-read/references/paper-engine.md").is_file())
            self.assertFalse((dest / "lj-ask").exists())
            self.assertFalse((dest / "lj-wiki").exists())
            self.assertFalse((dest / "lj-annotate").exists())
            self.assertTrue((dest / "templates/delegation.md").is_file())
            self.assertTrue((dest / "templates/references/delegation-brief.md").is_file())
            self.assertTrue((dest / "_lj/recipes.json").is_file())

    def test_profile_switch_and_uninstall_preserve_unknown_files(self):
        data = installer.inventory()
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "skills"
            installer.install_dest(dest, data["profiles"]["core"], "copy", False, False, data)
            unknown = dest / "unrelated.txt"
            unknown.write_text("keep", encoding="utf-8")
            installer.install_dest(dest, data["profiles"]["full"], "copy", False, False, data)
            self.assertEqual(len(list(dest.glob("lj-*/SKILL.md"))), len(data["profiles"]["full"]))
            self.assertTrue((dest / "lj-concept/scripts/validate_foundations.py").is_file())
            installer.install_dest(dest, [], "copy", True, False, data)
            self.assertEqual(unknown.read_text(encoding="utf-8"), "keep")
            self.assertEqual(list(dest.glob("lj-*")), [])

    def test_pycache_does_not_falsely_flag_modified_managed_copy(self):
        data = installer.inventory()
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "skills"
            installer.install_dest(dest, data["profiles"]["core"], "copy", False, False, data)
            cache_dir = dest / "lj-analyze" / "scripts" / "__pycache__"
            cache_dir.mkdir(parents=True, exist_ok=True)
            (cache_dir / "validate_manifest.cpython-312.pyc").write_bytes(b"bytecode")
            installer.install_dest(dest, data["profiles"]["full"], "copy", False, False, data)
            self.assertEqual(len(list(dest.glob("lj-*/SKILL.md"))), len(data["profiles"]["full"]))

    def test_modified_managed_copy_is_not_overwritten(self):
        data = installer.inventory()
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "skills"
            installer.install_dest(dest, data["profiles"]["core"], "copy", False, False, data)
            (dest / "lj-question/user-note.txt").write_text("mine", encoding="utf-8")
            fetch_marker = dest / "lj-search/SKILL.md"
            with self.assertRaisesRegex(RuntimeError, "modified managed directory"):
                installer.install_dest(dest, data["profiles"]["full"], "copy", False, False, data)
            self.assertTrue(fetch_marker.is_file(), "preflight must fail before any mutation")

    def test_refresh_updates_selected_directories_and_preserves_other_copies(self):
        data = installer.inventory()
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "skills"
            installer.install_dest(dest, data["profiles"]["full"], "copy", False, False, data)
            local_edit = dest / "lj-question/user-note.txt"
            local_edit.write_text("keep my edit", encoding="utf-8")
            workflow = dest / "workflows/02-wide-search-to-synthesis.md"
            workflow.write_text("previous managed version", encoding="utf-8")
            state = installer.read_state(dest)["managed"]
            state["workflows"]["digest"] = installer.tree_digest(workflow.parent)
            (dest / installer.STATE_NAME).write_text(
                json.dumps({"schema_version": 1, "managed": state}), encoding="utf-8")
            installer.install_dest(dest, data["profiles"]["core"], "copy", False, False,
                                   data, only=["workflows"])
            self.assertEqual(workflow.read_bytes(), (SUITE / "workflows" / workflow.name).read_bytes())
            self.assertEqual(local_edit.read_text(encoding="utf-8"), "keep my edit")
            self.assertTrue((dest / "lj-search/SKILL.md").is_file())
            self.assertEqual(installer.read_state(dest)["managed"]["lj-question"], state["lj-question"])
            with self.assertRaisesRegex(RuntimeError, "modified managed directory"):
                installer.install_dest(dest, data["profiles"]["core"], "copy", False, False,
                                       data, only=["lj-question"])

    def test_partial_refresh_refuses_pre_split_core_and_complete_upgrade_recovers(self):
        legacy_inventory = {
            "profiles": {"core": ["lj-search"], "full": ["lj-search"]},
            "shared": ["_shared"],
            "resource_closure": {"lj-search": ["lj-fetch/scripts"]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_source, dest = root / "legacy", root / "skills"
            old_files = {
                "lj-search/SKILL.md": "---\nname: lj-search\n---\n",
                "lj-search/scripts/discover_sources.py": "import provider_tools\n",
                "lj-search/scripts/provider_tools.py": "# pre-split provider\n",
                "lj-search/scripts/fetch_oa.py": "print('pre-split acquisition')\n",
                "lj-fetch/scripts/fetch_oa.py": (
                    "from pathlib import Path\nimport runpy\n"
                    "runpy.run_path(str(Path(__file__).parents[2] / 'lj-search/scripts/fetch_oa.py'))\n"
                ),
                "_shared/transport.py": "# pre-split transport\n",
            }
            for relative, content in old_files.items():
                path = old_source / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            with mock.patch.object(installer, "ROOT", old_source):
                installer.install_dest(dest, ["lj-search"], "copy", False, False, legacy_inventory)

            state = installer.read_state(dest)
            self.assertEqual(state["managed"]["lj-fetch"]["mode"], "resource")
            self.assertFalse((dest / "_shared/provider_tools.py").exists())
            before = installer.tree_digest(dest)
            cli = SUITE / "scripts/install_skills.py"
            for flags in ([], ["--dry-run"], ["--only", "_shared", "--only", "lj-fetch"]):
                with self.subTest(flags=flags):
                    failed = self.run_cli(cli, "copy", "--only", "lj-search", "--dest", dest,
                                          *flags, cwd=tmp, expected=1)
                    self.assertIn("--profile core", failed.stderr)
                    self.assertIn("--profile full", failed.stderr)
                    self.assertEqual(installer.tree_digest(dest), before)
            self.run_cli(dest / "lj-fetch/scripts/fetch_oa.py", cwd=tmp)

            self.run_cli(cli, "copy", "--profile", "core", "--dest", dest, cwd=tmp)
            self.assertTrue((dest / "_shared/provider_tools.py").is_file())
            self.assertFalse((dest / "lj-search/scripts/fetch_oa.py").exists())
            self.assertTrue((dest / "lj-fetch/SKILL.md").is_file())
            for relative in ("lj-search/scripts/discover_sources.py", "lj-fetch/scripts/fetch_oa.py"):
                self.run_cli(dest / relative, "--help", cwd=tmp)
            self.run_cli(cli, "copy", "--only", "lj-search", "--dest", dest, cwd=tmp)

    def test_retired_managed_directories_are_pruned_cleanly(self):
        data = installer.inventory()
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "skills"
            installer.install_dest(dest, data["profiles"]["core"], "copy", False, False, data)
            retired = dest / "lj-wiki"
            retired.mkdir()
            (retired / "SKILL.md").write_text("old", encoding="utf-8")
            state_path = dest / installer.STATE_NAME
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["managed"]["lj-wiki"] = {
                "mode": "copy",
                "source": str(SUITE / "lj-wiki"),
                "digest": installer.tree_digest(retired),
            }
            state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
            installer.install_dest(dest, data["profiles"]["full"], "copy", False, False, data)
            self.assertFalse(retired.exists())

    def test_upgrade_removes_old_triggers_keeps_commands_and_relinquishes_private_extension(self):
        data = installer.inventory()
        legacy = {"lj-design": "validate_design_spec", "lj-journal": "check_guideline_pdf"}
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "skills"
            managed = {}
            for name in (*legacy, "lj-fetch", "lj-workflow", "lj-sync"):
                directory = dest / name
                directory.mkdir(parents=True)
                (directory / "SKILL.md").write_bytes(b"old")
                managed[name] = {"mode": "copy", "digest": installer.tree_digest(directory)}
            (dest / installer.STATE_NAME).write_text(json.dumps({"schema_version": 1, "managed": managed}))
            private = dest / "lj-sync/SKILL.md"
            private.write_bytes(b"local-only")
            protected = dest / "lj-journal/SKILL.md"
            protected.write_bytes(b"manually edited")
            with self.assertRaises(RuntimeError):
                installer.install_dest(dest, data["profiles"]["core"], "copy", False, False, data)
            self.assertEqual(protected.read_bytes(), b"manually edited")
            self.assertTrue((dest / "lj-workflow/SKILL.md").is_file())
            self.assertFalse((dest / "_lj").exists())
            protected.write_bytes(b"old")
            installer.install_dest(dest, data["profiles"]["core"], "copy", False, False, data)
            self.assertNotIn("lj-sync", installer.read_state(dest)["managed"])
            self.assertFalse((dest / "lj-workflow").exists())
            self.assertIn(b"name: lj-fetch", (dest / "lj-fetch/SKILL.md").read_bytes())
            for name, script in legacy.items():
                self.assertFalse((dest / name / "SKILL.md").exists())
                subprocess.run([sys.executable, "-I", "-B", dest / name / "scripts" / (script + ".py"), "--help"],
                               check=True, cwd=tmp, capture_output=True)
            installer.install_dest(dest, [], "copy", True, False, data)
            self.assertEqual(private.read_bytes(), b"local-only")

    def test_adopt_existing_accepts_exact_repo_link_and_rejects_foreign_link(self):
        data = installer.inventory()
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "skills"
            dest.mkdir()
            installer.create_link(SUITE / "lj-question", dest / "lj-question")
            installer.create_link(SUITE / "templates", dest / "templates")
            installer.install_dest(dest, data["profiles"]["core"], "link", False, False,
                                   data, adopt_existing=True)
            state = json.loads((dest / installer.STATE_NAME).read_text(encoding="utf-8"))
            self.assertIn("lj-question", state["managed"])
            self.assertIn("templates", state["managed"])
            self.assertTrue(installer.is_reparse(dest / "templates"))
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "skills"
            foreign = Path(temp) / "foreign"
            dest.mkdir()
            foreign.mkdir()
            installer.create_link(foreign, dest / "lj-question")
            with self.assertRaisesRegex(RuntimeError, "unknown target"):
                installer.install_dest(dest, data["profiles"]["core"], "link", False, False,
                                       data, adopt_existing=True)

    def test_state_cannot_escape_destination(self):
        data = installer.inventory()
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "skills"
            dest.mkdir()
            (dest / installer.STATE_NAME).write_text(
                json.dumps({"schema_version": 1, "managed": {"../escape": {"mode": "copy"}}}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "unsafe managed name"):
                installer.install_dest(dest, data["profiles"]["core"], "copy", False, False, data)

    def test_all_profiles_have_closed_local_links(self):
        data = installer.inventory()
        for profile in ("core", "full"):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as temp:
                dest = Path(temp) / "skills"
                installer.install_dest(dest, data["profiles"][profile], "copy", False, False, data)
                self.assert_local_links_resolve(dest)

    def test_cli_install_search_only_on_bare_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "skills"
            self.run_cli(SUITE / "scripts/install_skills.py", "copy", "--only", "lj-search", "--dest", dest, cwd=tmp)
            self.assertEqual({p.name for p in dest.glob("lj-*")}, {"lj-search"})
            entrypoints = dest / "lj-search/scripts"
            scripts = {"analyze_landscape", "discover_sources", "lineage_focus",
                       "multi_frame", "run_local_seeds", "semantic_screen"}
            self.assertEqual({p.stem for p in entrypoints.glob("*.py")}, scripts)
            self.assert_local_links_resolve(dest)
            for script in scripts:
                self.run_cli(entrypoints / f"{script}.py", "--help", cwd=tmp)

            (dest / "_shared/corpus_index.py").write_text("CORPUS_DB_NAME = 'corpus-fts-v2.sqlite'\n",
                                                       encoding="utf-8")
            state = installer.read_state(dest)
            state["managed"]["_shared"]["digest"] = installer.tree_digest(dest / "_shared")
            (dest / installer.STATE_NAME).write_text(json.dumps(state), encoding="utf-8")
            before = installer.tree_digest(dest)
            failed = self.run_cli(SUITE / "scripts/install_skills.py", "copy", "--only", "lj-search",
                                  "--dest", dest, cwd=tmp, expected=1)
            self.assertIn("--profile core", failed.stderr)
            self.assertEqual(installer.tree_digest(dest), before)

    def test_cli_install_core_with_missing_optional_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "skills"
            self.run_cli(SUITE / "scripts/install_skills.py", "copy", "--profile", "core", "--dest", dest, cwd=tmp)
            self.assertFalse((dest / "lj-capture").exists())
            entrypoints = dest / "lj-fetch/scripts"
            scripts = {"fetch_oa", "fetch_text_batch", "book_leads", "pdf_to_md", "verify_pdf", "ingest_local"}
            helpers = {"acquisition_policy", "attempt_ledger", "oa_assets", "retrieval_leads",
                       "text_batch_formats", "wayback_cdx"}
            self.assertEqual({p.stem for p in entrypoints.glob("*.py")},
                             scripts | helpers | {"fetch_web", "fetch_audio"})
            for script in scripts:
                self.run_cli(entrypoints / f"{script}.py", "--help", cwd=tmp)
            for mode in ("copy", "link"):
                with self.subTest(mode=mode):
                    if mode == "link":
                        self.run_cli(SUITE / "scripts/install_skills.py", mode, "--profile", "core", "--dest", dest, cwd=tmp)
                    for script in ("fetch_web.py", "fetch_audio.py"):
                        result = self.run_cli(entrypoints / script, "--help", cwd=tmp, expected=1)
                        self.assertIn("--optional lj-capture", result.stderr)
                        self.assertNotIn("Traceback", result.stderr)

    def test_cli_install_full_or_explicit_capture(self):
        profiles = [("--profile", "full"), ("--profile", "core", "--optional", "lj-capture")]
        for profile in profiles:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / "skills"
                self.run_cli(SUITE / "scripts/install_skills.py", "copy", *profile, "--dest", dest, cwd=tmp)
                self.assertTrue((dest / "lj-capture/SKILL.md").is_file())
                self.assertEqual({p.name for p in (dest / "lj-capture/scripts").glob("*.py")},
                                 {"fetch_web.py", "fetch_audio.py"})
                for skill in ("lj-capture", "lj-fetch"):
                    for script in ("fetch_web.py", "fetch_audio.py"):
                        self.run_cli(dest / skill / "scripts" / script, "--help", cwd=tmp)

    def test_main_auto_detects_antigravity_skills_dir(self):
        import os
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            missing_claude = root / "missing-claude" / "skills"
            missing_codex = root / "missing-codex" / "skills"
            agy_parent = root / "gemini-config"
            agy_parent.mkdir()
            agy_skills = agy_parent / "skills"
            env = {
                "CLAUDE_SKILLS_DIR": str(missing_claude),
                "CODEX_SKILLS_DIR": str(missing_codex),
                "OPENCODE_SKILLS_DIR": str(root / "missing-other" / "skills"),
                "ANTIGRAVITY_SKILLS_DIR": str(agy_skills),
            }
            with mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(installer, "install_dest") as install_mock:
                rc = installer.main(["copy", "--profile", "core", "--dry-run"])
            self.assertEqual(rc, 0)
            install_mock.assert_called_once()
            self.assertEqual(install_mock.call_args.args[0], agy_skills.resolve())


if __name__ == "__main__":
    unittest.main()
