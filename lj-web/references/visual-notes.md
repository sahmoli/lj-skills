# Visual Notes (`/notes/` 图解笔记、“一图读懂”卷宗长卷 & `editorial concept notes`) — Craft & Publishing Contract (`v3.10`)

> **Scope**: Public visual-first Zettelkasten pages, single-concept explainers, and one-screen panoramic syntheses (from `lj-synthesis` research dossiers `"一题一议卷宗"`, monographs, multi-paper corpora, interview archives, or landmark papers across any discipline) on `juanli.me/notes/` and `editorial concept notes`. Inherits `the warm-paper visual constitution` (`v2.4.1`), `DESIGN.md` (`v6.1`, W3 Bone `--paper: #FBF9F6`), [tokens-and-assets.md](tokens-and-assets.md), [motion-and-svg-craft.md](motion-and-svg-craft.md), and `your site SEO/GEO checklist`.
> **Core Creative Law**: **Form follows the corpus's governing causal operator — never a transplanted column shell or chapter checklist.** Lock tightly onto brand white-point, typography, mathematical scale honesty, and primary-source rigor; invent the sharpest bespoke spatial organism for each subject.

---

## 1. Site Architecture, Webfont Bundling & Automated Zettelkasten Graph

1. **Unified Entrance & Canonical URLs**:
   - Entrance at `juanli.me/notes/` (`/zh/notes/`) linked from the site footer; preserve legacy routes (`/seeing-ecology/<slug>/{zh,en}/`, `/explorations/guns-germs-steel/`, `/zh/explorations/guns-germs-steel/`) with zero breaking redirects.
   - Internal preview files outside `source/` include `<meta name="robots" content="noindex, nofollow">`, stripped only upon approved promotion to production.
2. **Webfont Loading Discipline (`Zero Missing Glyphs on Shot 1`)**:
   - **Production site routes**: Load `NR` (Newsreader roman + italic), complete 17-slice `WK` (`font-weight: 400; font-synthesis: none`), and `JL Plex Mono` (`400/500`, `tabular-nums`, with `'WK', 'Noto Sans SC'` before `monospace`) via relative `fonts-rel.css` (`≤ 150–300 KB` HTML).
   - **Standalone previews & Left-vs-Right comparisons (`ROOT C0 / C6`)**: Call `inline_v6_fonts_css()` + `assert_wk_coverage(html)` from `scripts/jl_panoramic_kit.py` to embed all 22 `@font-face` WOFF2s (`DISP` + `NR` + 17 `WK` slices + `JL Plex Mono` — **never** `lxgw-wenkai-core` alone) and verify `missingWkGlyphs == []`.
3. **Declarative Graph & Automated Backlinks (`notes_graph.py`)**:
   - Published `/notes/` pages declare outbound conceptual edges (`to`, `why_zh`, `why_en`) in `notes_graph.py`, rendering Outbound Neighbor Cards (`→`) + Automated Public Backlinks (`引用本词条的页面 / Referenced by`, scanning only approved public routes).

---

## 2. Content Types & Schema / JSON-LD Boundaries

Link the note author to `{"@type": "Person", "@id": "https://juanli.me/#juan-li"}`, include `image` + `canonical`, keep static HTML + `<svg aria-labelledby="..." aria-describedby="...">` intelligible without JavaScript, and emit `hreflang` only for existing reciprocal locale pages.

| Note Scope | JSON-LD `@type` | Target Entity (`about` / `itemReviewed`) | Guardrail |
| :--- | :--- | :--- | :--- |
| **`concept`（单一概念·定律词条）** | `["LearningResource", "Article"]` | `DefinedTerm` (`@id: ...#term`, `inDefinedTermSet`) | Lead matches page language, contains `<dfn>` (no fake link underline) 1-sentence definition + verbatim primary quote & DOI. |
| **`dossier` / `book`（一题一议卷宗·整书·多源语料合成）** | `Article` (or `Review` for single book) | `Book`, `CreativeWorkSeries`, or domain `Thing` + cited `citation` array | Clearly separate original authors/speakers vs synthesis author (`Juan Li`); anchor claims to exact page/timecode/DOI locators; surface rival explanations & post-publication updates. |
| **`paper`（他人单篇论文图解）** | `["Article", "LearningResource"]` | Original `ScholarlyArticle` (`sameAs`: DOI URL, original authors preserved) | **Never** mark a reading note of another scholar's paper as Juan's own top-level `ScholarlyArticle` (reserved for `/publications/<slug>/`). |

