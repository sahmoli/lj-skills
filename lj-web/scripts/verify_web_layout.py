#!/usr/bin/env python3
"""Inspect a local HTML artifact on desktop and mobile. No outbound requests."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.browser import AUDIT_JS, has_defects, launch_chromium, view
from _lj.chart_geometry import inspect_page


def _platform_fonts(page):
    """Read glyph-backed platform faces, including system fallbacks."""
    session = page.context.new_cdp_session(page)
    try:
        session.send("DOM.enable")
        session.send("CSS.enable")
        root = session.send("DOM.getDocument", {"depth": -1})["root"]
        nodes, parents = [root], set()
        while nodes:
            node = nodes.pop()
            for child in node.get("children", []):
                if child["nodeType"] == 3 and child["nodeValue"].strip():
                    parents.add(node["nodeId"])
                elif child["nodeName"] not in {"SCRIPT", "STYLE", "HEAD", "NOSCRIPT"}:
                    nodes.append(child)
        fonts = set()
        for node_id in parents:
            data = session.send("CSS.getPlatformFontsForNode", {"nodeId": node_id})
            fonts.update(f["familyName"] for f in data["fonts"] if f["glyphCount"] > 0)
        return sorted(fonts)
    finally:
        session.detach()


def audit(html_path: Path, viewports=None, locales=None, *, screenshots=None):
    from playwright.sync_api import sync_playwright
    errors, report = [], {}
    with sync_playwright() as p:
        browser = launch_chromium(p)
        selected = viewports or (("desktop", 1440, 900), ("mobile", 390, 844))
        for item in selected:
            if isinstance(item, dict):
                tag, w, h = item.get("name", "viewport"), int(item["width"]), int(item["height"])
            else:
                tag, w, h = item
            locale = (locales or {}).get(tag) if isinstance(locales, dict) else None
            ctx = view(browser, w, h, errors, locale=locale, entry_file=html_path if locales else None)
            pg = ctx.new_page()
            if isinstance(item, dict) and item.get("media") == "print":
                pg.emulate_media(media="print")
            pg.on("pageerror", lambda _: errors.append("script error"))
            pg.on("requestfailed", lambda _: errors.append("asset unavailable"))
            pg.goto(html_path.resolve().as_uri(), wait_until="load")
            pg.evaluate("() => document.fonts.ready")
            result = pg.evaluate(AUDIT_JS, {"vw": w, "checkOverflow": True, "minFloorPx": 11.95,
                                             "carrier": "web", "rootSel": ""})
            result["chart_geometry"] = inspect_page(pg)
            result["actualFonts"] = _platform_fonts(pg)
            result["locale"] = pg.evaluate("() => navigator.language")
            result["document_language"] = pg.evaluate("() => document.documentElement.lang")
            if locales:
                result["rendered_text"] = pg.evaluate("() => document.body?.innerText || ''")
            png = pg.screenshot(animations="disabled", full_page=True)
            result["screenshot_sha256"] = hashlib.sha256(png).hexdigest()
            if screenshots is not None:
                with (screenshots / f"{tag}.png").open("xb") as handle:
                    handle.write(png)
            result["overflowPx"] = max(0, result["scrollWidth"] - w)
            result["tinySvgText"] = sum(t["tag"] in ("text", "tspan") for t in result["microText"])
            report[tag] = result
            ctx.close()
        browser.close()
    failed = bool(errors) or any(has_defects(x) for x in report.values())
    incomplete = any(x["chart_geometry"]["gaps"] for x in report.values())
    return {"ok": not failed and not incomplete,
            "status": "failed" if failed else "unverified" if incomplete else "complete",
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
