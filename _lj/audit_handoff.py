#!/usr/bin/env python3
"""Read-only intake for one analysis and its CSV inputs. Never launches student code."""
from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path

from .jsonio import loads
from .ledger import compute_canonical_ledger_hash, validate_ledger
from .evidence_contract import checks, input_digests, sha256_file


def inventory(path: Path, unit: str, visit: str | None, *, identities=None) -> dict:
    """Count observation rows and identifiers, not statistical degrees of freedom."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream, strict=True)
        names = rows.fieldnames or []
        if not names or len(names) != len(set(names)) or unit not in names or (visit and visit not in names):
            raise ValueError("CSV headers missing, duplicated or do not match the requested keys")
        units: Counter[str] = Counter()
        keys = identities if identities is not None else Counter()
        total = blanks = duplicates = 0
        for row in rows:
            if None in row or None in row.values():
                raise ValueError("Ragged CSV row")
            total += 1
            sid = row[unit].strip()
            occasion = row[visit].strip() if visit else ""
            if not sid or (visit and not occasion):
                blanks += 1
                continue
            units[sid] += 1
            key = (sid, occasion)
            duplicates += int(keys[key] > 0)
            keys[key] += 1
    return {
        "rows": total, "distinct_unit_ids": len(units), "missing_keys": blanks,
        "repeated_units": sum(n > 1 for n in units.values()),
        "duplicate_unit_visits": duplicates if visit else None,
        "min_observations_per_unit": min(units.values(), default=0),
        "max_observations_per_unit": max(units.values(), default=0),
    }


def _read_json(path: Path) -> dict:
    value = loads(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError("Expected an object")
    return value


def compare_outputs(model: dict, observed: dict, tolerance: float) -> list[str]:
    """Compare a separately produced numeric output, never grant a reproduction verdict."""
    def values(m):
        result = {}
        for e in m.get("estimates", []):
            term = e.get("term")
            if not isinstance(term, str) or not term or term != term.strip() or term in result:
                raise ValueError("Missing or ambiguous term")
            result[term] = {k: e[k] for k in (
                "estimate", "se", "p_value", "interval", "delta_ic", "weight", "numerator", "denominator"
            ) if k in e and e[k] is not None}
            if not result[term]:
                raise ValueError("No comparable numeric estimates")
        if not result:
            raise ValueError("No estimates")
        return result

    def same(a, b):
        if isinstance(a, dict):
            return isinstance(b, dict) and a.keys() == b.keys() and all(same(x, b[k]) for k, x in a.items())
        if isinstance(a, list):
            return isinstance(b, list) and len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
        return (type(a) in (float, int) and type(b) in (float, int) and math.isfinite(a) and math.isfinite(b)
                and math.isclose(a, b, rel_tol=0, abs_tol=tolerance))

    if any(type(model.get(k)) is not type(observed.get(k)) or model.get(k) != observed.get(k)
           for k in ("model_id", "n_analysis", "n_clusters", "cluster_unit")):
        return ["rerun model or population changed"]
    reported, actual = values(model), values(observed)
    for field in ("label", "unit", "interval_type", "interval_level"):
        signed = {e["term"]: e[field] for e in model["estimates"] if field in e}
        supplied = {e["term"]: e[field] for e in observed["estimates"] if field in e}
        if signed != supplied:
            return ["rerun term labels, measurement units or interval definitions changed"]
    if not same(reported, actual):
        return ["rerun terms or numbers changed"]

    def signs(value):
        if isinstance(value, list):
            return [signs(x) for x in value]
        return (value > 0) - (value < 0)

    for term, fields in reported.items():
        for field in ("estimate", "interval"):
            if field in fields and signs(fields[field]) != signs(actual[term][field]):
                return ["effect or interval crossed zero within tolerance"]
        for field in ("numerator", "denominator"):
            if field in fields and fields[field] != actual[term][field]:
                return ["counts must agree exactly"]
    return []


def audit(args) -> dict:
    paths = {"data": args.data, "script": args.script, "design_spec": args.design_spec,
             "environment": args.environment}
    supplied = {**paths, "ledger": args.ledger, "analysis_data": args.analysis_data, "rerun": args.rerun}
    before = {k: sha256_file(p) for k, p in supplied.items() if p}
    ledger, design = _read_json(args.ledger), _read_json(args.design_spec)
    errors, warnings = validate_ledger(ledger, design)
    models = [m for m in ledger.get("models", []) if not args.model_id or m.get("model_id") == args.model_id]
    if len(models) != 1 or not models[0].get("model_id"):
        raise ValueError("Select exactly one identified model")
    model = models[0]
    observed, mismatch = input_digests(ledger, paths)
    errors.extend(mismatch)
    if ledger.get("ledger_sha256") != compute_canonical_ledger_hash(ledger):
        errors.append("missing or stale ledger_sha256")
    if not isinstance(ledger.get("command"), str) or not ledger["command"].strip():
        errors.append("missing run command (recorded only, never executed)")
    if ledger.get("seed") is None and ledger.get("random_seed") is None and ledger.get("deterministic") is not True:
        errors.append("missing seed or deterministic declaration")
    raw_ids, sample_ids = Counter(), Counter()
    raw = inventory(args.data, args.unit, args.visit, identities=raw_ids)
    analysis = inventory(args.analysis_data, args.unit, args.visit, identities=sample_ids) if args.analysis_data else None
    if analysis:
        if model.get("reshape_mode", "row_filter") == "row_filter":
            if sample_ids - raw_ids:
                errors.append("analysis contains a unit or visit not present in the intake")
        else:
            if {k[0] for k in sample_ids} - {k[0] for k in raw_ids}:
                errors.append("unmapped analysis units after reshaping")
            warnings.append("reshaped data: unit membership checked, aggregation and imputation require review")
    if model.get("n_raw") != raw["rows"]:
        errors.append("n_raw differs from intake rows")
    if not analysis and (model.get("n_analysis") != raw["rows"] or model.get("reshape_mode","row_filter") != "row_filter"):
        errors.append("filtered or reshaped data need an explicit analysis CSV")
    if analysis and ledger.get("analysis_data_sha256") != before["analysis_data"]:
        errors.append("analysis_data_sha256 missing or differs")
    if analysis and analysis["rows"] != model.get("n_analysis"):
        errors.append("analysis rows differ from n_analysis")
    for counts in (raw, analysis):
        if counts and (counts["missing_keys"] or counts["duplicate_unit_visits"]):
            errors.append("missing identifiers or duplicate unit/visit keys")
    sample = analysis or raw
    if ledger.get("analysis_data_sha256") and not analysis:
        errors.append("declared analysis CSV was not supplied")
    if (raw["repeated_units"] or sample["repeated_units"]) and not args.visit:
        errors.append("repeated units: supply --visit to verify duplicate keys")
    if sample["repeated_units"] and str(model.get("cluster_unit", "")).lower() in ("independent_row", "single_obs_per_unit"):
        errors.append("repeated units reported as independent observations")
    if model.get("n_clusters") != sample["distinct_unit_ids"]:
        errors.append("distinct unit IDs differ from n_clusters; verify assignment level")
    if design.get("unit_column") and design["unit_column"] != args.unit:
        errors.append("unit column disagrees with design")
    if not design.get("unit_column") and args.unit != model.get("cluster_unit"):
        warnings.append("confirm mapping of unit column to design cluster")
    if args.rerun:
        tolerance = ledger.get("tolerance", 0)
        if isinstance(tolerance, dict):
            tolerance = tolerance.get("atol", 0)
        if type(tolerance) not in (float, int) or not math.isfinite(tolerance) or not 0 <= args.atol <= tolerance:
            errors.append("tolerance exceeds the sealed limit or no limit was recorded")
        if args.rerun.resolve() in {p.resolve() for p in paths.values() if p} | {args.ledger.resolve()}:
            errors.append("provide an independent rerun result")
        errors.extend(compare_outputs(model, _read_json(args.rerun), args.atol))
    elif args.atol:
        errors.append("nonzero tolerance requires a comparison")
    for k, p in supplied.items():
        if p and sha256_file(p) != before[k]:
            errors.append("input changed during audit: " + k)
    warnings.append("IDs are not proof of independence. Review treatment allocation, detection, spatial dependence and exclusions.")
    return {
        "schema":"lj-handoff/v1", "ok": not errors, "provenance":"ai-draft", "privacy":"private",
        "raw": raw, "analysis": analysis, "input_sha256": before,
        "verified_input_keys": sorted(k for k, v in observed.items() if v == str(ledger.get(k+"_sha256", "")).lower()),
        "key_subset_checked": bool(analysis and model.get("reshape_mode", "row_filter") == "row_filter"),
        "independence_confirmed": False, "rerun_execution_verified": False,
        "absolute_tolerance": args.atol, "executed_student_code": False,
        "checks": checks(reproduction=("outputs_compared" if not errors else "unconfirmed") if args.rerun else "not_run"),
        "errors": list(dict.fromkeys(errors)), "warnings": warnings,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("ledger", "data", "script", "design-spec", "environment"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--unit", required=True, help="CSV column at the declared allocation/cluster level")
    parser.add_argument("--visit", help="Observation key within unit, required for repeated visits")
    parser.add_argument("--analysis-data", type=Path, help="Actual model sample, needed after filtering")
    parser.add_argument("--model-id")
    parser.add_argument("--rerun", type=Path, help="Independent result JSON with model_id, sample counts and estimates")
    parser.add_argument("--atol", type=float, default=0.0, help="Pre-specified absolute tolerance for result comparison")
    args = parser.parse_args(argv)
    try:
        if not math.isfinite(args.atol) or args.atol < 0 or args.visit == args.unit:
            raise ValueError("Check tolerance and unit/visit column names")
        result = audit(args)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, csv.Error, OverflowError) as err:
        # Do not echo raw rows, paths or commands from a restricted intake.
        result = {"ok": False, "privacy": "private", "errors": [f"Invalid input ({type(err).__name__}); check files, model and keys."]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(not result["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
