---
name: lj-web
description: >-
  Design, build, or audit standalone editorial HTML visual notes, panoramic mechanism syntheses,
  interactive explainers, and Unified Table-Timeline ("表图合一") scientific directories with
  warm-paper typography, causal SVG geometry, and Playwright dual-viewport verification. Trigger
  on "lj-web", "一图读懂", "表图合一", "图解笔记", "visual note", "editorial web", "research portal".
  Not for: 1280x720 stage slides or .pptx decks (lj-slides), or print journal figures (lj-figure).
---

# `lj-web` (`v4.0` · Editorial Visual Notes, Panoramic Syntheses & Research Portals)

Follow [../_shared/honesty-constitution.md](../_shared/honesty-constitution.md) and [../_shared/note-output.md](../_shared/note-output.md) on every run: trace every quantitative bar, date window, and claim back to verified primary sources; never fabricate citations, funding windows, or accuracy numbers, and never hide scientific caveats.

## 1. Pre-Code Design Contract ("先立母题算子 · 能画不写")
Before writing HTML/SVG, state a concise `<= 5`-line design contract ([references/editorial-and-portal-craft.md](references/editorial-and-portal-craft.md)):
1. **Triggering Anomaly ⇄ Governing Operator:** Isolate (a) the naive breakdown or empirical puzzle and (b) the single governing causal transformation, trade-off frontier, feedback loop, or rival-hypothesis crux. Never dump a flat table of contents or boxes-and-arrows text flowchart (**Pass the Strip-Text Test**: if `<text>` nodes are hidden, SVG geometry alone still reveals the mechanism).
2. **Visual-First Over Prose & Unified Table-Timeline (`表图合一`):** For structured comparisons or `n >= 12` directories/ledgers, integrate inline quantitative bars, stage lanes, or 1-symbol-1-meaning timeline glyphs directly inside the sortable/filterable table rather than duplicating prose cards above a separate chart ([references/portals-and-directories.md](references/portals-and-directories.md)).
3. **Side-by-Side Comparison First:** When adjudicating distinct layout or visual design options, deliver a single-file self-contained **Left-vs-Right side-by-side HTML prototype** upfront.
4. **3-Tier Visual Weight & `>= 30%` Open Warm Paper:** Allocate ~60% weight to the primary causal spine, ~25% to counterparts/uncertainty bands, and <15% to hairline scaffolding, preserving `>= 30%` unencumbered warm paper.

## 2. Signature Warm-Paper Palette, Typography & Motion Invariants
- **Warm-Paper Palette (Zero `#FFFFFF` Box-Soup Cards; customizable via CSS tokens in [references/tokens-and-assets.md](references/tokens-and-assets.md)):**
  - Ground `--paper: #FBF9F6` (`#FAF8F3` for print posters); subtle surfaces `--surface: #F1EEE9` / `--plate: #F3EFE8`; rules `--rule: #E2DDD6`; inks `--ink: #2E2926`, `--ink-2: #5C524B`, `--ink-3: #6E655E`.
  - Restrained archival semantic inks: `--rust: #94501F` (primary act-on / focal lineage), `--moss: #275D46` (active / eligible), `--slate: #355C6E`, `--teal: #2F6F6A`, `--ochre: #8A5614` (rival hypotheses / human gates), `--brick: #8A3B32` (exclusion / falsifier `✕`).
- **Typography & CJK Discipline:** Editorial serif (`Newsreader` / `Georgia`) + CJK (`LXGW WenKai` / `Noto Serif SC`) with **`font-weight: 400; font-synthesis: none`** (zero synthetic CJK bold) and `tabular-nums` monospace (`IBM Plex Mono`) for figures, dates, and codes. Floors: prose `16–18px` (`<= 68ch`), UI/table cells **`>= 14px`**, dense SVG labels **`>= 12px`**.
- **Interactive & Motion Floor ([references/motion-and-svg-craft.md](references/motion-and-svg-craft.md)):** Rest state renders the complete unfragmented argument without requiring clicks; interactive filters/drawers support keyboard (`button`, `aria-expanded` / `aria-pressed`, `Escape`) and `@media (prefers-reduced-motion: reduce)`. Calibrated curves (`150ms cubic-bezier(0.23,1,0.32,1)` for UI toggles; `540ms cubic-bezier(0.22,0.7,0.2,1)` for morphs — never `transition: all` or `ease-in`).

## 3. Progressive References & Deterministic Dual-Viewport QA
- Visual notes & panoramic syntheses: [references/visual-notes.md](references/visual-notes.md)
- Portals & `表图合一` directories: [references/portals-and-directories.md](references/portals-and-directories.md)
- Motion & SVG craft: [references/motion-and-svg-craft.md](references/motion-and-svg-craft.md) · Tokens: [references/tokens-and-assets.md](references/tokens-and-assets.md)
- Run `python scripts/verify_web_layout.py <file.html>` (Playwright Chromium) to verify `0` console errors, `0` horizontal overflow at desktop (`1440×900`) and mobile (`390×844`), `0` `#FFFFFF` cards, `0` sub-floor fonts, and `0` SVG text collisions.
