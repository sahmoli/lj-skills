#!/usr/bin/env python3
"""
jl_panoramic_kit.py — Topology-Agnostic Parametric SVG & v6.1 W3 Bone Foundation Kit for `lj-web`.

Purpose:
  Eliminates 100% of boilerplate failure modes on first-shot ("一次性出稿") panoramic syntheses
  ("一图读懂"), visual notes (`/notes/`), and standalone Left-vs-Right comparisons (`ROOT C0`):
    1. Complete 22-face WOFF2 bundling (`DISP`, `NR` roman/italic, all 17 `WK` slices, `JL Plex Mono` 400/500)
       — preventing `[C4-PARTIAL-WENKAI-SLICE]` and `NSimSun` CJK fallback.
    2. Build-time `WK` CJK glyph coverage assertion (`assert_wk_coverage`) across all 6,993 WenKai codepoints.
    3. Canonical `juanli.me` v6.1 W3 Bone (`#FBF9F6`) CSS tokens, `font-weight: 400; font-synthesis: none`,
       `.halo` SVG stroke halos, keyboard `:focus-visible` rings, and mobile-safe `.stage-scroll` containment.
    4. Pure-math, topology-agnostic SVG primitives (`lin_scale`, `piecewise_scale`, `sm`, `smooth_curve_d`,
       `ribbon_d`, `broken_hline`, `svg_halo_text`) — usable for ANY intrinsic topology (2D Pareto frontier,
       shared-axis small multiples, mechanistic cascade, feedback circuit, multi-scale hierarchy, crux tree,
       or divergence flow) without imposing any column count or layout shell.
"""
from __future__ import annotations

import base64
import html
import math
import os
import re
from pathlib import Path
from typing import Callable, Sequence

def _studio_fonts() -> Path:
    studio = os.environ.get("LJ_STUDIO_BRAND_DIR")
    if not studio:
        raise ValueError("Set LJ_STUDIO_BRAND_DIR or provide an explicit font manifest and directory.")
    return Path(studio) / "fonts"


# ---------------------------------------------------------------------------
# 1. Complete 22-Face Webfont Bundling & 17-Slice WenKai Coverage Check
# ---------------------------------------------------------------------------

def inline_v6_fonts_css(
    fonts_rel: Path | None = None,
    fonts_dir: Path | None = None,
) -> str:
    """Return `@font-face` CSS with all 22 WOFF2 files (`DISP`, `NR`, 17 `WK` slices, `JL Plex Mono`) base64-inlined."""
    fonts_rel = fonts_rel or _studio_fonts() / "fonts-rel.css"
    fonts_dir = fonts_dir or _studio_fonts()
    if not fonts_rel.is_file():
        raise FileNotFoundError(f"Missing canonical font manifest: {fonts_rel}")
    raw = fonts_rel.read_text(encoding="utf-8")

    def _embed(match: re.Match[str]) -> str:
        woff_path = fonts_dir / Path(match.group(1)).name
        if not woff_path.is_file():
            raise FileNotFoundError(f"Missing WOFF2 font binary: {woff_path}")
        b64 = base64.b64encode(woff_path.read_bytes()).decode("ascii")
        return f"url(data:font/woff2;base64,{b64})"

    inlined = re.sub(r"url\(\.\./v6/fonts/([^)]+\.woff2)\)", _embed, raw)
    if "../v6/fonts/" in inlined:
        raise RuntimeError("Unresolved relative ../v6/fonts/ URL remained after inlining.")
    return inlined


def wk_codepoints(css_text: str | None = None) -> set[int]:
    """Parse all `unicode-range` intervals across `font-family: 'WK'` `@font-face` rules."""
    src = css_text if css_text is not None else (_studio_fonts() / "fonts-rel.css").read_text(encoding="utf-8")
    cps: set[int] = set()
    for face in re.finditer(r"@font-face\s*\{[^}]*font-family\s*:\s*['\"]?WK['\"]?[^}]*\}", src, flags=re.I | re.S):
        ur = re.search(r"unicode-range\s*:\s*([^;}]+)", face.group(0), flags=re.I)
        if not ur:
            continue
        for token in ur.group(1).split(","):
            clean = token.strip().upper().removeprefix("U+")
            if not clean:
                continue
            if "-" in clean:
                lo_s, hi_s = clean.split("-", 1)
                cps.update(range(int(lo_s, 16), int(hi_s, 16) + 1))
            else:
                cps.add(int(clean, 16))
    return cps


def find_missing_wk_glyphs(html_text: str, wk_set: set[int] | None = None) -> list[tuple[str, str]]:
    """Return `[(char, 'U+XXXX'), ...]` for visible CJK Unified Ideographs missing from the 17 `WK` slices."""
    covered = wk_set if wk_set is not None else wk_codepoints()
    stripped = re.sub(r"<!--.*?-->", " ", html_text, flags=re.S)
    stripped = re.sub(r"<(style|script)\b[^>]*>.*?</\1>", " ", stripped, flags=re.I | re.S)
    stripped = html.unescape(re.sub(r"<[^>]+>", " ", stripped))
    missing: list[tuple[str, str]] = []
    seen: set[int] = set()
    for ch in stripped:
        cp = ord(ch)
        if 0x4E00 <= cp <= 0x9FFF and cp not in seen:
            seen.add(cp)
            if cp not in covered:
                missing.append((ch, f"U+{cp:04X}"))
    return missing


