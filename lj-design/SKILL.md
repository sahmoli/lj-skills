---
name: lj-design
description: "Design a minimum-sufficient study or observational contrast separating a hypothesis from its strongest rival, check unit/scale mismatches, define a 30-min feasibility probe, and emit design-spec.json. Not for: question ideation (lj-question) or statistical execution (lj-analyze)."
---

# lj-design

Develop a selected research focus into a minimum-sufficient discriminating study. State the estimand and independent repeating units (`cluster_unit`), competing predictions (`H` vs strongest `H_alt`), falsifier, decisive contrast or control, material confounders, forbidden circular covariates, and evidenced feasibility. Every design must name an observation on which serious alternatives diverge. Inherit established domain taxonomies, intervention/outcome classifications, and construct names with citation before proposing any split or extension.

Read [design guidance](references/design-engine.md) when choosing among experimental/quasi-experimental designs, checking unit mismatches, or specifying an analysis class (and [observational ecology crux](references/observational-ecology-crux.md) for ecology/conservation meta-analyses, SFTS/BA designs, and top-journal robustness traps). Validate saved schema-based design reports with [validate_output.py](scripts/validate_output.py), and emit/validate machine-readable handoff contracts (`design-spec.json`) for `lj-analyze` via [validate_design_spec.py](scripts/validate_design_spec.py). If the supplied hypothesis is not yet testable, restate it into a testable form or name the missing evidence. Question selection belongs to `lj-question`.

When used inside an early-stage project workflow ([Workflow 01](../workflows/01-spark-to-proposal.md)), define a **30-minute feasibility probe and predeclared stop/pivot criterion** before committing to a full proposal. A design request alone does not authorize full model runs, simulations, or freezing a pre-analysis plan unless included in scope. Do not invent sample size, statistical power, permits, data fields, or access.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [shared inference exclusions](../_shared/exclusions.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md). Explicit output paths and read-only/no-save instructions take precedence.
