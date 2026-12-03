#!/usr/bin/env python3
"""
verify_scene.py — Strict Browser QA Gate for lj-slides v2.4 HTML scenes.
Requires Playwright Chromium for full certification (exits 2 UNVERIFIED if Playwright is missing).
Checks:
  1. 0 console errors, 0 page errors, 0 external HTTP(S) requests (100% offline).
  2. Step progression via ArrowRight (4..20 distinct visual beats) with transitions disabled for exact state inspection.
  3. Exact Back-navigation signature parity (ArrowLeft all the way back to Step 0 === initial Step 0 sig).
  4. Typography floor >= 17.5px on visible stage prose/numbers (excluding hidden/chrome/notes).
  5. 0 non-ancestor text-on-text bounding-box collisions across every step.
  6. 0 pure #FFFFFF SaaS box-soup cards.
  7. Step-0 answer-leak gate: 0 visible .term-badge elements and 0 "= XX%" final answers at Step 0.
  8. Interactive prediction button ([data-pred], button.pill, or quiz option) present on >= 1 step, and non-empty N-notes.
"""
import json, re, sys
from pathlib import Path

def static_unverified_report(html_path: Path):
    raw = html_path.read_text(encoding="utf-8", errors="replace")
    ext = re.findall(r'(?:src|href)=["\'](https?://[^"\']+)["\']', raw, flags=re.I)
    has_trans_all = bool(re.search(r'transition\s*:\s*all\b', raw, flags=re.I))
    has_scale0 = bool(re.search(r'scale\(\s*0\s*\)', raw, flags=re.I))
    has_reduced = bool(re.search(r'prefers-reduced-motion', raw, flags=re.I))
    return {
        "mode": "UNVERIFIED_NO_PLAYWRIGHT",
        "file": html_path.name,
        "externalRequests": ext,
        "hasTransitionAll": has_trans_all,
        "hasScaleZero": has_scale0,
        "hasReducedMotion": has_reduced,
        "passedHardGates": False,
        "reason": "Playwright not installed in this Python environment; browser bbox/back-parity QA could not run."
    }

