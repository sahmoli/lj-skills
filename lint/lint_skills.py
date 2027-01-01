"""Portable entry points, resource closure and routing evaluation fixtures."""
from __future__ import annotations

import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from checks import FAIL, Finding


def _entries(root):
    return {p.parent.name: p for p in root.glob("lj-*/SKILL.md")}


def _fail(code, path, text):
    return Finding(FAIL, code, str(path), text)


def validate_skills(suite):
    root = Path(suite).resolve()
    entries = _entries(root)
    issues = []
    try:
        inventory = json.loads((root / "config/skill-inventory.json").read_bytes())
        core, full = (inventory["profiles"][p] for p in ("core", "full"))
        optional = set(inventory["optional"])
        if (not core or set(core) & optional or set(core) | optional != set(full)
                or len(core) != len(set(core)) or len(full) != len(set(full)) or set(full) != set(entries)):
            issues.append(_fail("skill.inventory", "config", "profiles and entry points disagree"))
        catalog = json.loads((root / "_lj/recipes.json").read_bytes())
        if set(catalog["ops"].values()) != set(entries):
            issues.append(_fail("route.owners", "_lj", "operation owners disagree with inventory"))
        for alias, op in catalog["aliases"].items():
            owner = catalog["ops"].get(op)
            if (alias in entries and owner != alias) or owner is None:
                issues.append(_fail("route.alias", alias, "ambiguous or unresolved alias"))
        owners_path = root / "config/decision-owners.json"
        if owners_path.is_file():
            registry = json.loads(owners_path.read_bytes())
            if registry.get("ops") != catalog["ops"]:
                issues.append(_fail("route.owners", "config/decision-owners.json", "decision-owners ops disagree with recipes.json"))
            if registry.get("profiles", {}).get("full") != full or set(registry.get("profiles", {}).get("core", [])) != set(core):
                issues.append(_fail("skill.inventory", "config/decision-owners.json", "decision-owners profiles disagree with skill-inventory.json"))
            clustered = [s for cluster in registry.get("human_clusters", {}).values() for s in cluster.get("skills", [])]
            if len(clustered) != len(set(clustered)) or set(clustered) != set(full):
                issues.append(_fail("skill.inventory", "config/decision-owners.json", "human_clusters must partition profiles.full without duplicates"))
        for recipe, steps in catalog["recipes"].items():
            seen = set()
            for node in steps:
                if (node["id"] in seen or node["op"] not in catalog["ops"]
                        or not set(node["after"]) <= seen):
                    issues.append(_fail("recipe.order", recipe, "invalid owner, duplicate or forward edge"))
                for choice in node.get("choices", ()):
                    if choice not in catalog["ops"]:
                        issues.append(_fail("recipe.choice", recipe, f"unresolved choice {choice!r}"))
                seen.add(node["id"])
    except (KeyError, OSError, TypeError, ValueError) as error:
        return [_fail("skill.inventory", "config", str(error))]
    for name, path in entries.items():
        # The public subset is literal names and JSON-quoted descriptions, both valid YAML.
        text = path.read_text(encoding="utf-8")
        try:
            _, meta, body = text.split("---", 2)
            fields = dict(line.split(": ", 1) for line in meta.strip().splitlines())
            description = json.loads(fields["description"])
            if (not text.startswith("---\n") or fields["name"] != name or not re.fullmatch(r"lj-[a-z0-9-]+", name)
                    or set(fields) != {"name", "description"} or len(meta.strip().splitlines()) != 2
                    or not isinstance(description, str) or not description.strip() or not body.strip()):
                raise ValueError("inconsistent entry")
        except (ValueError, KeyError):
            issues.append(_fail("skill.metadata", name, "invalid trigger, name or body"))
    for path in [*entries.values(), *root.glob("lj-*/references/**/*.md"), *root.glob("_lj/*.md"),
                 *root.glob("workflows/*.md"), *root.glob("templates/**/*.md"), root / "README.md"]:
        if not path.is_file():
            continue
        for target in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            url = urlsplit(target)
            if url.scheme or not url.path:
                continue
            destination = (path.parent / unquote(url.path)).resolve()
            if not destination.is_relative_to(root) or not destination.exists():
                issues.append(_fail("skill.link", path.relative_to(root), f"missing resource {target}"))
            elif path.relative_to(root).parts[0] in core and destination.relative_to(root).parts[0] in optional:
                issues.append(_fail("skill.profile", path.relative_to(root), f"optional resource in core {target}"))
    return issues


def validate_routing_contracts(suite):
    root = Path(suite)
    try:
        cases = json.loads((root / "evals/routing-cases.json").read_bytes())
    except (OSError, ValueError) as error:
        return [_fail("routing.cases", "evals", str(error))]
    issues, seen = [], set()
    if set(cases) != set(_entries(root)):
        issues.append(_fail("routing.inventory", "evals", "fixture coverage differs from installed owners"))
    for owner, groups in cases.items():
        for kind in ("positive", "negative", "ambiguous"):
            examples = groups.get(kind)
            if not isinstance(examples, list) or not examples:
                issues.append(_fail("routing.missing", owner, kind))
                continue
            for prompt in examples:
                key = prompt.strip().casefold() if isinstance(prompt, str) else ""
                if not key or key in seen:
                    issues.append(_fail("routing.example", owner, "blank or repeated example"))
                seen.add(key)
    return issues
