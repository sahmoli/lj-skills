# Multi-Paper Structured Dataset Curation Protocol (`lj-read` + `lj-synthesis` v5)

Use this protocol when extracting quantitative measurements from a collection of papers (meta-analyses, empirical event archives, or comparative datasets) into strict JSON/CSV tables.

## 1. Zero-Mock & Dual-Track Grounding Contract

1. **No extraction without local files:** Every record must cite an existing local file inside `--corpus-dir`. Never fabricate or fill fields from model memory. If a paper contains no qualifying records, emit an empty array `[]` cleanly.
2. **Dual Verbatim + Normalized separation:**
   - Top-level `<field>` keys hold normalized analytical values conforming to the target schema.
   - `provenance.fields.<field>` holds the exact verbatim `target_text`, optional `row_anchor`, column anchor (`col_index`, `column_header`, or `cell_coord`), and optional `source_unit` / `target_unit`.
   - `verify_dataset.py` deterministically audits safe conversions (Unicode minus, thousands separators, `%` <-> fraction, declared SI/ecological units) and rejects unverified normalizations.
3. **Three explicit verification states:** `verified`, `rejected`, and `unverifiable`. Only `verified` records enter the verified output; figure-sourced numeric readings (`pdf_figure`) confirm location only and remain `unverifiable` until manually confirmed.

## 2. Pipeline Commands

```sh
# 1. Fetch verified OA PDFs + opt-in validated non-PDF data supplements (.xlsx/.csv/.tsv/.docx/.zip/.txt)
python lj-search/scripts/fetch_oa.py --manifest manifest.json --out-dir papers --fetch-si --fetch-data-si --online --privacy public-candidate

# 2. Index a paper folder into a SHA-256-locked paper_manifest.json (PDFs, MDs, XLSX/CSV/TSV/DOCX/ZIP)
python lj-read/scripts/preflight_work.py --paper-dir papers/<paper_id> --manifest-out papers/<paper_id>/paper_manifest.json

# 3. Verify raw per-paper extraction JSON against source files & manifest SHA-256
python lj-read/scripts/verify_dataset.py --input raw/<paper_id>.raw.json --output verified/<paper_id>.json --corpus-dir papers/<paper_id> --manifest papers/<paper_id>/paper_manifest.json --fail-on-rejected

# 4. Deterministically merge verified per-paper outputs (enforcing verification reports & conflict detection)
python lj-synthesis/scripts/merge_curated.py --input-dir verified --output-json merged.json --output-csv merged.csv --id-fields landscape,year,taxon,metric --fail-on-conflicts
```

## 3. Multi-Paper Scaling Discipline (> 3 Papers)

- Write shared schema & domain rules to disk before dispatching parallel workers.
- Assign 1–5 papers per worker (never large batches that overflow context).
- Each worker writes isolated `raw/<paper_id>.raw.json` -> runs `verify_dataset.py` -> outputs `verified/<paper_id>.json` + `.verification_report.json` and replies with counts only (never raw JSON dumps).
- Run `merge_curated.py` deterministically once batches finish; resolve any flagged conflicts against the original source files.
