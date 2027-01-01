# LJ Write Prose Engine (`v4.0` · Light-Touch Architecture for Frontier Models)

Load this reference for research proposals, substantial manuscript drafting, or genre calibration. Keep linguistic synthesis fluid: enforce **architecture, layer separation, attested terminology, and claim bounds**, never mechanical sentence-length quotas or template boilerplate.

---

## 1. Genre Architecture

### A. Research Proposals & Pre-Analysis Protocols (Single-File Two-Layer Default)
A top-journal or grant proposal must convince a busy Senior Editor in five minutes upstairs while satisfying a skeptical quantitative referee downstairs:

- **Layer 1 — Main Proposal (Story & Core Design ONLY, sized to venue limits rather than fixed quotas):**
  - **Title:** One clean, active question or declarative phrase capturing the ecological/scientific tension; avoid colon-plus-three-noun-list subtitles unless venue convention favors a method tag.
  - **Abstract (bounded by venue limit, citation-free unless venue-required):** `Context` (what appears true at coarse scale) → `But / Paradox` (concrete empirical anomaly or scale mismatch that breaks that view) → `Therefore / Design` (the discriminating test across named scales/domains) → `Payoff` (what changes for theory or conservation monitoring regardless of which hypothesis wins).
  - **1. The Scientific Puzzle & Competing Hypotheses:** Build tension from primary numbers rather than generic literature inventories; let paragraph structure follow the sharpest argument rather than a fixed count. Where multiple rivals compete, a clean comparison table (`Table 1`) stating mechanisms, directional predictions, and falsifiers in plain scientific English often clarifies the test (keep raw Bonferroni tail fractions and unresolved-point hull notation downstairs in Layer 2; never put unescaped `|` bars inside Markdown table cells).
  - **2. Study System & Discriminating Design:** Organize subsections proportionally to design complexity so the reader sees *why* the spatial domains, temporal window, bias-adjusted sampling, and metrics separate the competing hypotheses, using attested field vocabulary.
  - **3. Planned Figures & Execution Sequence:** Crisp 1–2 sentence figure concepts and ordered milestones.
- **Layer 2 — `## Statistical & Technical Protocol` (Compact Specification Appendix):**
  - Houses **all** operational and edge-case specifications: exact CRS/pixel counts (`834 × 834`), DEM-void and `50%` tie-breaking rules, exhaustive `1..K` sampling-stratum definitions, ratio-estimator and unresolved-label outer-hull equations, `QA` bitmasks, permutation-null mechanics, multiplicity family sizes, and repository/licensing compliance.
  - **Anti-Ratchet Rule:** When `lj-review` or `lj-review (multi-model mode)` identifies an analytical edge case, fix the design and record the rule in Layer 2—never clutter Layer 1 with defensive caveats (`"making no claim to..."`, `"strictly bounded to..."`).

### B. Empirical IMRaD Manuscripts
- **Introduction:** Move from an empirical tension or conceptual blind spot directly to the decisive question (`Opening → Challenge → Action`). Cite prior studies as evidence for premises in the tension, not as a chronological catalog.
- **Methods:** Write clear, reproducible narrative paragraphs ordered by scientific logic; move exhaustive parameter tables, bitmasks, and sensitivity permutations to SI Methods when they interrupt comprehension.
- **Results:** Lead every paragraph with the substantive pattern, contrast, and magnitude (`estimate + uncertainty + unit + n`), never with the statistical test mechanics (`"We ran a GLMM and found..."`).
- **Discussion:** Open with the study's concrete delta relative to the opening tension (`Resolution`). Separate what was directly measured from plausible mechanisms and bounded implications; include only limitations that alter what a reader should infer.

### C. Captions & Point-by-Point Reviewer Responses
- **Captions:** State the phenomenon/comparison shown, domain and sample denominator, uncertainty definition, and visual encoding concisely without repeating Results commentary.
- **Reviewer Responses:** Answer directly (`Decision / Change / Exact manuscript location`), quote or summarize revised text cleanly, and skip performative flattery or defensive sparring.

---

## 2. Domain-Lexicon Inheritance (Zero Invented Pipeline Jargon)

Before naming classes, metrics, or conservation actions, anchor terminology in the project's primary literature (`dossier.md`, `rcs.jsonl`, or 2–3 target-journal papers):
- Use the discipline's ordinary nouns and verbs (`greenness-based monitoring` / `habitat monitoring`, `woody encroachment`, `lake inundation`, `open alpine meadow/steppe`, `bias-adjusted area`), not cross-domain engineering or epidemiological imports (`surveillance` outside disease ecology, `pipeline`, `Tier-2 fallback`, `ground-truth` for photo-interpretation).
- Keep one consistent term per concept across Title, Abstract, Tables, and Figures (zero synonym cycling).

---

## 3. Contrastive Micro-Exemplars (Show, Don't Lecture)

### Exemplar 1 — Title & Opening Hook
- **Bloated & Defensive ❌:**
  > *Title (21 words):* `Does Tibetan Plateau greening retain or replace baseline open alpine vegetation? Asymmetric land-cover turnover, greenness–structure decoupling, and conservation exposure`
  > *Prose:* `Making no claim to isolate independent causal effects of VPD from temperature, our parsimonious specifications are strictly bounded to out-of-sample predictive association across 834 × 834 pixel landscapes.`
- **Field-Natural *GCB* Upstairs + Protocol Downstairs ✓:**
  > *Title (10 words):* `Does Tibetan Plateau greening retain or replace open alpine habitats?`
  > *Layer 1 Prose:* `Because vapor-pressure deficit covaries tightly with summer warming, we compare competing temperature–moisture and VPD models by their ability to predict turnover across held-out mountain ranges rather than treating VPD coefficients as isolated causal effects.`
  > *Layer 2 Protocol:* `Grid & CV spec: 834 × 834 whole 30 m pixels (25.02 km, EPSG:6933); quasi-binomial logit (Papke & Wooldridge, 1996) evaluated via 100 km-buffered leave-one-range-out CV.`

### Exemplar 2 — Removing AI Structural Crutches
- **AI Crutch (`not X, but Y` + noun stack + slop) ❌:**
  > `It is worth noting that regional greening is not merely a uniform recovery process, but rather a multifaceted landscape reorganization that underscores the pivotal role of topographic ruggedness.`
- **Direct Scientific Prose ✓:**
  > `Regional greening averages across two opposing trajectories: bare-soil colonization on gentle semi-arid piedmonts and shrub or lake encroachment into rugged alpine meadows.`

---

## 4. Five Non-Negotiable Semantic Invariants

Audit every draft or edit against five invariants (enforced deterministically via `scripts/check_drift.py`):
1. **Quantity:** Numbers, signs (`−`), units, denominators (`n = ...`), and inequality operators (`p < 0.001`) remain exact.
2. **Inference Ceiling:** Observational/predictive findings never silently escalate to causal verbs (`drives`, `governs`, `causes`, `proves`, `直接导致`, `确证`).
3. **Uncertainty & Scope:** Confidence intervals, spatial/temporal support, and taxon/domain boundaries survive intact; unsupported gaps are marked `⚠待核`.
4. **Attribution:** Every empirical statistic or precedent claim stays attached to its verified citation; Abstract stays citation-free unless venue rules require otherwise.
5. **Layer Hygiene:** Zero broken Markdown table pipes (`|` escaped as `\lvert \rvert` inside formulas), zero AI clichés, and zero defensive legalese or bitmask clutter leaked into Layer 1 prose.
