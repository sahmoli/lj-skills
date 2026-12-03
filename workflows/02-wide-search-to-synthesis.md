# Workflow 02 — First-Principles Wide Search, Legal Acquisition & Two-Tier Synthesis (`lj-skills v4.0`)

Turn a research topic, methodology chapter, or cross-disciplinary inquiry into a verified local full-text corpus and a **First-Principles Spine Dossier** (with forensic accounting strictly downstairs) — maximizing human-AI parallelism, filtering out low-validity micro-trivia, and bounding every external call.

## Stage Sequence
0. **First-Principles Framing & Local Canon Seed (Before Any External Query):**
   - **Unaided Human Seed (`先立骨，防议程寄生`):** Record the researcher's 3-line lived tension/decision or existing local canon locally *before* launching broad external search. Never send private notes externally, and never let AI summaries dictate the thesis before the human frames the problem.
   - **World-to-Trace Invariant (`痕迹与凭据四问`):** Frame queries around **underlying invariant mechanisms** (*What trace does the world leave here? What rival underlying processes produce the exact same trace? What changes the warrant for a claim? What is the next discriminating move?*).
   - **4-Quadrant First-Principles Balance:** Require discovery prompts to balance: **(Q1) Foundational Epistemic / Mathematical / Cognitive Laws**, **(Q2) Primary Master Decision Records + Failure Boundaries**, **(Q3) High-Validity Scientific-Task Empirics** (demoting tiny toy demos/classroom micro-trivia), and **(Q4) Positive Capability Amplification** (how methods/tools enable previously impossible discriminating moves).
1. **Parallel Multi-Track Discovery & Epistemic-Weight Screening (`lj-search`):**
   - Combine local corpus recall, multilingual 3-bucket queries (`>=2` falsifying/null-result queries; no bare boolean `NOT` without difference-set audit), OpenAlex co-citation / bibliographic coupling (`discover_sources.py --profile seed-first` or `wide-recall`), and optional public Deep Research seed imports ([`../lj-search/references/deep-research.md`](../lj-search/references/deep-research.md)).
   - Screen candidates with `semantic_screen.py` (relevance × epistemic-weight dual gate capping low-validity toy demos at `<=1`) and generate `search-landscape.html`, `manifest.json`, and `media-manifest.json` via `analyze_landscape.py`.
2. **[Human Gate 1 — Lightweight Scope & Quadrant Lock]:**
   - Researcher inspects `search-landscape.html` and confirms/trims `manifest.json` (papers/books/essays) and `media-manifest.json` (interviews/podcasts/talks) before bulk PDF fetching or local ASR, verifying Q1–Q4 balance.
3. **Parallel Legal Full-Text & Audio Acquisition (`lj-fetch`):**
   - Never stop at summaries: acquire every shortlisted work into primary full text or timecode-anchored transcript inside your corpus directory (`$LJ_CORPUS_DIR`, default `./corpus/`).
   - **Papers & OA monographs:** Run `fetch_oa.py --manifest manifest.json --wanted-out wanted.md --convert` (9-source legal OA cascade + dual-axis `verify_pdf.py` + atomic `pdf_to_md.py` with CPU `RapidOCR`).
   - **Public podcasts, interviews & lectures:** Concurrently run `lj-fetch/scripts/fetch_audio.py` on `media-manifest.json` (public captions short-circuit or RSS audio + 100% local `faster-whisper` → timecode-anchored `.md` + `_provenance.jsonl`).
   - **[Human Gate 2 — Corpus Completeness Gate]:** Reconcile `wanted.md` against user-supplied files via `ingest_local.py --dry-run`. Surface unresolved paywalled gaps with legitimate access links; honor explicit stop-before-`lj-read` instructions.
4. **Two-Tier Evidence Extraction & Synthesis (`lj-read` → `lj-synthesis`):**
   - Run 0-token completeness preflight (`lj-read/scripts/preflight_work.py`), extract verbatim/denominator-anchored evidence cards (`extract_rcs.py --incremental` → `rcs.jsonl`), or run chunked map-reduce reading (`batch_deep_read.py`, `<=120k` chars/batch, SHA-256 cached; model configured via `$LJ_MODEL_FAST` / `$LJ_MODEL_REASONING`).
   - **Strict Two-Tier Anti-Trivia Rule (`主干讲透底层第一性原理 × 底账沉降法医细目`):**
     - **Upstream Main Spine (`dossier.md` §1 & Synthesis):** Synthesize unifying mechanisms, rival processes generating identical traces, failure boundaries, and actionable moves — never clutter main-text theses with bibliographic bean-counting.
     - **Downstairs Audit Ledger (`coverage-table.md`, `evidence-matrix.md`, `claims/*.md` + `claims.base`):** Enforce exact denominators, effective independent study cluster counts $N_{\text{eff}}$ (`study_cluster_id`), counterexample search bounds, and zero double-dipping of `hypothesis-generating` seeds via `validate_claims.py` and `verify_synthesis.py` (`Author Lock` CAS).
   - Optionally run a non-confidential orthogonal multi-model cross-check (`lj-review/references/multi-model-panel.md`) when `privacy != private`.
