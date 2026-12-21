---
name: lj-cite
description: "Verify references and claim support. 核引、撤稿、原文支撑与分母。"
---

# Which part of this sentence does the source support?

If the cited source is missing, use `lj-fetch` for an authorized copy or local intake, then verify support against that exact version.

Separate compound claims. Resolve each cited work and version before assessing the passage. Check withdrawals, corrections and the relationship between a preprint and its published version. Two services can inherit one registry record. A title hit is a lead.

Use [citation extraction](scripts/extract_citations.py) and [verification](scripts/verify_claims.py). The default is offline. For confidential material use `--confidential` and keep claims, titles and identifiers local. Permit `--online` only for authorized public metadata. Retain failed and ambiguous lookups as such. Absence from a search cannot prove fabrication.

Locate the exact passage, table or figure and its caveats. For text use [frozen anchors](../_lj/lj.py) with `anchor`. Compare who measured what, against which comparator, for how long, with which denominator and uncertainty. Watch for reversed direction, a subgroup standing in for the population, causal inflation or an author citing someone else's result. Trace second-hand claims upstream.

Report identity, integrity, passage and support separately. Suggest the strongest defensible wording when support is partial. Record unavailable material and the next check. Only a person can approve reliance on a consequential interpretation. See [citation guidance](references/cite-protocol.md) for exceptions.
