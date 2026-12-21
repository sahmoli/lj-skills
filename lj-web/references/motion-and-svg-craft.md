# Web Motion, Responsive SVG & Poster Deltas (`lj-web`)

Inherits all core representation, scientific continuity, motion restraint, CJK hygiene, and anti-slop laws from [shared visual craft and motion](../../_shared/visual-craft-and-motion.md). This file specifies **web-only deltas**.

## 1. Web-Specific Motion & Interaction Budget

- **Fast controls (`0 ms` or `≤ 120 ms` color)**: never delay keyboard shortcuts, search filters, or tab switches with animation.
- **Collapsible drawers / `<details>` (`200–300 ms`)**: use CSS Grid `grid-template-rows: 0fr -> 1fr` (never animate `height` in `px` per frame); never stagger inner rows while the parent drawer opens.
- **Popovers & tooltips (`150–220 ms`)**: enter from `scale(0.96); opacity: 0`, anchored to trigger `transform-origin`.
- **GPU vs. scientific geometry**: animate `transform`, `opacity`, and `stroke-dashoffset` (`pathLength="1"`) for UI chrome; computed scientific SVG geometry (`d`, `points`, `x`, `y`, `width`, `height`) may update directly from verified data/formulas.
- **No endless loops on reading pages**: reveal once or on explicit user replay; rest cleanly on the full self-explanatory summary state (`TL.end`).

## 2. Responsive SVG & Print Poster Rules

- Inline `<svg>` with explicit `viewBox="0 0 W H"` (never fixed pixel widths that overflow `390×844` mobile). Recompose narrow-screen reading order rather than shrinking wide multi-column SVG labels below `12–14 px`.
- Wrap dense wide matrices in `.table-wrap { overflow-x: auto }` and collapse multi-column drawers to `1fr` below `960 px`.
- **`poster` carrier (`@media print`)**: fixed physical dimensions (`mm`), zero runtime motion, `#FAF8F3` print paper ground.
- For dedicated time-driven paper/mechanism films or gated MP4 export, route to `lj-explainer`.