---

## 3. Mode I vs. Mode II: Selecting & Executing the Right Visual Architecture

### Mode I — Focused Single-Concept / Law Explainers (`editorial concept notes` & Concept Cards)
- **Qualitative-Then-Quantitative Spine (`zh`, adapt or omit `源流` / `度量` when non-historical or purely qualitative — never pad empty sections)**: **`判据` · `辨析` · `度量` · `源流` · `争议` · `关联`** (`Criteria` · `Distinctions` · `Metrics` · `Lineage` · `Debates` · `Links`), placing `度量` right after `辨析` when quantitative operationalization applies.
- **Hero Choice**: *Single-Canvas Progressive Unpacking* (Core Intuition → Naive Breakdown → Validated Closure, optional autoplay → stillness + `window.__seek`) or *Dual-Panel Orthogonal Decoupling (`hero-dual`)* (only when intrinsically defined by dividing/crossing two orthogonal variables, e.g., `Impact ÷ Abundance`).
- **"1 Heavy + 1 Light" Budget**: 1 Hero Stage + at most 1 secondary mechanism/data figure; compact `辨析` matrix + 2–3 cited cases; 1 primary `<span class="fr">` formula on open `#FBF9F6` paper with 1 plain-language intuition line (secondary math in `<details class="od-more">`).

---

### Mode II — One-Screen Panoramic Dossier / Whole-Work Synthesis ("一图读懂" Masterpiece Playbook)

To hit **first-shot ("一次性出稿") museum quality** on any book, `lj-synthesis` dossier, or multi-source corpus without overfitting to prior pages, execute these 4 phases in order:

#### Phase 1 — Scientific Compression Before Coordinates (`先立母题算子，绝不做目录搬运工`)
1. **Distill the Generative Equation**: Compress the entire work into **one structural tension**:
   - **Triggering Anomaly / Naive Breakdown (`触发张力`)**: Why does everyday intuition, folk wisdom, or the dominant prior model fail? *(Surface this as a verbatim primary question or quote on the masthead.)*
   - **Governing Operator (`支配算子`)**: What single causal engine, selection sieve, coupled feedback loop, multi-scale constraint, trade-off frontier, or discriminating crux transforms inputs into outcomes?
2. **Ruthless First-Screen Pruning**: Every mark on Screen 1 must serve `Triggering Anomaly ⇄ Governing Operator`. Move secondary caveats, full taxonomies, and exhaustive bibliographies below the fold or into `<details class="src-det">`.
3. **Unified Site Masthead (`.site-mast`) + Breathing Tension Header (`报头张力`)**:
   - *Top Bar (`editorial_masthead_html()`, identical to `/notes/` & `editorial concept notes`)*: Left shows `Juan Li · 图解笔记 Visual Notes` (`Juan Li · Visual Notes` in EN); right shows clean page section anchors (no `↓` dotted-underline clutter) + `| EN / 中` reciprocal language switcher. **Never** stuff back-links, language pills, corpus subtitles, and jump links into a single `.kick` flex row above `<h1>` (which causes ugly orphan second-line wrapping).
   - *Left Header Column*: Single-line `--rust` `.kicker-line` (`14px`, corpus scope & exact denominator, `margin-bottom: 8px`) + **Verb-Driven Thesis `H1`** (`34–38px`, `line-height: 1.16`, stating the governing mechanism — **never** a bare title like `"《X》一图读懂"`) + `≤ 2`-line `.lede` (`17px / 1.64`, `margin-top: 10px`).
   - *Right Header Column*: `2px` `--rust`-bordered verbatim primary question/epigraph (`16.5px / 1.58`, **never** wrap literal `“...”` inside `<q>...</q>` to avoid double quotes `““...””`) + compact inline visual key (`3–6` micro-swatches explaining stroke/fill grammar).

