---
name: lj-fetch
description: "Acquire legal primary full-text corpora across PDFs, OA monographs, JATS XML, and public audio/video transcripts (9-source API cascade, Gold-OA rules, semantic PDF verification, local RapidOCR/Docling Markdown, plus YouTube captions/RSS and local faster-whisper timecode ASR). Trigger on \"lj-fetch\", \"lj-transcribe\", \"下载全文\", \"拉取OA\", \"转写\", \"播客转写\", \"podcast transcript\", \"acquire PDF\". Not for: topic discovery (lj-search), single-paper deep reading (lj-read), synthesis dossiers (lj-synthesis), or citation audits (lj-cite)."
---

# lj-fetch (`v5.0` · Legal Full-Text & Transcript Acquisition Engine)

Execute legal full-text acquisition, semantic verification, local OCR, and timestamped audio/video transcription as the **sole corpus writer** to `$LJ_CORPUS_DIR` (defaults to `./corpus/`, or your configured vault corpus root via `$LJ_VAULT_ROOT`) and each directory's `_provenance.jsonl`.

## Non-Negotiable Red Lines
- **Strictly legal sources only:** Never query or follow redirects to Sci-Hub, LibGen, Anna's Archive, Z-Library, Scribd, or gated pages; never bypass paywalls, credentials, DRM, login walls, WAF/PoW challenges, or CAPTCHAs, and never replay archived publisher paywalled PDFs from Wayback. OA access for personal research never grants public redistribution rights (`licence_scope` + `permitted_processor` logged in `_provenance.jsonl`).
- **Block the URL, not the work:** A `waf_blocked` or `paywalled_institutional` publisher URL must stop retrying *that host/URL*, NOT terminate acquisition for the work; proceed to bounded Title+Author repository/accepted-manuscript discovery on independent legal hosts.
- **Optional Bounded Repository Hunter:** When `--hunter auto|deepseek|deepseek-api|deepseek-deep` is enabled after deterministic stages miss (`--hunter-max-items 10` ranked by green-OA feasibility, disabled when `--privacy private`), `fetch_oa.py` prefers official DeepSeek Search API (`POST /v1/tools/search` + selective repo HTML link extraction via `POST /v1/tools/fetch` when `$DEEPSEEK_API_KEY` is set; 1–2s/paper, <=128-char query compression) and gracefully falls back to isolated OpenCode (`opencode-go/deepseek-v4.1-flash`). Every candidate URL must still pass `lj-fetch`'s own PDF downloader and [scripts/verify_pdf.py](scripts/verify_pdf.py). Closed monographs skip Phase 2 hunting by default (route straight to `wanted.md` unless `--hunt-books` is passed). For **non-PDF public web essays/interviews/policy pages** (`kind == "web"`), use [scripts/fetch_web.py](scripts/fetch_web.py) (`POST /v1/tools/fetch` with `defuddle` fallback; explicitly refuses `.pdf` URLs).

## Track A · Papers, Monographs & JATS XML ([references/fetch-protocol.md](references/fetch-protocol.md))
The batch CLI checks local receipts and PDFs before network discovery, consumes manifest discovery
hints, and batches missing registry metadata. It tries independent public cloud copies before
publisher and residual repository routes. Receipts commit immediately to a sibling SQLite WAL and
project to JSON periodically and on exit.

- Use `fetch_oa.py --fetch-si` to request verified public PMC supplemental PDFs.
- Add `--emit-zotero-batches` with `--wanted-out` to export unresolved DOIs in groups of 50 for
  authorized institutional retrieval and verification through `ingest_local.py`.
- Stage-first vertical batches verify disk before registry lookups and reuse manifest `discovery_hints`. For remaining campus-access items, hand off at most 50 DOIs per manual Zotero export batch.
- Use `pdf_to_md.py --profile fast` (default) for column-aware extraction, or `--profile forensic`
  / `--engine docling` for complex layouts. All profiles preserve physical page anchors.
- Use `fetch_web.py --workers N` to bound parallel web acquisition. Defaults adapt to available
  CPU and RAM. `LJ_PDF_WORKERS` and `LJ_IO_WORKERS` are explicit process-local overrides.

