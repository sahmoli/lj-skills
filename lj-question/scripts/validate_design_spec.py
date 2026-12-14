#!/usr/bin/env python3
"""Validate a machine-readable `design-spec.json` handoff artifact (`lj-question` -> `lj-analyze`)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.jsonio import loads
from _lj.ledger import DESIGN_KEYS as REQUIRED_KEYS, validate_spec


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate design-spec.json for lj-analyze handoff.")
    ap.add_argument("spec", type=Path, help="Path to design-spec.json")
    args = ap.parse_args(argv)

    try:
        data = loads(args.spec.read_bytes())
    except (ValueError, OSError):
        ap.error("unreadable or ambiguous design")
    if not isinstance(data, dict):
        print("FAIL: design-spec.json must be a JSON object", file=sys.stderr)
        return 1
    errs = validate_spec(data)
    if errs:
        print("FAIL\n- " + "\n- ".join(errs), file=sys.stderr)
        return 1
    print(f"PASS: design-spec.json valid (stage={data['stage']}, cluster_unit={data['cluster_unit']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
