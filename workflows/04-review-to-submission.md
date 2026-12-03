# Workflow 04 — Pre-Submission Review, Venue Fit & Referee Revision (`lj-skills v4.0`)

Stress-test a complete draft or respond systematically to peer-review comments without losing provenance, violating confidentiality, or over-promising edits.

## Stage Sequence
1. **Fact-First Citation & Manuscript Audit (`lj-cite` → `lj-review`):**
   - Run `lj-cite` (`--confidential` when refereeing third-party manuscripts) to catch unresolved, retracted, or unsupported citations first.
   - Run `lj-review` (`validate_report.py --mode review` or `--mode response`) to separate fatal defects from style preferences. For the author's own non-confidential manuscript only, optionally run an orthogonal multi-model cross-check (`lj-review/references/multi-model-panel.md`) applying the Dual-Track Anti-Reviewer-Ratchet Gate.
2. **[Human Gate ② — Lock Disposition & Claim Ceiling]:**
   - Researcher locks the exact disposition for each `C1..Cn` comment (accept repair, run bounded re-analysis/figure update in `lj-analyze` / `lj-figure`, or respectfully rebut with evidence).
3. **Official Venue & Stage-Rule Check (`lj-journal`):**
   - Verify target article-type caps, stage enforcement (`initial_submission` vs `revision_only`), and official author-guideline PDFs (`check_guideline_pdf.py`).
4. **Drift-Checked Revision & Point-by-Point Reply (`lj-write`):**
   - Render revised manuscript passages and point-by-point response letters (`lj-write` + `check_drift.py`), verifying `C1..Cn` parity before submission.
