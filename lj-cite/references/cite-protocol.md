# Citation and claim audit

## Processing permission

For a referee assignment, first establish permitted use and local isolation without opening the manuscript. For an authorized local review, use `--confidential`. This bypasses registry queries and registry caches, redacts claim text and cited-as labels from the report, and leaves identity unresolved. Local results may still contain sensitive metadata or file references. Keep them private. Do not send a derived title, DOI or search phrase elsewhere.

```sh
python lj-cite/scripts/extract_citations.py manuscript.md --out refs.json
python lj-cite/scripts/verify_claims.py refs.json --corpus-dir corpus --confidential --out audit.json
```

Use `--online` only for public identifiers and queries explicitly cleared for registry lookup. Offline cache misses, unavailable services and ambiguous matches are different outcomes. A bibliographic export still needs review.

## What is being checked

- **Identity.** Match the cited work, version and document role. A title search is a lead. PubMed search candidates require fetched records. Crossref and a downstream index drawing from it may share one source. Preserve disagreements.
- **Integrity.** Look for corrections, withdrawals, retractions and related notices. Missing status means unknown. A retracted source may document the history of an error.
- **Passage.** Inspect the primary text in context. A [frozen selector](../../_lj/README.md) records literal evidence in a named snapshot. Recheck OCR and page identity against the actual document. A local keyword hit supplies candidates only.
- **Warrant.** Compare direction, unit, denominator, comparator, population, time and design. Ask whether the author reported a measurement, reviewed someone else's finding or proposed an explanation. Split a sentence that joins independently supported claims.

Keep the strongest supported wording, the specific unsupported part and the next decisive check. A registry hit or quote match cannot grant release permission.
