<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/hero-light.svg">
    <img alt="lj-skills v5.0.0 — Verifiable Research Skills for AI Agents" src="assets/hero-light.svg" width="100%">
  </picture>
</p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a>
  &nbsp;|&nbsp;
  <a href="https://juanli.me/resources/skills/"><strong>Web Explorer: juanli.me/resources/skills/</strong></a> · <a href="https://juanli.me/zh/resources/skills/">中文在线目录</a>
  &nbsp;|&nbsp;
  <a href="#5-human-gated-workflows">5 Workflows</a> · <a href="evals/README.md">Verification &amp; Evals</a>
</p>

<p align="center">
  <a href="https://github.com/sahmoli/lj-skills/releases"><img alt="Release v5.0.0" src="https://img.shields.io/badge/Release-v5.0.0-94501F"></a>
  <a href="#30-second-quickstart"><img alt="SKILL.md Hosts" src="https://img.shields.io/badge/SKILL.md-Claude_%7C_Codex_%7C_AGY_%7C_Cursor_%7C_OpenCode-1B4D52"></a>
  <a href="#prerequisites-and-verification"><img alt="Python 3.11+ Core" src="https://img.shields.io/badge/Core-Python_3.11%2B_(0_Deps)-275D46"></a>
  <a href="https://github.com/sahmoli/lj-skills/actions/workflows/verify.yml"><img alt="Verification CI" src="https://github.com/sahmoli/lj-skills/actions/workflows/verify.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License MIT &amp; CC BY 4.0" src="https://img.shields.io/badge/License-MIT_%26_CC_BY_4.0-685F58"></a>
</p>

---

## Why `lj-skills`?

General-purpose AI chat is great for brainstorming, framing ideas, and rough drafting — until an empirical research task depends on **exact citations, sample counts, statistical recomputation, or confidential review files**. `lj-skills` adds a thin, verifiable skill layer for **Claude Code, OpenAI Codex, Google Antigravity, Cursor, and OpenCode** that stays silent during ordinary chat and invokes deterministic local Python scripts whenever accuracy matters:

- **Stop fabricated citations & out-of-context quotes (`lj-cite`, `lj-read`):** Verify DOI identity, retraction/correction signals, physical PDF page anchors (`<!-- pdf-pNNNN -->`), and verbatim quote support before any claim enters a manuscript.
- **Stop silent number & sample-size drift (`lj-analyze`, `lj-write`):** Lock sample-size conservation, recompute reported test statistics (`verify_numerics.py`), and bind prose numbers to a canonical SHA-256 results ledger (`check_drift.py`).
- **Stop accidental leaks of confidential manuscripts (`--confidential` airlock):** Everything runs **offline by default**. Peer-review files and unpublished grants never leave your machine; remote lookups require explicit `--online` opt-in and are hard-blocked (`exit 13`) under `--confidential`.

---

## 30-Second Quickstart

Core planning, text anchors, numeric verification, and drift checks run on **Python 3.11+ standard library with zero external packages**. Keep the installed tree together via `scripts/install_skills.py` so shared resources (`_lj/`, `_shared/`, `workflows/`, `templates/`) stay intact.

### Option 1 · Zero-CLI Agent Self-Install *(Recommended for Researchers)*

Copy and paste this single instruction into **Claude Code, Codex, Antigravity, or Cursor**:

```text
Clone https://github.com/sahmoli/lj-skills.git into a local folder outside my current project, then run:
python scripts/install_skills.py copy --profile full --dry-run
Show me the target skill directories it detected, and after I confirm, run the install without --dry-run (or use --profile core if I only need the 12 core research skills).
```

### Option 2 · Terminal Auto-Install

Run from a local checkout. With no `--dest`, the installer automatically detects configured **Claude Code** (`~/.claude/skills`), **Codex** (`~/.codex/skills`), **Antigravity** (`~/.gemini/config/skills`), and **OpenCode** (`~/.config/opencode/skills`) directories when their parents exist (add `--with-agents` to include `~/.agents/skills`):

```sh
# 1. Preview what will be linked or copied (safe dry-run)
python scripts/install_skills.py link --profile full --dry-run

# 2. Install via symlinks/junctions (tracks one maintained checkout)
python scripts/install_skills.py link --profile full

# Or install a standalone copy of the 12 core skills to a custom host directory
python scripts/install_skills.py copy --profile core --dest ../example-skills
```

