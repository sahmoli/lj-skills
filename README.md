# lj-skills (`v4.1`)

Epistemically grounded, composable AI agent skills and deterministic verification scripts for scientific research and interactive teaching — built across ecology, conservation biology, and interdisciplinary scholarship, compatible with **Google Antigravity**, **OpenAI Codex**, **Anthropic Claude Code**, and **OpenCode** (frontier and open/domestic models alike).

Unlike monolithic prompt packs, `lj-skills v4.1` distills the scientific and teaching lifecycle into **16 non-overlapping atomic skills** orchestrated by **5 stage-gated workflow playbooks** ([`lj-workflow`](lj-workflow/SKILL.md)) and connected by deterministic disk artifacts ([`_shared/handoff-protocol.md`](_shared/handoff-protocol.md)). Every skill obeys a clean separation of labor: **Markdown prompts govern judgment and epistemic reasoning; deterministic scripts are reserved strictly for the 4 things LLMs cannot reliably do by themselves**:
1. **External Discovery & Legal Acquisition** (`lj-search`, `lj-fetch`, dual-axis `verify_pdf.py`);
2. **Citation Existence + Passage Support** (`lj-cite` / host `citation-checker` plugin);
3. **3D Numeric Provenance & Draft Version Locks** (`lj-analyze`, `lj-write/scripts/check_drift.py` checking `numerator/denominator`, live `script_sha256`, and `--expect-before-sha256`);
4. **Physical Pixel & Accessibility Geometry** (`lj-figure`, `lj-slides`, `lj-web/scripts/render_audit.py`).

