#!/usr/bin/env python3
"""Deterministic semantic, numeric, causal-ceiling, layer-hygiene & anti-slop preflight for `lj-write` (v4.0, stdlib only).

Modes:
  1. Edit-diff mode (`--before <orig> --after <rev> [--ledger results-ledger.json]`):
     Verifies zero unintended drift in signed numbers (normalizing Unicode `−`), sample-size
     denominators, `p`-value operators, units, locators, citations, causal-verb inflation,
     and AI slop phrases.
  2. Standalone draft/proposal mode (`--standalone <draft.md>` or `--mode standalone --after <draft.md>`):
     Audits fresh proposals and manuscript sections without over-policing natural prose cadence:
       - H1 title brevity (`<=15` words default) and colon-noun-pile subtitle warning;
       - Abstract inline-citation check;
       - Two-Layer Firewall hygiene on Layer 1 (main text above `## Statistical & Technical Protocol`
         / `## Technical Protocol` / `## Supplementary Protocol` / `## Appendix`): flags reviewer-
         preempting defensive legalese, off-register pipeline/surveillance jargon, and bitmask clutter;
       - Markdown table pipe parity (catches unescaped `|` inside formulas/backticks splitting columns);
       - AI slop clichés and unverified placeholder remnants.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?|[+-]?\.\d+%?)(?![A-Za-z0-9_])"
)
DENOM_RE = re.compile(r"\b([nN]\s*=\s*(?:\d{1,3}(?:,\d{3})+|\d+))\b")
P_OP_RE = re.compile(r"\b([pP]\s*(?:<=|>=|<|>|=|≤|≥)\s*0?\.\d+(?:e[+-]?\d+)?)\b")
UNIT_PAIR_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+-]?\.\d+)\s*"
    r"(%|km2|km²|km|ha|m2|m²|mm|cm|m|°C|K|[kMGmnµμu]?g|[mµμu]?[Ll]|yr|years?|days?|h|min|s)"
    r"(\s*/\s*(?:[mµμu]?[Ll]|[kMGmnµμu]?g|m[²³23]?|ha|s))?(?![a-zA-Z0-9²³])"
)
FIG_TAB_RE = re.compile(r"\b(?:Fig(?:ure)?s?|Tables?|Appendix|Eq(?:uation)?s?)\.?\s*S?\d+[A-Za-z]?\b", re.I)
CITE_KEY_RE = re.compile(r"@[A-Za-z0-9_.:-]+|\\cite[a-zA-Z]*\{([^}]+)\}")
AUTHOR_YEAR_RE = re.compile(r"\b([A-Z][A-Za-z'-]+(?:\s+et\s+al\.)?,?\s*(?:18|19|20)\d{2}[a-z]?)\b")

STRONG_CAUSAL_RE = re.compile(
    r"\b(?:causes|caused|causing|drives|drove|driving|determines|determined|governs|governed|"
    r"proves|proved|demonstrates\s+causality)\b|(?<!不)(?:直接导致|根本决定|确凿证明)",
    re.IGNORECASE,
)

AI_SLOP_RE = re.compile(
    r"\b(?:delve|delves|delving|tapestry|testament\s+to|underscore[sd]?\s+the\s+(?:critical\s+)?importance|"
    r"pivotal\s+role|paradigm\s+shift|seamless(?:ly)?|multifaceted\s+landscape|it\s+is\s+worth\s+noting\s+that)\b|"
    r"(?:赋能|抓手|组合拳|底层逻辑|生态闭环|颗粒度)",
    re.IGNORECASE,
)

PROTOCOL_HEADING_RE = re.compile(
    r"(?m)^##+\s+(?:Part\s+II\b.*|Statistical\s*(?:&|and)\s*Technical\s+Protocol\b.*|"
    r"Technical\s*(?:&|and)?\s*Statistical\s+Protocol\b.*|Technical\s+Protocol\b.*|"
    r"Statistical\s+Protocol\b.*|Supplementary\s+(?:Methods|Protocol)\b.*|Appendix\b.*)$",
    re.IGNORECASE,
)

DEFENSIVE_LEGALESE_RE = re.compile(
    r"\b(?:making\s+no\s+claim\s+to|we\s+make\s+no\s+claim|we\s+do\s+not\s+claim|"
    r"strictly\s+bounded\s+to|never\s+using\s+[^\n.;]{1,30}\s+to\s+claim|"
    r"without\s+redistributing\s+proprietary)\b",
    re.IGNORECASE,
)

LAYER1_PIPELINE_LEAK_RE = re.compile(
    r"\b(?:surveillance|fallback\s+tier|tier-[12]\s+fallback|bitmask|MODLAND|outer-hull(?:ed)?)\b",
    re.IGNORECASE,
)

PLACEHOLDER_RE = re.compile(
    r"\b(?:TODO|TBD|FIXME)\b|exact\s+[^\n)]{1,50}\s+locked\s+in\s+manifest",
    re.IGNORECASE,
)


def normalize_math_signs(text: str) -> str:
    """Only arithmetic signals share this normalization. Quotes remain literal."""
    s = normalize_signs(text)
    return s.replace("≤", "<=").replace("≥", ">=")


def extract_signals(raw_text: str) -> dict[str, Counter]:
    text = normalize_math_signs(raw_text)
    nums = Counter(m.group(1).replace(",", "") for m in NUMBER_RE.finditer(text))
    denoms = Counter(re.sub(r"\s+", "", m.group(1).replace(",", "")).lower() for m in DENOM_RE.finditer(text))
    p_ops = Counter(re.sub(r"\s+", "", m.group(1)).lower() for m in P_OP_RE.finditer(text))
    locs = Counter(re.sub(r"\s+", " ", m.group(0)).strip() for m in FIG_TAB_RE.finditer(text))
    cites: Counter = Counter()
    for m in CITE_KEY_RE.finditer(text):
        if m.group(1):
            for k in m.group(1).split(","):
                cites[k.strip()] += 1
        else:
            cites[m.group(0)] += 1
    for m in AUTHOR_YEAR_RE.finditer(text):
        cites[re.sub(r"\s+", " ", m.group(1)).strip()] += 1
    units = Counter(f"{m[1].replace(',', '')} {m[2]}{''.join((m[3] or '').split())}"
                    for m in UNIT_PAIR_RE.finditer(text))
    causal = Counter(m.group(0).lower() for m in STRONG_CAUSAL_RE.finditer(text))
    slop = Counter(m.group(0).lower() for m in AI_SLOP_RE.finditer(text))
    return {
        "numbers": nums,
        "denominators": denoms,
        "p_operators": p_ops,
        "units": units,
        "locators": locs,
        "citations": cites,
        "causal_verbs": causal,
        "ai_slop": slop,
    }


def diff_counters(before: Counter, after: Counter) -> dict[str, list[str]]:
    dropped = [f"{k} (x{cnt})" if cnt > 1 else k for k, cnt in sorted((before - after).items())]
    added = [f"{k} (x{cnt})" if cnt > 1 else k for k, cnt in sorted((after - before).items())]
    return {"dropped": dropped, "added": added}


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_shared"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.evidence_contract import canonical_ledger_hash as _canonical_ledger_hash, checks, normalize_signs
from _lj.bindings import check_bindings, labelled_swaps
from _lj.jsonio import loads
from _lj.ledger import ratio_error
from _lj.store import sha256_file


def _collect_ledger_numbers(ledger: dict) -> set[str]:
    allowed: set[str] = set()
    for m in ledger.get("models") or []:
        for nk in ("n_raw", "n_analysis", "n_clusters"):
            if m.get(nk) is not None:
                allowed.add(str(m[nk]))
        for est in m.get("estimates") or []:
            for vk in ("estimate", "numerator", "denominator", "p_value", "rhat", "ess_bulk", "delta_ic", "weight"):
                if est.get(vk) is not None:
                    allowed.add(str(est[vk]))
            for iv in est.get("interval") or []:
                if iv is not None:
                    allowed.add(str(iv))
    return allowed


def _audit_ledger_provenance(ledger: dict, ledger_path: Path | None = None) -> list[str]:
    """Verify live script/data hashes (anti-stale-ledger) and numerator/denominator ratio parity."""
    errs: list[str] = []
    base = (ledger_path.parent if ledger_path else Path.cwd()).resolve()
    for stem in ("script", "data", "design_spec", "environment", "result", "analysis_data"):
        path_key, hash_key = stem + "_path", stem + "_sha256"
        rel = str(ledger.get(path_key) or "").strip()
        exp = str(ledger.get(hash_key) or "").strip().lower()
        if not rel:
            continue
        if not re.fullmatch(r"[a-f0-9]{64}", exp):
            errs.append(f"{path_key}: missing or invalid SHA-256")
            continue
        try:
            p = (base / rel).resolve()
            if not p.is_relative_to(base):
                errs.append(f"{path_key}: outside ledger directory, supply trusted files to audit_handoff")
            elif not p.is_file():
                errs.append(f"{path_key}: missing live parent")
            elif sha256_file(p) != exp:
                errs.append(f"stale ledger: {path_key} hash differs (rerun analysis)")
        except OSError:
            errs.append(f"{path_key}: cannot read input")
    for m in ledger.get("models") or []:
        for est in m.get("estimates") or []:
            problem = ratio_error(est, legacy=ledger.get("schema_version") != "lj-results-ledger/v4")
            if problem:
                errs.append(f"{problem} in {est.get('term', 'estimate')}")
    return errs


def _count_unescaped_pipes(line: str) -> int:
    return len(re.findall(r"(?<!\\)\|", line))


def check_markdown_tables(text: str) -> list[str]:
    issues: list[str] = []
    lines = text.splitlines()
    in_fence = False
    table_start = None
    expected_pipes = None
    for idx, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            table_start = None
            expected_pipes = None
            continue
        if in_fence:
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            pipes = _count_unescaped_pipes(stripped)
            if table_start is None:
                table_start = idx
                expected_pipes = pipes
            elif pipes != expected_pipes:
                issues.append(
                    f"line {idx}: Markdown table row has {pipes} unescaped '|' delimiters "
                    f"(expected {expected_pipes} from header at line {table_start}; escape math bars as \\lvert \\rvert)"
                )
        else:
            table_start = None
            expected_pipes = None
    return issues


def audit_standalone(
    raw_text: str,
    max_title_words: int = 15,
    allow_terms: set[str] | None = None,
    allow_abstract_citations: bool = False,
) -> dict:
    allow_terms = {t.lower() for t in (allow_terms or set())}
    issues: dict[str, list[str]] = {
        "title_gate": [],
        "abstract_gate": [],
        "layer1_defensive_legalese": [],
        "layer1_jargon_leak": [],
        "markdown_table_pipes": check_markdown_tables(raw_text),
        "ai_slop": [],
        "placeholders": [],
    }

    # 1. Title check (first H1 outside YAML frontmatter)
    body = re.sub(r"\A---\n.*?\n---\n?", "", raw_text, flags=re.S)
    h1_match = re.search(r"(?m)^#\s+(.+)$", body)
    if h1_match:
        title = h1_match.group(1).strip()
        words = re.findall(r"[A-Za-z0-9\u2013\u2014'-]+", title)
        if len(words) > max_title_words:
            issues["title_gate"].append(
                f"H1 title is {len(words)} words (> {max_title_words}): shorten to a single sharp question or active clause"
            )
        if re.search(r"[?:]\s+[^?:]+,\s+[^?:]+,?\s+and\s+", title):
            issues["title_gate"].append(
                "H1 title appends a colon/question-mark + multi-noun-pile subtitle; keep only the core hook"
            )

    # 2. Abstract inline citation check
    abs_match = re.search(r"(?ms)^##\s+Abstract[^\n]*\n+(.*?)(?=^##\s+|\n---|\Z)", body)
    if abs_match and not allow_abstract_citations:
        abs_text = re.sub(r"^\*\*Keywords\*\*.*$", "", abs_match.group(1), flags=re.M)
        abs_cites = [m.group(1) for m in AUTHOR_YEAR_RE.finditer(abs_text)]
        if abs_cites:
            issues["abstract_gate"].append(
                f"Inline citation(s) inside Abstract ({', '.join(sorted(set(abs_cites)))}); state empirical tension directly and cite in Introduction"
            )

    # 3. Split Layer 1 (main narrative) vs Layer 2 (Technical / Statistical Protocol)
    split_match = PROTOCOL_HEADING_RE.search(body)
    layer1 = body[: split_match.start()] if split_match else body

    for m in DEFENSIVE_LEGALESE_RE.finditer(layer1):
        issues["layer1_defensive_legalese"].append(m.group(0))

    for m in LAYER1_PIPELINE_LEAK_RE.finditer(layer1):
        tok = m.group(0)
        if tok.lower() not in allow_terms:
            issues["layer1_jargon_leak"].append(tok)

    for m in AI_SLOP_RE.finditer(body):
        issues["ai_slop"].append(m.group(0))

    for m in PLACEHOLDER_RE.finditer(body):
        issues["placeholders"].append(m.group(0))

    for k in list(issues):
        if k != "markdown_table_pipes" and k != "title_gate" and k != "abstract_gate":
            cnt = Counter(x.lower() for x in issues[k])
            issues[k] = [f"{term} (x{n})" if n > 1 else term for term, n in sorted(cnt.items())]

    ok = not (issues["markdown_table_pipes"] or issues["placeholders"])
    return {"mode": "standalone", "has_protocol_layer": bool(split_match), "issues": issues, "ok": ok}


def compare_texts(
    before_text: str,
    after_text: str,
    ledger: dict | None = None,
    ledger_path: Path | None = None,
    expect_before_sha256: str = "",
) -> dict:
    import hashlib
    b = extract_signals(before_text)
    a = extract_signals(after_text)
    report: dict = {
        "numbers": diff_counters(b["numbers"], a["numbers"]),
        "denominators": diff_counters(b["denominators"], a["denominators"]),
        "p_operators": diff_counters(b["p_operators"], a["p_operators"]),
        "units": diff_counters(b["units"], a["units"]),
        "locators": diff_counters(b["locators"], a["locators"]),
        "citations": diff_counters(b["citations"], a["citations"]),
        "causal_inflation": {"dropped": [], "added": diff_counters(b["causal_verbs"], a["causal_verbs"])["added"]},
        "ai_slop": {"dropped": [], "added": diff_counters(b["ai_slop"], a["ai_slop"])["added"]},
        "markdown_table_pipes": {"dropped": [], "added": check_markdown_tables(after_text)},
    }

    moved = labelled_swaps(before_text, after_text, ledger)
    if moved:
        report["group_value_swap"] = {"dropped": [], "added": moved}
    if expect_before_sha256:
        actual_before_sha = hashlib.sha256(before_text.encode("utf-8")).hexdigest().lower()
        if actual_before_sha != expect_before_sha256.strip().lower():
            report["draft_version_conflict"] = {
                "dropped": [],
                "added": [f"before draft sha256={actual_before_sha[:12]} != expected {expect_before_sha256[:12]} (concurrent edit detected)"],
            }

    if ledger is not None:
        rec_sha = str(ledger.get("ledger_sha256") or "").strip()
        comp_sha = _canonical_ledger_hash(ledger)
        if not rec_sha or rec_sha != comp_sha:
            report["ledger_integrity_error"] = {
                "dropped": [],
                "added": [f"ledger_sha256 missing or tampered (expected {comp_sha[:12]})"],
            }
        prov_errs = _audit_ledger_provenance(ledger, ledger_path=ledger_path)
        if prov_errs:
            report.setdefault("ledger_integrity_error", {"dropped": [], "added": []})["added"].extend(prov_errs)
        ceiling = str(ledger.get("claim_ceiling") or "")
        if ceiling in ("associational/exploratory", "observational_adjusted", "qualitative_descriptive") and a["causal_verbs"]:
            report["ledger_causal_violation"] = {
                "dropped": [],
                "added": [f"{k} (forbidden under claim_ceiling={ceiling})" for k in sorted(a["causal_verbs"])],
            }
        ledger_nums = _collect_ledger_numbers(ledger)
        added_nums = [n.rstrip("%") for n in (a["numbers"] - b["numbers"]).keys()]
        unbacked = [n for n in added_nums if n not in ledger_nums]
        if unbacked:
            report["unbacked_by_ledger"] = {"dropped": [], "added": sorted(unbacked)}

    has_drift = any(
        isinstance(v, dict) and (v.get("dropped") or v.get("added"))
        for k, v in report.items()
        if k not in {"ok", "ai_slop", "causal_inflation"}
    )
    report["ok"] = not has_drift
    report["checks"] = checks(interpretation="needs_review" if has_drift else "not_assessed")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check numeric/citation fidelity, layer hygiene, title sharpness, and AI slop.")
    ap.add_argument("--mode", choices=("diff", "standalone"), default=None, help="Audit mode (auto-inferred if --standalone is used)")
    ap.add_argument("--standalone", type=Path, default=None, help="Standalone Markdown proposal or manuscript draft to audit")
    ap.add_argument("--before", type=Path, default=None, help="Original source Markdown/text file (diff mode)")
    ap.add_argument("--after", type=Path, default=None, help="Revised Markdown/text file (diff mode, or target in standalone mode)")
    ap.add_argument("--ledger", type=Path, default=None, help="Optional results-ledger.json from lj-analyze")
    ap.add_argument("--bindings", type=Path, help="Check explicit labelled results in --after against a sealed ledger")
    ap.add_argument("--expect-before-sha256", default="", help="Optional expected SHA-256 of --before file to prevent stale concurrent overwrites")
    ap.add_argument("--max-title-words", type=int, default=15, help="Maximum H1 title words in standalone mode (default: 15)")
    ap.add_argument("--allow-term", action="append", default=[], help="Allow specific domain term in Layer 1 (e.g. surveillance in disease papers)")
    ap.add_argument("--allow-abstract-citations", action="store_true", help="Allow inline Author-Year citations inside Abstract")
    ap.add_argument("--json", action="store_true", help="Output JSON report")
    ap.add_argument("--advisory", action="store_true", help="Compatibility option. Style is advisory and integrity failures always block.")
    args = ap.parse_args(argv)

    mode = args.mode or ("standalone" if args.standalone is not None else "diff")

    if args.bindings and (not args.ledger or mode != "diff"):
        ap.error("--bindings requires --ledger and diff mode")
    if mode == "standalone":
        target = args.standalone or args.after
        if target is None or not target.is_file():
            print("FAIL: standalone mode requires --standalone <file.md> (or --mode standalone --after <file.md>).", file=sys.stderr)
            return 1
        res = audit_standalone(
            target.read_text(encoding="utf-8", errors="replace"),
            max_title_words=args.max_title_words,
            allow_terms=set(args.allow_term),
            allow_abstract_citations=args.allow_abstract_citations,
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print("No table or placeholder failures." if res["ok"] else "Unresolved placeholders or malformed tables.")
            for cat, vals in res["issues"].items():
                if vals:
                    label = "blocking" if cat in {"markdown_table_pipes", "placeholders"} else "advisory"
                    print(f"  [{label}] {cat} {vals}")
        return 0 if res["ok"] else 1

    if args.before is None or args.after is None:
        print("FAIL: diff mode requires both --before and --after (or pass --standalone <file.md>).", file=sys.stderr)
        return 1
    if args.ledger is not None and not args.ledger.is_file():
        print(f"FAIL: --ledger file not found: {args.ledger}", file=sys.stderr)
        return 1
    try:
        ledger = loads(args.ledger.read_bytes()) if args.ledger else None
    except (OSError, ValueError):
        ap.error("unreadable or ambiguous ledger")
    if args.ledger and not isinstance(ledger, dict):
        ap.error("ledger must be an object")
    original, revised = args.before.read_bytes(), args.after.read_bytes()
    res = compare_texts(
        original.decode("utf-8"),
        revised.decode("utf-8"),
        ledger=ledger,
        ledger_path=args.ledger,
        expect_before_sha256=args.expect_before_sha256,
    )
    if args.bindings:
        try:
            res["checked_bindings"] = check_bindings(revised, ledger, loads(args.bindings.read_bytes()))
        except (OSError, ValueError, TypeError, RuntimeError, KeyError, IndexError, AttributeError):
            res["binding_error"] = {"dropped": [], "added": ["Invalid or mismatched labelled results"]}
            res["ok"] = False
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if res["ok"]:
            print("No blocking drift detected in the checked signals.")
            for key in ("causal_inflation", "ai_slop"):
                if res[key]["added"]:
                    print(f"  [advisory] {key}: {res[key]['added']}")
        else:
            print("DRIFT DETECTED — verify every item below was intentionally authorized:")
            for cat in (
                "draft_version_conflict", "group_value_swap", "binding_error", "numbers", "denominators", "p_operators", "units", "locators", "citations",
                "causal_inflation", "ledger_integrity_error", "ledger_causal_violation",
                "unbacked_by_ledger", "markdown_table_pipes", "ai_slop",
            ):
                d = res.get(cat)
                if isinstance(d, dict) and (d["dropped"] or d["added"]):
                    print(f"  [{cat}] dropped={d['dropped']} | added={d['added']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
