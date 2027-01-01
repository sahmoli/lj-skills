#!/usr/bin/env python3
"""Check a keyboard-driven local scene at 1280 × 720. Exercise transitions separately."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.browser import AUDIT_JS, has_defects, launch_chromium, view
from _lj.store import create_once, report_conflicts


def static_unverified_report(html_path: Path):
    return {"mode": "UNVERIFIED_NO_PLAYWRIGHT", "file": html_path.name, "passedHardGates": False,
            "reason": "The local browser could not be used. No geometry or navigation verdict."}


def playwright_audit(html_path: Path, out_dir: Path | None, max_steps=128):
    from playwright.sync_api import sync_playwright

    console, errors, blocked = [], [], []
    steps = []
    with sync_playwright() as p:
        browser = launch_chromium(p)
        ctx = view(browser, 1280, 720, blocked, entry_file=html_path)
        page = ctx.new_page()
        page.on("console", lambda msg: console.append("console error") if msg.type == "error" else None)
        page.on("pageerror", lambda _: errors.append("script error"))
        page.on("requestfailed", lambda _: errors.append("asset unavailable"))
        page.goto(html_path.resolve().as_uri() + "?qa=1", wait_until="load")
        page.add_style_tag(content="*,*::before,*::after {transition:none!important;animation:none!important}")
        page.evaluate("() => document.fonts.ready")
        scope = page.evaluate("""() => ['#stage','.stage','main'].find(s=>document.querySelector(s)) || 'body'""")

        def capture():
            page.wait_for_timeout(120)
            image = page.screenshot(animations="disabled")
            marker = page.evaluate("() => window.SCENE?.step ?? window.JL?.step ?? document.body.dataset.step ?? null")
            return (hashlib.sha256(image).hexdigest(), marker), image

        def inspect(idx):
            facts = page.evaluate(AUDIT_JS, {"vw": 1280, "checkOverflow": True, "minFloorPx": 17.45,
                                            "carrier": "deck", "rootSel": scope})
            facts.update(page.evaluate("""sel => {
                const stage = document.querySelector(sel);
                const visible = s => [...(stage?.querySelectorAll(s) || [])].filter(el => {
                    const b = el.getBoundingClientRect(), c = getComputedStyle(el);
                    return b.width && b.height && c.visibility !== "hidden" && +c.opacity > 0;
                });
                return {stepText: (stage?.innerText || "").slice(0,240),
                    badge: !!visible(".term-badge,[data-final-answer]").length,
                    prediction: !!visible("[data-pred],button.pill,[data-choice],.choice-btn").length};
            }""", scope))
            facts["stepIdx"] = idx
            return facts

        first = previous = None
        ended = wrapped = False
        for idx in range(max_steps + 1):
            signature, png = capture()
            if signature == previous:
                ended = True
                break
            if signature == first:
                ended = wrapped = True
                break
            if idx == max_steps:
                break
            first = first or signature
            steps.append(inspect(idx))
            steps[-1]["screenshot_sha256"] = signature[0]
            if out_dir is not None:
                create_once(out_dir / f"step_{idx:02d}.png", png)
            previous = signature
            page.keyboard.press("ArrowRight")

        if not wrapped:
            for _ in range(len(steps) - 1 + int(not ended)):
                page.keyboard.press("ArrowLeft")
                page.wait_for_timeout(60)
            back = capture()[0] == first
        else:
            # A deck that wraps forward may still lack a working Back key.
            page.keyboard.press("ArrowLeft")
            back = capture()[0] == previous
            page.keyboard.press("ArrowRight")
            back = back and capture()[0] == first
        page.keyboard.press("n")
        page.wait_for_timeout(100)
        notes = page.evaluate("""() => {
            const el = document.querySelector('#notes,.notes-drawer,[data-notes],aside');
            return !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden"
                   && el.textContent.trim().length > 0;
        }""")
        browser.close()

    issues = [s for s in steps if has_defects(s)]
    first_step = steps[0]
    return {
        "mode": "playwright", "file": html_path.name, "stepsWalked": len(steps),
        "page_sha256": [step["screenshot_sha256"] for step in steps],
        "walkComplete": ended, "consoleErrors": console, "pageErrors": errors,
        "externalRequests": blocked, "backParity": back,
        "notesToggleWorks": notes, "anyPredictionButton": any(s["prediction"] for s in steps),
        "step0Leak": first_step["badge"] or bool(re.search(r"=\s*\d+(\.\d+)?\s*%", first_step["stepText"])),
        "totalOverlaps": sum(len(s["overlaps"]) + len(s.get("svgTextOverlaps", [])) for s in steps),
        "totalSmallFonts": sum(len(s["microText"]) for s in steps),
        "unresolvedContrast": sum(s.get("unresolvedContrast", 0) for s in steps),
        "defects": issues,
        "passedHardGates": ended and len(steps) > 1 and back and not (console or errors or blocked or issues),
    }


@report_conflicts
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("screenshots", type=Path, nargs="?")
    parser.add_argument("--max-steps", type=int, default=128)
    args = parser.parse_args(argv)
    if not args.scene.is_file() or args.max_steps < 2:
        parser.error("provide a local scene and a walk limit of at least two")
    try:
        response = playwright_audit(args.scene, args.screenshots, args.max_steps)
    except (ImportError, OSError):
        print(json.dumps(static_unverified_report(args.scene)))
        return 2
    print(json.dumps(response, indent=2, ensure_ascii=False))
    return int(not response["passedHardGates"])


if __name__ == "__main__":
    raise SystemExit(main())
