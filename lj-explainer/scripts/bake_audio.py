#!/usr/bin/env python3
"""Bake per-beat neural TTS narration as inline data:audio/* URIs into an explainer manifest.

Engines:
  - edge   (default): Microsoft neural voices via `edge-tts` (pip install edge-tts), zero API key.
  - doubao (optional): Volcengine Doubao Seed-TTS 2.0/1.0 via REST (`VOLC_DOUBAO_VOICE_API_KEY`, pure stdlib).
  - gemini (optional): Google Gemini 2.5 Flash/Pro native TTS via REST (`GEMINI_API_KEY`, pure stdlib).

Uses a pure-stdlib MPEG frame parser / WAV header writer (no ffmpeg required).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import struct
import sys
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_explainer import load_strict_json  # noqa: E402

DEFAULT_EDGE_VOICES = {
    "zh": "en-US-AvaMultilingualNeural",
    "en": "en-US-AndrewMultilingualNeural",
}
DEFAULT_DOUBAO_VOICE = "zh_male_m191_uranus_bigtts"
DEFAULT_GEMINI_VOICE = "Sulafat"


def _load_secret(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if val:
        return val
    env_file = Path.home() / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                if k.strip() == name:
                    return v.strip().strip("\"'")
    return ""

_BITRATES_V1_L3 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
_BITRATES_V2_L3 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]
_SAMPLE_RATES = {
    3: [44100, 48000, 32000],
    2: [22050, 24000, 16000],
    0: [11025, 12000, 8000],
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


def _strip_mp3_tags(data: bytes) -> bytes:
    """Strip ID3v2 header and trailing ID3v1 tag so CBR MPEG frames concatenate cleanly."""
    i = 0
    if len(data) >= 10 and data[:3] == b"ID3":
        size = ((data[6] & 0x7F) << 21) | ((data[7] & 0x7F) << 14) | ((data[8] & 0x7F) << 7) | (data[9] & 0x7F)
        i = min(len(data), 10 + size)
    end = len(data)
    if end - i >= 128 and data[end - 128 : end - 125] == b"TAG":
        end -= 128
    return data[i:end]


def _pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1) -> bytes:
    byte_rate = sample_rate * channels * 2
    block_align = channels * 2
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(pcm_bytes), b"WAVE",
        b"fmt ", 16, 1, channels, sample_rate, byte_rate, block_align, 16,
        b"data", len(pcm_bytes),
    )
    return header + pcm_bytes


async def _synth_edge(text: str, voice: str, rate: str, out_mp3: Path) -> None:
    import edge_tts

    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await comm.save(str(out_mp3))


def _synth_doubao(text: str, voice: str, out_mp3: Path, resource_id: str | None = None) -> float:
    key = _load_secret("VOLC_DOUBAO_VOICE_API_KEY")
    if not key:
        raise RuntimeError("VOLC_DOUBAO_VOICE_API_KEY is not set in environment or ~/.env")
    if resource_id:
        rid = resource_id
    elif "uranus" in voice or "saturn" in voice:
        rid = "seed-tts-2.0"
    elif voice.startswith("S_"):
        rid = "seed-icl-2.0"
    else:
        rid = "seed-tts-1.0"
    url = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"
    payload = {
        "user": {"uid": "lj-explainer"},
        "req_params": {
            "text": text,
            "speaker": voice,
            "audio_params": {"format": "mp3", "sample_rate": 24000, "speech_rate": 0},
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": key,
            "X-Api-Resource-Id": rid,
            "X-Api-Request-Id": str(uuid.uuid4()),
        },
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        raw = resp.read().decode("utf-8", "ignore")
    chunks = []
    for ln in raw.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        obj = json.loads(ln)
        if obj.get("data"):
            chunks.append(base64.b64decode(obj["data"]))
        elif obj.get("code") not in (0, 20000000, None):
            raise RuntimeError(f"Doubao TTS error {obj.get('code')}: {obj.get('message')}")
    mp3_bytes = b"".join(chunks)
    if len(mp3_bytes) < 256:
        raise RuntimeError(f"Doubao TTS returned empty audio for speaker {voice!r} ({rid})")
    out_mp3.write_bytes(mp3_bytes)
    return measure_mp3_duration_sec(mp3_bytes)


def _synth_gemini(text: str, voice: str, model: str, lang: str, out_wav: Path) -> float:
    key = _load_secret("GEMINI_API_KEY") or _load_secret("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set in environment")
    style = (
        "用温和、自然、放松的一对一科研对话口吻朗读下面这段文字（绝不要播音腔）：\n"
        if lang.startswith("zh")
        else "Read the following explanation in a warm, natural, conversational scholarly tone:\n"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    payload = {
        "contents": [{"parts": [{"text": style + text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    pcm = base64.b64decode(data["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
    out_wav.write_bytes(_pcm16_to_wav(pcm, sample_rate=24000, channels=1))
    return round(len(pcm) / (24000 * 2), 2)


async def bake_manifest_audio(
    manifest_path: Path,
    out_manifest: Path,
    engine: str = "auto",
    voice: str | None = None,
    rate: str = "+0%",
    gemini_model: str = "gemini-2.5-flash-preview-tts",
    cache_dir: Path | None = None,
    pad_sec: float = 0.75,
) -> dict:
    manifest = load_strict_json(manifest_path)
    lang = str(manifest.get("lang", "en")).lower()
    if engine == "auto":
        engine = "doubao" if _load_secret("VOLC_DOUBAO_VOICE_API_KEY") else "edge"
    if engine == "edge":
        try:
            import edge_tts  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("edge-tts is not installed; install with `pip install edge-tts`") from exc
        chosen_voice = voice or DEFAULT_EDGE_VOICES.get("zh" if lang.startswith("zh") else "en", DEFAULT_EDGE_VOICES["en"])
    elif engine == "doubao":
        chosen_voice = voice or DEFAULT_DOUBAO_VOICE
    elif engine == "gemini":
        chosen_voice = voice or DEFAULT_GEMINI_VOICE
    else:
        raise ValueError(f"Unsupported engine: {engine!r}")

    cdir = cache_dir or (out_manifest.parent / "_tts_cache")
    cdir.mkdir(parents=True, exist_ok=True)

    beats = manifest.get("beats") or []
    summary = []
    total_bytes = 0

    for idx, beat in enumerate(beats):
        cues = beat.get("cues")
        if isinstance(cues, list) and cues and engine in ("edge", "doubao"):
            mp3_parts: list[bytes] = []
            cue_marks: list[dict] = []
            cursor = 0.0
            for c_idx, cue in enumerate(cues):
                c_text = str(cue.get("text") or "").strip() if isinstance(cue, dict) else str(cue).strip()
                c_label = str(cue.get("id") or f"c{c_idx + 1}") if isinstance(cue, dict) else f"c{c_idx + 1}"
                if not c_text:
                    continue
                ckey = hashlib.sha256(f"{engine}|{chosen_voice}|{rate}|{c_text}".encode("utf-8")).hexdigest()[:16]
                c_path = cdir / f"beat-{idx:02d}-cue-{c_idx:02d}-{ckey}.mp3"
                if not c_path.is_file() or c_path.stat().st_size < 256:
                    if engine == "edge":
                        await _synth_edge(c_text, chosen_voice, rate, c_path)
                    else:
                        _synth_doubao(c_text, chosen_voice, c_path)
                c_raw = _strip_mp3_tags(c_path.read_bytes())
                c_dur = measure_mp3_duration_sec(c_raw)
                mp3_parts.append(c_raw)
                cue_marks.append({"label": c_label, "startSec": round(cursor, 2), "endSec": round(cursor + c_dur, 2)})
                cursor += c_dur
            if not mp3_parts:
                continue
            raw = b"".join(mp3_parts)
            dur = round(cursor, 2)
            for cm in cue_marks:
                cm["u"] = round(cm["startSec"] / dur, 4) if dur > 0 else 0.0
            beat["cueMarks"] = cue_marks
            mime = "audio/mpeg"
            total_bytes += len(raw)
            beat["audioDataUri"] = f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
            if dur > 0:
                beat["audioDurSec"] = dur
                beat["durationSec"] = round(max(4.0, dur + pad_sec), 2)
            summary.append({"beat": idx + 1, "id": beat.get("id"), "cues": len(cue_marks), "audio_bytes": len(raw), "audioDurSec": dur})
            continue

        text = str(beat.get("narration") or beat.get("caption") or "").strip()
        if not text:
            continue
        key = hashlib.sha256(f"{engine}|{chosen_voice}|{rate}|{text}".encode("utf-8")).hexdigest()[:16]
        if engine == "edge":
            audio_path = cdir / f"beat-{idx:02d}-{key}.mp3"
            if not audio_path.is_file() or audio_path.stat().st_size < 256:
                await _synth_edge(text, chosen_voice, rate, audio_path)
            raw = audio_path.read_bytes()
            dur = measure_mp3_duration_sec(raw)
            mime = "audio/mpeg"
        elif engine == "doubao":
            audio_path = cdir / f"beat-{idx:02d}-{key}.mp3"
            if not audio_path.is_file() or audio_path.stat().st_size < 256:
                dur = _synth_doubao(text, chosen_voice, audio_path)
                raw = audio_path.read_bytes()
            else:
                raw = audio_path.read_bytes()
                dur = measure_mp3_duration_sec(raw)
            mime = "audio/mpeg"
        else:
            audio_path = cdir / f"beat-{idx:02d}-{key}.wav"
            if not audio_path.is_file() or audio_path.stat().st_size < 256:
                dur = _synth_gemini(text, chosen_voice, gemini_model, lang, audio_path)
                raw = audio_path.read_bytes()
            else:
                raw = audio_path.read_bytes()
                dur = round(max(0, len(raw) - 44) / (24000 * 2), 2)
            mime = "audio/wav"

        total_bytes += len(raw)
        beat["audioDataUri"] = f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
        if dur > 0:
            beat["audioDurSec"] = dur
            beat["durationSec"] = round(max(4.0, dur + pad_sec), 2)
        summary.append({"beat": idx + 1, "id": beat.get("id"), "audio_bytes": len(raw), "audioDurSec": dur})

    out_manifest.parent.mkdir(parents=True, exist_ok=True)
    out_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "engine": engine,
        "voice": chosen_voice,
        "rate": rate,
        "beats_baked": len(summary),
        "total_audio_bytes": total_bytes,
        "out_manifest": str(out_manifest),
        "beats": summary,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Bake per-beat neural TTS audio into an explainer manifest.")
    ap.add_argument("--manifest", required=True, type=Path, help="Input manifest.json")
    ap.add_argument("--out", required=True, type=Path, help="Output manifest with inline audioDataUri fields")
    ap.add_argument("--engine", choices=("auto", "edge", "doubao", "gemini"), default="auto", help="TTS engine (default: auto -> doubao if key present else edge)")
    ap.add_argument("--voice", default=None, help="Voice name (default by engine & manifest.lang)")
    ap.add_argument("--rate", default="+0%", help="edge-tts speaking rate (default: +0%%)")
    ap.add_argument("--gemini-model", default="gemini-2.5-flash-preview-tts", help="Gemini TTS model name")
    ap.add_argument("--cache-dir", type=Path, default=None, help="Optional audio cache directory")
    args = ap.parse_args(argv)

    try:
        res = asyncio.run(
            bake_manifest_audio(
                args.manifest,
                args.out,
                engine=args.engine,
                voice=args.voice,
                rate=args.rate,
                gemini_model=args.gemini_model,
                cache_dir=args.cache_dir,
            )
        )
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
