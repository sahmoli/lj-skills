#!/usr/bin/env python3
"""Bake per-beat neural TTS narration MP3s as inline data:audio/mpeg URIs into an explainer manifest.

Optional dependency: `edge-tts` (install with `pip install edge-tts`).
Uses a pure-stdlib MPEG audio frame parser to measure exact MP3 duration (no ffmpeg required).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_explainer import load_strict_json  # noqa: E402

DEFAULT_VOICES = {
    "zh": "zh-CN-XiaoxiaoNeural",
    "en": "en-US-AndrewMultilingualNeural",
}

_BITRATES_V1_L3 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
_BITRATES_V2_L3 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]
_SAMPLE_RATES = {
    3: [44100, 48000, 32000],  # MPEG 1
    2: [22050, 24000, 16000],  # MPEG 2
    0: [11025, 12000, 8000],   # MPEG 2.5
}


def measure_mp3_duration_sec(data: bytes) -> float:
    """Compute exact MP3 duration in seconds via MPEG Layer-III frame headers (pure stdlib)."""
    n = len(data)
    i = 0
    if n >= 10 and data[:3] == b"ID3":
        size = ((data[6] & 0x7F) << 21) | ((data[7] & 0x7F) << 14) | ((data[8] & 0x7F) << 7) | (data[9] & 0x7F)
        i = 10 + size
    total_sec = 0.0
    while i + 4 <= n:
        if data[i] == 0xFF and (data[i + 1] & 0xE0) == 0xE0:
            ver = (data[i + 1] >> 3) & 0x03
            layer = (data[i + 1] >> 1) & 0x03
            br_idx = (data[i + 2] >> 4) & 0x0F
            sr_idx = (data[i + 2] >> 2) & 0x03
            pad = (data[i + 2] >> 1) & 0x01
            if ver in _SAMPLE_RATES and layer == 1 and 0 < br_idx < 15 and sr_idx < 3:
                sr = _SAMPLE_RATES[ver][sr_idx]
                br = (_BITRATES_V1_L3[br_idx] if ver == 3 else _BITRATES_V2_L3[br_idx]) * 1000
                samples = 1152 if ver == 3 else 576
                frame_len = int((samples // 8) * br / sr) + pad
                if frame_len >= 4 and i + frame_len <= n:
                    total_sec += samples / sr
                    i += frame_len
                    continue
        i += 1
    return round(total_sec, 2)


async def _synth_one(text: str, voice: str, rate: str, out_mp3: Path) -> None:
    import edge_tts

    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await comm.save(str(out_mp3))


async def bake_manifest_audio(
    manifest_path: Path,
    out_manifest: Path,
    voice: str | None = None,
    rate: str = "+4%",
    cache_dir: Path | None = None,
    pad_sec: float = 0.85,
) -> dict:
    try:
        import edge_tts  # noqa: F401
    except ImportError as exc:
        raise RuntimeError("edge-tts is not installed; install with `pip install edge-tts`") from exc

    manifest = load_strict_json(manifest_path)
    lang = str(manifest.get("lang", "en")).lower()
    chosen_voice = voice or DEFAULT_VOICES.get("zh" if lang.startswith("zh") else "en", DEFAULT_VOICES["en"])
    cdir = cache_dir or (out_manifest.parent / "_tts_cache")
    cdir.mkdir(parents=True, exist_ok=True)

    beats = manifest.get("beats") or []
    summary = []
    total_mp3_bytes = 0

    for idx, beat in enumerate(beats):
        text = str(beat.get("narration") or beat.get("caption") or "").strip()
        if not text:
            continue
        key = hashlib.sha256(f"{chosen_voice}|{rate}|{text}".encode("utf-8")).hexdigest()[:16]
        mp3_path = cdir / f"beat-{idx:02d}-{key}.mp3"
        if not mp3_path.is_file() or mp3_path.stat().st_size < 256:
            await _synth_one(text, chosen_voice, rate, mp3_path)
        raw = mp3_path.read_bytes()
        dur = measure_mp3_duration_sec(raw)
        total_mp3_bytes += len(raw)
        beat["audioDataUri"] = "data:audio/mpeg;base64," + base64.b64encode(raw).decode("ascii")
        if dur > 0:
            beat["audioDurSec"] = dur
            beat["durationSec"] = round(max(float(beat.get("durationSec") or 4.0), dur + pad_sec), 2)
        summary.append({"beat": idx + 1, "id": beat.get("id"), "mp3_bytes": len(raw), "audioDurSec": dur})

    out_manifest.parent.mkdir(parents=True, exist_ok=True)
    out_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "voice": chosen_voice,
        "rate": rate,
        "beats_baked": len(summary),
        "total_mp3_bytes": total_mp3_bytes,
        "out_manifest": str(out_manifest),
        "beats": summary,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Bake per-beat neural TTS MP3 audio into an explainer manifest.")
    ap.add_argument("--manifest", required=True, type=Path, help="Input manifest.json")
    ap.add_argument("--out", required=True, type=Path, help="Output manifest with inline audioDataUri fields")
    ap.add_argument("--voice", default=None, help="edge-tts voice name (default by manifest.lang)")
    ap.add_argument("--rate", default="+4%", help="Speaking rate adjustment (default: +4%%)")
    ap.add_argument("--cache-dir", type=Path, default=None, help="Optional MP3 cache directory")
    args = ap.parse_args(argv)

    try:
        res = asyncio.run(bake_manifest_audio(args.manifest, args.out, voice=args.voice, rate=args.rate, cache_dir=args.cache_dir))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