*(On POSIX shells, `./install.sh` is a thin wrapper around `scripts/install_skills.py`. Override auto-discovery with `CLAUDE_SKILLS_DIR`, `CODEX_SKILLS_DIR`, `ANTIGRAVITY_SKILLS_DIR`, `OPENCODE_SKILLS_DIR`, or `LJ_DESTS`. Always choose a `--dest` **outside** this checkout.)*

### Option 3 · Selective / Single-Skill Install

```sh
python scripts/install_skills.py --list --profile full
python scripts/install_skills.py copy --only lj-search --dest ../search-only-skills
python scripts/install_skills.py copy --profile core --optional lj-figure --dest ../example-skills
python scripts/install_skills.py copy --profile core --optional lj-capture --dest ../example-skills
```

### What to Ask Your AI First

Once installed, talk to your agent in plain language — no slash commands required:

| Research Task | Example Natural-Language Prompt | Skill Triggered | Local Check Executed |
|---|---|---|---|
| **1. Single-PDF Audit** | *"Read `papers/smith-2024.pdf`, pull verbatim quotes with page numbers for their main effect, and check whether their reported t/df/p values are numerically consistent."* | `lj-read` (+ `lj-fetch`) | `pdf_to_md.py` · `verify_numerics.py` · `_lj/lj.py anchor` |
| **2. Anti-Drift Revision** | *"Compare `draft-v1.md` and `draft-v2.md` against `results-ledger.json`. Flag any changed N, p-value, denominator, or unsupported causal inflation."* | `lj-write` (+ `lj-analyze`) | `validate_analysis.py` · `check_drift.py` |
| **3. Offline Venue & Confidential Review** | *"Check offline journal fit for `nature` and audit the references in `referee-ms.md` strictly offline against `./papers` without uploading anything."* | `lj-review` + `lj-cite` | `venues.py --journal nature` · `verify_claims.py --confidential` |
| **4. Systematic Synthesis** | *"Build a reproducible literature search plan, verify the acquired PDFs, and compile an evidence matrix flagging overlapping datasets across studies."* | `lj-search` → `lj-fetch` → `lj-synthesis` | `verify_pdf.py` · `extract_rcs.py` · `build_matrix.py` |

---

## `0 + 5 + 1` Architecture & Complete 16-Skill Catalog

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg">
    <img alt="lj-skills 0 + 5 + 1 Architecture" src="assets/architecture-light.svg" width="100%">
  </picture>
</p>

Start in **Layer `0 · Ordinary Conversation`**: brainstorming, textbook concepts, and casual copy-editing use native model reasoning with zero skill loading and no dossier overhead. Escalate on demand to **Layer `5 + 1`** (16 orthogonal, single-responsibility skills: **12 Core + 4 Optional**) only when a task depends on local files, verbatim anchors, numerical ledgers, confidentiality isolation, visual preflight, or grant rules. **Human sign-off** remains mandatory for scientific interpretation, confidential processing, and external release.

