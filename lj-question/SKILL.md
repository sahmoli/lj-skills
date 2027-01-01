---
name: lj-question
description: "Frame research questions, rivals, mechanism chokepoints, hard constraints, low-inference reframing, study design, or WF01–WF05 plans. Skip for casual quick Q&A without question framing, constraint diagnosis, rival design or workflow planning. 选题比较、撞库、改题、跳出情绪标签与遗漏变量/机制卡点诊断、研究设计（原 lj-design）与 WF01–05 调度（纯漫谈快问免载）。"
---

# What observation would change the decision?

Use `lj-search` to test novelty and find the closest precedents. Pass selected works to `lj-fetch` for source verification before relying on their results.

Start with the puzzling observation in the researcher's terms. Separate observation, interpretation and stakes. Try a different scale, stakeholder or mechanism. In exploration, protect anomalies and leave candidates unranked. In selection, expose the trade-off that changes the choice. Ask only about uncertainty that changes the next inference.

When comparing topics or revising one after criticism, keep the original observation and the scientific question visible across turns. Before screening feasibility, state a surprising possible answer and what it would change if known tomorrow. Contrast it with a genuinely different prediction. Do not rank open exploration.

For explicit topic selection, evidence matching (撞库) or revision under criticism, read the [selection check](references/selection-check.md) before locking a recommendation; do not preload references during open brainstorming. Name what each objection actually rules out. If it only defeats the current measurement or design, try another source, comparison or scale that could still answer the question. Label a change of question explicitly. Separate the best long-term bet from the next affordable test, with a reason to reverse each judgment.

Match the design to the aim. Description needs a population, denominator and sampling window. Prediction needs a deployment population, baseline and genuine holdout. For intervention or explanation, steelman the rival, derive incompatible predictions and choose the cheapest discriminating observation. If both predict the same pattern, change the contrast. A null result can discriminate only when the study could detect the relevant difference.

Map construct to proxy and its failure modes. Check for shared formulae, shared sensors, detection effort and circular controls. Identify the independent unit and the dimensions held fixed. Bound the claim there. Before committing resources, agree the scope and test feasibility on a small real sample or explain why this is inapplicable. Name the result that would stop or redirect the project.

A conversation can end at the question. For a computational handoff, [validate the design](scripts/validate_design_spec.py) against [the design contract](references/design-engine.md). For ecology see [contrasts](references/observational-ecology-crux.md). For an explicit workflow call [the planner](../_lj/lj.py) with `plan WF01` through `WF05`. The [host contract](../_lj/README.md) covers pauses and resume.
