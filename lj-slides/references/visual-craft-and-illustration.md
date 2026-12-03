# Editorial Visual Craft & Anti-Rough-SVG Guide (`lj-slides`)

> **Meta-Principle 0 (`Video_Explainer_Instructions.md` §7):**
> **Automated QA gates only catch errors — they NEVER catch mediocrity.**
> Passing `verify_deliverable.py` (0 errors) and `filmstrip_audit.py` (0 failures) is the *floor*, not the bar.
> Ask of every hero frame: **Placed beside Bartosz Ciechanowski, 3Blue1Brown, *NYT Graphics*, *The Pudding*, or Juan's `a remote-sensing course L5/L6/L7` & `UG Programme Choice v1.8`, does anything look like rough AI clip-art or a cramped box-soup dashboard?**

---

## 1. The 7 Dead Giveaways of "Rough AI SVG" (Explicitly Banned!)

Gemini 4 Neon / Carbon (and other LLMs) fall into 7 predictable visual traps unless structurally blocked:

| # | Amateur AI Trap | Why It Looks Cheap | Editorial Replacement (`lj-slides`) |
| :---: | :--- | :--- | :--- |
| **1** | **Box-Soup / Bento Borders** | Wrapping every chart, readout, sky diagram, and slider in `#F2EADD` rounded cards with `#DCD3C3` borders suffocates negative space and looks like a generic SaaS dashboard. | **Open Warm-Paper Composition (`#FBF7F0`)**: Let axes, histograms, satellite rasters, and controls breathe directly on bare warm paper (`30%–40%` negative space). Follow `lj-slides warm-paper tokens`: **at most 0–2 value containers per hero stage**, never wrap plots or controls in grey trays! |
| **2** | **Lollipop / Clip-Art Primitives** | `circle()` green balls on brown sticks, pointy triangle pine trees, 3-rectangle cartoon satellites, flat blue water rectangles. | **Real Observations First, Technical Minimalism Second**: Use real satellite imagery / measured raster slices / real photographs for natural scenes; when illustrating an optical/physical schematic, use crisp architectural geometry (`L6_s18` sun-angle rays, clean technical profiles) or vetted organic Bezier silhouettes. |
| **3** | **Simultaneous Multi-Panel Cramming** | Squeezing 5 sub-diagrams (`World + Dish + File + LUT + Monitor + Tray + 5 Pills`) into one `1280×720` frame shrinks every object into miniature clutter. | **Stage → Dock & Single-Focus Staging**: Give the active beat **`65%–75%`** of the canvas; dock/recede prior context into a borderless low-contrast anchor (`opacity ~0.22`), or open a clean 2-view Ainsworth pair only when direct simultaneous comparison is the beat's exact inference. |
| **4** | **Uniform Clunky Strokes** | Drawing gridlines, axes, outlines, and primary data signals all at `1.5–2px` flattens visual hierarchy. | **4-Tier Editorial Stroke Hierarchy**: `0.75px` hairlines (subtle reference ticks, leader lines) · `1.25px` structural spines (open Tufte axes, clean instrument silhouettes) · `2.2–2.5px` primary data/LUT curves · `3.0–3.5px` hero focal trajectory / active ray. |
| **5** | **Detached Slider Trays** | Burying an `<input type="range">` inside a clunky bottom control box forces eyes to bounce back and forth between the control and the graphic (Mayer Split-Attention). | **Direct-on-Object Manipulation (Bret Victor / Ciechanowski)**: Place draggable brass/rust handles **directly on the histogram axis, scatter brush, or image curtain** (`JLM.bindDrag()`), plus clean borderless preset pills right on open paper (keeping keyboard accessibility intact!). |
| **6** | **Muddy / Cartoon Colors & Heavy Glows** | Neon cyan/bright blue rectangles, heavy drop shadows on cards, or fuzzy radial white ellipses (`pill()`) behind text. | **Archival Editorial Palette**: `#FBF7F0` paper, `#3A2E27` ink, `#94501F` rust (1 focal role per frame!), cobalt `#1F5A92` for stored data, botanical `#2F6A3D` for physical/vegetation truth, muted stone `#C8BEB0` for background distributions. Shadows ONLY on tiny floating pins/handles, NEVER on panels. |
| **7** | **Skipping Still-Frame Critique** | Animating a rough layout right away hides composition flaws behind motion. | **Still-First Frame-Approval Gate** (Section 3 below): Render and visually inspect the **full-stage Hero Still** BEFORE writing transition choreography! |

---

## 2. Visual Asset Division of Labor (Choosing the Right Medium Per Element)

