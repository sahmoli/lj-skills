# Brand & Series Overlay Contract (Optional)

`lj-explainer` ships **brand-neutral and open-source safe** by default. Personal palettes, fonts, logos, series watermarks, and stricter editorial policies live outside the public repo in an optional overlay directory passed via `--brand-dir` or environment variable (`$LJ_STUDIO_BRAND_DIR` / `$LJ_BRAND_DIR`).

## Directory Structure

```text
<brand-dir>/explainer/
├── tokens.css       # Optional CSS custom property overrides (--ex-bg, --ex-ink, --ex-accent, etc.) + @font-face (base64 WOFF2)
├── series.json      # Optional series metadata: name, palette whitelist, shared hero bounds, end-card template, badge HTML
└── policy.json      # Optional stricter checks (cannot disable core honesty or lock gates)
```

## Resolution Order

1. Explicit CLI `--brand-dir <path>`
2. `$LJ_STUDIO_BRAND_DIR/explainer`
3. `$LJ_BRAND_DIR/explainer`
4. Neutral public default built into `templates/explainer-shell.html`

## Hard Boundary: What Overlays May vs. May Not Override

**Allowed**:
- Surface palette (e.g., warm paper), semantic color tokens, colorblind-safe multi-series `DATA_COL`.
- Embedded base64 WOFF2 font stacks (`font-synthesis: none`).
- Series badge corner geometry, fixed hero box bounds, author-list formatting, end-card sibling thumbnails.
- **Stricter** QA policies (e.g., forbidding `#FFFFFF` card backgrounds, tighter font floor, custom terminology denylist).

**Forbidden (ignored and warned by `build_explainer.py` / `verify_static.py`)**:
- Disabling `G-NUM` source-number grounding or `UNVERIFIED` flags.
- Lowering font-size floors below `14px@1024` / `22px@1600` or contrast below WCAG `4.5:1` / `3.0:1`.
- Disabling `G-SLOP-STATIC`, `G-MORPH`, or `human_signoff.sha256` release locks.
- Injecting remote CDN URLs into offline deliverables.

## Series Consistency Rule

When `series.json` lists sibling explainers, `build_explainer.py` computes deterministic content hashes for each film and warns if a cover changed without regenerating its end-card thumbnail, or if a film references a color token outside the series whitelist.