def assert_wk_coverage(html_text: str) -> None:
    """Assert zero visible CJK characters fall outside the 17 `WK` WOFF2 slices."""
    missing = find_missing_wk_glyphs(html_text)
    if missing:
        fmt = ", ".join(f"{ch}({code})" for ch, code in missing[:25])
        raise ValueError(
            f"{len(missing)} CJK character(s) missing from the 17 LXGW WenKai slices "
            f"(would fall back to system font): {fmt}"
        )


# ---------------------------------------------------------------------------
# 2. Canonical v6.1 W3 Bone (`#FBF9F6`) CSS Foundation & Footer Disclosure
# ---------------------------------------------------------------------------

def base_v6_tokens_css(*, tier: str = "B", max_width_px: int = 1384, below_max_px: int = 1180) -> str:
    """
    Return canonical `juanli.me` v6.1 W3 Bone (`#FBF9F6`) CSS variables, weight-400 CJK rules,
    unified `.site-mast` bar, editorial line-height rhythm (`body 16.5px/1.66`, `.lede 17px/1.64`),
    `1180px` `.below-wrap` prose/table alignment, SVG `.halo` protection, and `.stage-scroll`.
    """
    tier_b_accents = """
  /* Tier B restrained archival analytical accents (conserve 1 channel = 1 meaning) */
  --rust:      #94501F;
  --rust-soft: #F5EAE1;
  --urgent:    #B83A1B;
  --teal:      #2F6F6A;
  --teal-soft: #E6F0EE;
  --moss:      #275D46;
  --moss-bg:   #E8F1EC;
  --ochre:     #8A5614;
  --ochre-bg:  #F6EFE2;
  --brick:     #8A3B32;
  --brick-bg:  #F5EAE8;
  --slate:     #355C6E;
  --slate-bg:  #EBF0F3;""" if tier.upper() == "B" else ""

    return f""":root {{
  /* Screen-calibrated W3 Bone paper (DESIGN.md v6.1) — zero #FFFFFF cards */
  --paper:       #FBF9F6;
  --tag:         #F1EEE9;
  --surface-1:   #F1EEE9;
  --plate:       #F3EFE8;
  --base:        #EAE6DF;
  --ink:         #2E2926;
  --ink2:        #5C524B;
  --ink3:        #6E655E;
  --rule:        #E2DDD6;
  --rule-strong: #CCC5BB;
  --acc:         #94501F;
  --acc-soft:    #F5EAE1;
  --acc-bd:      #DFB79A;{tier_b_accents}
  --serif: 'NR', 'Newsreader', 'WK', 'LXGW WenKai', Georgia, 'Songti SC', serif;
  --mono:  'JL Plex Mono', 'IBM Plex Mono', 'WK', 'Noto Sans SC', monospace;
  --max:       {int(max_width_px)}px;
  --below-max: {int(below_max_px)}px;
  --ease-out:   cubic-bezier(0.23, 1, 0.32, 1);
  --ease-stage: cubic-bezier(0.22, 0.7, 0.2, 1);
}}
*, *::before, *::after {{ box-sizing: border-box; }}
html {{
  background: var(--paper);
  color: var(--ink);
  font-family: var(--serif);
  font-weight: 400;
  font-synthesis: none;
  -webkit-text-size-adjust: 100%;
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
  scroll-behavior: smooth;
}}
body {{
  margin: 0;
  background: var(--paper);
  color: var(--ink);
  font-family: var(--serif);
  font-size: 16.5px;
  line-height: 1.66;
  font-weight: 400;
  font-synthesis: none;
}}
h1, h2, h3, h4, th, b, strong, cite, dfn, summary, button, text, tspan {{
  font-weight: 400;
  font-synthesis: none;
}}
a {{ color: var(--acc); text-decoration: none; }}
a:hover {{ text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }}
:focus-visible {{ outline: 2px solid var(--acc); outline-offset: 3px; border-radius: 2px; }}
.mono {{ font-family: var(--mono); font-variant-numeric: tabular-nums; }}
.halo {{
  paint-order: stroke;
  stroke: var(--paper);
  stroke-width: 3.8px;
  stroke-linejoin: round;
  stroke-linecap: round;
}}
/* Canonical juanli.me /notes/ top masthead bar (never stuff nav/lang links into .kick above H1) */
.site-mast {{
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px 24px;
  padding-bottom: 11px;
  border-bottom: 1px solid var(--rule);
  font-size: 14.5px;
  line-height: 1.45;
  color: var(--ink3);
}}
.sm-brand {{
  display: inline-flex;
  align-items: baseline;
  gap: 8px;
  font-size: 15.5px;
  color: var(--ink);
}}
.sm-brand a {{ color: var(--ink); text-decoration: none; border-bottom: 0; }}
.sm-brand a.sm-prod {{ color: var(--acc); }}
.sm-brand a:hover {{ color: var(--acc); text-decoration: none; }}
.sm-dot {{ color: var(--ink3); user-select: none; }}
.sm-nav {{
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px 18px;
  font-size: 14.5px;
}}
.sm-nav a {{ color: var(--ink2); text-decoration: none; border-bottom: 0; white-space: nowrap; }}
.sm-nav a:hover {{ color: var(--acc); text-decoration: underline; text-underline-offset: 3px; }}
.sm-lang {{
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding-left: 14px;
  border-left: 1px solid var(--rule);
}}
.sm-lang .sm-sl {{ color: var(--rule-strong); user-select: none; }}
.sm-lang a.curr {{ color: var(--acc); }}
.kicker-line {{
  font-size: 14px;
  line-height: 1.45;
  color: var(--acc);
  margin: 0 0 8px;
}}
.lede {{
  font-size: 17px;
  line-height: 1.64;
  color: var(--ink2);
  margin: 10px 0 0;
  max-width: 48em;
}}
/* Below-the-fold prose/tables match /notes/ & Seeing Ecology 1180px (1100px content) measure */
.below-wrap, .below {{
  max-width: var(--below-max);
  margin: 0 auto;
  padding: 48px 40px 80px;
  border-top: 1px solid var(--rule);
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 52px;
  width: 100%;
  min-width: 0;
}}
.ortho {{
  width: 100%;
  border-collapse: collapse;
  font-size: 15.5px;
  line-height: 1.68;
}}
.ortho th, .ortho td {{
  padding: 14px 18px;
  border-top: 1px solid var(--rule);
  text-align: left;
  vertical-align: top;
}}
.ortho thead th {{
  border-top: 2px solid var(--ink);
  font-size: 14.5px;
  line-height: 1.5;
  color: var(--ink);
  background: var(--plate);
}}
.ortho tbody th {{
  width: 12.5em;
  white-space: normal;
  color: var(--ink);
  line-height: 1.52;
}}
.ortho tbody th small {{
  display: block;
  margin-top: 4px;
  font-size: 14px;
  line-height: 1.45;
  color: var(--ink3);
  font-family: var(--mono);
}}
.stage-scroll {{
  width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}}
.hero-svg {{ display: block; width: 100%; height: auto; }}
@media (max-width: 960px) {{
  .hero-svg.panoramic {{ min-width: 980px; }}
  .below-wrap, .below {{ padding: 32px 20px 60px; gap: 40px; }}
}}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
    scroll-behavior: auto !important;
  }}
}}"""


