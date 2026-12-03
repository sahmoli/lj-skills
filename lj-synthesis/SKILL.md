---
name: lj-synthesis
description: "Synthesize multiple local papers, books, transcripts, and live signals into page-anchored research dossiers (\"一题一议卷宗\" & CrossRead), study-cluster-deduplicated evidence matrices, contested-claim anti-laundering packets, or structure-mapping graphs. Not for: single-paper reading (lj-read), literature search (lj-search), PDF/audio fetching (lj-fetch), or manuscript drafting (lj-write)."
---

# lj-synthesis (`v4.0` · First-Principles Spine, Contested Claims & Multi-Source Synthesis)

Synthesize multi-source evidence from deepest first principles (`World → Trace → Warrant → Next Move`) without letting bibliographic minutiae choke the main thesis, flattening concrete anomalies, double-counting preprint/published pairs, or polluting human-authored clean-room notes.

## Three Composable Synthesis Modes ([references/synthesis-protocol.md](references/synthesis-protocol.md))
1. **`dossier` — First-Principles Spine Dossier & Contested Claims (`一题一议卷宗` + `<dossier>/claims/<claim-id>.md`):**
   - **Map-Reduce Full-Text Reading ([scripts/batch_deep_read.py](scripts/batch_deep_read.py)):** Run chunked Map-Reduce over anchored `.md` files (`<=120,000` chars/batch, SHA-256 incremental batch cache; models configured via `$LJ_MODEL_FAST` / `$LJ_MODEL_REASONING`) OR extract anchored evidence cards via [`../lj-read/scripts/extract_rcs.py`](../lj-read/scripts/extract_rcs.py).
   - **Two-Tier Anti-Trivia Law (`主干讲透底层第一性原理 × 底账沉降法医细目`) & Canonical-Lexicon Clarity:** Before naming mechanisms, axes, or typologies, check the discipline's canonical mother theories and lexical collision traps (for ecology/conservation, read [`../_shared/domain-ecology.md`](../_shared/domain-ecology.md)): always use corpus-attested English + Chinese disciplinary terms explained in plain prose, never invent folksy metaphors or conflate pre-event drivers with post-event state legacies. Open with unifying generative mechanisms, rival processes producing identical traces, failure boundaries, and next scientific moves; route corpus bookkeeping (`29/41 readable`, OCR gaps, edition minutiae) strictly downstairs to `coverage-table.md` / `### 待补与范围审计底账`.
   - **Contested-Claim Anti-Laundering Packets (`<dossier>/claims/<claim-id>.md` + `.base`):** For high-conflict syntheses, pair the dossier with single-claim `.md` packets (`study_cluster_id`, effective independent confirmatory count `n_eff` excluding `hypothesis-generating` seed items, `counterexample_search_bound`, `status: supported | contested | underdetermined`, verified `#page=K` bounds) — validated deterministically via [scripts/validate_claims.py](scripts/validate_claims.py) (hookable via `verify_synthesis.py --claims-dir`). Optionally run a non-confidential orthogonal multi-model cross-check (`../lj-review/references/multi-model-panel.md`, skipped when `privacy: private`).
2. **`matrix` — Deduplicated Empirical Evidence Matrix & Structure Mapping:**
   - Run [scripts/build_matrix.py](scripts/build_matrix.py) on `rcs.jsonl` outputs from `lj-read` to generate a `Work × Design × Denominator/Quant × Core Evidence × Locator` matrix deduplicated by `work_cluster_id` (so a preprint and its published VoR never count as `n=2`).
   - For cross-domain mechanism bridges, apply Gentner (1983) structure mapping ([references/structure-mapping.md](references/structure-mapping.md)) and validate weave artifacts via [scripts/validate_weave.py](scripts/validate_weave.py).
3. **`waterline` — Multi-Channel Frontier Waterline Diff:**
   - Contrast prior reports against fresh academic (`lj-search`/`lj-fetch`), technical web, and practitioner signals, separating `Durable Slow Variables`, `Superseded Claims`, and `New Waterline Shifts` (`peer-reviewed` vs `practitioner` vs `⚠待核`).

## Workbench Adapter, Sentence Highlighting & CAS Verification Gate
- **Portable Core + Optional Obsidian Adapter ([workbench.py](../_shared/workbench.py)):** Works standalone in plain Markdown repositories (`corpus/slug.pdf#page=5`) and auto-unlocks Obsidian features when configured — compiling `PDF++` dual-color sentence highlights via [scripts/compile_highlights.py](scripts/compile_highlights.py) and setting up the `52% Dual-Slot Evidence Confrontation Stage | 48% Synthesis Studio` (`layout="synthesis"`, `--require-confronted` pre-outline G4 verification in `validate_claims.py`).
- Never write AI synthesis dossiers into a human clean-room Zettelkasten notes directory (`$LJ_WIKI_NOTES_DIR`); keep `privacy: private` syntheses isolated locally.
- Validate and atomically write synthesis files with [scripts/verify_synthesis.py](scripts/verify_synthesis.py) (`--preserve-lock --expected-sha256`), which enforces SHA-256 optimistic CAS, byte-for-byte preservation of human `Author Lock` / `My Take` sections, `#page=K` PDF page-count bounds, and `PDF.js` selection bounds.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [shared inference exclusions](../_shared/exclusions.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md).
