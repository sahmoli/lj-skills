# Motion Choreography & Editorial Visual Craft (`lj-slides`)

 Synthesizes Emil Kowalski's UI motion engineering (`animate` / `choreograph`), deterministic SVG vector animation (`pathLength="1"`), and cognitive multimedia principles (Mayer, Marton, 3Blue1Brown, Ciechanowski).

---

## 1. Should This Animate At All? (The Motion Gate)

Before adding any CSS transition, SVG draw-on, or JS tween, pass this two-part test:
1. **Cover-the-Text Test**: Hide the headline. Can a learner watch the visual alone and point to **what changed**, **what stayed locked**, and **why**?
2. **Static Wins When Nothing Moves**: If two states are already clear side by side without temporal or spatial transformation, keep them static. Never add floating background loops while the instructor is speaking (exception: explicitly framed micro-summary cards whose entire purpose is demonstrating an invariant vs. a moving variable).

---

## 2. Two-Speed Timing & Curve Discipline

Never use one uniform `300 ms ease` everywhere. Separate **user-interface feedback** from **pedagogical explanation**:

| Role | Duration | Easing Curve | Rules |
| :--- | :--- | :--- | :--- |
| **UI Micro-Feedback** (pill click, hover, toggle) | `120–180 ms` | `cubic-bezier(0.23, 1, 0.32, 1)` (`--ease-ui`) | Add `:active { transform: scale(0.97); }`. Gate hover behind `@media (hover: hover) and (pointer: fine)`. |
| **Local Teaching Step** (highlight, dim siblings, bridge draw-on) | `500–750 ms` | `cubic-bezier(0.22, 0.7, 0.2, 1)` (`--ease-stage`) | Partition as **Cue (`0–18%`) → Change (`16–84%`) → Settle (`80–100%`)**, then hold completely still until next `→`. |
| **Structural Pivot / Spatial Relocation** (column ↔ row frame, cell → numerator flight) | `600–950 ms` | `cubic-bezier(0.45, 0, 0.55, 1)` (`--ease-sym`) | Keep the shared anchor visibly pinned (`LOCKED`) while the frame or counterpart moves around it. |
| **Physical Propagation** (light ray in uniform medium, constant flow) | `600–1,000 ms` | `linear` | Never use curved arcs or spring bounce on straight physical rays or scientific data curves! |

### Automatic Blocks (Never Ship)
- **Never `transition: all`** — list exact GPU properties (`transform`, `opacity`, `stroke-dashoffset`, `clip-path`).
- **Never `transform: scale(0)`** — enter from `scale(0.95)` + `opacity: 0` (nothing in nature pops from zero).
- **Never `ease-in` on UI entrances** — it delays initial motion when the viewer is watching most closely.
- **Never uniform metronome stagger** (`i * 100ms` across 10 items) — cast **1 Lead + 1–2 Supports**; keep containers static when inner items move (*one entrance per container*).
- **Always honor `prefers-reduced-motion: reduce`** — collapse movement into instant clean state transitions while preserving color/highlight cues.

---

## 3. Normalized Zero-Math SVG Stroke Draw-On

To draw a spatial routing bridge, ray, or curve cleanly without measuring pixel path lengths in JS, put `pathLength="1"` directly on the SVG `<path>` or `<line>`:

```html
<path class="draw-path" id="rowBridge" pathLength="1"
      d="M 186,498 V 516 H 622 V 268 H 640"
      fill="none" stroke="#1D5A88" stroke-width="2.2"/>
```

Toggle `.on` in `renderScene(step)` (`stroke-dasharray: 1; stroke-dashoffset: 1 → 0`). For **dashed** bridges that should appear cleanly without scrambling dash spacing, wrap the dashed `<path>` in an animated `opacity` layer or a growing `<clipPath>`.

---

## 4. Seven Editorial Visual Rules (Anti-"Rough AI SVG")

1. **Open Warm Paper (`#FBF7F0`), Zero `#FFFFFF` Cards**: Let diagrams, matrices, and axes sit directly on warm paper with `30–40%` open breathing room. Use at most `0–2` callout containers per beat.
2. **Word-for-Word Cross-View Headers + Orthogonal Routing**: If a diagram on the left maps to a table/chart on the right, use **identical header text** on both (`OUR MAP ↓` ↔ `OUR MAP ↓`, `GROUND TRUTH →` ↔ `GROUND TRUTH →`) and route `H/V` bridges around labels with zero crossings.
3. **Open Hollow Reticles Over Evidence**: Use `hollowReticleSVG(x, y)` (`fill="none"`) + a clipped `4×` zoom inset when pointing at small features — never cover evidence with a solid dot.
4. **Shared-Numerator Neutral Keystone**: When two viewpoints share a core count (e.g., `43` in `43/57` vs `43/50`), keep `43` in neutral `#EAE1D0` / `#3A2E27` dark ink, and lock Role 1 to Forest Green (`#2F6A3D`) and Role 2 to Warm Rust (`#94501F`) across every slide.
5. **4-Tier Stroke Hierarchy**: `1px` grid/hairline · `1.5px` open Tufte axes (left & bottom spines only) · `2.2px` data curves & routing bridges · `3.2px` active hero selection frame.
6. **Direct-on-Object Labels (`>= 18 px`)**: Label curves, bars, and cells directly instead of forcing learners to hunt a detached legend.
7. **Deterministic Back-Step Reset**: Inside `renderScene(step, state)`, always hide elements belonging to `step > currentStep` via `setVis(el, false)` (`display: none`) so pressing `←` restores every earlier frame cleanly with zero ghost overlaps.
