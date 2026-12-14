# Public Audio/Video Resolution & Local GPU ASR Protocol (`lj-search (Track B)`)

## 1. Resolution Order (`scripts/fetch_audio.py`)
1. **YouTube Captions Short-Circuit (`--subtitles-first`):** For `youtube.com` / `youtu.be` URLs, query `youtube-transcript-api` first (`zh-Hans`, `zh-Hant`, `zh`, `en`). If clean captions exist, render directly to timecode-anchored Markdown without downloading gigabytes of audio.
2. **Xiaoyuzhou Episode Page (`xiaoyuzhoufm.com/episode/<id>`):** Fetch SSR HTML with standard browser `User-Agent`, parse `<meta property="og:audio" content="...">` (fallback: `https://media.xyzcdn.net/...` regex), extract episode title and show name. Zero headless browser required.
3. **Show Catalog via iTunes Search API → RSS XML:** Query `https://itunes.apple.com/search?term=<show>&entity=podcast` to locate official `feedUrl`, parse `<item>` entries + `<enclosure url="...">`, and fuzzy-match `--episode` title tokens.
4. **Direct RSS / Audio URL or Local File (`--audio-file`):** Accept direct `.mp3`/`.m4a`/`.wav` URLs via resumable `curl -C - -L` (strictly public `http/https`, blocking private/loopback IPs) or already-downloaded local files.

## 2. Local GPU ASR & Anti-Hallucination Gate
- **Runtime & Weight Discovery (never redownloads 3 GB weights):**
  - ASR Python lookup order: `$LJ_ASR_PYTHON` → current interpreter (if `faster_whisper` importable) → `~/.local/share/lj-skills/venvs/lj-asr` → `~/podcast-transcripts/.venv/Scripts/python.exe`.
  - Model directory lookup order: `$LJ_WHISPER_MODEL_DIR` → `~/.cache/faster-whisper/large-v3` → `~/podcast-transcripts/models/large-v3` → Hugging Face local cache.
  - On Windows, automatically registers `site-packages/nvidia/*/bin` via `os.add_dll_directory()` so CTranslate2 finds cuBLAS/cuDNN DLLs.
- **Decoding Defaults (prevents 3-pass prompt-echo loops):**
  - `faster-whisper` `BatchedInferencePipeline`, `model=large-v3`, `device=cuda` (`compute_type=float16`, automatic CPU `int8` fallback), `batch_size=16`, `beam_size=5`, `vad_filter=True` (`min_silence_duration_ms=700`, `speech_pad_ms=200`), `condition_on_previous_text=False`, `compression_ratio_threshold=2.4`, `no_speech_threshold=0.6`.
  - `--glossary "重轻,汉洋,蜉蝣天地"` builds a concise proper-noun `initial_prompt`, while post-filtering strips any prompt-echo segment, YouTube subtitle boilerplate (`请不吝点赞`, `明镜与点点`, `字幕志愿者`, `Amara.org`), and 3× repeated decoder-loop clauses.
  - Optional `--replace-map map.json` applies deterministic high-confidence term normalization without rewriting sentences.
- **Coverage QA:** Reports `speech_coverage = spoken_span / duration` and flags anomalies (`< 0.50` or empty segments) in stdout and `_provenance.jsonl`.

## 3. Anchor & Provenance Contract
- Every Markdown paragraph begins with `<!-- audio-tHH:MM:SS -->` followed by `**[HH:MM:SS]**` so downstream `lj-read` and `lj-synthesis` cite exact audio timestamps just like `<!-- pdf-p0001 -->` for PDFs.
- Every run appends to `10_raw/transcripts/_provenance.jsonl` with `source_format: "audio_asr"` (or `"youtube_captions"`), `asr_engine`, `diarized: false`, `verification_status: "asr_unproofread"`, `audio_sha256`, `duration_sec`, `speech_coverage`, and `redistribution_note`.

## 4. Engine Benchmark Gate (Before Switching Default Away from `faster-whisper large-v3`)
- On Chinese podcasts with frequent English proper nouns/code-switching, do **not** swap default engines blindly (Mandarin-only models like `Paraformer-zh` distort English names).
- Before adding or promoting a second engine (e.g., `Qwen3-ASR-1.7B` or `SenseVoiceSmall`), benchmark on 2–3 labeled code-switching clips on the local RTX 3060 (12 GB) scoring: (1) English proper-noun precision/recall, (2) Chinese CER/omissions, (3) prompt-echo/repetition rate, (4) timestamp alignment accuracy, and (5) peak VRAM.
