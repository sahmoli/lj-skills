#!/usr/bin/env python3
"""Deterministic 6-gate statistical & provenance validator for `lj-analyze` (v3.0, stdlib only).

Validates `results-ledger.json` (optionally cross-checked against `design-spec.json`):
  1. Per-model sample attrition conservation (`n_raw` -> `attrition_steps` -> `n_analysis`).
  2. Cluster / pseudoreplication parity (`cluster_unit` vs `random_effects_or_cluster_se` & `n_clusters`).
  3. Detection / sampling-effort handling (`detection_or_effort_handling` or justified N/A).
  4. Circular-covariate DAG check against `forbidden_circular_covariates` (`dag_allowlist_justification`).
  5. Null / synthetic / PPC sanity probe (`exploratory` allows deferred warning; `confirmatory` requires pass).
  6. Discriminated `paradigm` completeness (`frequentist` | `bayesian` | `information_theoretic` | `qualitative_or_mixed`)
     and canonical SHA-256 signature (`--write-hash` stamps `ledger_sha256` cleanly).
"""
from __future__ import annotations

import argparse
import re
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

VALID_STAGES = {"exploratory", "confirmatory"}
VALID_PARADIGMS = {"frequentist", "bayesian", "information_theoretic", "qualitative_or_mixed"}
VALID_CEILINGS = {
    "associational/exploratory",
    "observational_adjusted",
    "quasi_experimental_contrast",
    "randomized_causal",
    "formal_or_simulation",
    "qualitative_descriptive",
}


from .evidence_contract import canonical_ledger_hash as compute_canonical_ledger_hash, checks, input_digests
from .jsonio import loads
from .store import write_revision


