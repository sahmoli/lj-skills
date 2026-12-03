# Day Mode — Selection, Operationalization & Falsification Forge (`Select`)

Single source of truth for **Day Mode (`日间严苛锻造`)**: converting Night-Mode anomalies or candidate leads into answerable, non-circular, scope-honest research questions.

## 1. Goal-Claim Routing & Honest Descriptive Exit (`四类目标主张`)
Before demanding a causal hypothesis, classify the question's target estimand (`Pearl & Mackenzie 2018`; `Hernán 2018`; `Lundberg et al. 2021`):
1. **`description` (描述 / 测量):** Estimating a prevalence, distribution, temporal trend, or baseline pattern without pretending it is causal.
   - **Honest Descriptive Exit (`descriptive_exit`):** If basic facts, measurement baselines, or spatial/temporal patterns are not yet established (`Chamberlin 1890`: *first full facts, then interpretations*), **exit cleanly as a valuable precise description**. Do **not** fabricate a weak causal hypothesis or HARKed rationale (`Kerr 1998`). Still require: explicit target estimand, unit/scale, construct-proxy alignment, and generalizability boundary.
2. **`causal` (因果机制):** Explaining which generating process produced the pattern (requires non-strawman `H_alt`, low free parameters, and a discriminating contrast).
3. **`prediction` (预测):** Out-of-sample forecasting accuracy on a defined target population/horizon (never smuggle predictive features as causal levers).
4. **`intervention` (干预 / 政策):** Estimating the counterfactual effect `do(X)` of an actionable management or experimental manipulation.

## 2. Popperian Free-Parameter & Platt Strong-Inference Gate (`causal` / `intervention`)
- **Popperian Prohibition Check (`Popper 1934/1963`; `Pólya 1945`):** Count the implicit free parameters and post-hoc escape hatches. A crisp question forbids concrete observable outcomes; vague qualifiers ("may influence under certain conditions") are unfalsifiable and must be tightened.
- **Platt Strong-Inference Tree (`Platt 1964`):** State the focal mechanism `H` AND at least one **serious, non-strawman rival generating process `H_alt`** (e.g., sampling/detectability artefact, demographic sorting, confounding driver, or competing physical/biological mechanism), plus the **decisive contrast** where `H` and `H_alt` make opposite or non-overlapping predictions.
  - **Reject Pseudo-Rivals (`伪竞争假说`):** "Null hypothesis / no effect / random noise / other unmeasured factors" is **NOT** a rival mechanism. Name what concrete process would generate the same pattern if `H` is false.
- **Model-System Leverage (`Brenner 2002`):** Ask whether the chosen study system strips away nuisance variance cleanly or buries the signal.

## 3. Construct-Proxy Gap & Proxy-Circularity Screen (`构念操作化审查`)
Abstract constructs cannot be measured directly; every operationalization introduces a gap (`Cronbach & Meehl 1955`; `Flake & Fried 2020`; `Jacobs & Wallach 2021`):
1. **Explicit Triplet:** For both focal predictor/condition and outcome, write:
   - `Construct (理论构念)` → `Proxy / Operationalization (实际可测代理)` → `Alignment Gap & Campbell/Goodhart Risk (错位边界与异化风险)`.
   - Canonical warning (`Obermeyer et al. 2019`): using *healthcare expenditure* as a proxy for *health need* systematically under-identifies underserved patients with unequal access. Likewise in ecology: *camera-trap detection rate* ≠ *true abundance*; *online search volume* ≠ *conservation funding*; *composite threat index* ≠ *extinction risk*.
2. **Proxy-Circularity Screen (Hard Fail):** Reject questions whose predictor and outcome share mathematical definitions, remote-sensing bands, or composite-index components (e.g., NDVI-derived greenness predicting an NDVI-derived biomass product; cost-derived risk score predicting healthcare cost; habitat-suitability score predicting a model built on the same climate layers).

## 4. Yarkoni Generalizability & Four-Unit Screen (`泛化边界与四重单位`)
- **Four-Unit Check:** Verify separately: (1) observation/sampling unit, (2) mechanism-bearing unit, (3) spatial & temporal grain/extent, and (4) decision/intervention unit. Large `N` at the wrong unit cannot rescue an unidentifiable mechanism.
- **Yarkoni Random-Effect Boundary (`Yarkoni 2020/2022`):** Explicitly distinguish dimensions treated as **sampled random effects** (which support generalization) from dimensions held **fixed** (e.g., a single site, a single stimulus video, one sensor model, one year, one species). Verbal claims must be capped at the exact sampled scope — never inflate a 1-site or 1-stimulus finding into a universal law.

## 5. Six-Criterion Gate (`pass / fail / unknown`) & 30-Second Elevator Cap
Evaluate each survivor on `Anomaly`, `Mechanism (or Estimand for descriptive exit)`, `Falsifiability (or Measurement Validity)`, `Feasibility`, `Consequence (So What?)`, and `Fit`. Never hide `unknown` inside a numeric score; unverified live facts stay `⚠待核`.
- **30-Second Elevator Test:** A colleague outside the narrow sub-specialty must be able to restate the empirical puzzle/estimand, why it matters, and the killer contrast (or measurement scope) in ≤30 seconds.
- **Tiered Scope Cap:** Match complexity to the vehicle (`course/undergrad`, `summer/pilot`, `PhD/flagship`) — never pad a sharp question with defensive sub-clauses.
- **Portfolio Ordering (Multiple Survivors):** Expose the trade-off across (a) grounded conventional core, (b) Uzzi-calibrated atypical bridge, and (c) high-upside probe with a 30-minute kill test (`→ lj-design`).

Validate saved Day-Mode cards with `scripts/validate_select.py` (`validate_question.py --mode select`). Screen causal and statistical premises against [shared inference exclusions](../../_shared/exclusions.md).
