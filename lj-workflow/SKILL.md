---
name: lj-workflow
description: "Orchestrate end-to-end multi-skill scientific research, synthesis, drafting, revision, and teaching workflows across WF01-WF05 playbooks. Trigger on \"lj-workflow\", \"跑工作流\", \"一条龙\", \"开卷宗\", \"一条龙调研\", \"跑立项流\", \"从点子到立项\", \"从数据到成稿\", \"审稿返修流\", \"精读到课件\", \"WF01\"-\"WF05\", or chaining 2+ lj-* skills. Not for: single atomic skill tasks."
---

# lj-workflow — Master 5-Playbook Orchestrator (`lj-skills v4.0`)

Follow [../_shared/honesty-constitution.md](../_shared/honesty-constitution.md), [../_shared/handoff-protocol.md](../_shared/handoff-protocol.md), and [../_shared/note-output.md](../_shared/note-output.md) on every stage.

`lj-workflow` is the thin master router over the 5 canonical multi-skill playbooks. It **never replaces** the specialist instructions inside each atomic `lj-*` skill; instead, it selects the right playbook, loads each atomic skill's `SKILL.md` just-in-time when entering its stage, enforces deterministic disk-artifact handoffs between stages, and **stops cleanly at every mandatory Human Gate** before expensive or irreversible downstream execution.

---

## 1. Workflow Routing Table (5 End-to-End Pipelines)

Pick the playbook that matches the user's goal (if ambiguous between two workflows, ask one 2-option question before starting):

| Workflow | Natural Triggers (ZH / EN) | Canonical Playbook & Stage Chain | Mandatory Human Brake(s) |
| :--- | :--- | :--- | :--- |
| **WF01 · 立项流** | "从点子到立项" · "跑立项流" · "Spark to Proposal" | [../workflows/01-spark-to-proposal.md](../workflows/01-spark-to-proposal.md)<br>`lj-question` *(Reframe → Night Explore → Day Select)* → `lj-search` → `lj-fetch` → `lj-read` → **◆①** → `lj-design` → **◆止损** → `lj-write` (+ `lj-figure` *opt*) | **Gate ①**: Lock 30-second question after full-text precedent check; stop/pivot if 30-min real-data feasibility probe fails. |
| **WF02 · 卷宗流** | "开卷宗" · "一条龙调研" · "宽搜到编卷" · "Search to Synthesis" | [../workflows/02-wide-search-to-synthesis.md](../workflows/02-wide-search-to-synthesis.md)<br>**Stage 0 First-Principles & Local Canon Seed** → `lj-search` *(multi-track discovery + epistemic-weight gate)* → **◆Gate 1 四象限锁** → `lj-fetch` *(PDF/OA + local audio ASR)* → **◆Gate 2 补齐锁** → `lj-read` → `lj-synthesis` *(主干第一性原理 × 底账法医细目)* (+ `lj-review` / `lj-concept` *opt*) | **Gate 1 (Scope & Epistemic Weight)**: Verify Q1–Q4 first-principles balance and cut low-validity micro-studies.<br>**Gate 2 (Corpus)**: Reconcile local downloads, surface core gaps, and honor stop-before-`lj-read`. |
| **WF03 · 成稿流** | "从数据到成稿" · "分析作图写稿" · "Data to Manuscript" | [../workflows/03-data-to-manuscript.md](../workflows/03-data-to-manuscript.md)<br>`lj-design` *(`design-spec.json`)* → `lj-analyze` *(`results-ledger.json`)* → **◆底账锁** → `lj-figure` → `lj-write` → `lj-cite` | **Ledger Lock**: Verify `validate_analysis.py --write-hash` (`ledger_sha256`) before drafting prose or figures. |
| **WF04 · 审修流** | "审稿返修流" · "投稿前总审" · "Review to Submission" | [../workflows/04-review-to-submission.md](../workflows/04-review-to-submission.md)<br>`lj-cite` *(`--confidential` when refereeing)* → `lj-review` *(+ opt multi-model cross-check on author's own work)* → **◆②** → `lj-journal` → `lj-write` (+ `lj-analyze`/`lj-figure` *bounded*) | **Gate ②**: Researcher locks exact `C1..Cn` disposition & claim ceiling before editing manuscript or reply letter. |
| **WF05 · 沉淀教学流** | "精读到课件" · "做概念卡/网页" · "Knowledge to Teaching & Web" | [../workflows/05-knowledge-to-teaching-and-web.md](../workflows/05-knowledge-to-teaching-and-web.md)<br>**Stage 0 Author Seed First** → `lj-fetch` *(opt audio ASR)* → `lj-read` / `lj-synthesis` → `lj-concept` *(Concept Card / Foundations DAG)* → **◆③** → `lj-slides` *(HTML / .pptx)* / `lj-web` (+ `lj-write` *opt*) | **Gate ③**: Author writes `My Take` (`Author Lock`) judgment before promoting clean-room cards, slides, or public visuals. |

---

## 2. Execution Discipline (Non-Negotiable)

1. **Read the Target Playbook First**: Open the matched playbook linked above immediately and announce a concise stage checklist showing where the next Human Gate sits.
2. **Load Atomic Skills Just-in-Time**: When entering stage `k`, read that atomic skill's `SKILL.md` and run its deterministic validator scripts — never improvise shortcuts from memory.
3. **Pass Disk Artifacts, Not Chat Summaries**: Every stage handoff flows through its canonical disk artifact (`manifest.json`, `{slug}.md` + `_provenance.jsonl`, `rcs.jsonl`, `design-spec.json`, `results-ledger.json`, `cite-report.json`, `verified.bib`).
4. **Respect Privacy & Confidentiality Across Stages**: Before any external API or cloud call, verify `privacy: private` / `--confidential` boundaries. Never transmit unpublished third-party peer-review manuscripts, grant-review files, or private notes externally.
5. **Brake Cleanly at Human Gates (Unless Explicitly Pre-Authorized)**: Pause at every `◆` Human Gate, present the concrete decision artifact (`search-landscape.html`, `results-ledger.json`, or `C1..Cn` table), and wait for researcher confirmation before downstream execution.
