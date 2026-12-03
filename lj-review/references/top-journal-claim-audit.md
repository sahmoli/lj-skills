# Top-Journal Claim–Evidence & Buried-SI Audit Rubric (Corpus-Grounded)

> **Evidence basis:** Forensic PDF + Methods + Extended Data/SI audit of 38 published ecology/conservation Research Articles (local dataset `top-ecology-corpus-2020-2026/pilot_anatomy.jsonl`). Calibrated to flag **consequential contradictions in estimates, uncertainty, identification, or scope** — including inside accepted *Nature/Science/NEE* manuscripts — without nitpicking stylistic preferences or valid modeling assumptions.

## Six High-Signal Forensic Checks

1. **Title/Abstract Verb Ceiling vs. Identification Design:**
   - Flag causal active verbs (`halts`, `drives`, `increases`, `causes`) whenever the underlying design is cross-sectional, uncontrolled Before-After (`Xiong 2026 Science` vs. restrained `Feng 2026 Biol. Conserv.`), or censored (`Di Marco 2018 Nat. Commun.` p.7–8 censoring HFP decreases to zero while titling *"drive changes"*).
   - Verify that the modeled outcome matches the headline construct (`Di Marco 2018` p.3, 8: 88.5% static threatened-status retention vs. 3.6% genuine uplisting; `Shipley 2024 Science`: aquatic PUFA density has zero richness slope).
2. **Consequential Abstract–Results–Caption Contradictions:**
   - Flag substantive mismatches in sign, significance, or sample denominator between Abstract, Results, and Figure captions.
   - *Corpus precedents:* `Atkinson 2022 Ecol. Lett.` Abstract (p.2) states variability decreased with restoration age whereas Results (p.6) report `LnCVR = -0.005, p = 0.15` and Discussion (p.9) states *"no evidence that biodiversity variability changed with time"*; `Bradfer-Lawrence 2025 NEE` Abstract claims "more bird and plant" richness while Fig. 3 shows flat plant richness; `Frans & Liu 2024 NEE` states 16% predictor reuse in text/Fig. 3c vs. 26% in Fig. 4 caption.
3. **Floor / Cliff / Inverse-Folding Denominator Audit:**
   - Inspect baseline floors (`Poorter 2021 Science`: 12-attribute mean "78% at 20 yr" pulled upward by `SLA 85%` and `WD 76%` `t_0` floors while composition/biomass sit at ~33%), binary cliff cutoffs (`Senior 2024 Nature`: `SPS==100` cutoff drops 91%→25% when relaxed), overshoot folding & variance imputation (`Moreno-Mateos 2017 Nat. Commun.` p.4–5: `Z=Xr²/X` folds 36.1% overshoots into positive debt; 79% missing variances mean-imputed), and `Start`-omitted ratios (`Jones 2018 → Larkin 2019`).
4. **Whole-Assemblage Dilution, Opposing Guilds & True-Zero Truncation Audit:**
   - Whenever a paper headlines total richness, total biomass, or pooled mean response ratios, check whether pooling masks severe guild-level decline (`Hua 2023 NEE` SI Table S2: pooling non-forest winners dilutes forest-dependent deforestation decline from `-1.124` to near-zero `-0.044`), hides opposite-signed guild trajectories (`Xiong 2026 Science` large `+232%` vs. small `-18%`; `Haase 2023 Nature` stagnant native posterior prob `0.61` vs. alien `+3.9%/yr`; `Vítovcová 2024 Biol. Conserv.`), or silently drops all-zero specialist sites (`Bradfer-Lawrence 2025`, `Katayama 2024`).
5. **Buried Methods / Extended Data / SI Fragility Scan:**
   - Always inspect Extended Data Tables and SI before signing off:
     - *Spatial/network autocorrelation omitted from inferential tests* (`Bourgoin 2024 Nature` ED Table 1 `F=2,141`; `Haase 2023 Nature` p.9–10);
     - *Leverage or alternative-layer fragility* (`Hua 2023 NEE` SI Table S4: dropping 2 extreme-climate studies shifts $p$ from `0.055/0.064` to `0.203/0.318` and removing custom weights drops $R^2$ from `0.748` to `0.227`; `Ceaușu 2025 NEE` p.12: MapSPAM vs. EarthStat sign flips; `Mo 2023 Nature`: 82% pixel-level directional divergence behind "12% global agreement");
     - *Omitted uncertainty propagation & temporal decay* (`Sala 2021 Nature` p.3 ¶4 & Methods p.12: `1.47 Pg yr⁻¹` aqueous Year-1 benthic CO2 falls 60% to `0.58 Pg` by Year 9, carbon/fisheries uncertainty propagation omitted, unprotected triple-benefit ocean area = `0.3%` in Fig. 2a);
     - *PRISMA & publication-bias red flags* (`Trepel 2024 NEE` SI Fig. S9 PRISMA counts *"estimates based on the memory of the investigating team"*; Table S4 funnel-plot asymmetry in 9/26 responses including $|z|=9.81\text{–}16.00$).
6. **Symmetry, Attrition & Reference-Baseline Audit:**
   - Check whether pressure withdrawal/rewilding is inferred from pressure-addition or fencing-out exclosures (`Trepel 2024`, `Burton 2024`), whether `SFTS` suffers selective clearing attrition (`Bourgoin 2024` ED Fig. 8–9), and whether undisturbed-reserve references inflate baselines (`Mo 2023` Type 2 vs. Type 1 `+47 Gt C`).

## Severity Calibration
Promote an issue to **Major / Blocking** whenever fixing it could materially alter a headline **estimate, uncertainty interval, causal identification ceiling, or geographic/taxonomic scope** (including unpropagated model uncertainty even if the point-estimate sign survives, as in `Sala 2021`). Keep valid scoping assumptions (e.g., transparent LP scenario assumptions in `Strassburg 2020`) and stylistic preferences strictly in **Minor / Advisory**.