#### Phase 2 — Native Topology & Expressive Geometric Operators (`以形代词 · 过“抽字自检”`)
1. **Commit to Native Topology *Before* Opening `golden-pairs.md`**:
   Choose the spatial form demanded by the dossier's own logic — **never** transplant a prior page's column count, ribbon motif, or sub-bands onto an unrelated subject:
   - *Sequential / Signaling / Mechanistic Cascade*: multi-step molecular, algorithmic, or institutional state transitions with rate-limiting bottlenecks and activators/inhibitors (`→` / `⊣`);
   - *Evolutionary / Historical Divergence & Attrition*: branching/merging proportional trajectories, selection sieves, and calibrated piecewise/linear rulers;
   - *Coupled Feedback / Generative Circuit*: reaction chambers, focal transformation lenses, escape/failure tracks, and closed return arcs (`↺`);
   - *Multi-Scale / Hierarchical Architecture*: coupled micro ↔ meso ↔ macro strata with upward emergence and downward boundary constraints;
   - *2D Phase Space / Pareto Frontier / Shared-Axis Small Multiples*: calibrated regime manifolds with empirical points + CI/uncertainty bounds (**never** interpolate incomparable runs into a fake smooth curve!), or **Tufte Small Multiples** sharing identical axes across conditions;
   - *Contested-Hypothesis / Crux Adjudication (`一题一议卷宗`)*: shared empirical phenomenon tested against rival explanations at discriminating observables using **equal-weight neutral-contrast inks (`--slate`, `--teal`, `--ochre`)** and explicit evidence-status strokes (solid = replicated, dashed/open = contested or extrapolated);
   - *Network / Spatial Coupling*: flow-weighted directed graphs or strictly borderless physical corridors (`ROOT C4`).
2. **Ban Boxes-and-Arrows — Draw Physical/Mathematical Operators**:
   Translate verbs into geometry: *selection/filtering* → physical aperture, sieve, or lens (`N` strands in, `k` transformed out, rejected tangents peeling off); *amplification* → swelling channel width or braided return loop; *bottleneck/policy severing* → neck constriction, severed inner strand, or phase cliff; *loss/counterfactual/uncertainty* → hatched ghost envelope, dashed counterfactual track, or shaded credible band.
   - **Mandatory Strip-Text Test (`抽字自检`)**: If all `<text>` nodes were deleted from the `<svg>`, an informed viewer must still perceive *equal/unequal origins, filtering, compounding, bottlenecks, or regime separation* from geometry and stroke weights alone.

#### Phase 3 — Broadsheet Rhythm, Macro–Micro Coupling & Orthogonal Unpacking
1. **3-Tier Visual Weight & `≥ 30%` Open W3 Bone Sky**:
   - *Tier 1 (~60% visual weight)*: focal trajectories/fills (`2.2–3.2px` strokes or `0.75–0.90` archival fills) + `15–20px` stage anchors;
   - *Tier 2 (~25%)*: secondary/counterfactual curves (`1.2–1.6px`), `--plate` (`#F3EFE8`) / `--surface-1` (`#F1EEE9`) zones, hollow markers, hatched/tinted envelopes;
   - *Tier 3 (<15%)*: `0.8–1px` `--rule` (`#E2DDD6`) hairlines, `broken_hline` brackets, and `12–13px` `--ink3` `JL Plex Mono` locators.
   - Keep **`≥ 30%` of the Hero SVG as clean `#FBF9F6` open paper** around active junctions, cap SVG callouts at **`≤ 14` CJK chars/line** (zero multi-clause sentences inside `<svg>`), and anchor the macro topology with **1–2 crisp empirical micro-anchors** (e.g., a commanding `28–34px` `JL Plex Mono` empirical ratio, a true-proportion domain silhouette/inset, or a benchmark datum).
2. **Five Topology-Agnostic Visual-Reasoning Invariants**:
   - *Cohesive First-Screen Argument*: Within `1440×900`, the masthead, unified Hero stage, and key falsifier/boundary (`✕`) read as **one unclipped whole** (ban heterogeneous Bento card-walls of unrelated mini-charts; welcome shared-axis Small Multiples).
   - *Channel & Epistemic Conservation*: Keep every bound visual channel (`position`, `width/length/area`, `interval`, `stroke continuity`, `hue`) invariant from origin to boundary; never taper or bend encoded quantities for decorative routing.
   - *Comparative Scale & Scope Honesty*: Side-by-side spatial, temporal, or quantitative panels must share an honest common scale (or explicit piecewise/log break markers), isolate out-of-scope adjacent regions/series from focal strokes, and use unambiguous 4-digit `YYYY` years.
   - *Direct On-Canvas Legibility*: Place labels directly beside geometry (`0` legend box-soup); break axis brackets cleanly around inline text (`broken_hline`) or protect labels with `.halo` (`paint-order: stroke; stroke: #FBF9F6`).
   - *Rest-State Wholeness, Accessible Focus & Contained Mobile Scroll*: Show the complete system at rest (intelligible without JS); support keyboard spotlighting (`role="button" tabindex="0" aria-pressed`, `Enter`/`Space`/`Escape`) + `prefers-reduced-motion`; wrap wide panoramic SVGs in `.stage-scroll` (`overflow-x: auto`) on `≤ 960px` mobile so `documentElement.scrollWidth` keeps **`0px` page-level overflow**.
