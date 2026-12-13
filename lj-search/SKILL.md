---
name: lj-search
description: "Discover scholarly papers, OA monographs, datasets, podcasts/talks, and grey literature via multi-lineage framing, multilingual 3-bucket queries, multi-DB APIs (OpenAlex/Crossref/S2/EPMC/arXiv/HAL/DOAB/DataCite), snowballing, Relevance x Epistemic-Weight screening, and PRISMA-S ledgers. Not for: PDF/audio acquisition (lj-fetch), single-paper deep reading (lj-read), synthesis dossiers (lj-synthesis), or citation audits (lj-cite)."
---

# lj-search (`v5.1` · First-Principles Multi-Track Discovery & Epistemic Screening)

Map a topic's intellectual landscape via **blind parallel multi-track discovery**, log full query-to-hit provenance, surface bibliometric patterns in an interactive one-screen editorial dashboard, and emit human-vetted `manifest.json` + `media-manifest.json` without touching corpus storage.

## Mode & Profile Triage & Privacy Gate
- **Two-Track Adaptive Search Profiles (`--profile seed-first` vs `--profile wide-recall`):**
  - **`seed-first` (default for cross-disciplinary meta-questions, intellectual history, book chapters, concept synthesis & course prep):** Uses **First-Principles Zero-Anchoring Prompting** (frame around underlying epistemic/causal/cognitive invariants, master decisions under uncertainty + failure bounds, high-validity expert tasks, and positive capability leverage; NEVER list example author/book names that anchor models, and explicitly demote tiny toy demos), then runs **high-SNR `k>=2` Seed-Set Intersection Snowball** (`openalex:coref(k>=2)` + `openalex:cociting(k>=2)`), Open Library/iTunes resolution, local corpus YAML deduplication, and `semantic_screen.py`.
  - **`wide-recall` (default for empirical domain studies, systematic reviews, meta-analyses & novelty `precedent` checks):** Full multi-lineage blind parallel framing (`multi_frame.py`) → multi-database API discovery → 4-way citation graph → `semantic_screen.py` → `search-landscape.html`.
  - **`crosscut` (minor side-questions / narrative checks):** 1–2 targeted handbook/review or primary-source queries and stop within 1 minute.
  - **`lineage-focus` (single-seed pedigree & post-publication battleground handoff from `lj-read`):** Run [scripts/lineage_focus.py](scripts/lineage_focus.py) (`--doi <doi> --method-terms ... --manifest-out manifest.json`) to combine Layer-0 Crossref/Scite editorial notices (with Scite's >90%-mentioning caveat), Layer-1 OpenAlex `foundation_ancestors` + `critique_or_comment` + `method_modification_or_calibration`, and Layer-2 EuropePMC/S2 citing snippets into a `lj-fetch`-ready manifest.
- **Privacy Gate 0:** When `privacy: private`, extract **desensitized generic scientific concepts only** before invoking any external CLI or API; never transmit unpublished manuscript prose, review text, or personal identifiers.
- **Single Corpus Writer Boundary:** Read local corpora first via [`../_shared/search_local_corpus.py`](../_shared/search_local_corpus.py) (`--all-raw`), mark `in_local_corpus: true`, and **never download PDFs or write to `$LJ_CORPUS_DIR` / `$LJ_PAPERS_DIR`**.

Public metadata caching is on by default (`--no-cache` opts out). Incremental SQLite FTS5 nominates local files for anchored scoring. Use `--mode systematic` for bounded provider pagination and single-record semantic screening with `--checkpoint` resume.

## Five-Stage All-Media Wide-In, Strict-Out Workflow ([references/search-protocol.md](references/search-protocol.md))
0. **Track 0 · Public Deep Research & Orthogonal Background Seeds (`seed-first` / `WF02`):**
   - Use the [Deep Research protocol](references/deep-research.md) to archive and import public Deep Research Markdown reports alongside local and database discovery. Apply Privacy Gate 0 first.
   - Optionally launch [scripts/run_local_seeds.py](scripts/run_local_seeds.py) asynchronously (`120s` soft-fail; automatically uses official `deepseek-flash` thinking `deepseek_web_search` when `$DEEPSEEK_API_KEY` is set, falling back to `$LJ_OPENCODE_MODEL`, in parallel with `$LJ_GROK_MODEL`) for orthogonal Chinese/cross-cultural and live practitioner leads. Always acquire primary full texts or transcripts via `lj-fetch` before `lj-read` and `lj-synthesis`.
1. **Track 1 · Local-First All-Media Recall:** Query [`../_shared/search_local_corpus.py`](../_shared/search_local_corpus.py) (`--all-raw`) AND pass `--local-raw-root` to `discover_sources.py` so existing local books, transcripts, essays, and papers enter the cockpit tagged `本地✓` before any external fetch.
2. **Blind Parallel Multi-Lineage Framing** ([scripts/multi_frame.py](scripts/multi_frame.py)):
   - Prefers keyed direct JSON REST for each independent lineage, with CLI fallbacks. With two valid frames, `--quorum-wait 18` releases stragglers; otherwise keep the full `--timeout`.
   - Applies query hygiene, compiles a bounded `12–18` executable `query-plan.json`, and generates ready-to-paste multilingual / CNKI queries, `book_or_primary_leads`, and `media_or_talk_leads`.
3. **Tracks 2–5 · Seed Ingestion, Open Web, Monographs, Podcasts & Scholarly Graph** ([scripts/discover_sources.py](scripts/discover_sources.py)):
   - **Seed Ingestion (`--seed-report`):** Extracts seed DOIs (into OpenAlex snowballing), monograph titles (into Open Library), and master interviews/essays.
   - **Tracks 2–4 (Open Web, Monographs & Media):** Ingests `--web-hits`, supports live `--sources ...,deepseek` (`POST /v1/tools/search` for Chinese/grey/open-web discovery, auto-routed for `zh`/Bucket-C/primary queries in `multi_frame.py` when `$DEEPSEEK_API_KEY` is set and `privacy != private`), queries Open Library + DOAB + Crossref books, and Apple iTunes Podcast API (`--media-manifest-out` → [`../lj-fetch/scripts/fetch_audio.py`](../lj-fetch/scripts/fetch_audio.py)).
   - **Track 5 (Scholarly Graph & Epistemic Screening):** Queries `openalex` (auto-redacting `$OPENALEX_API_KEY`), `s2`, `europepmc`, `arxiv`, `hal`, `datacite`, `crossref`, plus 4-way citation graph (`--backward --forward --cocitation --bib-coupling`). Runs [scripts/semantic_screen.py](scripts/semantic_screen.py) (**Relevance × Epistemic-Weight dual gate** capping low-validity toy demos at `<=1`) before re-exporting clean `manifest.json` / `media-manifest.json`.
4. **Fast Bibliometric Cockpit & Dual-Route Handoff** ([scripts/analyze_landscape.py](scripts/analyze_landscape.py), [scripts/validate_dossier.py](scripts/validate_dossier.py)):
   - Emits **`search-landscape.md`** + single-file one-screen editorial **`search-landscape.html`** with facet-balanced T1 (`paper/book/media/essay`), folding semantic-0 noise cleanly, with 1-click export of `manifest.json` and `media-manifest.json` for `lj-fetch`.

## Epistemic Guardrails (Disconfirming Search Audit, Cross-Clique Stopping & Boolean `NOT` Audit)
- **Disconfirming & Null-Result Search Audit (`反向/零结果检索审计`):** Execute **`>= 2` explicit disconfirming / null-result / boundary-failure queries** to counter the File Drawer funnel (`Franco 2014`) and agent confirmation lock-in. Log actual yield honestly (`0` hits after a real search is diagnostic evidence — never pad with off-topic papers).
- **Cross-Clique Marginal Information-Scent Stopping Rule (`跨学派边际气味停止判据`):** Stop expanding only after probing **>=1 orthogonal vocabulary outside the initial citation clique** AND hitting saturation (`<5%` novel `work_cluster_id` yield over last 2 batches or `>=85%` snowball overlap).
- **No Silent Boolean `NOT` Exclusion:** Never use raw Boolean `NOT` (or `-term`) in primary discovery queries without a **Set-Difference Audit (`Q_base AND excluded_term`, `n >= 20`)**; defer domain filtering to post-retrieval screening.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [shared inference exclusions](../_shared/exclusions.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md).
