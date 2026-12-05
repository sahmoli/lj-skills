---
name: lj-cite
description: "Audit manuscript/note citations and empirical claims across dual registries (Crossref/PubMed/arXiv/DataCite/OpenAlex) and local full texts to enforce existence != support, flag retractions/drift, and export verified.bib. Not for: topic search (lj-search), PDF fetching (lj-fetch), or prose rewriting (lj-write)."
---

# lj-cite

Verify every cited source and attached empirical claim along four independent axes (**Existence · Registry Integrity · Passage Support · Denominator/Scope Fidelity**) without rewriting the author's prose.

## Non-Negotiable Epistemic Rules ([references/cite-protocol.md](references/cite-protocol.md))
- **`存在 ≠ 支撑` (Existence ≠ Support):** Resolving a real DOI proves only that a paper exists — never that it supports the manuscript's sentence. Claim support (`Supported` | `Overclaimed` | `Mismatched_Denominator` | `Unsupported`) requires checking the actual page/section in local full text (`<!-- pdf-pNNNN -->` or `<!-- jats-sec:... -->`); without full text, cap the verdict at `Unverified_No_Fulltext (⚠待核)` and emit `unverified-wanted.md` for `lj-fetch`.
- **Independent Registry Lineage:** OpenAlex ingests Crossref metadata; [`../_shared/resolve_citation.py`](../_shared/resolve_citation.py) tracks `independent_registries` (`crossref`, `pubmed`, `arxiv`, `datacite`, `openalex`) so single-source echoes are distinguished from true multi-registry corroboration (`multi-registry-verified`), while flagging retractions, corrections, and preprints superseded by a published `published_doi`.
- **Confidentiality Gate (`--confidential`):** For unpublished third-party peer-review manuscripts, verify against local corpus/offline caches or DOI-only lookups without ever sending unpublished manuscript sentences to external search APIs.

## Deterministic Verification (Plugin-First, Portable CLI Fallback)
- **Host IDE Plugin Fast-Path:** When an official scientific citation plugin (`citation-checker` + `citation-check-viewer`) is installed in your IDE, delegate bibliography metadata verification and interactive PDF claim-evidence auditing to it first (respecting `--confidential` on unpublished manuscripts).
- **Portable Offline/CLI Scripts:**
  1. **Extract In-Text Claims & Citations:** [scripts/extract_citations.py](scripts/extract_citations.py) parses Markdown/LaTeX drafts into structured `{id, claim, cited_as, doi?, author?, year?}` JSON records.
  2. **Verify Registry + Local Full-Text Support:** [scripts/verify_claims.py](scripts/verify_claims.py) runs [`../_shared/resolve_citation.py`](../_shared/resolve_citation.py), cross-checks local anchored Markdown, exports clean `--bibtex-out verified.bib` (excluding retracted/unresolved entries), and writes `--wanted-out unverified-wanted.md`.
  3. **Validate Citation Audit Report:** [scripts/validate_report.py](scripts/validate_report.py) (`--mode citation`) enforces non-empty 5-field `C1..Cn` audit cards and locator evidence on every `supports` verdict.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [shared inference exclusions](../_shared/exclusions.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md).
