---
name: lj-capture
description: "Capture public essays and transcribe recordings. 公开网页与微信公众号文章抓取、离线音视频转写、公开视频字幕。"
---

# Public web capture and local transcription

Use [web capture](scripts/fetch_web.py) for a public essay or a WeChat article at `mp.weixin.qq.com`. Supply `--online --privacy published` or authorized `public-candidate`. The WeChat adapter extracts `#js_content` and available title, author, date and reference links. Keep the original URL, timestamp and retrieval receipt. If a page presents a verification wall, record the failure and request a user-supplied copy. Prefer the direct backend for other public essays. Authorize external processors separately when selected.

Use [audio capture](scripts/fetch_audio.py) for a local recording or an authorized public YouTube, Bilibili, podcast or RSS source. Follow the [transcription protocol](references/transcribe-protocol.md) for captions, offline `faster-whisper`, timecodes and source checks. Preserve the recording and identify whether the transcript came from source captions or local speech recognition.

Install with `--optional lj-capture` or `--profile full`. The web command runs independently of speech recognition and media download tools.
