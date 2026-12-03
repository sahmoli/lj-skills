# Changelog

---

## v4.0.0 (2026-12-03) — Orthogonal Consolidation (`15` Atomic Skills + `5` Workflows), Night/Day Gates, Anti-Laundering Claims & Public Portability

- **Orthogonal Skill Consolidation (`22 → 15` non-overlapping skills + `lj-workflow`):**
  - Merged `lj-pptx` into **`lj-slides`** (dual-engine: Engine A interactive `1280×720` HTML teaching scenes + Engine B native editable `.pptx` decks, enriched with panoramic pedagogy and `filmstrip_audit.py`).
  - Merged `lj-transcribe` into **`lj-fetch`** (unified legal all-media corpus writer: 9-source OA PDFs/monographs + 100% local `faster-whisper` audio/video transcripts).
  - Merged `lj-reframe` into **`lj-question`** (Phase 0 Multi-Lens Reframing + Phase 1 Night Mode Explore + Phase 2 Day Mode Select/Explain/Constraints).
  - Merged `lj-foundations` into **`lj-concept`** (Mode A single-concept dissection + Mode B typed field-foundations derivation DAG).
  - Folded optional orthogonal multi-model audit protocol into **`lj-review`** (`references/multi-model-panel.md`) and moved personal workspace synchronization (`lj-sync`) out of the public suite.
  - Enriched **`lj-web`** with full portable visual-note, `表图合一` portal, motion, and warm-paper token references.
- **Epistemic & Verification Upgrades:**
  - `lj-question v4.0`: Night/Day two-phase protocol, Honest Descriptive Exit, Construct-Proxy Gap / Proxy-Circularity hard screen, and Yarkoni generalizability gate (`validate_select.py`).
  - `lj-search v5.1` & `WF02`: Stage 0 Unaided Human Seed, 4-Quadrant First-Principles Balance, Relevance × Epistemic-Weight dual screening, `>=2` disconfirming/null-result query audit, cross-clique stopping rule, and Boolean `NOT` set-difference audit.
  - `lj-fetch v5.0`: Parallel OA probes, resumable corpus caching, streaming PDF identity/role verification, and atomic staged page-anchored Markdown conversion (`file_cas.py`, `transport.py`, `pdf_facts.py`).
  - `lj-read v4.2`: 0-token completeness preflight (`preflight_work.py`), verbatim/denominator-locked `rcs.jsonl`, and clean-room `promote_to_wiki.py`.
  - `lj-synthesis v4.0`: First-Principles Spine upstairs × forensic audit ledger downstairs, `claims/*.md` anti-laundering validator (`validate_claims.py`), and `52:48` confrontation workbench.
  - `WF05`: Author `My Take` (`Author Lock`) first, 90% citation kill rule for foreground outputs, and orthogonal prose / interactive-web / unfamiliar-transfer division.
- **Full Public Portability & Hygiene Gate:**
  - Parameterized all model IDs, CLI runners, and corpus/vault directories via environment variables (`$LJ_CORPUS_DIR`, `$LJ_VAULT_ROOT`, `$LJ_MODEL_FAST`, `$LJ_MODEL_REASONING`).
  - Replaced personal lock labels with universal `Author Lock` / `author-confirmed` (with silent backward compatibility for existing user locks).
  - Added automated `public_hygiene_gate` in `lint/run_checks.py` to block local drive paths, private model codenames, and personal lock strings.

---

## v3.0.0 (2026-11-25) — Modular Lego Re-Architecture & 5 Workflows

- Re-architected `v2.1` monolithic skills into single-responsibility Lego skills connected by deterministic disk artifacts (`manifest.json`, `_provenance.jsonl`, `rcs.jsonl`, `design-spec.json`, `results-ledger.json`, `cite-report.json`, `verified.bib`) and 5 stage-gated playbooks (`WF01–WF05`).
- Added dual-axis PDF verification (`verify_pdf.py`), safe local download harvesting (`ingest_local.py`), dual-registry citation support verification (`lj-cite`), and cross-client installer (`scripts/install_skills.py`) supporting Antigravity, Codex, Claude Code, and OpenCode.

---

## v2.1.0 (2026-10-15) — Initial Public Open-Source Release

- Released 12 core research skills and 3 workflows under dual MIT (code) + CC BY 4.0 (prompts & references) licenses with offline lint and unit-test harness.
