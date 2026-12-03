# Workflow 01 — Spark to Minimum-Sufficient Proposal (`lj-skills v4.0`)

Compose atomic skills via disk artifacts ([`../_shared/handoff-protocol.md`](../_shared/handoff-protocol.md)) so early-stage ideas pass reframing, Night/Day screening, primary-text precedent checks, and a 30-minute empirical feasibility probe before full proposal drafting.

## Stage Sequence
1. **Reframe & Night/Day Question Screening (`lj-question`):**
   - Strip loaded labels (`Phase 0 Reframe`), record commitment-deferred anomalies in Night Mode (`Explore`, tagged `role: hypothesis-generating`), then transition to Day Mode (`Select` / `Explain` / `Constraints`) to screen out proxy-circularity traps, Yarkoni generalizability slips, and faux-causal claims (using the Honest Descriptive Exit when baselines are still unknown).
2. **Full-Text Precedent Check (`lj-search` → `lj-fetch` → `lj-read`):**
   - Run `lj-search` (`discover_sources.py` + `validate_dossier.py --mode precedent`) across local holdings and external citation graphs, including `>=2` falsifying/null-result queries.
   - Acquire top comparator full texts (`lj-fetch`) and verify what primary data actually established (`lj-read`) — never declare a "research gap" from abstracts alone.
3. **[Human Gate ① — Lock the 30-Second Question]:**
   - Researcher locks one ≤30-second question (empirical puzzle or estimand + strongest non-strawman rival `H_alt` + separating observation).
4. **Discriminating Design & 30-Minute Probe (`lj-design`):**
   - Specify estimand, independent `cluster_unit`, `H` vs `H_alt`, falsifier, and a **30-minute real-data/sample feasibility probe** with predeclared stop/pivot criteria; emit `design-spec.json`.
5. **Proposal Rendering (`lj-write` + optional `lj-figure`):**
   - Draft proposal prose faithfully from locked `design-spec.json` (`lj-write`), optionally render conceptual/design schematics (`lj-figure`), and run citation checks (`lj-cite`).
