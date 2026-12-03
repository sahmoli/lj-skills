---
name: lj-transcribe
description: "Acquire legal public podcast, interview, and lecture transcripts via YouTube captions short-circuit, Xiaoyuzhou/Apple RSS audio resolution, and local GPU faster-whisper CUDA ASR with glossary biasing and timecode Markdown. Not for: academic PDFs/XML (lj-fetch), single-paper deep reading (lj-read), or multi-source synthesis (lj-synthesis)."
---

# lj-transcribe

Acquire legal, verbatim, timecode-anchored transcripts of public podcasts, talks, and interviews as the dedicated audio/video sibling to `lj-fetch`, writing into `10_raw/transcripts/` with shared `_provenance.jsonl` records.

## Non-Negotiable Legal, Privacy & Honesty Boundaries
- **Public legal media only:** Resolve only publicly accessible captions, official RSS enclosures, Xiaoyuzhou public episode CDN links, or user-supplied local audio files. Never bypass DRM, login walls, paid podcast feeds, or anti-bot challenges.
- **100% local ASR (zero cloud audio upload):** Never upload audio to third-party cloud ASR APIs. Run `faster-whisper` locally on GPU (`cuda`/`float16`) or CPU fallback, automatically reusing cached `large-v3` weights without redownloading.
- **Explicit ASR quality boundary:** Machine transcripts are **not** official publisher transcripts (`verification_status: asr_unproofread`). Every `.md` output stamps `<!-- audio-tHH:MM:SS -->` anchors and warns readers to verify exact quotes against the source audio before citing; personal research use only (never redistribute copyrighted audio/transcripts).

## Four-Stage Deterministic Pipeline ([references/transcribe-protocol.md](references/transcribe-protocol.md))
1. **Subtitle-First & Public Audio Resolver** ([scripts/fetch_audio.py](scripts/fetch_audio.py)):
   - **YouTube short-circuit:** Tries official/existing captions via `youtube-transcript-api` before downloading any audio.
   - **Podcasts:** Extracts public `og:audio` / `media.xyzcdn.net` from Xiaoyuzhou episode pages, resolves show RSS feeds via Apple iTunes Search API (`itunes.apple.com/search?entity=podcast` → `<enclosure>`), or accepts direct RSS/audio URLs and local `--audio-file` inputs (optional `yt-dlp` for other public talks).
2. **Resumable Download & Integrity Check:**
   - Downloads via isolated `curl -C - -L` (SSRF-safe public `http/https` only), logs audio SHA-256 and duration.
3. **Local GPU ASR & Anti-Hallucination Gate:**
   - Auto-discovers local `faster-whisper` runtime (`$LJ_ASR_PYTHON`, `~/.local/share/lj-skills/venvs/lj-asr`, or existing local podcast venv) and cached `large-v3` weights, injecting Windows CUDA/cuDNN DLL paths automatically.
   - Enforces `condition_on_previous_text=False`, `vad_filter=True`, `no_speech_threshold=0.6`, and `compression_ratio_threshold=2.4`; drops prompt-echoes, YouTube subtitle boilerplate, and 3× decoder loops; normalizes CJK punctuation; applies optional deterministic `--replace-map` proper-noun corrections; checks speech coverage ratio against total duration.
4. **Unified Corpus Handoff:**
   - Emits `{slug}.md` (YAML frontmatter + `<!-- audio-tHH:MM:SS -->` + `**[HH:MM:SS]**` paragraphs), `{slug}.txt`, `{slug}.srt`, and `{slug}.segments.jsonl`, and appends normalized provenance via `corpus_schema.py` into `_provenance.jsonl`.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md).
