# Local audio and video

Use this path directly for recordings, podcasts, interviews and courses already on disk. No literature search or public URL is needed.

```sh
python lj-search/scripts/fetch_audio.py --offline --audio-file lecture.mp4 --model ./whisper-model --out-dir transcripts
```

[The adapter](../scripts/fetch_audio.py) expects a local faster-whisper installation and an already downloaded model directory, including model weights, configuration and tokenizer. Point to the directory directly. Offline mode must fail closed if it cannot load the local assets. A CPU retry uses the same local model. Private media, names and transcript text must stay in an approved isolated environment. The supplied file is the source of record.

For authorized public media, `--online --privacy published` enables external resolution. Use `--url` (YouTube, Bilibili `bilibili.com/video/BV...` or `b23.tv/...`, Xiaoyuzhou, RSS XML, or direct audio URL) or the supported show lookup. For Bilibili, `b23.tv` short links expand hop-by-hop with DNS-pinned SSRF checks (failing closed on unvetted proxies or HTTPS downgrades) requiring a public HTTPS `bilibili.com` target; Tier 1 invokes optional user-installed `bilibili-cli` (`bili` native binary via `$PATH` or absolute `LJ_BILI_BIN`) in an isolated anonymous HOME by default—or with user-configured credentials only when `--allow-bili-auth` is explicitly passed (`source_kind: "bilibili_subtitles"`), and Tier 2 falls back to optional `yt-dlp` (`$PATH` or absolute `LJ_YTDLP_BIN`, `--ignore-config --no-plugin-dirs --no-cookies`) for public subtitles first or public audio into local `faster-whisper`. Distinguish obtained captions from speech recognition. Retain language, retrieval basis, provenance and timecodes, and mark uncertain words. A caption or automated transcript is a lead for a quotation until checked against the recording.

Inspect speech around gaps, repeated phrases, numbers, speaker changes and technical terms. For local ASR, coverage counts the union of intervals so overlap cannot fill a missing segment. With captions alone, recording duration and speech coverage stay unknown. A final subtitle cannot establish the length of a recording. Silence can be real. Investigate low coverage against the recording. Preserve corrections as reviewable changes and never erase annotations on a repeat run.
