# Disk-Artifact Lego Handoff Protocol (`lj-skills v3.0`)

`lj-*` skills compose like Unix pipes and Zettelkasten notes: **never rely on fragile chat-history memory across skill boundaries**. Every upstream skill writes a deterministic, validator-checked disk artifact, and every downstream skill verifies upstream provenance and human-gate state before proceeding.

## 1. Canonical Inter-Skill Artifact Contracts

| Upstream → Downstream | Canonical Artifact | Determinism & Safety Invariants |
| :--- | :--- | :--- |
| `lj-search` → `lj-fetch` | `manifest.json` | Deduplicated by `work_cluster_id` (links preprints to published VoR `published_doi`), marks `in_local_corpus`, enforces `privacy` gate before external calls. |
| `lj-fetch` → `lj-read` / `lj-synthesis` / `lj-cite` | `{slug}.pdf` + `{slug}.md` + `_provenance.jsonl` + `fetch-state.json` | **Single Corpus Writer Rule**: only `lj-fetch` writes corpus files and `_provenance.jsonl` (`content_sha256`, `licence_scope`, `permitted_processor`). Physical PDFs carry `<!-- pdf-pNNNN -->`; JATS XML carries `<!-- jats-sec:... -->` (never fabricates PDF page numbers). Supplements save as `{slug}-si-1..k.pdf`. |
| `lj-read` → `lj-synthesis` | `rcs.jsonl` / companion `.md` | PaperQA2-style contextual evidence summaries (`score 0–10`, exact `<!-- pdf-pNNNN -->` or `<!-- jats-sec:... -->` anchor, `verbatim_quote`, `highlight_role`, workbench-adapted `locator`, denominator/unit). |
| `lj-design` → `lj-analyze` | `design-spec.json` | Locks `stage` (`exploratory` \| `confirmatory`), `estimand`, `cluster_unit` (independent repeating unit), `H` vs `H_alt`, `forbidden_circular_covariates`, and `feasibility_probe`. |
| `lj-analyze` → `lj-figure` / `lj-write` | `results-ledger.json` | Validated by `validate_analysis.py`: discriminated `paradigm` (`frequentist` \| `bayesian` \| `information_theoretic` \| `qualitative_or_mixed`), per-model attrition conservation, `claim_ceiling`, `data_sha256`, `script_sha256`, and canonical `ledger_sha256`. |
| `lj-cite` → `lj-write` / `lj-review` | `cite-report.json` + `verified.bib` + `unverified-wanted.md` | Independent registry lineage (`crossref`, `pubmed`, `arxiv`, `datacite`, `openalex`) + 4-axis passage support (`Supported` \| `Overclaimed` \| `Mismatched_Denominator` \| `Unsupported` \| `Unverified_No_Fulltext`). |

## 2. Markdown Handoff Frontmatter Block

When saving a Markdown stage deliverable intended for downstream skills, include an optional `handoff` mapping in YAML frontmatter:

```yaml
handoff:
  from_skill: "lj-design"
  stage: "confirmatory"        # exploratory | confirmatory
  human_gate: "locked"         # draft | locked (downstream blocks confirmatory build if draft)
  upstream_artifacts: ["design-spec.json"]
  validator_receipt: "validate_output.py PASS"
  open_unknowns: ["⚠待核: spatial autocorrelation sensitivity"]
```

## 3. Three Non-Bypassable Human Gates

1. **Gate ① — Question / Scope Lock** (after `lj-question` / `lj-search`, before full `lj-fetch` batch or `lj-design` freeze).
2. **Gate ② — Disposition & Claim Ceiling Lock** (after `lj-analyze` / `lj-review` / `lj-panel`, before `lj-write` finalizes manuscript or referee replies).
3. **Gate ③ — `My Take` / Author Judgment Lock** (AI and scripts never modify human-authored judgment blocks; optimistic SHA-256 CAS aborts on `409 Conflict`).

## 4. Canonical Research Unit Slot Routing (`v2.0`)

When executing `WF01–WF05` inside a structured research unit (`<project-root>/` or `<vault-root>/projects/<project-id>/`), pass `--vault-root <vault-root>` (or `--cwd <project-root>`) to validators, use vault-relative links for shared raw literature (`[[raw/papers/<slug>]]` or `./corpus/<slug>.pdf`), keep unit root clean (`STATUS.md` or `README.md` only), and separate human-facing contract artifacts from hidden machine intermediates (`_runs/`):

| Skill / Stage | Human & Contract Outputs (Visible) | Machine Intermediates (`_runs/`, Gitignored) |
| :--- | :--- | :--- |
| `lj-transcribe` | `meetings/YYYYMMDD-<topic-slug>.md` | *(raw `.m4a`/`.mp3` stays in cold media storage outside Git)* |
| `lj-reframe` / `lj-question` / `lj-design` / `lj-write` (`WF01`) | `proposal/question-framing.md`, `proposal/design-spec.json`, `proposal/proposal.md`, `proposal/_freeze/` | `proposal/_runs/` |
| `lj-search` / `lj-fetch` (`WF02 Stages 1–3`) | `search/search-landscape.{html,md}`, `search/manifest.json`, `search/media-manifest.json`, `search/gate-2-corpus.md`, `search/wanted.md` *(shared PDFs/MDs live in `<corpus-root>/`)* | `search/_runs/` (`dr-*-seed.md`, `discovery*.json`, `landscape-summary.json`, `screened*.json`, `*-receipt.json`, `web-hits.json`, `_telemetry.jsonl`) |
| `lj-read` (`WF02 Stage 4a`) | `read/rcs.jsonl`, `read/companions/*.md` | `read/_runs/` (`batches/`, `corpus-readable-manifest.json`) |
| `lj-synthesis` / `lj-foundations` (`WF02 Stage 4b`) | `synthesis/dossier.md`, `synthesis/evidence-matrix.md`, `synthesis/coverage-table.md`, `synthesis/claims.base` *(full vault-relative `file.inFolder("<project-path>/synthesis/claims")`)*, `synthesis/claims/C01-*.md` | `synthesis/_runs/` (`evidence-matrix.json`, intermediate dumps) |
| `lj-analyze` (`WF03 Stage 1`) | `data/results-ledger.json`, `data/DATA.md` *(read-only pointer to external compute or dataset storage)*, `data/scripts/` *(<50MB, zero venv)*, `data/raw/corpus/` *(meta-extraction PDFs only)* | `data/_runs/` |
| `lj-figure` / `lj-write` / `lj-cite` (`WF03 Stages 2–4`) | `manuscript/manuscript.{md,docx,tex}`, `manuscript/figures/`, `manuscript/verified.bib`, `manuscript/cite-report.json`, `manuscript/unverified-wanted.md` | `manuscript/_runs/` |
| `lj-journal` / `lj-review` (`WF04`) | `submission/venue-fit.md`, `submission/review-audit.md`, `submission/referee-response.md`, `submission/_freeze/`, optional `slides/` | `submission/_runs/` |
