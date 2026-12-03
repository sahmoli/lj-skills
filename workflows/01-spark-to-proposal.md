# Workflow 01 — Spark to Minimum-Sufficient Proposal (`lj-skills v3.0`)

Compose atomic skills via disk artifacts ([`../_shared/handoff-protocol.md`](../_shared/handoff-protocol.md)) so early-stage ideas pass precedent and 30-minute empirical feasibility checks before full proposal drafting.

## Stage Sequence
1. **De-Label & Frame (`lj-reframe` optional → `lj-question`):**
   - Strip loaded assumptions if needed (`lj-reframe`), then run `lj-question` (`Explore` / `Select` / `Explain` / `Constraints`) to isolate candidate questions and screen out proxy-circularity traps.
2. **Full-Text Precedent Check (`lj-search` → `lj-fetch` → `lj-read`):**
   - Run `lj-search` (`discover_sources.py` + `validate_dossier.py --mode precedent`) across local holdings and external databases.
   - Fetch top comparator full texts (`lj-fetch`) and verify what primary data actually established (`lj-read`) — never declare a "research gap" from abstracts alone.
3. **[Human Gate ① — Lock the 30-Second Question]:**
   - Researcher locks one ≤30-second question (puzzle + strongest rival `H_alt` + separating observation).
4. **Discriminating Design & 30-Minute Probe (`lj-design`):**
   - Specify estimand, independent `cluster_unit`, `H` vs `H_alt`, falsifier, and a **30-minute data/sample feasibility probe** with predeclared stop/pivot criteria; emit `design-spec.json`.
5. **Proposal Rendering & Workbench Sync (`lj-write` + `lj-figure` → `lj-sync`):**
   - Draft proposal prose faithfully from locked design (`lj-write`), optionally render conceptual/design schematics (`lj-figure`), and sync confirmed milestones (`lj-sync`).
