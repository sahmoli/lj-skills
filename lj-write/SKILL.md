---
name: lj-write
description: "Draft or revise scholarly prose. 论文、标书、回复信写作与数值漂移检查。"
---

# Make the inference visible

Start from what the audience currently believes. Show the observation that strains it and the narrow change warranted by the evidence. Use disciplinary names from primary work. Keep qualifications that change the conclusion beside it. Put implementation detail and secondary robustness checks in Methods or supplementary material.

Follow each claim to its source and population. Match verbs to design. A result that fails to reject a null needs an uncertainty bound before it can support absence. Preserve signs, units, denominators, effect scale, comparison direction, interval meaning and citation scope. In replies distinguish a proposed change from one already made.

Show a draft or a review diff. Human text stays untouched unless the exact target is authorized for editing. A cooperating writer must check the original byte digest. For externally edited manuscripts provide a diff.

Use [drift checks](scripts/check_drift.py) on revisions and `--ledger` with `--bindings` for explicit labelled spans. A clean diff cannot establish that the original claim was correct. Route disputed support to `lj-cite`. See [prose](references/prose-engine.md) or [editorial structure](references/ns-nee-editorial-architecture.md) when needed. Return the revised passage and any unresolved factual decisions.
