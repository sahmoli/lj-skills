# Shared Visual Craft, Representation & Motion Grammar

Canonical visual reference shared by `lj-web`, `lj-slides`, and `lj-explainer`. Each carrier skill keeps only medium-specific deltas (`lj-figure` retains its `#FFFFFF` print rules independently).

---

## 1. Representation Before Decoration (`D → E → F`)

- **Meaning before symbols.** Show the concrete phenomenon, spatial geometry, or unit cohort first; introduce equations, metrics, or jargon only after the viewer has seen the underlying pattern form.
- **Strip-text test.** Hide headlines, labels, and captions. If the primary comparison, direction, or causal contrast disappears, fix the visual encoding before polishing prose or styling.
- **Layout does the explaining.** Keep front-stage groups concise (`≤ 4` top-level visual groups), place labels directly beside marks rather than in detached legend boxes, and avoid redundant slogan subtitles.
- **Visuals and timeline first.** Co-design the master visual mechanism before drafting narration or explanatory text; make naive misconceptions walk into visible contradictions where helpful.

## 2. Scientific Continuity Law

- **Correspondence ≠ same physical entity.** Keep spatial, sample, or variable identity constant across views, but **never falsely morph physically distinct objects into each other** (e.g., light stops at a detector; a single pixel adds `+1` to its histogram bin rather than morphing into a bar).
- **Honest encodings & scales.** Separate observed measurements (solid marks), model estimates/extrapolations (dashed lines or translucent bands), and counterfactual baselines (distinct stroke/pattern)—never rely on color alone. Use zero baselines unless a log scale is explicitly labeled; clip fractional unit arrays proportionally (`clipPath`) rather than rounding dishonestly; never synthesize undocumented `Math.sin()` curves between cited endpoints.
- **Domain-aligned annotations.** Anchor callouts to their true data coordinates (never park a label in unrelated empty whitespace). Match legend order and orientation to the graphic geometry; never collapse stacked-bar readouts into ambiguous `"44 · 86"` strings.

## 3. Motion Grammar & Restraint

- **Earn every transition.** Motion must encode causality, continuity, or spatial focus. Static small multiples beat gratuitous animation for side-by-side spatial comparison (Tversky 2002; Robertson et al. 2008).
- **Avoid over-staging.** Stage *only* to separate competing changes (e.g., axis rescale before value shift; Heer & Robertson 2007). Cast 1 Lead + 1–2 Supports; keep parent containers still while inner marks update.
- **3-Phase beat grammar (`Cue → Change → Settle`).** Dim context (`0–16%`), execute the single causal transformation (`14–82%`), land concise readouts (`80–100%`), then hold completely still (zero infinite idle loops).
- **Engineering timing & curve defaults** *(starting values, not universal optima)*:
  - UI press / micro-feedback: `120–180 ms`, `cubic-bezier(0.23, 1, 0.32, 1)`.
  - Editorial relocation / conceptual reveal: `450–800 ms`, `cubic-bezier(0.22, 0.7, 0.2, 1)`.
  - Physical kinetics (light rays, constant flux, scrubbed physical `t`): strictly `linear` or true physical equation—never cartoonish bounce.
  - Forbidden: `transition: all`, `ease-in` UI entrances, `scale(0)` pop-ins.

## 4. Camera, Direct Manipulation & Control Consequence

- **Bounded mechanism clusters & Two-Still Test.** Use motivated logarithmic zoom (`k = exp(lerp(ln k0, ln k1, e))`, pinning labels in screen space) *only* inside literal spatial containment. Across distinct conceptual domains, prefer a clean `0–250 ms` cut with a shared landmark. Every transition must remain intelligible as two static stills.
- **Direct-on-object manipulation.** Prefer dragging handles directly on the mathematical or spatial object (axis threshold, vector tip, swipe curtain) with keyboard and Reset fallbacks, rather than defaulting to detached grey slider trays (Bret Victor; Bartosz Ciechanowski).
- **Control consequence law.** Every exposed interactive control must visibly change the plotted geometry/readout across distinct settings (`min / mid / max`) with zero `NaN`/`Infinity` boundary failures.

## 5. Surface, Typography, CJK Hygiene & Anti-Slop

- **Screen ground & contrast.** Default to quiet warm paper (`#FBF9F6` screen; `#FAF8F3` print poster; `#FFFFFF` reserved for `lj-figure` print). Avoid `#FFFFFF` floating cards over bone paper, glassmorphism blur pills (`backdrop-filter: blur`), radial white label halos (`pill()`), oval character spotlights (`subjectPool()`), and `text-shadow`/`stroke` contrast hacks—fix the background or darken ink along its hue family (`legible`).
- **Typography & CJK hygiene.** Use `tabular-nums` on figures and timecodes; set `font-synthesis: none`. Never apply synthetic bold (`> 400`) to single-weight CJK fonts (e.g., WenKai), never embed incomplete CJK unicode slices, and **never let CJK text fall into bare `monospace`** (always place an explicit CJK sans/serif fallback before `monospace` to prevent Windows `NSimSun`).
- **Accessibility & deterministic verification.** Honor `prefers-reduced-motion: reduce` (snap to an equally informative settled state without continuous motion), support full keyboard navigation, and verify actual rendered states offline via `_lj/browser.py` (`AUDIT_JS`, 10-slice SVG pixel contrast, and control probes).
