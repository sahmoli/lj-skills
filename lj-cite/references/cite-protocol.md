# Four-Axis Citation & Claim Verification Protocol (`lj-cite`)

## 1. The Four Orthogonal Verification Axes
1. **Axis 1 — Bibliographic Existence & Multi-Registry Lineage (`resolve_citation.py`):**
   - Does the cited work exist with matching title, authors, year, and venue?
   - Track `independent_registries`: `crossref` + (`pubmed` / `arxiv` / `datacite`) achieves `multi-registry-verified`. Never hallucinate missing DOIs, volume numbers, or page spans.
2. **Axis 1.5 — Post-Publication Integrity:**
   - Screen `is_retracted`, `update-to` / `has-correction` / `has-expression-of-concern`, and `preprint-published` (`published_doi`). Never cite a retracted paper positively; upgrade preprints to their peer-reviewed VoR after checking whether key numbers changed during peer review.
3. **Axis 2 — Passage-Level Support (`存在 ≠ 支撑`):**
   - Locate the exact supporting passage (`<!-- pdf-pNNNN -->` or `<!-- jats-sec:... -->`) in `$LJ_PAPERS_DIR`.
   - Classify strictly as:
     - `supports` (`Supported`): primary data/proof in cited source directly establishes the claim (must record exact page/section/table/figure locator).
     - `overclaimed` (`Overclaimed`): source shows a correlation, model simulation, or local subset, while manuscript states a universal causal law.
     - `mismatched-denominator` (`Mismatched_Denominator`): sample size, taxonomic scope, spatial grain, or sign/unit differs from the manuscript's prose.
     - `contradicts-or-unrelated` (`Unsupported`): decorative citation, secondary Telephone-Game citation (paper A merely cites paper B in its Introduction without testing it), or opposite finding.
     - `unverified-no-fulltext` (`⚠待核`): metadata exists, but full text has not been inspected.
4. **Axis 3 — Method & Domain Attribution:**
   - Verify that method/package citations match the actual estimator run (see [`../../_shared/domain-ecology.md`](../../_shared/domain-ecology.md) for ecological models).

## 2. Confidentiality Mode (`--confidential`)
When auditing a confidential manuscript under peer review (`lj-review` handoff), pass `--confidential` to `verify_claims.py`: external queries strip `claim` prose completely and look up bare DOIs or `(author, year)` tokens only (or use `--from-cache-only`).
