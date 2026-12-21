"""Regression tests for unified _lj/_pixels.py, _lj/browser.py upgrades, and WF05 explainer routing."""
from __future__ import annotations

import importlib.util
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from _lj._pixels import contrast_ratio, decode_png_rgb, sample_10_slice_contrast  # noqa: E402
from _lj.planner import plan  # noqa: E402


def _make_solid_png(w: int, h: int, rgb: tuple[int, int, int]) -> bytes:
    """Create a valid 8-bit RGB PNG using stdlib zlib/struct only."""
    raw = bytearray()
    row = bytes(rgb) * w
    for _ in range(h):
        raw.append(0)
        raw.extend(row)

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")


class TestVisualSharedCore(unittest.TestCase):
    def test_wf05_supports_slides_web_and_explainer_via_cli(self):
        # Default medium remains slides for backward compatibility
        nodes_default = plan("WF05")
        deliver_default = next(n for n in nodes_default if n["id"] == "deliver")
        self.assertEqual(deliver_default["skill"], "lj-slides")

        # Explainer medium resolves cleanly via planner & CLI
        nodes_exp = plan("WF05", medium="explainer")
        deliver_exp = next(n for n in nodes_exp if n["id"] == "deliver")
        self.assertEqual(deliver_exp["skill"], "lj-explainer")

        cp = subprocess.run(
            [sys.executable, "-B", str(ROOT / "_lj" / "lj.py"), "plan", "WF05", "--medium", "explainer"],
            capture_output=True, text=True, check=True,
        )
        out = json.loads(cp.stdout)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(next(n for n in out["nodes"] if n["id"] == "deliver")["skill"], "lj-explainer")

        # Unrelated WF01 plan stays intact
        wf01 = plan("WF01")
        self.assertTrue(any(n["skill"] == "lj-question" for n in wf01))

    def test_stdlib_png_decoder_and_10_slice_contrast(self):
        bg_png = _make_solid_png(120, 40, (251, 249, 246))
        w, h, (buf, bpp) = decode_png_rgb(bg_png)
        self.assertEqual((w, h, bpp), (120, 40, 3))
        self.assertEqual((buf[0], buf[1], buf[2]), (251, 249, 246))

        # Dark ink passes, pale ink fails
        good = sample_10_slice_contrast(bg_png, [{"text": "OK", "fill": "#1F1D1A", "alpha": 1.0, "effSize": 22, "box": {"x": 10, "y": 10, "w": 80, "h": 20}}])
        self.assertEqual(good, [])
        bad = sample_10_slice_contrast(bg_png, [{"text": "Pale", "fill": "#E5E2DC", "alpha": 1.0, "effSize": 22, "box": {"x": 10, "y": 10, "w": 80, "h": 20}}])
        self.assertEqual(len(bad), 1)
        self.assertEqual(bad[0]["code"], "gcontrast.slice_low")
        # color(srgb 1 1 1) must parse as white (255,255,255), NOT black (1,1,1) -> contrast 1.0 on white!
        white_png = _make_solid_png(120, 40, (255, 255, 255))
        srgb_white = sample_10_slice_contrast(white_png, [{"text": "White", "fill": "color(srgb 1 1 1)", "alpha": 1.0, "effSize": 22, "box": {"x": 10, "y": 10, "w": 80, "h": 20}}])
        self.assertEqual(len(srgb_white), 1)
        self.assertEqual(srgb_white[0]["min_contrast"], 1.0)

    def test_shared_visual_reference_exists_and_stays_compact(self):
        shared_ref = ROOT / "_shared" / "visual-craft-and-motion.md"
        self.assertTrue(shared_ref.is_file())
        self.assertLessEqual(shared_ref.stat().st_size, 6500, "shared visual reference should stay compact (<= 6.5 KB)")
        explainer_skill = ROOT / "lj-explainer" / "SKILL.md"
        self.assertLessEqual(explainer_skill.stat().st_size, 2500, "lj-explainer/SKILL.md should match lean v5 budget")

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "optional playwright unavailable")
    def test_probe_controls_handles_symmetric_midpoint_and_cjk_audit(self):
        from playwright.sync_api import sync_playwright
        from _lj.browser import AUDIT_JS, launch_chromium, probe_controls, view

        html = """<!doctype html><html><body style="background:#FBF9F6;color:#1F1D1A;">
        <p style="font-family:monospace;font-size:18px;">裸等宽中文测试</p>
        <div style="display:none"><p style="font-family:monospace;font-size:18px;">隐藏中文不误报</p></div>
        <input type="range" id="sym" min="-1" max="1" step="0.1" value="0">
        <svg viewBox="0 0 200 100" width="200" height="100"><circle id="dot" cx="100" cy="50" r="10" fill="#0072B2"/></svg>
        <script>
          const s = document.getElementById('sym'), d = document.getElementById('dot');
          // Async rAF symmetric f(x) = x^2: min (-1) and max (+1) produce identical y=80, midpoint (0) produces y=20
          s.addEventListener('input', () => {
            const v = Number(s.value);
            requestAnimationFrame(() => d.setAttribute('cy', String(20 + 60 * v * v)));
          });
          fetch('https://example.invalid/api?token=TOPSECRET').catch(() => {});
        </script></body></html>"""
        with tempfile.TemporaryDirectory() as tmp:
            p_html = Path(tmp) / "sym.html"
            p_html.write_text(html, encoding="utf-8")
            blocked = []
            with sync_playwright() as pw:
                br = launch_chromium(pw)
                ctx = view(br, 800, 600, blocked, entry_file=p_html)
                pg = ctx.new_page()
                pg.goto(p_html.resolve().as_uri(), wait_until="load")
                res = probe_controls(pg)
                self.assertEqual(len(res), 1)
                self.assertTrue(res[0]["changed"], "async rAF symmetric slider with distinct midpoint must pass probe_controls")
                self.assertEqual(res[0]["distinct_states"], 2)
                audit = pg.evaluate(AUDIT_JS, {"vw": 800, "checkOverflow": True, "minFloorPx": 14, "carrier": "web", "rootSel": ""})
                self.assertEqual(audit["cjkBareMonospace"], ["裸等宽中文测试"], "only visible bare monospace CJK should trigger (hidden ignored)")
                self.assertTrue(blocked, "external fetch should be blocked")
                self.assertFalse(any("TOPSECRET" in b for b in blocked), "blocked diagnostics must redact query tokens")
                br.close()


if __name__ == "__main__":
    unittest.main()