> **Interactive Workflow Matrix & Bilingual Guide:** [juanli.me/resources/skills/](https://juanli.me/resources/skills/) (EN) · [juanli.me/zh/resources/skills/](https://juanli.me/zh/resources/skills/) (中文)

---

## 2-Minute Quickstart

```bash
# Full Research & Teaching Suite (all 16 atomic skills + lj-workflow = 17 dirs · covers WF01–WF05):
git clone https://github.com/sahmoli/lj-skills && ./lj-skills/install.sh copy --profile full

# Core Empirical Research Loop (12 core skills + lj-workflow = 13 dirs · covers WF01–WF03 + panel):
git clone https://github.com/sahmoli/lj-skills && ./lj-skills/install.sh copy --profile core

# Single skill (e.g., Dual-Engine Slides: HTML + .pptx):
git clone https://github.com/sahmoli/lj-skills && ./lj-skills/install.sh copy --profile full --only lj-slides
```

```powershell
# Windows PowerShell (auto-detects Antigravity, Codex, and Claude Code; stops if clone fails):
git clone https://github.com/sahmoli/lj-skills
if ($?) { python lj-skills/scripts/install_skills.py copy --profile full }
```

OpenCode also reads the standard Claude Code global skill directory (or pass `--dest ~/.config/opencode/skills`).

### How Skills Trigger & How Human Gates Work
Once installed, your agent reads each skill's YAML frontmatter automatically — simply ask in plain English or Chinese (or invoke by name such as `/lj-slides` or `WF02`):
1. **Example workflow invocation:** *"Run WF02 on urban park cooling thresholds, pause at Gate 1 for my scope review."*
2. **Stage-gated execution:** `lj-workflow` loads `lj-search`, builds `search-landscape.html` + `manifest.json`, and **halts at `◆ Gate 1`** so you inspect and trim the corpus before bulk PDF fetching (`lj-fetch`) or synthesis (`lj-synthesis`) begins.
3. **Resume cleanly:** Reply *"Approved `manifest.json` — continue to Gate 2"*, and the next stage reads the verified disk artifact directly.

---

## Architecture: 5 Stage-Gated Workflows + 16 Orthogonal Skills

### 5 Composable Workflow Playbooks ([`workflows/`](workflows/) · orchestrated by [`lj-workflow`](lj-workflow/SKILL.md))

| Workflow | Profile Needed | Pipeline & Mandatory Human Gate(s) |
| :--- | :--- | :--- |
| **[WF01 · Spark → Proposal](workflows/01-spark-to-proposal.md)** | `core` | `lj-question` *(Reframe → Night Explore → Day Select)* → `lj-search` → `lj-fetch` → `lj-read` → **◆ Gate ① Lock 30s Question** → `lj-design` → **◆ 30-Min Probe Stop/Pivot** → `lj-write` (+ `lj-figure` *opt*) |
| **[WF02 · Wide Search → Synthesis](workflows/02-wide-search-to-synthesis.md)** | `core` *(+ `full` opt)* | **Stage 0 Unaided Human Seed & 4-Quadrant Invariants** → `lj-search` *(epistemic-weight screen)* → **◆ Gate 1 Scope Lock** → `lj-fetch` *(OA PDF + local ASR)* → **◆ Gate 2 Corpus Lock** → `lj-read` → `lj-synthesis` *(First-Principles Spine × Forensic Ledger)* (+ `lj-review` / `lj-concept` *opt*) |
| **[WF03 · Data → Manuscript](workflows/03-data-to-manuscript.md)** | `core` | `lj-design` *(`design-spec.json`)* → `lj-analyze` → **◆ SHA-256 `results-ledger.json` Lock** → `lj-figure` → `lj-write` → `lj-cite` |
| **[WF04 · Review → Submission](workflows/04-review-to-submission.md)** | `full` *(or `core` + `lj-journal`)* | `lj-cite` *(`--confidential` when refereeing)* → `lj-review` → **◆ Gate ② Lock `C1..Cn` Disposition** → `lj-journal` *(official guideline PDF caps)* → `lj-write` (+ `lj-analyze` / `lj-figure` *bounded*) |
| **[WF05 · Read → Concepts, Slides & Web](workflows/05-knowledge-to-teaching-and-web.md)** | `full` | **Stage 0 Author `My Take` Seed** → `lj-fetch` *(opt ASR)* → `lj-read` / `lj-synthesis` *(90% kill rule)* → `lj-concept` → **◆ Gate ③ Author Lock** → `lj-slides` *(HTML / `.pptx`)* / `lj-web` (+ `lj-write` *opt*) |

---

### I. Questioning & Primary Evidence Loop (`--profile core` · 5 Skills)

| Skill | Single Responsibility & Core Epistemic Guardrail | Key Scripts |
| :--- | :--- | :--- |
| [`lj-question`](lj-question/SKILL.md) | **Reframe + Night/Day Question Architect:** strip loaded labels (Phase 0 Reframe), protect commitment-deferred anomalies in Night Mode, and enforce Popper/Platt, Construct-Proxy Gap, Yarkoni generalizability, and Honest Descriptive Exit in Day Mode. | `validate_pool.py`, `validate_select.py`, `validate_dig.py`, `validate_constraint.py`, `validate_question.py` |
| [`lj-search`](lj-search/SKILL.md) | **Multi-Track Graph Discovery & Precedent Audit:** local-first recall, bilingual 3-bucket queries (`>=2` falsifying/null queries, no raw Boolean `NOT`), OpenAlex co-citation snowballing, and Relevance × Epistemic-Weight screening. | `discover_sources.py`, `semantic_screen.py`, `analyze_landscape.py`, `validate_dossier.py` |
| [`lj-fetch`](lj-fetch/SKILL.md) | **All-Media Legal Corpus Writer:** 9-source legal OA cascade + dual-axis PDF identity/role verifier (`{slug}-si-1.pdf` separation) + atomic local `RapidOCR`/Docling Markdown + 100% local `faster-whisper` podcast/lecture timecode transcription. | `fetch_oa.py`, `verify_pdf.py`, `pdf_to_md.py`, `ingest_local.py`, `fetch_audio.py` |
| [`lj-read`](lj-read/SKILL.md) | **Accountable Deep Reading:** 0-token completeness preflight (OCR/table-wrap/SI/code check), main+SI+code reconstruction, verbatim/denominator-locked `rcs.jsonl` evidence cards, and clean-room note promotion. | `preflight_work.py`, `extract_rcs.py`, `validate_companion.py`, `validate_note.py`, `promote_to_wiki.py` |
| [`lj-synthesis`](lj-synthesis/SKILL.md) | **Two-Tier First-Principles Synthesis:** Plain-Clarity thematic dossiers (First-Principles Spine upstairs × forensic accounting downstairs), `study_cluster_id`-deduplicated evidence matrices, and single-claim anti-laundering verification (`claims/*.md`). | `build_matrix.py`, `validate_claims.py`, `verify_synthesis.py`, `validate_weave.py`, `batch_deep_read.py` |

### II. Study Design, Analysis, Zero-Drift Manuscript & Panel (`--profile core` · 7 Skills)

| Skill | Single Responsibility & Core Epistemic Guardrail | Key Scripts |
| :--- | :--- | :--- |
| [`lj-design`](lj-design/SKILL.md) | **Discriminating Study Design:** lock rival predictions (`H` vs `H_alt`), independent `cluster_unit`, falsifier, and a 30-min real-data feasibility stop/pivot probe into `design-spec.json`. | `validate_design_spec.py`, `validate_output.py` |
| [`lj-analyze`](lj-analyze/SKILL.md) | **6-Gate Quantitative & Bayesian Audit:** verify attrition conservation, pseudoreplication parity, effort/detection, circular-covariate DAG, and sanity probes; seal SHA-256 `results-ledger.json`. | `validate_analysis.py` |
| [`lj-figure`](lj-figure/SKILL.md) | **Publication Static Figures:** `#FFFFFF` print ground, vector PDF/SVG geometry, color-vision-deficiency (CVD) safety, and VLM figure–caption–claim triad preflight. | `preflight_figure.py`, `validate_manifest.py`, `audit_palette.py`, `audit_layout.py`, `craft_metrics.py` (+9 more) |
| [`lj-write`](lj-write/SKILL.md) | **Zero-Drift Scientific Prose:** draft Results, Methods, captions, and referee replies strictly from locked ledgers with signed-number, denominator, causal-verb inflation, and anti-AI-slop checks. | `check_drift.py` |
| [`lj-cite`](lj-cite/SKILL.md) | **Dual-Registry Citation & Support Audit:** existence ≠ support — verify Crossref/OpenAlex/DataCite metadata + passage-level backing (`--confidential` when refereeing), exporting `verified.bib`. | `extract_citations.py`, `verify_claims.py`, `validate_report.py`, `resolve_citation.py` |
| [`lj-review`](lj-review/SKILL.md) | **Fact-First Critique & Response Planning:** separate fatal defects from style preferences, calibrate pre-submission critique with the 4-Section Senior Editor Review Contract (past-2-year bar + Stop-Line) & De-Hedger Guard, enforce strict referee confidentiality, verify `C1..Cn` parity, plus optional orthogonal multi-model audit (`references/multi-model-panel.md`) on your own work. | `validate_report.py` |
| [`lj-panel`](lj-panel/SKILL.md) | **Orthogonal Multi-Model Adversarial Panel:** form an independent Lead baseline first, fan out read-only verification across independent model lineages (Codex, Grok, OpenCode Go, optional Antigravity CLI), adjudicate conflicts by code, math, and primary evidence rather than majority vote, and enforce Blocker-vs-Perfectionism separation + a mandatory Stop-Line on manuscript checks. | `run-multi-check.mjs`, `run-panel.ps1` |

### III. Venue Fit, Conceptual Mastery & Visual Communication (`--profile full` Extensions · +4 Skills)

| Skill | Single Responsibility & Core Guardrail | Key Scripts |
| :--- | :--- | :--- |
| [`lj-journal`](lj-journal/SKILL.md) | **Venue Fit & Official Guideline Gate:** cross-disciplinary venue fit and verification of official author-guideline PDF article caps and stage rules (`initial_submission` vs `revision_only`). | `check_guideline_pdf.py`, `lint_journal.py` |
| [`lj-concept`](lj-concept/SKILL.md) | **Concept Dissection & Field Foundations DAG:** dissect single concepts (confusable twins, computed thought experiments, transfer drills) OR map a field's primitive definitions, typed derivation DAG, and live controversies (`Author Lock` required). | `validate_foundations.py`, `lint_concept.py` |
| [`lj-slides`](lj-slides/SKILL.md) | **Dual-Engine Teaching & Talk Slides:** **Engine A** builds zero-dependency `1280×720` interactive HTML teaching scenes (Whole-System Map, Process Before Formula, Pinned Invariants, bilingual notes); **Engine B** builds render-audited native editable `.pptx` decks. | `verify_scene.py`, `filmstrip_audit.py`, `deck.py`, `render_deck.py`, `validate_outline.py` |
| [`lj-web`](lj-web/SKILL.md) | **Editorial Visual Notes & Research Portals:** warm-paper causal SVG syntheses ("Strip-Text Test"), Unified Table-Timeline (`表图合一`) directories, optional `$LJ_STUDIO_BRAND_DIR` zero-fork local brand overlay, and dual-viewport (`1440×900` / `390×844`) Playwright SVG collision QA. | `render_audit.py`, `verify_web_layout.py` |

---

## v3.x → v4.0 Consolidation Map

Upgrading from an earlier version? Running `install_skills.py` automatically removes retired managed skill directories, and consolidated skills retain legacy trigger aliases in their frontmatter:

| Retired Skill Name | Where It Lives in `v4.0` |
| :--- | :--- |
| `lj-pptx` | Merged into **`lj-slides`** (Engine B · native editable `.pptx`) |
| `lj-transcribe` | Merged into **`lj-fetch`** (Track B · 100% local `faster-whisper` audio/video ASR) |
| `lj-reframe` | Merged into **`lj-question`** (Phase 0 · Multi-Lens Reframing) |
| `lj-foundations` | Merged into **`lj-concept`** (Mode B · Field Foundations & Derivation DAG) |
| `lj-panel` | Promoted to a first-class open-source skill in **`v4.1`** (`core` & `full` profiles; cross-platform `run-multi-check.mjs`) |
| `lj-sync` | Removed from public suite (personal workspace synchronization adapter) |

---

## Prerequisites & Optional Configuration

- **Core validators & installer:** Python `>= 3.10` (standard library covers most checks; install `PyYAML` via `requirements-test.txt` for YAML card linting).
- **Optional media / visual dependencies (install only for the skills you use):**
  - PDF/OCR (`lj-fetch`, `lj-read`): `pymupdf`, optional `rapidocr_onnxruntime` or `docling`
  - Local Audio ASR (`lj-fetch` Track B): `faster-whisper`, `youtube-transcript-api`
  - Editable `.pptx` (`lj-slides` Engine B): `python-pptx`, `Pillow`, plus LibreOffice + `pdftoppm` for slide render checks (`lj-slides/requirements-deck.txt`)
  - Browser QA (`lj-slides` Engine A, `lj-web`): `playwright` (`playwright install chromium`)
- **Zero-config default paths + single canonical env var:** All scripts default to project-relative folders (`./corpus/`, `./notes/`, `./synthesis/`). For a persistent multi-project vault, set **`$LJ_HUB_ROOT`** (legacy aliases `$LJ_VAULT_ROOT` / `$LJ_PAPERS_DIR` remain supported for compatibility). Optional local brand/courseware packs mount cleanly via **`$LJ_STUDIO_BRAND_DIR`** without forking skills. Optional API credentials: `$UNPAYWALL_EMAIL`, `$OPENALEX_API_KEY`, `$DEEPSEEK_API_KEY`, `$WILEY_TDM_TOKEN`.

---

## Validation & Portability Gate

```bash
python3 -m pip install -r requirements-test.txt -r lj-slides/requirements-deck.txt
PYTHONUTF8=1 python3 lint/run_checks.py --selftest-only
PYTHONUTF8=1 python3 -m unittest discover -s tests
```

---

## License & Citation

- **Code (`scripts/`, `lint/`, `tests/`, `_shared/*.py`, `install.sh`)**: [MIT License](LICENSES/MIT.txt)
- **Skill Prompts, References, Workflows & Metadata (`SKILL.md`, `references/`, `_shared/*.md`, `workflows/`, `templates/`, `config/`, `lj-journal/journals/`)**: [Creative Commons Attribution 4.0 International (`CC BY 4.0`)](LICENSES/CC-BY-4.0.txt)
- **Third-Party Assets & Runtime Notices**: [`THIRD_PARTY.md`](THIRD_PARTY.md)
- **Academic Citation**: See [`CITATION.cff`](CITATION.cff) or visit [juanli.me/resources/skills/](https://juanli.me/resources/skills/).
