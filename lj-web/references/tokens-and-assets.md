# Canonical CSS Tokens & Local Windows Asset Registry (`v6.1` W3 Bone)

Always reuse these verified CSS tokens and local Windows files instead of inventing hex codes or guessing `/workspace/...` cloud paths.

---

## 1. `juanli.me` v6.1 Main Site, `/notes/` ("一图读懂") & Subsites (`#FBF9F6` W3 Bone)

Source of truth: `<local-site-or-assets-dir>` & `DESIGN.md` (`v6.1`, updated by Juan 2026-11-25).
**Critical White-Point Rule**: All screen surfaces — main site, `/notes/` reading & book syntheses ("一图读懂"), `/resources/`, `AI4Science`, `AI4Education`, standalone HTML previews, and embedded explainer canvases/covers — use **W3 Bone `#FBF9F6`** so SVG figures and page backgrounds share **one seamless white point** (zero `#FFFFFF` cards; physical print posters retain `#FAF8F3` for matte paper stock).

```css
:root {
  /* Screen-calibrated W3 Bone paper (v6.1, 2026-11-25) — NEVER pure #FFFFFF cards */
  --paper:       #FBF9F6;   /* unified page & SVG canvas ground */
  --tag:         #F1EEE9;   /* flat tile, chip, subtle secondary surface */
  --surface-1:   #F1EEE9;   /* interactive control tray / table header surface */
  --plate:       #F3EFE8;   /* warm editorial callout / summary strip tray */
  --base:        #EAE6DF;   /* deeper plinth surface; use --ink2 (>= AA) on top */
  --ink:         #2E2926;   /* primary neutral-umber heading & body ink */
  --ink2:        #5C524B;   /* secondary body / supporting prose */
  --ink3:        #6E655E;   /* captions, timestamps, axis indices (>= 12px floor) */
  --rule:        #E2DDD6;   /* 1px structural hairlines */
  --rule-strong: #CCC5BB;

  /* Tier A: Iron rust — STRICTLY "Act-On Only" on personal/narrative pages */
  --acc:         #94501F;
  --rust:        #94501F;
  --acc-soft:    #F5EAE1;
  --acc-bd:      #DFB79A;
  --teal:        #2F6F6A;   /* sparse contrast / counterexample semantic accent */

  /* Typography — normal weight 400 only; zero synthetic bold on CJK! */
  /* CRITICAL (ROOT v2.4.1 C4): ALWAYS include 'WK', 'Noto Sans SC' before monospace */
  --serif: 'NR', 'Newsreader', 'WK', 'LXGW WenKai', Georgia, 'Songti SC', serif;
  --mono:  'JL Plex Mono', 'IBM Plex Mono', 'WK', 'Noto Sans SC', monospace;
  --max:   1232px;          /* wider stages (e.g. 1384–1440px) permitted when panoramic synthesis requires horizontal breathing room */
  --sp-1: 4px; --sp-2: 8px; --sp-3: 12px; --sp-4: 16px;
  --sp-5: 24px; --sp-6: 32px; --sp-8: 48px; --sp-10: 64px;
  --ease-out: cubic-bezier(0.23, 1, 0.32, 1);
}

html {
  background: var(--paper);
  color: var(--ink);
  font-family: var(--serif);
  font-weight: 400;
  font-synthesis: none;
  -webkit-font-smoothing: antialiased;
}

h1, h2, h3, th, b, strong, cite, summary, text {
  font-weight: 400;
  font-synthesis: none;
}

/* Crisp SVG text halo matching W3 Bone ground so lines never muddy characters */
.halo {
  paint-order: stroke;
  stroke: var(--paper);
  stroke-width: 3.8px;
  stroke-linejoin: round;
  stroke-linecap: round;
}
```

- **4 Permitted Non-Interactive Uses of `--acc` (`#94501F`) on Personal Narrative Pages (`Tier A`)**:
  1. Research `.rcol` / `.rbase` `2px` top structural rules;
  2. About `.now` current-position dot;
  3. Snow-leopard paw (`#B97A55` i-dot on Home `.name` & footer `.fpaw`);
  4. Focal mechanism / primary lineage stream in analytical diagrams.
