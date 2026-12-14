---
name: lj-review
description: "Critique scientific manuscripts (fact-first self-review or confidentiality-gated referee review), plan point-by-point reviewer responses with C1..Cn parity, and optionally run an orthogonal multi-model cross-check panel on the author's own work. Trigger on \"lj-review\", \"lj-panel\", \"自审\", \"审稿\", \"返修回复\", \"多模型核查\", \"peer review\", \"response letter\". Not for: prose rewriting (lj-write), statistical code (lj-analyze), or venue selection (lj-journal)."
---

# lj-review (`v4.0` · Fact-First Critique, Response Planning & Optional Multi-Model Audit)

Choose self-review, authorized referee review, response planning, or (for the author's own work only) orthogonal multi-model cross-checking. Verify manuscript facts (titles, numbers, table denominators, figure labels, and what is actually written vs omitted) **before** raising critiques. Locate material concerns, distinguish defects from preferences, calibrate severity, and propose the smallest honest repair or claim downgrade. Read [review guidance](references/review-rubric.md) for the active mode (and [top-journal claim audit](references/top-journal-claim-audit.md) when stress-testing ecology/conservation manuscripts targeting flagship venues).

## Composable Audit Handoffs
- Check disputed or changed citations via `lj-cite` (`--confidential` on unpublished peer-review manuscripts) and changed quantitative claims against `lj-analyze` (`results-ledger.json`) or formulas.
- Use `lj-write` for revised manuscript or reply prose **only after** human disposition decisions are locked (Audit–Rewrite separation: pass only extracted substantive directives, never raw reviewer anxiety).
- Verify current venue rules from official sources via `lj-journal`.

## Senior Editor Stop-Line & De-Hedger Guard ([references/review-rubric.md](references/review-rubric.md))
Calibrate pre-submission editorial critique against comparable papers published in the target journal over the **past 2 years** (never an idealized perfectionist standard) using the **4-Section Senior Editor Review Contract**:
1. **Journal Fit & Editorial Verdict** — realistic decision + fit rationale;
2. **True Publication Blockers (Must-Fix ONLY)** — 2–5 substantive issues risking Desk Reject / Major Revision, each with a minimum effective fix;
3. **High-Leverage Low-Effort Polish** — narrative, Title/Highlights/Abstract, and literature grounding without re-running analyses;
4. **Stop-Line — What NOT to Over-Engineer** — analyses, models, and scope boundaries already meeting the 2-year journal bar that must stay frozen.

Enforce the **4-Point Anti-Over-Hedging Rubric (De-Hedger Guard)** so multi-round AI critique loops never turn manuscripts into legal disclaimers: (1) zero stacked hedging modals (*"might cautiously suggest"*); (2) zero preemptive disclaimers or definitional caveats closing the Title, Highlights, Abstract, or final takeaway (route caveats to Methods / Limitations); (3) match claim strength to verified empirical evidence (neither over-claiming nor self-deprecating truisms); (4) enforce **Audit–Rewrite Separation & Stop Criteria** (extract only substantive revision directives before rewriting; cap automated critique–rewrite loops at 2–3 rounds once the 2-year target-journal bar is met).

## Confidentiality & Authorization Firewall
For third-party unpublished manuscripts or figures under review, establish permission before reading or quoting (public preprint, author consent, or publisher policy permitting this tool). Unclear authorization blocks the material. Include authorization basis and AI-assistance disclosure in authorized referee reports, keeping `【致作者】` and `【致编辑（机密）】` separate. Grant-review material remains strictly out of scope: do not read, quote, search from, summarize, or retain it.

## Optional Orthogonal Multi-Model Cross-Check ([references/multi-model-panel.md](references/multi-model-panel.md))
When stress-testing the **author's own** high-stakes manuscript, statistical derivation, or architecture plan (strictly **FORBIDDEN** on confidential third-party peer-review files, grant files, or private notes):
- Form an explicit independent baseline *before* inspecting external model critiques.
- Dispatch neutral, anti-sycophancy prompts across 2+ independent model lineages (configured via user environment variables, never hardcoded), and adjudicate real disagreements by **code, math, and primary evidence rather than majority vote**.
- Apply the **Dual-Track Anti-Reviewer-Ratchet Gate**: evaluate Track A (Narrative & Domain Lexicon clarity) alongside Track B (Methodological Rigor), routing edge-case technical patches downstairs to Methods/SI rather than bloating Titles, Abstracts, or main hypotheses.

Keep critique reports separate from manuscript edits unless editing is requested. Run [validate_report.py](scripts/validate_report.py) (`--mode review` for self/referee reports, `--mode response` for response plans) on saved schema-based artifacts to verify comment-to-plan ID parity (`C1..Cn`) and source IDs.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md). Explicit output paths and read-only/no-save instructions take precedence.
