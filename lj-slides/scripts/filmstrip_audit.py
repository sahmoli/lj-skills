#!/usr/bin/env python3
"""
filmstrip_audit.py — Executable Motion, Consequence & Offline Parity Auditor for lj-deck v3.0.

Closes the exact verification gaps identified in acceptance.md and multi-check:
  1. Literal file:// offline load with ALL http(s) requests aborted at Playwright route layer.
  2. Actual document.fonts loaded face verification (not just document.fonts.ready) + image decode.
  3. Full every-slide, every-step (0..max) layout/overlap/font-floor (>=17.45px) audit.
  4. Deterministic 5-frame filmstrip capture (0%, 25%, 50%, 75%, 100%) via JL.seekStep()
     WITHOUT Playwright animations:"disabled", checking mid-flight text overlaps and stitching
     crisp labeled contact-sheet PNGs using Chromium's own Canvas (zero Pillow required!).
  5. Interrupted Next -> Back state parity test (mid-flight interrupt vs direct entry).
  6. Interactive control consequence test: drives <input type="range"> across min/mid/max and
     asserts actual plotted SVG geometry or Canvas pixel signature changes (catches dead controls!).

Usage:
  python3 filmstrip_audit.py deck.html --out-dir qa_out
  Optional: --filmstrip "s2:1,s2:2,s3:1"  (default: auto-captures first two steps of each registered JL scene)
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path

POINTS = (0.0, 0.25, 0.50, 0.75, 1.0)


sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.browser import AUDIT_JS, has_defects, launch_chromium, view
from _lj.store import create_once, report_conflicts


def audit_frame(page):
    audit = page.evaluate(AUDIT_JS, {"vw": 1280, "checkOverflow": True, "minFloorPx": 17.45,
                                    "carrier": "deck", "rootSel": ".slide.on"})
    audit["ok"] = not has_defects(audit)
    return audit


STATE_SNAPSHOT_JS = r"""() => {
  const sl = document.querySelector('.slide.on');
  if (!sl) return null;
  const sr = sl.getBoundingClientRect();
  const texts = Array.from(sl.querySelectorAll('text, .num, .jl-val, [data-readout]')).map(el => ({
    id: el.id || el.className.toString().slice(0, 20),
    t: (el.textContent || '').trim().slice(0, 32),
    op: Math.round(parseFloat(getComputedStyle(el).opacity || '1') * 100)
  }));
  const geoms = Array.from(sl.querySelectorAll('svg path, svg rect, svg circle, svg line')).slice(0, 120).map(el => {
    const r = el.getBoundingClientRect();
    return [
      el.tagName.toLowerCase(),
      Math.round(r.left - sr.left), Math.round(r.top - sr.top),
      Math.round(r.width), Math.round(r.height),
      (el.getAttribute('d') || '').slice(0, 40)
    ];
  });
  const canvases = Array.from(sl.querySelectorAll('canvas')).map(c => {
    try { return c.toDataURL('image/png').slice(-120); } catch (_) { return 'tainted'; }
  });
  return { texts, geoms, canvases };
}"""


def _stitch_filmstrip(browser, frames: list[tuple[str, bytes]], title: str, out_png: Path) -> None:
    """Stitch 5 PNG frames into one sharp labeled contact sheet using Chromium Canvas (no Pillow)."""
    data_urls = [(lbl, "data:image/png;base64," + base64.b64encode(raw).decode("ascii")) for lbl, raw in frames]
    page = browser.new_page(viewport={"width": 1620, "height": 780})
    page.set_content(
        "<!doctype html><html><body style='margin:0;background:#F2EADD'><canvas id='c' width='1620' height='780'></canvas></body></html>"
    )
    page.evaluate(
        """async ({ items, title }) => {
          const c = document.getElementById('c');
          const ctx = c.getContext('2d');
          ctx.fillStyle = '#F2EADD';
          ctx.fillRect(0, 0, c.width, c.height);
          ctx.fillStyle = '#3A2E27';
          ctx.font = '600 22px system-ui, sans-serif';
          ctx.fillText(title, 24, 34);

          const cols = 3, w = 512, h = 288, gapX = 18, gapY = 46, ox = 24, oy = 56;
          for (let i = 0; i < items.length; i++) {
            const [lbl, url] = items[i];
            const img = new Image();
            await new Promise((res, rej) => { img.onload = res; img.onerror = rej; img.src = url; });
            const col = i % cols, row = Math.floor(i / cols);
            const x = ox + col * (w + gapX), y = oy + row * (h + gapY);
            ctx.fillStyle = '#E9E0D2';
            ctx.fillRect(x - 2, y - 2, w + 4, h + 4);
            ctx.drawImage(img, x, y, w, h);
            ctx.fillStyle = '#94501F';
            ctx.fillRect(x, y + h + 6, 92, 24);
            ctx.fillStyle = '#FBF7F0';
            ctx.font = '600 14px Consolas, monospace';
            ctx.fillText(lbl, x + 10, y + h + 23);
          }
        }""",
        {"items": data_urls, "title": title},
    )
    create_once(out_png, page.locator("#c").screenshot())
    page.close()


@report_conflicts
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("target", help="Standalone offline deck HTML path")
    ap.add_argument("--out-dir", required=True, help="Directory for filmstrips, keyframes, and filmstrip-audit.json")
    ap.add_argument("--filmstrip", default="", help="Comma list of slideId:step pairs (e.g. 's2:1,s3:1'); empty = auto")
    args = ap.parse_args()

    html_path = Path(args.target).resolve()
    if not html_path.is_file():
        print(f"[ERROR] File not found: {html_path}", file=sys.stderr)
        return 2
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("UNVERIFIED: Playwright is unavailable", file=sys.stderr)
        return 2

    report = {
        "file": html_path.name,
        "bytes": html_path.stat().st_size,
        "offline_blocked_external": [],
        "page_errors": [],
        "loaded_fonts": [],
        "broken_images": [],
        "step_audits": {},
        "filmstrips": [],
        "midflight_defects": [],
        "back_parity": [],
        "control_consequences": [],
        "failures": [],
    }

    with sync_playwright() as p:
        browser = launch_chromium(p)
        ctx = view(browser, 1280, 720, report["offline_blocked_external"], scale=1.5)
        page = ctx.new_page()
        page.on("pageerror", lambda e: report["page_errors"].append("script error"))
        page.goto(html_path.as_uri(), wait_until="domcontentloaded")
        page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
        page.wait_for_timeout(350)

        # 1. Verify actual loaded fonts & decoded images
        fonts_info = page.evaluate("""() => {
          if (!document.fonts) return [];
          const out = [];
          document.fonts.forEach(f => { if (f.status === 'loaded') out.push(`${f.family}:${f.weight}:${f.style}`); });
          return Array.from(new Set(out));
        }""")
        report["loaded_fonts"] = fonts_info

        broken_imgs = page.evaluate("""async () => {
          const bad = [];
          for (const img of Array.from(document.images)) {
            if (!img.getAttribute('src')) continue;
            try { await img.decode(); } catch (_) {}
            if (!img.complete || img.naturalWidth === 0) bad.push('invalid image');
          }
          return bad;
        }""")
        report["broken_images"] = broken_imgs

        has_jl = page.evaluate("!!(window.JL && JL.slides && Array.isArray(JL.counts) && typeof JL.go === 'function' && typeof JL.seekStep === 'function')")
        if not has_jl:
            report["failures"].append("Expected a deck with JL.slides, JL.counts, JL.go and JL.seekStep. For plain keyboard scenes use verify_scene.py.")
            browser.close()
            create_once(out_dir / "filmstrip-audit.json", json.dumps(report, indent=2))
            print(json.dumps(report, indent=2))
            return 1

        meta = page.evaluate("""() => ({
          slides: JL.slides.map((s, i) => ({ idx: i, id: s.id || ('s'+(i+1)), title: s.dataset.title || '', steps: JL.counts[i] })),
          sceneIds: JL.sceneIds || []
        })""")

        ids = [sl["id"] for sl in meta["slides"]]
        if (not ids or len(set(ids)) != len(ids)
                or any(not re.fullmatch(r"[\w.-]+", sid) for sid in ids)
                or any(type(sl.get("steps")) is not int or sl["steps"] < 0 for sl in meta["slides"])):
            ap.error("expected slides with unique local IDs and nonnegative step counts")
        # 2. Audit EVERY slide at EVERY step (0..max) + save final keyframe PNG per slide
        for sl in meta["slides"]:
            idx, sid, max_s = sl["idx"], sl["id"], sl["steps"]
            for st in range(max_s + 1):
                page.evaluate(f"JL.seekStep({idx}, {st}, 1.0)")
                page.wait_for_timeout(40)
                aud = audit_frame(page)
                key = f"{sid}@step{st}"
                report["step_audits"][key] = aud
                if not aud["ok"]:
                    report["failures"].append(f"Step defect at {key}: {aud}")
            # Save final-step full-res keyframe screenshot for multimodal review
            kf_png = out_dir / f"keyframe_{idx+1:02d}_{sid}_final.png"
            create_once(kf_png, page.screenshot(full_page=False))

        # 3. Deterministic 5-frame filmstrip capture (0/25/50/75/100%)
        targets: list[tuple[int, str, int]] = []
        id_to_idx = {sl["id"]: (sl["idx"], sl["steps"]) for sl in meta["slides"]}
        if args.filmstrip.strip():
            for item in args.filmstrip.split(","):
                item = item.strip()
                sid, _, value = item.strip().partition(":")
                if not value.isdecimal() or sid not in id_to_idx or not 0 <= int(value) <= id_to_idx[sid][1]:
                    ap.error("unknown filmstrip slide or step")
                targets.append((id_to_idx[sid][0], sid, int(value)))
        else:
            for sid in meta["sceneIds"]:
                if sid in id_to_idx:
                    idx, max_s = id_to_idx[sid]
                    for st in range(1, min(max_s, 2) + 1):
                        targets.append((idx, sid, st))

        for idx, sid, st in targets:
            frames: list[tuple[str, bytes]] = []
            for pt in POINTS:
                page.evaluate(f"JL.seekStep({idx}, {st}, {pt})")
                page.wait_for_timeout(30)
                aud = audit_frame(page)
                if not aud["ok"]:
                    msg = f"Mid-flight defect {sid}@step{st} p={int(pt*100)}%: {aud}"
                    report["midflight_defects"].append(msg)
                    report["failures"].append(msg)
                raw = page.screenshot(full_page=False)
                frames.append((f"p = {int(pt*100)}%", raw))
            strip_png = out_dir / f"filmstrip_{sid}_step{st}.png"
            _stitch_filmstrip(browser, frames, f"5-Frame Deterministic Filmstrip · Slide {sid} · Step {st}", strip_png)
            report["filmstrips"].append(str(strip_png))

        # 4. Interrupted Next -> Back state parity test
        for idx, sid, st in targets:
            if st < 1:
                continue
            # Direct entry snapshot of target previous state (st - 1)
            page.evaluate(f"JL.go({idx}, {st - 1}, true)")
            page.wait_for_timeout(60)
            snap_direct = page.evaluate(STATE_SNAPSHOT_JS)
            # Trigger live Next to st, interrupt mid-flight at 220ms with Back to st - 1
            page.evaluate(f"JL.go({idx}, {st}, false)")
            page.wait_for_timeout(220)
            page.evaluate(f"JL.go({idx}, {st - 1}, false)")
            page.wait_for_timeout(120)
            snap_back = page.evaluate(STATE_SNAPSHOT_JS)
            match = (snap_direct == snap_back)
            entry = {"slide": sid, "step": st, "parity": match}
            report["back_parity"].append(entry)
            if not match:
                report["failures"].append(f"Interrupted Next->Back parity mismatch on {sid} step {st}")

        # 5. Interactive control consequence test (sliders -> plotted geometry/canvas MUST change)
        for sl in meta["slides"]:
            idx, sid, max_s = sl["idx"], sl["id"], sl["steps"]
            page.evaluate(f"JL.seekStep({idx}, {max_s}, 1.0)")
            page.wait_for_timeout(40)
            sliders = page.evaluate("""() => Array.from(document.querySelectorAll('.slide.on input[type="range"]')).map((el, k) => ({
              idx: k, id: el.id || ('range_' + k), min: parseFloat(el.min || '0'), max: parseFloat(el.max || '100')
            }))""")
            for sinfo in sliders:
                snaps = []
                for val in (sinfo["min"], (sinfo["min"] + sinfo["max"]) / 2.0, sinfo["max"]):
                    page.evaluate(
                        """({ k, val }) => {
                          const el = document.querySelectorAll('.slide.on input[type="range"]')[k];
                          if (!el) return;
                          el.value = String(val);
                          el.dispatchEvent(new Event('input', { bubbles: true }));
                          el.dispatchEvent(new Event('change', { bubbles: true }));
                        }""",
                        {"k": sinfo["idx"], "val": val},
                    )
                    page.wait_for_timeout(50)
                    snaps.append(page.evaluate(STATE_SNAPSHOT_JS))
                geom_changed = len({(json.dumps(s["geoms"], sort_keys=True), json.dumps(s["canvases"], sort_keys=True)) for s in snaps}) >= 2
                res = {"slide": sid, "slider": sinfo["id"], "geom_or_canvas_changed": geom_changed}
                report["control_consequences"].append(res)
                if not geom_changed:
                    report["failures"].append(f"Dead slider detected (no SVG/Canvas geometry change): {sid}#{sinfo['id']}")

        if report["offline_blocked_external"]:
            report["failures"].append(f"External network requests attempted offline: {report['offline_blocked_external'][:3]}")
        if report["page_errors"]:
            report["failures"].append(f"JS page errors: {report['page_errors'][:3]}")
        if report["broken_images"]:
            report["failures"].append(f"Broken images: {report['broken_images'][:3]}")

        ctx.close()
        browser.close()

    json_path = out_dir / "filmstrip-audit.json"
    create_once(json_path, json.dumps(report, ensure_ascii=False, indent=2))
    summary = {
        "bytes": report["bytes"],
        "loaded_fonts": len(report["loaded_fonts"]),
        "steps_audited": len(report["step_audits"]),
        "filmstrips": report["filmstrips"],
        "back_parity": report["back_parity"],
        "control_consequences": report["control_consequences"],
        "failure_count": len(report["failures"]),
        "failures": report["failures"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
