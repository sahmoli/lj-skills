# PDF intake, acquisition and verification

## Already have the file

Use [PDF extraction](../scripts/pdf_to_md.py) with `--pdf paper.pdf --ocr off` for a local text-layer pass. Choose OCR explicitly when needed. Inspect columns, equations, signs, page boundaries, tables and sparse scans before relying on extracted text. A page marker records physical position. It does not certify the extraction.

With `--manifest`, each declared title or DOI requires a verified main document. A supplied `sha256` or `pdf_sha256` must match before reuse. Missing files return partial status 11. A conflicting receipt or edited extract returns 49. For an anonymous local extraction give the PDF directly.

Use PyMuPDF with local RapidOCR for scans. The optional Docling text adapter needs a pre-provisioned `LJ_DOCLING_ARTIFACTS` directory and a version accepting local artifacts with remote services and OCR disabled. Run all third-party engines inside the approved offline boundary.

For a wanted list use [local intake](../scripts/ingest_local.py) with `--wanted-note wanted.md --from-dir incoming --out-dir corpus --dry-run`. Review matches and then drop `--dry-run`. A filename or historical receipt is insufficient. Preserve source files. Use [verification](../scripts/verify_pdf.py) to compare actual bytes, expected identifiers, title, authors, year and document role.

## Still need an authorized copy

[OA acquisition](../scripts/fetch_oa.py) accepts `--doi`, `--arxiv` or `--manifest`. Public retrieval requires `--online --privacy published` or an authorized `public-candidate` classification. Use `--out-dir` for retained sources, `--wanted-out` for unresolved items and `--convert` for local extraction. Extra search processors are off by default. Enabling a hunter also requires `--allow-agent`. A denied source stays denied. Never bypass access controls.

The startup capability summary checks local configuration without probing external services. The acquisition report retains the same capability states. An explicitly selected DeepSeek hunter requires `DEEPSEEK_API_KEY`. An explicitly selected OpenCode hunter requires a resolvable executable. Both exit with code 2 when their dependency is missing.

### Public leads and browser handoff

`--leads leads.json` accepts up to 500 records under `schema_version: "lj-retrieval-leads/v1"` and `privacy: "published"` or `"public-candidate"`. Match each lead to an item by `doi` or `slug`. Supply `url`, optional `url_kind` (`pdf_direct`, `landing`, `xml`, `browser_only`), `source_kind`, `version_hint`, `source_doi`, and `note`. The loader checks the entire file's privacy before accepting its schema. The downloader validates HTTP(S) destinations and pins public IP addresses at every hop. Academia.edu and ResearchGate links become browser-only leads. All downloaded PDFs require the same byte and identity verification.

The `handoff` object exports DOI and publisher landing links, WAF URLs, browser-only leads, archive leads and an OpenURL 1.0 query for a library resolver. Browser actions belong to the reader. A download may be started, public full text, login-required, paywalled, WAF-gated, or preview-only. Send any resulting local file through [local intake](../scripts/ingest_local.py) for verification and a SHA-256 receipt.

### Retries, coverage and audit history

`--max-retries 0` makes one attempt per source request. With `--max-retries 2` a transient request can receive two additional attempts. Retries use exponential backoff with full jitter and honor `Retry-After` on 429 and 503. Server cooldowns persist across runs while other eligible routes remain available. HTTP 401, 403, 404, 410, paywalls, and WAF challenges stop that request. Publisher cooldowns are scoped by origin and service class.

`acquisition_state`, `access_state`, `discovery_coverage` and `retry_pending` describe distinct outcomes. OpenAlex and Unpaywall count as one coverage lineage. An incomplete discovery without a terminal denial stays pending. A publisher paywall can coexist with a pending retry on a concrete repository candidate. Read `wanted`, `degraded_sources`, `next_retry_at`, and `source_observations` alongside the compatible `legacy_state`. `fetch-state.json` projects the latest state. `acquisition-events.jsonl` retains attempts across runs, their redacted URLs, source attribution, parent candidates, verification results and artifact digests.

### Archived public copies and books

`--wayback off` is the default. Under public online scope, `--wayback leads` checks up to five recent CDX matches after a trusted OA repository link returns 404, 410 or an authenticated NXDOMAIN. This can send the failed public hostname to Google Public DNS for DNSSEC-validated confirmation of a local name error. Signed links, access denials and commercial publisher routes are excluded. `--wayback verified-oa` uses the pinned `id_` raw replay URL, including its original object and timestamp, and records a snapshot as acquired only after PDF verification. The report retains the original URL, timestamp, archive URL and verified artifact digest.

[Book leads](../scripts/book_leads.py) accepts `--title`, `--author`, `--isbn`, `--doi` and `--local-index`, with the same public online permission. It checks local edition records before querying DOAB, OAPEN, Open Library and Internet Archive. `fetch_oa.py` uses the same lookup for manifest items with `kind: "book"`. The book record shows a verified open copy, a borrowing requirement or unavailable loan, a preview, an edition mismatch, an institutional or purchase route, unknown rights, or an item needing user action. Follow the supplied catalogue, borrowing, publisher or OpenURL link for restricted editions.

Distinguish a version of record, accepted manuscript, preprint, supplementary appendix, editorial notice and unrelated item. A matching bibliography entry cannot establish primary identity. Use readable article-level metadata and retain the exact file digest. If JATS is the available source, retain section anchors and indicate the representation. Do not invent PDF pages for XML.

[Verification](../scripts/verify_pdf.py) reports `header_dois` from visible first-page text and `metadata_dois` from document properties. A metadata-only DOI leaves the item in review. A strong visible title, author and year match can raise a classic scan's `review_priority` to `high_confidence_match`. Version diagnostics use separate [NISO RP-8-2026 JAV](https://www.niso.org/publications/rp-8-2026-jav) and [COAR version](https://vocabularies.coar-repositories.org/version_types/) fields. Proofs carry JAV `PF` and COAR `P`, with `citation_ready: false` and a role warning for an Author Query Form. OpenRxiv preprint routes carry `submittedVersion` and JAV `AO` when supported by the route evidence.

## Reconcile

Recheck cached bytes and identity after replacement or conversion. Duplicate inputs can share an immutable verified object. A conflicting file or annotated extract calls for a new destination and review. An existing wanted list is mutable human work. Check off only a demonstrated match under the current snapshot. Preserve attempts, mismatches, access failures and unresolved versions independently.

The [web adapter](../scripts/fetch_web.py) also requires public online scope (`--online --privacy published|public-candidate`; adding `--allow-agent` when `--backend auto|deepseek` is selected). For WeChat public articles (`mp.weixin.qq.com`), it uses a local DNS-pinned `#js_content` HTML extractor with an 8 MB raw HTML envelope strictly scoped to `mp.weixin.qq.com` (keeping a 2 MB cap for all other domains), extracting `og:title`, account `nickname`/author, publish timestamp `ct`, and sanitized upstream reference links. Verification walls (`环境异常` / `去验证` / `滑块验证` / missing `js_content`), unvetted proxies, HTTPS downgrades, and disguised PDFs fail closed without bypassing or fabricating content. A revision at the same path requires the expected SHA-256. A converter, URL, API response or access license alone cannot establish factual support for an inference.