3. **Zero-Redundancy Orthogonal Below-the-Fold Unpacking (`1180px` Measure, `屏下正交展开，绝不复述首屏`)**:
   - **Site-Wide `1180px` Below-the-Fold Measure**: Keep `.core` wide (`1420–1440px`, `28px` side padding) ONLY for the panoramic Hero SVG + stage band so `≥12px` SVG labels render at `1:1` scale; constrain `.below-wrap` / `.below` to **`max-width: 1180px; margin: 0 auto; padding: 48px 40px 80px; gap: 52px`** (`1100px` content width, matching `/notes/` and `editorial concept notes`) with comfortable editorial line-heights (`body 16.5px/1.66`, `.ortho 15.5px/1.68` with `padding: 14px 18px`).
   - Include *only* below-the-fold modules that add orthogonal analytical resolution (adapt to the corpus; never pad empty sections):
   - *Multi-Dimension Contrast / Evidence Matrix* (`.ortho`): Systematic comparison across lineages, rival hypotheses, regimes, or authors, using **inline proportional bars, intervals, or status glyphs** inside cells; always set `.ortho tbody th { white-space: normal; width: 12.5em }` and `.ortho tbody th small { display: block; margin-top: 4px; font-size: 14px }` so row titles and episode/page citations never run together on one line;
   - *Concrete Empirical / Experimental Vignettes* (`.case-grid`): `3–6` specific scenes, natural experiments, or failure cases demonstrating how the operator bites, each with exact page/timecode/DOI locators;
   - *Epistemic Boundaries, Post-Publication Updates (`支持 · 修正 · 边界`) & Collapsible Source Ledger (`<details class="src-det">`)*.

#### Phase 4 — `Carbon High` Parallel Prose Lock & Parametric Python Build (`scripts/jl_panoramic_kit.py`)
1. **`Gemini 4 Carbon (High)` Bilingual Parallel Authoring (`bilingual prose craft guidelines`)**:
   - Author or polish ZH & EN copy from shared propositional slots in **Public-Intellectual Classic Style** (Pinker transparent window, Gopen-Swan `Topic → Stress`, 余光中/思果 verb-driven Chinese syntax — zero clause-by-clause calques, zero literary archaisms outside the 17 `WK` slices).
   - Run `polish_bilingual_prose.py polish --model $LJ_MODEL_REASONING` + `check` (enforcing slot budgets: `SVG <text> ≤ 14` CJK / `≤ 32` EN chars without dropping qualifiers like `约`/`可能`, `ZH ↔ EN` numeric/ratio parity, and zero AI slop) **before** rendering final SVG/HTML.
2. **Parametric Python SVG Generation**:
   - Never hand-type hundreds of guessed SVG `<path>` numbers in raw HTML. Write a clean Python generator (`build_<slug>.py`) importing `jl_panoramic_kit.py`:
   - Compute coordinates from `lin_scale` / `piecewise_scale`, smooth trajectories/bands via `sm` / `smooth_curve_d` / `ribbon_d`, and emit collision-free brackets via `broken_hline` + `svg_halo_text`;
   - Bundle fonts and tokens via `inline_v6_fonts_css()` + `base_v6_tokens_css()` + `editorial_footer_html()`, and run `assert_wk_coverage(html)` before writing disk output.

---

## 4. Lexical Guardrails, Two-Row Footer, Promotion Checklist & Self-Rejection Gate

