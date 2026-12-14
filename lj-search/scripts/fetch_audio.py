#!/usr/bin/env python3
"""Legal public podcast/lecture resolver & local GPU ASR pipeline (`lj-search` v1.0).

Resolves public captions (YouTube) or public audio (Xiaoyuzhou og:audio/CDN, Apple iTunes API ->
RSS enclosure, direct RSS/audio URL, or local audio file), downloads with resume, runs local GPU
`faster-whisper` ASR with anti-hallucination filtering & CJK punctuation normalization, emits
timecode-anchored Markdown (`<!-- audio-tHH:MM:SS -->`) + `.txt` + `.srt` + `.segments.jsonl`,
and logs normalized records to `_provenance.jsonl`.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import html as htmlmod
import ipaddress
import json
import os
import re
import shutil
import site
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.policy import boundary, external_args, require_external
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SCRIPT_DIR), str(SHARED_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from corpus_schema import append_provenance, normalize_title_key, sha256_file  # noqa: E402
from cpu_guard import apply_cpu_guard, recommended_num_threads
from _lj.store import atomic_write, copy_frozen, digest_or_missing, report_conflicts
from _lj.jsonio import loads

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

HALLUCINATION_RE = re.compile(
    r"(请使用规范的中文标点|请不吝点赞|明镜与点点|字幕由.{0,16}提供|字幕志愿者|"
    r"Amara\.org|以下是普通话播客|节目中提到的名字有|感谢收看|订阅本频道|谢谢观看|"
    r"Subscribe\s+to\s+the\s+channel|Thanks\s+for\s+watching)",
    re.IGNORECASE,
)


def default_transcripts_dir() -> str:
    env_dir = os.environ.get("LJ_TRANSCRIPTS_DIR", "").strip()
    if env_dir:
        return env_dir
    return str(Path.cwd() / "transcripts")


def _is_non_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
        return bool(ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified)
    except ValueError:
        return True


def is_unsafe_url(url: str, resolve_dns: bool = False) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme.lower() not in ("http", "https"):
            return True
        host = (parsed.hostname or "").lower()
        if parsed.username is not None or not host or host in ("localhost", "127.0.0.1", "::1") or host.endswith((".local", ".internal")):
            return True
        try:
            ipaddress.ip_address(host)
            return _is_non_public_ip(host)
        except ValueError:
            if resolve_dns:
                try:
                    infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
                    return (not infos) or any(i[4] and _is_non_public_ip(str(i[4][0])) for i in infos)
                except OSError:
                    return True
        return False
    except Exception:
        return True


def format_timecode(sec: float) -> str:
    s_int = max(0, int(sec))
    h = s_int // 3600
    m = (s_int % 3600) // 60
    s = s_int % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def format_srt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    whole = int(sec)
    ms = int(round((sec - whole) * 1000))
    if ms >= 1000:
        whole += 1
        ms -= 1000
    h = whole // 3600
    m = (whole % 3600) // 60
    s = whole % 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def clean_cjk_punctuation(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"(?<=[\u4e00-\u9fff]),(?=[\u4e00-\u9fff\"'“”‘’])", "，", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff])\?(?=[\u4e00-\u9fff\"'“”‘’]?)", "？", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff])!(?=[\u4e00-\u9fff\"'“”‘’]?)", "！", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff]):(?=[\u4e00-\u9fff\"'“”‘’])", "：", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff]);(?=[\u4e00-\u9fff\"'“”‘’])", "；", t)
    t = re.sub(r"\s{2,}", " ", t)
    return t.strip()


def is_hallucination_segment(text: str, glossary_terms: list[str] | None = None) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if HALLUCINATION_RE.search(t):
        return True
    # Prompt-echo guard: segment consists almost entirely of concatenated glossary terms
    if glossary_terms and len(glossary_terms) >= 3:
        hits = sum(1 for g in glossary_terms if g and g in t)
        if hits >= 3 and len(t) <= sum(len(g) for g in glossary_terms) + 20:
            return True
    # Decoder repetition loop: short clause repeated 3+ times dominating segment
    parts = [p.strip() for p in re.split(r"[，。！？、,.!?]+", t) if len(p.strip()) >= 3]
    if len(parts) >= 3:
        top_clause, count = collections.Counter(parts).most_common(1)[0]
        if count >= 3 and count >= len(parts) - 1:
            return True
    return False


def apply_term_replacements(text: str, replace_map: dict[str, str] | None) -> str:
    if not replace_map:
        return text
    out = text
    for wrong, right in replace_map.items():
        if wrong:
            out = out.replace(wrong, right)
    return out


def extract_youtube_id(url: str) -> str | None:
    if not url:
        return None
    m = re.search(r"(?:youtube\.com/watch\?[^#\s]*v=|youtu\.be/|youtube\.com/shorts/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def extract_xiaoyuzhou_audio_from_html(html_text: str) -> dict[str, str]:
    """Extract public audio URL and metadata from Xiaoyuzhou Next.js SSR HTML."""
    audio_url = ""
    m_og = re.search(
        r'<meta[^>]+property=["\']og:audio["\'][^>]+content=["\']([^"\']+)["\']|'
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:audio["\']',
        html_text,
        re.I,
    )
    if m_og:
        audio_url = htmlmod.unescape((m_og.group(1) or m_og.group(2) or "").strip())
    if not audio_url:
        m_cdn = re.search(r'https://media\.xyzcdn\.net/[^\s"\'<>]+\.(?:m4a|mp3|wav)(?:\?[^\s"\'<>]*)?', html_text, re.I)
        if m_cdn:
            audio_url = htmlmod.unescape(m_cdn.group(0))
    title = ""
    m_title = re.search(
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']|<title>(.*?)</title>',
        html_text,
        re.I | re.S,
    )
    if m_title:
        title = htmlmod.unescape(re.sub(r"\s+", " ", (m_title.group(1) or m_title.group(2) or "")).strip())
    return {"audio_url": audio_url, "title": title}


def parse_rss_episodes(xml_bytes: bytes) -> list[dict[str, str]]:
    """Parse standard podcast RSS XML into episode dicts with enclosure audio URLs."""
    root = ET.fromstring(xml_bytes)
    channel = root.find("channel")
    show_title = ""
    if channel is not None:
        t_el = channel.find("title")
        show_title = (t_el.text or "").strip() if t_el is not None else ""
    episodes: list[dict[str, str]] = []
    for item in root.findall(".//item"):
        title = ((item.findtext("title") or "")).strip()
        enc = item.find("enclosure")
        audio_url = (enc.attrib.get("url") or "").strip() if enc is not None else ""
        link = (item.findtext("link") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        dur = ""
        for child in item:
            if child.tag.lower().endswith("duration") and child.text:
                dur = child.text.strip()
                break
        if audio_url:
            episodes.append({
                "show": show_title,
                "title": title,
                "audio_url": audio_url,
                "page_url": link,
                "pub_date": pub_date,
                "duration_label": dur,
            })
    return episodes


def match_rss_episode(episodes: list[dict[str, str]], query: str) -> dict[str, str] | None:
    if not episodes:
        return None
    if not (query or "").strip():
        return episodes[0]
    q_norm = normalize_title_key(query)
    q_toks = [t for t in q_norm.split() if t]
    best_score = -1.0
    best_ep: dict[str, str] | None = None
    for ep in episodes:
        t_raw = ep.get("title") or ""
        t_norm = normalize_title_key(t_raw)
        if q_norm and q_norm in t_norm:
            return ep
        if q_toks:
            hits = sum(1 for tok in q_toks if tok in t_norm)
            score = hits / len(q_toks)
        else:
            score = 0.0
        if score > best_score:
            best_score = score
            best_ep = ep
    return best_ep if best_score >= 0.35 else None


class _PublicMediaRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if is_unsafe_url(newurl, resolve_dns=True):
            raise ValueError("blocked non-public media redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_media(url, timeout):
    if is_unsafe_url(url, resolve_dns=True):
        raise ValueError("blocked non-public media source")
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
    return urllib.request.build_opener(_PublicMediaRedirect()).open(req, timeout=timeout)


def resolve_itunes_rss(show_name: str, timeout: int = 20) -> str:
    url = f"https://itunes.apple.com/search?term={urllib.parse.quote(show_name)}&entity=podcast&limit=5"
    with _open_media(url, timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    for res in data.get("results") or []:
        feed = (res.get("feedUrl") or "").strip()
        if feed and not is_unsafe_url(feed):
            return feed
    return ""


def fetch_url_bytes(url: str, timeout: int = 30) -> bytes:
    with _open_media(url, timeout) as resp:
        return resp.read(25 * 1024 * 1024)


def resolve_media_source(
    url: str = "",
    show: str = "",
    episode: str = "",
    audio_file: str = "",
) -> dict[str, str]:
    """Resolve public URL / show+episode / local file into an actionable media descriptor."""
    if audio_file:
        p = Path(audio_file)
        if not p.is_file():
            raise FileNotFoundError(f"audio file not found: {audio_file}")
        return {
            "kind": "local_audio",
            "local_audio": str(p.resolve()),
            "audio_url": "",
            "page_url": "",
            "show": show,
            "title": episode or p.stem,
        }

    if url:
        yt_id = extract_youtube_id(url)
        if yt_id:
            return {"kind": "youtube", "video_id": yt_id, "page_url": url, "audio_url": "", "show": show or "YouTube", "title": episode or yt_id}
        low = url.lower()
        if re.search(r"\.(?:mp3|m4a|wav|ogg|opus|flac)(?:\?|$)", low):
            return {"kind": "direct_audio", "audio_url": url, "page_url": url, "show": show, "title": episode or Path(urllib.parse.urlparse(url).path).stem}
        if "xiaoyuzhoufm.com/episode/" in low:
            raw = fetch_url_bytes(url).decode("utf-8", errors="replace")
            info = extract_xiaoyuzhou_audio_from_html(raw)
            if not info.get("audio_url"):
                raise RuntimeError(f"could not extract public og:audio/CDN URL from {url}")
            return {
                "kind": "xiaoyuzhou",
                "audio_url": info["audio_url"],
                "page_url": url,
                "show": show or "小宇宙",
                "title": episode or info.get("title") or Path(urllib.parse.urlparse(url).path).name,
            }
        # Treat as RSS feed XML
        raw_bytes = fetch_url_bytes(url)
        if b"<rss" in raw_bytes[:4000].lower() or b"<feed" in raw_bytes[:4000].lower():
            eps = parse_rss_episodes(raw_bytes)
            ep = match_rss_episode(eps, episode)
            if not ep:
                raise RuntimeError(f"no RSS episode matched query={episode!r} in {url}")
            return {
                "kind": "rss_enclosure",
                "audio_url": ep["audio_url"],
                "page_url": ep.get("page_url") or url,
                "show": show or ep.get("show") or "",
                "title": ep.get("title") or episode,
                "duration_label": ep.get("duration_label") or "",
            }
        raise RuntimeError(f"unsupported or non-RSS URL: {url}")

    if show:
        feed_url = resolve_itunes_rss(show)
        if not feed_url:
            raise RuntimeError(f"could not locate public RSS feed for show={show!r} via iTunes API")
        eps = parse_rss_episodes(fetch_url_bytes(feed_url))
        ep = match_rss_episode(eps, episode)
        if not ep:
            raise RuntimeError(f"no episode matched {episode!r} in RSS {feed_url}")
        return {
            "kind": "itunes_rss",
            "audio_url": ep["audio_url"],
            "page_url": ep.get("page_url") or feed_url,
            "show": show or ep.get("show") or "",
            "title": ep.get("title") or episode,
            "duration_label": ep.get("duration_label") or "",
        }

    raise ValueError("must provide --url, --show, --audio-file, or --manifest")


def try_fetch_youtube_captions(video_id: str, languages: tuple[str, ...] = ("zh-Hans", "zh-CN", "zh-Hant", "zh", "en")) -> list[dict[str, Any]] | None:
    """Short-circuit YouTube transcription when official/existing captions are available."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore
    except ImportError:
        return None
    try:
        api = YouTubeTranscriptApi()
        if hasattr(api, "fetch"):
            fetched = api.fetch(video_id, languages=list(languages))
            return [
                {"start": round(float(s.start), 2), "end": round(float(s.start + s.duration), 2), "text": clean_cjk_punctuation(s.text)}
                for s in fetched
                if (s.text or "").strip()
            ]
        raw = YouTubeTranscriptApi.get_transcript(video_id, languages=list(languages))
        return [
            {"start": round(float(s["start"]), 2), "end": round(float(s["start"] + s.get("duration", 0.0)), 2), "text": clean_cjk_punctuation(s["text"])}
            for s in raw
            if (s.get("text") or "").strip()
        ]
    except Exception:
        return None


