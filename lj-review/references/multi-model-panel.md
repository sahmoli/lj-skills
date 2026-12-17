# Independent checks of shareable material

Never use a referee manuscript, restricted research, identifiers from a confidential project or private reviewer comments. A panel can be simulated in local reasoning only if described as hypothetical. A real cross-check needs independent returns.

Commit the baseline and freeze the authorized evidence. The [panel tool](../../lj-panel/scripts/panel.py) takes a public metadata spec as its positional argument. Replace both sample digests with actual hashes.

```json
{
  "privacy": "published",
  "evidence_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "baseline_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "question": "Does the contrast rule out differential sampling?",
  "roles": {"r1":"propose the strongest rival","r2":"check the denominator"}
}
```

Run `python lj-panel/scripts/panel.py spec.json` to prepare briefs. It dispatches nothing. A trusted host handles permission, transport and verification. Withhold baseline conclusions and other reviewers' answers until independent replies arrive.

Run the same command with `--returns receipts.json`. The array contains `panel`, `slot`, `evidence_sha256`, `review_sha256` and `lineage` for every response. Duplicate slots or stale panels conflict. Missing slots, repeated output hashes or a single declared lineage leave a partial result. Different lineages alone cannot prove independence.

Adjudicate disagreements with primary evidence. Preserve a surviving minority objection. Correct the source of an error before adding caveats to the manuscript. Record the consequence for the claim and ask the researcher to resolve value judgments.

For academic manuscript panels, separate **Must-Fix Publication Blockers** (against the target journal's past-2-year bar) from **Optional Perfectionism** — multi-model consensus on optional polish remains optional. Never stack caveats across reviewers (enforce the De-Hedger Guard in `review-rubric.md`), pass only locked substantive directives to the writer, and include an explicit **Stop-Line** naming analyses and scope boundaries that must stay frozen.
