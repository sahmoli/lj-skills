# Multi-Source Synthesis Protocol (`dossier` · `matrix` · `waterline`)

## 1. Map-Reduce Batching, Model Routing & Plain-Clarity Discipline (`dossier`)
- **Automated Carbon Map-Reduce ([batch_deep_read.py](../scripts/batch_deep_read.py)):** Measure actual character counts of target `.md` files, split oversized books cleanly along `<!-- pdf-pNNNN -->` / `<!-- audio-tHH:MM:SS -->` boundaries into **`≤120,000`-char batches**, and run parallel headless agent CLI (`--mode plan --sandbox`, staging large prompts via `--add-dir`) so every source gets full-attention reading without flooding the main chat context:
  ```bash
  python lj-synthesis/scripts/batch_deep_read.py \
    --dir 10_raw/papers --question "<core question>" \
    --out-dir 30_work/<topic>/batches \
    --reduce-out 30_work/<topic>/dossier.md \
    --map-model $LJ_MODEL_FAST \
    --reduce-model $LJ_MODEL_REASONING
  ```
  Incremental SHA-256 caching (`batch-index.json`) is enabled by default so adding late downloads re-reads only new/modified batches. Fallback when agent CLI CLI is unavailable or quota-limited: chunk manually into `≤120,000`-char batches and switch the main Antigravity chat to pure `Gemini 4 Carbon (High)`.
- **Gate 2 Interactive Model Rule:** Keep `the host orchestrator` for Stages 1–3 (`lj-search`, `lj-search`, `lj-search (Track B)`, HTML/scripts). If drafting or revising interactive dossier prose manually in chat instead of via `batch_deep_read.py`, **never leave `Orchestrator` active**, because Orchestrator delegates `write_file` / `edit_file` turns to `fast executor`; switch to pure `Gemini 4 Carbon (High)`.
- **Two-Tier Anti-Trivia Law (`主干讲透底层第一性原理 × 底账沉降法医细目`) & Plain Clarity (`浅白明晰`):**
  - **Upstream Main Spine (`§一 全景坐标与底层第一性原理`):** A dossier must first expose the *deepest generative mechanism* (`World → Trace → Warrant → Next Move`—why distinct underlying worlds generate identical traces, what hidden premises collide, where master practices or AI shortcuts fail, and what action actually changes our warrant). Ban coined metaphors and buzzword compounds; write clear, penetrating prose (*who measured what, what surprised them, and why it changes decisions*).
  - **Downstairs Forensic Ledger (`coverage-table.md` / `### 待补与范围审计底账`):** Never dump bibliographic accounting (`29/41 readable`, un-OCRed page counts, `27 vs 28` archival box discrepancies, online-first vs print-issue years) into the opening thesis or core synthesis bullets. Route completeness/version ceilings strictly downstairs so the main spine stays razor-sharp while remaining 100% auditable.
- **Contested-Claim Packets & Native `Bases` (`v4.0` Contested Mode):** When adjudicating conflicting multi-source claims, emit atomic `claims/<claim-slug>.md` files (recording `study_cluster_id`, effective independent count `n_eff` to defeat citation/evidence laundering, `counterexample_search_bound`, `status: supported | contested | underdetermined`, and valid page anchors) paired with a `claims.base` table (`All` and `Contested` views)—and validate them deterministically with [validate_claims.py](../scripts/validate_claims.py) (or `verify_synthesis.py --claims-dir claims/`).
- **Genre Tags:** Tag every source explicitly (`[实证论文]` / `[综述]` / `[专著]` / `[纪实长文]` / `[亲历播客]` / `[预印本]` / `[⚠️已撤稿]`). Keep non-digitized physical books or standalone figure PDFs visible under `### 待补与人工翻阅线索` (anti-digitization-survivorship rule).
- **Workbench-Adapted Locator Syntax ([workbench.py](../../_shared/workbench.py) & [compile_highlights.py](../scripts/compile_highlights.py)):**
  - Default `plain` mode uses portable standard Markdown links targeting `<pdf_rel>#page=5` (for example `corpus/<slug>.pdf#page=5`).
  - Inside an Obsidian/`<vault-root>` vault (`obsidian-hub`), `compile_highlights.py` resolves inline `<!-- hl:yellow|red:<verbatim phrase> -->` directives against `window.pdfjsLib` items into exact `PDF++` dual-color highlights (`[[10_raw/papers/<slug>.pdf#page=5&selection=bIdx,bOff,eIdx,eOff&color=yellow|P5]]`, or `rect=` on figure-only pages; `\|` inside tables).
  - JATS XML sources link to section headings/anchors (`<!-- jats-sec:... -->`) and never invent PDF page numbers.
  - Any `obsidian://open?...` URI must percent-encode `#page=` as `%23page%3D`.

## 2. Canonical Dossier Template
```markdown
---
kind: dossier
mode: dossier          # dossier | matrix | waterline
topic: "<kebab-slug>"
title: "<Topic Title>"
provenance: ai-draft
privacy: lab-internal  # private | lab-internal | public-candidate | published
source_count: 0
updated: YYYY-MM-DD
---

# <Topic Title> · Cross-Source Synthesis Dossier

## 我的直觉、困惑与主线草稿 (Author Lock)
<!-- Human authorship lock: AI and scripts must preserve byte-for-byte -->
- 初始问题与直觉：
- 翻阅材料撞出的新主线：

## 一、全景坐标与核心张力

## 二、一题一议材料导览与证据矩阵

### 待补与人工翻阅线索

## 三、换镜重排（横看演变 · 竖看交锋 · 斜看盲区）

## 四、异构盲区轻拍 & 必翻原页路标

## Changelog
- `YYYY-MM-DD`: Initialized via `lj-synthesis` v3.0.
```

## 3. `waterline` Mode Structure
When upgrading a prior report or chapter brief against current literature + live web/practitioner channels:
1. **Still Durable (Slow Variables):** foundational mechanisms and replicated empirical baselines.
2. **Outdated / Superseded:** claims invalidated by newer benchmarks, retractions, or architectural shifts.
3. **New Waterline Shifts (`YYYY-MM`):** newly verified empirical findings vs practitioner workflows (kept in separate subsections with explicit provenance).