| Cluster (`0+5+1`) | Skill | Tier | What It Does |
|---|---|---|---|
| **0 · Chat** | *(No skill loaded)* | Default | Open brainstorming, routine Q&A, general method chat, and sourceless copy-editing |
| **1 · Corpus** | [`lj-search`](lj-search/SKILL.md) | Core | Scholarly literature & monograph discovery, citation lineage, precedent checks, and reproducible scope searches |
| **1 · Corpus** | [`lj-fetch`](lj-fetch/SKILL.md) | Core | Authorized full-text acquisition, PDF verification & OCR (`pdf_to_md.py`), public source texts, and official captions |
| **1 · Corpus** | [`lj-capture`](lj-capture/SKILL.md) | **Optional** | Public web & WeChat article capture (`fetch_web.py`) and offline audio/video transcription (`fetch_audio.py`) |
| **2 · Evidence** | [`lj-read`](lj-read/SKILL.md) | Core | Deep single-work interrogation (paper, book, recording) for verbatim page/time anchors and statistical checks |
| **2 · Evidence** | [`lj-synthesis`](lj-synthesis/SKILL.md) | Core | Multi-source synthesis, evidence matrices (`build_matrix.py`), study-overlap checks, and frontier updates |
| **3 · Audit** | [`lj-question`](lj-question/SKILL.md) | Core | Research question framing, rival hypotheses, mechanism chokepoints, study design (replaces `lj-design`), and WF01–WF05 planning |
| **3 · Audit** | [`lj-concept`](lj-concept/SKILL.md) | Core | Contested concept boundaries, counterexamples, and typed field-foundation prerequisite graphs |
| **3 · Audit** | [`lj-analyze`](lj-analyze/SKILL.md) | Core | Statistical estimation, sample-size conservation, canonical results ledgers, and independent rerun handoff audits |
| **3 · Audit** | [`lj-write`](lj-write/SKILL.md) | Core | Manuscripts, rebuttal letters, keyed result bindings, and revision drift checks (`check_drift.py`) |
| **3 · Audit** | [`lj-cite`](lj-cite/SKILL.md) | Core | Reference identity verification, retraction/correction screening, verbatim passage support, and denominator checks |
| **4 · Review** | [`lj-review`](lj-review/SKILL.md) | Core | Self-review, authorized peer review, revision triage, offline venue matching (23 bundled journal cards), and [calls for papers](lj-review/references/venues.md) |
| **4 · Review** | [`lj-panel`](lj-panel/SKILL.md) | Core | **Explicit user request only:** multi-model Panel/Council independent cross-review and adjudication *(never auto-triggered)* |
| **5 · Studio** | [`lj-figure`](lj-figure/SKILL.md) | **Optional** | Static journal figures, color-vision accessibility checks, layout audits, and print preflight |
| **5 · Studio** | [`lj-web`](lj-web/SKILL.md) | **Optional** | Reader-paced visual explainers, visual notes, concept cards, directories, and posters with render audits |
| **5 · Studio** | [`lj-slides`](lj-slides/SKILL.md) | **Optional** | Interactive HTML teaching decks and native editable PPTX presentations with visual scene verification |
| **+1 · Grant** | [`lj-grant`](lj-grant/SKILL.md) | Core | Grant proposal planning, funding-call alignment, word/budget/hygiene audits, and bundle hash locks *(yields automatically to companion `lj-nsfc` / `lj-nsfc-diagram` when installed)* |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/verify-demo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/verify-demo-light.svg">
    <img alt="Deterministic Verification Demo: Natural-Language Ask to Local SHA-256 Receipt" src="assets/verify-demo-light.svg" width="100%">
  </picture>
</p>

Machine-readable skill ownership, profiles, cluster topology, and deprecation shims live in [`config/decision-owners.json`](config/decision-owners.json) and [`config/skill-inventory.json`](config/skill-inventory.json).

---

## 5 Human-Gated Workflows

Executable workflow recipes are defined in [`_lj/recipes.json`](_lj/recipes.json). Every workflow pauses at explicit human decision gates so no agent silently widens scope, overstates claims, or processes restricted files.

| Workflow | Best Used When… | Human Decision Gates |
|---|---|---|
| [**WF01 · Spark to proposal**](workflows/01-spark-to-proposal.md) | Turning a rough puzzle into a precedent-checked, discriminating study design and proposal | Acquisition `scope` · discriminating `question` · feasibility stop rule |
| [**WF02 · Search to synthesis**](workflows/02-wide-search-to-synthesis.md) | Running a transparent, coverage-reconciled literature search into a multi-study evidence matrix | Acquisition `scope` before fetching · `corpus` coverage before deep reading |
| [**WF03 · Data to manuscript**](workflows/03-data-to-manuscript.md) | Moving from raw data & statistical analysis to claim-bound manuscript prose and figures | Analysis `scope` before estimation · `claim` ceiling before parallel text & figure drafting |
| [**WF04 · Review to submission**](workflows/04-review-to-submission.md) | Conducting an authorized referee review, matching target venues, or drafting a point-by-point rebuttal | Processing `permission` before opening material · `disposition` before drafting responses |
| [**WF05 · Knowledge to teaching**](workflows/05-knowledge-to-teaching-and-web.md) | Translating primary literature into an interactive teaching deck (`lj-slides`) or web visual note (`lj-web`) | `authorship` and target medium (`slides` or `web`) before rendering |

