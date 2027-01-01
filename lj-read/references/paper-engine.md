# Deep Paper Interrogation Engine (`Paper` · `lj-read v5.0`)

Bind every check to the reader's concrete `why_read` / `serves` question. Never turn paper reading into an ungrounded boilerplate checklist, never perform mental arithmetic on statistics, and never dump an upfront summary wall that induces illusion of explanatory depth (IOED).

## 1. Anti-IMRaD Reading Order & 2D Epistemic Matrix

Scientific articles are ex-post argumentative reconstructions (`Medawar 1964`), not chronological laboratory logs. When author framing risks spin (`Boutron 2014`), read **outside-in**:
1. **Stage 0 Preflight & Vault Radar** (`preflight_work.py --md paper.md --audit-code --corpus-dir corpus`) → completeness, `#figure/#table/#formula` PDF rects, `.xlsx` sheets, code files, familiar local references, and dataset collisions.
2. **Figures & Tables (`150-DPI` full page + `300-DPI` panel crop)** → inspect raw patterns, axes, denominators, and error-bar definitions *before* reading narrative spin.
3. **Methods, Supplements & Static Code** → lock down sampling frames, repeating units, exclusions, equations, and parameter grids.
4. **Results & Deterministic Numeric Verification (`verify_numerics.py`)** → audit reported numbers against figures/tables/df.
5. **Abstract, Introduction & Discussion Last** → run **Two-Way Strip** (`strip-numbers` + `strip-rhetoric`) and separate `discourse_owner` (`prior_work | author_measured | author_inference`).

### 2D Epistemic Matrix (`material_state × support_verdict`)
Never collapse "unread/missing file" and "scientifically flawed" into one label:

| Dimension | Allowed Values | Rule |
| :--- | :--- | :--- |
| **`material_state`** | `inspected` · `missing_si_or_code` · `unocred_or_truncated` | Auto-derived from `preflight_work.py`; missing Methods SI caps dependent claims at `missing_si_or_code`. |
| **`support_verdict`** | `verified` · `conditional` · `underdetermined` · `contradicted` · `abstain` | `missing_si_or_code` or `unocred_or_truncated` CANNOT receive `verified` or whole-work `contradicted` (`unreported ≠ unexecuted`). |
| **`discourse_owner`** | `prior_work` · `author_measured` · `author_inference` | Prevents misattributing Introduction literature summaries (`Swales` Move 1) as the paper's own empirical measurement (`Wineburg 1991`). |

## 2. Four-Validity Audit Grid (`Shadish, Cook & Campbell 2002`)

1. **Construct Validity (`Proxy ↔ Target Gap`):**
   - What physical/digital trace was actually recorded (e.g., camera-trap trigger rate, NDVI greenness, COI metabarcoding reads, survey self-report), and what latent theoretical construct does the title claim (e.g., true population density, ecosystem net primary productivity, viable community richness)?
   - Under what observation process (detection probability $p < 1$, taxonomic bias, sensor saturation) does the proxy decouple from the construct?
2. **Statistical conclusion validity**
   - Use [numeric checks](../scripts/verify_numerics.py) on the observed tuple. For `statcheck_p`, report the printed decimals, degrees of freedom, inequality and `alternative`. Use `less` or `greater` for a directed test. An unknown direction on a declared one-sided test requires abstention.
   - To replay a check with a reading card, attach `numeric_checks` to its proposal. A synthetic example for `t(20)=1.70, p=0.1046` is `[{"check":"statcheck_p","stat_type":"t","df":20,"stat_value":1.7,"p_operator":"=","p_reported":0.1046,"alternative":"two-sided"}]`. The verifier reads the printed precision. In a larger passage, set the check's `excerpt` to the unique literal row containing the statistic and its p value. Ambiguous or detached tokens require review. The test design and tail still require a methods check.
   - Keep `denominator` and `unit` distinct. For a signed effect give `estimate` and `claimed_direction`. Set `effect_scale: ratio` for a ratio with null value 1. For paired rows, `comparison_arms` is ordered reference then target. Give each its own `excerpt`, `subject`, `outcome`, `time_window`, `value`, denominator and unit. The arithmetic cannot establish that two rows represent a valid comparison.
   - `se_vs_sd_trap` compares the reported interval or two-group contrast with simple SD and SE interpretations. A discrepancy calls for inspection of the scale, estimation model, dependence and source labels. Do not replace the spread automatically.
   - `df_sample_audit` checks sample accounting under a specified simple design (`two_group_t` for pooled groups, `paired_t`, `anova_f` for one-way designs, `linear_model` with fitted rank). Verify exclusions and cluster handling in the actual model. Fractional or unsupported degrees of freedom cannot establish attrition.
   - `grim_grimmer` checks necessary integer-score constraints. For `partition_and_scale` confirm mutually exclusive, exhaustive groups on the same observation unit. Counts must sum exactly. Use `is_percentage: true` and the printed precision for rounded percentages. A log base, sign or scale mismatch needs source inspection.
   - The numeric report uses `lj-verify-numerics/v6`. With `--fail-on-discrepancy`, exit 1 reports a contradiction under the stated assumptions, 11 reports unverified work with no confirmed discrepancy, and 2 rejects malformed input. A clean check concerns the supplied tuple only.
3. **Internal Validity (`Causal Warrant & Rival Mechanisms`):**
   - Identify unblocked confounders, survivorship/collider conditioning, regression-to-the-mean (`baseline → change` coupling under measurement noise), shared-control covariance, or selective attrition.
   - **Strong Inference (`Chamberlin 1890` / `Platt 1964`):** Articulate at least **1 concrete rival mechanism** generating the *same* observed trace, plus **1 discriminating prediction (`killer contrast`)** that separates author mechanism $M_1$ from rival $M_2$.
