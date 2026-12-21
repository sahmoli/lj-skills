# WF05 · From evidence to teaching, web visual note, or animated explainer

Choose the decision the learner should be able to make and who controls progression:

- **`slides`** (`lj-slides`): live teacher-paced `1280×720` HTML deck or editable `.pptx` (teacher is the voice; discrete steps).
- **`web`** (`lj-web`): reader-scrolled visual note, concept card, directory, or fixed-`mm` print poster.
- **`explainer`** (`lj-explainer`): time- or parameter-driven scrubbable HTML/SVG mechanism model (`study` mode default; opt-in `film` mode with detached approval lock for H.264 MP4 export).

For a public essay or recording, use optional `lj-capture` when source capture is needed. Read the original passage, reconstruct the mechanism, and find a boundary case. Show observations before the abstraction, invite a prediction, vary one quantity while holding the invariant visible, and preserve an accessible route back to the evidence. Keep generated interpretations visibly separate from personal testimony.

Agree authorship and medium before rendering. Use `python _lj/lj.py plan WF05 --medium slides`, `--medium web`, or `--medium explainer` (default remains `slides` for backward compatibility) and supply the same medium in state. The host must have the selected optional renderer. Inspect actual output, keyboard behavior, legibility, contrast, clipping, and source links. A missing render leaves this branch blocked.

See the [recipe](../_lj/recipes.json) and [host protocol](../_lj/README.md). The deliverable is local. Publishing is a separate human decision.