- Use `--profile core` for **WF01, WF02, WF04**, and text-only **WF03** (`--text-only`).
- Add `--optional lj-figure` for the **WF03** figure branch, or `--optional lj-slides` / `lj-web` for **WF05** (or install `--profile full`).
- The planner (`_lj/lj.py`) produces read-only JSON with zero external side effects. See the [Host Protocol](_lj/README.md) for state schemas, SHA-256 receipts, gates, anchors, and exit codes.

---

## Repository Layout & Protocol Reference

At the repository root you will see **18 `lj-*` directories**: **16 active public skills** (12 core + 4 optional) plus **2 deprecated forwarding shells** (`lj-design/` → `lj-question`, `lj-journal/` → `lj-review`, scheduled for removal in v6.0) kept so v4.1 script paths continue to work without breaking existing projects.

- `lj-*/` — 16 orthogonal skills (`SKILL.md`, `references/`, `scripts/`) + 2 legacy shims (`lj-design/`, `lj-journal/`).
- `_lj/` & `_shared/` — Zero-dependency Python 3.11+ planner, anchor/binding engine, ledger validator, and URL/privacy policy helpers.
- `workflows/` & `templates/` — Human-readable `WF01–WF05` guides and structured handoff templates.
- `config/`, `lint/`, `evals/`, `tests/` — Machine-readable inventory, public hygiene & contract checks, routing evals, and full unit test suite.
- `scripts/` — Multi-host installer (`install_skills.py`), Python 3.11 syntax floor checker (`check_python_floor.py`), and offline benchmarks.

<details>
<summary><strong>Local Planner CLI (<code>_lj/lj.py</code>) &amp; Offline Verification Scripts</strong></summary>

Run these directly from the checkout (or by absolute path from any project directory; zero packages required for core commands):

```sh
# Read-only workflow planning, routing, layout, and SHA-256 hashing
python -B _lj/lj.py plan WF02 --stop-after reconcile
python -B _lj/lj.py route acquire
python -B _lj/lj.py layout deep-read
python -B _lj/lj.py hash README.md

# Local PDF extraction, offline ASR, statistical checks, confidential citation audit, and offline venues
python lj-fetch/scripts/pdf_to_md.py --pdf paper.pdf --ocr off
python lj-capture/scripts/fetch_audio.py --offline --audio-file talk.mp4 --model ./model --out-dir transcripts
python lj-read/scripts/verify_numerics.py --input checks.json --fail-on-discrepancy
python lj-cite/scripts/verify_claims.py refs.json --confidential --corpus-dir papers --out citations.json
python lj-review/scripts/venues.py --journal nature
```

- **Privacy & network defaults:** Remote discovery, OA, web, and media calls require explicit `--online` plus `--privacy published` or authorized `--privacy public-candidate`. Optional external processors also require `--allow-agent`. `verify_claims.py` has its own `--online` opt-in and denies (`exit 13`) any online lookup under `--confidential`.
- **Offline venue catalogs:** `venues.py` reads the 23 bundled journal cards in [`lj-review/journals/`](lj-review/journals/) offline without uploading manuscripts. Connect a local catalog (`--catalog venues.json --calls`) to filter active special-issue calls and deadlines; see [`lj-review/references/venues.md`](lj-review/references/venues.md).

</details>

<details>
<summary><strong>Migration from v4.1 &amp; Multi-Client Topology Checks</strong></summary>

| Previous trigger (v4.1) | Current owner (v5.0) | Direct route (`_lj/lj.py route`) |
|---|---|---|
| `lj-design` | `lj-question` | `design` |
| `lj-journal` | `lj-review` | `venue` |
| `lj-workflow` | `lj-question` | `plan WF01` – `WF05` |

- Historical routes resolve via [`_lj/recipes.json`](_lj/recipes.json). `lj-fetch` is a core skill again; move v5 acquisition calls from `lj-search/scripts/` to `lj-fetch/scripts/`. Legacy `lj-fetch/scripts/fetch_web.py` and `fetch_audio.py` forward automatically when `--optional lj-capture` is installed. See [`revision-log.md`](revision-log.md).
- Test migrations in a fresh directory first. Copy installs refuse to overwrite edited managed trees or foreign directories. Use `--adopt-existing` to adopt exact links to this checkout, `--uninstall --dest DIR --dry-run` to preview clean removal, and verify multi-client mounts on Windows/POSIX with:

