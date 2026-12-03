---
name: lj-web
description: >-
  Design, build, or audit standalone editorial HTML visual notes, panoramic mechanism syntheses,
  and Unified Table-Timeline ("表图合一") research portals with warm-paper typography and Playwright
  geometry verification. Use when creating scrollable web explainers, structured scientific resource
  directories, or interactive concept notes. Not for: 1280x720 stage slides (lj-slides), editable
  PowerPoint (.pptx via lj-pptx), or print journal figures (lj-figure).
---

# `lj-web` — Editorial Visual Notes, Panoramic Syntheses & Research Portals (`v3.11`)

Follow [../_shared/honesty-constitution.md](../_shared/honesty-constitution.md) and [../_shared/note-output.md](../_shared/note-output.md) on every run: trace every quantitative bar, date window, and claim back to verified primary sources; never fabricate citations, funding windows, or dataset accuracy numbers, and never hide scientific caveats.

## 1. Pre-Code Design Contract ("先立母题算子 · 能画不写")

Before writing HTML/SVG, formulate a concise `<= 5`-line contract ([references/editorial-and-portal-craft.md](references/editorial-and-portal-craft.md)):
1. **Triggering Anomaly ⇄ Governing Operator**: Isolate (a) the naive breakdown or empirical puzzle and (b) the single governing causal transformation, trade-off frontier, feedback loop, or rival-hypothesis crux. Never dump a flat table of contents or boxes-and-arrows text flowchart (**Pass the Strip-Text Test**: if `<text>` nodes were hidden, geometry alone should still show the mechanism).
2. **Visual-First Over Prose & Unified Table-Timeline (`表图合一`)**:
   - For structured comparisons or `n >= 12` directories/ledgers, integrate inline quantitative bars, stage lanes, or 1-symbol-1-meaning timeline glyphs directly inside the sortable/filterable table rather than duplicating prose cards above a separate chart.
   - Whenever adjudicating distinct layout or visual design options, deliver a single-file self-contained **Left-vs-Right side-by-side HTML comparison** upfront.
3. **3-Tier Visual Weight & `>= 30%` Open Warm Paper**: Allocate ~60% weight to the primary causal spine, ~25% to counterparts/uncertainty bands, and <15% to hairline scaffolding, preserving `>= 30%` unencumbered `#FBF9F6` bone paper.

## 2. Hard Palette, Typography & Accessibility Invariants

- **Warm-Paper Palette (Zero `#FFFFFF` Cards)**:
  - Ground `--paper: #FBF9F6`; subtle surfaces `--surface: #F1EEE9` / `--plate: #F3EFE8`; rules `--rule: #E2DDD6`; inks `--ink: #2E2926`, `--ink-2: #5C524B`, `--ink-3: #6E655E`.
  - Restrained archival semantic inks: `--rust: #94501F` (primary act-on / focal lineage), `--moss: #275D46` (active / eligible), `--slate: #355C6E`, `--teal: #2F6F6A`, `--ochre: #8A5614` (equal-weight rival hypotheses / human gates), `--brick: #8A3B32` (exclusion / falsifier `✕`).
- **Typography & CJK Discipline**:
  - Editorial serif (`Newsreader` / `Georgia`) + CJK (`LXGW WenKai` / `Noto Serif SC`) with **`font-weight: 400; font-synthesis: none`** (zero synthetic CJK bold) and `tabular-nums` monospace (`IBM Plex Mono`) for figures, dates, and codes.
  - **Minimum Type Floors**: Body prose `16–18px` (`<= 68ch`); UI controls, table cells, and callouts **`>= 14px`**; dense SVG axis ticks/labels **`>= 12px`**.
- **Interactive & Motion Floor**:
  - Rest state displays the complete unfragmented argument without requiring clicks; interactive filters/drawers support keyboard (`button`, `aria-expanded` / `aria-pressed`, `Escape`) and `@media (prefers-reduced-motion: reduce)`.
  - Calibrated curves (`150ms cubic-bezier(0.23,1,0.32,1)` for UI toggles; `540ms cubic-bezier(0.22,0.7,0.2,1)` for stage morphs — never `transition: all` or `ease-in`).

## 3. Deterministic Dual-Viewport Verification (`1440×900` & `390×844`)

Run `python scripts/verify_web_layout.py <file.html>` (Playwright Chromium) before delivery to verify:
1. `0` console/page errors and `0` horizontal overflow at both desktop (`1440×900`) and mobile (`390×844`).
2. `0` pure `#FFFFFF` box-soup cards and `0` sub-floor fonts (`< 12px` in SVG, `< 14px` in DOM UI/tables).
3. `0` SVG `<text>` bounding-box collisions or clipped labels.