PAW_SVG = (
    '<svg class="fpaw" viewBox="-12 -12 24 24" width="15" height="15" aria-hidden="true">'
    '<g transform="rotate(14) scale(.95)" opacity="0.9">'
    '<path d="M6.69,4.00 C6.79,4.39 6.88,4.81 6.84,5.22 C6.80,5.62 6.67,6.05 6.46,6.43 C6.25,6.81 5.94,7.17 5.60,7.49 '
    'C5.25,7.80 4.84,8.08 4.42,8.33 C3.99,8.57 3.53,8.79 3.05,8.95 C2.57,9.11 2.06,9.24 1.55,9.30 C1.04,9.36 0.50,9.36 '
    '0.00,9.31 C-0.50,9.26 -1.00,9.13 -1.46,9.00 C-1.93,8.87 -2.36,8.69 -2.78,8.52 C-3.21,8.34 -3.62,8.16 -4.03,7.94 '
    'C-4.43,7.73 -4.85,7.51 -5.20,7.24 C-5.55,6.97 -5.90,6.65 -6.15,6.31 C-6.39,5.97 -6.57,5.57 -6.67,5.19 '
    'C-6.76,4.80 -6.76,4.39 -6.73,4.00 C-6.70,3.61 -6.59,3.22 -6.48,2.84 C-6.37,2.46 -6.24,2.09 -6.06,1.72 '
    'C-5.88,1.35 -5.68,0.97 -5.40,0.63 C-5.13,0.30 -4.79,-0.04 -4.40,-0.31 C-4.01,-0.58 -3.54,-0.80 -3.06,-0.97 '
    'C-2.59,-1.14 -2.07,-1.25 -1.56,-1.32 C-1.04,-1.40 -0.52,-1.43 -0.00,-1.41 C0.52,-1.40 1.04,-1.36 1.54,-1.26 '
    'C2.03,-1.16 2.53,-1.00 2.96,-0.80 C3.39,-0.60 3.79,-0.32 4.12,-0.04 C4.46,0.25 4.72,0.59 4.96,0.91 '
    'C5.21,1.23 5.40,1.56 5.60,1.89 C5.81,2.22 6.01,2.54 6.19,2.90 C6.37,3.25 6.58,3.61 6.69,4.00ZM0.98,6.30 '
    'C0.96,6.50 0.93,6.71 0.86,6.90 C0.79,7.10 0.70,7.29 0.58,7.47 C0.46,7.64 0.31,7.81 0.16,7.96 C-0.00,8.11 '
    '-0.18,8.24 -0.37,8.37 C-0.56,8.49 -0.76,8.61 -0.97,8.71 C-1.18,8.82 -1.41,8.92 -1.65,8.98 C-1.88,9.05 -2.15,9.10 '
    '-2.40,9.11 C-2.65,9.13 -2.93,9.10 -3.17,9.05 C-3.42,9.00 -3.67,8.91 -3.89,8.81 C-4.11,8.71 -4.32,8.58 -4.51,8.45 '
    'C-4.71,8.32 -4.89,8.18 -5.06,8.02 C-5.22,7.87 -5.38,7.70 -5.51,7.52 C-5.63,7.33 -5.74,7.13 -5.80,6.93 '
    'C-5.86,6.73 -5.88,6.51 -5.87,6.30 C-5.85,6.09 -5.80,5.88 -5.72,5.68 C-5.65,5.49 -5.55,5.29 -5.43,5.12 '
    'C-5.31,4.94 -5.17,4.76 -5.01,4.61 C-4.85,4.45 -4.67,4.31 -4.47,4.19 C-4.28,4.07 -4.06,3.96 -3.83,3.89 '
    'C-3.61,3.81 -3.36,3.76 -3.13,3.72 C-2.89,3.68 -2.64,3.66 -2.40,3.65 C-2.16,3.64 -1.91,3.64 -1.66,3.65 '
    'C-1.41,3.67 -1.14,3.70 -0.90,3.76 C-0.65,3.82 -0.39,3.91 -0.17,4.03 C0.04,4.15 0.25,4.31 0.41,4.48 '
    'C0.56,4.65 0.69,4.86 0.78,5.06 C0.87,5.26 0.92,5.47 0.95,5.68 C0.99,5.89 0.99,6.10 0.98,6.30ZM5.68,6.20 '
    'C5.67,6.41 5.64,6.61 5.59,6.81 C5.54,7.01 5.48,7.22 5.39,7.41 C5.30,7.60 5.18,7.79 5.03,7.95 C4.88,8.11 '
    '4.70,8.26 4.51,8.38 C4.31,8.50 4.09,8.59 3.87,8.67 C3.65,8.74 3.42,8.79 3.19,8.83 C2.96,8.86 2.73,8.88 2.50,8.88 '
    'C2.27,8.88 2.03,8.87 1.81,8.82 C1.58,8.78 1.36,8.72 1.15,8.63 C0.94,8.54 0.74,8.43 0.56,8.31 C0.38,8.18 0.21,8.04 '
    '0.06,7.89 C-0.10,7.74 -0.25,7.58 -0.38,7.40 C-0.51,7.23 -0.63,7.04 -0.72,6.84 C-0.80,6.64 -0.86,6.41 -0.87,6.20 '
    'C-0.88,5.99 -0.84,5.76 -0.77,5.55 C-0.70,5.35 -0.57,5.15 -0.44,4.97 C-0.31,4.80 -0.14,4.64 0.03,4.50 '
    'C0.20,4.35 0.39,4.22 0.57,4.11 C0.76,3.99 0.96,3.89 1.17,3.80 C1.37,3.72 1.59,3.65 1.82,3.60 C2.04,3.56 2.27,3.54 '
    '2.50,3.53 C2.73,3.53 2.96,3.56 3.19,3.59 C3.41,3.63 3.64,3.68 3.86,3.75 C4.08,3.82 4.31,3.91 4.51,4.02 '
    'C4.71,4.13 4.91,4.27 5.07,4.42 C5.23,4.58 5.37,4.77 5.46,4.96 C5.56,5.15 5.62,5.37 5.66,5.58 C5.69,5.78 5.69,5.99 '
    '5.68,6.20ZM-5.32,-3.80 C-5.18,-3.63 -5.02,-3.44 -4.92,-3.24 C-4.81,-3.04 -4.73,-2.80 -4.69,-2.58 C-4.64,-2.36 '
    '-4.64,-2.13 -4.66,-1.91 C-4.68,-1.69 -4.73,-1.48 -4.80,-1.29 C-4.86,-1.09 -4.95,-0.90 -5.05,-0.74 C-5.16,-0.57 '
    '-5.28,-0.42 -5.43,-0.30 C-5.57,-0.18 -5.74,-0.09 -5.91,-0.03 C-6.09,0.04 -6.28,0.06 -6.46,0.08 C-6.64,0.09 '
    '-6.82,0.08 -7.01,0.07 C-7.19,0.06 -7.36,0.05 -7.55,0.02 C-7.73,-0.01 -7.92,-0.04 -8.11,-0.10 C-8.30,-0.17 '
    '-8.49,-0.25 -8.67,-0.37 C-8.84,-0.49 -9.01,-0.65 -9.14,-0.82 C-9.28,-0.99 -9.39,-1.20 -9.49,-1.39 C-9.59,-1.59 '
    '-9.66,-1.79 -9.73,-2.00 C-9.81,-2.20 -9.87,-2.41 -9.92,-2.62 C-9.97,-2.83 -10.02,-3.05 -10.03,-3.26 '
    'C-10.04,-3.48 -10.03,-3.70 -9.99,-3.91 C-9.94,-4.11 -9.86,-4.30 -9.76,-4.47 C-9.66,-4.64 -9.52,-4.79 -9.38,-4.91 '
    'C-9.24,-5.04 -9.09,-5.15 -8.92,-5.23 C-8.76,-5.32 -8.58,-5.40 -8.40,-5.43 C-8.21,-5.47 -8.01,-5.49 -7.82,-5.46 '
    'C-7.63,-5.44 -7.43,-5.37 -7.25,-5.29 C-7.07,-5.21 -6.89,-5.08 -6.73,-4.97 C-6.56,-4.85 -6.42,-4.73 -6.26,-4.60 '
    'C-6.11,-4.48 -5.95,-4.37 -5.80,-4.23 C-5.64,-4.10 -5.47,-3.96 -5.32,-3.80ZM-0.52,-7.44 C-0.49,-7.21 -0.45,-6.99 '
    '-0.43,-6.77 C-0.42,-6.54 -0.40,-6.30 -0.42,-6.07 C-0.43,-5.83 -0.48,-5.59 -0.55,-5.37 C-0.62,-5.16 -0.74,-4.95 '
    '-0.86,-4.77 C-0.98,-4.58 -1.14,-4.42 -1.30,-4.27 C-1.46,-4.13 -1.63,-3.99 -1.81,-3.89 C-2.00,-3.78 -2.20,-3.68 '
    '-2.41,-3.63 C-2.61,-3.58 -2.84,-3.56 -3.05,-3.59 C-3.26,-3.61 -3.48,-3.69 -3.68,-3.79 C-3.88,-3.88 -4.07,-4.03 '
    '-4.25,-4.17 C-4.43,-4.31 -4.59,-4.47 -4.75,-4.63 C-4.91,-4.80 -5.07,-4.96 -5.21,-5.16 C-5.34,-5.35 -5.48,-5.56 '
    '-5.57,-5.79 C-5.67,-6.01 -5.74,-6.27 -5.76,-6.51 C-5.79,-6.76 -5.77,-7.02 -5.73,-7.25 C-5.69,-7.48 -5.62,-7.71 '
    '-5.54,-7.92 C-5.47,-8.13 -5.39,-8.33 -5.30,-8.53 C-5.22,-8.73 -5.13,-8.93 -5.02,-9.11 C-4.92,-9.30 -4.80,-9.50 '
    '-4.66,-9.66 C-4.52,-9.82 -4.35,-9.96 -4.17,-10.08 C-3.99,-10.19 -3.79,-10.27 -3.59,-10.32 C-3.38,-10.38 -3.17,-10.40 '
    '-2.95,-10.40 C-2.73,-10.41 -2.51,-10.39 -2.29,-10.33 C-2.08,-10.27 -1.85,-10.19 -1.65,-10.06 C-1.46,-9.92 '
    '-1.27,-9.74 -1.13,-9.54 C-0.98,-9.34 -0.87,-9.09 -0.78,-8.85 C-0.70,-8.61 -0.66,-8.36 -0.61,-8.12 C-0.57,-7.89 '
    '-0.55,-7.66 -0.52,-7.44ZM5.36,-6.86 C5.35,-6.62 5.31,-6.35 5.23,-6.11 C5.15,-5.88 5.02,-5.64 4.88,-5.45 '
    'C4.74,-5.26 4.56,-5.09 4.39,-4.95 C4.22,-4.80 4.03,-4.69 3.84,-4.59 C3.66,-4.49 3.46,-4.41 3.27,-4.35 '
    'C3.08,-4.30 2.88,-4.27 2.69,-4.27 C2.50,-4.27 2.31,-4.31 2.13,-4.36 C1.96,-4.41 1.79,-4.49 1.62,-4.57 '
    'C1.45,-4.65 1.29,-4.74 1.13,-4.83 C0.96,-4.93 0.78,-5.02 0.62,-5.15 C0.46,-5.28 0.28,-5.42 0.15,-5.60 '
    'C0.02,-5.78 -0.10,-6.01 -0.17,-6.24 C-0.24,-6.47 -0.26,-6.73 -0.25,-6.98 C-0.25,-7.23 -0.19,-7.49 -0.12,-7.73 '
    'C-0.06,-7.97 0.03,-8.20 0.13,-8.42 C0.22,-8.64 0.33,-8.85 0.45,-9.04 C0.57,-9.24 0.71,-9.43 0.86,-9.59 '
    'C1.01,-9.75 1.19,-9.89 1.37,-9.99 C1.54,-10.10 1.74,-10.17 1.93,-10.23 C2.12,-10.28 2.31,-10.31 2.51,-10.33 '
    'C2.70,-10.35 2.89,-10.36 3.08,-10.35 C3.27,-10.33 3.47,-10.31 3.66,-10.24 C3.84,-10.17 4.03,-10.08 4.18,-9.95 '
    'C4.34,-9.82 4.48,-9.64 4.59,-9.47 C4.71,-9.29 4.80,-9.08 4.88,-8.88 C4.97,-8.68 5.04,-8.48 5.10,-8.26 '
    'C5.17,-8.05 5.24,-7.83 5.28,-7.60 C5.33,-7.36 5.37,-7.11 5.36,-6.86ZM9.08,-2.03 C8.95,-1.86 8.82,-1.71 8.68,-1.57 '
    'C8.54,-1.43 8.38,-1.31 8.23,-1.20 C8.07,-1.10 7.90,-1.03 7.73,-0.96 C7.57,-0.89 7.40,-0.85 7.23,-0.81 '
    'C7.07,-0.76 6.90,-0.72 6.73,-0.70 C6.55,-0.68 6.37,-0.65 6.20,-0.67 C6.03,-0.68 5.84,-0.71 5.69,-0.78 '
    'C5.54,-0.86 5.39,-0.97 5.28,-1.11 C5.17,-1.24 5.09,-1.41 5.03,-1.58 C4.96,-1.74 4.92,-1.93 4.88,-2.11 '
    'C4.85,-2.29 4.82,-2.47 4.81,-2.66 C4.79,-2.85 4.78,-3.05 4.80,-3.25 C4.83,-3.45 4.87,-3.66 4.94,-3.86 '
    'C5.01,-4.05 5.12,-4.25 5.25,-4.42 C5.37,-4.59 5.52,-4.75 5.67,-4.88 C5.82,-5.02 5.99,-5.14 6.15,-5.25 '
    'C6.31,-5.35 6.48,-5.45 6.65,-5.52 C6.82,-5.59 6.99,-5.66 7.17,-5.69 C7.34,-5.72 7.51,-5.72 7.67,-5.70 '
    'C7.84,-5.68 7.99,-5.63 8.14,-5.58 C8.29,-5.53 8.43,-5.46 8.57,-5.39 C8.71,-5.32 8.86,-5.26 9.00,-5.17 '
    'C9.14,-5.08 9.29,-4.98 9.41,-4.85 C9.53,-4.72 9.65,-4.56 9.71,-4.38 C9.78,-4.21 9.81,-3.99 9.81,-3.78 '
    'C9.80,-3.58 9.75,-3.35 9.68,-3.15 C9.62,-2.94 9.51,-2.74 9.41,-2.56 C9.31,-2.37 9.20,-2.19 9.08,-2.03Z" '
    'fill="#B97A55"/></g></svg>'
)


