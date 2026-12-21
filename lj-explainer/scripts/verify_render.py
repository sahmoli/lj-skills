#!/usr/bin/env python3
"""Optional Playwright visual & behavioral audit for lj-explainer HTML artifacts (v2.2).

Built on the shared `_lj/browser.py` verification core (`launch_chromium`, strict
standalone `view(..., entry_file=...)`, `audit_svg_pixel_contrast`, `probe_controls`),
adding explainer-specific checks:
  - Embedded manifest cross-check (beat IDs, counts, finite durations)
  - Multi-beat out-of-order G-SEEK idempotence (stage + caption)
  - Beat-owner G-GHOST detection across transition boundaries
  - Declared non-decorative painted G-MORPH entity continuity (--warn-morph study-only)
  - 1600x900 capture-mode layout, caption clipping, and caption contrast audit
  - All-beat 390x844 mobile dock, tablist aria-selected, and overflow checks
  - Interactive slider consequence check (`probe_controls`) in study mode
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE_ROOT = HERE.parents[1]
for p in (str(SUITE_ROOT), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

from _lj._pixels import composite_rgba, contrast_ratio, parse_rgba  # noqa: E402
from _lj.browser import AUDIT_JS, audit_svg_pixel_contrast, launch_chromium, probe_controls, view  # noqa: E402
from build_explainer import file_sha256  # noqa: E402


def audit_html(
    html_path: Path,
    out_dir: Path | None = None,
    strict_morph: bool = True,
    report_out: Path | None = None,
) -> dict:
    if not html_path.is_file():
        return {
            "ok": False,
            "skipped": False,
            "capture_mode_audited": False,
            "errors": [{"code": "io.missing_html", "msg": f"HTML not found: {html_path}"}],
        }

    artifact_digest = file_sha256(html_path)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {
            "ok": False,
            "skipped": True,
            "capture_mode_audited": False,
            "artifact_sha256": artifact_digest,
            "reason": "playwright not installed",
        }

    errors: list[dict] = []
    warnings: list[dict] = []
    target_uri = html_path.resolve().as_uri()
    file_url = target_uri + "?qa=1"
    capture_audited = False
    control_results: list[dict] = []

    def err(code: str, msg: str) -> None:
        errors.append({"code": code, "msg": msg})

    def warn(code: str, msg: str) -> None:
        warnings.append({"code": code, "msg": msg})

    try:
        with sync_playwright() as p:
            browser = launch_chromium(p)
            blocked_reqs: list[str] = []
            context = view(browser, 1600, 900, blocked_reqs, scale=1, online=False, entry_file=html_path)

            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.goto(file_url, wait_until="load")
            page.evaluate("() => document.fonts && document.fonts.ready")

            meta = page.evaluate("() => window.__getMeta ? window.__getMeta() : null")
            emb = page.evaluate("""() => {
                const s = document.getElementById('explainer-manifest');
                return s ? JSON.parse(s.textContent) : null;
            }""")
            if not meta or not emb:
                browser.close()
                return {
                    "ok": False,
                    "skipped": False,
                    "capture_mode_audited": False,
                    "artifact_sha256": artifact_digest,
                    "errors": [{"code": "contract.no_meta", "msg": "window.__getMeta or #explainer-manifest missing"}],
                }

            mode = emb.get("mode", "study")
            if not strict_morph and mode == "film":
                err("mode.warn_morph_forbidden_in_film", "--warn-morph is restricted to study mode")
                strict_morph = True

            beats = meta.get("beats") or []
            emb_beats = emb.get("beats") or []
            if not beats or len(beats) != len(emb_beats):
                err("timeline.empty_or_mismatch", f"runtime beats ({len(beats)}) do not match manifest beats ({len(emb_beats)})")
                browser.close()
                return {
                    "ok": False,
                    "skipped": False,
                    "capture_mode_audited": False,
                    "artifact_sha256": artifact_digest,
                    "errors": errors,
                    "warnings": warnings,
                }

            for rb, eb in zip(beats, emb_beats):
                if rb.get("id") != eb.get("id") or not isinstance(rb.get("dur"), (int, float)) or not math.isfinite(rb["dur"]) or rb["dur"] < 2.8:
                    err("timeline.beat_mismatch", f"runtime beat {rb.get('id')!r} disagrees with manifest beat {eb.get('id')!r}")

            declared_non_dec = {str(e.get("id")) for e in (emb.get("entities") or []) if e.get("decorative") is not True}

            # 1. Multi-beat out-of-order G-SEEK determinism (stage pixels + caption)
            probes = [beats[0]["start"] + beats[0]["dur"] * 0.5]
            if len(beats) >= 2:
                probes.append(beats[-1]["settledT"])
            for pt in probes:
                page.evaluate(f"() => window.__seek({pt:.4f})")
                cap_a = page.locator("#cap-text").inner_text()
                snap_a = page.locator("#master-stage").screenshot(animations="disabled")
                page.evaluate(f"() => window.__seek({meta['durationSec']:.4f})")
                page.evaluate("() => window.__seek(0)")
                page.evaluate(f"() => window.__seek({pt:.4f})")
                cap_b = page.locator("#cap-text").inner_text()
                snap_b = page.locator("#master-stage").screenshot(animations="disabled")
                if snap_a != snap_b or cap_a != cap_b:
                    err("gseek.non_idempotent", f"out-of-order __seek({pt:.2f}) produced different stage pixels or caption")

            # 2. Per-beat G-GHOST, G-GEOM, CJK hygiene, shared G-CONTRAST-10, and G-MORPH
            beat_entities: list[set[str]] = []
            if out_dir:
                out_dir.mkdir(parents=True, exist_ok=True)

            for b in beats:
                b_idx = int(b["index"])
                for offset in (0.05, 0.25):
                    t_probe = min(b["settledT"], b["start"] + offset)
                    page.evaluate(f"() => window.__seek({t_probe:.4f})")
                    stale = page.evaluate("""(expectedBeat) => {
                        const effOp = (el) => {
                            let op = 1;
                            for (let cur = el; cur && cur !== document.body; cur = cur.parentElement) {
                                const cs = getComputedStyle(cur);
                                if (cs.display === 'none' || cs.visibility === 'hidden') return 0;
                                op *= parseFloat(cs.opacity || '1');
                            }
                            return op;
                        };
                        return [...document.querySelectorAll('#master-stage [data-beat-owner]')].filter(el => {
                            const owner = Number(el.getAttribute('data-beat-owner'));
                            const r = el.getBoundingClientRect();
                            return Number.isFinite(owner) && owner !== expectedBeat && effOp(el) > 0.01 && r.width > 0.5 && r.height > 0.5;
                        }).map(el => (el.textContent || '').trim() || el.tagName);
                    }""", b_idx)
                    if stale:
                        err("gghost.stale_owner", f"beat {b_idx} at +{offset:.2f}s still shows elements owned by another beat: {stale[:4]}")
                        break

                page.evaluate(f"() => window.__seekBeatSettled({b_idx})")
                page.evaluate("() => window.scrollTo(0, 0)")
                info = page.evaluate("""() => {
                    const effOp = (el) => {
                        let op = 1;
                        for (let cur = el; cur && cur !== document.body; cur = cur.parentElement) {
                            const cs = getComputedStyle(cur);
                            if (cs.display === 'none' || cs.visibility === 'hidden') return 0;
                            op *= parseFloat(cs.opacity || '1');
                        }
                        return op;
                    };
                    const isPainted = (node) => {
                        if (node.tagName && node.tagName.toLowerCase() === 'image') return true;
                        const cs = getComputedStyle(node);
                        const hasFill = cs.fill && cs.fill !== 'none' && cs.fill !== 'transparent' && parseFloat(cs.fillOpacity || '1') > 0.01;
                        const hasStroke = cs.stroke && cs.stroke !== 'none' && cs.stroke !== 'transparent' && parseFloat(cs.strokeWidth || '0') > 0 && parseFloat(cs.strokeOpacity || '1') > 0.01;
                        return hasFill || hasStroke;
                    };
                    const svg = document.getElementById('master-stage');
                    const sRect = svg.getBoundingClientRect();
                    const ents = [...svg.querySelectorAll('[data-entity]')].filter(el => {
                        if (effOp(el) <= 0.05) return false;
                        const r = el.getBoundingClientRect();
                        if (r.width <= 0.5 || r.height <= 0.5) return false;
                        const leaves = el.matches('path,rect,circle,ellipse,line,polygon,polyline,text,image')
                            ? [el]
                            : [...el.querySelectorAll('path,rect,circle,ellipse,line,polygon,polyline,text,image')];
                        return leaves.some(isPainted);
                    }).map(el => el.getAttribute('data-entity'));
                    const stageVisuals = (() => {
                        const stageArea = Math.max(1, sRect.width * sRect.height);
                        const imgs = [...svg.querySelectorAll('image')].filter(n => {
                            if (effOp(n) <= 0.35) return false;
                            const r = n.getBoundingClientRect();
                            return (r.width * r.height) / stageArea >= 0.18;
                        }).length;
                        const bigRects = [...svg.querySelectorAll('rect')].filter(n => {
                            if (effOp(n) <= 0.05) return false;
                            const r = n.getBoundingClientRect();
                            const cs = getComputedStyle(n);
                            return r.width >= 200 && r.height >= 95 && cs.fill && cs.fill !== 'none' && cs.fill !== 'transparent';
                        }).length;
                        const dataMarks = [...svg.querySelectorAll('path,circle,ellipse,polygon')].filter(n => {
                            if (effOp(n) <= 0.05) return false;
                            const r = n.getBoundingClientRect();
                            return (r.width >= 28 || r.height >= 28) && r.top > sRect.top + sRect.height * 0.14;
                        }).length;
                        return { imgs, bigRects, dataMarks };
                    })();
                    const texts = [...svg.querySelectorAll('text')].filter(t => {
                        const r = t.getBoundingClientRect();
                        return effOp(t) > 0.05 && r.width > 0.5 && r.height > 0.5;
                    }).map(t => {
                        const cs = getComputedStyle(t);
                        const ctm = t.getScreenCTM();
                        const sc = ctm ? Math.min(Math.hypot(ctm.a, ctm.b), Math.hypot(ctm.c, ctm.d)) : 1;
                        const fs = parseFloat(cs.fontSize || '0') * sc;
                        const r = t.getBoundingClientRect();
                        const str = (t.textContent || '').trim();
                        const hasCjk = /[\u3400-\u9FFF\uF900-\uFAFF]/.test(str);
                        const ff = cs.fontFamily || '';
                        const hasCjkFallback = /(noto sans sc|noto serif sc|pingfang|yahei|source han|heiti|songti|wenkai|\bwk\b)/i.test(ff);
                        const bareMonoCjk = hasCjk && (/\bmonospace\b|mono|consolas|courier/i.test(ff)) && !hasCjkFallback;
                        const synthBoldWk = hasCjk && /wenkai|\bwk\b/i.test(ff) && parseInt(cs.fontWeight || '400', 10) > 400;
                        return {
                            text: str,
                            effSize: fs,
                            fill: cs.fill,
                            alpha: effOp(t) * parseFloat(cs.fillOpacity || '1'),
                            bareMonoCjk,
                            synthBoldWk,
                            outOfBounds: r.left < sRect.left - 2 || r.right > sRect.right + 2 || r.top < sRect.top - 2 || r.bottom > sRect.bottom + 2,
                            offscreen: r.left < 0 || r.top < 0 || r.right > window.innerWidth || r.bottom > window.innerHeight,
                            box: { x: r.x, y: r.y, w: r.width, h: r.height }
                        };
                    }).filter(x => x.text);
                    return { ents: [...new Set(ents)], texts, stageVisuals };
                }""")

                non_dec = {e for e in info["ents"] if e in declared_non_dec}
                beat_entities.append(non_dec)

                # Cinema-grade visual-first mechanical gates (anti-PPT text-card wall & Mayer word budget)
                vis = info.get("stageVisuals") or {}
                if vis.get("bigRects", 0) >= 3 and vis.get("imgs", 0) == 0 and vis.get("dataMarks", 0) <= 2:
                    err(
                        "gcraft.text_card_wall",
                        f"beat {b_idx} renders {vis['bigRects']} large card boxes with no plot, geometry, or museum plate (PPT text-card wall forbidden)",
                    )
                stage_body_chars = sum(
                    len(re.findall(r"[\u3400-\u9FFF]", t["text"]))
                    for t in info["texts"]
                    if t["box"]["y"] > 135
                )
                if stage_body_chars > 220:
                    err(
                        "gcraft.stage_word_budget",
                        f"beat {b_idx} has {stage_body_chars} CJK chars on stage (>220 budget); move narrative depth to narration/caption",
                    )

                stage_w = page.evaluate("() => document.getElementById('master-stage').getBoundingClientRect().width")
                eff_floor = max(14.0, 21.5 * (stage_w / 1600.0))
                for txt in info["texts"]:
                    if txt["effSize"] < eff_floor:
                        err("ggeom.font_floor", f"beat {b_idx} text {txt['text'][:24]!r} effSize={txt['effSize']:.1f}px < {eff_floor:.1f}px")
                    if txt["outOfBounds"]:
                        err("ggeom.overflow", f"beat {b_idx} text {txt['text'][:24]!r} overflows stage bounds")
                    if txt["bareMonoCjk"]:
                        err("cjk.bare_monospace", f"beat {b_idx} CJK text {txt['text'][:20]!r} in bare monospace triggers NSimSun")
                    if txt["synthBoldWk"]:
                        err("cjk.wenkai_synth_bold", f"beat {b_idx} synthetic bold (>400) on WenKai CJK text {txt['text'][:20]!r}")

                if out_dir:
                    page.screenshot(path=str(out_dir / f"beat-{b_idx:02d}.png"), animations="disabled")

                # Shared SVG <text> vs <text> overlap check via _lj/browser.py AUDIT_JS
                svg_ov = page.evaluate(AUDIT_JS, {"vw": 1600, "checkOverflow": False, "minFloorPx": 14, "carrier": "explainer", "rootSel": ".ex-stage-wrap"}).get("svgTextOverlaps") or []
                for ov in svg_ov:
                    err("ggeom.svg_text_overlap", f"beat {b_idx} SVG text overlap ({ov['overlap']}): {ov['a']!r} vs {ov['b']!r}")

                # Shared pure-stdlib 10-slice SVG pixel contrast (zero Pillow dep)
                for cf in audit_svg_pixel_contrast(page, info["texts"], scale=1.0):
                    if cf["code"] == "gcontrast.offscreen":
                        err("gcontrast.offscreen", f"beat {b_idx} text {cf['text']!r} lies outside viewport during contrast audit")
                    else:
                        err("gcontrast.slice_low", f"beat {b_idx} text {cf['text']!r} min 10-slice contrast {cf['min_contrast']:.2f} < {cf['floor']}")

            # 3. Interactive control consequence check (probes beat 0 and last beat if needed)
            declared_ranges = [pr for pr in (emb.get("params") or []) if pr.get("type") == "range"]
            if declared_ranges:
                probe_beats = sorted({0, len(beats) - 1})
                merged: dict[str, dict] = {}
                for pb_idx in probe_beats:
                    page.evaluate(f"() => window.__seekBeatSettled({pb_idx})")
                    for cr in probe_controls(page, root=".ex-app"):
                        sid = cr["slider"]
                        prev = merged.get(sid)
                        if prev is None or (not prev["changed"] and cr["changed"]) or cr["has_nan"]:
                            merged[sid] = cr
                control_results = list(merged.values())
                if not control_results:
                    err("gcontrol.missing_controls", "manifest declares range params[], but no visible range sliders were probed")
                for cr in control_results:
                    if cr.get("has_nan"):
                        err("gcontrol.nan_output", f"slider {cr['slider']!r} produced NaN/Infinity")
                    if not cr.get("changed"):
                        err("gcontrol.dead_slider", f"slider {cr['slider']!r} produced no SVG/Canvas/readout state change across min/mid/max")

            # 4. G-MORPH declared non-decorative painted entity continuity
            if len(beat_entities) >= 2:
                kept = 0
                transitions = len(beat_entities) - 1
                for i in range(transitions):
                    a, b_set = beat_entities[i], beat_entities[i + 1]
                    if not a or not b_set:
                        continue
                    shared = len(a & b_set)
                    denom = max(len(a), len(b_set))
                    if shared >= 1 and (shared / denom) >= 0.5:
                        kept += 1
                if kept / transitions < 0.7:
                    msg = f"only {kept}/{transitions} transitions preserve >=50% declared painted data-entity nodes"
                    (err if strict_morph else warn)("gmorph.scene_swap", msg)

            # 5. Capture-mode layout & HTML caption contrast/clipping audit (first & last beats)
            cap_page = context.new_page()
            cap_page.on("pageerror", lambda e: page_errors.append(str(e)))
            cap_page.goto(file_url, wait_until="load")
            cap_page.evaluate("() => document.fonts && document.fonts.ready")
            cap_page.evaluate("() => window.__enterDeterministicCaptureMode && window.__enterDeterministicCaptureMode()")
            for cb_idx in sorted({0, len(beats) - 1}):
                cap_page.evaluate(f"() => window.__seekBeatSettled({cb_idx})")
                cap_check = cap_page.evaluate("""() => {
                    const frame = document.getElementById('capture-frame').getBoundingClientRect();
                    const dock = document.getElementById('domCap');
                    const capEl = document.getElementById('cap-text');
                    const cap = dock.getBoundingClientRect();
                    const capCs = getComputedStyle(capEl);
                    const dockCs = getComputedStyle(dock);
                    return {
                        fw: Math.round(frame.width), fh: Math.round(frame.height),
                        capTop: cap.top, capBottom: cap.bottom,
                        clipped: dock.scrollHeight > dock.clientHeight + 2,
                        visible: dockCs.display !== 'none' && dockCs.visibility !== 'hidden' && parseFloat(capCs.opacity || '1') > 0.1,
                        capText: (capEl.textContent || '').trim(),
                        capColor: capCs.color, dockBg: dockCs.backgroundColor,
                        capOp: parseFloat(capCs.opacity || '1') * parseFloat(dockCs.opacity || '1')
                    };
                }""")
                if cap_check["fw"] != 1600 or cap_check["fh"] != 900:
                    err("gcapture.frame_size", f"capture-frame beat {cb_idx} rendered at {cap_check['fw']}x{cap_check['fh']}, expected 1600x900")
                if cap_check["capBottom"] > 901 or cap_check["capTop"] < 0 or cap_check["clipped"]:
                    err("gcapture.caption_clipped", f"capture-mode beat {cb_idx} caption dock clipped")
                if cap_check["capText"]:
                    if not cap_check["visible"]:
                        err("gcapture.caption_invisible", f"capture-mode beat {cb_idx} caption is invisible")
                    r_c, g_c, b_c, a_c = parse_rgba(cap_check["capColor"])
                    c_bg = parse_rgba(cap_check["dockBg"])[:3]
                    cr_cap = contrast_ratio(composite_rgba((r_c, g_c, b_c, a_c * cap_check["capOp"]), c_bg), c_bg)
                    if cr_cap < 4.5:
                        err("gcapture.caption_contrast", f"capture-mode beat {cb_idx} caption contrast {cr_cap:.2f} < 4.5")
            capture_audited = True
            cap_page.close()

            # 6. All-beat G-MOBILE 390x844 audit + tablist aria-selected check
            page.set_viewport_size({"width": 390, "height": 844})
            for mb in beats:
                b_idx = int(mb["index"])
                page.evaluate(f"() => window.__seekBeatSettled({b_idx})")
                mob = page.evaluate("""() => {
                    const stage = document.querySelector('.ex-stage-wrap').getBoundingClientRect();
                    const cap = document.getElementById('domCap').getBoundingClientRect();
                    const fs = parseFloat(getComputedStyle(document.getElementById('domCap')).fontSize || '0');
                    const sel = [...document.querySelectorAll('.ex-beat-pill')].find(b => b.getAttribute('aria-selected') === 'true');
                    return {
                        overlap: cap.top < stage.bottom - 1,
                        fs,
                        overflow: document.documentElement.scrollWidth > 392,
                        selectedIdx: sel ? Number(sel.dataset.beat) : -1,
                        capNonEmpty: (document.getElementById('cap-text').textContent || '').trim().length > 0
                    };
                }""")
                if mob["overlap"]:
                    err("gmobile.caption_overlap", f"390x844 beat {b_idx} DOM caption dock overlaps stage")
                if mob["fs"] < 14.0:
                    err("gmobile.caption_font", f"390x844 beat {b_idx} DOM caption font {mob['fs']:.1f}px < 14px")
                if mob["overflow"]:
                    err("gmobile.horiz_overflow", f"390x844 beat {b_idx} horizontal scroll overflow detected")
                if mob["selectedIdx"] != b_idx:
                    err("a11y.tablist_aria_selected", f"beat {b_idx} tab aria-selected mismatch (got {mob['selectedIdx']})")
                if not mob["capNonEmpty"]:
                    err("gmobile.empty_caption", f"390x844 beat {b_idx} has empty caption text")
            if out_dir:
                page.screenshot(path=str(out_dir / "mobile-390x844.png"), animations="disabled")

            if blocked_reqs:
                err("offline.blocked_request", f"blocked {len(blocked_reqs)} external/foreign request(s): {blocked_reqs[0][:80]}")
            if page_errors:
                err("runtime.js_error", "; ".join(page_errors))
            browser.close()
    except Exception as exc:
        return {
            "ok": False,
            "skipped": False,
            "capture_mode_audited": capture_audited,
            "artifact_sha256": artifact_digest,
            "errors": [{"code": "runtime.audit_exception", "msg": str(exc)}],
            "warnings": warnings,
        }

    result = {
        "ok": len(errors) == 0,
        "skipped": False,
        "capture_mode_audited": capture_audited,
        "mode": mode,
        "artifact_sha256": artifact_digest,
        "control_consequences": control_results,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }
    if report_out is not None:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        report_out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Playwright visual/behavioral audit for lj-explainer (v2.2).")
    ap.add_argument("html", type=Path, help="Built explainer HTML file")
    ap.add_argument("--out-dir", type=Path, default=None, help="Directory to write beat screenshots")
    ap.add_argument("--report-out", type=Path, default=None, help="Write JSON render report bound to artifact_sha256")
    ap.add_argument("--warn-morph", action="store_true", help="Downgrade G-MORPH failure to warning (study mode only)")
    args = ap.parse_args(argv)

    result = audit_html(args.html, args.out_dir, strict_morph=not args.warn_morph, report_out=args.report_out)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else (2 if result.get("skipped") else 1)


if __name__ == "__main__":
    raise SystemExit(main())
