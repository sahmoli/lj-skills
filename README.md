# lj-skills (`v3.2`)

Epistemically grounded, Zettelkasten-composable AI agent skills and deterministic verification scripts for scientific research — built across ecology, conservation biology, and interdisciplinary scholarship, compatible with **Google Antigravity**, **OpenAI Codex**, **Anthropic Claude Code**, and **OpenCode** (verified across frontier and open/domestic models alike).

Unlike monolithic prompt packs, `lj-skills v3.2` decomposes the scientific & teaching lifecycle into **22 single-responsibility Lego blocks** connected by deterministic disk artifacts ([`_shared/handoff-protocol.md`](_shared/handoff-protocol.md)): frontier-LLM multilingual/graph source discovery (`lj-search`), 9-source legal OA acquisition + dual-axis PDF semantic verification + zero-cost local OCR (`lj-fetch`), deep primary reconstruction + PaperQA2 contextual extraction (`lj-read`), Plain-Clarity dossiers + deduplicated evidence matrices (`lj-synthesis`), 6-gate statistical & Bayesian analysis auditing (`lj-analyze`), print-preflighted figures (`lj-figure`), zero-drift manuscript prose (`lj-write`), dual-registry citation support verification (`lj-cite`), peer review (`lj-review`), and orthogonal multi-model adjudication (`lj-panel`).

