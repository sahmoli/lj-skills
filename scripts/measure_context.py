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


def documents(revision):
    if revision is None:
        for path in sorted(ROOT.glob("lj-*/SKILL.md")):
            yield path.read_text("utf-8-sig")
        return
    rev = git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").strip()
    for name in git("ls-tree", "-r", "--name-only", rev).splitlines():
        if name.startswith("lj-") and name.count("/") == 1 and name.endswith("/SKILL.md"):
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
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args()
    sys.addaudithook(offline)
    try:
        import tiktoken
        encoding = tiktoken.get_encoding("o200k_base")
    except (ImportError, OSError, ValueError):
        parser.error("install the optional tiktoken dependency and cache o200k_base before offline measurement")
    try:
        current = measure(documents(None), encoding, args.details)
        report = {"encoding": encoding.name, "current": current}
        if args.baseline:
            prior = measure(documents(args.baseline), encoding, args.details)
            report.update(baseline=prior, reduction_percent={
                k: round(100 * (1 - current[k] / prior[k]), 2) if prior[k] else None
                for k in ("discovery", "body")
            })
    except ImportError:
        parser.error("install optional PyYAML to parse historical descriptions")
    except (ValueError, subprocess.CalledProcessError, OSError):
        parser.error("invalid or unavailable baseline or skill files")
    print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