```sh
python scripts/install_skills.py --check-host-topology [--nsfc-root DIR] [--private-root DIR]
```

</details>

---

## Prerequisites and Verification

- **Core runtime:** Python **3.11+** standard library only (no API keys, notebook tools, or personal folders required).
- **Optional local engines:** PyMuPDF for PDF inspection, OCR for scans, `faster-whisper` + a local model directory for offline ASR, PyYAML for full YAML/journal checks, and plotting/browser/slide engines for optional `lj-figure`, `lj-web`, and `lj-slides`. See [`evals/external-dependencies.json`](evals/external-dependencies.json).
- **Full local test suite:** Install [`requirements-test.txt`](requirements-test.txt) (Python 3.12) and run the verification gates documented in [`lint/README.md`](lint/README.md):

```sh
python -B lint/run_checks.py
python -B -m unittest discover -s tests
python -B scripts/check_python_floor.py   # run with Python 3.11
```

---

## Scope, Governance, Citation & Dual License

> **Open-source release note (AS-IS):** This repository is shared open-source as-is under MIT + CC BY 4.0 as a methodological and reproducible-workflow reference. No 1-on-1 environment or setup troubleshooting is provided. Public verification tools audit bytes, anchors, counts, and schemas — they never replace human scientific judgment or authorize publication.

- **Dual License:**
  - **MIT License** ([`LICENSES/MIT.txt`](LICENSES/MIT.txt)) — Python/Shell/JavaScript scripts, test suites, and JSON/YAML schemas.
  - **CC BY 4.0** ([`LICENSES/CC-BY-4.0.txt`](LICENSES/CC-BY-4.0.txt)) — `SKILL.md` prompts, references, workflows, templates, and methodological documentation.
  - Third-party assets and acknowledgements retain their notices in [`THIRD_PARTY.md`](THIRD_PARTY.md).
- **Citation:** Machine-readable metadata is in [`CITATION.cff`](CITATION.cff) (`v5.0.0`):

```bibtex
@software{li_2027_lj_skills_v5,
  author  = {Li, Juan},
  title   = {{lj-skills}: Epistemically Grounded Agent Skills and Workflows for Scientific Research and Interactive Teaching},
  version = {5.0.0},
  year    = {2027},
  url     = {https://github.com/sahmoli/lj-skills}
}
```

- **Maintainer:** Prof. Juan Li (Department of Health and Environmental Sciences, Xi'an Jiaotong-Liverpool University) · [juanli.me](https://juanli.me/) · [ORCID 0000-0003-1147-2188](https://orcid.org/0000-0003-1147-2188).

---

## Related Open Research Infrastructure by Juan Li

| Project | Online Hub | Focus |
|---|---|---|
| **[`sahmoli/lj-skills`](https://github.com/sahmoli/lj-skills)** *(this repo)* | [juanli.me/resources/skills/](https://juanli.me/resources/skills/) | 16 verifiable research & teaching AI agent skills + 5 human-gated workflows (`v5.0.0`) |
| **[`sahmoli/ecology-conservation-resources`](https://github.com/sahmoli/ecology-conservation-resources)** | [juanli.me/resources/](https://juanli.me/resources/) | Primary-source open datasets (grants, journals & CFPs, `ecoterm v1.0` bilingual glossary, standards, `.ics` calendars) |
| **[`sahmoli/seeing-ecology`](https://github.com/sahmoli/seeing-ecology)** | [juanli.me/seeing-ecology/en/](https://juanli.me/seeing-ecology/en/) | Bilingual visual and interactive explainers of timeless concepts in ecology & conservation |
| **[`sahmoli/ai4science-skill`](https://github.com/sahmoli/ai4science-skill)** | [juanli.me/ai4science/en/](https://juanli.me/ai4science/en/) | Bilingual, source-grounded daily AI-for-Science intelligence index & read-only agent skill |
| **[`sahmoli/ai4education-skill`](https://github.com/sahmoli/ai4education-skill)** | [juanli.me/ai4education/en/](https://juanli.me/ai4education/en/) | Bilingual, source-linked reading notes & agent skill on AI in university, K-12, and family education |
