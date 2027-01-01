#!/usr/bin/env python3
"""
Render a document and inspect text geometry at target sizes.
Supports --carrier {auto,web,card,deck,explainer,poster}:
  - web / card : 1440x900 (top + multi-scroll slices + bottom footer, merging overflow & defects) + 390x844 mobile
  - deck       : 1280x720 stage (>=17.5px floor), auditing EVERY slide and screenshotting first/mid/last (or --all-slides)
  - explainer  : 1600x900 stage (>=22px floor)
  - poster     : 1440x2400 print-aspect stage (>=12px floor)
Uses composed 2D DOMMatrix / getScreenCTM() for exact effective font-size, per-line Range.getClientRects()
with static-flow-only inline block exemption for accurate text collision detection, and tracks pageerror,
failed asset requests, HTTP >= 400 responses, and broken <img> tags.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

CARRIERS = ("auto", "web", "card", "deck", "explainer", "poster")


sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.browser import AUDIT_JS, ISSUES, has_defects, launch_chromium, view
from _lj.chart_geometry import inspect_page
from _lj.store import create_once, report_conflicts
from _lj.policy import boundary, external_args, require_external


class _QuickCarrierHTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._raw: str | None = None
        self.meta_carrier: str | None = None
        self.has_jl: bool = False
        self.slide_secs: int = 0
        self.has_notes: bool = False
        self.styles: list[str] = []
        self.inline_styles: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        amap = {k.lower(): (v or "") for k, v in attrs if k}
        cls = set(amap.get("class", "").split())
        if t == "meta" and amap.get("name", "").strip().lower() == "jl-carrier":
            val = amap.get("content", "").strip().lower()
            if val in ("web", "card", "deck", "explainer", "poster") and self.meta_carrier is None:
                self.meta_carrier = val
        if amap.get("id", "").strip() in ("jl-engine-js", "jl-engine-css"):
            self.has_jl = True
        if t == "section" and "slide" in cls:
            self.slide_secs += 1
        if t == "aside" and "notes" in cls:
            self.has_notes = True
        if "style" in amap and amap["style"].strip():
            self.inline_styles.append(amap["style"])
        if t in ("script", "style"):
            self._raw = t

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self._raw = None

    def handle_endtag(self, tag: str) -> None:
        if self._raw == tag.lower():
            self._raw = None

    def handle_data(self, data: str) -> None:
        if self._raw == "style":
            self.styles.append(data)
        elif self._raw == "script":
            self.scripts.append(data)


def _detect_local_carrier(target: str, requested: str) -> str:
    if requested != "auto":
        return requested
    if target.startswith(("http://", "https://")):
        return "web"
    p = Path(target)
    if not p.is_file():
        return "web"
    text = p.read_text(encoding="utf-8", errors="replace")[:600_000]
    qc = _QuickCarrierHTML()
    qc.feed(text)
    qc.close()
    if qc.meta_carrier:
        return qc.meta_carrier
    norm = str(p.resolve()).replace("\\", "/").lower()
    has_jl_js = bool(re.search(r"\bwindow\.JL\b|\bJL\.go\s*\(", "\n".join(qc.scripts)[:300_000]))
    if qc.has_jl or has_jl_js or p.name.upper().startswith(("ENV117_", "ENV204_")) or (qc.slide_secs >= 2 and qc.has_notes):
        return "deck"
    css_raw = re.sub(r"/\*.*?\*/", " ", "\n".join(qc.styles)[:300_000], flags=re.S)
    if re.search(r"@page\b[^{]*\{[^}]*\d(?:\.\d+)?\s*(?:mm|cm|in)\b", css_raw, re.I) or "lab-poster" in norm or "poster-review" in norm:
        return "poster"
    css_all = css_raw + "\n" + "\n".join(qc.inline_styles)[:80_000]
    if "eplainer video" in norm or (re.search(r"width\s*:\s*1600px", css_all, re.I) and re.search(r"height\s*:\s*900px", css_all, re.I)):
        return "explainer"
    if "seeing-ecology" in norm:
        return "card"
    return "web"


def _settle(page, wait_ms: int) -> None:
    try:
        page.evaluate(
            """() => Promise.race([
                (document.fonts ? document.fonts.ready : Promise.resolve()),
                new Promise(r => setTimeout(r, 1200))
            ])"""
        )
    except Exception:
        pass
    page.wait_for_timeout(wait_ms)


def _check_release_dom(page, html_path: Path | None, carrier: str) -> list[str]:
    """Enforce production promotion gates when `--release` is active."""
    import re as _re

    errs: list[str] = []
    if html_path and html_path.is_file() and carrier in ("web", "card"):
        sz = html_path.stat().st_size
        if sz > 307_200:
            errs.append(f"html_size_over_300kb ({sz} B)")

    dom = page.evaluate("""() => {
      const robots = [...document.querySelectorAll('meta[name="robots"]')].map(m => m.content || '');
      const canonical = document.querySelector('link[rel="canonical"]')?.href || '';
      const ogImg = document.querySelector('meta[property="og:image"]')?.content || '';
      const ld = document.querySelector('script[type="application/ld+json"]')?.textContent || '';
      const title = document.title || '';
      const text = document.body ? (document.body.innerText || '') : '';
      const colMissing = [];
      document.querySelectorAll('[data-col]').forEach((el, idx) => {
        if (el instanceof SVGElement) return;
        const ti = el.getAttribute('tabindex');
        const ap = el.getAttribute('aria-pressed');
        if (ti === null || ap === null) colMissing.push(idx);
      });
      return { robots, canonical, ogImg, ld, title, text, colMissing };
    }""")

    if any("noindex" in r.lower() for r in dom["robots"]):
        errs.append("meta_robots_noindex_present")
    for pat, label in [
        (r"待人工核校", "draft_phrase_zh"),
        (r"仅供内部预览", "private_preview_zh"),
        (r"pending human review", "draft_phrase_en"),
        (r"private preview only", "private_preview_en"),
        (r"（v\d+）|\(v\d+\)|·\s*v\d+\b", "version_suffix_present"),
    ]:
        if _re.search(pat, dom["title"] + "\n" + dom["text"], _re.I):
            errs.append(label)
    if not dom["canonical"]:
        errs.append("missing_canonical")
    if not dom["ogImg"]:
        errs.append("missing_og_image")
    if not dom["ld"].strip():
        errs.append("missing_json_ld")
    if dom["colMissing"]:
        errs.append(f"data_col_missing_a11y:{dom['colMissing']}")
    return errs


@boundary
@report_conflicts
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("target", help="Local HTML file path or http(s):// URL")
    ap.add_argument("--out-dir", required=True, help="Directory to write PNG screenshots and render-audit.json")
    ap.add_argument("--carrier", choices=CARRIERS, default="auto", help="Explicit carrier (auto|web|card|deck|explainer|poster)")
    ap.add_argument("--deck", action="store_true", help="Alias for --carrier deck")
    ap.add_argument("--all-slides", action="store_true", help="In deck mode, save PNG screenshots for every slide instead of first/mid/last")
    ap.add_argument("--wait-ms", type=int, default=350, help="Extra settle wait after fonts ready (ms)")
    ap.add_argument("--release", action="store_true", help="Enforce production promotion gates (no noindex/drafts/vN, <=300KB, canonical/og/JSON-LD, [data-col] a11y)")
    external_args(ap)
    args = ap.parse_args()
    remote = args.target.startswith(("https://", "http://"))
    if remote or args.online:
        require_external(args)
    if args.target.startswith("file://") and not args.target.startswith("file:///"):
        ap.error("use a local file path")

    if not args.target.startswith(("http://", "https://", "file://")) and not Path(args.target).is_file():
        print(f"Target file not found: {args.target}", file=sys.stderr)
        return 2

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("UNVERIFIED: Playwright is unavailable", file=sys.stderr)
        return 2

    carrier = "deck" if args.deck else _detect_local_carrier(args.target, args.carrier)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    url = args.target if args.target.startswith(("http://", "https://", "file://")) else Path(args.target).resolve().as_uri()

    report = {"target": "authorized URL" if remote else Path(args.target).name, "carrier": carrier, "screenshots": [], "errors": [], "viewports": {}}

    with sync_playwright() as p:
        browser = launch_chromium(p)
        if carrier == "deck":
            specs = [(1280, 720, "deck-1280x720", True, 17.45)]
        elif carrier == "explainer":
            print(
                "DEPRECATION: '--carrier explainer' in lj-web/scripts/render_audit.py is deprecated; "
                "use 'python lj-explainer/scripts/verify_render.py <file.html>' for dedicated explainer gates.",
                file=sys.stderr,
            )
            specs = [(1600, 900, "explainer-1600x900", True, 21.85)]
        elif carrier == "poster":
            specs = [(1440, 2400, "poster-stage", False, 11.95)]
        else:
            specs = [(1440, 900, "desktop-1440x900", True, 11.95), (390, 844, "mobile-390x844", True, 11.95)]

        for vw, vh, tag, chk_ovf, min_px in specs:
            errs: list[str] = []
            bad_reqs: list[str] = []
            ctx = view(browser, vw, vh, bad_reqs, scale=2, online=args.online)
            page = ctx.new_page()
            page.on("pageerror", lambda _, b=errs: b.append("script error"))
            page.on("requestfailed", lambda _, b=bad_reqs: b.append("failed asset"))
            page.on("response", lambda res, b=bad_reqs: b.append(f"HTTP {res.status}") if res.status >= 400 else None)

            page.goto(url, wait_until="domcontentloaded")
            _settle(page, args.wait_ms)

            if carrier == "deck":
                has_jl = page.evaluate("!!(window.JL && Array.isArray(JL.counts) && typeof JL.go === 'function')")
                total_slides = page.evaluate("Array.isArray(window.JL?.counts) ? JL.counts.length : document.querySelectorAll('section').length")
                if total_slides == 0:
                    errs.append("ZERO_SLIDES")
                    shot_indices: set[int] = set()
                elif args.all_slides:
                    shot_indices = set(range(total_slides))
                else:
                    shot_indices = {0, total_slides // 2, total_slides - 1}

                slide_audits = {}
                for idx in range(total_slides):
                    if has_jl:
                        mx = page.evaluate(f"JL.counts[{idx}]")
                        page.evaluate(f"JL.go({idx}, {mx}, true)")
                        page.evaluate("document.querySelectorAll('.slide.on *').forEach(e=>{e.style.transitionDuration='0s'})")
                        root_sel = ".slide.on"
                    else:
                        page.evaluate(f"document.querySelectorAll('section').forEach((s,k)=>{{s.setAttribute('data-jl-qa-cur', k==={idx}?'1':'0')}})")
                        root_sel = "section[data-jl-qa-cur='1']"

                    if idx in shot_indices:
                        if has_jl:
                            page.wait_for_timeout(80)
                        spng = out_dir / f"{tag}-s{idx+1:02d}.png"
                        create_once(spng, page.screenshot(full_page=False))
                        report["screenshots"].append(str(spng.resolve()))

                    sa = page.evaluate(AUDIT_JS, {"vw": vw, "checkOverflow": (idx == 0 and chk_ovf), "minFloorPx": min_px, "carrier": "deck", "rootSel": root_sel})
                    slide_audits[f"s{idx+1:02d}"] = sa
                    if has_defects(sa):
                        if tag not in report["errors"]:
                            report["errors"].append(tag)
                report["viewports"][tag] = {"slidesChecked": total_slides, "pageErrors": errs, "failedAssets": bad_reqs, "slides": slide_audits}
                if (errs or bad_reqs) and tag not in report["errors"]:
                    report["errors"].append(tag)
            else:
                top_png = out_dir / f"{tag}-top.png"
                create_once(top_png, page.screenshot(full_page=False))
                report["screenshots"].append(str(top_png.resolve()))
                if vw >= 1200:
                    hero_box = page.evaluate("""() => {
                        const s = document.querySelector('.hero-svg');
                        if (!s) return null;
                        const r = s.getBoundingClientRect();
                        return (r.width > 600 && r.height > 200) ? { x: Math.max(0, r.left), y: Math.max(0, r.top), w: r.width, h: r.height } : null;
                    }""")
                    if hero_box:
                        hw = round(hero_box["w"] / 2, 1)
                        hh = min(round(hero_box["h"], 1), float(vh) - round(hero_box["y"], 1))
                        if hw > 100 and hh > 100:
                            zl = out_dir / f"{tag}-hero-zoomL.png"
                            zr = out_dir / f"{tag}-hero-zoomR.png"
                            create_once(zl, page.screenshot(clip={"x": round(hero_box["x"], 1), "y": round(hero_box["y"], 1), "width": hw, "height": hh}))
                            create_once(zr, page.screenshot(clip={"x": round(hero_box["x"] + hw, 1), "y": round(hero_box["y"], 1), "width": hw, "height": hh}))
                            report["screenshots"].extend([str(zl.resolve()), str(zr.resolve())])
                audit = page.evaluate(AUDIT_JS, {"vw": vw, "checkOverflow": chk_ovf, "minFloorPx": min_px, "carrier": carrier, "rootSel": ""})
                if carrier in {"web", "card", "poster"}:
                    audit["chart_geometry"] = inspect_page(page)

                if audit["scrollHeight"] > vh * 1.25:
                    max_y = max(0, audit["scrollHeight"] - vh)
                    step_ys = sorted({min(max_y, vh * k) for k in range(1, 5)} | {max_y})
                    for s_idx, sy in enumerate(step_ys, start=1):
                        if sy <= 0:
                            continue
                        page.evaluate(f"window.scrollTo(0, {sy})")
                        page.wait_for_timeout(160)
                        if s_idx == 1 or sy == max_y:
                            lbl = "below-fold" if s_idx == 1 else "bottom"
                            fold_png = out_dir / f"{tag}-{lbl}.png"
                            create_once(fold_png, page.screenshot(full_page=False))
                            report["screenshots"].append(str(fold_png.resolve()))
                        fold_audit = page.evaluate(AUDIT_JS, {"vw": vw, "checkOverflow": chk_ovf, "minFloorPx": min_px, "carrier": carrier, "rootSel": ""})
                        if fold_audit["horizontalOverflow"]:
                            prev_ovf = audit["horizontalOverflow"]
                            if prev_ovf is None or fold_audit["horizontalOverflow"]["scrollWidth"] > prev_ovf["scrollWidth"]:
                                audit["horizontalOverflow"] = {**fold_audit["horizontalOverflow"], "scrollY": sy}
                        for k in ISSUES:
                            if fold_audit.get(k):
                                existing = {json.dumps(x, sort_keys=True) for x in audit.get(k, [])}
                                for item in fold_audit[k]:
                                    if json.dumps(item, sort_keys=True) not in existing:
                                        audit[k].append(item)

                audit["pageErrors"] = errs
                audit["failedAssets"] = bad_reqs
                if args.release and vw >= 1200:
                    html_path = Path(args.target).resolve() if not args.target.startswith(("http://", "https://", "file://")) else None
                    rel_errs = _check_release_dom(page, html_path, carrier)
                    if rel_errs:
                        report["releaseErrors"] = rel_errs
                        if "release" not in report["errors"]:
                            report["errors"].append("release")
                report["viewports"][tag] = audit
                if (
                    errs
                    or bad_reqs
                    or has_defects(audit)
                ):
                    report["errors"].append(tag)
            ctx.close()

        browser.close()

    incomplete = any(v.get("chart_geometry", {}).get("gaps") for v in report["viewports"].values())
    report["status"] = "failed" if report["errors"] else "unverified" if incomplete else "complete"
    audit_path = out_dir / "render-audit.json"
    create_once(audit_path, json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["errors"] else 2 if incomplete else 0


if __name__ == "__main__":
    sys.exit(main())
