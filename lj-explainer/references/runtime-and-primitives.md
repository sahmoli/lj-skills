# Deterministic Pure-Function Runtime & Inline Primitives (`lj-explainer`)

Inherits shared typography, CJK hygiene, contrast, and anti-slop rules from [shared visual craft and motion](../../_shared/visual-craft-and-motion.md). This file specifies the **`lj-explainer` runtime, inline primitives, and capture contract**.

## 1. Pure-Function Beat-Normalized Architecture (`u ∈ [0, B]`)

Author every stage against **beat-normalized progress `u ∈ [0, B]`** (`k ≤ u < k + 1` belongs to beat `k`) and an **immutable typed snapshot** of `params`, never wall-clock seconds or imperative tween chains:

```js
// Both hooks required (synthetic demo requires explicit --demo in study mode only):
window.__EX_COMPUTE_STATE__ = (u, frozenParams, manifest) => ({ beatIndex, p, u, ... });
window.__EX_RENDER_STAGE__  = (state, layers, ExStage, manifest) => { ... };

// Deterministic external hooks exposed by templates/explainer-shell.html:
window.__seek(tSec);                   // Exact deterministic seek
window.__seekBeatSettled(beatIdx);     // Explicit settled terminal state (p = 1.0)
window.__setParam(key, value);         // Validates type/bounds, updates controls in place
window.__enterDeterministicCaptureMode(); // Locks 1600x900 #capture-frame (stage + captions)
window.__getMeta();                    // Returns durationSec, beats, mode, sourceSha256
```

- **Boundary & reduced-motion rule**: beat `k` has explicit settled timestamp `settledT(k) = start_k + dur_k - 0.001` and settled phase `p = 1.0`. Under `prefers-reduced-motion: reduce`, `Play`/`Space`, `Prev`/`Next`, tabs, and `1–9` jump directly to settled states with zero continuous RAF animation.
- **Live-region & focus hygiene**: update `#cap-text` only when `beatIndex` changes; sync parameter inputs in-place so slider focus is never destroyed; stop propagation on tab `ArrowLeft`/`ArrowRight` so global shortcuts never double-jump.
- **Lightbox ready signal**: posts `'jl:ready'` to same-origin parent windows on load.

## 2. Seven Built-In Inline Primitives (`ExStage` in `templates/explainer-shell.html`)

1. **`domainAxisStage(parent, cfg)`**: validates finite non-degenerate domains and `ticks >= 1`; `attachAnnotationToDomain(layer, xVal, yVal, label, opts)` tethers callouts to domain coordinates inside plot bounds.
2. **`dotCohort(parent, cfg)`**: rejects `null`/`""`/negative values as missing, throws on silent overflow beyond `maxUnits`, uses unique clip IDs, and explicitly discloses tiny positive fractions (`≤ 2%`).
3. **`dataSeries(parent, axis, cfg)`**: includes uncertainty `band` bounds inside its reveal `<clipPath>` so model dashed strokes and bands are never overwritten or clipped.
4. **`conservedFlow(parent, cfg)`**: rejects `null`/`""` as missing, derives stroke width from `value * scale`, and renders explicit zero-flow state (no particles at `0`).
5. **`legible(colorHex, bgHex, targetRatio = 7.0)`**: adjusts low-contrast ink toward dark ink (on light paper) or light paper (on dark plates) until contrast meets `targetRatio`.
6. **`bodyLengthScale(hb, A = 80, exp = 0.6, minL = 22)`**: requires `exp > 0` and enforces strictly monotonic size ordering even at small sizes.
7. **`logCamera(W, H, fromCam, toCam, p)`**: motivated logarithmic zoom/pan with pure-pan `k0 === k1` guard; keep text labels outside the zoomed `<g>`.

## 3. Pacing, Captions & Dual-Viewport Floors

- **Reading speed**: `EN ≤ 200 wpm`, `ZH ≤ 320 cpm` (counting numbers as `~2` CJK chars), net `hold ≥ 2.8 s` after animation; no multi-line final orphans; use `\u00A0` between numbers and units; concise footers (`≤ 55` CJK / `≤ 95` EN chars).
- **Type floors**: `≥ 22 px` effective on `1600×900` stage (`≥ 14 px` at `1024w` and in `390×844` `#domCap`); single language on stage at a time; `1600×900` capture frame (`#capture-frame`) wraps stage + caption dock cleanly.
- **Verification**: run `scripts/verify_static.py` and `scripts/verify_render.py` (powered by `_lj/browser.py` with strict standalone route+WS isolation, zero-Pillow 10-slice SVG pixel contrast, `probe_controls`, and capture-mode audit).
