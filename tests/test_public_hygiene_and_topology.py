from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "config" / "skill-inventory.json"
REGISTRY = ROOT / "config" / "decision-owners.json"
RECIPES = ROOT / "_lj" / "recipes.json"


class PublicHygieneAndTopologyTests(unittest.TestCase):
    def test_machine_sources_are_closed(self):
        inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
        registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
        recipes = json.loads(RECIPES.read_text(encoding="utf-8"))
        self.assertEqual(inventory["profiles"]["core"], registry["profiles"]["core"])
        self.assertEqual(inventory["profiles"]["full"], registry["profiles"]["full"])
        self.assertEqual(set(inventory["optional"]), set(registry["profiles"]["optional"]))
        self.assertEqual(
            set(registry["profiles"]["core"]) | set(registry["profiles"]["optional"]),
            set(registry["profiles"]["full"]),
        )
        self.assertEqual(registry["ops"], recipes["ops"])
        for owner in registry["ops"].values():
            self.assertIn(owner, registry["profiles"]["full"])
        for alias, target in recipes["aliases"].items():
            self.assertTrue(target in recipes["ops"] or target in registry["profiles"]["full"], alias)
        for skill, paths in inventory["resource_closure"].items():
            for resource in paths:
                self.assertTrue((ROOT / resource).exists(), (skill, resource))
        clustered = [
            skill
            for cluster in registry["human_clusters"].values()
            for skill in cluster.get("skills", [])
        ]
        self.assertEqual(len(clustered), len(set(clustered)), "duplicate skill in human_clusters")
        self.assertEqual(set(clustered), set(registry["profiles"]["full"]))
        self.assertEqual(registry["human_clusters"]["evidence"]["skills"], ["lj-read", "lj-synthesis"])
        self.assertIn("lj-review", registry["human_clusters"]["review"]["skills"])
        self.assertIn("lj-panel", registry["human_clusters"]["review"]["skills"])
        self.assertNotIn("lj-grant", registry["human_clusters"]["review"]["skills"])
        self.assertEqual(registry["human_clusters"]["grant_nsfc"]["skills"], ["lj-grant"])
        self.assertNotIsInstance(
            registry.get("extension_slots", {}).get("private_overlays"),
            list,
            "public decision-owners.json must not hardcode private overlay skill lists",
        )

    def test_public_text_has_no_local_path_or_private_route_leak(self):
        path_re = re.compile(
            r"(?i)(?:[A-Z]:[\\/]Users[\\/]|[A-Z]:[\\/]hub(?:[\\/]|$)|[A-Z]:[\\/]private-vault|[A-Z]:[\\/]tools[\\/]|[A-Z]:[\\/]workspaces[\\/])"
        )
        zlib_re = re.compile(r"(?i)z[- ]?library")
        model_re = re.compile(
            r"(?i)(?:GPT-6(?:\.\d+)?-Astra|Gemini[- ]4[- ](?:Carbon|Helium|Neon)|GPT-6\.2-Sol|AGY\s+(?:Carbon|Opus)|run-panel\.ps1|(?:Claude|GPT|Gemini|AGY)[-\s]+(?:Astra|Carbon|Opus|Helium|Neon|Sol)|\bAstra\b)"
        )
        personal_re = re.compile(r"仅\s*Juan\s*可写|Juan\s+Lock")
        allowed_deny = {Path("lj-fetch/scripts/fetch_oa.py"), Path("_shared/url_policy.py")}
        allowed_model_legacy = {Path("evals/astra-cases.example.json"), Path("evals/README.md")}
        failures = []
        for path in ROOT.rglob("*"):
            if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
                continue
            if path.suffix.lower() not in {".md", ".py", ".json", ".yaml", ".yml", ".toml"}:
                continue
            rel = path.relative_to(ROOT)
            if rel == Path("tests/test_public_hygiene_and_topology.py"):
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if path_re.search(text):
                failures.append(f"local-path:{rel}")
            if zlib_re.search(text) and rel not in allowed_deny:
                failures.append(f"z-library:{rel}")
            if model_re.search(text) and rel not in allowed_model_legacy:
                failures.append(f"private-model:{rel}")
            if personal_re.search(text):
                failures.append(f"personal-lock:{rel}")
        self.assertEqual(failures, [], "public hygiene failures: " + ", ".join(failures))


if __name__ == "__main__":
    unittest.main()
