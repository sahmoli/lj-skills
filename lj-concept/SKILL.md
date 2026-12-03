---
name: lj-concept
description: "Dissect a single concept/principle (define, distinguish, predict, intervene, confusable twins, computed thought experiments, transfer drills) OR map a discipline's foundational commitments, primitive definitions, typed derivation DAG, and live controversies. Trigger on \"lj-concept\", \"lj-foundations\", \"概念拆解\", \"公理主干\", \"学科地图\", \"derivation DAG\", \"confusable twin\". Not for: single papers (lj-read) or multi-paper empirical dossiers (lj-synthesis)."
---

# lj-concept (`v4.0` · Concept Dissection & Field Foundations DAG)

Distill primary scholarship into reusable mental models across two complementary scales: **Mode A (Single Concept Dissection)** and **Mode B (Field Foundations & Typed Derivation DAG, formerly `lj-foundations`)**. Deliver directly in chat by default; write to a local Wiki or note vault only when requested.

---

## Mode A · Single Concept Dissection (`define, distinguish, predict, and intervene`)
1. **Classify the Proposition First (By Claim Type, Not Department Label):**
   - **Formal / Logical:** exact definition, derivation chain, necessary conditions, and counterexample boundary.
   - **Empirical / Mechanistic:** generating process, measurement grain/unit, competing predictions, and breakdown boundary.
   - **Normative / Institutional:** explicit value premises, argument structure, affected parties, strongest opposing case, and crux of disagreement.
   - **Mixed:** separate formal, empirical, and normative layers explicitly (`⚠待核` where primary originals remain unread).
2. **Core Dissection Bar (Accuracy Outranks Novelty):**
   - **Concrete before abstract:** anchor on a specific phenomenon or common misconception before introducing terminology; carry the same concrete case across variations.
   - **Nearest confusable distinction & failure boundary:** contrast the concept against its closest look-alike on an observable case where their predictions diverge, and name a real counterexample or breakdown condition.
   - **Compute before sketching:** any quantitative thought experiment must state assumptions and actually compute the numbers; distinguish calculated quantities, cited empirical outputs, and qualitative schematics.
   - **Three-part source check:** verify source identity, passage-level support (denominator, unit, direction), and scope independently; screen against [shared exclusions](../_shared/exclusions.md) and (for ecology) [domain-ecology.md](references/domain-ecology.md).
3. **On-Demand Active Transfer Drills:** When asked to test mastery, pose a minimal discriminating scenario and **pause** before revealing; vary one load-bearing condition to test whether the verdict flips.

## Mode B · Field Foundations & Typed Derivation DAG (formerly `lj-foundations`)
Build a compact, honest dependency graph of a discipline or subfield **without making an empirical or pluralistic field look more deductively closed than it actually is**:
1. **Fix Scope First:** A discipline-sized request receives one canonical core map and explicitly names omitted branches.
2. **Typed Nodes & Acyclic Derivations ([references/foundations-schema.md](references/foundations-schema.md)):**
   - Distinguish `commitment`, `definition`, `principle`, `empirical_anchor`, and `result`.
   - Separate **joint prerequisites (`AND`)** from **independent alternative routes (`OR`)**, and **formal deductive entailment** from **contingent empirical generalization**. Counterexample search exposes invalid derivations; it never proves sufficiency.
3. **Preserve Live Disagreements & Verify Deterministically:** Keep genuine rivalries visible as `contested_crux` branches; never write an unchecked DOI (`⚠待核`). Validate saved JSON/Markdown foundation graphs with [scripts/validate_foundations.py](scripts/validate_foundations.py) (acyclicity, valid node/edge enums, non-empty breakdown conditions on empirical edges, explicit open controversies).

## Progressive References & Cleanroom Lock
- Analytical lenses: [references/lenses.md](references/lenses.md) · Concept card template: [references/concept-page-template.md](references/concept-page-template.md) · Foundations DAG schema: [references/foundations-schema.md](references/foundations-schema.md)
- General exclusions: [../_shared/exclusions.md](../_shared/exclusions.md) · Ecology lens: [references/domain-ecology.md](references/domain-ecology.md)

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md) and [unified Markdown note contract](../_shared/note-output.md). When updating a local Wiki note on request, route AI-only blocks through [note_hygiene.py](../_shared/note_hygiene.py) (`cleanroom-guard <file.md> --section "AI 苏格拉底追问" --expected-sha256 <hex>`) so the human author's `My Take` / `我的判断` stays untouched byte-for-byte (`Author Lock`).
