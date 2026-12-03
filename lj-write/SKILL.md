---
name: lj-write
description: "Draft or revise proposals, manuscript sections, abstracts, captions, and reviewer responses from locked designs or results-ledger.json with concise tension titles, story-vs-protocol separation, zero numeric drift, and causal-verb discipline. Not for: scientific critique/strategy (lj-review), citation audits (lj-cite), or figures (lj-figure)."
---

# lj-write

Render the supplied science faithfully while letting a strong model's natural scholarly cadence breathe. Do not micro-manage sentence length or impose rigid paragraph templates; govern **structure, layer separation, domain vocabulary, and evidentiary bounds** instead. Read [prose guidance](references/prose-engine.md) when drafting proposals, full manuscript sections, or calibrating genre register (and [Nature/Science/NEE architecture](references/ns-nee-editorial-architecture.md) when structuring ecology/conservation manuscripts across flagship vs. sister vs. specialist tiers).

## Four Core Contracts

1. **Hook & Tension Spine (`Title` + `Opening`):** Keep titles **`<=15` words** (aim for `8–13`) as one sharp question or active declarative clause naming the central empirical tension; avoid `: A, B, and C` noun-pile subtitles unless venue-mandated. Open Abstracts (no inline citations unless required by the venue) and Introductions directly on the concrete empirical paradox (`And – But – Therefore`), without throat-clearing.
2. **Two-Layer Firewall (`Story Upstairs, Edge-Case Armor Downstairs`):** In research proposals (single-file two-layer default: `~1,200–1,600` words main proposal + compact `Statistical & Technical Protocol`) and methods-heavy manuscripts, keep the main text focused strictly on the phenomenon, competing hypotheses, discriminating contrasts, and primary design logic. Route all boundary edge cases (void routing, tie-breakers, `QA` bitmasks, exact grid pixel counts, multiplicity outer-hull algebra, licensing caveats) downstairs into `## Statistical & Technical Protocol` (or SI Methods)—**never** inject reviewer-preempting disclaimers (`"making no claim to..."`, `"strictly bounded to..."`) into main-text narrative.
3. **Corpus-Attested Domain Lexicon:** Name habitats, processes, and monitoring actions using standard terms attested in the project corpus (`dossier.md` / target-journal exemplars, e.g. `greenness-based monitoring`, `shrub encroachment`, `lake inundation`). Do not import off-register engineering or epidemiological jargon (`surveillance` outside disease contexts, `pipeline`, `fallback tier`) or coin ad-hoc labels unless defining one indispensable construct.
4. **Fidelity & Deterministic Preflight:** Preserve signed numbers (including Unicode minus `−`), intervals, units, denominators (`n = ...`), locators, citations, and causal-verb ceilings unless scientific revision is authorized. Do not fill gaps with unrequested analyses, mechanisms, citations, novelty claims, or boilerplate future-work padding; mark any unsupported passage as an explicit content gap (`⚠待核`). Run [check_drift.py](scripts/check_drift.py) (`--standalone <draft.md>` on newly drafted proposals/sections; `--before <orig> --after <rev>` plus optional `--ledger results-ledger.json` on edits).

Use `lj-review` for critique or response strategy, `lj-panel` (with its dual-track prose gate) for multi-model stress-testing, `lj-cite` for citation audits, `lj-analyze` for statistical ledgers, and `lj-figure` for figures.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md). Explicit output paths and read-only/no-save instructions take precedence.
