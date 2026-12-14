# Optional Orthogonal Multi-Model Cross-Check Protocol

Use this protocol only when stress-testing **your own** high-stakes research design, statistical derivation, codebase, or manuscript draft — **never** on confidential third-party peer-review manuscripts, grant-review files, credentials, or private notes.

## 1. Independent Baseline First (Anti-Anchoring)
Before soliciting critiques from external models or CLIs, commit your lead agent's independent critique (top 3 flaws, strongest counterexample, and open uncertainties) to disk or chat. Never let external outputs anchor the initial diagnosis.

## 2. Neutral, Anti-Sycophancy Brief
Send each participating model lineage (e.g., two or more distinct model families configured via your local CLI environment such as `codex`, `claude`, `gemini`, or `opencode`) the exact same neutral brief:
- Ask explicitly for **methodological flaws, counterexamples, hidden assumptions, and failure boundaries** without hinting at a preferred conclusion.
- Attach only minimal, load-bearing non-confidential context (`<= 140 KB` total) and enforce read-only sandboxing (*"Verification only; do not edit files, post messages, or call external services"*).

## 3. Evidence-Based Adjudication (Never Majority Vote)
Synthesize disagreements by checking code, algebra, or primary texts rather than counting votes:
- **Status bar:** list participating vs skipped lineages transparently.
- **Verdict (1–3 sentences):** direct decision and next actionable move.
- **Key Points (3–5 bullets):** tag `[Consensus]` vs `[Model X]` findings.
- **Real Disagreements (1–3 lines, omit if unanimous):** state which critique survived evidence verification and why.

## 4. Dual-Track Manuscript Gate (Anti-Reviewer-Ratchet & Stop-Line)
Evaluate **Track A (Senior-Editor Story & Field Lexicon)** alongside **Track B (Statistical & Edge-Case Rigor)**. Route technical edge-case safeguards cleanly into Methods, Limitations, or Supplementary Information rather than allowing defensive clauses to bloat the Title, Highlights, Abstract, or main Hypothesis table.

When synthesizing multi-model feedback on an academic manuscript:
- **Separate Must-Fix Publication Blockers from Optional Perfectionism:** Calibrate blockers against comparable papers published in the target journal over the **past 2 years** (strictly 2–5 substantive issues that genuinely risk Desk Reject / Major Revision); label everything else `[Optional Perfectionism]` so multi-model agreement on polish never masquerades as a blocker.
- **Enforce a Mandatory Stop-Line & Anti-Over-Hedging Cap:** End the synthesis with an explicit **Stop-Line** naming analyses, models, and scope boundaries that already meet the target journal bar and must stay frozen. Never compound hedging modals across models, pass only locked substantive directives to `lj-write` (Audit–Rewrite separation), and cap automated critique–rewrite loops at **2–3 rounds**.
