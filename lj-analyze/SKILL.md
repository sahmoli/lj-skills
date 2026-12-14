---
name: lj-analyze
description: "Analyze data or audit a rerun. 数据分析、样本守恒、复算与结果底账。"
---

# Can the result be reconstructed?

Identify the estimand and unit of independent variation before choosing an estimator. Trace the sampling process through detection, repeated visits, excluded records and missingness. Reconcile raw and analyzed counts for each model. Distinguish filtering from aggregation or imputation. Track clusters independently of row counts.

Separate exploratory results from prespecified tests. Revisit circular covariates, confounding, multiplicity, sensitivity to influential units and assumptions that identify the contrast. Choose a diagnostic that could expose failure. A permutation must respect exchangeability. A simulation check needs known truth. Bayesian sampling diagnostics and predictive checks answer different questions. For qualitative work preserve the coding trail.

For [a ledger](scripts/validate_analysis.py), key estimates by model and term. Retain units, interval meaning, sample, data, script, environment and design digests. Record the command and randomness. The seal covers the declared result. [Audit a handoff](scripts/audit_handoff.py) with explicitly supplied inputs and, if available, independently produced output. Never run received code merely to inspect it. Report which checks ran and whether the analysis was reproduced.

Consult [paradigm-specific checks](references/analysis-protocol.md) as needed. Return the estimate with uncertainty, the most consequential fragility and a justified ceiling on claims. Seek human commitment before promoting a causal or confirmatory claim.
