#!/usr/bin/env python3
"""lj skill-suite check runner — stdlib + (optional) PyYAML, offline.

Runs four gates, in order, and exits non-zero if any FAILs:
  1. structure & routing   — SKILL.md schema + routing-cases contract
  2. public hygiene gate   — blocks hardcoded Windows drive paths, private/unreleased
                             model codenames, and personal lock strings
  3. legacy phrase audit   — advisory migration signal only; behavior fixtures are the gate
  4. test-your-test + lint — bad fixtures MUST fail, good fixtures MUST pass, plus content lint

Usage:
  python3 lint/run_checks.py                 # FAILs + a one-line WARN summary
  python3 lint/run_checks.py --strict        # also print every WARN + the re-verify ranking
  python3 lint/run_checks.py --selftest-only # fast pre-commit on skill edits
  python3 lint/run_checks.py --concepts DIR  # override the concept-pages directory
"""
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

DEFAULT_CONCEPTS = os.environ.get("LJ_WIKI_NOTES_DIR", "notes")
FIXTURES = os.path.join(SUITE, "tests", "fixtures")

# Advisory phrase audit across the 16 active repo directories (15 atomic skills + lj-workflow).
GUARDRAILS = {
    "lj-question/SKILL.md": [
        "Reframe", "Explore", "Select", "Explain", "Constraints",
        "roam-engine.md", "question-engine.md", "dig-engine.md", "constraint-lenses.md",
        "precedent check", "Proxy-Circularity",
    ],
    "lj-search/SKILL.md": [
        "discover_sources.py", "search_local_corpus.py", "validate_dossier.py",
        "work_cluster_id", "privacy: private", "manifest.json",
    ],
    "lj-fetch/SKILL.md": [
        "fetch_oa.py", "verify_pdf.py", "pdf_to_md.py", "ingest_local.py", "fetch_audio.py",
        "Sci-Hub", "fetch-state.json", "_provenance.jsonl", "asr_unproofread",
    ],
    "lj-read/SKILL.md": [
        "partial coverage", "paper-engine.md", "coverage-map.md",
        "x → f → f(x)", "extract_rcs.py",
        "validate_companion.py", "validate_note.py",
    ],
    "lj-synthesis/SKILL.md": [
        "dossier", "matrix", "waterline",
        "build_matrix.py", "verify_synthesis.py", "validate_weave.py",
        "work_cluster_id",
    ],
    "lj-design/SKILL.md": [
        "estimand", "competing predictions", "falsifier", "decisive contrast",
        "design-engine.md", "design-spec.json", "Do not invent sample size",
    ],
    "lj-analyze/SKILL.md": [
        "exploratory", "confirmatory", "frequentist", "bayesian",
        "validate_analysis.py", "results-ledger.json", "Pseudoreplication",
    ],
    "lj-figure/SKILL.md": [
        "Medium & Palette Scope Guard", "medium: paper",
        "Do not invent data", "preflight_figure.py", "validate_manifest.py",
    ],
    "lj-write/SKILL.md": [
        "Render the supplied science faithfully", "prose-engine.md",
        "content gap", "check_drift.py", "Do not fill gaps with unrequested analyses",
    ],
    "lj-cite/SKILL.md": [
        "Existence ≠ Support", "extract_citations.py", "verify_claims.py",
        "validate_report.py", "resolve_citation.py", "--confidential",
    ],
    "lj-review/SKILL.md": [
        "distinguish defects from preferences", "smallest honest repair",
        "lj-cite", "lj-write", "multi-model-panel.md",
        "Grant-review material remains strictly out of scope", "validate_report.py",
        "4-Section Senior Editor Review Contract", "De-Hedger Guard", "Stop-Line",
    ],
    "lj-panel/SKILL.md": [
        "Confidentiality Gate", "Anti-Sycophancy", "run-multi-check.mjs",
        "majority vote", "Must-Fix Publication Blockers", "Optional Perfectionism",
        "Stop-Line",
    ],
    "lj-journal/SKILL.md": [
        "my_notes", "⚠待核", "landscape-workflow.md", "biodiversity-entry-map.md",
        "check_guideline_pdf.py", "Do not predict acceptance", "Do not mix JIF",
    ],
    "lj-concept/SKILL.md": [
        "define, distinguish, predict, and intervene", "foundations-schema.md",
        "validate_foundations.py", "exclusions.md", "domain-ecology.md", "⚠待核",
    ],
    "lj-slides/SKILL.md": [
        "Whole-System Map", "Process Before Formula", "Lock the Invariant",
        "verify_scene.py", "motion-and-visual-craft.md", "1280 × 720",
        "editable `.pptx`", "deck-plan.md", "deck-acceptance.md",
    ],
    "lj-web/SKILL.md": [
        "表图合一", "editorial-and-portal-craft.md", "verify_web_layout.py",
        "#FBF9F6", "prefers-reduced-motion",
    ],
    "lj-workflow/SKILL.md": [
        "01-spark-to-proposal.md", "02-wide-search-to-synthesis.md",
        "03-data-to-manuscript.md", "04-review-to-submission.md",
        "05-knowledge-to-teaching-and-web.md", "Human Gate",
    ],
}