DESIGN_KEYS = (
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
    for k in DESIGN_KEYS:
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


def _is_finite_num(v: Any) -> bool:
    try:
        return type(v) in (int, float) and math.isfinite(v)
    except OverflowError:
        return False


def ratio_error(est: dict, *, legacy: bool) -> str | None:
    """Use explicit units and printed precision. A count tolerance is never an effect tolerance."""
    if not ("numerator" in est or "denominator" in est):
        return None
    num, den, val = (est.get(k) for k in ("numerator", "denominator", "estimate"))
    if not all(_is_finite_num(x) for x in (num, den, val)) or den <= 0:
        return "invalid numerator or denominator"
    if legacy:
        # Historical ledgers did not declare the scale or number of printed places.
        return None if abs(val - num / den) <= .015 or abs(val - num / den * 100) <= .15 else "ratio mismatch"
    from decimal import Decimal, ROUND_HALF_EVEN, localcontext
    unit = est.get("unit")
    factor = 100 if unit in ("%", "percent") else 1
    if unit in ("proportion", "percent", "%") and not 0 <= num <= den:
        return "count outside proportion denominator"
    digits = est.get("digits")
    if digits is not None and (type(digits) is not int or not 0 <= digits <= 15):
        return "invalid printed precision"
    with localcontext() as ctx:
        ctx.prec = 48
        expected = Decimal(str(num)) * factor / Decimal(str(den))
        if digits is None:
            return None if math.isclose(float(expected), val, rel_tol=1e-12, abs_tol=0) else "ratio mismatch"
        quantum = Decimal(1).scaleb(-digits)
        if expected.adjusted() + digits >= ctx.prec:
            return "invalid ratio precision"
        return None if Decimal(str(val)) == expected.quantize(quantum, rounding=ROUND_HALF_EVEN) else "ratio mismatch"


def validate_ledger(data: dict[str, Any], design_spec: dict[str, Any] | None = None) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(data, dict):
        return ["ledger must be a JSON object"], warnings
    if data.get("schema_version", "lj-results-ledger/v3") not in ("lj-results-ledger/v3", "lj-results-ledger/v4"):
        errors.append("Unsupported ledger version")
    stage = data.get("stage")
    if design_spec is not None:
        if not isinstance(design_spec, dict):
            return ["design must be a JSON object"], warnings
        if data.get("schema_version") == "lj-results-ledger/v4" or "schema_version" in design_spec:
            errors.extend(validate_spec(design_spec))
        elif not str(design_spec.get("cluster_unit") or "").strip():
            errors.append("legacy design requires a cluster unit")
        else:
            warnings.append("legacy design checked for cluster and covariate compatibility only")
    if design_spec and design_spec.get("stage") not in (None, stage):
        errors.append("Design and ledger stages differ")
    if not isinstance(stage, str) or stage not in VALID_STAGES:
        errors.append(f"`stage` must be one of {sorted(VALID_STAGES)}, got {stage!r}")
        stage = "confirmatory"

    ceiling = data.get("claim_ceiling")
    if not isinstance(ceiling, str) or ceiling not in VALID_CEILINGS:
        errors.append(f"`claim_ceiling` must be one of {sorted(VALID_CEILINGS)}, got {ceiling!r}")
    if stage == "exploratory" and ceiling not in ("associational/exploratory", "qualitative_descriptive"):
        errors.append("`stage: exploratory` must cap `claim_ceiling` at 'associational/exploratory' or 'qualitative_descriptive'")

    for hk in ("data_sha256", "script_sha256", "design_spec_sha256", "environment_sha256", "result_sha256", "design_sha256", "run_sha256", "run_manifest_sha256", "analysis_data_sha256"):
        required = stage == "confirmatory" and hk in ("data_sha256", "script_sha256")
        if (required or hk in data) and not (isinstance(data.get(hk), str) and re.fullmatch("[0-9a-fA-F]{64}", data[hk])):
            errors.append(f"`{hk}` must contain 64 hexadecimal SHA-256 characters")

    models = data.get("models")
    if not isinstance(models, list) or not models:
        errors.append("`models` must be a non-empty list")
        return errors, warnings

    spec_cluster = str((design_spec or {}).get("cluster_unit") or "").strip().lower()
    forbidden = (design_spec or {}).get("forbidden_circular_covariates", [])
    if not isinstance(forbidden, list):
        errors.append("invalid forbidden covariate list")
        forbidden = []
    forbidden_covs = {str(c).strip().lower() for c in forbidden if str(c).strip()}

    seen_models = set()
    for idx, m in enumerate(models, start=1):
        if not isinstance(m, dict):
            errors.append(f"model {idx} must be an object")
            continue
        mid = m.get("model_id")
        if not isinstance(mid, str) or not mid.strip() or mid != mid.strip() or mid in seen_models:
            errors.append(f"model {idx} must have a unique nonempty model_id")
            continue
        seen_models.add(mid)
        paradigm = m.get("paradigm")
        if not isinstance(paradigm, str) or paradigm not in VALID_PARADIGMS:
            errors.append(f"[{mid}] invalid `paradigm`: {paradigm!r}")
            continue

        if paradigm == "qualitative_or_mixed":
            if type(m.get("n_analysis")) is not int or m["n_analysis"] <= 0 or not str(m.get("coding_reliability_or_audit") or "").strip():
                errors.append(f"[{mid}] qualitative_or_mixed model requires `n_analysis` and `coding_reliability_or_audit`")
            continue

        # Gate 1: Sample Attrition Conservation
        n_raw = m.get("n_raw")
        n_an = m.get("n_analysis")
        reshape = m.get("reshape_mode", "row_filter")
        steps = m.get("attrition_steps")
        if type(n_raw) is not int or type(n_an) is not int or n_raw <= 0 or n_an <= 0:
            errors.append(f"[{mid}] `n_raw` and `n_analysis` must be positive integers")
        elif reshape == "row_filter":
            if not isinstance(steps, list):
                errors.append(f"[{mid}] `attrition_steps` must be a list")
            else:
                dropped_sum = 0
                for st in steps:
                    if not isinstance(st, dict):
                        errors.append(f"[{mid}] invalid attrition step")
                        continue
                    d = st.get("dropped")
                    rsn = str(st.get("reason") or "").strip()
                    if type(d) is not int or d < 0 or not rsn or not isinstance(st.get("reason"), str):
                        errors.append(f"[{mid}] each attrition step requires non-negative int `dropped` and non-empty `reason`")
                    else:
                        dropped_sum += d
                if n_raw - dropped_sum != n_an:
                    errors.append(f"[{mid}] Attrition mismatch: n_raw ({n_raw}) - sum(dropped) ({dropped_sum}) != n_analysis ({n_an})")
        elif reshape == "aggregated_or_imputed":
            if not str(m.get("unit_conversion_note") or "").strip():
                errors.append(f"[{mid}] `reshape_mode: aggregated_or_imputed` requires non-empty `unit_conversion_note`")
        else:
            errors.append(f"[{mid}] unknown `reshape_mode`: {reshape!r}")

        # Gate 2: Cluster / Pseudoreplication Parity
        c_unit = str(m.get("cluster_unit") or "").strip()
        re_spec = str(m.get("random_effects_or_cluster_se") or "").strip()
        n_clus = m.get("n_clusters")
        if not c_unit:
            errors.append(f"[{mid}] missing `cluster_unit`")
        elif spec_cluster and c_unit.lower() != spec_cluster:
            errors.append(f"[{mid}] `cluster_unit` ({c_unit!r}) disagrees with design-spec.json ({spec_cluster!r})")
        if type(n_an) is int and type(n_clus) is int:
            if n_clus > n_an or n_clus <= 0:
                errors.append(f"[{mid}] invalid `n_clusters` ({n_clus}) relative to `n_analysis` ({n_an})")
            if n_an > n_clus and (not re_spec or re_spec.lower() in ("none", "iid", "unclustered")):
                errors.append(
                    f"[{mid}] Pseudoreplication detected: n_analysis ({n_an}) > n_clusters ({n_clus} {c_unit}), "
                    f"but `random_effects_or_cluster_se` is {re_spec!r}"
                )
        elif n_clus is not None or c_unit.lower() not in ("single_obs_per_unit", "independent_row"):
            errors.append(f"[{mid}] must report integer `n_clusters` when `cluster_unit` is {c_unit!r}")

        # Gate 3: Detection / Sampling-Effort Gate
        det_eff = str(m.get("detection_or_effort_handling") or "").strip()
        if not det_eff:
            errors.append(f"[{mid}] missing `detection_or_effort_handling` (specify offset/detection model or 'N/A: <reason>')")

        # Gate 4: Circular-Covariate DAG Gate
        covs = m.get("covariates", [])
        if not isinstance(covs, list) or any(not isinstance(c, str) or not c.strip() for c in covs):
            errors.append(f"[{mid}] invalid covariates")
            covs = []
        covs = [c.strip() for c in covs]
        allow_just = str(m.get("dag_allowlist_justification") or "").strip()
        overlap = [c for c in covs if c.lower() in forbidden_covs]
        if overlap and not allow_just:
            errors.append(f"[{mid}] Circular covariate violation: {overlap} listed in `forbidden_circular_covariates` without `dag_allowlist_justification`")

        # Gate 5: Null / Synthetic / PPC Sanity Probe
        probe = m.get("sanity_probe") or {}
        if not isinstance(probe, dict) or not str(probe.get("method") or "").strip():
            if stage == "confirmatory":
                errors.append(f"[{mid}] confirmatory model requires `sanity_probe` (`method`, `passed`, `summary`)")
            else:
                warnings.append(f"[{mid}] exploratory model has no `sanity_probe` yet")
        elif stage == "confirmatory" and probe.get("passed") is not True:
            errors.append(f"[{mid}] confirmatory model `sanity_probe.passed` must be true")

        # Gate 6: Paradigm-specific estimate checks
        ests = m.get("estimates")
        if not isinstance(ests, list) or not ests:
            errors.append(f"[{mid}] `estimates` must be a non-empty list")
            continue

        if paradigm == "bayesian" and stage == "confirmatory" and m.get("ppc_status") != "passed":
            errors.append(f"[{mid}] confirmatory Bayesian model requires `ppc_status: 'passed'`")

        terms = set()
        for est in ests:
            term = est.get("term") if isinstance(est, dict) else None
            if not isinstance(term, str) or not term.strip() or term != term.strip() or term in terms:
                errors.append(f"[{mid}] missing or duplicate estimate term")
                continue
            terms.add(term)
            if "se" in est and (not _is_finite_num(est["se"]) or est["se"] < 0):
                errors.append(f"[{mid}:{term}] invalid standard error")
            error = ratio_error(est, legacy=data.get("schema_version") != "lj-results-ledger/v4")
            if error:
                errors.append(f"[{mid}:{term}] {error}")
            if not _is_finite_num(est.get("estimate")):
                errors.append(f"[{mid}:{term}] `estimate` must be a finite number")
            if paradigm in ("frequentist", "bayesian"):
                iv = est.get("interval")
                if not (isinstance(iv, list) and len(iv) == 2 and _is_finite_num(iv[0]) and _is_finite_num(iv[1]) and iv[0] <= iv[1]):
                    errors.append(f"[{mid}:{term}] `interval` must be [low, high] with low <= high")
            if paradigm == "frequentist":
                pv = est.get("p_value")
                if pv is not None and (not _is_finite_num(pv) or float(pv) < 0.0 or float(pv) > 1.0):
                    errors.append(f"[{mid}:{term}] frequentist `p_value` must be in [0, 1]")
            elif paradigm == "bayesian":
                is_analytic = str(m.get("sampler") or "").lower() in ("analytic", "conjugate")
                if not is_analytic:
                    rhat = est.get("rhat")
                    ess = est.get("ess_bulk")
                    if not _is_finite_num(rhat) or not 0 < float(rhat) <= 1.05:
                        if stage == "confirmatory":
                            errors.append(f"[{mid}:{term}] confirmatory MCMC Bayesian `rhat` must be <= 1.05, got {rhat!r}")
                        else:
                            warnings.append(f"[{mid}:{term}] exploratory Bayesian `rhat` missing or > 1.05 ({rhat!r})")
                    if not _is_finite_num(ess) or float(ess) < 100:
                        if stage == "confirmatory":
                            errors.append(f"[{mid}:{term}] confirmatory MCMC Bayesian `ess_bulk` must be >= 100, got {ess!r}")
                        else:
                            warnings.append(f"[{mid}:{term}] exploratory Bayesian `ess_bulk` missing or < 100 ({ess!r})")
            elif paradigm == "information_theoretic":
                if not _is_finite_num(est.get("delta_ic")) and not _is_finite_num(est.get("weight")):
                    errors.append(f"[{mid}:{term}] information_theoretic entry requires `delta_ic` or `weight`")

    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate results-ledger.json across 6 statistical & provenance gates.")
    ap.add_argument("ledger", type=Path, help="Path to results-ledger.json")
    ap.add_argument("--design-spec", type=Path, default=None, help="Optional design-spec.json to cross-check cluster_unit & circular covariates")
    ap.add_argument("--write-hash", action="store_true", help="Compute and stamp canonical ledger_sha256 into ledger on PASS")
    ap.add_argument("--data-file", type=Path, help="Check actual input bytes against data_sha256")
    ap.add_argument("--script-file", type=Path, help="Check actual analysis script bytes")
    ap.add_argument("--environment-file", type=Path, help="Check environment manifest bytes")
    ap.add_argument("--require-inputs", action="store_true", help="Fail if data, code, design or environment cannot be checked")
    ap.add_argument("--json", action="store_true", help="Output JSON validation result")
    args = ap.parse_args(argv)

    if not args.ledger.is_file():
        print(f"FAIL: ledger file not found: {args.ledger}", file=sys.stderr)
        return 1
    if args.design_spec is not None and not args.design_spec.is_file():
        print(f"FAIL: --design-spec file not found: {args.design_spec}", file=sys.stderr)
        return 1
    try:
        prior = args.ledger.read_bytes()
        data = loads(prior)
        spec_bytes = args.design_spec.read_bytes() if args.design_spec else None
        spec = loads(spec_bytes) if spec_bytes is not None else None
    except (ValueError, OSError):
        ap.error("unreadable, ambiguous or nonfinite input")

    if not isinstance(data, dict) or (args.design_spec and not isinstance(spec, dict)):
        ap.error("ledger and design must be JSON objects")
    errors, warnings = validate_ledger(data, spec)
    inputs = {"data": args.data_file, "script": args.script_file,
              "design_spec": args.design_spec if args.require_inputs or data.get("design_spec_sha256") else None,
              "environment": args.environment_file}
    observed, issues = input_digests(data, inputs)
    errors.extend(issues)
    if "design_spec" in observed and observed["design_spec"] != hashlib.sha256(spec_bytes).hexdigest():
        errors.append("design changed while checking")
    absent = sorted(set(inputs) - observed.keys())
    if absent:
        (errors if args.require_inputs else warnings).append("Unverified input bytes: " + ", ".join(absent))
    try:
        computed_sha = compute_canonical_ledger_hash(data)
    except (TypeError, ValueError):
        errors.append("non-canonical numeric value")
        computed_sha = ""
    existing_sha = str(data.get("ledger_sha256") or "").strip()

    if not args.write_hash and existing_sha and existing_sha != computed_sha:
        errors.append(f"`ledger_sha256` mismatch (recorded={existing_sha[:12]}, computed={computed_sha[:12]}). Re-run with --write-hash.")

    if not errors and args.write_hash:
        data["ledger_sha256"] = computed_sha
        try:
            write_revision(args.ledger, json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                           hashlib.sha256(prior).hexdigest())
        except RuntimeError:
            errors.append("409: ledger changed while checking")

    ok = len(errors) == 0
    payload = {"ok": ok, "stage": data.get("stage"), "ledger_sha256": computed_sha, "errors": errors, "warnings": warnings}
    payload["observed_sha256"] = observed
    payload["checks"] = checks(flags=["validation_failed"] if errors else ["ledger_structure_only"] if absent else ["inputs_checked"])
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if ok:
            print(f"PASS: ledger checks only, no reproduction or use approval (stage={data.get('stage')}, models={len(data.get('models', []))}, sha256={computed_sha[:12]})")
            for w in warnings:
                print(f"  WARN: {w}")
        else:
            print("FAIL:\n- " + "\n- ".join(errors), file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