4. **External & Transport Validity (`Scope Qualifiers & Main-Text vs SI Caveat Gap`):**
   - Preserve `(claim_verbatim + estimand + denominator_and_unit + scope_qualifier)` (`Peters & Chin-Yee 2025` anti-overgeneralization law).
   - Explicitly compare Main-Text/Abstract headline verbs against Extended Data / Supplementary sensitivity panels (e.g., guild masking across whole assemblages, floor/ceiling denominators, latitudinal/taxonomic coverage holes, spatial block cross-validation drop).

## 3. Domain Method-Family Failure Checklists & Formal-Twin Lenses

Activate only the checklist matching the paper's actual design (never force irrelevant items):
- **Hierarchical / GLMM / Observational Regression:** True repeating unit vs random-effect grouping; random slopes on focal predictors (`Schielzeth & Forstmeier 2009`); post-treatment or collider covariates; residual spatial/temporal/phylogenetic autocorrelation (`Ploton 2020`).
- **BACI / Quasi-Experimental / Time-Series Impact:** Parallel pre-trends; impact-driven site selection (`site chosen after extreme high/low year` → RTM); staggered intervention heterogeneity (`TWFE` negative weights); spillover into control units (`SUTVA`).
- **SDM / MaxEnt / Spatial ML:** Random k-fold CV vs spatial-block CV inflation; background pseudo-absence domain mismatch; presence-only sampling effort confounding (`road/city bias`); extrapolation outside training climate hull (`MESS`).
- **Systematic Review / Meta-Analysis:** `SE-as-SD` extraction contamination; `lnRR` vs `log10` mixing; shared-control or multi-endpoint non-independence without variance-covariance / RVE; preprint + VoR duplicate cluster counting (`work_cluster_id`); publication-bias asymmetry under high heterogeneity.
- **Remote Sensing / Nonlinear Aggregation (`Jensen's Inequality`):** Applying nonlinear ecological response $f(\cdot)$ to coarse pixel/monthly mean $\bar{X}$ when $E[f(X)] \neq f(E[X])$ (`scale variance bias`), cloud/topographic aliasing, or sensor calibration drift across Harmonized Landsat/Sentinel epochs.

## 4. Adapted Cognitive Operators & Search-Before-Accuse Discipline

- **Two-Way Strip (`双向剥离`):**
  1. *Strip-Numbers (`剥数字验机制`):* Remove p-values and percentages; state the mechanism through **observable intermediate addresses** (`where/on what unit can each causal link be observed?`). If only renamed abstract nouns remain, mark `named, not explained`.
  2. *Strip-Rhetoric (`剥修辞验裸账`):* Strip Abstract/Title booster adjectives (`"dramatic"`, `"universal"`, `"transforms"`) and compare directly against the naked table median/IQR, denominator, and variance explained.
- **Three-Tier Constraint Separation (`硬约束 / 软惯例 / 自设粉笔线`):** Separate physical/mathematical/sample-size ceilings (`hard`) from disciplinary habits (`soft`) and unforced author modeling conveniences (`chalk-line`, e.g., arbitrary dichotomization or dropping zero counts) — chalk-lines immediately yield new research openings for `serves`.
- **Test the strongest defense.** Before making a consequential accusation, inspect the paper, available supplements and code for sensitivity tests, spatial or temporal controls, exclusions and limitations. Cite the exact evidence and the mechanism of distortion. State the direction only when justified. Name any unread evidence that could reverse the conclusion.

## 5. Conversation-First Output, Obsidian Formatting & Opt-In Companion Schema

- **Default Human Reply (concise, scaled to question complexity rather than a fixed word cap):** Deliver a crisp, natural-prose answer tailored to `why_read` (no robotic headings parade, no translationese, no self-praise), embedding clickable `PDF++` verbatim clauses (`>= 5` words) or `#page=K&rect=x0,y0,x1,y1` region anchors.
- **Obsidian Folding Rule:** Inside `obsidian-hub` vaults, fold secondary audit tables or extended red-team notes inside native **`> [!abstract]-`** collapsible callouts — NEVER wrap Markdown headings/lists inside raw HTML `<details>` in Obsidian (reserve `<details>` for `plain` Markdown repos).
- **On-Demand Crystallization (`scripts/reading_surfaces.py`):**
  - Save a single high-signal finding without companion clutter: `reading_surfaces.py pin --md <slug.md> --pin-file <pins.md> --page K --quote "<>=5 verbatim words>" --note "..."`
  - Append a verified quantitative/method row to `.jsonl`/`.csv`/`.base`: `reading_surfaces.py row --out <rows.jsonl> --input <row.json> --csv-out <rows.csv> --emit-base <reading-table.base>`
  - Compile a 3-column spatial JSON Canvas X-Ray board: `reading_surfaces.py canvas --spec <spec.json> --out <xray.canvas>`
- **Opt-In Full Companion Schema (`--emit-companion`, outside `20_wiki/notes/`):**
```yaml
---
type: reading-companion
genre: paper
reading_status: complete | parked | halted
reading_gear: Triage | Probe | Forensic-Interactive | Forensic-Batch
coverage_tier: complete | complete_with_warnings | partial
material_state: inspected | missing_si_or_code | unocred_or_truncated
paper: "Full paper title"
authors: "First Author et al."
venue: "Journal (YYYY)"
source: "DOI or vault-relative PDF path"
serves: "Target project slug"
why_read: "Concrete question driving this read"
provenance: ai-draft
cssclasses: [lj-deep-read]
created: YYYY-MM-DD
---
```
Validate saved companions with `scripts/validate_companion.py` and `../_shared/note_hygiene.py anchor-check <companion.md> --strict`.