def fonts_rel_link_tag(depth: int = 3) -> str:
    """Return relative stylesheet link to `/seeing-ecology/fonts-rel.css` for `<300 KB` site routes."""
    prefix = "../" * max(0, depth)
    return f'<link rel="stylesheet" href="{prefix}seeing-ecology/fonts-rel.css">'


def editorial_masthead_html(
    *,
    lang: str = "zh",
    zh_href: str,
    en_href: str,
    sections: Sequence[tuple[str, str]] = (),
    home_href: str = "",
    notes_href: str = "",
) -> str:
    """
    Return canonical `juanli.me` `.site-mast` bar matching `/notes/` and `Seeing Ecology`:
      Left:  `Juan Li · 图解笔记 Visual Notes` (ZH) / `Juan Li · Visual Notes` (EN)
      Right: clean section jump links (no `↓` clutter) + `| EN / 中` reciprocal language switcher.
    """
    if lang == "en":
        hh = home_href or "/"
        nh = notes_href or "/notes/"
        prod_lbl = "Visual Notes"
        nav_aria = "Section links and language switcher"
        lang_aria = "Language"
        lang_html = (
            f'<span class="sm-lang" role="group" aria-label="{lang_aria}">'
            f'<a href="{esc(en_href)}" hreflang="en" lang="en" class="curr" aria-current="true">EN</a>'
            '<span class="sm-sl" aria-hidden="true">/</span>'
            f'<a href="{esc(zh_href)}" hreflang="zh-Hans" lang="zh-Hans">中</a>'
            "</span>"
        )
    else:
        hh = home_href or "/zh/"
        nh = notes_href or "/zh/notes/"
        prod_lbl = "图解笔记 Visual Notes"
        nav_aria = "本页导览与语言切换"
        lang_aria = "语言"
        lang_html = (
            f'<span class="sm-lang" role="group" aria-label="{lang_aria}">'
            f'<a href="{esc(en_href)}" hreflang="en" lang="en">EN</a>'
            '<span class="sm-sl" aria-hidden="true">/</span>'
            f'<a href="{esc(zh_href)}" hreflang="zh-Hans" lang="zh-Hans" class="curr" aria-current="true">中</a>'
            "</span>"
        )
    sec_links = "".join(f'<a href="#{esc(sec_id.lstrip("#"))}">{esc(lbl)}</a>' for sec_id, lbl in sections)
    return (
        '<div class="site-mast">'
        '<div class="sm-brand">'
        f'<a href="{esc(hh)}">Juan Li</a>'
        '<span class="sm-dot" aria-hidden="true">·</span>'
        f'<a class="sm-prod" href="{esc(nh)}">{prod_lbl}</a>'
        "</div>"
        f'<nav class="sm-nav" aria-label="{nav_aria}">'
        f"{sec_links}{lang_html}"
        "</nav>"
        "</div>"
    )