def download_audio(audio_url: str, dest_path: Path, timeout: int = 900) -> Path:
    """Never resume into an arbitrary pre-existing file based only on its name."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest_path.parent) as tmp:
        staged = Path(tmp) / "recording"
        with _open_media(audio_url, timeout) as resp, staged.open("xb") as fh:
            if resp.status != 200:
                raise ValueError("incomplete media response")
            expected = resp.headers.get("Content-Length")
            shutil.copyfileobj(resp, fh)
        size = staged.stat().st_size
        if not size or (expected and int(expected) != size):
            raise ValueError("incomplete media stream")
        copy_frozen(staged, dest_path, sha256_file(staged))
    return dest_path


def discover_local_whisper_model(model_name: str = "large-v3") -> str:
    env_dir = os.environ.get("LJ_WHISPER_MODEL_DIR", "").strip()
    candidates = [
        Path(model_name) if Path(model_name).is_dir() else None,
        Path(env_dir) if env_dir else None,
        Path.home() / ".cache" / "faster-whisper" / f"faster-whisper-{model_name}",
        Path.home() / ".cache" / "faster-whisper" / model_name,
    ]
    for c in candidates:
        if c and c.is_dir() and (c / "model.bin").is_file():
            return str(c)
    return model_name


def discover_asr_python() -> str | None:
    env_py = os.environ.get("LJ_ASR_PYTHON", "").strip()
    if env_py and Path(env_py).is_file():
        return env_py
    try:
        import faster_whisper  # noqa: F401
        return sys.executable
    except ImportError:
        pass
    for cand in (
        Path.home() / ".local" / "share" / "lj-skills" / "venvs" / "lj-asr" / "Scripts" / "python.exe",
        Path.home() / ".local" / "share" / "lj-skills" / "venvs" / "lj-asr" / "bin" / "python",
    ):
        if cand.is_file():
            return str(cand)
    return None


def _inject_windows_cuda_dlls() -> None:
    if os.name != "nt":
        return
    for sp in site.getsitepackages():
        for d in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(d)
            except OSError:
                pass
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


def transcribe_local_faster_whisper(
    audio_path: Path,
    *,
    language: str = "zh",
    model_name: str = "large-v3",
    beam_size: int = 5,
    batch_size: int = 16,
    glossary_terms: list[str] | None = None,
    replace_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run local GPU (or CPU fallback) faster-whisper with anti-hallucination & coverage QA."""
    apply_cpu_guard()
    _inject_windows_cuda_dlls()
    from faster_whisper import BatchedInferencePipeline, WhisperModel  # type: ignore

    model_path = discover_local_whisper_model(model_name)
    # A missing tokenizer can trigger a separate model-hub fallback.
    if not all((Path(model_path) / name).is_file() for name in ("model.bin", "config.json", "tokenizer.json")):
        raise FileNotFoundError("provide a local model directory including weights, config and tokenizer")
    t0 = time.time()
    device = "cuda"
    compute_type = "float16"
    cpu_threads = recommended_num_threads()
    try:
        model = WhisperModel(model_path, device=device, compute_type=compute_type, cpu_threads=cpu_threads, local_files_only=True)
    except Exception:
        device = "cpu"
        compute_type = "int8"
        model = WhisperModel(model_path, device=device, compute_type=compute_type, cpu_threads=cpu_threads, local_files_only=True)

    pipeline = BatchedInferencePipeline(model=model)
    prompt = ""
    if glossary_terms:
        joined = "、".join(dict.fromkeys(g.strip() for g in glossary_terms if g.strip()))
        if joined:
            prompt = f"以下是播客逐字稿，涉及专名：{joined}。"

    segments_iter, info = pipeline.transcribe(
        str(audio_path),
        language=language or None,
        beam_size=beam_size,
        batch_size=batch_size,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=700, speech_pad_ms=200),
        initial_prompt=prompt or None,
        condition_on_previous_text=False,
        temperature=[0.0, 0.2, 0.4, 0.6, 0.8, 1.0],
        compression_ratio_threshold=2.4,
        no_speech_threshold=0.6,
    )

    segments: list[dict[str, Any]] = []
    dropped = 0
    for seg in segments_iter:
        txt = clean_cjk_punctuation(seg.text)
        if is_hallucination_segment(txt, glossary_terms):
            dropped += 1
            continue
        txt = apply_term_replacements(txt, replace_map)
        segments.append({"start": round(float(seg.start), 2), "end": round(float(seg.end), 2), "text": txt})

    duration = float(getattr(info, "duration", 0.0) or 0.0)
    covered = end = 0.0
    for seg in sorted(segments, key=lambda x: x["start"]):
        stop = min(duration, seg["end"])
        covered += max(0.0, stop - max(end, seg["start"]))
        end = max(end, stop)
    coverage = round(covered / duration, 3) if duration > 0 else 0.0
    return {
        "segments": segments,
        "dropped_hallucinations": dropped,
        "duration_sec": round(duration, 2),
        "speech_coverage": coverage,
        "elapsed_sec": round(time.time() - t0, 1),
        "asr_engine": f"faster-whisper/{Path(model_name).name}/{device}/{compute_type}",
        "model_path": model_path,
    }


