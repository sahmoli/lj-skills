---
name: lj-fetch
description: "Acquire and verify scholarly full text (DOI/arXiv/OA PDFs, OCR) and batch public source texts or official captions. Skip for metadata-only discovery (lj-search), single web/media capture (lj-capture), or private local book/ISBN/EPUB workflows (lj-book-local). 合法全文获取、PDF 校验与 OCR、公开文本与官方字幕批采。"
---

# Scholarly full text and public text batches

For a reviewed `manifest.json`, DOI or arXiv ID, use [OA acquisition](scripts/fetch_oa.py). Confirm the authorized scope before network requests. The [fetch protocol](references/fetch-protocol.md) covers OA repositories, authorized publisher TDM, edition and rights checks for books, and opt-in Wayback records for eligible public copies. Preserve source bytes, version, document role, access decision and SHA-256. A denial or ambiguous match stays unresolved.

For files already on disk, use [local wanted-list intake](scripts/ingest_local.py), [PDF identity verification](scripts/verify_pdf.py) and [page-anchored Markdown extraction](scripts/pdf_to_md.py). PyMuPDF, local RapidOCR and Docling are loaded when the selected operation needs them. Review scanned or complex pages against the original.

For a reviewed list of public source texts or official captions, use [text batch intake](scripts/fetch_text_batch.py) and the [batch protocol](references/text-batch.md). Start offline, resume each SQLite lane with the same manifest, then merge and verify the snapshot. Preserve rights, text roles, paragraph and cue anchors, and retrieval checks. Send single public essays or recordings to optional `lj-capture`.
