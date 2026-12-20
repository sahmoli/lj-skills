# Funding Evidence Bank

Use a local `<funding-root>/_bank/` as a reusable evidence index. The active call, primary institutional records, signed commitments, and project files take precedence. Keep student grades, unredacted identifiers, and concept drafts outside the bank. Store confidential prior panel feedback only in the project's access-controlled `restricted/` directory, outside `_bank/`.

## Typed slices

| File | What to index |
|---|---|
| `academic-track.md` | Verified bios, persistent researcher IDs, representative works, and grants with period and quota role |
| `field-feasibility.md` | Site, permit or ethics status, field data access, infrastructure, and observed conservation outcomes. Redact sensitive locations. |
| `teaching-proofs.md` | Module and cohort baselines, observed pilot outcomes and limitations, and applicable consent or ethics records |
| `partner-commitments.json` | Collaborator roles, signed letters and agreements scoped to a project, site, and period |
| `budget-baselines.json` | Approved rates, units and currency, applicable periods, verified quotations, and indirect-cost policies |

Read only the relevant slice. Keep concepts in project folders and cited literature in the literature workflow. Route published baselines, threat statuses, and statistics to verifiable primary sources with `lj-cite`.

Use JSON (`{"records": []}` when empty), TOML (`records = []` or `[[records]]`), or a standard Markdown pipe table with one record per row and literal `status` and `as_of` headers. The structured reader also accepts a top-level JSON array. Copy required metadata into machine-readable rows even if inherited editorially.
Run `hygiene --bank _bank` to flag pending, superseded, missing, future, or stale status/date evidence. The default age limit is 365 days in UTC. Set `--max-age-days` to the call's time window and reverify triggered changes separately. README and fenced Markdown examples are documentation. Review scope, source, privacy, and unstructured material manually.

## Record metadata

Attach these fields to each material assertion or inherit them from an identically scoped parent record.

| Field | Values or guidance |
|---|---|
| `value_type` | `observed`, `calculated`, `estimated`, or `target` |
| `status` | `verified`, `pending`, or `superseded`. Treat pending commitments as unknown. |
| `as_of` | `YYYY-MM-DD`. Reverify by relevant event and funding cycle, especially quotas, rates, permits, and partner letters. |
| `scope` | Applicable project, site, species, module, period, or fiscal year. Verify scope before reusing an assertion. |
| `source` | Verifiable primary anchor, such as a DOI, official notice, signed letter, or award record |
| `privacy` | `public`, `lab-internal`, or `restricted`. Treat even public entries as confidential when assembled with unpublished proposal details. |

Use `[TBD-PI]` for a required assertion without usable evidence. Document estimates and targets as such in any output. Place only verified, current, in-scope facts in reader-facing assertions of fact.
