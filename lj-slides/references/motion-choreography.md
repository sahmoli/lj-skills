# Motion Choreography, Camera Math & Visual Grammar (`lj-slides`)

Distilled from Juan's benchmark decks (`ENV204 L5–L7`, `Programme Choice v1.8`), 3Blue1Brown representation engineering, Bartosz Ciechanowski explorable physics, Bret Victor direct manipulation, Heer & Robertson (2007), Bederson & Boltman (1999), van Wijk & Nuij (2003), Woods (1984), `greensock/gsap-skills` (GSAP 3.15.1), and HeyGen HyperFrames deterministic seeking.

---

## 1. Core Laws: Motion Encodes Real Relations, Never Prezi Theater

1. **The One-Question Motion Gate**: *Cover the headline and watch only the motion — can a student point to what changed, what stayed fixed, and why?*
2. **Correspondence ≠ Same Physical Entity (Scientific Continuity Law)**:
   - Keep **spatial location / pixel / sample identity** continuous across representations.
   - **NEVER** falsely morph physically distinct entities into each other! Light physically **stops** at the silicon detector; a single pixel adds **`+1`** to its histogram bin (never morph a pixel into a bar or zoom "inside" silicon to find a histogram!).
3. **Bounded Mechanism Clusters Over Infinite Prezi Canvas**:
   - Use smooth spatial zoom/un-tilt **only** where literal spatial containment or geometry exists (e.g., Earth → Suzhou → 30 m pixel, or isometric ground plate → top-down raster).
   - Across distinct conceptual domains or chapters, use a **deliberate clean cut (`0 ms` or `120–250 ms` fade) with a shared landmark & explicit relation bridge** rather than disorienting long camera flights.
   - **Two-Still Test**: A cross-boundary transition must remain understandable even as two static stills; animation reduces re-orientation effort (*Visual Momentum*) when the mapping is already honest.
4. **Empirical Honesty on Staging & Static Alternatives**:
   - **Over-staging can hurt** (Heer & Robertson 2007: staged scatter animations performed worse on tracking than direct moves). Stage ONLY to separate competing changes (e.g., rescaling axes before shifting values) — never slice one simple move into 5 sluggish phases.
   - For static spatial/trend comparisons (Robertson et al. 2008; Tversky 2002), clean side-by-side small multiples beat gratuitous animation.
5. **Physical Honesty Over Cosmetic Easing**:
   - **Light in uniform media & physical kinetics**: straight rays with leading-edge wavefront tips, `ease.linear` or true physical equation — never curved arcs for straight light rays and never cartoonish bounce overshoots!
   - **Editorial relocation & conceptual unfolding**: gentle ease-in/out (`--ease-editorial` / `JLM.ease.editorial`).
   - **Archive stillness once settled**: ZERO infinite idle loops distracting learners while the teacher speaks.

---

## 2. The 3-Phase Beat Grammar (`Cue → Change → Settle`)

Avoid simultaneous visual chaos ("everything moves at once") by partitioning each beat's `progress ∈ [0, 1]` using `JLM.phase(p, start, end, easeFn)`:

1. **Phase 1 · Cue (`p: 0.00 → 0.18`)**: Focus attention *before* motion begins — dim non-focal context (`opacity → 0.22–0.26`), pulse or highlight the origin anchor so the viewer's eye arrives first (no need to artificially wiggle objects backward).
2. **Phase 2 · Change (`p: 0.16 → 0.84`)**: Execute the **single causal transformation** cleanly (ray propagation, threshold sweep, matrix→strip morph, LUT ramp pivot, or motivated camera zoom). Keep the **invariant** visibly pinned right beside what varies (Marton Variation Theory).
3. **Phase 3 · Settle (`p: 0.80 → 1.00`)**: Land the concise numerical readout or direct label fractionally after the primary geometry settles (`follow-through`), then hold completely still at a self-contained resting frame so the instructor can pause and talk freely.

---

## 3. Role-Based Engineering Timing Table (Starting Values — Not Proven Universal Optima)

Empirical literature (Heer & Robertson 2007; Bederson & Boltman 1999; van Wijk & Nuij 2003; Klein & Bederson 2005) establishes **no single universal optimal millisecond count** across tasks. Use these **visible-motion starting values** calibrated by cognitive role, and **hold every settled resting state indefinitely until the teacher presses `Next`**:

| Motion Role | Engineering Starting Value | Curve / Velocity Rule | Dwell & Control Strategy |
| :--- | :--- | :--- | :--- |
| **Direct-on-object drag** (`JLM.bindDrag`) | **`0 ms`** (instant follow) | Direct pointer coupling; zero trailing lag | Never queue stale frames; swallow post-drag stage click. |
| **Micro-feedback / click confirm** | **`80–180 ms`** | `--ease-ui`: `cubic-bezier(0.23, 1, 0.32, 1)` | Immediate input confirmation; never block next input. |
| **Local object move / resize / dim** | **`250–600 ms`** | Gentle ease-in/out (`--ease`); active `1.0`, siblings `0.22–0.26` | Hold endpoint cleanly; use static juxtaposition if clearer. |
| **Spatial zoom / un-tilt** *(within true geography)* | **`500–1,000 ms` / phase** | Scale duration with **perceptual screen distance** (van Wijk & Nuij 2003); fix labels at `1:1` screen size | For large jumps, give overview or clean cut instead of long camera flights. |
| **Representation / domain shift** | **`600–1,000 ms` / stage** (`1.2–2.0 s` across 2–3 stages) | Stage ONLY to separate competing changes (e.g., rescaling vs value change); linear for uniform physical flow | Stop at an independent `Next` click whenever a NEW quantity domain or prediction question starts! |
| **Chapter / goal cut** | **`0 ms`** hard cut or **`120–250 ms`** soft fade | Immediate readability with shared landmark & 1-line relation bridge | Never manufacture a camera flight across unrelated chapters. |
| **Filmstrip continuous horizon pan** (`data-pan`) | **`1.4–1.65 s`** | `cubic-bezier(0.65, 0, 0.35, 1)` | Use only when adjacent slides share one literal continuous spatial horizon. |

