# Portable visual defaults

Use a quiet background, dark type and a small set of stable semantic inks. These CSS properties are starting values. The host may supply project tokens and locally licensed assets. No brand directory or font download is required.

```css
:root {
  --paper: #fbf9f6;
  --surface: #f1eee9;
  --ink: #2e2926;
  --secondary: #5c524b;
  --rule: #d8d0c7;
  --accent: #94501f;
  --comparison: #2f6f6a;
  --positive: #275d46;
  --conditional: #8a5614;
  --negative: #8a3b32;
  --body: system-ui, "Noto Sans SC", sans-serif;
  --serif: Georgia, "Noto Serif SC", serif;
  --mono: ui-monospace, "Noto Sans SC", monospace;
}
body { margin: 0; background: var(--paper); color: var(--ink); font-family: var(--body); }
td, output, .axis { font-variant-numeric: tabular-nums; }
:focus-visible { outline: 3px solid var(--comparison); outline-offset: 3px; }
```

Match type weight to available local glyphs. Test long labels, Greek symbols, superscripts, CJK, punctuation and negative signs after the real fonts load. A fallback may change alignment and line breaks. Embed only licensed resources when the result must work offline.

Assign evidence status with words or shape as well as hue. Reserve an accent for the main interaction or key comparison. Keep the same category visible in the same role across views. White is appropriate when it helps print fidelity or a supplied visual system.

For measured data, keep the original file, license, source locator, units and transformations. For schematic geometry, preserve editable paths and separate measured from illustrative marks. A conceptual illustration can orient readers but cannot substitute for observed data. A host may use `LJ_STUDIO_BRAND_DIR` to resolve its own optional overlay before rendering. Treat the overlay as local design input. Do not copy it into the public package.
