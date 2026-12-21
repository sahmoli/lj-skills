# Paper-to-Model Representation Rules (`lj-explainer`)

Inherits core representation engineering, Scientific Continuity Law, motion grammar, direct manipulation, and anti-slop rules from [shared visual craft and motion](../../_shared/visual-craft-and-motion.md). This file defines **paper- and mechanism-explainer deltas only**.

## 1. Translating a Paper Into a Persistent Mechanism Stage

- **Results-first allocation**: devote ≥ 70% of beats to core findings, mechanisms, and boundary conditions. Compress standard methods to one visual beat; skip boilerplate equipment or site inventories.
- **Persistent master stage (`G-MORPH`)**: declare non-decorative domain `entities[]` in `manifest.json` and transform them across adjacent beats (reject parallel independent shot builders or bento-card swaps).
- **Explanation density**: every beat must state `learning_purpose` and `visual_mechanism` in `manifest.json`; cut decorative B-roll beats that change no mental model.
- **Side-by-side design choices (`film` Gate A)**: when comparing 2–3 conceptually distinct visual approaches, present one self-contained side-by-side HTML comparison rather than separate files.

## 2. Archetypes (Choose One Primary Spine)

| Claim Type | Recommended Master Stage | Built-In `ExStage` Primitive(s) |
|---|---|---|
| Spatial / dispersal / dual-space (`G ↔ E`) | Border-free map or coupled projection | `domainAxisStage`, `logCamera`, `dataSeries` |
| Population / attrition / bias | Unit array regrouping with proportional `clipPath` | `dotCohort` |
| Resource, energy, or information flux | Value-proportional pipes/particles | `conservedFlow` |
| Trade-off, threshold, equilibrium | Axis-locked empirical curve + uncertainty band | `dataSeries`, `domainAxisStage` |
| Multi-species / multi-scale comparison | Strictly monotonic power-law scale (`A · hb^0.6`) | `bodyLengthScale` |

## 3. Paper Attribution & Scientific Integrity Deltas

1. **Claim → source → visual binding**: map every beat assertion in `manifest.claims[]` to exact source locations/figures and painted `data-entity` IDs.
2. **Keep null results and caveats visible**: show insignificant panels beside significant panels; never cut caveats to hit a runtime target.
3. **No causal inflation**: mark correlational sliders/arrows explicitly as associational or hypothetical.
4. **Border-free geography & neutral tone**: draw coastlines, relief, rivers, and study polygons only—never national or disputed boundaries. Keep sensitive cultural, religious, or conservation-trade terminology neutral and tied to published aggregate statistics.
5. **Author credit & asset rights**: preserve verbatim paper title (`_italic_` binomials), full author order (no `et al.` in author lists), publisher-verified corresponding-author markers, `"redrawn from Fig. X"` footers, and explicit `third_party_assets[]` license/attribution entries. In `full` installs, check `../lj-figure/assets/silhouettes/registry.yaml` for verified CC0 organism vectors before drawing ad-hoc silhouettes.
