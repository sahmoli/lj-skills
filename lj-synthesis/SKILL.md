---
name: lj-synthesis
description: "Synthesize across multiple works into an evidence matrix, thematic dossier, or frontier update. Skip for single-source reading (use lj-read) or casual topic overviews. 多源综述、证据矩阵、研究卷宗与前沿更新（单篇精读用 lj-read，泛泛背景科普免载）。"
---

# What survives across sources?

Use the reviewed discovery ledger from `lj-search` and reconcile the acquisition coverage from `lj-fetch` before counting works as read.

Organize by a contestable claim. Align populations, interventions or exposures, comparators, time windows, denominators and estimands before combining results. Seek the strongest counterexample. Ask which difference in measurement, mechanism or sampling would reconcile the conflict, then look for a case that separates those accounts. Mark unresolved disagreement.

Choose the smallest useful result. A dossier explains the argument and puts detailed evidence in linked records. A matrix compares like with like. A frontier update names the earlier cutoff and shows which finding changed which conclusion. Distinguish hypothesis-generating seeds from tests. Versions of one report, multiple reports on one sample, and multiple studies in one report require different counts. Missing information about overlap remains unknown.

[Build the matrix](scripts/build_matrix.py) with `--source-root` to replay original passages. Keep quotes separate from summaries. [Check study roles](scripts/validate_claims.py) for saved claim records. Reconcile missing works before claiming coverage. For large authorized public batches see [batch reading](scripts/batch_deep_read.py). Confidential inputs stay local.

Use [structure mapping](references/structure-mapping.md) for analogies or [the synthesis guide](references/synthesis-protocol.md) for systematic reviews. Return the conclusion, the evidence that changes it and the gap most likely to reverse it.
