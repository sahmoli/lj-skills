# Classroom Motion Choreography & `window.JL` Contracts (`lj-slides`)

Inherits representation engineering, Scientific Continuity Law, `Cue → Change → Settle`, logarithmic camera rules, direct manipulation, CJK hygiene, and anti-slop laws from [shared visual craft and motion](../../_shared/visual-craft-and-motion.md). This file specifies **live classroom (`1280×720`) and `window.JL` deltas only**.

---

## 1. Live Classroom Pacing & Role Timing

In live lectures, **the instructor is the voice**. Never auto-play multi-beat sequences over a speaker, and hold every settled resting state indefinitely until the teacher presses `Next` (`→`).

| Classroom Motion Role | Starting Duration | Curve / Dwell Rule |
| :--- | :--- | :--- |
| **Direct-on-object drag** (`JLM.bindDrag`) | `0 ms` | Instant pointer coupling; swallow post-drag stage click. |
| **Local highlight / dim siblings** | `250–600 ms` | Active `1.0`, siblings `0.22–0.26`; static juxtaposition if clearer. |
| **Spatial zoom / un-tilt** *(literal spatial containment)* | `500–1,000 ms` | Logarithmic `JLM.camTransform` with screen-space labels (`≥ 17.5 px`). |
| **Representation / domain shift** | `600–1,000 ms` / stage | Pause at an independent `Next` click before any new prediction prompt. |
| **Chapter / goal cut** | `0 ms` or `120–250 ms` | Clean cut with shared landmark & 1-line relation bridge. |
| **Filmstrip continuous horizon pan** (`data-pan`) | `1.4–1.65 s` | Use *only* across one literal continuous spatial horizon. |

## 2. Signature Classroom Patterns (`JLM`)

- **Motivated Logarithmic Camera (`JLM.camTransform`)**: `k = exp(lerp(ln k0, ln k1, e))`, hyperbolic pan coupling with pure-pan guard when `k0 === k1` (prevents `0/0` NaN). Keep labels outside the zoomed `<g>` so text never swells or shrinks.
- **Object-Constant Structural Morph**: unfold matrix cells into a proportional strip keeping the exact `<rect>` + `<text>` pairs in DOM; verify mid-flight paths never cross neighboring labels.
- **Direct-on-Object Drag (`JLM.bindDrag`) & Swipe Comparator (`JLM.initSwipe`)**: place brass/rust handles directly on the histogram axis, scatter ray, or before/after satellite curtain with `←/→` keyboard fallback. Pair two side-by-side views only when simultaneous comparison is the exact inference (Ainsworth DeFT).
- **Optical Rays & Dashed Telemetry**: crisp linear light rays halting at explicit detector barriers; reveal dashed arcs via SVG `<clipPath>` (not `stroke-dasharray: 1`) so dashes stay crisp.
- **Editorial Craft Floors**: `1px` grid · `1.5px` open Tufte axes · `2.2px` data curves · `3.2px` active hero frame; `hollowReticleSVG(x, y)` (`fill="none"`) over evidence; minimum `17.5 px` effective type on `1280×720`.

## 3. Property Single-Ownership & Back/Next Parity

1. `window.JL` owns `.slide.on`, `JL.step`, chrome, and `N`-key speaker notes. Any JS/Canvas animated subtree carries `data-anim="js"` (disabling CSS transitions inside it).
2. `render(slideEl, step, state, progress, api)` must be pure and idempotent: hide inactive layers via `JLM.setVis(el, op)` (`display: none` when `op < 0.005`) and reset earlier-step attributes so interrupted `Next → Back` matches direct entry 100% (`scripts/filmstrip_audit.py`).
3. Under `?qa` or `prefers-reduced-motion: reduce`, `JL.go()` jumps straight to `progress = 1` with zero timers or loops.
4. For native `.pptx` degradation, map interactive beats to clean discrete static builds with full speaker notes.
