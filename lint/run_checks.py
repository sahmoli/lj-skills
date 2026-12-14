#!/usr/bin/env python3
"""Run structural, portability and behavioral fixture checks offline."""
import glob
import os
import pathlib
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
SUITE = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from checks import FAIL, WARN, Finding  # noqa: E402
from lint_concept import lint_concept   # noqa: E402
from lint_journal import lint_journal   # noqa: E402
from lint_skills import validate_routing_contracts, validate_skills  # noqa: E402

DEFAULT_CONCEPTS = os.environ.get("LJ_WIKI_NOTES_DIR", "")
FIXTURES = os.path.join(SUITE, "tests", "fixtures")

# Advisory phrase audit across the 16 active repo directories (15 atomic skills + lj-workflow).
PUBLIC_HYGIENE_PATTERNS = [
    ("hygiene.win_drive_path", re.compile(r"(?<![A-Za-z])[A-Za-z]:[/\\](?:Users|workspaces|tools|hub|Program Files)", re.I)),
    ("hygiene.unix_home_path", re.compile(r"(?:/Users/|/home/)[A-Za-z0-9._-]+/")),
    ("hygiene.dotdir_bin", re.compile(r"~/\.[a-z0-9_-]+/bin/", re.I)),
    ("hygiene.local_venv", re.compile(r"\blint-venv\b")),
]


def _load_extra_hygiene_patterns():
    extra = []
    deny_path = os.environ.get("LJ_HYGIENE_DENYLIST", "").strip()
    if deny_path and os.path.isfile(deny_path):
        with open(deny_path, encoding="utf-8") as fh:
            for idx, line in enumerate(fh, 1):
                pat = line.strip()
                if pat and not pat.startswith("#"):
                    extra.append((f"hygiene.custom_{idx}", re.compile(pat)))
    return extra


def public_hygiene_gate():
    """Fail if any public skill, workflow, shared script, or doc leaks local paths."""
    out = []
    root = pathlib.Path(SUITE)
    patterns = list(PUBLIC_HYGIENE_PATTERNS) + _load_extra_hygiene_patterns()
    skip_dirs = {".git", "__pycache__", "LICENSES", ".mplconfig"}
    skip_files = {pathlib.Path(__file__).resolve()}
    for p in sorted(root.rglob("*")):
        if p.is_dir() or any(sd in p.parts for sd in skip_dirs):
            continue
        if p.resolve() in skip_files:
            continue
        if p.suffix.lower() in {".png", ".jpg", ".pdf", ".pyc", ".zip", ".woff2"}:
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        rel = p.relative_to(root).as_posix()
        for code, rx in patterns:
            m = rx.search(txt)
            if m:
                out.append(Finding(FAIL, code, rel, f"disallowed local binding found: {m.group(0)!r}"))
    return out


def test_your_test():
    """The linters must FAIL the bad fixtures and PASS the good ones."""
    out = []
    cases = [
        ("bad_concept.md", lint_concept, True),
        ("good_concept.md", lint_concept, False),
        ("bad_journal.yaml", lint_journal, True),
        ("good_journal.yaml", lint_journal, False),
    ]
    for fn, linter, should_fail in cases:
        p = os.path.join(FIXTURES, fn)
        if not os.path.exists(p):
            out.append(Finding(FAIL, "selftest.missing", fn, "fixture not found"))
            continue
        fails = [f for f in linter(p) if f.severity == FAIL]
        if should_fail and not fails:
            out.append(Finding(FAIL, "selftest.vacuous", fn, "BAD fixture produced no FAIL — the linter is not discriminating"))
        if (not should_fail) and fails:
            out.append(Finding(FAIL, "selftest.falsepos", fn, f"GOOD fixture wrongly FAILed: {fails[0].msg}"))
    return out


def lint_content(concepts_dir):
    out = []
    for card in sorted(glob.glob(os.path.join(SUITE, "lj-review", "journals", "*.yaml"))):
        if os.path.basename(card) == "_schema.yaml":
            continue
        out.extend(lint_journal(card))
    if concepts_dir:
        for path in sorted(pathlib.Path(concepts_dir).glob("*.md")):
            out.extend(lint_concept(str(path)))
    return out


def main(argv):
    strict = "--strict" in argv
    selftest_only = "--selftest-only" in argv
    concepts_dir = DEFAULT_CONCEPTS
    if "--concepts" in argv:
        concepts_dir = argv[argv.index("--concepts") + 1]

    findings = []
    findings += validate_skills(SUITE)
    findings += validate_routing_contracts(SUITE)
    findings += public_hygiene_gate()
    findings += test_your_test()
    if not selftest_only:
        findings += lint_content(concepts_dir)

    fails = [f for f in findings if f.severity == FAIL]
    warns = [f for f in findings if f.severity == WARN]

    if fails:
        print("FAIL gate (blocking):")
        for f in fails:
            print("  " + str(f))
    else:
        print("Structural checks passed")

    if strict:
        print(f"\nWARN advisory ({len(warns)}):")
        for f in sorted(warns, key=lambda x: x.code):
            print("  " + str(f))
        backlog = [f for f in warns if f.code == "journal.verify_backlog"]
        if backlog:
            print("\nRe-verify worklist (dated journal cards):")
            for f in backlog:
                print("  " + f.target + " — " + f.msg)
    else:
        print(f"WARN advisory: {len(warns)} (run with --strict for details)")

    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
