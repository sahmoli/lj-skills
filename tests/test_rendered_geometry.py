"""Optional Chromium integration, with generated local fixtures and no external service."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from _lj.browser import AUDIT_JS, has_defects, launch_chromium, view

STYLE = """<!doctype html><meta charset="utf-8"><style>
body{margin:0;background:white;color:#151515;font:22px/1.4 sans-serif}
main{width:300px;height:130px;padding:10px;background:white}
</style>"""
SCENE = STYLE + """<main id="stage">Count <span>1</span></main>
<script>let n=1;document.onkeydown=e=>{
 if(e.key==='ArrowRight')n=Math.min(3,n+1);
 if(e.key==='ArrowLeft')n=Math.max(1,n-1);
 document.querySelector('span').textContent=n;
}</script>"""
DECK = STYLE + """<section class="slide on" id="one">Canopy</section>
<script>window.JL = {counts:[1], sceneIds:['one'],slides:[document.querySelector('section')],
 go(i,n){this.slides[0].textContent='Count '+n},seekStep(i,n,t){this.go(i,n)}};</script>"""


@unittest.skipUnless(importlib.util.find_spec("playwright"), "optional browser runtime unavailable")
class BrowserGeometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        manager = sync_playwright().start()
        cls.addClassCleanup(manager.stop)
        cls.browser = launch_chromium(manager)
        cls.addClassCleanup(cls.browser.close)

    def test_measured_text_and_svg_failures_are_distinct_from_color_preferences(self):
        denied = []
        ctx = view(self.browser, 390, 844, denied)
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        def inspect(html):
            page.set_content(STYLE + html)
            return page.evaluate(AUDIT_JS, {"vw": 390, "checkOverflow": True, "minFloorPx": 11.95,
                                            "carrier": "web", "rootSel": ""})
        self.assertFalse(has_defects(inspect("<main>Plain <em>white</em> paper.</main>")))
        bad = {
            "overlaps": '<p><span style="position:absolute">same</span><b style="position:absolute">place</b></p>',
            "microText": '<div style="transform:scale(.35)">Small</div>',
            "clippedText": '<div style="width:20px;overflow:hidden">truncated</div>',
            "lowContrast": '<main style="color:#ddd">pale</main>',
            "svgTextOverlaps": '<svg><text x="2" y="50">Site</text><text x="6" y="50">Year</text></svg>',
            "svgClippedText": '<svg width="80"><text x="78" y="30">Range</text></svg>',
            "horizontalOverflow": '<div style="width:600px">Wide</div>',
        }
        for kind, html in bad.items():
            with self.subTest(kind=kind):
                result = inspect(html)
                self.assertTrue(result[kind], result)
                self.assertTrue(has_defects(result))
        inspect('<img src="https://example.invalid/image">')
        self.assertTrue(denied)
        self.assertNotIn("example.invalid", str(denied))

    def test_offline_web_scene_and_filmstrip_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            def run(script, html, *args, code=0):
                f = home / "test.html"
                f.write_text(html, encoding="utf8")
                cmd = [sys.executable, "-X", "utf8", "-B", ROOT / script, f, *args]
                proc = subprocess.run(cmd, cwd=home, capture_output=True, timeout=45)
                self.assertEqual(proc.returncode, code, (proc.stdout + proc.stderr).decode("utf8", "replace")[-800:])
                return json.loads(proc.stdout)
            web = "lj-web/scripts/"
            slides = "lj-slides/scripts/"
            report = run(web + "verify_web_layout.py", STYLE + "<main>Open paper</main>")
            self.assertEqual(set(report["viewports"]), {"desktop", "mobile"})
            run(web + "render_audit.py", STYLE + "<main>Open paper</main>", "--out-dir", home / "web")
            self.assertEqual(len(list((home / "web").glob("*.png"))), 2)
            report = run(slides + "verify_scene.py", SCENE, home / "scene")
            self.assertEqual(report["stepsWalked"], 3)
            self.assertTrue(report["backParity"])
            broken = SCENE.replace("Math.max(1,n-1)", "n")
            self.assertFalse(run(slides + "verify_scene.py", broken, code=1)["backParity"])
            film = run(slides + "filmstrip_audit.py", DECK, "--out-dir", home / "film")
            self.assertEqual(film["steps_audited"], 2)
            self.assertEqual(len(film["filmstrips"]), 1)
            self.assertTrue(Path(film["filmstrips"][0]).is_file())


if __name__ == "__main__":
    unittest.main()