- **Grid Alignment (`LAYOUT_SPEC.md`)**: `.wrap` uses `max-width: 1232px` with padding `104px` (`≥1101px`), `48px` (`761–1100px`), `20px` (`≤760px`); 12 columns (`32px` gutter) desktop, 4 columns (`16px` gutter) mobile (`≤760px`). Full-bleed panoramic "一图读懂" syntheses may widen the stage container up to `1440px` (`28px` desktop horizontal padding) when required by horizontal visual density.
- **Tier B — Subsites, Decision Portals & Panoramic Flow Diagrams (`AI4Science`, `AI4Education`, `/resources/`, "一图读懂")**:
  - Same `#FBF9F6` W3 Bone ground + `--surface-1: #F1EEE9` / `--plate: #F3EFE8` trays + `NR`+`WK` weight-400 voice + `JL Plex Mono` (`tabular-nums`):
  ```css
  :root {
    --paper: #FBF9F6; --surface-1: #F1EEE9; --plate: #F3EFE8; --rule: #E2DDD6; --rule-strong: #CCC5BB;
    --ink: #2E2926; --ink2: #5C524B; --ink3: #6E655E;
    /* Restrained archival semantic accents */
    --rust:   #94501F; --rust-soft: #F5EAE1;                    /* Confirmed focal lineage / primary links */
    --urgent: #B83A1B;                                          /* Urgent <=30d cutoff alert bar & double-ring */
    --teal:   #2F6F6A; --teal-soft: #E6F0EE;                    /* Orthogonal counterpart / rival hypothesis B */
    --moss:  #275D46; --moss-bg:  #E8F1EC; --moss-bd:  #BDD6C8; /* ● Direct Fit / Eligible / Active Window */
    --ochre: #8A5614; --ochre-bg: #F6EFE2; --ochre-bd: #E2CEA8; /* ◐ Conditional / Divergent Agrarian Branch */
    --brick: #8A3B32; --brick-bg: #F5EAE8; --brick-bd: #DEC2BE; /* ✕ Hard Exclusion / Barrier / Extinction */
    --slate: #355C6E; --slate-bg: #EBF0F3;                      /* Quantitative bars / downstream milestones */
  }
  ```
- **Unified 15-Month Table-Timeline & Whole-Site Resource Directories (`/resources/{funding,conferences,journals}/`)**:
  - **Source of truth**: `<local-site-or-assets-dir>` & `ledger.js`
  - **Cross-Page 3-Symbol Timeline Grammar (`1 Symbol = 1 Meaning`, Zero Redundant Encoding)**:
    1. `▬` **Open Window Bar**: `--rust: #94501F` (`opacity: 0.86`, `height: 8.5px`, `border-radius: 4.5px`) — left edge = open, **right edge = regular cutoff (no circle pin)**.
    2. `◉` **Urgent `≤ 30d` Cutoff Alert**: `#B83A1B` bar + `11.5px` double-ring pin + soft 30-day vertical warning band (`rgba(184,58,27,0.065)`).
    3. `◉` **Downstream Event Pin** (e.g., `正式开会月`): `--slate: #355C6E` `11px` ringed pin connected from abstract end via `1.5px` `#B8AB9B` hairline `──`.
  - **Two-Tier Sticky Table Rule**: `.cmd-bar.is-sticky { position: sticky; top: 0; }` + `.ed-table thead th { position: sticky; top: 50px; height: 44px; }`; keep `.ed-table-wrap { overflow-x: visible }` above `1024px`.

---

## 2. `editorial concept notes` Visual Cards & Concept Pages

Source of truth: `<local-site-or-assets-dir>` (`v2.1`) & `DESIGN.md` (`v6.1`).
- **White-Point Note**: Legacy standalone `editorial concept notes` v1.3.1 pages used `#FBF7F0` (`--card: #F2EADD`); all newly built `/notes/` pages, "一图读懂" syntheses, and `juanli.me` v6.1 routes unify onto **`--paper: #FBF9F6`** (`--plate: #F3EFE8` / `--surface-1: #F1EEE9`).
- **Card SVG**: `viewBox="0 0 360 244"`, internal SVG labels `≥16.5px` (`28px` counters) so mobile `390px` render keeps `≥14px` visual height. Expose `window.__seek` + alias `window.__exviz = { TL, players, set(t) }`.

---

## 3. Domain Semantic Palettes (Keep Constant Within Domain)