def editorial_footer_html(
    *,
    reviewed: bool = False,
    lang: str = "zh",
    attribution: str = "",
    updated: str = "",
    cite_as: str = "",
    home_href: str = "",
    notes_href: str = "",
    extra_note: str = "",
) -> str:
    """Return canonical two-row `juanli.me` footer with 14° snow-leopard paw and `>=14px` AI disclosure."""
    issue_url = "https://github.com/sahmoli/seeing-ecology/issues/new"
    if lang == "en":
        default_notes, default_home = "/notes/", "/"
        notes_lbl, home_lbl = "Visual Notes", "Home"
        ai_line = (
            "Prepared and visualized with AI assistance; reviewed by Juan Li. Errors may remain. "
            f'<a href="{issue_url}" target="_blank" rel="noopener">Suggest a correction</a>'
            if reviewed
            else "AI-assisted draft (pending human review) — private preview only."
        )
    else:
        default_notes, default_home = "/zh/notes/", "/zh/"
        notes_lbl, home_lbl = "图解笔记", "主页"
        ai_line = (
            "AI 辅助整理与可视化制作，经李娟核校，仍可能存有疏漏。"
            f'<a href="{issue_url}" target="_blank" rel="noopener">欢迎指正</a>'
            if reviewed
            else "AI 辅助整理与可视化草稿（待人工核校），仅供内部预览。"
        )
    nh = notes_href or default_notes
    hh = home_href or default_home
    prefix = f"{html.escape(extra_note)} · " if extra_note else ""
    row1 = (
        '<div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px 20px">'
        '<span style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap">'
        f'© 2026 Juan Li {PAW_SVG} · <a href="{html.escape(nh)}">{notes_lbl}</a> · <a href="{html.escape(hh)}">{home_lbl}</a>'
        "</span>"
        f'<span style="color:var(--ink2)">{prefix}{ai_line}</span>'
        "</div>"
    )
    sub_parts = []
    if attribution:
        sub_parts.append(html.escape(attribution))
    if updated:
        u = html.escape(updated)
        lbl_u = "Last updated" if lang == "en" else "最后更新"
        sub_parts.append(f'{lbl_u} <time datetime="{u}">{u}</time>')
    if cite_as:
        lbl_c = "Cite as:" if lang == "en" else "引用格式："
        sub_parts.append(f"{lbl_c} {html.escape(cite_as)}")
    row2 = (
        f'<p style="margin-top:8px;font-size:14px;line-height:1.62;color:var(--ink3)">{" · ".join(sub_parts)}</p>'
        if sub_parts
        else ""
    )
    return (
        '<footer style="margin-top:42px;padding:16px 0 32px;border-top:1px solid var(--rule);'
        'font-size:14px;color:var(--ink3)">'
        f"{row1}{row2}"
        "</footer>"
    )


