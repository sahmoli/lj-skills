"""Public synthetic fixtures for the default chart geometry gates."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

from _lj.browser import launch_chromium
from _lj.chart_geometry import inspect_page, inspect_vector


ROOT = Path(__file__).resolve().parents[1]
FRAME = '<rect x="20" y="20" width="120" height="80" fill="#eee" stroke="#444" stroke-width="2"/>'
POINTS = "".join(f'<circle cx="{x}" cy="{y}" r="5" fill="#20568a"/>'
                 for x, y in [(45, 39), (47, 40), (66, 72), (90, 60), (105, 76)])
TICK = '<text x="105" y="119" font-size="13">50</text>'


def chart(content):
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="450" height="300" viewBox="0 0 225 150">'
            f'<g transform="translate(20 10) rotate(6 80 60) scale(1 .9)">{content}</g></svg>')


@unittest.skipUnless(importlib.util.find_spec("playwright"), "requires local Playwright")
class ChartGeometryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright

        cls.runtime = sync_playwright().start()
        cls.addClassCleanup(cls.runtime.stop)
        try:
            cls.browser = launch_chromium(cls.runtime)
        except Exception as exc:
            raise unittest.SkipTest(f"requires local Chromium ({type(exc).__name__})") from exc
        cls.addClassCleanup(cls.browser.close)
        cls.page = cls.browser.new_page()

    def inspect(self, source):
        self.page.set_content(source)
        return inspect_page(self.page)

    def test_transformed_marks_stroke_and_nearby_ticks(self):
        edge = '<circle cx="135" cy="47" r="4" stroke="#000" stroke-width="3" />'
        outside = '<circle cx="143" cy="65" r="4" fill="#20568a"/>'
        tight = '<text x="105" y="109" font-size="13">50</text>'
        result = self.inspect(chart(FRAME + POINTS + edge + outside + tight))
        self.assertEqual(result["pointCount"], 7)
        self.assertEqual({item["code"] for item in result["findings"]},
                         {"point-ink-crosses-frame", "point-center-outside", "tick-clearance"})
        clean = self.inspect(chart(FRAME + POINTS + TICK))
        self.assertEqual(clean["status"], "screened")
        self.assertEqual(clean["pointCount"], 5)

    def test_paint_order_rounded_backing_and_clipping(self):
        backing = '<rect x="65" y="66" width="20" height="14" rx="4" fill="white" opacity=".92"/>'
        self.assertEqual(self.inspect(chart(FRAME + backing + POINTS))["findings"], [])
        self.assertEqual({f["code"] for f in self.inspect(chart(FRAME + POINTS + backing))["findings"]},
                         {"point-occluded-by-fill"})
        clip = ('<defs><clipPath id="crop"><rect x="0" y="0" width="100" height="100" '
                'transform="translate(3 0)"/></clipPath></defs>')
        result = self.inspect(chart(FRAME + clip + f'<g clip-path="url(#crop)">{POINTS}</g>'))
        self.assertIn("point-clipped", {f["code"] for f in result["findings"]})

    def test_progress_stroke_and_deliberate_backing(self):
        line = '<polyline points="35,85 105,61 135,55" stroke="#94501f" stroke-width="2" fill="none"/>'
        label = '<text x="53" y="80" font-size="16">75%</text>'
        backing = '<rect x="48" y="62" width="45" height="24" fill="white"/>'
        self.assertEqual(self.inspect(chart(line + label))["findings"][0]["code"], "stroke-through-label")
        self.assertEqual(self.inspect(chart(line + backing + label))["findings"], [])
        self.assertEqual(self.inspect(chart(label + line))["findings"][0]["code"], "stroke-through-label")

    def test_positioned_glyphs_and_halo_paint_order(self):
        label = ('<text x="50" y="67" font-family="Arial" font-size="23" stroke="white" '
                 'stroke-width="5" paint-order="stroke fill">'
                 '<tspan x="50">1</tspan><tspan x="100">0</tspan></text>')

        def trace(x, attrs=""):
            return f'<path d="M{x} 30V98" stroke="#9f2800" stroke-width="3" fill="none" {attrs}/>'

        over_glyph = trace(102)
        for transform in ("translate(2 3)", "translate(30 16) rotate(-12) scale(1.3 .83)"):
            for content, expected in (
                (label + over_glyph, "fail"),
                (over_glyph + label, "screened"),
                (label + trace(85), "screened"),
                (label + trace(102, 'opacity="0"'), "screened"),
                (label + trace(102, 'clip-path="url(#above)"') +
                 '<defs><clipPath id="above"><rect width="200" height="40"/></clipPath></defs>',
                 "screened"),
            ):
                with self.subTest(transform=transform, content=content):
                    result = self.inspect(chart(f'<g transform="{transform}">{content}</g>'))
                    self.assertEqual(result["status"], expected, result)
                    if expected == "fail":
                        self.assertEqual(result["findings"][0]["code"], "stroke-through-label")

    @unittest.skipUnless(importlib.util.find_spec("fitz"), "requires local PyMuPDF")
    def test_default_svg_and_pdf_halo_and_gap(self):
        halo = ('<text x="50" y="70" font-family="Arial" font-size="23" stroke="white" '
                'stroke-width="5" paint-order="stroke fill">38%</text>')
        split = ('<text x="50" y="70" font-family="Arial" font-size="23">'
                 '<tspan x="50">3</tspan><tspan x="100">8</tspan></text>')
        stroke = '<path d="M40 63H143" fill="none" stroke="#9f2800" stroke-width="3"/>'
        gap = '<path d="M79 35V100" fill="none" stroke="#9f2800" stroke-width="3"/>'
        with tempfile.TemporaryDirectory() as folder:
            svg = Path(folder) / "label.svg"
            pdf = svg.with_suffix(".pdf")
            for content, svg_status, expected in (
                (stroke + halo, "screened", 0), (halo + stroke, "fail", 1),
                (split + gap, "screened", 0), (split + split.replace('x="50"', 'x="52"'), None, 1),
            ):
                with self.subTest(content=content):
                    source = chart(content)
                    svg.write_text(source, encoding="utf8")
                    self.page.set_content(source)
                    self.page.pdf(path=str(pdf), width="480px", height="330px")
                    if svg_status is not None:
                        with ThreadPoolExecutor(max_workers=1) as executor:
                            result = executor.submit(inspect_vector, svg).result()
                        self.assertEqual(result["status"], svg_status, result)
                    run = subprocess.run([sys.executable, str(ROOT / "lj-figure/scripts/audit_layout.py"), str(pdf)],
                                         capture_output=True, encoding="utf8")
                    self.assertEqual(run.returncode, expected, run.stdout + run.stderr)

    @unittest.skipUnless(importlib.util.find_spec("fitz"), "requires local PyMuPDF")
    def test_native_pdf_text_stroke(self):
        import fitz

        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(max_workers=1) as executor:
            for overpaint in (False, True):
                with fitz.open() as document:
                    page = document.new_page(width=220, height=150)
                    if not overpaint:
                        page.draw_line((20, 62), (170, 62), color=(.6, 0, 0), width=2)
                    page.insert_text((60, 70), "38%", fontsize=24, color=(1, 1, 1), fill=(0, 0, 0),
                                     border_width=.17, render_mode=2)
                    if overpaint:
                        page.draw_line((20, 62), (170, 62), color=(.6, 0, 0), width=2)
                    path = Path(folder) / f"native-{overpaint}.pdf"
                    document.save(path)
                result = executor.submit(inspect_vector, path).result()
                self.assertEqual(result["status"], "fail" if overpaint else "screened", result)

    def test_default_cli_web_and_export(self):
        original = chart(FRAME + POINTS +
                         '<circle cx="142" cy="55" r="5" fill="#20568a"/>')
        with tempfile.TemporaryDirectory() as folder:
            html = Path(folder) / "plot.html"
            svg = html.with_suffix(".svg")
            pdf = html.with_suffix(".pdf")
            png = html.with_suffix(".png")
            html.write_text(original, encoding="utf-8")
            svg.write_text(original, encoding="utf-8")
            run = subprocess.run([sys.executable, str(ROOT / "lj-web/scripts/verify_web_layout.py"), str(html)],
                                 capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
            self.assertEqual(run.returncode, 1, run.stderr)
            evidence = json.loads(run.stdout)["viewports"]
            self.assertTrue(all(item["chart_geometry"]["status"] == "fail" for item in evidence.values()))
            self.page.set_content(original)
            self.page.screenshot(path=str(png))
            self.assertEqual(inspect_vector(png)["status"], "unverified")
            with ThreadPoolExecutor(max_workers=1) as executor:
                self.assertEqual(executor.submit(inspect_vector, svg).result()["findings"][0]["code"],
                                 "point-center-outside")
                paths = "".join(
                    f'<path transform="translate({x} {y})" d="M5 0A5 5 0 1 1 -5 0A5 5 0 1 1 5 0Z"/>'
                    for x, y in [(45, 39), (66, 72), (90, 60), (142, 55)])
                svg.write_text(chart(FRAME + paths), encoding="utf-8")
                self.assertEqual(executor.submit(inspect_vector, svg).result()["findings"][0]["code"],
                                 "point-center-outside")
                if importlib.util.find_spec("fitz"):
                    self.page.pdf(path=str(pdf), width="480px", height="330px")
                    self.assertEqual(executor.submit(inspect_vector, pdf).result()["findings"][0]["code"],
                                     "point-center-outside")
