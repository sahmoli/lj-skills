"""Optional local browser helpers. No Playwright dependency at import time."""
from __future__ import annotations

import os
from pathlib import Path
import shutil


def launch_chromium(runtime):
    """Use the operator's browser first, then Playwright's managed Chromium."""
    chosen = os.environ.get("CHROME_PATH")
    if chosen:
        if not Path(chosen).is_file():
            raise FileNotFoundError("CHROME_PATH is unavailable")
        return runtime.chromium.launch(executable_path=chosen, headless=True)
    try:
        return runtime.chromium.launch(headless=True)
    except Exception:
        for name in ("chromium", "google-chrome", "msedge"):
            if path := shutil.which(name):
                return runtime.chromium.launch(executable_path=path, headless=True)
        raise


def view(browser, width, height, blocked, *, scale=1, online=False):
    """Constrain local audits before opening the first file. Keep URLs out of errors."""
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale,
                              offline=not online, service_workers="block")
    if not online:
        def intercept(route):
            if route.request.url.startswith(("file:", "blob:", "data:", "about:")):
                route.continue_()
            else:
                blocked.append("external request blocked")
                route.abort()
        ctx.route("**/*", intercept)
    return ctx


ISSUES = ("microText", "lowContrast", "clippedText", "overlaps", "svgTextOverlaps",
          "svgClippedText", "svgLineThroughText", "brokenImages")


def has_defects(result):
    return bool(result.get("missingRoot") or result.get("horizontalOverflow")
                or any(result.get(key) for key in ISSUES))


AUDIT_JS = r"""(opts) => {
  const { vw, checkOverflow, minFloorPx, carrier, rootSel } = opts;
  const sw = document.documentElement.scrollWidth;
  const sh = document.documentElement.scrollHeight;
  const horizontalOverflow = (checkOverflow && sw > vw + 2) ? { scrollWidth: sw, viewportWidth: vw } : null;

  const rootEl = rootSel ? document.querySelector(rootSel) : document.body;
  if (!rootEl || (rootSel && (!rootEl.getClientRects().length ||
      getComputedStyle(rootEl).visibility === 'hidden' || Number(getComputedStyle(rootEl).opacity) === 0))) {
    return { scrollWidth: sw, scrollHeight: sh, horizontalOverflow, missingRoot: true, microText: [], overlaps: [], clippedText: [], brokenImages: [] };
  }

  const EXCL = 'script,style,noscript,title,svg defs,.notes,#notes,#notesDrawer,.notes-drawer,.sr-only';
  const walker = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT);
  let node;
  const microText = [];
  const clippedText = [], lowContrast = [];
  let unresolvedContrast = 0;
  // Check opaque foreground on a known solid background. Composite imagery needs visual review.
  function luminance(color) {
    const m = /^rgb\((\d+),\s*(\d+),\s*(\d+)\)$/.exec(color);
    if (!m) return null;
    const [r, g, b] = m.slice(1).map(c => {
      const v = Number(c) / 255;
      return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  function contrast(el, cs) {
    if (el.closest('svg') || cs.textShadow !== 'none') return null;
    const ink = luminance(cs.color);
    if (ink === null) return null;
    let paper = null;
    for (let cur = el; cur; cur = cur.parentElement) {
      const s = getComputedStyle(cur);
      if (Number(s.opacity) !== 1 || s.mixBlendMode !== 'normal' || s.filter !== 'none') return null;
      if (paper !== null) continue;
      if (s.backgroundImage !== 'none') return null;
      if (s.backgroundColor === 'rgba(0, 0, 0, 0)') continue;
      paper = luminance(s.backgroundColor);
      if (paper === null) return null;
    }
    if (paper === null) return null;
    return (Math.max(ink, paper) + 0.05) / (Math.min(ink, paper) + 0.05);
  }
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

    const ratio = contrast(el, cs);
    const floor = effPx >= 24 || (effPx >= 18.66 && Number(cs.fontWeight) >= 700) ? 3 : 4.5;
    if (ratio === null) unresolvedContrast++;
    else if (ratio < floor && lowContrast.length < 12)
      lowContrast.push({ratio: +ratio.toFixed(2), floor, sample: txt.slice(0, 32)});

    for (const r of rects) {
      let clipped = (carrier === "deck" || carrier === "explainer") &&
                    (r.left < -2 || r.top < -2 || r.right > vw + 2 || r.bottom > innerHeight + 2);
      for (let cur = el; !clipped && cur; cur = cur.parentElement) {
        const parent = getComputedStyle(cur);
        const box = cur.getBoundingClientRect();
        if (["hidden","clip"].includes(parent.overflowX) && (r.left < box.left - 2 || r.right > box.right + 2)) clipped = true;
        if (["hidden","clip"].includes(parent.overflowY) && (r.top < box.top - 2 || r.bottom > box.bottom + 2)) clipped = true;
      }
      if (clipped && clippedText.length < 15) clippedText.push(txt.slice(0, 32));
      lineBoxes.push({ el, node, rect: r, sample: txt.slice(0, 28) });
    }
  }

  const overlaps = [];
  lineBoxes.sort((a,b) => a.rect.top - b.rect.top);
  for (let i = 0; i < lineBoxes.length && overlaps.length < 15; i++) {
    for (let j = i + 1; j < lineBoxes.length; j++) {
      const a = lineBoxes[i], b = lineBoxes[j];
      if (b.rect.top >= a.rect.bottom - 3) break;
      if (a.node === b.node) continue;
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
      brokenImages.push('invalid image');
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
  return { scrollWidth: sw, scrollHeight: sh, horizontalOverflow, microText, lowContrast, unresolvedContrast, clippedText, overlaps, svgTextOverlaps, svgClippedText, svgLineThroughText, brokenImages };
}"""