# ---------------------------------------------------------------------------
# 3. Topology-Agnostic Mathematical Scales & Collision-Free SVG Primitives
# ---------------------------------------------------------------------------

def esc(val: object) -> str:
    """HTML/SVG-safe string escape."""
    return html.escape(str(val), quote=True)


def sm(t: float) -> float:
    """Clamped cubic Hermite smoothstep on [0, 1]: zero-overshoot, zero-kink transition."""
    u = 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else t)
    return u * u * (3.0 - 2.0 * u)


def lerp(a: float, b: float, t: float) -> float:
    """Linear interpolation between `a` and `b`."""
    return a + (b - a) * t


def lin_scale(d0: float, d1: float, r0: float, r1: float) -> Callable[[float], float]:
    """Return a linear scale mapping domain `[d0, d1]` onto SVG pixel range `[r0, r1]`."""
    span = d1 - d0
    if span == 0:
        raise ValueError("lin_scale domain span cannot be zero.")
    return lambda v: r0 + ((v - d0) / span) * (r1 - r0)


def piecewise_scale(breaks: Sequence[tuple[float, float]]) -> Callable[[float], float]:
    """
    Return a piecewise-linear scale from ordered `(domain_val, pixel_pos)` breakpoints.
    Ideal when magnifying dense regimes while preserving explicit calibrated ticks.
    """
    if len(breaks) < 2:
        raise ValueError("piecewise_scale requires at least 2 (domain, pixel) breakpoints.")
    pts = list(breaks)

    def _map(v: float) -> float:
        if (pts[1][0] > pts[0][0] and v <= pts[0][0]) or (pts[1][0] < pts[0][0] and v >= pts[0][0]):
            d0, p0 = pts[0]
            d1, p1 = pts[1]
            return p0 + ((v - d0) / (d1 - d0)) * (p1 - p0)
        for (d0, p0), (d1, p1) in zip(pts[:-1], pts[1:]):
            if (d0 <= v <= d1) or (d1 <= v <= d0):
                return p0 + ((v - d0) / (d1 - d0)) * (p1 - p0)
        (d0, p0), (d1, p1) = pts[-2], pts[-1]
        return p0 + ((v - d0) / (d1 - d0)) * (p1 - p0)

    return _map


