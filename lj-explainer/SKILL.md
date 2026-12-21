---
name: lj-explainer
description: "Build a scrubbable HTML/SVG paper or mechanism explainer with study/film modes and gated MP4 export. 论文机制推演、时间拖动、参数联动与成片。"
---

# What can the viewer predict by changing time or one variable?

Use `lj-explainer` when continuous time `u ∈ [0, B]` or coupled parameters `θ` drive the explanation (`View = f(u, θ)`). Route static white-page journal figures to `lj-figure`, scrollable pages/cards/directories/posters to `lj-web`, and live teacher-paced `1280×720` decks or `.pptx` to `lj-slides`.

Trace every claim and number to its source before writing scene code. Name the changing quantity, the invariant, and a boundary or counterfactual case. Apply the [shared visual craft and motion grammar](../_shared/visual-craft-and-motion.md) and [explainer representation rules](references/representation-engineering.md).

Choose the mode before building and read [modes, gates, and vetoes](references/modes-and-gates.md). Truth and anti-slop vetoes apply in **both** modes: no generic bar-chart hero over a process, no bento-card fade swaps (`G-MORPH`), no invented or unit-mismatched numbers (`G-NUM`), no blur pills/`text-shadow`/bare-monospace CJK, and no dead sliders.

- **`study`** (default): self-contained offline HTML/SVG built via [runtime and primitives](references/runtime-and-primitives.md). Verify seeking, parameter consequences, reset, keyboard tabs, and `prefers-reduced-motion`. Unverified numbers stay visibly flagged; MP4 export is blocked unless `--watermark-draft` burns an external draft mark.
- **`film`** (opt-in): requires verified full text and extracted figures on disk, D0–D7 design record (`≥ 12/16`, zero `0`s), approved pilot, passing static + capture-mode browser QA, and a detached `approval.json` bound to the exact final HTML `artifact_sha256` before [exporting MP4](references/adapters.md).

Build with [build_explainer.py](scripts/build_explainer.py) (optionally baking per-beat neural MP3 narration first via [bake_audio.py](scripts/bake_audio.py)), then run [verify_static.py](scripts/verify_static.py) and [verify_render.py](scripts/verify_render.py). Optional overlays follow [brand-overlay-spec.md](references/brand-overlay-spec.md). Return mode, output path, `artifact_sha256` and `source_sha256`, checks executed vs. skipped, and unresolved risks.