> **Interactive Workflow Matrix & Bilingual Guide:** [juanli.me/resources/skills/](https://juanli.me/resources/skills/) (EN) · [juanli.me/zh/resources/skills/](https://juanli.me/zh/resources/skills/) (中文)

---

## Architecture: 22 Skills + 5 Composable Workflows

### 1. Core Empirical Research Loop (`--profile core` · 12 Skills)

| Skill | Single Responsibility & Core Guardrail | Deterministic Scripts |
|---|---|---|
| [`lj-workflow`](lj-workflow/SKILL.md) | Orchestrate the five research workflows. | Workflow playbooks |
| [`lj-question`](lj-question/SKILL.md) | Develop, compare, or diagnose research questions (`Explore` / `Select` / `Explain` / `Constraints`) with 30s elevator & proxy-circularity screening. | `validate_question.py`, `validate_pool.py`, `validate_dig.py`, `validate_constraint.py` |
| [`lj-search`](lj-search/SKILL.md) | Frontier-LLM 3-bucket multilingual/cross-disciplinary discovery, local-first recall, OpenAlex co-citation & bibliographic coupling, and precedent checks. | `discover_sources.py`, `validate_dossier.py` |
| [`lj-fetch`](lj-fetch/SKILL.md) | Sole corpus writer: 9-source legal OA cascade, HTTP/2 cookie-jar repo transport, `batch_size=1` repo hunter, Identity × Role PDF verifier (`{slug}-si-1.pdf` separation), and auto local `RapidOCR` / Docling Markdown conversion. | `fetch_oa.py`, `verify_pdf.py`, `pdf_to_md.py`, `ingest_local.py` |
| [`lj-read`](lj-read/SKILL.md) | Deep-read a single paper or book from primary full text with coverage maps, denominator checks, and PaperQA2-style `rcs.jsonl` extraction. | `extract_rcs.py`, `validate_companion.py`, `validate_note.py` |
| [`lj-synthesis`](lj-synthesis/SKILL.md) | Multi-source Plain-Clarity dossiers (`≤140k` chars/batch), `work_cluster_id`-deduplicated ScholarQA evidence matrices, Gentner structure mapping, and waterline diffs. | `build_matrix.py`, `verify_synthesis.py`, `validate_weave.py` |
| [`lj-design`](lj-design/SKILL.md) | Minimum-sufficient discriminating study design (`H` vs `H_alt`, `cluster_unit`, 30-min feasibility probe) emitting `design-spec.json`. | `validate_output.py`, `validate_design_spec.py` |
| [`lj-analyze`](lj-analyze/SKILL.md) | 6-gate quantitative/Bayesian/mixed-methods audit (attrition conservation, pseudoreplication parity, effort/detection, circular-covariate DAG, sanity probe) emitting SHA-256 `results-ledger.json`. | `validate_analysis.py` |
| [`lj-figure`](lj-figure/SKILL.md) | Journal static/multi-panel publication figures (`medium: paper`, `#FFFFFF` ground, print geometry, CVD accessibility, VLM figure-caption-claim triad check). | `preflight_figure.py`, `craft_metrics.py`, `audit_palette.py`, `audit_layout.py`, +10 more |
| [`lj-write`](lj-write/SKILL.md) | Faithful manuscript prose, captions, and referee replies with signed-number, denominator, causal-verb inflation, and anti-AI-slop drift checks. | `check_drift.py` |
| [`lj-cite`](lj-cite/SKILL.md) | Dual-registry citation integrity + passage-level support audit (`existence ≠ support`, `--confidential`), exporting `verified.bib` & `unverified-wanted.md`. | `extract_citations.py`, `verify_claims.py`, `validate_report.py` |
| [`lj-review`](lj-review/SKILL.md) | Fact-first manuscript self-review, confidentiality-gated referee review, and `C1..Cn` response planning. | `validate_report.py` |

### 2. Specialist, Foundations, Teaching & Web Extensions (`--profile full` or `--optional <name>` · 10 Skills)

| Skill | Single Responsibility & Core Guardrail | Deterministic Scripts |
|---|---|---|
| [`lj-concept`](lj-concept/SKILL.md) | Dissect a single concept across disciplines (proposition type, confusable twin, computed thought experiment, breakdown boundary, transfer drills). | `lint_concept.py` |
| [`lj-foundations`](lj-foundations/SKILL.md) | Map a field's foundational commitments, primitive definitions, principles, typed derivation DAG, and live controversies without false deductive closure. | `validate_foundations.py` |
| [`lj-reframe`](lj-reframe/SKILL.md) | Multi-lens cognitive reframing (`Quick` / `Standard` / `Research`) stripping loaded labels down to low-inference observables and falsifiable checks. | `_shared/save_note.py` |
| [`lj-journal`](lj-journal/SKILL.md) | Assess venue fit, run cross-disciplinary scans, and verify official article-type caps, stage enforcement (`initial_submission` vs `revision_only`), and guideline PDFs. | `check_guideline_pdf.py`, `lint_journal.py` |
| [`lj-pptx`](lj-pptx/SKILL.md) | Plan, build, edit, and render-verify native editable `.pptx` research talks and lecture decks with speaker notes. | `deck.py`, `render_deck.py`, `validate_outline.py` |
| [`lj-slides`](lj-slides/SKILL.md) | Step-by-step interactive `1280×720` single-file HTML/SVG teaching scenes & live courseware decks (Whole-System Map, Process Before Formula, Pinned Invariants, bilingual `N` script, cross-model verified). | `verify_scene.py` |
| [`lj-web`](lj-web/SKILL.md) | Warm-paper editorial HTML visual notes, panoramic mechanism syntheses, and Unified Table-Timeline (`表图合一`) scientific directories. | `verify_web_layout.py` |
| [`lj-panel`](lj-panel/SKILL.md) | Orthogonal multi-model verification panel (independent Synthesizer baseline + parallel Antigravity Claude Opus 5.5, Codex, DeepCheck, Meta Muse 1.3, DeepSeek V4.1 Flash). | `run-panel.ps1`, `run-multi-check.mjs`, `benchmark-canary.py` |
| [`lj-transcribe`](lj-transcribe/SKILL.md) | Acquire and verify timestamped transcripts. | Transcript acquisition and ASR |
| [`lj-sync`](lj-sync/SKILL.md) | Optimistic SHA-256 CAS workbench synchronizer for `STATUS.md`, `TASKS.md`, and unconfirmed sync queues. | `sync_workbench.py` |

### 3. Composable Workflow Playbooks ([`workflows/`](workflows/))

1. **[`01-spark-to-proposal.md`](workflows/01-spark-to-proposal.md)** — *De-Label/Spark → Full-Text Precedent Check → Lock 30s Question → 30-Min Feasibility Probe → Proposal*.
2. **[`02-wide-search-to-synthesis.md`](workflows/02-wide-search-to-synthesis.md)** — *3-Bucket Graph Discovery → 9-Source OA + DeepSeek Hunter + Auto OCR → Plain-Clarity Dossier / Evidence Matrix*.
3. **[`03-data-to-manuscript.md`](workflows/03-data-to-manuscript.md)** — *`design-spec.json` → 6-Gate `results-ledger.json` → Print Figures + Zero-Drift Prose → Dual-Registry Citation Audit*.
4. **[`04-review-to-submission.md`](workflows/04-review-to-submission.md)** — *Confidential Citation & Referee Audit → Official Journal PDF Gate → Disposition Lock → Drift-Checked Replies*.
5. **[`05-knowledge-to-teaching-and-web.md`](workflows/05-knowledge-to-teaching-and-web.md)** — *Primary Reading → Concept / Foundations DAG → Human `My Take` Lock → `.pptx` / HTML Slides / Visual Notes*.

---

## 2-Minute Quickstart

```bash
# 1. Core Empirical Research Loop (12 skills · macOS / Linux):
git clone https://github.com/sahmoli/lj-skills && ./lj-skills/install.sh copy --profile core

# Or Full Suite (all 22 portable skills):
git clone https://github.com/sahmoli/lj-skills && ./lj-skills/install.sh copy --profile full
```

```powershell
# Windows PowerShell (auto-detects Claude Code, Codex, and Antigravity):
git clone https://github.com/sahmoli/lj-skills ; python lj-skills/scripts/install_skills.py copy --profile full
```

OpenCode also reads the standard Claude Code global skill directory. For an OpenCode-only installation, pass `--dest` with its global `~/.config/opencode/skills` directory.

To refresh just the WF02 instructions in existing managed installations, run this from the repository root. For custom roots, list every target with repeated `--dest`. Preview the update with `--dry-run`.

```powershell
python scripts/install_skills.py copy --profile full --only lj-workflow --only lj-search --only workflows
```

---

## Validation

```bash
python3 -m pip install -r requirements-test.txt -r lj-pptx/requirements-deck.txt
PYTHONUTF8=1 python3 lint/run_checks.py --selftest-only
PYTHONUTF8=1 python3 -m unittest discover -s tests
```

---

## License & Citation

- **Code (`scripts/`, `lint/`, `tests/`, `_shared/*.py`, `install.sh`)**: [MIT License](LICENSES/MIT.txt)
- **Skill Prompts, References, Workflows & Metadata (`SKILL.md`, `references/`, `_shared/*.md`, `workflows/`, `templates/`, `config/`, `lj-journal/journals/`)**: [Creative Commons Attribution 4.0 International (`CC BY 4.0`)](LICENSES/CC-BY-4.0.txt)
- **Third-Party Assets & Runtime Notices**: [`THIRD_PARTY.md`](THIRD_PARTY.md)
- **Academic Citation**: See [`CITATION.cff`](CITATION.cff) or visit [juanli.me/resources/skills/](https://juanli.me/resources/skills/).