# Blocking public-portability hygiene rules (generic structural checks only;
# optional extra regexes may be supplied via local $LJ_HYGIENE_DENYLIST outside the repo).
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


def guardrail_regression():
    out = []
    for rel, phrases in GUARDRAILS.items():
        path = os.path.join(SUITE, rel)
        if not os.path.exists(path):
            out.append(Finding(FAIL, "guardrail.missing", rel, "SKILL.md not found"))
            continue
        with open(path, encoding="utf-8") as fh:
            low = fh.read().lower()
        for ph in phrases:
            if ph.lower() not in low:
                out.append(Finding(WARN, "guardrail.legacy_phrase", rel, f"legacy phrase absent: {ph!r}"))
    on_disk = {os.path.relpath(p, SUITE).replace("\\", "/") for p in glob.glob(os.path.join(SUITE, "lj-*", "SKILL.md"))}
    for rel in sorted(on_disk - set(GUARDRAILS)):
        out.append(Finding(WARN, "guardrail.uncovered", rel, "on-disk skill has no legacy phrase audit entry"))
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


def _managed_concept_slugs():
    f = os.path.join(HERE, "concept_pages.txt")
    if not os.path.exists(f):
        return []
    with open(f, encoding="utf-8") as fh:
        return [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]


def lint_content(concepts_dir):
    out = []
    for card in sorted(glob.glob(os.path.join(SUITE, "lj-journal", "journals", "*.yaml"))):
        if os.path.basename(card) == "_schema.yaml":
            continue
        out.extend(lint_journal(card))
    listed = _managed_concept_slugs()
    if not listed:
        out.append(Finding(WARN, "content.concepts", "lint/concept_pages.txt", "no managed concept pages listed"))
    elif not os.path.isdir(concepts_dir):
        out.append(Finding(WARN, "content.concepts.skipped", concepts_dir, "SKIPPED: concepts dir not found — concept page lint did NOT run"))
    else:
        for slug in listed:
            p = os.path.join(concepts_dir, slug + ".md")
            if os.path.exists(p):
                out.extend(lint_concept(p))
            else:
                out.append(Finding(WARN, "content.concepts", slug, "managed concept page not found in concepts dir"))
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
    findings += guardrail_regression()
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
        print("FAIL gate: clean ✓")

    if strict:
        print(f"\nWARN advisory ({len(warns)}):")
        for f in sorted(warns, key=lambda x: x.code):
            print("  " + str(f))
        backlog = [f for f in warns if f.code == "journal.verify_backlog"]
        if backlog:
            print("\nRe-verify worklist (cards by honesty debt):")
            for f in backlog:
                print("  " + f.target + " — " + f.msg)
    else:
        print(f"WARN advisory: {len(warns)} (run with --strict for details)")

    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