def smooth_curve_d(points: Sequence[tuple[float, float]], samples_per_seg: int = 16) -> str:
    """Generate a smooth, overshoot-free Hermite `<path d>` across `(x, y)` waypoints."""
    if len(points) < 2:
        raise ValueError("smooth_curve_d requires at least 2 points.")
    coords: list[str] = []
    n_seg = len(points) - 1
    steps = max(2, int(samples_per_seg))
    for idx, ((x0, y0), (x1, y1)) in enumerate(zip(points[:-1], points[1:])):
        end_k = steps + 1 if idx == n_seg - 1 else steps
        for k in range(end_k):
            t = k / steps
            x = lerp(x0, x1, t)
            y = lerp(y0, y1, sm(t))
            coords.append(f"{'M' if not coords else 'L'}{x:.1f},{y:.1f}")
    return " ".join(coords)


def ribbon_d(keyframes: Sequence[tuple[float, float, float]], step: float = 3.0) -> str:
    """
    Generate a closed variable-width `<path d>` from `(x, y_center, thickness)` keyframes.
    Useful for width-conserving flows, confidence/uncertainty bands, or capacity envelopes.
    """
    if len(keyframes) < 2:
        raise ValueError("ribbon_d requires at least 2 (x, y_center, thickness) keyframes.")
    upper: list[tuple[float, float]] = []
    lower: list[tuple[float, float]] = []
    n_seg = len(keyframes) - 1
    for idx, ((x0, y0, w0), (x1, y1, w1)) in enumerate(zip(keyframes[:-1], keyframes[1:])):
        n = max(2, int(math.ceil(abs(x1 - x0) / max(0.5, step))))
        end_k = n + 1 if idx == n_seg - 1 else n
        for k in range(end_k):
            t = k / n
            s = sm(t)
            x = lerp(x0, x1, t)
            yc = lerp(y0, y1, s)
            hw = max(0.0, lerp(w0, w1, s)) * 0.5
            upper.append((x, yc - hw))
            lower.append((x, yc + hw))
    parts = [f"M{upper[0][0]:.1f},{upper[0][1]:.1f}"]
    parts.extend(f"L{x:.1f},{y:.1f}" for x, y in upper[1:])
    parts.extend(f"L{x:.1f},{y:.1f}" for x, y in reversed(lower))
    parts.append("Z")
    return " ".join(parts)


