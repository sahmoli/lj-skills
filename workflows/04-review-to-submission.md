# Workflow 04 — Pre-Submission Review, Venue Fit & Referee Revision (`lj-skills v3.0`)

Stress-test a complete draft or respond systematically to peer-review comments without losing provenance or over-promising edits.

## Stage Sequence
1. **Fact-First Citation & Manuscript Audit (`lj-cite` → `lj-review` + `lj-panel`):**
   - Run `lj-cite` (`--confidential` for third-party peer review) to catch unresolved, retracted, or unsupported citations first.
   - Run `lj-review` (`validate_report.py --mode review` or `--mode response`) and optionally `lj-panel` (for author's own manuscript) to separate 🔴/🟠 defects from `[口味]` preferences.
2. **Official Venue & Stage-Rule Check (`lj-journal`):**
   - Verify target article-type caps, `enforced_at` (`initial_submission` vs `revision_only`), and official guideline PDFs (`check_guideline_pdf.py`).
3. **[Human Gate ② — Lock Disposition & Claim Ceiling]:**
   - Researcher locks the exact disposition for each `C1..Cn` comment (accept repair, run bounded check in `lj-analyze`/`lj-figure`, or respectfully rebut with evidence).
4. **Drift-Checked Revision & Workbench Sync (`lj-write` → `lj-sync`):**
   - Render revised manuscript passages and point-by-point response letters (`lj-write` + `check_drift.py`), then sync submission status (`lj-sync`).
