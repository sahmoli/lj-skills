#!/usr/bin/env python3
"""
render_audit.py — Carrier-Aware Screenshot & DOM/Geometry Audit Helper for Antigravity Agents.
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
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

CARRIERS = ("auto", "web", "card", "deck", "explainer", "poster")


def _launch_chromium(p):
    env_chrome = os.environ.get("CHROME_PATH", "")
    if env_chrome and Path(env_chrome).exists():
        return p.chromium.launch(executable_path=env_chrome, args=(["--no-sandbox"] if sys.platform.startswith("linux") else []))
    if sys.platform.startswith("linux") and Path("/usr/bin/google-chrome").exists():
        return p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    try:
        return p.chromium.launch()
    except Exception:
        pf86 = os.environ.get("PROGRAMFILES(X86)", "")
        pf = os.environ.get("PROGRAMFILES", "")
        cands = []
        if pf86:
            cands.append(Path(pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
        if pf:
            cands.append(Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe")
        for c in cands:
            if c.exists():
                return p.chromium.launch(executable_path=str(c))
        raise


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


AUDIT_JS = r"""(opts) => {
  const { vw, checkOverflow, minFloorPx, carrier, rootSel } = opts;
  const sw = document.documentElement.scrollWidth;
  const sh = document.documentElement.scrollHeight;
  const horizontalOverflow = (checkOverflow && sw > vw + 2) ? { scrollWidth: sw, viewportWidth: vw } : null;

  const rootEl = (rootSel && document.querySelector(rootSel)) || document.body;
  if (!rootEl) {
    return { scrollWidth: sw, scrollHeight: sh, horizontalOverflow, microText: [], synthBold: [], overlaps: [], brokenImages: [] };
  }

  const EXCL = 'script,style,noscript,title,svg defs,.notes,#notesDrawer,#rail,#railLab,#railCtl,#jlBadge,.qa-skip,.sr-only,[aria-hidden="true"]';
  const walker = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT);
  let node;
  const microText = [];
  const synthBold = [];
  const lineBoxes = [];

  while ((node = walker.nextNode())) {
    const txt = node.textContent.replace(/\s+/g, ' ').trim();
    if (!txt) continue;
    const el = node.parentElement;
    if (!el || el.closest(EXCL)) continue;
    const closedDetails = el.closest('details:not([open])');
    if (closedDetails && (!el.closest('summary') || el.closest('summary').parentElement !== closedDetails)) continue;

    let hiddenAncestor = false;
    for (let cur = el; cur && cur !== document.body; cur = cur.parentElement) {
      const s = getComputedStyle(cur);
      if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) === 0) { hiddenAncestor = true; break; }
      if (s.overflow === 'hidden' || s.overflowX === 'hidden' || s.overflowY === 'hidden' || s.clip === 'rect(0px, 0px, 0px, 0px)') {
        const cr = cur.getBoundingClientRect();
        if (cr.height < 2 || cr.width < 2) { hiddenAncestor = true; break; }
      }
    }
    if (hiddenAncestor) continue;

    const rg = document.createRange();
    rg.selectNodeContents(node);
    const rects = Array.from(rg.getClientRects()).filter(r => r.width >= 2 && r.height >= 2);
    if (rects.length === 0) continue;

    const cs = getComputedStyle(el);
    const fs = parseFloat(cs.fontSize || '16');
    let effPx = fs;
    if (typeof el.getScreenCTM === 'function') {
      const m = el.getScreenCTM();
      if (m) {
        const sc = Math.min(Math.hypot(m.a, m.b), Math.hypot(m.c, m.d));
        if (sc > 0) effPx = fs * sc;
      }
    } else {
      const chain = [];
      for (let cur = el; cur && cur !== document.documentElement; cur = cur.parentElement) chain.push(cur);
      const mat = new DOMMatrix();
      for (let k = chain.length - 1; k >= 0; k--) {
        const s = getComputedStyle(chain[k]);
        if (s.zoom && s.zoom !== 'normal' && s.zoom !== '1') {
          const z = Math.abs(parseFloat(s.zoom));
          if (z > 0) mat.scaleSelf(z, z);
        }
        if (s.scale && s.scale !== 'none') {
          const sp = s.scale.trim().split(/\s+/).map(v => Math.abs(parseFloat(v))).filter(v => !Number.isNaN(v) && v > 0);
          if (sp.length === 1) mat.scaleSelf(sp[0], sp[0]);
          else if (sp.length >= 2) mat.scaleSelf(sp[0], sp[1]);
        }
        if (s.rotate && s.rotate !== 'none') {
          const ang = parseFloat(s.rotate);
          if (!Number.isNaN(ang)) mat.rotateSelf(ang);
        }
        if (s.transform && s.transform !== 'none') {
          try { mat.multiplySelf(new DOMMatrixReadOnly(s.transform)); } catch (_) {}
        }
      }
      const sc = Math.min(Math.hypot(mat.a, mat.b), Math.hypot(mat.c, mat.d));
      if (sc > 0) effPx = fs * sc;
    }

    let elemFloor = minFloorPx;
    if (carrier === 'deck' && el.closest('.ndot')) elemFloor = Math.min(elemFloor, 14.95);
    if (carrier === 'explainer' && el.closest('#domCap,#ctrlBar,.ctrl')) elemFloor = Math.min(elemFloor, 13.95);

    if (effPx < elemFloor && microText.length < 12) {
      microText.push({ tag: el.tagName.toLowerCase(), px: Math.round(effPx * 10) / 10, sample: txt.slice(0, 36) });
    }

    const ff = cs.fontFamily || '';
    const fw = parseInt(cs.fontWeight || '400', 10);
    if (/WK|WenKai/i.test(ff) && fw > 400 && /[\u4e00-\u9fff]/.test(txt) && synthBold.length < 8) {
      synthBold.push({ tag: el.tagName.toLowerCase(), weight: fw, sample: txt.slice(0, 28) });
    }

    for (const r of rects) {
      lineBoxes.push({ el, node, rect: r, sample: txt.slice(0, 28) });
    }
  }

  function isStaticInlineToBlock(el, blk) {
    for (let cur = el; cur && cur !== blk; cur = cur.parentElement) {
      const s = getComputedStyle(cur);
      if (s.position !== 'static') return false;
      if (s.transform && s.transform !== 'none') return false;
      if (s.scale && s.scale !== 'none') return false;
    }
    return true;
  }

  const overlaps = [];
  for (let i = 0; i < lineBoxes.length; i++) {
    for (let j = i + 1; j < lineBoxes.length; j++) {
      const a = lineBoxes[i], b = lineBoxes[j];
      if (a.node === b.node || a.el === b.el || a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const blockA = a.el.closest('p,li,td,th,h1,h2,h3,h4,figcaption,summary,label,dt,dd');
      const blockB = b.el.closest('p,li,td,th,h1,h2,h3,h4,figcaption,summary,label,dt,dd');
      if (blockA && blockA === blockB && isStaticInlineToBlock(a.el, blockA) && isStaticInlineToBlock(b.el, blockB)) continue;

      const ox = Math.min(a.rect.right, b.rect.right) - Math.max(a.rect.left, b.rect.left);
      const oy = Math.min(a.rect.bottom, b.rect.bottom) - Math.max(a.rect.top, b.rect.top);
      if (ox > 3 && oy > 3 && overlaps.length < 15) {
        overlaps.push({ overlap: `${Math.round(ox)}x${Math.round(oy)}px`, a: a.sample, b: b.sample });
      }
    }
  }

  const brokenImages = [];
  rootEl.querySelectorAll('img').forEach(img => {
    const s = getComputedStyle(img);
    if (s.display !== 'none' && s.visibility !== 'hidden' && img.getAttribute('src') && (!img.complete || img.naturalWidth === 0)) {
      brokenImages.push((img.getAttribute('src') || '').slice(0, 80));
    }
  });

  // Strict SVG <text> vs <text> (>0.5px), solid <line>-through-text, & out-of-SVG-viewport clipping check
  const svgTextOverlaps = [];
  const svgClippedText = [];
  const svgLineThroughText = [];
  rootEl.querySelectorAll('svg').forEach(svg => {
    const ss = getComputedStyle(svg);
    if (ss.display === 'none' || ss.visibility === 'hidden' || Number(ss.opacity) === 0) return;
    const sr = svg.getBoundingClientRect();
    if (sr.width < 4 || sr.height < 4) return;
    const tnodes = Array.from(svg.querySelectorAll('text')).filter(t => {
      if (t.closest('defs,clipPath,mask,pattern')) return false;
      for (let c = t; c && c !== svg; c = c.parentElement) {
        const cs = getComputedStyle(c);
        if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) return false;
      }
      return t.textContent.trim().length > 0;
    }).map(t => {
      const r = t.getBoundingClientRect();
      const tcs = getComputedStyle(t);
      const po = (tcs.paintOrder || '').toLowerCase();
      const sw = parseFloat(tcs.strokeWidth || '0');
      const hasHalo = po.includes('stroke') && tcs.stroke && tcs.stroke !== 'none' && sw >= 2;
      return { el: t, s: t.textContent.trim().slice(0, 32), x: r.left, y: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height, hasHalo };
    }).filter(o => o.w >= 1 && o.h >= 1);

    for (const t of tnodes) {
      if ((t.x < sr.left - 1.5 || t.r > sr.right + 1.5 || t.y < sr.top - 1.5 || t.b > sr.bottom + 1.5) && svgClippedText.length < 10) {
        svgClippedText.push(t.s);
      }
    }
    for (let i = 0; i < tnodes.length; i++) {
      for (let j = i + 1; j < tnodes.length; j++) {
        const a = tnodes[i], c = tnodes[j];
        const ox = Math.min(a.r, c.r) - Math.max(a.x, c.x);
        const oy = Math.min(a.b, c.b) - Math.max(a.y, c.y);
        if (ox > 0.5 && oy > 0.5 && svgTextOverlaps.length < 15) {
          svgTextOverlaps.push({ overlap: `${+ox.toFixed(1)}x${+oy.toFixed(1)}px`, a: a.s, b: c.s });
        }
      }
    }
    Array.from(svg.querySelectorAll('line')).forEach(ln => {
      if (ln.closest('defs,clipPath,mask,pattern')) return;
      let op = 1;
      for (let c = ln; c && c !== svg; c = c.parentElement) {
        const cs = getComputedStyle(c);
        if (cs.display === 'none' || cs.visibility === 'hidden') return;
        op *= parseFloat(cs.opacity || '1');
      }
      const lcs = getComputedStyle(ln);
      if (op <= 0.45 || !lcs.stroke || lcs.stroke === 'none') return;
      if (lcs.strokeDasharray && lcs.strokeDasharray !== 'none') return;
      const lr = ln.getBoundingClientRect();
      const isHoriz = lr.height <= 4 && lr.width >= 18;
      const isVert = lr.width <= 4 && lr.height >= 18;
      if (!isHoriz && !isVert) return;
      for (const t of tnodes) {
        if (t.hasHalo || svgLineThroughText.length >= 12) continue;
        if (isHoriz) {
          const ymid = (lr.top + lr.bottom) * 0.5;
          const ox = Math.min(lr.right, t.r) - Math.max(lr.left, t.x);
          if (ymid > t.y + t.h * 0.22 && ymid < t.b - t.h * 0.22 && ox > Math.min(8, t.w * 0.35)) {
            svgLineThroughText.push({ dir: 'H', text: t.s });
          }
        } else {
          const xmid = (lr.left + lr.right) * 0.5;
          const oy = Math.min(lr.bottom, t.b) - Math.max(lr.top, t.y);
          if (xmid > t.x + t.w * 0.18 && xmid < t.r - t.w * 0.18 && oy > t.h * 0.55) {
            svgLineThroughText.push({ dir: 'V', text: t.s });
          }
        }
      }
    });
  });

  // Inline @font-face 'WK' unicode-range CJK coverage check (catches un-sliced rare CJK glyphs)
  const missingWkGlyphs = [];
  const wkRanges = [];
  Array.from(document.querySelectorAll('style')).forEach(st => {
    const css = st.textContent || '';
    const reFace = /@font-face\s*\{[^}]*font-family\s*:\s*['"]?WK['"]?[^}]*\}/gi;
    let m;
    while ((m = reFace.exec(css)) !== null) {
      const ur = m[0].match(/unicode-range\s*:\s*([^;}]+)/i);
      if (ur) {
        ur[1].split(',').forEach(part => {
          const clean = part.trim().replace(/^U\+/i, '');
          if (!clean) return;
          if (clean.includes('-')) {
            const [a, b] = clean.split('-');
            wkRanges.push([parseInt(a, 16), parseInt(b, 16)]);
          } else {
            const v = parseInt(clean, 16);
            wkRanges.push([v, v]);
          }
        });
      }
    }
  });
  if (wkRanges.length > 0) {
    const inWk = (cp) => {
      for (let k = 0; k < wkRanges.length; k++) {
        if (cp >= wkRanges[k][0] && cp <= wkRanges[k][1]) return true;
      }
      return false;
    };
    const bodyTxt = rootEl.innerText || '';
    const seen = new Set();
    for (const ch of bodyTxt) {
      const cp = ch.codePointAt(0);
      if (cp >= 0x4E00 && cp <= 0x9FFF && !seen.has(cp)) {
        seen.add(cp);
        if (!inWk(cp) && missingWkGlyphs.length < 20) {
          missingWkGlyphs.push(`${ch}(U+${cp.toString(16).toUpperCase()})`);
        }
      }
    }
  }

  return { scrollWidth: sw, scrollHeight: sh, horizontalOverflow, microText, synthBold, overlaps, svgTextOverlaps, svgClippedText, svgLineThroughText, missingWkGlyphs, brokenImages };
}"""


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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("target", help="Local HTML file path or http(s):// URL")
    ap.add_argument("--out-dir", required=True, help="Directory to write PNG screenshots and render-audit.json")
    ap.add_argument("--carrier", choices=CARRIERS, default="auto", help="Explicit carrier (auto|web|card|deck|explainer|poster)")
    ap.add_argument("--deck", action="store_true", help="Alias for --carrier deck")
    ap.add_argument("--all-slides", action="store_true", help="In deck mode, save PNG screenshots for every slide instead of first/mid/last")
    ap.add_argument("--wait-ms", type=int, default=350, help="Extra settle wait after fonts ready (ms)")
    ap.add_argument("--release", action="store_true", help="Enforce production promotion gates (no noindex/drafts/vN, <=300KB, canonical/og/JSON-LD, [data-col] a11y)")
    args = ap.parse_args()

    if not args.target.startswith(("http://", "https://", "file://")) and not Path(args.target).is_file():
        print(f"Target file not found: {args.target}", file=sys.stderr)
        return 2

    from playwright.sync_api import sync_playwright

    carrier = "deck" if args.deck else _detect_local_carrier(args.target, args.carrier)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    url = args.target if args.target.startswith(("http://", "https://", "file://")) else Path(args.target).resolve().as_uri()

    report = {"target": url, "carrier": carrier, "screenshots": [], "errors": [], "viewports": {}}

    with sync_playwright() as p:
        browser = _launch_chromium(p)
        if carrier == "deck":
            specs = [(1280, 720, "deck-1280x720", True, 17.45)]
        elif carrier == "explainer":
            specs = [(1600, 900, "explainer-1600x900", True, 21.85)]
        elif carrier == "poster":
            specs = [(1440, 2400, "poster-stage", False, 11.95)]
        else:
            specs = [(1440, 900, "desktop-1440x900", True, 11.95), (390, 844, "mobile-390x844", True, 11.95)]

        for vw, vh, tag, chk_ovf, min_px in specs:
            ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=2)
            page = ctx.new_page()
            errs: list[str] = []
            bad_reqs: list[str] = []
            page.on("pageerror", lambda e, b=errs: b.append(str(e)))
            page.on("requestfailed", lambda r, b=bad_reqs: b.append(r.url) if r.url.startswith(("file://", "http://127.0.0.1", "http://localhost")) else None)
            page.on("response", lambda res, b=bad_reqs: b.append(f"HTTP {res.status} {res.url}") if res.status >= 400 and res.url.startswith(("http://127.0.0.1", "http://localhost")) else None)

            page.goto(url, wait_until="domcontentloaded")
            _settle(page, args.wait_ms)

            if carrier == "deck":
                has_jl = page.evaluate("!!(window.JL && Array.isArray(JL.counts) && typeof JL.go === 'function')")
                total_slides = page.evaluate("window.JL ? JL.counts.length : document.querySelectorAll('section').length")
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
                        page.screenshot(path=str(spng), full_page=False)
                        report["screenshots"].append(str(spng.resolve()))

                    sa = page.evaluate(AUDIT_JS, {"vw": vw, "checkOverflow": (idx == 0 and chk_ovf), "minFloorPx": min_px, "carrier": "deck", "rootSel": root_sel})
                    slide_audits[f"s{idx+1:02d}"] = sa
                    if sa["horizontalOverflow"] or sa["microText"] or sa["synthBold"] or sa["overlaps"] or sa["brokenImages"]:
                        if tag not in report["errors"]:
                            report["errors"].append(tag)
                report["viewports"][tag] = {"slidesChecked": total_slides, "pageErrors": errs, "failedAssets": bad_reqs, "slides": slide_audits}
                if (errs or bad_reqs) and tag not in report["errors"]:
                    report["errors"].append(tag)
            else:
                top_png = out_dir / f"{tag}-top.png"
                page.screenshot(path=str(top_png), full_page=False)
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
                            page.screenshot(path=str(zl), clip={"x": round(hero_box["x"], 1), "y": round(hero_box["y"], 1), "width": hw, "height": hh})
                            page.screenshot(path=str(zr), clip={"x": round(hero_box["x"] + hw, 1), "y": round(hero_box["y"], 1), "width": hw, "height": hh})
                            report["screenshots"].extend([str(zl.resolve()), str(zr.resolve())])
                audit = page.evaluate(AUDIT_JS, {"vw": vw, "checkOverflow": chk_ovf, "minFloorPx": min_px, "carrier": carrier, "rootSel": ""})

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
                            page.screenshot(path=str(fold_png), full_page=False)
                            report["screenshots"].append(str(fold_png.resolve()))
                        fold_audit = page.evaluate(AUDIT_JS, {"vw": vw, "checkOverflow": chk_ovf, "minFloorPx": min_px, "carrier": carrier, "rootSel": ""})
                        if fold_audit["horizontalOverflow"]:
                            prev_ovf = audit["horizontalOverflow"]
                            if prev_ovf is None or fold_audit["horizontalOverflow"]["scrollWidth"] > prev_ovf["scrollWidth"]:
                                audit["horizontalOverflow"] = {**fold_audit["horizontalOverflow"], "scrollY": sy}
                        for k in ("microText", "synthBold", "overlaps", "svgTextOverlaps", "svgClippedText", "svgLineThroughText", "missingWkGlyphs", "brokenImages"):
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
                    or audit["horizontalOverflow"]
                    or audit["microText"]
                    or audit["synthBold"]
                    or audit["overlaps"]
                    or audit.get("svgTextOverlaps")
                    or audit.get("svgClippedText")
                    or audit.get("svgLineThroughText")
                    or audit.get("missingWkGlyphs")
                    or audit["brokenImages"]
                ):
                    report["errors"].append(tag)
            ctx.close()

        browser.close()

    audit_path = out_dir / "render-audit.json"
    audit_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
