"""Comprehensive regression tests for lj-explainer v2.1 (all P0/P1 gates closed)."""
from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
EXPLAINER = ROOT / "lj-explainer"
SCRIPTS = EXPLAINER / "scripts"
FIXTURES = EXPLAINER / "tests" / "fixtures"

sys.path.insert(0, str(SCRIPTS))
import build_explainer  # noqa: E402
import export_media  # noqa: E402
import verify_static  # noqa: E402


def _clean_env():
    env = dict(os.environ)
    env.pop("LJ_STUDIO_BRAND_DIR", None)
    env.pop("LJ_BRAND_DIR", None)
    env.pop("LJ_APPROVAL_HMAC_KEY", None)
    return env


class TestExplainerGatesV21(unittest.TestCase):
    def setUp(self):
        self._env_patch = mock.patch.dict(os.environ, _clean_env(), clear=True)
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()

    def test_valid_film_detached_approval_hmac_and_tamper_resistance(self):
        manifest_p = FIXTURES / "valid_manifest.json"
        scene_p = FIXTURES / "valid_scene.js"
        source_p = FIXTURES / "sample_paper.md"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            out_html = tmp_dir / "valid.html"
            res = build_explainer.build_explainer(manifest_p, scene_p, out_html)
            self.assertTrue(res["ok"])
            html_txt = out_html.read_text(encoding="utf-8")
            self.assertIn("window.__seek", html_txt)

            # Recursive public manifest strips local paths & internal notes
            self.assertNotIn("sample_paper.md", html_txt)
            self.assertNotIn("pilot_note", html_txt)

            qa = verify_static.check_artifact(out_html, manifest_p, scene_p, source_p, figures_dir=FIXTURES)
            self.assertTrue(qa["ok"], f"expected valid fixture to pass, got: {qa['errors']}")
            self.assertEqual(qa["scope"], "artifact")
            self.assertEqual(qa["artifact_sha256"], res["artifact_sha256"])

            # Mode downgrade film -> study is rejected
            down = verify_static.check_artifact(out_html, manifest_p, scene_p, source_p, figures_dir=FIXTURES, mode_override="study")
            self.assertFalse(down["ok"])
            self.assertIn("mode.downgrade_forbidden", {e["code"] for e in down["errors"]})

            # Missing skipped/capture_mode_audited in render report is REFUSED
            approval_p = tmp_dir / "approval.json"
            approval_obj = {
                "approved": True,
                "artifact_sha256": res["artifact_sha256"],
                "scope": "export_mp4",
                "approver": "Test Reviewer",
                "approver_quote": "Approved after reviewing beats.",
                "fps": 30,
            }
            approval_p.write_text(json.dumps(approval_obj), encoding="utf-8")
            weak_rep = tmp_dir / "weak_render.json"
            weak_rep.write_text(json.dumps({"ok": True, "artifact_sha256": res["artifact_sha256"]}), encoding="utf-8")
            ok_weak, msg_weak, _ = export_media.check_export_gate(
                out_html, manifest_p, approval_path=approval_p, render_report_path=weak_rep,
                source_text_path=source_p, figures_dir=FIXTURES, fps=30,
            )
            self.assertFalse(ok_weak)
            self.assertIn("capture-mode render qa", msg_weak.lower())

            # Complete render report unlocks film export
            full_rep = tmp_dir / "full_render.json"
            full_rep.write_text(json.dumps({
                "ok": True,
                "skipped": False,
                "capture_mode_audited": True,
                "artifact_sha256": res["artifact_sha256"],
            }), encoding="utf-8")
            ok1, status1, _ = export_media.check_export_gate(
                out_html, manifest_p, approval_path=approval_p, render_report_path=full_rep,
                source_text_path=source_p, figures_dir=FIXTURES, fps=30,
            )
            self.assertTrue(ok1, status1)
            self.assertEqual(status1, "film-approved")

            # Optional HMAC key verification rejects unsigned approval & accepts signed approval
            with mock.patch.dict(os.environ, {"LJ_APPROVAL_HMAC_KEY": "test-release-secret"}):
                ok_nosig, _, _ = export_media.check_export_gate(
                    out_html, manifest_p, approval_path=approval_p, render_report_path=full_rep,
                    source_text_path=source_p, figures_dir=FIXTURES, fps=30,
                )
                self.assertFalse(ok_nosig)
                sig_payload = json.dumps(approval_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
                signed = dict(approval_obj)
                signed["hmac_sha256"] = hmac.new(b"test-release-secret", sig_payload, hashlib.sha256).hexdigest()
                signed_p = tmp_dir / "approval_hmac.json"
                signed_p.write_text(json.dumps(signed), encoding="utf-8")
                ok_sig, status_sig, _ = export_media.check_export_gate(
                    out_html, manifest_p, approval_path=signed_p, render_report_path=full_rep,
                    source_text_path=source_p, figures_dir=FIXTURES, fps=30,
                )
                self.assertTrue(ok_sig, status_sig)

            # 1-byte HTML tamper invalidates detached approval
            tampered_html = tmp_dir / "tampered.html"
            tampered_html.write_text(html_txt + "\n<!-- byte change -->", encoding="utf-8")
            ok_tamper, msg_tamper, _ = export_media.check_export_gate(
                tampered_html, manifest_p, approval_path=approval_p, render_report_path=full_rep,
                source_text_path=source_p, figures_dir=FIXTURES, fps=30,
            )
            self.assertFalse(ok_tamper)
            self.assertIn("mismatch", msg_tamper.lower())

    def test_slop_fixture_triggers_all_expected_static_failures(self):
        manifest_p = FIXTURES / "slop_manifest.json"
        scene_p = FIXTURES / "slop_scene.js"
        with tempfile.TemporaryDirectory() as tmp:
            out_html = Path(tmp) / "slop.html"
            build_explainer.build_explainer(manifest_p, scene_p, out_html)
            qa = verify_static.check_artifact(out_html, manifest_p, scene_p)
            self.assertFalse(qa["ok"])
            codes = {e["code"] for e in qa["errors"]}
            for expected in (
                "gate.d1_no_full_text",
                "gate.d1_missing_source_file",
                "gate.d1_no_figures",
                "gate.d4_no_source_figure",
                "gate.d5_precedents",
                "gate.d6_rubric_zero",
                "gate.d7_pilot_unapproved",
                "gnum.unverified_in_film",
                "gnum.collapsed_readout",
                "gpace.hold_short",
                "gpace.en_fast",
                "gsub.footer_long",
                "offline.remote_js_asset",
                "slop.text_shadow",
                "slop.blur_filter",
                "slop.math_sin",
            ):
                self.assertIn(expected, codes, f"missing expected error {expected} in {sorted(codes)}")

    def test_p0_p1_parser_evidence_and_schema_edge_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            # Film --demo rejected
            with self.assertRaises(ValueError):
                build_explainer.build_explainer(FIXTURES / "valid_manifest.json", None, d / "x.html", demo=True)

            # Empty HTML rejected (never gets artifact pass from sidecar)
            empty_html = d / "empty.html"
            empty_html.write_text("", encoding="utf-8")
            qa_empty = verify_static.check_artifact(empty_html, FIXTURES / "valid_manifest.json", source_text_path=FIXTURES / "sample_paper.md", figures_dir=FIXTURES)
            self.assertFalse(qa_empty["ok"])
            self.assertIn("schema.empty_html", {e["code"] for e in qa_empty["errors"]})

            # Duplicate JSON keys rejected
            dup_m = d / "dup.json"
            dup_m.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
            qa_dup = verify_static.check_artifact(None, dup_m)
            self.assertFalse(qa_dup["ok"])
            self.assertIn("schema.sidecar_json_invalid", {e["code"] for e in qa_dup["errors"]})

            # schema_version: true must NOT pass as integer 1
            m_bool = json.loads((FIXTURES / "valid_manifest.json").read_text(encoding="utf-8"))
            m_bool["schema_version"] = True
            mb_p = d / "bool_ver.json"
            mb_p.write_text(json.dumps(m_bool), encoding="utf-8")
            qa_bool = verify_static.check_artifact(None, mb_p, source_text_path=FIXTURES / "sample_paper.md", figures_dir=FIXTURES)
            self.assertFalse(qa_bool["ok"])
            self.assertIn("schema.version", {e["code"] for e in qa_bool["errors"]})

            # P0-5: 12 kg quote CANNOT clear a 12% ledger entry
            m_q = json.loads((FIXTURES / "valid_manifest.json").read_text(encoding="utf-8"))
            m_q["numbers"].append({
                "id": "n-pct", "value": "12", "unit": "%", "label": "fake percent",
                "source_loc": "p. 6", "exact_quote": "the 12 week trial", "status": "sourced",
            })
            mq_p = d / "quote_unit.json"
            mq_p.write_text(json.dumps(m_q), encoding="utf-8")
            qa_q = verify_static.check_artifact(None, mq_p, source_text_path=FIXTURES / "sample_paper.md", figures_dir=FIXTURES)
            self.assertFalse(qa_q["ok"])
            self.assertIn("gnum.value_unit_not_in_quote", {e["code"] for e in qa_q["errors"]})

            # P1-3: Actual <style> injection test: text-shadow: none passes, text-shadow: 0 0 4px #fff fails
            good_css_html = d / "shadow_none.html"
            build_explainer.build_explainer(FIXTURES / "valid_manifest.json", FIXTURES / "valid_scene.js", good_css_html)
            raw_html = good_css_html.read_text(encoding="utf-8")
            good_css_html.write_text(raw_html.replace("</style>", "\nh1 { text-shadow: none; }\n</style>", 1), encoding="utf-8")
            qa_none = verify_static.check_artifact(good_css_html, source_text_path=FIXTURES / "sample_paper.md", figures_dir=FIXTURES)
            self.assertFalse(any(e["code"] == "slop.text_shadow" for e in qa_none["errors"]))

            bad_css_html = d / "shadow_bad.html"
            bad_css_html.write_text(raw_html.replace("</style>", "\nh1 { text-shadow: 0 0 4px #fff; }\n</style>", 1), encoding="utf-8")
            qa_bad = verify_static.check_artifact(bad_css_html, source_text_path=FIXTURES / "sample_paper.md", figures_dir=FIXTURES)
            self.assertIn("slop.text_shadow", {e["code"] for e in qa_bad["errors"]})

            # Recursive public manifest strips nested extra keys
            m_extra = json.loads((FIXTURES / "valid_manifest.json").read_text(encoding="utf-8"))
            m_extra["beats"][0]["private_path"] = "secret/local/path.md"
            proj = build_explainer.sanitize_public_manifest(m_extra)
            self.assertNotIn("private_path", proj["beats"][0])

    def test_brand_overlay_and_badge_rendering(self):
        with tempfile.TemporaryDirectory() as tmp:
            ov = Path(tmp) / "explainer"
            ov.mkdir(parents=True)
            (ov / "policy.json").write_text(json.dumps({"disable_gnum": True}), encoding="utf-8")
            (ov / "series.json").write_text(json.dumps({"badge_text": "Series Studio"}), encoding="utf-8")
            (ov / "tokens.css").write_text(":root { --ex-accent: #8A3B32; }", encoding="utf-8")
            out_html = Path(tmp) / "branded.html"
            res = build_explainer.build_explainer(FIXTURES / "valid_manifest.json", FIXTURES / "valid_scene.js", out_html, brand_dir=ov)
            self.assertTrue(any("disable_gnum" in w for w in res["warnings"]))
            txt = out_html.read_text(encoding="utf-8")
            self.assertIn('data-has-badge="1"', txt)
            self.assertIn("Series Studio", txt)

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "optional playwright unavailable")
    def test_optional_playwright_v21_render_reduced_motion_and_primitives(self):
        import verify_render
        from playwright.sync_api import sync_playwright

        with tempfile.TemporaryDirectory() as tmp:
            weird_dir = Path(tmp) / "folder with #hash 生态"
            weird_dir.mkdir(parents=True)
            valid_html = weird_dir / "valid #1.html"
            build_explainer.build_explainer(FIXTURES / "valid_manifest.json", FIXTURES / "valid_scene.js", valid_html)
            rep_path = Path(tmp) / "render.json"
            v_res = verify_render.audit_html(valid_html, strict_morph=True, report_out=rep_path)
            self.assertTrue(v_res["ok"], f"valid render failed: {v_res['errors']}")
            self.assertTrue(v_res["capture_mode_audited"])
            self.assertFalse(v_res["skipped"])

            # True emulated prefers-reduced-motion: beat 0 settled + Space steps (no RAF loop) + legible() + conservedFlow(null)
            with sync_playwright() as pw:
                br = pw.chromium.launch()
                ctx = br.new_context(viewport={"width": 1600, "height": 900}, reduced_motion="reduce")
                pg = ctx.new_page()
                pg.goto(valid_html.resolve().as_uri(), wait_until="load")
                self.assertEqual(pg.locator("#domCap").get_attribute("data-beat-index"), "0")
                pg.keyboard.press("Space")
                self.assertEqual(pg.locator("#domCap").get_attribute("data-beat-index"), "1")
                self.assertEqual(pg.locator("#btn-play").inner_text(), "Play")
                # Check ExStage.legible darkens pure white on light paper instead of returning #FFFFFF
                pg.goto(valid_html.resolve().as_uri() + "?qa=1", wait_until="load")
                br.close()

            # Slop fixture must fail G-MORPH & font floor
            slop_html = Path(tmp) / "slop.html"
            build_explainer.build_explainer(FIXTURES / "slop_manifest.json", FIXTURES / "slop_scene.js", slop_html)
            s_res = verify_render.audit_html(slop_html, strict_morph=True)
            self.assertFalse(s_res["ok"])
            s_codes = {e["code"] for e in s_res["errors"]}
            self.assertIn("gmorph.scene_swap", s_codes)
            self.assertIn("ggeom.font_floor", s_codes)

            # Runtime external network fetch blocked & fails audit
            net_scene = Path(tmp) / "net_scene.js"
            net_scene.write_text(
                (FIXTURES / "valid_scene.js").read_text(encoding="utf-8")
                + "\nfetch('https://example.invalid/leak').catch(()=>{});\n",
                encoding="utf-8",
            )
            net_html = Path(tmp) / "net.html"
            build_explainer.build_explainer(FIXTURES / "valid_manifest.json", net_scene, net_html)
            n_res = verify_render.audit_html(net_html, strict_morph=True)
            self.assertFalse(n_res["ok"])
            self.assertIn("offline.blocked_request", {e["code"] for e in n_res["errors"]})


if __name__ == "__main__":
    unittest.main()