- **Prose & Lexical Hygiene (`bilingual prose craft guidelines`)**: Write lucid, idiomatic bilingual prose pinned to `$LJ_MODEL_REASONING`; pass `polish_bilingual_prose.py check` / `check-html` (`0` errors on `ZH ↔ EN` numeric/myriad parity, causal-verb ceiling, and 17-slice `WK` coverage). Never leak internal framework jargon (`一刀定锚`, `Steelman`, `Double Crux`), local workflow paths (`Obsidian`, `10_raw`, `faster-whisper`), or corporate/tutorial buzzwords (`底层逻辑`, `抓手`, `赋能`, `闭环`, `科研深水区`, `微词条`).
- **ASR Audio-vs-Subtitle Drift Ban**: Never print unverified local Whisper/ASR timestamps (e.g. `01:27:26`) or inline `ASR` labels on public web pages or figures; verify playback alignment first, or use clean episode-level citation + verified paraphrase (`山有虎 EP7`).
- **Anti-Composite-Slogan & Multi-Speaker Attribution**: Never mash distinct quotes from separate speakers into a single hyphenated composite quotation mark; attribute each claim to its verified speaker/edition, preserving exact qualifiers (`可能`, `在未来`, empirical contestations).
- **Cited-Only Public Source Drawer (`<details class="src-det">`)**: Emit **only** the actually-cited primary public works and official URLs on live site pages — never dump an un-cited 50+ item private research catalog.
- **Unified Two-Row Footer (`editorial_footer_html()`)**:
  - Row 1 (`≥14px`): `© 2026 Juan Li` + canonical 14° `paw.html` SVG (`.fpaw`) + hub/home links | AI disclosure (`https://github.com/sahmoli/seeing-ecology/issues/new`):
    - *Unreviewed preview*: `AI 辅助整理与可视化草稿（待人工核校），仅供内部预览。` / `AI-assisted draft (pending human review) — private preview only.`
    - *Reviewed release*: `AI 辅助整理与可视化制作，经李娟核校，仍可能存有疏漏。欢迎指正` / `Prepared and visualized with AI assistance; reviewed by Juan Li. Errors may remain. Suggest a correction`
  - Row 2 (`.foot-sub`): explicit `原著 / 一手语料作者` vs `图解整理：李娟（Juan Li）` + `最后更新 <time datetime="YYYY-MM-DD">` + canonical `引用格式` / `Cite as`.
- **Touch / Keyboard Stage Pinning Parity**: Every interactive `[data-col]` column/zone must carry `role="button" tabindex="0" aria-pressed="false"`, toggle pinning on click/tap, handle `Enter`/`Space`/`Escape`, and expose `window.__seek(k)`.
- **Draft-to-Production Promotion Gate (`render_audit.py --release` + `SEO_GEO.md`)**: Swap inline `@font-face` blocks for relative `fonts_rel_link_tag(depth)` (`≤ 300 KB`), strip `noindex` and `vN` labels, emit `["Article", "Review"]` + `BreadcrumbList` JSON-LD, render `1200×630` W3 Bone OG cards, register bilingual pages in sitemap with reciprocal `hreflang`, and pass `render_audit.py --release` + `verify_deliverable.py --strict-release` + clean-worktree `pnpm build` / `tools/seo_check.py`.
- **Pre-Delivery 5-Question Scientist–Designer Self-Rejection Gate (`出稿前五问自否决`)**:
  After `verify_deliverable.py` (`0 errors`) and `scripts/render_audit.py` (`0 errors`, `svgTextOverlaps: []`, `svgClippedText: []`, `svgLineThroughText: []`, `missingWkGlyphs: []`), inspect `desktop-1440x900-top.png`, `hero-zoomL.png`, `hero-zoomR.png`, and `mobile-390x844-top.png` via `read_file`. **Silently reject your own draft, adjust `build_<slug>.py`, and re-render in the same turn if ANY answer is "No"**:
  1. **Strip-Text Geometry Test**: *If every `<text>` inside the Hero SVG disappeared, would the governing causal operator (filtering, compounding, bottleneck, phase frontier, or rival split) still be unmistakable from geometry alone?*
  2. **Breathing Room & Hierarchy**: *Does the Hero stage preserve `≥ 30%` calm `#FBF9F6` open bone paper with an immediate 3-tier focal hierarchy, rather than a uniform grey wall of 80+ equal-weight labels or boxed pills?*
  3. **End-to-End Semantic & Scale Honesty**: *Does every width, bar length, axis interval, and stroke style conserve its exact quantitative/epistemic meaning from origin to boundary without decorative tapering, out-of-scope map/series leakage, or cross-section denominator drift?*
  4. **2× Micro-Typography & Zero Occlusion**: *At 2× zoom (`hero-zoomL/R.png`), is every glyph crisp weight-400 WenKai/Newsreader/Plex Mono (`≥ 12px` SVG, `≥ 14px` prose) with zero lines slicing glyphs, zero cramped tangents, and zero clipped callouts?*
  5. **Orthogonal Below-the-Fold Value**: *Does Screen 2+ add genuine multi-dimensional evidence, concrete vignettes, and boundary/revision scholarship rather than repeating Screen 1 in prose?*
