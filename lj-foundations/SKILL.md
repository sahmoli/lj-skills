---
name: lj-foundations
description: "Map a discipline or subfield's foundational commitments, primitives, core principles, load-bearing results, typed derivation DAGs, and live controversies. Not for: single concepts (lj-concept) or multi-paper dossiers (lj-synthesis)."
---

# lj-foundations

Build a compact, honest dependency graph of a field: foundational commitments, primitive concepts, reusable principles, load-bearing results, and the typed derivations connecting them — **without making an empirical or pluralistic discipline look tidier or more deductively closed than it actually is**.

1. **Fix Scope First:** A discipline-sized request (e.g., *"community ecology"*, *"causal inference"*) receives one canonical core map and names omitted branches; ask for clarification only when two plausible scopes yield materially different dependency graphs.
2. **Typed Nodes & Acyclic Derivations ([references/foundations-schema.md](references/foundations-schema.md)):**
   - Distinguish `commitment` (framing/methodological premise), `definition` (primitive construct), `principle` (formal law or mechanistic regularity), `empirical_anchor` (replicated phenomenon constraining theory), and `result` (derived theorem or prediction).
   - Separate **joint prerequisites (`AND`)** from **independent alternative routes (`OR`)**, and separate **formal deductive entailment** from **contingent empirical generalization**. Counterexample search exposes invalid derivations; it never proves sufficiency.
3. **Preserve Live Disagreements & Primary Provenance:** Keep genuine theoretical rivalries visible as explicit `contested_crux` branches rather than smoothing them into consensus. Verify load-bearing empirical anchors via `lj-search` / `lj-cite` when citable references matter; never write an unchecked DOI, page, or quote (`⚠待核`).
4. **Deterministic Validation:** Validate saved JSON/Markdown foundation graphs with [scripts/validate_foundations.py](scripts/validate_foundations.py) (enforces DAG acyclicity, valid node/edge enums, non-empty breakdown conditions on empirical edges, and explicit open controversies).

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [shared inference exclusions](../_shared/exclusions.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md). Explicit output paths and read-only/no-save instructions take precedence.
