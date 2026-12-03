# Full-Text Acquisition, Verification & OCR Protocol (`lj-fetch` v4.0)

## 1. Repository-First Legal Cascade (`fetch_oa.py`)
1. **Stage 0 — Local Cache Revalidation:** Existing `{slug}.pdf` files are revalidated via `verify_pdf.py` (never trusted by byte size alone). Cached standalone peer reviews are moved to `{slug}-peer-review.pdf` so hunting continues for the main article.
2. **Stage 0.5 — Safe DOI-vs-Title Preflight:** When both `doi` and `title` are supplied, Crossref/OpenAlex metadata for `doi` is cross-checked against the requested title and first-author surname. Double-gated mismatches (`title_coverage < 0.35` AND author mismatch, or `< 0.20` when author is absent) quarantine the item as `doi_mismatch`, compute a read-only `suggested_doi` (requiring title + author + year triple agreement), and **never silently overwrite input manifests** unless `--accept-doi-correction` is explicitly passed.
3. **Stage 1 — 9-Source Deterministic APIs + Gold-OA Publisher Registry:**
   - Explicit legal URL & arXiv direct (`arxiv.org/pdf/{id}.pdf`)
   - Declarative Gold-OA publisher URLs: PLOS, Royal Society (`10.1098/`), eLife (`10.7554/`), PeerJ (`10.7717/`), bioRxiv/medRxiv (`10.1101/`), PNAS (`10.1073/`), Frontiers, MDPI, Springer, Nature
   - Europe PMC (`ptpmcrender` PDF + `fullTextXML` JATS fallback using `<!-- jats-sec:... -->` — never fabricates PDF page numbers)
   - OpenAIRE Graph v3, Unpaywall (`$UNPAYWALL_EMAIL`), OpenAlex (`is_retracted`), HAL Open Archive, Fatcat/DOAB/Internet Archive, Semantic Scholar, Crossref TDM, optional Wiley TDM (`$WILEY_TDM_TOKEN`)
4. **Stage 1.5 — "Block the URL, Not the Work" Title+Author Twin Search:**
   - A `waf_blocked` or `paywalled_institutional` publisher URL blocks retries to *that URL*, never the work. When DOI candidates fail (or DOI is absent), `fetch_oa.py` runs bounded Title+Author matching across OpenAlex, OpenAIRE, and Semantic Scholar (`title_coverage >= 0.60` + author surname match) to recover legal Accepted Manuscripts, Working Papers, or open monographs. Non-VoR downloads are stamped with `version`, `vor_doi`, and `pagination_differs_from_vor: true`.
5. **Stage 2 — HTTP/2 Cookie-Jar Transport, Rate Limits & Anubis Detection:**
   - Isolated `curl` HTTP/2 + ephemeral cookie-jar + `Referer` + FAIR Signposting `Link` headers + DSpace 7 bitstream extraction.
   - `HTTP 429` honors `Retry-After` (capped polite retry) and maps to retryable `rate_limited` rather than `no_oa`.
   - Anubis PoW HTML pages (HAL/DUMAS HTTP 200 JS challenges) and Cloudflare challenges classify as `waf_blocked` and surface exact clickable landing URLs in `wanted.md` (`--open-waf`).
6. **Stage 3 — Bounded Feasibility-Ranked DeepSeek Hunter + Agent `search_web` Escalation Gate:**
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
