# Full-Text Acquisition, Verification & OCR Protocol (`lj-search` v4.0)

## 1. Repository-First Legal Cascade (`fetch_oa.py`)
1. **Stage 0: Local preflight.** Verify the saved receipt digest or validate the expected local
   PDF before requesting registry metadata. Invalid local artifacts are quarantined, not trusted by
   file size. SQLite WAL commits every receipt; JSON is the compatible projection.
2. **Stage 1: Registry batches.** Use manifest discovery hints and batch missing IDs through OpenAlex
   (75 DOIs), Semantic Scholar (500 DOIs) and PMC ID Converter (200 IDs). Compare canonical DOI
   metadata with the requested title and author when available. A mismatch follows the existing
   correction-and-quarantine path and never silently changes a manifest DOI.
3. **Stage 2: Independent public copies.** Try arXiv GCS, public PMC S3, and authorized OpenAlex
   Content, with source-specific limits. Use public PMC XML when available. JATS and Elsevier XML
   preserve section anchors and table cells without inventing physical page numbers.
4. **Stage 3: Publisher routes.** Interleave DOI prefixes and apply primary-only cooldowns after
   repeated blocks. Optional TDM credentials are scoped to the provider. Public Chinese DOI landing
   pages may advertise a PDF URL; walled destinations, challenges and non-PDF results are skipped.
5. **Stage 4: Residual discovery.** For unresolved items, try OpenAIRE, HAL, conditional Unpaywall,
   Crossref and title-author twins, with archive/catalog probes for eligible late misses. A blocked
   URL does not block the work. Successful PDF transfers stream to disk. Follow only validated
   public redirects with an ephemeral cookie jar, and respect Retry-After. Curl is a TLS compatibility
   fallback only, never an alternative client for a denied or challenged URL.
6. **Optional final hunter — Bounded Feasibility-Ranked DeepSeek Hunter + Agent `search_web` Escalation Gate:**
   - `--hunter auto` resolves native `opencode.exe` (including Windows npm `%APPDATA%\npm\node_modules\@opencode\cli\bin\opencode.exe` and `opencode.cmd`), isolates child processes via Windows Job Objects + temp files, skips unresolved `kind == "book"` monographs by default (pass `--hunt-books` to override), ranks remaining unresolved papers by OA feasibility (`waf-html`, recent year, DOI), and caps hunts at `--hunter-max-items 10` (`--hunter-timeout 45`, blocked under `--privacy private`).
   - Before emitting final `wanted.md`, the Agent runs 1 bounded round of `search_web` (`filetype:pdf` / institutional repo / author page / NGO mirror) for unresolved non-closed items and validates every legal candidate through `fetch_oa.py` + `verify_pdf.py`. Never replay paywalled publisher PDFs via Wayback CDX.

## 2. Dual-Axis Semantic PDF Verification (`verify_pdf.py`)
- **Axis 1 (Identity):** Embedded DOIs, normalized title token coverage, author surname + publication year.
- **Axis 2 (Role):**
  - `main` / `main_with_bound_si` (`verified`): Main empirical/theoretical work (preserves 1–3 page Brief Communications).
  - `supplement` (`verified-si`, exit `2`): Standalone Supporting Information → `{slug}-si-N.pdf`.
  - `peer_review` (`verified-review`, exit `4`): Standalone Open Peer Review History / Decision Letter / Referee Report → `{slug}-peer-review.pdf` (never occupies `{slug}.pdf`).
  - `low_text_scan` / `notice_or_stub` (`needs-review`, exit `3`).
  - `rejected` (`rejected`, exit `1`): Truncated PDF, `<20 KB`, media kit, GDPR notice, or wrong article.

## 3. State Machine & Per-Directory Provenance (`fetch-state.json`)
- Books (`kind == "book"`) write provenance to `books/_provenance.jsonl`; papers write to `papers/_provenance.jsonl`.
- Retryable states (`timeout_retryable`, `network_retryable`, `rate_limited`) are kept out of `wanted.md` until `--max-retries` expires.

## Batch controls and optional access

Run stage-first vertical batches over the manifest: verify local holdings, enrich missing IDs, then try public cloud, publisher, and residual routes. Pass through `discovery_hints` instead of probing a known registry identity again. Optional free API keys or tokens, subject to provider scope and terms, are `$ELSEVIER_API_KEY`, `$SPRINGER_API_KEY`, `$WILEY_TDM_TOKEN`, `$NCBI_API_KEY`, and `$SEMANTIC_SCHOLAR_API_KEY`. CN core OA follows public direct links only, with zero CAPTCHA bypass. For campus access, use a manual Zotero export of up to 50 DOIs per batch, then ingest verified files.

Use `--profile fast` for the Tier-1 native C++ PDF engine via PyMuPDF, or `--profile forensic` for layout-sensitive extraction. Both preserve physical page anchors. `LJ_MAX_CPU_PCT`, `LJ_PDF_WORKERS`, and `LJ_IO_WORKERS` control portable CPU/RAM guard defaults and explicit worker overrides. Full-text XML rendering preserves tables and section anchors; do not label those anchors PDF pages.
