#!/usr/bin/env python3
"""
pack_standalone.py — Deterministic single-file offline HTML packer for lj-deck v3.0.

Authors write clean modular HTML/CSS/JS (small tokens, easy to edit and diff);
pack_standalone.py compiles the final classroom-ready standalone offline HTML by:
  1. Inlining local <link rel="stylesheet"> and <script src="..."> files.
  2. Resolving <meta name="jl-plugins" content="gsap,flip,morph,draw,motionpath,customease">
     and inlining ONLY the declared GSAP 3.15.1 minified plugins from assets/vendor/,
     preserving the official GreenSock Standard "No Charge" license banner.
  3. Resolving <meta name="jl-fonts" content="en|zh|both|none"> and inlining verified
     local base64 @font-face bundles (never flooding the LLM prompt with base64).
  4. Auditing the output for zero external http(s) runtime dependencies and reporting
     exact uncompressed byte counts (enforcing <= 4,500,000 bytes under --lite).

Usage:
  python pack_standalone.py src/deck.html -o dist/deck_standalone.html [--lite] [--inline-media]
"""
from __future__ import annotations

import argparse
import base64
import mimetypes
import os
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
STUDIO_ROOT = Path(os.environ["LJ_STUDIO_BRAND_DIR"]) if os.environ.get("LJ_STUDIO_BRAND_DIR") else SKILL_ROOT
VENDOR_DIR = STUDIO_ROOT / "assets" / "vendor"
STARTER_DIR = STUDIO_ROOT / "assets" / "starter"


PLUGIN_MAP = {
    "gsap": "gsap.min.js",
    "core": "gsap.min.js",
    "flip": "Flip.min.js",
    "morph": "MorphSVGPlugin.min.js",
    "morphsvg": "MorphSVGPlugin.min.js",
    "draw": "DrawSVGPlugin.min.js",
    "drawsvg": "DrawSVGPlugin.min.js",
    "motionpath": "MotionPathPlugin.min.js",
    "customease": "CustomEase.min.js",
}

DEFAULT_EN_FONT_SOURCES = [STUDIO_ROOT / "fonts" / "courseware-en.css"]
DEFAULT_ZH_FONT_SOURCES = [STUDIO_ROOT / "fonts" / "courseware-zh.css"]

LITE_LIMIT_BYTES = 4_500_000


def _extract_font_faces(path: Path) -> str:
    txt = path.read_text(encoding="utf-8", errors="ignore")
    blocks = re.findall(r"@font-face\s*\{[^}]+\}", txt, flags=re.I | re.S)
    return "\n".join(blocks)


def _load_fonts(mode: str, en_override: str | None, zh_override: str | None) -> tuple[str, list[str]]:
    mode = (mode or "en").strip().lower()
    if mode == "none":
        return "", []
    css_parts: list[str] = []
    sources: list[str] = []

    if mode in ("en", "both"):
        cands = ([Path(en_override)] if en_override else []) + DEFAULT_EN_FONT_SOURCES
        found = False
        for c in cands:
            if c.is_file():
                ff = _extract_font_faces(c)
                if ff:
                    css_parts.append(f"/* Bundled EN Deck Fonts from {c.name} */\n" + ff)
                    sources.append(str(c))
                    found = True
                    break
        if not found:
            print("[WARN] Could not locate local EN base64 font bundle; system fallbacks will be used.", file=sys.stderr)

    if mode in ("zh", "both"):
        cands = ([Path(zh_override)] if zh_override else []) + DEFAULT_ZH_FONT_SOURCES
        found = False
        for c in cands:
            if c.is_file():
                ff = _extract_font_faces(c)
                if ff:
                    css_parts.append(f"/* Bundled ZH WenKai Fonts from {c.name} */\n" + ff)
                    sources.append(str(c))
                    found = True
                    break
        if not found:
            print("[WARN] Could not locate local ZH base64 font bundle; system CJK fallbacks will be used.", file=sys.stderr)

    return "\n\n".join(css_parts), sources