Never force one medium to do everything — match each layer to what it renders cleanly within the `<= 4.5 MB` offline standalone budget:

1. **Measured Scientific Evidence (Satellite imagery, terrain, high-res photos, paper figures)** → **Real raster data (`Uint16Array` live Canvas 2D LUT or crisp WebP)** directly on open warm paper (no heavy dark monitor bezels unless the "screen" metaphor itself is the concept being taught — even then, keep the bezel ultra-refined, razor-thin `2–3px`!).
2. **Mathematical & Analytical Geometry (Rays, curves, histograms, scatter plots, vectors, confusion matrices, scales)** → **Exact programmatic SVG / HiDPI Canvas 2D** with open Tufte axes (bottom & left spines only, zero closed chart boxes, direct value labels at curve/bar ends, `font-variant-numeric: tabular-nums`).
3. **Physical / Optical Context (Earth horizon, atmosphere, sensor cutaway, biological/ecological silhouettes)** →
   - Prefer **real cropped imagery** (e.g., real natural-color Landsat slice in subtle perspective as the ground surface!) OR **soft atmospheric washes that feather seamlessly to `#FBF7F0` paper** (zero hard rectangular sky borders!) + crisp minimalist technical line drawings.
   - Reuse identical geometry/assets whenever an object reappears across slides; never regenerate a rough variant per slide.

---

## 3. Mandatory Workflow for Gemini 4 Neon / Carbon: Still-First → Hardest Transition → 3-Lens Critique

No prompt slogan ("make it like 3B1B") guarantees taste. Enforce this concrete **3-Gate Visual Craft Loop** instead:

### Gate A · Hero Still First (Before Any Transition Code!)
1. Build and render the **single most important resting frame** (e.g., the Aha comparison frame or the main physical mechanism frame) at `1280×720`.
2. Open the PNG via `read_file` and compare it side-by-side against Juan's visual precedents (`a remote-sensing course L5_s12/s16`, `L6_s25`, `L7_s10`, `UG Programme Choice v1.8` — open warm paper, generous negative space, crisp Newsreader italic emphasis, zero box-soup).
3. If the Hero Still has rough primitives, cramped panels, or unnecessary bordered boxes, **redesign the layout right here** before adding a single transition or secondary slide.

### Gate B · Hardest Transition Filmstrip First
Build the single hardest causal transition (e.g., physical light → detector barrier, OR full-range → stretched LUT pivot) and run `filmstrip_audit.py` to inspect all 5 intermediate frames (`0/25/50/75/100%`) plus interrupted `Next → Back` parity and control scientific invariants (e.g., stretching MUST mutate the satellite canvas AND MUST leave stored DN/reflectance unchanged!).

### Gate C · 3-Lens Fresh-Context Critique Rubric (Max 2 Surgical Polish Rounds)
Before showing a deliverable to Juan, score the rendered stills and 5-frame filmstrips ruthlessly across 3 lenses (`0 = fail, 1 = passable, 2 = top-tier`):

| Lens | Pass Bar (`2/2` Required on Hero Beats) | Reject Trigger (`0` or `1` → Redesign!) |
| :--- | :--- | :--- |
| **Lens A · Pedagogical Inference (3B1B / Marton / Mayer)** | One clear inference per beat; invariant visibly pinned beside the varying quantity; prediction precedes formalism where appropriate; **Cover-the-Text Test** passes; physically distinct entities are NEVER falsely morphed into each other. | Crammed multi-concept screen; passive fade-in of pre-computed numbers; fake continuity; unclear what changed vs. stayed fixed. |
| **Lens B · Editorial Art Direction (NYT / Ciechanowski / Juan's L5–L7)** | Open `#FBF7F0` paper with `30–40%` breathing room; zero box-soup; real imagery/data over clip-art; crisp 4-tier stroke hierarchy; direct-on-object labels (`>= 18px`) and direct-on-axis manipulation handles; zero collisions (`>= 8px` optical air). | Lollipop trees/clip-art; bordered boxes wrapping every chart/slider; text crossing rays/borders; cluttered dashboard feel. |
| **Lens C · Motion Choreography (Cue → Change → Settle)** | Eye is cued before motion starts; trajectories follow domain physics (straight rays for light in uniform media, smooth arcs for editorial data relocation); labels remain fixed and legible during camera moves; motion settles cleanly to archival stillness with zero idle jitter. | Simultaneous chaotic motion; opacity crossfades substituting for causal transformation; jittery/overshooting numbers; looping background distractors while speaking. |

**Discipline**: In each polish pass, fix only the **2 worst visual/pedagogical flaws** first, re-render, and re-verify — never hide a layout flaw by adding extra animation!
