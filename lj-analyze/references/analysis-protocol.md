# From a design to a reproducible estimate

Define the estimand, independent unit, planned contrast and exclusion rules before fitting. Inspect the raw distributions, duplicates, missingness and detection process. Ask whether the outcome and a predictor share inputs or transformations. Hold out entire units at the scale of use. For a hierarchical sample, 120 visits to 12 sites may contain only 12 independently assigned treatments.

## Example quantitative handoff

Illustrative structure only. Compute real file digests with `python _lj/lj.py hash FILE`. The example declares an observational association. A successful structural check cannot upgrade this ceiling.

```json
{
  "schema_version": "lj-results-ledger/v4",
  "stage": "confirmatory",
  "claim_ceiling": "observational_adjusted",
  "data_sha256": "<raw CSV SHA-256>",
  "design_spec_sha256": "<design JSON SHA-256>",
  "script_sha256": "<analysis script SHA-256>",
  "environment_sha256": "<environment manifest SHA-256>",
  "command": "python analysis.py",
  "seed": 42,
  "models": [{
    "model_id": "m", "paradigm": "frequentist",
    "n_raw": 120, "n_analysis": 120, "attrition_steps": [],
    "cluster_unit": "site", "n_clusters": 12,
    "random_effects_or_cluster_se": "site intercept",
    "detection_or_effort_handling": "log exposure offset",
    "covariates": ["canopy"],
    "sanity_probe": {"method": "site permutation", "passed": true},
    "estimates": [{
      "term": "canopy", "label": "Canopy", "unit": "log_ratio",
      "estimate": 0.23, "interval_type": "ci_95", "interval": [0.08, 0.38]
    }]
  }]
}
```

For row filtering, subtract each `dropped` count with a `reason` and retain the exact analysis CSV under `analysis_data_sha256`. Repeated observations require a visit key. A reshape needs `reshape_mode: aggregated_or_imputed` and `unit_conversion_note`. Review each aggregation or imputation separately. The audit compares memberships and counts. It cannot establish that the transformation was correct.

For ratios provide `numerator` and `denominator`. Use `unit: proportion` for a fraction or `unit: %` for a percentage. If storing a rounded value declare `digits`. Prefer unrounded estimates and defer formatting to [result bindings](../../_lj/README.md).

## Checks

Use a trusted interpreter and an installation outside the received directory. Give the auditor absolute input paths when working from another directory. For intake, isolated mode with site initialization disabled prevents imports from the sender’s working directory and Python environment. This is a read-only check, not a sandbox for running submitted code.

```sh
python lj-question/scripts/validate_design_spec.py design.json
python lj-analyze/scripts/validate_analysis.py ledger.json --design-spec design.json --data-file raw.csv --script-file analysis.py --environment-file environment.txt --require-inputs --write-hash
python -I -S -B lj-analyze/scripts/audit_handoff.py --ledger ledger.json --data raw.csv --unit site --visit visit --design-spec design.json --script analysis.py --environment environment.txt --model-id m --rerun result.json
```

The [design](../../lj-question/references/design-engine.md) keeps its v3 identifier. Supply `unit_column` if the column name differs. Stamp only reviewed inputs. V4 seals all ledger keys except the seal itself. V3 uses the legacy subset. `--write-hash` is a local write. Omitting it checks the document without changing it.

Supply `--analysis-data` when filtering or reshaping. The rerun file contains the independently produced model object with matching labels, units, sample and terms. Absolute tolerance defaults to zero. State its upper bound in `tolerance.atol` before sealing. Changed counts and sign reversals fail even within tolerance. Record the command and randomness but never execute received scripts merely to inspect them.

## What a human must still decide

- **Frequentist.** Check exchangeability, residual structure, multiplicity, uncertainty and sensitivity to influential units. A permutation across nonexchangeable sites can produce a misleading null.
- **Bayesian.** Inspect prior sensitivity, chains, effective sample sizes, divergences and posterior predictions. The ledger checks declared `rhat` and `ess_bulk` for sampled models and `ppc_status` for confirmatory work. A good sampler can still fit the wrong likelihood.
- **Information-theoretic.** Compare models on a common response and sample. Inspect the candidate set and record `delta_ic` or `weight`.
- **Qualitative or mixed.** Preserve the coding trail, disconfirming cases and a reliability or audit account. A numeric rerun comparison covers quantitative results only.
