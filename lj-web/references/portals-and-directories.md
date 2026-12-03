# Portal, Directory & Unified Table-Timeline Grammar (`lj-web` Tier B)

Load this reference when building or auditing decision portals, open resource directories (`juanli.me/resources/*`, `AI4Science`, `AI4Education`, `ecodata-atlas`), rankings, or data workbenches.

## 1. Scale-Routed Visual Geometry Over Prose (`≥ 6` Rows)
- **Zero-Gain Chart Gate & Caption Ban**: Never place a 2D scatter plot above a sortable table if its X and Y axes merely duplicate two numeric columns already in the table (`IF × APC`, `Award × Month`). Omit instructional subtitle prose ("点圆点看详情…"); use compact 2–3 item swatch legends.
- **Time Horizons by Scale**:
  - **`n ≤ 11` items**: compact top timeline strip (`≤ 240px` tall so the main table starts inside the `900px` desktop first screen; piecewise 90-day sprint magnification allowed).
  - **`n ≥ 12` items with windows/deadlines**: build a **Unified Table-Timeline (`表图合一`)** — place the 15-month ruler as the rightmost column of the table itself, pair with two-tier sticky chrome (`.cmd-bar` at `top: 0` + uniform `44px` `thead th` at `top: 50px`, `.ed-table-wrap { overflow-x: visible }` above `1024px`), and sort by upcoming cutoff into a diagonal waterfall.
- **Inline Magnitude & Matrix Strips**: Draw real log/linear horizontal bars, 5-year sparklines, and bright/receded eligibility cells (`PI · 博后 · 博士 · 硕士 · 本科`, `● 可直申`) inline inside rows rather than repetitive prose.
- **Personal Scholarly CV Boundary (`ROOT C0`)**: Add volume meters and density strips to multi-source portals (`n ≥ 50`), **never** as per-year count histograms on an individual scholar's CV, publication list, or talk archive.

## 2. Controls, 3-State Live Triage & Single-Page GEO Authority
- **Flush Header Controls**: Keep top sticky bar to `1` search input + `1–2` primary scope menus + inline legend + live count; embed secondary categorical filters/sorts inside uniform `44px` `<th>` buttons (zero text-decoration underline).
- **3-State Live Triage**: Pair eligibility filters with `● 可直申` / `◐ 需依托或合作` / `✕ 受限置底说明` rather than silent row deletion.
- **1 Directory = 1 Authoritative Page (`SEO_GEO.md` §2.7)**: Serve one complete SSR HTML `<table id>` (`<tr id="{slug}">`) + `Schema.org ItemList` JSON-LD + URL `#slug` drawer deep-linking + `llms.txt` entry; never generate thin per-item subpages.

## 3. Tier B Archival Semantic Palette & Cross-Page Timeline Grammar
- **Direct Eligible / Zero-Fee**: `--moss: #275D46` on `#E8F1EC` (`#BDD6C8` border)
- **Conditional / Institutional Gate / Annual**: `--ochre: #8A5614` on `#F6EFE2` (`#E2CEA8` border)
- **Hard Exclusion / Paused**: `--brick: #8A3B32` on `#F5EAE8` (`#DEC2BE` border)
- **Quantitative Bars & Downstream Nodes**: `--slate: #355C6E` (or `--teal: #2F6F6A`)
- **Cross-Page Timeline Grammar (`1 Symbol = 1 Meaning`)**:
  - `▬` Solid warm-brown bar (`#94501F`, `opacity: 0.86`) = regular open window (right edge = regular cutoff; never add circle pins on regular cutoffs).
  - `◉` Glowing vermilion double-ring (`#B83A1B`) + red bar + soft 30-day band = site-wide `Due ≤ 30d` alert.
  - `◉` Slate-blue ringed pin (`#355C6E`) = distinct downstream milestone connected via hairline `──`.
- **Pre-Launch Fact-Check (`an independent frontier reasoning model`)**: Before launching date/policy/price-sensitive directories, verify primary official URLs via `codex exec --ignore-user-config --ephemeral --sandbox read-only -m an independent frontier reasoning model -c 'model_reasoning_effort="medium"' --enable web_search` (pipe compact JSON via stdin on Windows).