def write_transcript_bundle(
    out_dir: Path,
    slug: str,
    segments: list[dict[str, Any]],
    meta: dict[str, Any],
) -> dict[str, Any]:
    """Write unified `.md` (`<!-- audio-tHH:MM:SS -->`), `.txt`, `.srt`, `.segments.jsonl`, and `_provenance.jsonl`."""
    if not re.fullmatch(r"[\w-]+", slug) or not segments:
        raise ValueError("require a safe slug and at least one transcript segment")
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / f"{slug}.md"
    txt_path = out_dir / f"{slug}.txt"
    srt_path = out_dir / f"{slug}.srt"
    jsonl_path = out_dir / f"{slug}.segments.jsonl"
    if any(digest_or_missing(p) != "missing" for p in (md_path, txt_path, srt_path, jsonl_path)):
        raise RuntimeError("CAS 409: choose a new transcript output or review the existing bundle")
    today = dt.date.today().isoformat()

    def yq(v: str) -> str:
        return '"' + (v or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'

    show = meta.get("show") or ""
    title = meta.get("title") or slug
    page_url = meta.get("page_url") or ""
    audio_url = meta.get("audio_url") or ""
    asr_engine = meta.get("asr_engine") or "faster-whisper"
    source_format = meta.get("source_format") or "audio_asr"
    ver_status = meta.get("verification_status") or "asr_unproofread"
    dur_sec = float(meta["duration_sec"]) if meta.get("duration_sec") else None
    duration_label = format_timecode(dur_sec) if dur_sec is not None else "未知"
    coverage = meta.get("speech_coverage")
    audio_sha = meta.get("audio_sha256") or ""

    txt_lines = [s["text"] for s in segments]
    srt_blocks = [
        f"{i}\n{format_srt_time(s['start'])} --> {format_srt_time(s['end'])}\n{s['text']}\n"
        for i, s in enumerate(segments, 1)
    ]
    md_lines = [
        "---",
        f"slug: {slug}",
        f"show: {yq(show)}",
        f"title: {yq(title)}",
        f"source_format: {source_format}",
        f"asr_engine: {yq(asr_engine)}",
        "diarized: false",
        f"verification_status: {ver_status}",
        f"duration_sec: {round(dur_sec, 1) if dur_sec is not None else 'null'}",
        f"speech_coverage: {coverage if coverage is not None else 'null'}",
        f"audio_sha256: {yq(audio_sha)}",
        f"page_url: {yq(page_url)}",
        "provenance: source",
        "privacy: private",
        f"updated: {today}",
        "---",
        "",
        f"# {show + '｜' if show else ''}{title}",
        "",
        f"> - 音源页：{page_url or audio_url or '本地音频'}",
        f"> - 时长：`{duration_label}` · 片段数：`{len(segments)}` · 转写引擎：`{asr_engine}`",
        f"> - **质量边界**：本逐字稿由自动语音识别或字幕提取生成（`{ver_status}`），未做逐句人工校对且未做说话人分离；引用前请按 `<!-- audio-tHH:MM:SS -->` 时间码回听原音核对，仅限个人研究使用。",
        "",
        "---",
        "",
    ]

    buf = ""
    para_start: float | None = None
    for s in segments:
        if para_start is None:
            para_start = float(s["start"])
        buf += s["text"]
        if len(buf) >= 220 and re.search(r"[。！？….!?]$", s["text"]):
            tc = format_timecode(para_start)
            md_lines.append(f"<!-- audio-t{tc} -->")
            md_lines.append(f"**[{tc}]** {buf}")
            md_lines.append("")
            buf = ""
            para_start = None
    if buf and para_start is not None:
        tc = format_timecode(para_start)
        md_lines.append(f"<!-- audio-t{tc} -->")
        md_lines.append(f"**[{tc}]** {buf}")
        md_lines.append("")

    atomic_write(txt_path, "\n".join(txt_lines) + "\n", "missing")
    atomic_write(srt_path, "\n".join(srt_blocks), "missing")
    atomic_write(jsonl_path, "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in segments), "missing")
    atomic_write(md_path, "\n".join(md_lines), "missing")

    prov = {
        "slug": slug,
        "title": title,
        "show": show,
        "source_format": source_format,
        "asr_engine": asr_engine,
        "diarized": False,
        "verification_status": ver_status,
        "md_file": md_path.name,
        "segments_file": jsonl_path.name,
        "segments_count": len(segments),
        "chars": sum(len(s["text"]) for s in segments),
        "duration_sec": round(dur_sec, 2) if dur_sec is not None else None,
        "speech_coverage": coverage,
        "audio_sha256": audio_sha,
        "source_url": audio_url or page_url or "local-audio",
        "source_api": meta.get("kind") or source_format,
        "oa_status": "local-only" if meta.get("kind") == "local_audio" else "public-media-personal-research",
        "license": "personal-research-copy",
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "redistribution_note": "Local personal-research transcript only; copyright remains with original show/speaker.",
    }
    append_provenance(out_dir / "_provenance.jsonl", prov)
    return {
        "slug": slug,
        "md_path": str(md_path),
        "txt_path": str(txt_path),
        "srt_path": str(srt_path),
        "jsonl_path": str(jsonl_path),
        "segments": len(segments),
        "chars": prov["chars"],
        "speech_coverage": coverage,
    }


@boundary
@report_conflicts
def main(argv: list[str] | None = None) -> int:
    apply_cpu_guard()
    ap = argparse.ArgumentParser(description="Resolve public podcast/lecture audio and transcribe locally (`lj-search`).")
    ap.add_argument("--url", default="", help="Xiaoyuzhou episode URL, RSS XML URL, YouTube URL, or direct audio URL")
    ap.add_argument("--show", default="", help="Podcast show name (resolved via Apple iTunes Search API -> RSS)")
    ap.add_argument("--episode", default="", help="Episode title filter (for RSS / iTunes lookup)")
    ap.add_argument("--audio-file", default="", help="Existing local audio or video to transcribe directly")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="Require local file and local model (default)")
    mode.add_argument("--online", action="store_true", help="Allow retrieval of a public audio source")
    ap.add_argument("--slug", default="", help="Output file slug (default: derived from title)")
    ap.add_argument("--out-dir", default=default_transcripts_dir(), help="Output directory (default: $LJ_TRANSCRIPTS_DIR or ./transcripts)")
    ap.add_argument("--audio-dir", default="", help="Directory for downloaded raw audio (default: <out-dir>/_audio)")
    ap.add_argument("--language", default="zh", help="ASR language code (default: zh; empty for auto-detect)")
    ap.add_argument("--model", default="large-v3", help="Whisper model name (default: large-v3)")
    ap.add_argument("--beam", type=int, default=5, help="Beam size (default: 5)")
    ap.add_argument("--batch-size", type=int, default=16, help="BatchedInferencePipeline batch size (default: 16)")
    ap.add_argument("--glossary", default="", help="Comma-separated proper nouns for initial_prompt biasing")
    ap.add_argument("--replace-map", default="", help="Optional JSON file mapping deterministic misrecognized terms -> canonical forms")
    ap.add_argument("--resolve-only", action="store_true", help="Resolve public audio/caption URL and print JSON without downloading/transcribing")
    ap.add_argument("--no-subtitles-first", action="store_true", help="Disable YouTube caption short-circuit")
    ap.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    external_args(ap, online=False)
    args = ap.parse_args(argv)

    if args._worker and (not args.offline or not args.audio_file or args.resolve_only):
        ap.error("ASR worker requires a local file and offline mode")
    if not args.audio_file:
        require_external(args)
    elif args.online or args.url or args.show:
        print("denied: select a local file or a public remote source", file=sys.stderr)
        return 13
    info = resolve_media_source(url=args.url, show=args.show, episode=args.episode, audio_file=args.audio_file)
    if args.resolve_only:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    out_dir = Path(args.out_dir)
    slug = args.slug or re.sub(r"[^a-z0-9\u4e00-\u9fff-]+", "-", (info.get("title") or "transcript").lower()).strip("-")[:64] or "transcript"
    if not re.fullmatch(r"[\w-]+", slug):
        ap.error("unsafe transcript slug")
    if any(digest_or_missing(out_dir / (slug + ext)) != "missing"
           for ext in (".md", ".txt", ".srt", ".segments.jsonl")):
        print("CAS 409: existing transcript", file=sys.stderr)
        return 49
    glossary_terms = [g.strip() for g in re.split(r"[,，;；]+", args.glossary or "") if g.strip()]
    replace_map: dict[str, str] = {}
    if args.replace_map and Path(args.replace_map).is_file():
        replace_map = json.loads(Path(args.replace_map).read_text(encoding="utf-8-sig"))

    # YouTube subtitle-first short-circuit
    if info["kind"] == "youtube" and not args.no_subtitles_first:
        caps = try_fetch_youtube_captions(info["video_id"])
        if caps:
            # A final caption supplies neither total media duration nor speech coverage.
            res = write_transcript_bundle(
                out_dir,
                slug,
                caps,
                {**info, "source_format": "youtube_captions", "asr_engine": "youtube-transcript-api",
                 "verification_status": "captions_unproofread", "duration_sec": None, "speech_coverage": None},
            )
            print(f"[OK] YouTube captions -> {res['md_path']} ({res['segments']} segs, {res['chars']} chars)")
            return 0

    # Ensure we have local audio file
    if info["kind"] == "local_audio":
        audio_path = Path(info["local_audio"])
    elif info.get("audio_url"):
        audio_dir = Path(args.audio_dir) if args.audio_dir else (out_dir / "_audio")
        ext = Path(urllib.parse.urlparse(info["audio_url"]).path).suffix.lower()
        if ext not in (".mp3", ".m4a", ".wav", ".ogg", ".opus", ".flac"):
            ext = ".m4a"
        audio_path = download_audio(info["audio_url"], audio_dir / f"{slug}{ext}")
    else:
        print("No public captions or direct audio URL found (install yt-dlp for non-captioned video platforms).", file=sys.stderr)
        return 2

    model_dir = Path(discover_local_whisper_model(args.model))
    if not all((model_dir / f).is_file() for f in ("model.bin", "config.json", "tokenizer.json")):
        print("blocked: install a local faster-whisper model with its tokenizer", file=sys.stderr)
        return 12
    audio_sha = sha256_file(audio_path)
    # Keep provider metadata and all outputs with the parent. Only local ASR
    # runs in the optional second interpreter. Its pipe is private to the caller.
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        if args._worker:
            print("ERROR: faster_whisper not available in ASR worker environment.", file=sys.stderr)
            return 2
        asr_py = discover_asr_python()
        if not asr_py or Path(asr_py).resolve() == Path(sys.executable).resolve():
            print("ERROR: faster_whisper not installed and no local ASR venv found (set $LJ_ASR_PYTHON).", file=sys.stderr)
            return 2
        cmd = [
            asr_py, "-B", "-X", "utf8", str(Path(__file__).resolve()),
            "--audio-file", str(audio_path),
            "--slug", slug,
            "--out-dir", str(out_dir),
            "--language", args.language,
            "--model", str(model_dir.resolve()),
            "--beam", str(args.beam),
            "--batch-size", str(args.batch_size),
            "--glossary", args.glossary,
            "--replace-map", args.replace_map,
            "--offline", "--_worker",
        ]
        child = subprocess.run(cmd, stdout=subprocess.PIPE, check=False)
        if child.returncode:
            return child.returncode
        try:
            asr = loads(child.stdout)
            if not isinstance(asr, dict) or asr.get("audio_sha256") != audio_sha:
                raise ValueError("unbound worker output")
        except ValueError:
            print("invalid local ASR result", file=sys.stderr)
            return 2
    else:
        asr = transcribe_local_faster_whisper(
            audio_path, language=args.language, model_name=str(model_dir.resolve()),
            beam_size=args.beam, batch_size=args.batch_size, glossary_terms=glossary_terms,
            replace_map=replace_map,
        )
    if sha256_file(audio_path) != audio_sha:
        print("409: audio changed during transcription", file=sys.stderr)
        return 49
    if not asr["segments"]:
        print("incomplete: no usable segments", file=sys.stderr)
        return 11
    if args._worker:
        result = {**asr, "audio_sha256": audio_sha}
        result.pop("model_path", None)
        sys.stdout.write(json.dumps(result, ensure_ascii=True, allow_nan=False))
        return 0
    res = write_transcript_bundle(
        out_dir,
        slug,
        asr["segments"],
        {
            **info,
            "source_format": "audio_asr",
            "asr_engine": asr["asr_engine"],
            "verification_status": "asr_unproofread",
            "duration_sec": asr["duration_sec"],
            "speech_coverage": asr["speech_coverage"],
            "audio_sha256": audio_sha,
        },
    )
    print(
        f"[OK] {slug}.md ({res['segments']} segs, {res['chars']} chars, "
        f"dropped={asr['dropped_hallucinations']}, coverage={asr['speech_coverage']}, elapsed={asr['elapsed_sec']}s)"
    )
    if asr["speech_coverage"] < 0.50:
        print(f"[WARN] Low speech coverage ({asr['speech_coverage']}) for {slug}; inspect audio or VAD settings.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
