# Visual craft for teaching

## Choose the medium for each layer

Preserve measured imagery, scale, attribution and any adjustments. A crop should keep the observation that supports the claim. Use parameterized vector geometry for axes, curves, rays, arrows, transformations and uncertainty. Reserve illustration for orientation or a conceptual model and identify it accordingly. An invented texture cannot serve as a measurement.

Draw the recurring object once and reuse its geometry as the explanation changes. Keep colour, location and direction stable for persistent quantities. Use line weight to distinguish reference guides, measured traces and the active transformation. Integrate controls beside their effects. When a concept requires an overview and a detail, anchor the enlargement to a precise part of the overview.

## Check the still and the transition

Choose the most crowded state and read it at presentation distance. Make sure the learner sees the intended relationship before the explanatory paragraph. Reduce competing emphasis, separate coincident labels, align numerical readouts, inspect silhouettes and restore missing context. A still that hides a unit or denominator will become harder to read in motion.

Test the most difficult transition in both directions. Inspect the entering, middle and settled states. Keep comparison geometry on a common scale. Preserve a stable endpoint that the presenter can hold. For reduced motion, jump to an equally informative still. Ask the learner to predict a consequence where the displayed evidence makes that possible.

## Browser evidence

For offline keyboard scenes use `python lj-slides/scripts/verify_scene.py scene.html frames`. This follows ArrowRight until the visual state settles or wraps, then checks ArrowLeft against the original screenshot. A walk that hits the safety limit is incomplete. Increase `--max-steps` for a longer deck. Notes, prediction controls and potential answer reveals are instructional observations. The teacher decides which suit the lesson.

For a deck exposing `JL.slides`, `JL.counts`, `JL.go` and `JL.seekStep`, use `python lj-slides/scripts/filmstrip_audit.py lesson.html --out-dir audit --filmstrip s2:1`. Supply an actual slide ID and step. Inspect the 0%, 25%, 50%, 75% and 100% frames. Test interrupted navigation and the consequences of sliders. Use a fresh output directory after changes.

The local audits require Playwright and Chromium. Choose a local executable with `CHROME_PATH` if necessary. Inspect clipping, overlap, effective text size, contrast and unseen states manually as well. A clean frame alone cannot establish that a student learned the idea. For native PowerPoint use [deck acceptance](deck-acceptance.md).