- **Surrogate Species (`Course A` & Surrogate Papers)**:
  - Flagship: `#EDAF5C` (fill `#F5DA92`, dark label `#8A5A12` / poster `#956321`)
  - Umbrella: `#EE8A84` (fill `#F6B3AB`, dark label `#A8443B` / poster `#B14F49`)
  - Keystone: `#7EA4E6` in Explainers/Course A (`#2F5C9E` ink; poster `#496DAC`; editorial concept notes retains `#94501F` per domain exception)
- **Remote Sensing Land Cover (`Course B` Dynamic World Official)**:
  - Water `#419BDF` · Trees `#397D49` · Built `#C4281B` · Bare `#A59B8F`

---

## 4. Verified Local Windows Asset Paths & Complete 17-Slice WenKai Check

| Asset Category | Exact Windows Path | Notes |
| :--- | :--- | :--- |
| **Parametric Panoramic SVG & v6.1 Bundler Kit (`jl_panoramic_kit.py`)** | `<local-site-or-assets-dir>` | Import in `build_<slug>.py` for 1-call 22-face WOFF2 base64 bundling (`inline_v6_fonts_css`), `assert_wk_coverage`, `v6.1` `#FBF9F6` tokens (`base_v6_tokens_css`), localized footer (`editorial_footer_html`), and pure-math SVG primitives (`lin_scale`, `piecewise_scale`, `sm`, `smooth_curve_d`, `ribbon_d`, `broken_hline`, `svg_halo_text`). |
| **Complete 17-Slice `WK` + `NR` + `JL Plex Mono` Relative CSS** | `<local-site-or-assets-dir>` + `<local-site-or-assets-dir>` | Canonical 22-face bundle (`6,993` `WK` codepoints). Link relatively in production; inline all 22 WOFF2s via `jl_panoramic_kit.inline_v6_fonts_css()` in standalone preview/comparison HTMLs (**never** inline `core` slice alone!). |
| **Main-Site WOFF2 Fonts (`NR`, `WK` unicode slices, `DISP` script)** | `<local-site-or-assets-dir>` (`fonts.css` + `.woff2`) | Self-hosted SIL OFL 1.1; use for `juanli.me` builds. |
| **Courseware/Talk Standalone Base64 Font CSS (`JL Newsreader`, `JL Plex Sans`, `JL Plex Mono`)** | `<local-site-or-assets-dir>` (`631 KB`) | Exact 5-face `@font-face` bundle for English technical/slide HTML. |
| **Natural-History Anatomical Species SVGs (`sp.js`)** | `<local-site-or-assets-dir>` | Sea star, sea otter, whitecap limpet, kelp, beaver, snow leopard, etc. |
| **29 QTP Species Vectors + True Body Proportions (`sizes.js` / `SIL`)** | `<local-site-or-assets-dir> video\umbrella-keystone-flagship-v3.2.5c-20261031.html` (`lines 649–950`) | Contains `SILSIZE`, `SIL_TIER_PX`, `SERIES_SIL`, `SIL` (tail excluded). |
| **Audited PhyloPic CC0 Snow Leopard SVG** | `../lj-figure\assets\silhouettes\panthera-uncia__phylopic-cb44ff49.svg` | Clean single-file vector silhouette + `registry.yaml`. |
| **Borderless Natural Earth Equal-Earth World Path (`1600×678`)** | Extract `<path id="landp">` from `<local-site-or-assets-dir>` | Optional reusable地理 asset (`239` closed land/island polygons, `0` national borders per `ROOT C4`) *only* when a topic genuinely involves physical geography. |
| **Playwright Python Venv (Working Chromium on Windows)** | `<local-site-or-assets-dir>` | Use to run `verify_deliverable.py`, `render_audit.py`, and custom SVG BBox probes. |

- **Mandatory WenKai Glyph Coverage Check (Run in Builder Script Before Emitting Standalone HTML)**:
  Parse all `unicode-range` intervals across `font-family:'WK'` `@font-face` rules into a `set` of codepoints `wk`, strip `<style>`/`<script>`/HTML tags from output, and assert `[(c, hex(ord(c))) for c in text if 0x4E00 <= ord(c) <= 0x9FFF and ord(c) not in wk] == []` so zero rare CJK characters fall back to Microsoft YaHei / SimSun.
