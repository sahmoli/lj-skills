---
name: lj-search
description: "Discover scholarly works and trace citations. 文献与专著发现、引文谱系、先例核查与可复现范围检索。"
---

# Scholarly discovery

Start with local seeds. Build independent queries from the mechanism, outcome, measurement and rival explanation. Look for null results and evidence from adjacent fields. Use [discovery](scripts/discover_sources.py) for metadata and [lineage focus](scripts/lineage_focus.py) for backward and forward citations, shared references, pivotal predecessors and challenges to the original finding.

For systematic and landscape searches, record databases, complete queries, dates, eligibility, exclusions and coverage following [PRISMA-S search guidance](references/search-protocol.md). Count works across versions without equating reports, studies and replications. An empty return or failed source establishes a coverage gap.

The six commands run on Python 3.11+ with the standard library and perform zero full-text or media downloads. For approved public metadata and optional processor requests, follow the [search protocol](references/search-protocol.md) and [external candidate generation](references/deep-research.md). Keep restricted queries and local inputs within the approved offline boundary.

Review the discovery ledger and pass the selected `manifest.json` to `lj-fetch`. Pass separately requested `media-manifest.json` leads to optional `lj-capture`.
