# Visual explanations

## Decide what a reader should see

Start with the observation or decision, then trace the relationship that changes it. A useful opening can be read at two distances. At a glance, readers see the contrast. Up close, they can inspect the measure, unit, evidence and uncertainty. Hide the prose temporarily. If the dominant marks no longer reveal a relationship, refine the encoding before styling.

For a single concept, start with an intuitive model and expose the case where it breaks. Let the reader vary a consequential parameter, see the change and then derive a name or equation. For a body of work, compress the argument into a common scale or mechanism. A chronology belongs on the main canvas only when order explains the outcome.

## Match the drawing to the mechanism

| Inference | Visual operation | Failure to inspect |
|---|---|---|
| Selection or attrition | Track entrants, passes and exclusions across a filter | Widths imply counts that do not reconcile |
| Feedback | Reuse the same state in a visible return path | A return arrow invents a measured effect |
| Divergence | Align branches at a shared origin and show losses | Nonlinear time or branching weights go unlabelled |
| Hierarchy | Link the same unit across nested scales | A group mean is mistaken for a within-unit effect |
| Threshold or frontier | Plot the observed points with uncertainty and explicit axes | A smooth curve bridges incomparable regimes |
| Rivals | Start at the same observation and split at incompatible predictions | Colour or ordering implies an unsupported winner |
| Flows | Tie direction, area or width to conserved quantities | Overlapping paths conceal a denominator change |

Use direct labels and reserve stronger visual weight for observed evidence. Pair colour with line style, shape or text. Keep axes stable when comparing conditions. Give a counterfactual its own legend. Explicitly separate author inference, reproduced evidence and illustration.

## Couple overview and detail

Tie a zoomed example to its location in the overview. Retain the same ink, identifiers and direction. Use the detail to answer a different question, such as the calculation behind an axis or the uncertainty behind a threshold. A narration and a diagram should each contribute information.

Keep essential qualification in the resting view. A hover state may reveal the exact source, sample, method or time. Offer the same information on focus, touch and in an accessible text alternative. Keep a complete static route through motion. On small screens recompose the sequence in reading order. Scaling a wide SVG to phone width can make every label illegible.

## Keep interactive explanations legible to non-JS readers and AI retrieval

Preserve the uncluttered visual stage above the fold, and carry full machine-readable substance in static markup:

- Put static `<title>` and `<desc>` inside every primary or mechanism `<svg>` (stating axes, compared states, and core takeaway), wrapped in `<figure>` with a takeaway `<figcaption>`.
- Ensure core definitions, comparison tables, equations, boundary conditions, and cited references exist verbatim in static HTML with JavaScript disabled (never leave an empty JS-hydrated shell).
- For published concept notes, pair the HTML page with a clean sibling `index.md` Markdown mirror linked via `<link rel="alternate" type="text/markdown" href="index.md">`, bind `DefinedTerm` structured data to an authoritative external concept URI (`sameAs`, e.g. Wikidata QID), and link a single canonical author entity.
- Structure below-the-fold subsections around real comparative or mechanism questions in a calm scholarly register (avoid marketing FAQ phrasing), opening each subsection with a concise 1–2 sentence self-contained conclusion capsule plus boundary and source year.
- Never synthesize crude stick-figure humans, paper-doll cutouts, or freehand wildlife silhouettes in inline SVG: ground organisms to CC0 taxonomic vectors and human movement/anatomy to consistent full-body keyframes plus authoritative public-domain or CC anatomical references, reserving live SVG for deterministic physics vectors, curves, and quantitative overlays.

## Verify the actual output

Run `python lj-web/scripts/render_audit.py page.html --carrier web --out-dir audit` with a fresh directory. Use `card` or `poster` for other static/scrollable media (`--carrier explainer` remains as a backward-compatible alias; dedicated time-driven paper explainers belong in `lj-explainer`). For a quick local check use `python lj-web/scripts/verify_web_layout.py page.html`. Both use Playwright Chromium or an explicit `CHROME_PATH`. Keep private files offline. Public URL rendering in the full auditor needs a separate `--online` grant and public privacy classification.

Inspect rendered desktop and mobile states, overflow, cropped labels, effective font sizes, image decoding, text collisions, keyboard order, reduced motion and exact sources. Solid, opaque CSS colours can be evaluated directly. SVG fills, photos, gradients, blended layers and unresolved backgrounds need visual inspection. Probe extreme control settings and missing-data states. A clean default frame does not certify an interaction.

For a personal visual note, protect the author's words. Keep draft metadata, links, asset rights and eventual publication decisions under the host's control. Never turn an optional release audit into automatic publication.
