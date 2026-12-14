#!/usr/bin/env python3
"""Recompute stated numbers under explicit assumptions, using only the standard library.

Exact arithmetic or a disjoint rounding interval can contradict a supplied
tuple. Heuristic spread and cluster diagnoses require source review.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.store import create_once, report_conflicts
from _lj.jsonio import loads
# Keep the script importable by existing tools. Matrix replay and this CLI
# call the same arithmetic implementation even when installed separately.
from _lj.numerics import (
    DISPATCH, VERIFIER_VERSION, betainc_reg, check_df_sample, check_grim_grimmer,
    check_partition_or_ratio, check_se_vs_sd, check_stat, gammaincc_reg, p_from_chi2,
    p_from_f, p_from_t, p_from_z, run_batch, t_crit_975, transduce_estimand,
)


@report_conflicts
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Closed-world statistical, granularity & arithmetic forensic verifier (`lj-read` v5.0).")
    ap.add_argument("--input", type=Path, help="JSON file containing a list of numeric check items (or '-' for stdin)")
    ap.add_argument("--inline-json", default="", help="Inline JSON list/dict of check item(s)")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    ap.add_argument("--fail-on-discrepancy", action="store_true", help="Exit 1 when >=1 confirmed discrepancy is proven")
    args = ap.parse_args(argv)

    if bool(args.inline_json) == bool(args.input):
        ap.error("provide one JSON input")
    try:
        raw = args.inline_json or (sys.stdin.buffer.read() if str(args.input) == "-" else args.input.read_bytes())
        payload = loads(raw)
    except (OSError, ValueError):
        print("invalid or ambiguous numeric input", file=sys.stderr)
        return 2

    items = payload.get("checks", [payload]) if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        ap.error("expected a list of checks")
    report = run_batch(items)
    rendered = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        create_once(args.out, rendered)
    print(rendered, end="")
    if args.fail_on_discrepancy and report["confirmed_discrepancies"] > 0:
        return 1
    if args.fail_on_discrepancy and (report["unverified"] or not items):
        return 11
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
