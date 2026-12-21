# Discovery and screening

## Choose a path

For a question that must remain local, use [local search](../../_shared/search_local_corpus.py). A corpus index can miss relevant sources. Inspect originals and check index coverage before reporting absence.

For a pivotal paper, trace premises, measurements, citation descendants, corrections and conflicting replications. For a new field, map bodies of evidence by measurement and mechanism. For a systematic review, freeze eligibility, databases, languages, time window and a rerunnable query history. Follow the same selection logic for inconvenient evidence.

## Build queries

Start from the phenomenon and what leaves a measurable trace. Translate into terms used by instrument builders, field researchers, rival theories and adjacent disciplines. Include failure, boundary and null-result queries. Keep both the source wording and your translation. A seed-based citation neighborhood can miss entire communities. Compare it with at least one independent route when breadth matters.

[Frame queries](../scripts/multi_frame.py) offline with `--topic`, `--primary-frame` and `--out`. For optional external processors see [external candidate generation](deep-research.md).

## Run only on authorized public input

Example commands run from the suite root. Supply project paths and replace the example topic before use.

```sh
python lj-search/scripts/discover_sources.py --query "pollinator detection bias" --mode exploratory --online --privacy published --out discovery.json --manifest-out manifest.json
python lj-search/scripts/analyze_landscape.py --ledger discovery.json --md-out landscape.md
```

[Discovery](../scripts/discover_sources.py) also supports `--mode systematic` and `--profile wide-recall`. [Lineage focus](../scripts/lineage_focus.py) accepts a public `--doi`. Both require `--online` and a public classification. Verify each database's returned coverage, date range, pagination and failures. A blocked source contributes no negative result. Use fresh output names for changed searches.

[Semantic screening](../scripts/semantic_screen.py) is optional. It requires an authorized backend, explicit `--model` and `--allow-agent` in addition to the public online scope. Prefer `--out` for a separate screened ledger. Inspect suggestions and recover excluded or failed batches before making any systematic claim. Keep relevance separate from validity, journal prestige and availability.

Record the reason for consequential exclusions and inspect a sample of apparent negatives. Check resolutions for different titles, translations, corrections and preprint versions. Use [PRISMA-S](https://doi.org/10.1186/s13643-020-01542-z) to document the complete search. Review `manifest.json` before handing selected works to `lj-fetch` in the [workflow](../../workflows/02-wide-search-to-synthesis.md). For an explicit media request, `--podcast-query` or `--sources podcasts` adds metadata queries. `--media-manifest-out` exports existing leads for `lj-capture` without adding queries.