1. **Stage 0–1.5 — Preflight, 9-Source Cascade & Title-Twin Search** ([scripts/fetch_oa.py](scripts/fetch_oa.py)):
   - **DOI-vs-Title Preflight:** Compares requested title + author surname against Crossref/OpenAlex DOI metadata; on double-gated mismatch, flags `doi_mismatch` + suggests verified replacement DOI without silently overwriting input manifests (`--accept-doi-correction` required).
   - **Batched OA discovery and legal fallbacks:** OpenAlex, Semantic Scholar and PMC IDs supply hints for public arXiv GCS, PMC S3 and authorized OpenAlex Content. Then try publisher OA and optional Wiley, Elsevier or Springer TDM. OpenAIRE, HAL, Unpaywall, Crossref and title twins run on misses. Transfers use pooled standard-library HTTPS or optional HTTP/2, ephemeral cookies and polite backoff. WAF challenges end that URL attempt.
   - **Title+Author Twin Fallback:** When DOI is absent or publisher URLs fail, searches OpenAlex + OpenAIRE + Semantic Scholar by title+author for legal green-OA Accepted Manuscripts / Working Papers, stamping `version`, `vor_doi`, and `pagination_differs_from_vor`. Tracks resumable state in `_acquisition/fetch-state.json`.
2. **Stage 2 — Dual-Axis Semantic PDF Verification** ([scripts/verify_pdf.py](scripts/verify_pdf.py)):
   - **Axis 1 (Identity):** DOI / title token coverage / author-year match, with automatic 1–2 page local `RapidOCR` head probing for scanned PDFs.
   - **Axis 2 (Role):** `main` / `main_with_bound_si` (`verified`) vs standalone `supplement` (`verified-si` → `{slug}-si-N.pdf`) vs standalone `peer_review` (`verified-review` → `{slug}-peer-review.pdf`) vs `book_review` (`rejected`) / short `book_excerpt` (`<20p`, `needs-review`) vs `low_text_scan` / `notice_or_stub` (`needs-review`) vs `rejected`.
3. **Stage 3 — Agent Legal-Web Escalation & Methods-in-SI Companion Rule:**
   - Before emitting final `wanted.md`, run 1 bounded round of legal web search (`filetype:pdf` / institutional repository / author faculty page) for unresolved non-closed items, and verify every candidate via `verify_pdf.py`.
   - For short-format flagship venues (*Science*, *Nature*, *PNAS*) or any work flagged `methods_in_missing_si` by `../lj-read/scripts/preflight_work.py`, also probe legal OA Supplementary Material PDFs into `{slug}-si-1.pdf` + `.md` (or append the direct SI link into `wanted.md`).
4. **Stage 4 — Zero-Cost Local OCR & User-Download Harvest** ([scripts/pdf_to_md.py](scripts/pdf_to_md.py), [scripts/ingest_local.py](scripts/ingest_local.py)):
   - Emits `<!-- pdf-p0001 -->` + `[[...pdf#page=N]]` anchors with CPU `RapidOCR` (`--ocr auto`, or `--engine docling`) via atomic staged writes.
   - `ingest_local.py` safely copies from `~/Downloads` (forbids `--move` in `Zotero/storage`), deduplicates by SHA-256, isolates supplements/peer reviews, and atomically checks off `[x]` only after verified Markdown + provenance writes.

## Track B · Public Podcasts, Lectures & Video Transcripts ([references/transcribe-protocol.md](references/transcribe-protocol.md) · formerly `lj-transcribe`)
- **100% Local ASR (Zero Cloud Audio Upload):** Resolve public captions (`youtube-transcript-api`), official podcast RSS enclosures / public episode links, or local `--audio-file` inputs via [scripts/fetch_audio.py](scripts/fetch_audio.py), then run local GPU/CPU `faster-whisper` with anti-hallucination gates (`condition_on_previous_text=False`, `vad_filter=True`, `no_speech_threshold=0.6`, `compression_ratio_threshold=2.4`).
- **Explicit ASR Quality Boundary:** Stamp `verification_status: asr_unproofread` and `<!-- audio-tHH:MM:SS -->` anchors into `{slug}.md` + `_provenance.jsonl`; verify exact quotes against source audio before citing.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md).