def ribbon_edge_d(
    keyframes: Sequence[tuple[float, float, float]],
    side: str = "top",
    step: float = 3.0,
) -> str:
    """Return the `top` or `bottom` boundary `<path d>` of a `ribbon_d` envelope."""
    sign = -0.5 if side == "top" else 0.5
    pts: list[str] = []
    n_seg = len(keyframes) - 1
    for idx, ((x0, y0, w0), (x1, y1, w1)) in enumerate(zip(keyframes[:-1], keyframes[1:])):
        n = max(2, int(math.ceil(abs(x1 - x0) / max(0.5, step))))
        end_k = n + 1 if idx == n_seg - 1 else n
        for k in range(end_k):
            t = k / n
            s = sm(t)
            x = lerp(x0, x1, t)
            y = lerp(y0, y1, s) + sign * max(0.0, lerp(w0, w1, s))
            pts.append(f"{'M' if not pts else 'L'}{x:.1f},{y:.1f}")
    return " ".join(pts)


def broken_hline(
    x1: float,
    x2: float,
    y: float,
    gap_cx: float,
    gap_half_w: float,
    *,
    stroke: str = "#6E655E",
    stroke_w: float = 1.1,
    tick_h: float = 4.0,
) -> str:
    """
    Emit a horizontal SVG span/bracket `[x1, x2]` at `y` with end ticks and a clean gap
    `[gap_cx - gap_half_w, gap_cx + gap_half_w]` so lines NEVER slice through centered labels.
    """
    lo, hi = (x1, x2) if x1 <= x2 else (x2, x1)
    gl = max(lo, gap_cx - abs(gap_half_w))
    gr = min(hi, gap_cx + abs(gap_half_w))
    segs = [
        f'<line x1="{lo:.1f}" y1="{y - tick_h:.1f}" x2="{lo:.1f}" y2="{y + tick_h:.1f}" stroke="{stroke}" stroke-width="{stroke_w}"/>',
        f'<line x1="{hi:.1f}" y1="{y - tick_h:.1f}" x2="{hi:.1f}" y2="{y + tick_h:.1f}" stroke="{stroke}" stroke-width="{stroke_w}"/>',
    ]
    if gl - lo > 1.5:
        segs.append(f'<line x1="{lo:.1f}" y1="{y:.1f}" x2="{gl:.1f}" y2="{y:.1f}" stroke="{stroke}" stroke-width="{stroke_w}"/>')
    if hi - gr > 1.5:
        segs.append(f'<line x1="{gr:.1f}" y1="{y:.1f}" x2="{hi:.1f}" y2="{y:.1f}" stroke="{stroke}" stroke-width="{stroke_w}"/>')
    return "".join(segs)


def svg_halo_text(
    x: float,
    y: float,
    text: str,
    *,
    size: float = 13.0,
    fill: str = "#2E2926",
    anchor: str = "start",
    mono: bool = False,
    cls: str = "halo",
    extra_attrs: str = "",
) -> str:
    """Emit an SVG `<text>` node (`>=12px` floor enforced) with `.halo` W3 Bone stroke protection."""
    fs = max(12.0, float(size))
    classes = " ".join(c for c in (cls, "mono" if mono else "") if c)
    cls_attr = f' class="{classes}"' if classes else ""
    extra = f" {extra_attrs.strip()}" if extra_attrs.strip() else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{fs:g}" fill="{fill}" '
        f'text-anchor="{anchor}"{cls_attr}{extra}>{esc(text)}</text>'
    )
