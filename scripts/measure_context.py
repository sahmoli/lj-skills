#!/usr/bin/env python3
"""Measure static skill text with an already cached tokenizer. No provider calls."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.DEVNULL).decode("utf-8")


def inventory_at(revision=None):
    if revision is None:
        return json.loads((ROOT / "config" / "skill-inventory.json").read_text("utf-8"))
    return json.loads(git("show", revision + ":config/skill-inventory.json"))


def documents(revision, names=None, host_roots=None):
    if host_roots:
        seen = set()
        for root in host_roots:
            for path in sorted(root.glob("lj-*/SKILL.md")):
                text = path.read_text("utf-8-sig").replace("\r\n", "\n")
                header = text[4:].split("\n---\n", 1)[0] if text.startswith("---\n") else ""
                import yaml
                name = (yaml.safe_load(header) or {}).get("name")
                if name and name not in seen:
                    seen.add(name)
                    yield text
        return
    if revision is None:
        for path in sorted(ROOT.glob("lj-*/SKILL.md")):
            if names is None or path.parent.name in names:
                yield path.read_text("utf-8-sig")
        return
    rev = git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").strip()
    for name in git("ls-tree", "-r", "--name-only", rev).splitlines():
        if name.startswith("lj-") and name.count("/") == 1 and name.endswith("/SKILL.md"):
            if names is None or name.split("/", 1)[0] in names:
                yield git("show", rev + ":" + name)


def measure(sources, encoding, details=False):
    import yaml

    rows = {}
    for text in sources:
        raw = text.removeprefix("\ufeff").replace("\r\n", "\n")
        if not raw.startswith("---\n"):
            raise ValueError("missing frontmatter")
        header, body = raw[4:].split("\n---\n", 1)
        fields = yaml.safe_load(header)
        name = fields["name"]
        if name in rows:
            raise ValueError("duplicate skill name")
        rows[name] = {
            "discovery": len(encoding.encode_ordinary(name + "\n" + fields["description"])),
            "body": len(encoding.encode_ordinary(body.strip())),
        }
    if not rows:
        raise ValueError("no public SKILL.md files")
    result = {"entries": len(rows), **{k: sum(v[k] for v in rows.values()) for k in ("discovery", "body")}}
    if details:
        result["skills"] = rows
    return result


def offline(event, _args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise PermissionError("this tool requires a locally cached tokenizer")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", help="Git revision with earlier public skills")
    parser.add_argument("--profile", choices=("core", "full", "all", "host"), default="all")
    parser.add_argument("--host-root", action="append", type=Path,
                        help="mounted host skills root, repeat for host profile")
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args()
    sys.addaudithook(offline)
    try:
        import tiktoken
        encoding = tiktoken.get_encoding("o200k_base")
    except (ImportError, OSError, ValueError):
        parser.error("install the optional tiktoken dependency and cache o200k_base before offline measurement")
    try:
        names = None if args.profile in {"all", "host"} else set(inventory_at(None)["profiles"][args.profile])
        host_roots = args.host_root if args.profile == "host" else None
        if args.profile == "host" and not host_roots:
            parser.error("--profile host requires at least one --host-root")
        current = measure(documents(None, names=names, host_roots=host_roots), encoding, args.details)
        report = {"encoding": encoding.name, "current": current}
        if args.baseline:
            baseline_names = None if args.profile in {"all", "host"} else set(inventory_at(args.baseline)["profiles"][args.profile])
            prior = measure(documents(args.baseline, names=baseline_names), encoding, args.details)
            report.update(
                baseline=prior,
                delta_percent={
                    k: round(100 * (current[k] - prior[k]) / prior[k], 2) if prior[k] else None
                    for k in ("discovery", "body")
                },
                reduction_percent={
                    k: round(100 * (1 - current[k] / prior[k]), 2) if prior[k] else None
                    for k in ("discovery", "body")
                },
            )
    except ImportError:
        parser.error("install optional PyYAML to parse historical descriptions")
    except (ValueError, subprocess.CalledProcessError, OSError):
        parser.error("invalid or unavailable baseline or skill files")
    print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
