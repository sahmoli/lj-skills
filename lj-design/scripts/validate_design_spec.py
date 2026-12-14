#!/usr/bin/env python3
"""Validate a machine-readable `design-spec.json` handoff artifact (`lj-design` -> `lj-analyze`)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REQUIRED_KEYS = (
    "schema_version",
    "stage",
    "estimand",
    "cluster_unit",
    "hypothesis_primary",
    "hypothesis_rival",
    "decisive_contrast",
    "forbidden_circular_covariates",
)


def validate_spec(data: dict) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["design must be a JSON object"]
    if data.get("schema_version") != "lj-design-spec/v3":
        errors.append("unsupported schema_version (expected lj-design-spec/v3)")
    for k in REQUIRED_KEYS:
        if k not in data:
            errors.append(f"missing required key `{k}`")
    if data.get("stage") not in ("exploratory", "confirmatory"):
        errors.append("`stage` must be 'exploratory' or 'confirmatory'")
    for sk in ("estimand", "cluster_unit", "hypothesis_primary", "hypothesis_rival", "decisive_contrast"):
        if not isinstance(data.get(sk), str) or not data[sk].strip():
            errors.append(f"`{sk}` must be non-empty")
    forbidden = data.get("forbidden_circular_covariates")
    if not isinstance(forbidden, list) or any(not isinstance(v, str) or not v.strip() for v in forbidden):
        errors.append("`forbidden_circular_covariates` must be a list of strings (empty list allowed if none)")
    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate design-spec.json for lj-analyze handoff.")
    ap.add_argument("spec", type=Path, help="Path to design-spec.json")
    args = ap.parse_args(argv)

    data = json.loads(args.spec.read_text(encoding="utf-8-sig"))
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
