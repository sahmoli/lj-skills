# Archival, Marginalia & Oral-History / Transcript Reading Guide (`lj-read v5.0`)

Use this reference when deep-reading archival notebooks, annotated library volumes, correspondence, institutional documents, or recorded interviews/podcasts (`genre: archive` or `genre: transcript`) where statistical denominators do not apply and edition/provenance discipline is paramount.

## 1. Edition, Carrier & Physical Completeness Audit
1. **Distinguish Primary Facsimile vs Edited Transcription vs Catalogue/Exhibit Stub:**
   - Explicitly classify the carrier in hand: `facsimile_with_transcription` (e.g., `CUL-DAR119` `pageseq` + image link), `critical_electronic_edition` (e.g., `F3275`), `publisher_sample_or_excerpt`, `exhibit_or_catalogue_only` (zero primary page evidence), `publisher_transcript_audio_unchecked`, or `asr_unproofread`.
   - Never cite catalogue blurbs, museum wall labels, or secondary oral retellings as primary textual/manuscript proof.
2. **Four Categories of Archival Absence (`Caro Protocol`):**
   - Never equate "not found in this file" with "never happened." Separate:
     1. `uncollected_or_undigitized` (selective digitization omitting clippings, verso notes, or `"Unarranged"` folders);
     2. `physically_excised_or_withheld` (razor-cut pages, missing folio sequences, restricted boxes — check pagination/folio jumps and cross-agency carbon copies);
     3. `unindexed_triage_skip` (present in archive but outside current box/date slice);
     4. `genuinely_unrecorded` (contemporaneous participants left no written trace).

## 2. Sourcing, Discourse Ownership & Cross-Version Drift
- **Sourcing Before Content (`Wineburg 1991`):** Record author, recipient/audience, date, institutional role, survival path, and `discourse_owner` (`prior_work | author_measured | author_inference`) *before* extracting factual claims.
- **Epistemic Hedging vs Predetermined Narrative (`Hexter's Rhetoric of Must`):** Track modal hedges (`"must have"`, `"perhaps"`, `"it seems"`) where an author admits inference boundaries, versus smooth narrative assertions lacking primary anchors.
- **Oral-vs-Print Drift Check:** When pairing interviews/podcasts with print memoirs or archival documents, cross-check dates, page counts, and proper nouns (live oral retellings routinely drift on exact dates/numbers, and unproofread ASR/auto-captions introduce name/term hallucinations). Verify audio before quoting verbatim externally.

## 3. Marginalia & Notebook Stratigraphy (`Darwin / Marshall Protocol`)
- Separate **queue/triage lists** (`Books to be Read` / `{skimmed}`) from **in-book reading traces** (margin scores, calculations, end-of-book page indexes, loose slips).
- Never equate **annotation volume** with **intellectual agreement or importance** (heavy marginalia may reflect translation glosses, subeditorial error-hunting, or fierce disagreement).
- Apply `extract_rcs.py --genre archive` (or `--genre transcript`) so evidence cards record `(edition_or_folio, observation_verbatim, provenance_and_context_limit)` rather than artificial statistical denominators.
