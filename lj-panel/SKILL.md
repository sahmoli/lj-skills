---
name: lj-panel
description: >-
  Run an orthogonal multi-model adversarial verification panel (Lead Agent baseline + parallel
  external model lineages via Codex, Grok, OpenCode, and optional Antigravity CLI) for high-stakes
  architecture, code, statistics, or research plans. Trigger on "综合检查", "多模型 check",
  "multi-check", "/multi-check", "lj-panel", "/lj-panel", "轻量 check". Not for: trivial lookups,
  low-risk edits, or confidential unpublished peer-review manuscripts.
---

# `lj-panel` (`v4.1` · Orthogonal Multi-Model Adversarial Verification Panel)

Coordinate an **orthogonally diversified, cost-disciplined** verification panel across independent model lineages — adjudicating disagreements by **code, math, and primary evidence rather than majority vote**:

1. **Lead Synthesizer (Current Agent):** Forms an explicit independent baseline *before* inspecting external outputs, then adjudicates conflicts with evidence into a crisp verdict.
2. **OpenAI Codex (`codex` CLI):** Runs lean (`--ignore-user-config --ephemeral --sandbox read-only`) with local repo access (`-C`), concise output budget (`<=200 words`), and tiered effort (`gpt-6.2-sol · medium` routine; `gpt-6.2-sol · high` code/bug review; `gpt-6.2-astra · high` disclosed escalation for major architecture, concurrency/security, or critical statistical checks; never auto-enable `xhigh`).
3. **Grok (`grok` headless CLI — `grok-4.7` direct):** Runs directly via `$GROK_BIN` or `grok` on `PATH` (`-p --model grok-4.7 --no-memory --no-subagents`), with tiered effort (`-GrokEffort`: `medium` routine / auto-`high` on Astra escalation) and optional isolated `-WebSearch` (`-SkipGrok` to omit).
4. **OpenCode Go (`opencode` CLI — Cheap Orthogonal Pair ONLY):** Runs strictly the two inexpensive orthogonal models (`muse-spark-1.3-contributor` and `deepseek-v4.1-flash`) isolated with empty [opencode-empty.json](scripts/opencode-empty.json) in a temp directory, streaming prompts via `stdin` (`-SkipOpenCodeGo` to omit). Never invoke expensive OpenCode tiers by default.
5. **Claude Opus (Antigravity `agy` CLI — OFF by Default):** Disabled by default (`skipOpus = true`) to protect limited quota. Pass `-IncludeOpus` only when user confirms quota >50%; includes a 24h automatic cooldown circuit breaker.

## Confidentiality & Anti-Sycophancy Rules
- **Confidentiality Gate:** Never transmit unpublished third-party peer-review manuscripts, grant proposals, `privacy: private` life notes, `.env` files, or credentials to external cloud CLIs.
- **Anti-Sycophancy Neutral Brief:** Ask independently for flaws, counterexamples, and failure boundaries without hinting at a preferred conclusion; include *"Research/verification only; do not post, send messages, edit files, or modify connected apps."*
- **Dual-Track Manuscript & Proposal Gate (Anti-Reviewer-Ratchet):** When auditing research proposals or manuscripts (`lj-write` outputs), evaluate **Track A (Senior-Editor Story & Domain Lexicon)** alongside **Track B (Statistical & Methodological Rigor)**. Route edge-case statistical patches strictly downstairs into `## Statistical & Technical Protocol` / Methods / Limitations / SI — never bloat Title, Highlights, Abstract, or main takeaways.
- **Anti-Over-Engineering & Stop-Line Guardrail (Academic Manuscript Panels):** When synthesizing multi-model manuscript feedback:
  1. **Separate Blockers from Perfectionism:** Strictly partition findings into **Must-Fix Publication Blockers** (substantive defects risking Desk Reject / Major Revision against comparable papers published in the target journal over the **past 2 years**) vs. **Optional Perfectionism** (extra models, decorative robustness checks, or taste). Multi-model consensus on optional polish is still optional — never promote it to a blocker.
  2. **Prevent Compounded Hedging & Machinery Creep:** Do not stack caveats across models (zero stacked hedging modals; zero preemptive disclaimers closing Title, Highlights, Abstract, or final takeaways). Enforce Audit–Rewrite separation (pass only locked substantive directives to the writer, never raw multi-model anxiety) and cap automated critique–rewrite loops at **2–3 rounds**.
  3. **Mandatory Stop-Line Section:** Every multi-model academic manuscript check MUST emit an explicit **Stop-Line** section naming the analyses, models, and scope boundaries that already meet the target journal bar and must **stay frozen**.
- **Cross-Platform Graceful Fallback:** Any missing or unauthenticated CLI can be omitted (`--skip-codex`, `--skip-grok`, `--skip-opencode-go`, `--skip-opus`), and exact active vs skipped lineages must be disclosed in the status bar.

## Execution & Mandatory Succinct Output Format
```bash
# Cross-platform (macOS / Linux / Windows):
node <skills-root>/lj-panel/scripts/run-multi-check.mjs --prompt-file "<utf8-prompt.md>" --cwd "<project-dir>"
```
```powershell
# Windows PowerShell convenience wrapper (accepts -IncludeOpus, -SkipCodex, -SkipGrok, -SkipOpenCodeGo, -CodexModel, -CodexEffort, -GrokEffort, -AttachFiles, -WebSearch):
powershell -NoProfile -ExecutionPolicy Bypass -File "<skills-root>/lj-panel/scripts/run-panel.ps1" -PromptFile "<utf8-prompt.md>" -Cwd "<project-dir>"
```

```markdown
> 核查：Gemini ✓ | Opus 5.5 (`med` / `high` / `skipped`) ✓ | Codex (`6.2-sol·med` / `6.2-astra·high[升档: 原因]` / `skipped`) ✓ | Grok 4.7 (`med` / `high` / `skipped`) ✓ | Muse-1.3 ✓ | DeepSeek-V4.1 ✓

**结论**：1–3 句直接给出最终判断与可执行动作。

**要点**：
- 3–5 条精炼单句结论，如实标注来源标签 `[共识]` / `[Gemini]` / `[Opus 5.5]` / `[Codex]` / `[Grok 4.7]` / `[Muse-1.3]` / `[DeepSeek]`（稿件评审面板须明确区分 `[Must-Fix Blocker]` 与 `[Optional Perfectionism]`）

**分歧**：仅在存在实质分歧时保留 1–3 行说明采纳依据；无冲突时直接省略本节。

**Stop-Line（稿件/学术评审面板必填）**：明确列出已达目标刊近 2 年发表水准、应保持冻结的分析/模型/范围，禁止跨模型叠加防御性限定词或非必要统计复杂度。
```

Follow [../_shared/honesty-constitution.md](../_shared/honesty-constitution.md), [../_shared/handoff-protocol.md](../_shared/handoff-protocol.md), and [../_shared/note-output.md](../_shared/note-output.md).
