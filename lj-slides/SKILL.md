---
name: lj-slides
description: >-
  Design, build, edit, or render-verify scientific talks, lecture decks, and interactive teaching
  courseware across two engines: Engine A — step-by-step 1280x720 single-file interactive HTML/SVG
  teaching scenes bridging the expert blind spot; Engine B — native editable PowerPoint (.pptx)
  research talks and lecture decks with speaker notes and per-slide visual audits. Trigger on
  "lj-slides", "lj-pptx", "做课件", "互动课件", "做PPT", "pptx", "slide deck", "lecture slides",
  "conference talk". Not for: print journal figures (lj-figure) or scrollable editorial web
  notes/portals (lj-web).
---

# `lj-slides` (`v4.5` · Dual-Engine Interactive HTML Scenes & Editable `.pptx` Decks)

Follow [../_shared/honesty-constitution.md](../_shared/honesty-constitution.md), [../_shared/handoff-protocol.md](../_shared/handoff-protocol.md), and [../_shared/note-output.md](../_shared/note-output.md) on every run: never fabricate scientific measurements, citations, or accuracy metrics; label simplified pedagogical numbers `Illustrative`; preserve scientific claims faithfully.

## Medium Scope Guard & Engine Router (Pick One Upfront)
1. **Engine A — Interactive `1280×720` HTML/SVG Teaching Scene (default for interactive explainers, live parameter tuning, stepwise mechanism animations, and HTML courseware):**
   - Outputs **one zero-dependency offline HTML5 file** verified across Antigravity, Claude Code, Codex, and OpenCode.
   - Load [references/motion-and-visual-craft.md](references/motion-and-visual-craft.md), [references/pedagogy-and-storytelling.md](references/pedagogy-and-storytelling.md), and [references/visual-craft-and-illustration.md](references/visual-craft-and-illustration.md) on demand; start from [assets/scene-starter.html](assets/scene-starter.html); verify via [scripts/verify_scene.py](scripts/verify_scene.py) (and [scripts/filmstrip_audit.py](scripts/filmstrip_audit.py) for multi-frame transitions).
2. **Engine B — Native Editable `.pptx` Deck (formerly `lj-pptx`; default for conference talks, collaborator-editable decks, defenses, and PowerPoint handoffs):**
   - Lock a compact internal deck plan (audience, duration, purpose, sources, stable slide IDs) via [references/deck-plan.md](references/deck-plan.md) and [references/talk-engine.md](references/talk-engine.md) (plus [references/teaching-handoff.md](references/teaching-handoff.md) / [references/teaching-visuals.md](references/teaching-visuals.md) / [references/kami-provenance.md](references/kami-provenance.md) for teaching decks).
   - Build native editable `.pptx` via [scripts/deck.py](scripts/deck.py), validate outlines with [scripts/validate_outline.py](scripts/validate_outline.py), and render-audit every slide via [scripts/render_deck.py](scripts/render_deck.py) per [references/deck-acceptance.md](references/deck-acceptance.md). If rendering tools are unavailable, declare the output visually unverified rather than claiming PASS.

---

## Engine A · Three Teaching Gates & `1280 × 720` Stage QA
Experts compress 5–8 mental steps into one jump (*expert blind spot*, Nathan & Petrosino 2003). Raw AI dumps finished tables and subscript formulas onto Step 0. Engine A enforces an idempotent state machine where each `→` click advances **one learner judgment shift**:

- **Gate 1 · Whole-System Map (`Zoom In → Mechanism → Zoom Out`):** Anchor on **one recurring illustrated panorama** (never text-box flowcharts). Animate ONLY real physical/logical change (Ploetzner et al. 2021).
- **Gate 2 · Process Before Formula (`Build in Human Thought Order; Name It Last`):** Use `6–8` thin generative beats (`concrete origin → physical/logical boundary → step-by-step tally → Role 1 → prediction pause → Role 2 → unscaffolded transfer`). **Step 0 MUST NOT show final percentages (`= XX%`) or `.term-badge`.** Match cross-view headers word-for-word; keep open hollow reticles strictly on spatial maps/cohorts (never over numbers inside matrix cells).
- **Gate 3 · Lock the Invariant (`Pin What Stays True; Vary One Knob Live`):** Badge invariants `LOCKED` (neutral `#EAE1D0` keystone on shared counts) and lock semantic colors across every beat (Forest Green `#2F6A3D`, Warm Rust `#94501F`, Cobalt `#1D5A88`, Dashed Coral `#A8241A`). Attach `stopPropagation()` on `pointerdown` + `click` and call `el.blur()` on `pointerup`/`change` so presentation clickers (`→`/`Space`) never trap inside sliders. Include `>= 1` `[data-pred]` prediction pause and an unscaffolded final transfer beat.
- **Stage Geometry & Motion Floor (`1280 × 720`):**
  - Open warm paper (`#FBF7F0`), zero `#FFFFFF` box-soup cards; **every visible stage font `>= 17.5px`** (`<= 28` words/beat; bilingual `BEATS[k].en/.zh` notes via `N` key).
  - Non-overlapping zones: Header `y: 30..144`, `#leftCol` `x: 64..580, y: 164..584` (Flexbox, never stacked absolute cards), `#rightCol` `x: 636..1216, y: 164..584`, Footer `#take`/`#hud` `y: 600..706`.
  - GPU motion ONLY (`transform`, `opacity`, `<path class="draw-path" pathLength="1">`; UI pills `140ms cubic-bezier(0.23,1,0.32,1)`, stage beats `540ms cubic-bezier(0.22,0.7,0.2,1)`, honor `prefers-reduced-motion: reduce`).
  - Keep single scenes lean (`<= 280` lines / `<= 20 KB`; generate dot cohorts via JS loops). Verify with `python scripts/verify_scene.py <file.html>` or `window.SCENE.selfAudit()`.
  - **Optional Local Studio Courseware Pack:** When `$LJ_STUDIO_BRAND_DIR` is set, load local course blueprints (`env117.md`, `env204.md`), local starter engines (`jl-engine.js`, `pack_standalone.py`), and workspace release gates on top of this canonical skill without forking `lj-slides`.
