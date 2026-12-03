#!/usr/bin/env python3
"""Portable dual-viewport Playwright verifier for lj-web HTML deliverables."""
import json, sys
from pathlib import Path

def audit(html_path: Path):
    from playwright.sync_api import sync_playwright
    errs, report = [], {}
    with sync_playwright() as p:
        b = p.chromium.launch()
        for tag, vp in (("desktop", {"width": 1440, "height": 900}), ("mobile", {"width": 390, "height": 844})):
            pg = b.new_page(viewport=vp)
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(html_path.resolve().as_uri(), wait_until="networkidle")
            res = pg.evaluate("""() => {
              const ov = document.documentElement.scrollWidth - window.innerWidth;
              let white = 0, tiny = 0;
              for (const el of document.querySelectorAll("div,section,article,td,th")) {
                const cs = getComputedStyle(el);
                if (cs.display === "none" || cs.visibility === "hidden") continue;
                if (cs.backgroundColor === "rgb(255, 255, 255)" && el.offsetWidth > 80 && el.offsetHeight > 40) white++;
              }
              for (const t of document.querySelectorAll("svg text")) {
                const r = t.getBoundingClientRect();
                if (r.width > 0 && parseFloat(getComputedStyle(t).fontSize) < 11.5) tiny++;
              }
              return { overflowPx: Math.max(0, Math.round(ov)), whiteCards: white, tinySvgText: tiny };
            }""")
            report[tag] = res
            pg.close()
        b.close()
    ok = (not errs) and all(v["overflowPx"] <= 1 and v["whiteCards"] == 0 and v["tinySvgText"] == 0 for v in report.values())
    return {"ok": ok, "errors": errs, "viewports": report}

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python verify_web_layout.py <file.html>", file=sys.stderr); sys.exit(2)
    out = audit(Path(sys.argv[1]))
    print(json.dumps(out, indent=2))
    sys.exit(0 if out["ok"] else 1)
