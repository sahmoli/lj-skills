# Night Mode — Exploration & Structure-Mapping Engine (`Explore`)

Single source of truth for divergent question discovery (**Night Mode / 暗夜探索账本**). Return an **unranked** candidate pool and explicitly defer Day-Mode hypothesis pruning so premature commitments do not induce "waving gorilla" inattentional blindness (`Yanai & Lercher 2020`).

## 1. Night-Mode Protections (Why We Do Not Demand `H1 vs H2` Yet)
- **Anomaly-First Logging:** Record raw anomalies, outliers, stubborn measurement residuals, and contradictions verbatim before naming a mechanism (e.g., anomalous clusters, unexplained variance, or cases where textbook expectations visibly break).
- **Timed Deliberate Ignorance (`Alon`):** When entering a new topic or inspecting raw data, generate 2–3 native observations or structural sketches *before* reading review syntheses or prompting an AI for "top gaps", preventing literature anchoring and gap-spotting monotony (`Sandberg & Alvesson 2011`).
- **Anti-Collapse Diversity Rule (`Si et al. 2025`):** Unconstrained LLM brainstorming suffers ~95% semantic homogenization collapse across repeated samples. Never ask for "10 ideas on X"; force orthogonal **relational moves** below so each candidate comes from a genuinely distinct structural generator.
- **No Numeric Scoring / No Ranking:** Keep the pool unranked (`不排序`). Ranking before verification rewards fluent clichés over fragile high-upside anomalies.

## 2. Structure-Mapping Bar (`Gentner 1983`)
Align **relational skeletons**, never surface topic words:
1. Strip the focal phenomenon to its core relation (e.g., connectivity percolation on a network, critical slowing down near a regime shift, feedback amplification, Pareto trade-off, allometric scaling, selection/filtering, bet-hedging under noise, spatial self-organization).
2. Import theory from a distant domain that owns that exact mathematical or causal relation.
3. **Prediction bar:** retain an analogy only if a relation true in domain B yields a **non-trivial, checkable prediction** in domain A. Pure renaming is discarded and logged under `【丢弃的】`.
4. **Disanalogy / breakpoint:** explicitly name where the mapping breaks — the breakdown point often yields the sharpest empirical question.

## 3. Calibrated Atypicality Guardrail (`Uzzi et al. 2013`)
Highest-impact science pairs a **conventional, well-grounded core** (85th–95th percentile conventionality: tractable study system, established measurement, clear baseline) with **one** atypical structural bridge in the 10th-percentile tail (`越远 ≠ 越好`).
- Flag candidates that stack an exotic analogy + speculative mechanism + unverified system as `speculative, Uzzi-stacked`.
- Avoid first-association clichés (e.g., reflexively mapping every patch network to `R0=1` unless it predicts a specific measurable threshold).

## 4. Orthogonal Generation Moves (Anti-Collapse Generators)
- **Anomaly / Outlier Excavation:** Follow the residual or excluded data slice instead of masking it into a blacklist.
- **Problematization / Assumption Inversion (`Davis 1971`; `Alvesson & Sandberg 2011`):** Identify a background assumption treated as settled fact (in-house, root metaphor, or field-wide) and ask where it flips.
- **Scale / Axis Transfer:** Invert predictor and response, shift spatial/temporal grain by an order of magnitude, or inspect an empty cell in a taxon × disturbance matrix.
- **Outside-In Horizon:** Trace an emerging policy, infrastructure, energy, land-tenure, or sensor/AI shift that creates a natural experiment before the literature names it.
- **Outcome Back-Derivation:** State a concrete management/scientific decision that currently lacks decisive evidence and back-derive the minimum discriminating observation.

## 5. Honesty Floor & Handoff to Day Mode
- Every priority or novelty lead starts `⚠待核` until verified via `lj-search` + `lj-fetch` + `lj-read`.
- Distinguish `grounded` (supported by cited primary work or known dataset) from `speculative` / `hypothesis-level` leads.
- Validate saved Night-Mode pools with `scripts/validate_pool.py` (`validate_question.py --mode pool`). Promote selected leads into Day Mode (`references/question-engine.md`) only when ready to commit, operationalize, or prune.
