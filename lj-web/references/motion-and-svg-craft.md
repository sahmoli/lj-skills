# Motion Engineering & SVG Visualization Craft

Distilled from Emil Kowalski (`emil-design-eng`, `choreograph`, `review-animations`), `svg-animation`, `gsap-timeline`, `60fps-animation`, `accessible-animation`, and `warm-paper visual spec C1–C3`.

---

## 1. Easing & Duration Tokens

Never use built-in `ease-in` (delays initial movement and feels sluggish) or `transition: all`.

```css
:root {
  /* Crisp UI controls (dropdowns, tabs, hover/press, drawers) */
  --ease-out:    cubic-bezier(0.23, 1, 0.32, 1);
  --ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);

  /* On-screen spatial morphs, Stage -> Dock, & diagram reveals (Juan's deck/card standard) */
  --ease-stage:  cubic-bezier(0.22, 0.7, 0.2, 1);
  --ease-in-out: cubic-bezier(0.45, 0, 0.55, 1);
}
```

| Interaction / Scene Element | Duration Budget | Easing & Physicality Rule |
| :--- | :--- | :--- |
| Keyboard shortcuts, high-frequency filter/tab switches | **`0ms` (or `≤ 120ms` color)** | Never block rapid scanning or keyboard navigation with motion. |
| Button `:active` press feedback | `120–160ms` | `transform: scale(0.97)` on `:active`; gate `:hover` with `@media (hover: hover) and (pointer: fine)`. |
| Popovers, tooltips, dropdowns | `150–220ms` | Start from `scale(0.96); opacity: 0` (never `scale(0)`), anchored to trigger `transform-origin`. |
| Collapsible drawers / `<details>` | `200–300ms` | Use CSS Grid `grid-template-rows: 0fr -> 1fr` (or `interpolate-size: allow-keywords`), never animate `height` in px per frame. |
| Diagram layer reveal / card state step | `450–650ms` | `--ease-stage`; sequence only when order encodes cause → effect. |
| Big Stage → Dock zoom or scene transition | `1200–1400ms` | Presenter-triggered or one-time narrative beat; never loop endlessly on web pages. |

---

## 2. Choreography & Compositor Performance

1. **Cast Elements Before Writing Timing**:
   - **Lead** (the single changing datum, moved species, or active mechanism): moves first and furthest.
   - **Support** (linked bar, counter, caption): moves in parallel (`<`) or tight overlap (`30–80ms`), smaller travel.
   - **Decoration / Static** (containers, dividers, background axes): stays still (`pointer-events: none` on background grids).
   - **Hard Rule**: One entrance per container. If a drawer or card enters, its internal rows are already present — never stagger children inside a moving parent.
2. **GPU-Only Properties for UI Chrome (`60fps`) & Scientific Geometry Fidelity**:
   - For general UI chrome, hover/press states, and layer reveals, animate **`transform` (`translate`, `scale`, `rotate`) and `opacity` only** (plus SVG `stroke-dashoffset`). Never animate `top`, `left`, `width`, `height`, `margin`, or `box-shadow` directly, and avoid heavy `<feGaussianBlur>` or SVG drop-shadow filters on moving elements.
   - **Explicit Exemptions**:
     1. Collapsible `<details>` / drawers may use `grid-template-rows: 0fr -> 1fr` (as specified in §1).
     2. **Computed scientific SVG geometry** (e.g., exact core-area polygons, axis-locked curves, empirical trajectories) may update geometric SVG attributes (`d`, `points`, `x`, `y`, `width`, `height`) from verified formulas/data; never distort quantitative data trajectories with decorative UI easing when linear or model-defined time/parameter stepping is required.
3. **FLIP for Structural Moves (e.g., Matrix Cell → Formula / Bar)**:
   - Batch all `getBoundingClientRect()` reads *before* mutating DOM state; divide `dx, dy` by any parent `transform: scale(k)` stage factor; invert with `translate(dx, dy)` and play back to `transform: none`.
   - Before choosing straight-line flight, check geometry: if the flight path crosses neighboring labels or numbers, use **in-place color/border identity + bracket drawing** instead of flying chips!

---

## 3. Clean SVG Authoring & Stroke Draw-On

- Always inline interactive `<svg>` in the DOM with an explicit `viewBox="0 0 W H"` (avoid hardcoded pixel widths that clip on `390px` mobile; ensure internal `<text>` scales to `≥ 14px` effective CSS height on mobile).
- **Zero-JS Normalized Stroke Draw-On**:
  ```html
  <path class="trace" pathLength="1" d="M24,180 C110,180 150,60 310,60" fill="none" stroke="#94501F" stroke-width="2.2"/>
  ```
  ```css
  .trace {
    stroke-dasharray: 1;
    stroke-dashoffset: 1;
    transition: stroke-dashoffset 0.9s var(--ease-stage);
  }
  .is-revealed .trace { stroke-dashoffset: 0; }
  ```
- **When to Reach for GSAP 3 Timeline**:
  - Use plain CSS / WAAPI for 1–3 state toggles.
  - Reach for `gsap.timeline({ defaults: { duration: 0.6, ease: "power2.out" } })` with named `addLabel()` + position parameters (`"<"`, `"+=0.2"`) when coordinating 4+ linked SVG steps that require play, pause, reverse, or scrubbing. Never chain loose `delay`s without a timeline.

---

## 4. Tiered `prefers-reduced-motion` & Deterministic Seek Harness

Never break readability or leave elements stuck at `opacity: 0` when motion is reduced or JS is paused for QA. *(Purely static pages with no timeline/animation are exempt from exposing `window.__seek`.)*

```js
const params = new URLSearchParams(location.search);
const isQA = params.has('qa');
const rawT = params.get('t');
const parsedT = rawT !== null && rawT.trim() !== '' ? Number(rawT) : NaN;
const hasExplicitT = Number.isFinite(parsedT);
const clampT = (t) => Math.min(TL_END, Math.max(0, t));
const reduceMotion = isQA
  || params.get('reduce') === '1'
  || window.matchMedia('(prefers-reduced-motion: reduce)').matches;

// Primary deterministic seek hook for Playwright / render_audit.py QA.
// Compute visual state purely from clamped tSec (freeze active RAF/clocks and recompute DOM/SVG/canvas
// directly, rather than relying on GSAP onUpdate callbacks that tl.seek() suppresses by default):
window.__seek = (tSec) => {
  const t = clampT(Number(tSec));
  // renderPureState(t); // and if using GSAP: tl.pause(); tl.seek(t, true); renderPureState(t);
};
// Backward-compatible alias for legacy editorial concept notes tooling (shot_c6.py):
window.__exviz = Object.assign(window.__exviz || {}, { set: (tSec) => window.__seek(tSec) });

// Always honor explicit ?t=<sec> first (including ?qa&t=1.5 intermediate-frame captures):
if (hasExplicitT) {
  window.__seek(parsedT);
} else if (reduceMotion) {
  window.__seek(TL_END); // Jump straight to complete, self-explanatory summary state
}
```

- **Minimal Animation QA Checks**: Test normal playback and `prefers-reduced-motion: reduce` separately (since `?qa` sets `reduceMotion=true`); verify repeated `__seek(t)` calls are idempotent and match normal playback at the same timestamp `t`; profile heavy SVG geometry, stroke, and grid transitions in DevTools rather than assuming GPU compositing.
