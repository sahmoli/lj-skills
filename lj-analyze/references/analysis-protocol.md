# Quantitative, Bayesian & Mixed-Methods Analysis Protocol (`lj-analyze`)

## 1. Pre-Model Data & DAG Audit (Before Fitting)
1. **Inspect raw distributions & missingness first:** Tabulate `n_raw`, missingness per variable, unit scales, extreme values, and duplicate keys before fitting any regression.
2. **Verify independent repeating units (`cluster_unit`):** Never treat 15,000 camera-trap detections across 42 stations as $n = 15,000$ independent units; specify `n_observations` **and** `n_clusters` (`42` stations) and align random intercepts/slopes or cluster-robust standard errors.
3. **Screen circular composite indices:** Never regress an outcome $Y$ on an index $X = g(Z_1, Z_2)$ if $Y$ was derived from $Z_1$ (e.g., bioclimatic envelope outputs vs raw temperature, or biodiversity intactness indices already modeled from land-use).

## 2. `results-ledger.json` Canonical Schema (`lj-results-ledger/v3`)
```json
{
  "schema_version": "lj-results-ledger/v3",
  "stage": "confirmatory",
  "claim_ceiling": "quasi_experimental_contrast",
  "data_sha256": "<hex-hash-of-clean-input-table>",
  "script_sha256": "<hex-hash-of-analysis-script>",
  "models": [
    {
      "model_id": "M1_primary_glmm",
      "paradigm": "frequentist",
      "estimand": "Log rate ratio of nocturnal activity under high vs low human disturbance",
      "cluster_unit": "camera_site",
      "n_raw": 1420,
      "reshape_mode": "row_filter",
      "attrition_steps": [
        {"reason": "camera malfunction (<3 active trap-nights)", "dropped": 85},
        {"reason": "missing canopy covariate", "dropped": 15}
      ],
      "n_analysis": 1320,
      "n_clusters": 64,
      "random_effects_or_cluster_se": "(1 | reserve_id/camera_site)",
      "detection_or_effort_handling": "log(trap_nights) offset",
      "covariates": ["human_footprint_2020", "canopy_cover", "elevation_m"],
      "sanity_probe": {
        "method": "site_label_permutation_null",
        "passed": true,
        "summary": "500 permutations yielded median beta = 0.004, type-I rate = 0.048"
      },
      "estimates": [
        {
          "term": "human_footprint_2020",
          "estimate": 0.42,
          "scale": "log_ratio",
          "interval_type": "ci_95",
          "interval": [0.18, 0.66],
          "p_value": 0.0006,
          "df_or_stat": "z = 3.43"
        }
      ]
    }
  ]
}
```
- **Bayesian models (`"paradigm": "bayesian"`):** Each estimate carries `"estimate"` (posterior median/mean), `"interval_type": "cri_95"` or `"hdi_95"`, `"interval": [low, high]`, `"rhat": 1.002`, `"ess_bulk": 1840`, and model-level `"ppc_status": "passed"` (no `p_value` required).
- **Reshape / Imputation (`"reshape_mode": "aggregated_or_imputed"`):** When raw rows are aggregated to site-seasons or multiply imputed, document `unit_conversion_note` so `validate_analysis.py` verifies non-empty provenance instead of row-subtraction arithmetic.
