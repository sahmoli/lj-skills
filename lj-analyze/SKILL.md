---
name: lj-analyze
description: "Audit data cleaning and execute/validate quantitative, Bayesian, or mixed-methods analyses with attrition conservation, clustering parity, DAG circularity screening, null probes, and SHA-256 results-ledger.json. Not for: pre-data design (lj-design), publication figures (lj-figure), or manuscript drafting (lj-write)."
---

# lj-analyze

Guard the empirical bridge between study design (`design-spec.json`) and figures/manuscript prose (`results-ledger.json`) so silent sample drops, pseudoreplication, circular predictors, and unprobed model bugs never reach a draft.

## Stage & Paradigm Flexibility ([references/analysis-protocol.md](references/analysis-protocol.md))
- **`stage: exploratory` vs `confirmatory`:** Exploratory analyses never block rapid iteration — `validate_analysis.py` emits advisory warnings and locks `claim_ceiling: "associational/exploratory"` so downstream `lj-write` automatically blocks causal verbs (`drives`, `determines`) and `lj-figure` marks exploratory status. Confirmatory manuscript runs enforce all six gates strictly (`fail-closed`).
- **Four Supported Paradigms (`paradigm` discriminated union):**
  - `frequentist`: point estimate, uncertainty interval (`ci_95`), exact `p_value` + test statistic/`df` + denominator `n_analysis` (`n_clusters`).
  - `bayesian`: posterior summary (`median` / `mean`), credible interval (`cri_95` / `hdi_95`), convergence diagnostics (`rhat <= 1.05`, `ess_bulk >= 100`), and posterior predictive check (`ppc_status`) — never forces frequentist $p$-values.
  - `information_theoretic`: `delta_aicc` / `elpd_diff`, model weights, and out-of-sample predictive check.
  - `qualitative_or_mixed`: corpus size, unit of coding, inter-coder/audit reliability, and disconfirming-case check.

## Six Deterministic Gates ([scripts/validate_analysis.py](scripts/validate_analysis.py))
1. **Per-Model Attrition Conservation:** `n_raw` → explicit `attrition_steps` (row exclusions, missingness imputation, or documented unit aggregation/rarefaction) → `n_analysis`.
2. **Cluster / Pseudoreplication Parity:** Verifies `cluster_unit` (site, camera, individual, study, classroom) matches `random_effects_or_cluster_se` (`n_clusters` logged explicitly alongside `n_observations`).
3. **Detection & Sampling-Effort Gate:** Requires explicit effort offset / occupancy detection model (`p`) on observational survey data, or justified `"N/A (controlled/non-survey)"`.
4. **Circular-Covariate DAG Gate:** Blocks covariates sharing mathematical/remote-sensing inputs with the outcome (`forbidden_circular_covariates` from `design-spec.json`, unless justified in `dag_allowlist_justification`).
5. **Null / Synthetic Sanity Probe:** Confirms permutation null, synthetic parameter recovery, or prior/posterior predictive check before trusting complex hierarchical models.
6. **Canonical Provenance Hash (`ledger_sha256`):** Stamps deterministic SHA-256 over canonicalized model estimates + `data_sha256` + `script_sha256` into `results-ledger.json`.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [shared inference exclusions](../_shared/exclusions.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md).
