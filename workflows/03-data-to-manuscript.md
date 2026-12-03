# Workflow 03 — Data Analysis to Zero-Drift Manuscript (`lj-skills v4.0`)

Bridge empirical modeling (`design-spec.json`) to publication figures and manuscript prose via a SHA-256-locked statistical ledger (`results-ledger.json`).

## Stage Sequence
1. **Quantitative / Bayesian Audit & Ledger Lock (`lj-analyze`):**
   - Audit raw data cleaning against `design-spec.json` (`cluster_unit`, `forbidden_circular_covariates`).
   - Run models (`frequentist`, `bayesian`, `information_theoretic`, or `qualitative_or_mixed`) plus sanity probes across the 6 quantitative gates (attrition conservation, pseudoreplication parity, effort/detection, circular-covariate DAG, sanity probe, sensitivity).
   - **[Human Gate — Ledger Lock]:** Verify and stamp `ledger_sha256` via `validate_analysis.py results-ledger.json --design-spec design-spec.json --write-hash` before drafting figures or prose.
2. **Publication Figures & Triad Preflight (`lj-figure`):**
   - Build white-ground (`#FFFFFF`) vector PDF/SVG + PNG figures linked to `ledger_sha256`, run `preflight_figure.py` + `audit_palette.py` + `audit_layout.py`, and execute the joint VLM Figure–Caption–Claim triad check.
3. **Faithful Manuscript Drafting (`lj-write`):**
   - Draft Results, Methods, Discussion, and Captions strictly from locked `results-ledger.json`, enforcing `check_drift.py --before ... --after ... --ledger results-ledger.json` (zero Unicode-minus sign flips, zero denominator drops, zero causal-verb inflation, zero AI slop).
4. **Dual-Registry & Passage-Support Citation Audit (`lj-cite`):**
   - Run `extract_citations.py` + `verify_claims.py --bibtex-out verified.bib --wanted-out unverified-wanted.md` (`existence ≠ support`).
