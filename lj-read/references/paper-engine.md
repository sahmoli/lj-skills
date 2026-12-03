# Deep Paper Reading Engine (`Paper` · `lj-read v4.0`)

Bind every check to the reader's `why_read` / `serves` objective; never turn deep reading into an ungrounded fill-in-the-blanks ritual or dump an upfront summary wall that induces illusion of explanatory depth (IOED).

## 1. Portable & `lj-deep-read` Companion Schema
```yaml
---
type: reading-companion
genre: paper
reading_status: complete | parked | halted
reading_gear: Triage | Probe | Forensic-Interactive | Forensic-Batch
coverage_tier: complete | complete_with_warnings | partial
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
- Generate the initial skeleton with `scripts/preflight_work.py --md <slug.md> --audit-code --emit-companion <out.md>` (always outside `20_wiki/notes/`), and validate saved companions with `scripts/validate_companion.py`.
- Anti-anchoring sequence when author framing risks spin (`Boutron 2014`): inspect **Stage 0 Preflight & Artifact Inventory → Figures/Tables (150-DPI full page + 300-DPI panel crop) → Methods/Code/Denominators → Results → Abstract/Discussion last**.
- **Ledger-First, Soft-Fold Interpretation (`Forensic-Interactive`):** Keep `## 我的预判与位移 (Clean-Room Scratchpad)` and `## 完备性体检与分母裸账` immediately visible at the top; place AI mechanism synthesis, evidence-chain reconstruction, and red-team critique inside `<details class="lj-soft-fold"><summary>展开 AI 证据链重构、隐含前提与红队证伪</summary>...</details>` with a neutral, non-spoiling summary line. Never block access to locators or raw numbers.

## 2. Artifact, Visual & Static Code Verification
1. **Preflight & Artifact Inventory First:** Record exact main-text page coverage, JATS table-cell parity, SI files, and local/external code or CSV repositories (`Zenodo`/`OSF`/`GitHub`/`Figshare`). Missing SI, un-OCRed pages, or omitted JATS table cells cap claims at `partial coverage` (`unreported ≠ unexecuted`).
2. **Load-Bearing Evidence & Anti-Generalization Chain:** Trace every central claim through:
   `claim_verbatim → estimand → denominator_and_unit (or unreported_in_source) → uncertainty target (SD vs SE vs CI) → scope_qualifier`
   Never strip population, scale, or model-condition qualifiers into generic present-tense generalizations (`Peters & Chin-Yee 2025`).
3. **Dual-Crop Figure/Table Audit:** Pair the 150-DPI full page (preserving caption & prose cross-references) with 300-DPI cropped panels to check axis baselines/log scales, unequal group denominators (`Garcia-Retamero 2010`), error-bar definitions, and prose ↔ figure ↔ table consistency.
4. **Bounded Static Code & Data Check:** When companion `.R`/`.py`/`.do`/`.csv` files exist, compare parameter trimming (e.g., silent IQR cuts), sample-size grids, exclusions, and variance/clustering denominators against Methods prose. Label discrepancies `static_code_cue (⚠待核 · 静态审计≠重跑复现)` unless code was explicitly executed.
5. **Jargon-Free Mechanism Test:** Restate the mechanism in plain causal prose; if removing insider labels leaves a tautology, record `named, not explained`.

## 3. Hidden Assumptions, Falsifier & Creative Extension
- **Load-Bearing Premise & Falsifier:** Identify the unstated assumption (external-validity leap, temporal/spatial stationarity, proxy-as-construct, baseline–change RTM coupling, or unmodeled rival process) whose failure collapses or narrows the claim, and state a concrete `falsifier` / weakening observation (`grounded` vs `speculative`).
- **Anti-Performative Critique Gate:** Separate wording/presentation quirks from substantive defects. Every major critique requires: (1) exact page/figure/code-line locator, (2) concrete counterexample or repair, and (3) how the critique itself could be mistaken (e.g., unread SI or domain convention).
- **Creative Extension (`Eisner / Question Bridge`):** State 1 concrete follow-up test, dataset linkage, or cross-domain transfer this work makes newly tractable for `serves`.

## 4. Citation Lineage & Clean-Room Promotion
- Label claim-relevant backward foundations and forward refutations `confirmed` (verified in read primary text) vs `inferred` / `lead`.
- Keep all `PDF++` highlights in the companion `.md` sidecar with non-colorblind text prefixes (`[实证]`, `[前提·分母]`, and `[反证]` when testing an explicit user hypothesis) — never mutate binary `.pdf` files. Promote human reflections into `20_wiki/notes/` solely via `scripts/promote_to_wiki.py`.
