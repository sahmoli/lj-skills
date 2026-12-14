# Synthesis from contested claims

## Build the argument

Choose the unit of comparison and the strongest counterexample first. Different definitions of exposure, baseline, outcome or observation window can make a contradiction disappear. Preserve disagreements that remain. Distinguish material used to discover a hypothesis from evidence that could independently test it. Keep the source wording apart from your explanation.

For a review update, record the earlier cutoff, the conclusion at that time and the new observation or correction that changed it. Separate replicated empirical findings, new working practices and conjecture. A new publication need not change a conclusion.

## Evidence and replay

A verified reading card starts from a proposal such as the following. The page corresponds to a numbered marker in an actual local extract.

```json
[{
  "claim_id": "C1", "page": 3,
  "verbatim_quote": "We sampled 12 sites.",
  "denominator_and_unit": "12 sites",
  "material_state": "inspected", "support_verdict": "conditional",
  "discourse_owner": "author_measured", "study_cluster_id": "sites-A",
  "role": "test"
}]
```

```sh
python lj-read/scripts/extract_rcs.py --md sources/paper.md --verify-claims proposals.json --out rcs.jsonl
python lj-synthesis/scripts/build_matrix.py rcs.jsonl --source-root sources --json-out matrix.json --md-out matrix.md
```

Use corpus-relative paths or include the corpus folder name as above. Ambiguous paths fail replay. Cards are immutable snapshots. Choose another JSONL output for a changed proposal. Reserve `--incremental` for disposable candidate caches. For other media, replace `page` with `jats_section`, `section` or `audio_timecode` (HH:MM:SS). Supply exact context for a repeated passage. A raw keyword scan yields candidates. Passing a card without replay cannot upgrade it to a source match. A PDF-page claim also needs the frozen PDF digest and matching text on the specified physical page. Record unconfirmed PDF text separately. Inspect OCR or ambiguous page evidence by hand.

For `lj-rcs/v7` cards the matrix recomputes [proposed measurements](../../lj-read/references/paper-engine.md) before ranking. A missing source root leaves `checks.quote_matched` null. Arithmetic then concerns the supplied excerpt only. A failed source replay withholds that calculation. Compare `checks.numeric_audit` to the original receipt and review any changed inputs. The card digest detects accidental edits and cannot authenticate the sender. A proposed contradiction remains a review candidate. Mark uncertain overlap as `overlap: unresolved` on an evidence row to exclude its entire study cluster from confirmatory counts.

The matrix preserves flagged counterevidence and caveats outside ranking limits. Review the full JSON for all passages. Reconcile shared archives, repeated cohorts and study roles before interpreting any count. An unmatched frozen source yields a partial result. A verified quote is one ingredient of a justified claim.

For optional claim packets, use [validation](../scripts/validate_claims.py) with `--require-confronted` when a contested disposition matters. For a legacy dossier [verify](../scripts/verify_synthesis.py) with `--check-quotes` and, when applicable, `--claims-dir claims --require-confronted`. Preserve a single `## My Take` or `## Author Lock` and the change history. Supply `--expected-sha256` from the original read for a managed draft update. Use a review diff for human manuscripts.

## Large public batches

[Plan the batch](../scripts/batch_deep_read.py) locally with `--dry-run`. External model work requires approved public inputs, `--allow-agent`, explicit `--privacy` and a configured `LJ_AGENT_BIN`. Select `--map-model` and, for `--reduce-out`, `--reduce-model`. Never invoke this route on a restricted manuscript. Per-source restrictions veto the whole dispatch. Changing model, scope or inputs invalidates affected cache entries.

A missing map result blocks reduction. The reducer cannot approve its own answer or write a human's judgment. New drafts are private. An existing managed draft needs `--expect-reduce-sha256`, and retains its privacy classification and author bytes. In interactive work write the shortest argument supported by the material. No batch, special folder or dossier is required.
