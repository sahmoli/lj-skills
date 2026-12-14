# PDF intake, acquisition and verification

## Already have the file

Use [PDF extraction](../scripts/pdf_to_md.py) with `--pdf paper.pdf --ocr off` for a local text-layer pass. Choose OCR explicitly when needed. Inspect columns, equations, signs, page boundaries, tables and sparse scans before relying on extracted text. A page marker records physical position. It does not certify the extraction.

For a wanted list use [local intake](../scripts/ingest_local.py) with `--wanted-note wanted.md --from-dir incoming --out-dir corpus --dry-run`. Review matches and then drop `--dry-run`. A filename or historical receipt is insufficient. Preserve source files. Use [verification](../scripts/verify_pdf.py) to compare actual bytes, expected identifiers, title, authors, year and document role.

## Still need an authorized copy

[OA acquisition](../scripts/fetch_oa.py) accepts `--doi`, `--arxiv` or `--manifest`. Public retrieval requires `--online --privacy published` or an authorized `public-candidate` classification. Use `--out-dir` for retained sources, `--wanted-out` for unresolved items and `--convert` for local extraction. Extra search processors are off by default. Enabling a hunter also requires `--allow-agent`. A denied source stays denied. Never bypass access controls.

Distinguish a version of record, accepted manuscript, preprint, supplementary appendix, editorial notice and unrelated item. A matching bibliography entry cannot establish primary identity. Use readable article-level metadata and retain the exact file digest. If JATS is the available source, retain section anchors and indicate the representation. Do not invent PDF pages for XML.

## Reconcile

Recheck cached bytes and identity after replacement or conversion. Duplicate inputs can share an immutable verified object. A conflicting file or annotated extract calls for a new destination and review. An existing wanted list is mutable human work. Check off only a demonstrated match under the current snapshot. Preserve attempts, mismatches, access failures and unresolved versions independently.

The [web adapter](../scripts/fetch_web.py) also requires public online scope. A revision at the same path requires the expected SHA-256. A converter, URL, API response or access license alone cannot establish factual support for an inference.
