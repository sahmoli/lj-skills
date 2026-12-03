---
name: lj-workflow
description: "Orchestrate end-to-end multi-skill scientific research, synthesis, drafting, revision, and teaching workflows across WF01-WF05 playbooks. Trigger on \"lj-workflow\", \"跑工作流\", \"一条龙\", \"开卷宗\", \"一条龙调研\", \"跑立项流\", \"从点子到立项\", \"从数据到成稿\", \"审稿返修流\", \"精读到课件\", \"WF01\"-\"WF05\", or chaining 2+ lj-* skills. Not for: single atomic skill tasks."
---

# lj-workflow — Master 5-Playbook Orchestrator (`lj-skills v4.0`)

Follow [../_shared/honesty-constitution.md](../_shared/honesty-constitution.md), [../_shared/handoff-protocol.md](../_shared/handoff-protocol.md), and [../_shared/note-output.md](../_shared/note-output.md) on every stage.

`lj-workflow` is the thin master router over the 5 canonical multi-skill playbooks. It **never replaces** the specialist instructions inside each atomic `lj-*` skill; instead, it selects the right playbook, loads each atomic skill's `SKILL.md` when entering its stage, enforces disk-artifact handoffs between stages, and **stops at every mandatory Human Gate** before expensive or irreversible downstream execution.

---

## 1. Workflow Routing Table (5 Common End-to-End Pipelines)

Pick the playbook that matches the user's goal (if ambiguous between two workflows, ask one 2-option question before starting):

| Workflow | Natural Triggers (ZH / EN) | Canonical Playbook & Stage Chain | Mandatory Human Brake(s) |
| :--- | :--- | :--- | :--- |
| **WF01 · 立项流** | "从点子到立项" · "跑立项流" · "Spark to Proposal" | [../workflows/01-spark-to-proposal.md](../workflows/01-spark-to-proposal.md)<br>`lj-reframe` *(opt)* → `lj-question` → `lj-search` → `lj-fetch` → `lj-read` → **◆①** → `lj-design` → **◆止损** → `lj-write` (+ `lj-figure` *opt*) → `lj-sync` | **Gate ①**: Lock 30-second question after full-text precedent check; stop/pivot if 30-min feasibility probe fails. |
| **WF02 · 卷宗流** | "开卷宗" · "一条龙调研" · "宽搜到编卷" · "Search to Synthesis" | [../workflows/02-wide-search-to-synthesis.md](../workflows/02-wide-search-to-synthesis.md)<br>**Stage 0 First-Principles & Local Canon Seed** → ChatGPT + Gemini Deep Research alongside `lj-search` → **◆Gate 1 范围与四象限锁** → parallel `lj-fetch` + `lj-transcribe` → **◆Gate 2 补齐锁** → `lj-read` → `lj-synthesis` *(主干第一性原理 × 底账法医细目)* (+ `lj-panel` *opt*) | **Gate 1 (Scope & Epistemic Weight)**: Verify Q1–Q4 first-principles balance and cut low-validity toy micro-studies.<br>**Gate 2 (Corpus)**: Reconcile local downloads, surface core gaps, and honor stop-before-`lj-read`. |
| **WF03 · 成稿流** | "从数据到成稿" · "分析作图写稿" · "Data to Manuscript" | [../workflows/03-data-to-manuscript.md](../workflows/03-data-to-manuscript.md)<br>`lj-design` *(`design-spec.json`)* → `lj-analyze` *(`results-ledger.json`)* → `lj-figure` → `lj-write` → `lj-cite` | **Ledger Lock**: Verify `validate_analysis.py --write-hash` (`ledger_sha256`) before drafting prose or figures. |
| **WF04 · 审修流** | "审稿返修流" · "投稿前总审" · "Review to Submission" | [../workflows/04-review-to-submission.md](../workflows/04-review-to-submission.md)<br>`lj-cite` *(`--confidential` when refereeing)* → `lj-review` (+ `lj-panel` *author's own ms only*) → `lj-journal` → **◆②** → `lj-write` (+ `lj-analyze`/`lj-figure` *bounded*) → `lj-sync` | **Gate ②**: Researcher locks exact `C1..Cn` disposition & claim ceiling before editing manuscript or reply letter. |
| **WF05 · 沉淀教学流** | "精读到课件" · "做概念卡/网页" · "Knowledge to Teaching & Web" | [../workflows/05-knowledge-to-teaching-and-web.md](../workflows/05-knowledge-to-teaching-and-web.md)<br>`lj-read` / `lj-synthesis` (+ `lj-transcribe` *opt*) → `lj-concept` / `lj-foundations` → **◆③** → `lj-pptx` / `lj-slides` / `lj-web` → `lj-sync` | **Gate ③**: Researcher writes `My Take` / `Juan Lock` judgment before promoting clean-room cards or teaching decks. |

---

## 2. Execution Discipline (Non-Negotiable)

1. **Read the Target Playbook First**: Open the matched playbook linked in the routing table above immediately and announce a short stage checklist (showing where the next Human Gate sits).
2. **Load Atomic Skills Just-in-Time**: When entering stage `k`, read that atomic skill's `SKILL.md` and run its deterministic validator scripts — never improvise shortcuts from memory.
3. **Pass Disk Artifacts, Not Chat Summaries**: Every stage handoff must flow through its canonical disk artifact (`manifest.json`, `{slug}.md` + `_provenance.jsonl`, `rcs.jsonl`, `design-spec.json`, `results-ledger.json`, `cite-report.json`, `verified.bib`).
4. **Respect Privacy & Confidentiality Across Stages**: Before any cloud LLM / external API call (`lj-search` `multi_frame.py`, `lj-panel`, external registries), check `privacy: private` / `--confidential` boundaries. Never transmit unpublished third-party peer-review manuscripts, grant-review files, or private life journals externally.
5. **Brake Cleanly at Human Gates (Unless Explicitly Pre-Authorized)**: Pause at `Gate ①`, `WF02 Scope Gate`, `Gate ②`, or `Gate ③`, present the concrete decision artifact (e.g., `search-landscape.html` or `C1..Cn` table), and wait for the researcher's go-ahead before launching downstream batch fetches, GPU transcription, or prose rewrites.