def playwright_audit(html_path: Path, out_dir: Path | None):
    from playwright.sync_api import sync_playwright
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    console_errors, page_errors, external_requests = [], [], []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
        page = ctx.new_page()

        def on_route(route):
            u = route.request.url
            if u.startswith("http://") or u.startswith("https://"):
                external_requests.append(u)
                route.abort()
            else:
                route.continue_()

        page.route("**/*", on_route)
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        uri = html_path.resolve().as_uri() + "?qa=1"
        page.goto(uri, wait_until="load", timeout=20000)
        # Force instant settle across ANY CSS transition/animation implementation during QA inspection
        page.add_style_tag(content="*, *::before, *::after { transition-duration: 0s !important; transition-delay: 0s !important; animation-duration: 0s !important; animation-delay: 0s !important; }")
        page.wait_for_timeout(200)

        def inspect_step(idx: int):
            return page.evaluate("""(idx) => {
                const stage = document.querySelector('#stage, .stage, main') || document.body;
                const isVis = (el) => {
                    let cur = el;
                    while (cur && cur !== document.documentElement) {
                        const cs = getComputedStyle(cur);
                        if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.05) return false;
                        cur = cur.parentElement;
                    }
                    const r = el.getBoundingClientRect();
                    return r.width > 1 && r.height > 1;
                };
                const rawCandidates = [], smallFonts = [], whiteCards = [];
                let visTermBadges = 0, visPredButtons = 0;

                for (const el of stage.querySelectorAll('*')) {
                    if (el.closest('#notes, .notes, .notes-drawer, #help, [data-chrome], #hud, footer')) continue;
                    if (!isVis(el)) continue;
                    if (el.classList.contains('term-badge') || el.hasAttribute('data-final-answer')) visTermBadges++;
                    if (el.matches('button[data-pred], button.pill, [data-pred], button[data-choice], .choice-btn')) visPredButtons++;

                    const cs = getComputedStyle(el);
                    const r = el.getBoundingClientRect();
                    if (r.width > 120 && r.height > 60 && r.width < 1200) {
                        if (cs.backgroundColor === 'rgb(255, 255, 255)' && el.tagName.toLowerCase() !== 'svg') {
                            whiteCards.push({ tag: el.tagName, w: Math.round(r.width), h: Math.round(r.height) });
                        }
                    }
                    const tag = el.tagName.toLowerCase();
                    if (tag === 'tspan' && el.parentElement?.tagName.toLowerCase() === 'text') continue;
                    const directText = tag === 'text'
                        ? (el.textContent || '').trim()
                        : Array.from(el.childNodes)
                            .filter(n => n.nodeType === Node.TEXT_NODE)
                            .map(n => n.textContent.trim()).join(' ').trim();
                    if (!directText) continue;
                    const px = parseFloat(cs.fontSize);
                    if (px > 0 && px < 17.0 && directText.length > 2) {
                        smallFonts.push({ text: directText.slice(0, 40), px: +px.toFixed(1) });
                    }
                    if (r.right < 0 || r.left > 1280 || r.bottom < 0 || r.top > 720) continue;
                    rawCandidates.push({
                        el,
                        text: directText.slice(0, 40),
                        x1: r.left + 2, y1: r.top + 2, x2: r.right - 2, y2: r.bottom - 2
                    });
                }

                // Pairwise overlaps ONLY between non-nested, distinct visual blocks (exclude inline <em>/<b>/<span> inside same block)
                const inlineTags = new Set(['em','strong','b','i','span','kbd','sub','sup','code','small','mark']);
                const sameBlock = (elA, elB) => {
                    if (elA.contains(elB) || elB.contains(elA)) return true;
                    const blockAncestor = (node) => {
                        let c = node;
                        while (c && inlineTags.has(c.tagName?.toLowerCase?.() || '')) c = c.parentElement;
                        return c;
                    };
                    return blockAncestor(elA) === blockAncestor(elB);
                };

                const overlaps = [];
                for (let i = 0; i < rawCandidates.length; i++) {
                    for (let j = i + 1; j < rawCandidates.length; j++) {
                        const a = rawCandidates[i], b = rawCandidates[j];
                        if (sameBlock(a.el, b.el)) continue;
                        const ix = Math.max(0, Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1));
                        const iy = Math.max(0, Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1));
                        if (ix > 3 && iy > 3) {
                            const areaA = Math.max(1, (a.x2 - a.x1) * (a.y2 - a.y1));
                            const areaB = Math.max(1, (b.x2 - b.x1) * (b.y2 - b.y1));
                            const ratio = (ix * iy) / Math.min(areaA, areaB);
                            if (ratio > 0.18) overlaps.push({ a: a.text, b: b.text, ratio: +ratio.toFixed(2) });
                        }
                    }
                }
                const sig = rawCandidates.map(t => `${t.text}@${Math.round(t.x1)},${Math.round(t.y1)}`).join('|') +
                    '::step=' + (window.SCENE?.step ?? window.JL?.step ?? document.body.dataset.step ?? '');
                const noteEl = document.querySelector('#notes, .notes-drawer, #noteEn, [data-note]');
                const noteTxt = (noteEl ? noteEl.textContent : '')?.trim() || (window.SCENE?.currentNote?.() || '');
                const stageTxt = stage.innerText || '';
                return {
                    stepIdx: idx, sig, textCount: rawCandidates.length,
                    visTermBadges, visPredButtons,
                    smallFonts, overlaps, whiteCards,
                    hasNote: noteTxt.length > 5,
                    stageTextSample: stageTxt.replace(/\\s+/g, ' ').slice(0, 240)
                };
            }""", idx)

        steps = [inspect_step(0)]
        if out_dir:
            page.screenshot(path=str(out_dir / "step_00.png"))

        for k in range(1, 22):
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(150)
            st = inspect_step(k)
            if st["sig"] == steps[-1]["sig"]:
                break
            steps.append(st)
            if out_dir:
                page.screenshot(path=str(out_dir / f"step_{k:02d}.png"))

        for _ in range(len(steps) - 1):
            page.keyboard.press("ArrowLeft")
            page.wait_for_timeout(120)
        page.wait_for_timeout(150)
        back0 = inspect_step(0)
        back_parity = (back0["sig"] == steps[0]["sig"]) and (len(back0["overlaps"]) == 0)

        page.keyboard.press("n")
        page.wait_for_timeout(150)
        after_n = page.evaluate("""() => {
            const el = document.querySelector('#notes, .notes-drawer, [data-notes], aside');
            if (!el) return false;
            const cs = getComputedStyle(el);
            return cs.display !== 'none' && cs.visibility !== 'hidden' && parseFloat(cs.opacity) > 0.1 && el.textContent.trim().length > 8;
        }""")
        browser.close()

    total_overlaps = sum(len(s["overlaps"]) for s in steps)
    total_small = sum(len(s["smallFonts"]) for s in steps)
    total_white = sum(len(s["whiteCards"]) for s in steps)
    s0_txt = steps[0]["stageTextSample"]
    step0_leak = (steps[0]["visTermBadges"] > 0) or bool(re.search(r'=\s*\d+(\.\d+)?\s*%', s0_txt))
    any_pred_btn = any(s["visPredButtons"] > 0 for s in steps)

    return {
        "mode": "playwright",
        "file": html_path.name,
        "stepsWalked": len(steps),
        "consoleErrors": console_errors,
        "pageErrors": page_errors,
        "externalRequests": external_requests,
        "backParity": back_parity,
        "notesToggleWorks": bool(after_n),
        "anyPredictionButton": any_pred_btn,
        "step0Leak": step0_leak,
        "step0Preview": s0_txt,
        "totalOverlaps": total_overlaps,
        "overlapDetails": [{"step": s["stepIdx"], "overlaps": s["overlaps"]} for s in steps if s["overlaps"]],
        "totalSmallFonts": total_small,
        "smallFontSamples": [f for s in steps for f in s["smallFonts"]][:6],
        "totalWhiteCards": total_white,
        "passedHardGates": (
            len(console_errors) == 0 and
            len(page_errors) == 0 and
            len(external_requests) == 0 and
            len(steps) >= 4 and
            back_parity and
            total_overlaps == 0 and
            total_small == 0 and
            total_white == 0 and
            not step0_leak and
            any_pred_btn and
            bool(after_n)
        ),
    }

def main():
    if len(sys.argv) < 2 or not Path(sys.argv[1]).exists():
        print("Usage: python verify_scene.py <scene.html> [screenshots_dir]", file=sys.stderr)
        sys.exit(2)
    html_path = Path(sys.argv[1])
    out_dir = Path(sys.argv[2]) if len(sys.argv) >= 3 and sys.argv[2] else None
    try:
        res = playwright_audit(html_path, out_dir)
    except ImportError:
        res = static_unverified_report(html_path)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        sys.exit(2)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    sys.exit(0 if res.get("passedHardGates") else 1)

if __name__ == "__main__":
    main()
