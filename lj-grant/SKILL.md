---
name: lj-grant
description: "Plan and audit grant proposals against funding calls. For NSFC / 国自然 outline freeze, zero-authorship review, AI disclosure, or roadmap diagrams, yield to installed lj-nsfc and lj-nsfc-diagram (handling NSFC only when those companion skills are absent, or for an explicitly requested two-stage cold read)."
---

# Grant Proposal Integrity · v0.3

> **NSFC handoff contract.** Any request naming National Natural Science Foundation of China, NSFC, NSFC outline freeze, zero-authorship NSFC review, NSFC AI disclosure, or NSFC technical-route diagrams is owned by `lj-nsfc` or `lj-nsfc-diagram`. This skill yields the main route and must not draft NSFC body text. It may run only the explicitly requested two-stage cold read after the specialist skill has completed its checks.

Write for the panel's decision under the active call. Use `lj-write` for sentence-level drift and protected author text, and `lj-search` / `lj-cite` for literature discovery and verification.

## 1. Operation-Scoped Pre-Flight

Identify the operation (concept, first framing, targeted edit, critique, or finalization) and check what can invalidate it.

1. **AI authorship and confidentiality.** Record current rules on authorship, editing, analysis, disclosure, and processing as `drafting-allowed`, `critique-and-audit-only`, or `UNVERIFIED`. Silence, uncertainty, or conflict means `UNVERIFIED` and limits work to permitted critique and audit without submission-ready prose. Keep unpublished material in the approved trust boundary. External transfer requires explicit PI authorization and permission under the call.
2. **Eligibility and governing terms.** Bind eligibility, quotas, active-award overlap, costs, and format limits to the exact programme, cycle, stage, and source. Quote consequential clauses verbatim and preserve their normative strength (`must`, `may not normally`, `recommended`). Resolve conflicting requirements before clearance. Provisional exploration may proceed with explicit assumptions.
3. **Funder lens.** Read the applicable family and sub-program in [funder-lenses.md](references/funder-lenses.md). The current call governs.
4. **Working Brief.** For first framing, synthesis, or handoff, collect verified facts, plans, `[TBD-PI]` gaps, protected wording, relevant restricted panel feedback, and active-award boundaries. Set aside stale drafts. Run `count --brief-check` before handing off the brief. Cap it at **1,500 words or bilingual units** and attach only relevant source excerpts.

## 2. Proposal Integrity

- **Significance and scope.** State the macro, institutional, or disciplinary stakes at the strategic level the panel evaluates. Specify this project's population, baseline, and deliverables separately. Keep the significance of the problem visible even when one project's evidence and commitments are narrow.
- **Evidence and entailment.** Separate completed work from plans and local knowledge gaps from field-wide novelty. Verify that sources support commitments for this scope and period. Read only relevant slices of the [evidence bank](references/evidence-bank-schema.md), prefer current primary records, and mark missing facts `[TBD-PI]`.
- **Design and scoping.** Start with answerable questions before choosing methods. Distinguish outputs from verifiable outcomes. Explain the value of unexpected or null results and state limitations beside the methods. Use [design and scoping](references/design-and-scoping.md) for concept screening and deeper design checks.
- **Contribution, comparator & diagnostic rigor.** Name the comparator and check that the design can distinguish rival explanations or return a null. Inspect treatment allocation and counterbalance confounding pairings such as topic × format, site × treatment, or batch × arm when applicable. Randomizing presentation order alone leaves these pairings confounded.
- **Feasibility and budget.** Check named effort, approvals, calendar windows, award limits, and shared dependencies that could stall several aims. Build itemized budgets from quantities and verified rates where the call requires itemization.
- **Multi-box forms.** Give each field a distinct job and keep drafting history out of reader-facing material. When cutting for limits, remove repetition and unsupported claims before methods or feasibility detail.

## 3. Draft, Cold-Read, and Lock Submission

- **Role separation.** Where permitted, use one high-freedom drafter to write natural prose, then a fresh-context adversarial cold-reader, followed by deterministic scripts and a lightweight auditor. Keep the roles independent of the model, client, or harness. If the call prohibits AI authorship, restrict this workflow to permitted critique and compliance checks.
- **Cold review and resubmission.** Use the [two-pass review and revision protocol](references/review-and-resubmission.md) for full first drafts and resubmissions. Give the fresh reader only the draft and criteria within the same trust boundary.
- **Finalization.** Run [grant_check.py](scripts/grant_check.py) with `count`, `budget`, `hygiene`, and `bundle` as applicable. Use [submission checks](references/submission-checks.md) to reconcile endorsements and other commitments, verify uncovered requirements, and bind PI approval to the exact submission copy.
