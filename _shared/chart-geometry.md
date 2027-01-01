# Chart geometry in rendered QA

Run the normal web layout audit or figure preflight whenever a visual
deliverable contains a chart. Studio runs the same checks through carrier QA.
Use the final SVG, each target HTML viewport and print layout, and the actual
vector PDF. Check raster exports at delivery resolution against the verified
vector rendition and retain a before/after crop when repairing a defect.

| Finding | Repair and verify |
| --- | --- |
| `stroke-through-label` | Move the label away from the stroke, break a decorative guide, or provide an opaque halo or backing. Check the full label at screen and print sizes. |
| `point-occluded-by-fill` | Move the annotation or its backing to a clear region. Check the complete mark layer after the change. |
| `point-center-outside`, `point-ink-crosses-frame`, `point-clipped` | Adjust the plot limits and transform ticks and marks together. Check the complete radius and stroke against the inner frame edge and clip region. |
| `tick-clearance` | Increase the label offset or reserve a wider gutter. Verify that the tick numbers still correspond to their intended positions. |

Preserve the source observations, coordinate mapping, counts and statistical
values. Rerender all affected widths and formats and rerun their normal entry
points. In receipts, screen counts describe detected, painted geometry and do
not establish data completeness. Compare point counts with the source.

## What the screen measures

- Chromium reports the current SVG DOM, computed styles and affine transforms.
  The screen infers scatter panels from stroked rectangular frames and nearby
  same-size circular marks, including circular vector paths in a PDF. It uses
  the frame's own axes for mark containment and measures clearance to numeric
  ticks next to the frame. Dot-on-dot overlap and fit lines through points are
  legitimate. Compact later fills are sampled for occlusion of painted dots.
- Numeric data labels and text containing percentages are tested against solid
  and dashed open strokes. The browser uses text ink extents. Inspect borderline
  SVG results for letter spacing, counters or rotated text. Vector PDF uses
  positioned glyph outlines recovered from the export when available. It does
  not substitute a browser font to decide a strike-through.
- The SVG screen handles basic user-space clips on vector shapes. Complex
  clip containers, object-relative clips, masks, filters, blending and some
  reference layers leave coverage gaps. PDF geometry is a projection of the
  display list. Text converted to unlabelled paths, images including SVG loaded
  through an image tag, canvas, and flattened PNG/JPEG/TIFF are not semantically
  recoverable. Inspect those regions, cross-SVG or HTML overlays, and the
  delivered pixels independently.
  Screenshot, DPI, font and other layout checks have their own results.
- `screened` means recognized geometry ran without a blocking finding.
  `not-detected` means no supported chart was recognized. `partial` and
  `unverified` identify incomplete evidence, even when an artifact passes other
  technical checks. If a known chart must have automated evidence, include
  `chart-geometry` in the Studio manifest's `required_checks`. The check always
  runs on supported inputs. Declaring it also prevents a raster-only or
  undetected chart from satisfying the geometry requirement.

For ambiguous authored SVG, `data-lj-plot` on the plot rectangle can identify a
sparse panel, `data-lj-point` identifies a round mark, and
`data-lj-data-label` identifies a nonnumeric label. Use
`data-lj-allow-edge` on an intentionally edge-clipped observation or
`data-lj-allow-overlap` on a deliberately overlapping backing or label only
after inspecting the result. Describe the reason in the repair evidence.
PDF exporters may omit these attributes, so check the export independently.
