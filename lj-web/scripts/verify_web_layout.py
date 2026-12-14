#!/usr/bin/env python3
"""Inspect a local HTML artifact on desktop and mobile. No outbound requests."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.browser import AUDIT_JS, has_defects, launch_chromium, view


def audit(html_path: Path):
    from playwright.sync_api import sync_playwright
    errors, report = [], {}
    with sync_playwright() as p:
        browser = launch_chromium(p)
        for tag, w, h in (("desktop", 1440, 900), ("mobile", 390, 844)):
            ctx = view(browser, w, h, errors)
            pg = ctx.new_page()
            pg.on("pageerror", lambda _: errors.append("script error"))
            pg.on("requestfailed", lambda _: errors.append("asset unavailable"))
            pg.goto(html_path.resolve().as_uri(), wait_until="load")
            pg.evaluate("() => document.fonts.ready")
            result = pg.evaluate(AUDIT_JS, {"vw": w, "checkOverflow": True, "minFloorPx": 11.95,
                                             "carrier": "web", "rootSel": ""})
            result["overflowPx"] = max(0, result["scrollWidth"] - w)
            result["tinySvgText"] = sum(t["tag"] in ("text", "tspan") for t in result["microText"])
            report[tag] = result
            ctx.close()
        browser.close()
    return {"ok": not errors and not any(has_defects(x) for x in report.values()),
            "errors": errors, "viewports": report}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        out = audit(args.file)
    except (ImportError, OSError):
        out = {"ok": False, "status": "unverified"}
    print(json.dumps(out, indent=2))
    return 2 if out.get("status") == "unverified" else int(not out["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
