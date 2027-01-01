---
name: lj-figure
description: "Design and preflight static journal figures. 期刊统计图、机制图与印刷验收。"
---

# What comparison must survive at print size?

Write the intended inference alongside the caption. Choose an encoding that exposes the comparison, the independent unit and the uncertainty. Show distributions or paired observations when a summary would hide structure. For a mechanism diagram separate measurements, assumptions and proposed arrows. Check that a rival reading cannot be mistaken for the conclusion.

Preserve data provenance and keyed result bindings. Keep exploratory panels visibly exploratory. Lock units, transformation, axes, denominators and the meaning of intervals. Make hierarchy and missingness visible without relying on colour alone. Use a white page, physical units and editable vector labels.

Build PDF or SVG and a high-resolution PNG at final size. [Inspect geometry](scripts/audit_layout.py), [colour and accessibility](scripts/audit_palette.py) and [the actual export](scripts/preflight_figure.py). The default preflight screens chart ink in supported SVG and vector PDF exports.
Use the [chart geometry guide](../_shared/chart-geometry.md) for fixes and raster
rechecks. Compare the rendered pixels with the caption and source. A plan or unchecked render cannot pass as verified.

Use [encoding guidance](references/viz-engine.md), [conceptual diagrams](references/conceptual-figures.md) or [build and QC](references/build-and-qc.md) for the relevant branch. Return source, outputs, evidence of the checks performed and unresolved risks.

Keep the white print profile and verify every target export after edits. Apply the [mixed-script checks](../_shared/typography-contract.md) when relevant.
