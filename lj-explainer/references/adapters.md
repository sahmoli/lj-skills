# Optional Adapters (TTS, MP4 Export, Series Split, Math Inserts)

`lj-explainer`'s core stays **100% Python 3.11+ stdlib + offline HTML5/SVG**. All external runtimes below are optional, capability-detected subprocess adapters.

## 1. Narration / TTS Adapter (Optional)

Beat-normalized choreography (`u ∈ [0, B]`) decouples stage math from speech speed:

| Engine | Mode | Strengths | Notes |
|---|---|---|---|
| **`kokoro-onnx`** | Local CPU (offline default) | Open weights, zero cloud API key | Verify local model files exist |
| **`edge-tts`** | Online opt-in | High-accuracy ZH + EN word-boundary timestamps | Explicit network consent required; never send private/embargoed drafts |
| **Bring-your-own `.wav`** | Local offline | Human voiceover | Supply per-beat durations in `manifest.json` |

**Audio hygiene**:
- Normalize narration uniformly to **`-14 LUFS`** (`TP ≤ -1.0 dBTP`, `LRA = 11`) via FFmpeg `loudnorm`.
- Update `beat.audioDurSec` and set `beat.durationSec = max(minHoldSec, audioDurSec + 0.35)`.
- When muxing into MP4, **never** truncate the final beat/caveat with `-shortest` if audio is shorter than the video: pad silence with `apad` and trim cleanly to exact `-t <video_duration>`.

## 2. Fail-Closed MP4 Exporter (`scripts/export_media.py`)

1. **Gate verification (before browser/FFmpeg)**:
   - Compute `artifact_sha256` directly over the **exact `--html` file bytes**.
   - Confirm embedded manifest matches any supplied sidecar (mismatch aborts).
   - **`study` mode**: refuse (`exit 2`) unless `--watermark-draft` is passed; run `study` static QA; burn `"STUDY DRAFT — DO NOT DISTRIBUTE"` **outside the HTML document** (via FFmpeg `drawbox`/`drawtext` or Pillow image overlay onto every frame).
   - **`film` mode**: run artifact-level `verify_static.py --mode film` on the exact HTML; require a passing `verify_render.py` report bound to `artifact_sha256` (either passed via `--render-report` or run live); require a **detached `--approval-file`** (`approved === true`, exact `artifact_sha256`, `scope` allowing export, and matching `audio_sha256` / `fps` when audio or custom fps is used). Reject missing explicitly requested `--audio`.
2. **Isolated deterministic capture**:
   - Launch Chromium with a Playwright network-deny route blocking all external/foreign requests (any blocked request fails the export).
   - Switch to `#capture-frame` (`__enterDeterministicCaptureMode()`), wait for `document.fonts.ready`, and capture `1600×900` frames **including both the stage and caption dock** so captions are never cropped below the viewport.
   - Step `window.__seek(t)` across `[0, durationSec]` and explicitly include the **final settled frame** (`settledT` of last beat).
   - Uses deterministic `page.screenshot(animations="disabled")` (reliable across Windows & Linux headless Chromium; compatible with HyperFrames virtual-clock timing).
3. **Atomic H.264 encode**:
   - Encode to a temporary `.mp4` with `-c:v libx264 -pix_fmt yuv420p -crf 18 -movflags +faststart` (never GIF), then atomically replace `--out` so interrupted encodes never leave corrupt partial files.

## 3. Multi-Film Web Series Optimization (Optional Production Pattern)

When publishing a multi-film web series (e.g., 5+ films sharing identical fonts/primitives), post-process immutable copies into a content-hashed `_series/` directory (splitting shared `>2 KB` scripts, large font CSS, and visually-lossless WebP images gated by `PSNR ≥ 42 dB` over both white and black backgrounds) with a `series-manifest.json` prefetch index, while keeping standalone offline `.html` builds for local archival.

## 4. Specialized Math / Complex Surface Adapter (Optional, `v1.1`)

- Prefer precompiled KaTeX/Typst inline `<svg>` fragments tagged with `data-math-token` (keeps `study` interactivity alive).
- Reserve **Manim** (`manim-ce`) for single-beat 3D vector fields or symbolic proofs SVG cannot honestly carry.
- If complex arbitrary path morphing is required, vendor a pinned local copy of GSAP/`MorphSVG` (zero CDN).
