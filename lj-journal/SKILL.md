---
name: lj-journal
description: "Assess journal fit, discover cross-disciplinary venues via recent papers, and verify official article-type rules, enforcement stages, and author-guideline PDFs. Not for: research ideation (lj-question) or peer review (lj-review)."
---

# lj-journal

Match depth to the request: a word-limit lookup checks official article-type rules directly; a manuscript shortlist compares present evidence against candidate venues; a cross-disciplinary venue scan follows [landscape workflow](references/landscape-workflow.md) and [biodiversity entry map](references/biodiversity-entry-map.md). Question generation belongs to `lj-question`, study design to `lj-design`, and manuscript critique to `lj-review`.

## Core Discipline
- **Local cards are navigation aids, never current authority:** inspect relevant `journals/<slug>.yaml`, `publisher_profiles.yaml`, and `journals/_schema.yaml` only for needed fields; missing cards never exclude a venue.
- **Verify decision-changing rules live (Official PDF Priority & Stage Split):** check current official author guidelines per **article type** (Research Article, Letter, Brief Communication, Review, Data Paper), preferring official downloadable PDFs (`confidence: official_pdf` audited via [scripts/check_guideline_pdf.py](scripts/check_guideline_pdf.py)) or official publisher pages (`official` / `secondary` / `inferred` / `unknown` / `⚠待核`), and distinguish `enforced_at: initial_submission` (e.g., format-free initial submission vs hard abstract/word caps) from `revision_only` (e.g., repository DOI minting, TIFF exports). Never extrapolate rules across sibling journals.
- **Separate three distinct judgments:** (1) fit of present evidence now, (2) conditional fit requiring substantial new data/analysis, and (3) journal-led reading opportunity. Do not predict acceptance probabilities from prestige or JIF.
- **Metric hygiene:** record metric name, value, metric year, source, and retrieval date separately; do not mix JIF, 5-year JIF, and CiteScore. Treat `my_notes` in journal cards strictly as personal attributed notes rather than universal editorial rules.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md). Explicit output paths and read-only/no-save instructions take precedence.