- **Live Classroom vs. Self-Paced**: In live talks, animation ends and holds indefinitely until the teacher advances. In self-paced review, expose clean Back / Replay / Seek controls rather than slowing down autoplay.
- **Reduced Motion (`prefers-reduced-motion: reduce`)**: Remove large pans, zooms, and rotations while preserving endpoints, shared landmarks, and explicit correspondence cues.

---

## 4. Six Signature Craft Patterns (Anti-Dashboard Edition)

### Pattern A · Motivated Logarithmic Camera (`JLM.camTransform`)
Use camera motion **only** when scale or spatial containment is the pedagogical point (e.g., zooming from macro satellite orbit into a focal pixel, or `Stage → Dock` concept map). Ordinary linear `scale()` accelerates awkwardly; `JLM.camTransform(W, H, [cx0, cy0, k0], [cx1, cy1, k1], p)` implements:
- Logarithmic scale: `k = exp(lerp(ln k0, ln k1, e))`.
- Hyperbolic pan coupling when zooming (`|ln k1 - ln k0| > 1e-6`): `g = (1/k0 - 1/k) / (1/k0 - 1/k1)`.
- **Pure-pan guard when `k0 === k1`**: falls back directly to `g = e` (preventing `0/0` NaN!).
- **Screen-Space Labels Rule**: Keep explanatory text outside the zoomed `<g>` transform (re-anchoring screen-space coordinates) so labels never swell to giant 90px text or shrink below 17.5px during zoom!

### Pattern B · Object-Constant Structural Morph (`Matrix → Proportional Strip`)
When students confuse denominators (`86/100` vs `18/30` vs `18/20`), keep the exact four `<rect>` + `<text>` pairs in DOM and unfold them into a contiguous proportional strip so both denominators are directly bracketed (`hero-exemplar.html` Slide 2). Verify mid-flight paths never cross neighboring labels.

### Pattern C · Direct-on-Object Manipulation (`JLM.bindDrag`)
**Default away from detached bottom slider trays!** Follow Bret Victor & Bartosz Ciechanowski:
- Put draggable brass/rust handles **directly on the mathematical object** (e.g., dragging `[lo, hi]` stretch endpoints directly along the histogram X-axis, dragging an NDVI ray angle right on the Red–NIR scatter plot, or dragging a probe right across a satellite map).
- Keep a clean, borderless open-paper fallback (keyboard `←/→` or minimal preset pills floating directly on `#FBF7F0` paper) for accessibility and clicker flow.
- **Conditional Paired View (Ainsworth DeFT)**: Pair two side-by-side views (e.g., real satellite raster on left ↔ live LUT histogram on right) **only** on beats where learners must compare both simultaneously. Do **NOT** treat "Left Canvas / Right SVG / Bottom Grey Tray" as a default template for every mechanism!

### Pattern D · 2D → 3D → Projection Math Morph (ENV204 L7 Pattern)
Project real coordinates `(x, y, z)` through a clean 3D rotation matrix `proj(p, theta, phi)` driven by `progress ∈ [0, 1]`. Use SVG `<circle>` for `<= 350` points or HiDPI `<canvas>` for `> 350` points (keeping labels in crisp SVG/HTML overlay).

### Pattern E · Optical Rays, Dashed Telemetry & Wave Barriers
- **Light rays in uniform media**: crisp straight segments (`linear` timing) with optional soft volumetric beam halo on Canvas 2D; subtle dashed scatter branch strictly inside the atmospheric domain.
- **Dashed radio/telemetry arcs**: reveal via SVG `<clipPath>` width growth (NOT `stroke-dasharray: 1`), preserving crisp dashes so radio signals look unmistakably distinct from continuous optical rays.
- **Physical domain boundaries**: when light becomes an electronic count, halt the wave cleanly at an explicit silicon/detector barrier!

### Pattern F · Drag-Curtain Before/After Comparator (`JLM.initSwipe`)
For spatial evidence comparisons (two dates, 10 m Sentinel-2 vs 30 m classification, raw vs corrected), use `.jl-swipe` with identical bounding alignment, pointer capture, and `←/→` keyboard support.

---

## 5. Strict Property Single-Ownership & Deterministic Seek Contract

1. **One owner per property**: `window.JL` owns `.slide.on`, `JL.step`, chrome, and `N` notes. Any JS/GSAP/Canvas animated subtree MUST carry `data-anim="js"` (disabling CSS transitions inside it).
2. **Pure idempotent `render(slideEl, step, state, progress, api)`**:
   - Compute ALL DOM/SVG/Canvas state deterministically from `(step, state, progress ∈ [0..1])`.
   - Hide inactive SVG `<g>` layers via `JLM.setVis(el, op)` (`display: none` when `op < 0.005`) so hidden labels never cause false overlap alerts.
   - Explicitly reset all step-dependent attributes for earlier steps so interrupted `Next → Back` matches direct entry 100%.
3. **GSAP `seek()` & `revert()` hygiene**: Always `{ paused: true }`, explicit `fromTo()`, zero state mutation inside GSAP `onUpdate`/`onComplete`, scoped inside `JL`'s managed `gsap.context()`.
4. **QA & Reduced Motion**: Under `?qa` or `prefers-reduced-motion: reduce`, `JL.go()` jumps directly to `progress = 1` with zero timers or looping animations.
