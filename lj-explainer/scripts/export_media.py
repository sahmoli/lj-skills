#!/usr/bin/env python3
"""Fail-closed MP4 exporter adapter for lj-explainer (v2.1).

Hardened release integrity properties:
  - Snapshots `--html` and optional `--audio` ONCE into a private temp directory before hashing,
    auditing, capturing, and encoding (eliminates TOCTOU file-swap races).
  - Study mode: requires `--watermark-draft`, runs study static QA on snapshot, and requires a
    readable external draft watermark (Pillow text stamp on captured frames OR FFmpeg `drawtext`
    if compiled with libfreetype; refuses if neither readable watermark path is available).
  - Film mode: requires artifact-level static QA, passing Playwright capture-mode render QA
    (`skipped === false`, `capture_mode_audited === true`, matching `artifact_sha256`), and a
    detached `--approval-file` (`approved === true`, `scope in {"export_mp4", "all"}`, matching
    `artifact_sha256`, `fps`, `audio_sha256`, plus optional HMAC-SHA256 verification when
    `LJ_APPROVAL_HMAC_KEY` is configured by the release environment).
  - Explicit FFmpeg stream mapping (`-map 0:v:0` and `-map 1:a:0`), `-14 LUFS` loudnorm with
    `apad` + exact duration, context-wide Playwright network/WS guard + `pageerror` check, and
    unique per-job staging file atomically promoted via `os.replace()`.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from build_explainer import file_sha256, load_strict_json  # noqa: E402
from verify_render import audit_html  # noqa: E402
from verify_static import check_artifact  # noqa: E402

VALID_APPROVAL_SCOPES = {"export_mp4", "all"}
WATERMARK_TEXT = "STUDY DRAFT - DO NOT DISTRIBUTE"


def _stamp_draft_watermark_png(png_path: Path) -> bool:
    """Stamp tamper-proof readable watermark directly onto captured PNG pixels outside HTML/DOM."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return False
    im = Image.open(png_path).convert("RGBA")
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    box = (im.width - 440, 18, im.width - 18, 62)
    draw.rectangle(box, fill=(158, 74, 36, 230))
    draw.text((box[0] + 16, box[1] + 14), WATERMARK_TEXT, fill=(255, 255, 255, 255))
    out = Image.alpha_composite(im, overlay).convert("RGB")
    out.save(png_path, "PNG")
    return True


