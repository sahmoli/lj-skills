# Handoff protocol

The [public contract](../_lj/README.md) defines local JSON, custody of human decisions, reportable failure states, evidence snapshots and file ownership. The [workflow catalog](../_lj/recipes.json) is the single source of dependency edges, task names, gates and legacy aliases.

Existing projects may keep their own folder structure, status page and manuscript. A host maps authorized paths and named work items to the contract. Store disposable runs separately from source files. A new worktree must be able to resume using verified receipts and the actual artifacts without access to the earlier conversation.

For an observation-to-manuscript handoff, keep the [source anchor](../_lj/anchors.py), sample identity, [ledger](../_lj/ledger.py) and [binding](../_lj/bindings.py) distinct. The [audit](../_lj/audit_handoff.py) checks supplied evidence without running received analysis code. Only the researcher determines what the results justify.