def _resolve_local_asset(base_dir: Path, ref: str) -> Path | None:
    clean = ref.split("?")[0].split("#")[0].strip()
    if not clean or clean.startswith(("http://", "https://", "//", "data:")):
        return None
    for cand in (base_dir / clean, STARTER_DIR / Path(clean).name, VENDOR_DIR / Path(clean).name):
        if cand.is_file():
            return cand.resolve()
    return None


def _read_meta(html: str, name: str) -> str | None:
    m = re.search(
        rf'<meta\s+[^>]*name=["\']{re.escape(name)}["\'][^>]*content=["\']([^"\']*)["\']',
        html,
        flags=re.I,
    )
    if m:
        return m.group(1)
    m2 = re.search(
        rf'<meta\s+[^>]*content=["\']([^"\']*)["\'][^>]*name=["\']{re.escape(name)}["\']',
        html,
        flags=re.I,
    )
    return m2.group(1) if m2 else None


def pack(src_path: Path, out_path: Path, inline_media: bool, lite: bool, en_font: str | None, zh_font: str | None) -> int:
    html = src_path.read_text(encoding="utf-8")
    base_dir = src_path.parent
    stats = {"fonts": 0, "vendor_js": 0, "styles": 0, "scripts": 0, "media": 0}
    inlined_vendor_files: set[str] = set()

    # 1. Inline local <link rel="stylesheet" href="...">
    def repl_link(m: re.Match[str]) -> str:
        tag = m.group(0)
        hm = re.search(r'href=["\']([^"\']+)["\']', tag, flags=re.I)
        if not hm:
            return tag
        p = _resolve_local_asset(base_dir, hm.group(1))
        if not p:
            return tag
        css = p.read_text(encoding="utf-8")
        stats["styles"] += len(css.encode("utf-8"))
        sid = ' id="jl-engine-css"' if p.name == "jl-engine.css" else ""
        return f"<style{sid}>\n/* Inlined: {p.name} */\n{css}\n</style>"

    html = re.sub(r'<link\s+[^>]*rel=["\']stylesheet["\'][^>]*>', repl_link, html, flags=re.I)

    # 2. Inline local <script src="..."></script>
    def repl_script(m: re.Match[str]) -> str:
        attrs = m.group(1)
        sm = re.search(r'src=["\']([^"\']+)["\']', attrs, flags=re.I)
        if not sm:
            return m.group(0)
        p = _resolve_local_asset(base_dir, sm.group(1))
        if not p:
            return m.group(0)
        js = p.read_text(encoding="utf-8")
        if p.parent == VENDOR_DIR.resolve():
            inlined_vendor_files.add(p.name)
            stats["vendor_js"] += len(js.encode("utf-8"))
        else:
            stats["scripts"] += len(js.encode("utf-8"))
        sid = ' id="jl-engine-js"' if p.name == "jl-engine.js" else ""
        return f"<script{sid}>\n/* Inlined: {p.name} */\n{js}\n</script>"

    html = re.sub(r"<script(\s+[^>]*src=[^>]*)>\s*</script>", repl_script, html, flags=re.I)

    # 3. Resolve <meta name="jl-plugins" content="..."> for on-demand GSAP inlining
    plugins_meta = _read_meta(html, "jl-plugins")
    if plugins_meta:
        requested = [tok.strip().lower() for tok in plugins_meta.split(",") if tok.strip()]
        ordered_files: list[str] = []
        if requested and "gsap.min.js" not in inlined_vendor_files:
            ordered_files.append("gsap.min.js")
        for tok in requested:
            fname = PLUGIN_MAP.get(tok)
            if not fname:
                print(f"[ERROR] Unknown jl-plugins token: {tok}", file=sys.stderr)
                return 2
            if fname not in ordered_files and fname not in inlined_vendor_files:
                ordered_files.append(fname)
        if ordered_files:
            banner = "/* GSAP 3.15.1 — GreenSock Standard 'No Charge' License: https://gsap.com/standard-license */"
            chunks = [banner]
            for fname in ordered_files:
                vp = VENDOR_DIR / fname
                if not vp.is_file():
                    print(f"[ERROR] Vendored plugin missing: {vp}", file=sys.stderr)
                    return 2
                raw = vp.read_text(encoding="utf-8")
                stats["vendor_js"] += len(raw.encode("utf-8"))
                chunks.append(raw)
            vendor_block = "<script id=\"jl-vendor-gsap\">\n" + "\n".join(chunks) + "\n</script>\n"
            # Insert right before jl-engine-js or before </body>
            if '<script id="jl-engine-js">' in html:
                html = html.replace('<script id="jl-engine-js">', vendor_block + '<script id="jl-engine-js">', 1)
            else:
                html = html.replace("</body>", vendor_block + "</body>", 1)

    # 4. Resolve <meta name="jl-fonts" content="en|zh|both|none">
    fonts_mode = _read_meta(html, "jl-fonts") or "en"
    font_css, font_srcs = _load_fonts(fonts_mode, en_font, zh_font)
    if font_css:
        stats["fonts"] = len(font_css.encode("utf-8"))
        font_block = f'<style id="jl-fonts-css">\n{font_css}\n</style>\n'
        if '<style id="jl-engine-css">' in html:
            html = html.replace('<style id="jl-engine-css">', font_block + '<style id="jl-engine-css">', 1)
        else:
            html = html.replace("</head>", font_block + "</head>", 1)

    # 5. Optional local image inlining
    if inline_media:
        def repl_img(m: re.Match[str]) -> str:
            attr, q, ref = m.group(1), m.group(2), m.group(3)
            p = _resolve_local_asset(base_dir, ref)
            if not p or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif"):
                return m.group(0)
            mime, _ = mimetypes.guess_type(str(p))
            mime = mime or "application/octet-stream"
            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
            stats["media"] += len(b64)
            return f"{attr}={q}data:{mime};base64,{b64}{q}"

        html = re.sub(r'(\b(?:src|href))=(["\'])([^"\']+)\2', repl_img, html, flags=re.I)

    # 6. Check external runtime dependencies (ignore comments / license URLs)
    ext_refs = re.findall(r'<(?:script|link|img)[^>]+(?:src|href)=["\'](https?://[^"\']+|//[^"\']+)["\']', html, flags=re.I)
    if ext_refs:
        print(f"[FAIL] Packed file still contains external runtime URLs: {ext_refs[:5]}", file=sys.stderr)
        return 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_bytes = html.encode("utf-8")
    out_path.write_bytes(out_bytes)

    total = len(out_bytes)
    print(f"Packed: {out_path}")
    print(f"  Total bytes : {total:,} bytes ({total / 1024:.1f} KiB / {total / 1_000_000:.2f} MB)")
    print(f"  Breakdown   : fonts={stats['fonts']//1024} KiB, vendor_js={stats['vendor_js']//1024} KiB, "
          f"styles={stats['styles']//1024} KiB, scripts={stats['scripts']//1024} KiB, media={stats['media']//1024} KiB")
    if font_srcs:
        print(f"  Font sources: {', '.join(font_srcs)}")
    if lite and total > LITE_LIMIT_BYTES:
        print(f"[FAIL] Exceeds lite budget: {total:,} > {LITE_LIMIT_BYTES:,} bytes", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", help="Source modular deck HTML")
    ap.add_argument("-o", "--output", required=True, help="Output standalone offline HTML path")
    ap.add_argument("--inline-media", action="store_true", help="Base64-inline local img/svg image references")
    ap.add_argument("--lite", action="store_true", help="Enforce <= 4,500,000 byte lite budget")
    ap.add_argument("--fonts-en", default=None, help="Override local EN base64 font CSS/HTML source")
    ap.add_argument("--fonts-zh", default=None, help="Override local ZH base64 font CSS source")
    args = ap.parse_args()

    src = Path(args.source).resolve()
    if not src.is_file():
        print(f"[ERROR] Source file not found: {src}", file=sys.stderr)
        return 2
    return pack(src, Path(args.output).resolve(), args.inline_media, args.lite, args.fonts_en, args.fonts_zh)


if __name__ == "__main__":
    sys.exit(main())