def _ffmpeg_has_drawtext(ffmpeg_bin: str) -> bool:
    try:
        cp = subprocess.run([ffmpeg_bin, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=10)
        return " drawtext " in cp.stdout
    except Exception:
        return False


def _verify_approval_hmac(approval: dict) -> tuple[bool, str]:
    """Optional cryptographic verification when release host sets LJ_APPROVAL_HMAC_KEY."""
    secret = os.environ.get("LJ_APPROVAL_HMAC_KEY", "").strip()
    if not secret:
        return True, "hmac-not-configured"
    sig = str(approval.get("hmac_sha256", "")).strip()
    if not sig:
        return False, "REFUSED: LJ_APPROVAL_HMAC_KEY is configured, but approval.hmac_sha256 is missing"
    payload = json.dumps(
        {k: v for k, v in approval.items() if k != "hmac_sha256"},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return False, "REFUSED: approval.hmac_sha256 signature verification failed"
    return True, "hmac-verified"


def check_export_gate(
    html_path: Path,
    manifest_path: Path | None = None,
    approval_path: Path | None = None,
    render_report_path: Path | None = None,
    source_text_path: Path | None = None,
    figures_dir: Path | None = None,
    audio_path: Path | None = None,
    fps: int = 30,
    watermark_draft: bool = False,
    run_live_render_if_missing: bool = False,
) -> tuple[bool, str, dict]:
    if not html_path.is_file():
        return False, f"REFUSED: HTML artifact not found: {html_path}", {}
    if type(fps) is not int or fps <= 0 or fps > 120:
        return False, f"REFUSED: fps must be an integer in [1, 120], got {fps!r}", {}
    if audio_path is not None and not audio_path.is_file():
        return False, f"REFUSED: requested audio file not found: {audio_path}", {}

    artifact_digest = file_sha256(html_path)
    audio_digest = file_sha256(audio_path) if audio_path is not None else None

    pre_static = check_artifact(
        html_path=html_path,
        manifest_path=manifest_path,
        source_text_path=source_text_path,
        figures_dir=figures_dir,
    )
    mode = pre_static.get("mode", "study")

    if mode == "study":
        if not watermark_draft:
            return (
                False,
                "REFUSED: study-mode export requires --watermark-draft (promote to film mode with detached approval for clean MP4)",
                {"mode": mode, "artifact_sha256": artifact_digest},
            )
        if not pre_static["ok"]:
            codes = ", ".join(e["code"] for e in pre_static.get("errors", [])[:5])
            return False, f"REFUSED: study static QA failed ({pre_static['error_count']} error(s): {codes})", pre_static
        return True, "study-watermark-draft", {"mode": mode, "artifact_sha256": artifact_digest}

    if mode != "film":
        return False, f"REFUSED: invalid mode {mode!r}", pre_static

    if not pre_static["ok"]:
        codes = ", ".join(e["code"] for e in pre_static.get("errors", [])[:5])
        return False, f"REFUSED: film static QA failed ({pre_static['error_count']} error(s): {codes})", pre_static

    if approval_path is None or not approval_path.is_file():
        return False, "REFUSED: film export requires a detached --approval-file outside the manifest", {"artifact_sha256": artifact_digest}
    try:
        approval = load_strict_json(approval_path)
    except ValueError as exc:
        return False, f"REFUSED: invalid approval JSON: {exc}", {}

    hmac_ok, hmac_msg = _verify_approval_hmac(approval)
    if not hmac_ok:
        return False, hmac_msg, {}

    if approval.get("approved") is not True:
        return False, "REFUSED: approval record requires literal approved === true", {}
    if str(approval.get("artifact_sha256", "")).strip() != artifact_digest:
        return (
            False,
            f"REFUSED: approval artifact_sha256 mismatch (recorded {str(approval.get('artifact_sha256', ''))[:12]} != actual {artifact_digest[:12]})",
            {"artifact_sha256": artifact_digest},
        )
    if approval.get("scope") not in VALID_APPROVAL_SCOPES:
        return False, f"REFUSED: approval scope {approval.get('scope')!r} does not authorize MP4 export (expected 'export_mp4' or 'all')", {}
    if not isinstance(approval.get("approver"), str) or not approval["approver"].strip():
        return False, "REFUSED: approval record requires non-empty approver", {}
    if not isinstance(approval.get("approver_quote"), str) or not approval["approver_quote"].strip():
        return False, "REFUSED: approval record requires non-empty approver_quote", {}
    if type(approval.get("fps")) is not int or approval["fps"] != fps:
        return False, f"REFUSED: approval must explicitly bind integer fps={fps} (got {approval.get('fps')!r})", {}
    if manifest_path is not None and approval.get("manifest_sha256"):
        if str(approval["manifest_sha256"]).strip() != file_sha256(manifest_path):
            return False, "REFUSED: approval.manifest_sha256 does not match supplied sidecar manifest", {}
    if audio_digest is not None:
        if str(approval.get("audio_sha256", "")).strip() != audio_digest:
            return False, "REFUSED: requested --audio does not match approval.audio_sha256", {}
    elif approval.get("audio_sha256"):
        return False, "REFUSED: approval binds an audio track, but --audio was omitted", {}

    render_res: dict | None = None
    if render_report_path is not None:
        if not render_report_path.is_file():
            return False, f"REFUSED: render report not found: {render_report_path}", {}
        try:
            render_res = load_strict_json(render_report_path)
        except ValueError as exc:
            return False, f"REFUSED: invalid render report JSON: {exc}", {}
        if approval.get("render_report_sha256") and str(approval["render_report_sha256"]).strip() != file_sha256(render_report_path):
            return False, "REFUSED: render report digest does not match approval.render_report_sha256", {}
    elif run_live_render_if_missing:
        render_res = audit_html(html_path, strict_morph=True)
    else:
        return False, "REFUSED: film export requires passing Playwright render QA (--render-report or live render)", {"artifact_sha256": artifact_digest}

    if render_res.get("skipped") is not False or render_res.get("ok") is not True or render_res.get("capture_mode_audited") is not True:
        return (
            False,
            f"REFUSED: Playwright capture-mode render QA did not pass (ok={render_res.get('ok')}, skipped={render_res.get('skipped')}, capture_mode_audited={render_res.get('capture_mode_audited')})",
            render_res,
        )
    if render_res.get("artifact_sha256") != artifact_digest:
        return False, "REFUSED: render report artifact_sha256 does not match target HTML bytes", render_res

    return True, "film-approved", {"mode": "film", "artifact_sha256": artifact_digest, "audio_sha256": audio_digest}


def export_mp4(
    html_path: Path,
    out_mp4: Path,
    manifest_path: Path | None = None,
    approval_path: Path | None = None,
    render_report_path: Path | None = None,
    source_text_path: Path | None = None,
    figures_dir: Path | None = None,
    fps: int = 30,
    audio_path: Path | None = None,
    watermark_draft: bool = False,
    dry_run: bool = False,
) -> dict:
    if not html_path.is_file():
        return {"ok": False, "exit_code": 2, "error": f"REFUSED: HTML artifact not found: {html_path}"}
    if audio_path is not None and not audio_path.is_file():
        return {"ok": False, "exit_code": 2, "error": f"REFUSED: requested audio file not found: {audio_path}"}

    # Snapshot inputs ONCE into a private temp dir to eliminate TOCTOU races between gate & encode
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        snap_html = tmp_dir / "snapshot.html"
        shutil.copyfile(html_path, snap_html)
        snap_audio: Path | None = None
        if audio_path is not None:
            snap_audio = tmp_dir / f"audio{audio_path.suffix or '.bin'}"
            shutil.copyfile(audio_path, snap_audio)

        ok, status, meta_info = check_export_gate(
            html_path=snap_html,
            manifest_path=manifest_path,
            approval_path=approval_path,
            render_report_path=render_report_path,
            source_text_path=source_text_path,
            figures_dir=figures_dir,
            audio_path=snap_audio,
            fps=fps,
            watermark_draft=watermark_draft,
            run_live_render_if_missing=not dry_run and render_report_path is None,
        )
        if not ok:
            return {"ok": False, "exit_code": 2, "error": status, "details": meta_info}

        if dry_run:
            return {"ok": True, "dry_run": True, "gate": status, **meta_info}

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return {"ok": False, "exit_code": 3, "error": "ffmpeg not found on PATH (optional media dependency)"}

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return {"ok": False, "exit_code": 3, "error": "playwright not installed (optional browser dependency)"}

        # Ensure full Pillow Image+ImageDraw OR FFmpeg drawtext BEFORE encoding study draft
        has_pil = False
        try:
            from PIL import Image, ImageDraw  # noqa: F401
            has_pil = True
        except ImportError:
            has_pil = False
        has_drawtext = _ffmpeg_has_drawtext(ffmpeg) if (watermark_draft and not has_pil) else False
        if watermark_draft and not has_pil and not has_drawtext:
            return {"ok": False, "exit_code": 3, "error": "REFUSED: readable study draft watermark requires Pillow (Image+ImageDraw) or FFmpeg drawtext"}

        frames_dir = tmp_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        target_uri = snap_html.resolve().as_uri()
        blocked_reqs: list[str] = []
        page_errors: list[str] = []

        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={"width": 1600, "height": 900}, device_scale_factor=1)

            def _route_guard(route):
                url = route.request.url
                clean = url.split("?", 1)[0].split("#", 1)[0]
                if clean == target_uri or url.startswith(("data:", "blob:")):
                    route.continue_()
                else:
                    blocked_reqs.append(url)
                    route.abort()

            context.route("**/*", _route_guard)
            if hasattr(context, "route_web_socket"):
                context.route_web_socket("**/*", lambda ws: (blocked_reqs.append(f"ws:{ws.url}"), ws.close()))

            page = context.new_page()
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.goto(target_uri + "?qa=1", wait_until="load")
            page.evaluate("() => document.fonts && document.fonts.ready")
            page.evaluate("() => window.__enterDeterministicCaptureMode && window.__enterDeterministicCaptureMode()")
            meta = page.evaluate("() => window.__getMeta()")
            duration = float(meta["durationSec"])
            beats = meta.get("beats") or []
            if duration <= 0 or not beats:
                browser.close()
                return {"ok": False, "exit_code": 1, "error": "cannot export empty or zero-duration timeline"}

            # Verify capture-frame dimensions before recording
            fdims = page.evaluate("() => { const r = document.getElementById('capture-frame').getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; }")
            if fdims != [1600, 900]:
                browser.close()
                return {"ok": False, "exit_code": 2, "error": f"REFUSED: capture-frame dimensions {fdims} != [1600, 900]"}

            total_frames = max(2, int(round(duration * fps)) + 1)
            capture_loc = page.locator("#capture-frame")

            for f in range(total_frames):
                if f == total_frames - 1:
                    page.evaluate(f"() => window.__seekBeatSettled({len(beats) - 1})")
                else:
                    t_sec = min(duration - 0.001, f / fps)
                    page.evaluate(f"() => window.__seek({t_sec:.6f})")
                frame_path = frames_dir / f"frame-{f:06d}.png"
                capture_loc.screenshot(path=str(frame_path), animations="disabled")
                if watermark_draft and has_pil:
                    if not _stamp_draft_watermark_png(frame_path):
                        browser.close()
                        return {"ok": False, "exit_code": 2, "error": "REFUSED: failed to stamp external draft watermark onto captured frame"}
            browser.close()

        if blocked_reqs:
            return {"ok": False, "exit_code": 2, "error": f"REFUSED: blocked external request during capture ({blocked_reqs[0][:80]})"}
        if page_errors:
            return {"ok": False, "exit_code": 2, "error": f"REFUSED: JS pageerror during capture ({page_errors[0][:80]})"}

        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        exact_dur = total_frames / float(fps)

        cmd = [ffmpeg, "-y", "-framerate", str(fps), "-i", str(frames_dir / "frame-%06d.png")]
        if snap_audio is not None:
            cmd += ["-i", str(snap_audio), "-map", "0:v:0", "-map", "1:a:0"]
        else:
            cmd += ["-map", "0:v:0"]

        if watermark_draft and not has_pil and has_drawtext:
            cmd += [
                "-vf",
                f"drawbox=x=iw-440:y=18:w=422:h=44:color=0x9E4A24@0.9:t=fill,"
                f"drawtext=text='{WATERMARK_TEXT}':fontcolor=white:fontsize=20:x=iw-424:y=30",
            ]

        if snap_audio is not None:
            cmd += ["-af", "loudnorm=I=-14:TP=-1.0:LRA=11,apad", "-c:a", "aac", "-t", f"{exact_dur:.4f}"]
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-movflags", "+faststart"]

        with tempfile.NamedTemporaryFile(dir=out_mp4.parent, prefix=".ex-stage-", suffix=".mp4", delete=False) as tf:
            tmp_mp4 = Path(tf.name)
        cmd.append(str(tmp_mp4))

        try:
            subprocess.run(cmd, check=True, capture_output=True)
            os.replace(tmp_mp4, out_mp4)
        finally:
            if tmp_mp4.exists():
                tmp_mp4.unlink(missing_ok=True)

    return {
        "ok": True,
        "gate": status,
        "output": str(out_mp4),
        "output_sha256": file_sha256(out_mp4),
        "fps": fps,
        "frames": total_frames,
        **meta_info,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fail-closed MP4 exporter for lj-explainer (v2.1).")
    ap.add_argument("--html", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--manifest", type=Path, default=None)
    ap.add_argument("--approval-file", type=Path, default=None, help="Detached human approval JSON binding artifact_sha256")
    ap.add_argument("--render-report", type=Path, default=None, help="Passing verify_render.py JSON report for this artifact_sha256")
    ap.add_argument("--source-text", type=Path, default=None)
    ap.add_argument("--figures-dir", type=Path, default=None)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--audio", type=Path, default=None)
    ap.add_argument("--watermark-draft", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    res = export_mp4(
        html_path=args.html,
        out_mp4=args.out,
        manifest_path=args.manifest,
        approval_path=args.approval_file,
        render_report_path=args.render_report,
        source_text_path=args.source_text,
        figures_dir=args.figures_dir,
        fps=args.fps,
        audio_path=args.audio,
        watermark_draft=args.watermark_draft,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else int(res.get("exit_code", 1))


if __name__ == "__main__":
    raise SystemExit(main())
