---
name: lj-panel
description: "Run a 5-lineage verification panel (Gemini baseline + parallel Codex 6.2, Grok 4.7, Meta Muse 1.3, DeepSeek V4.1; Opus 5.5 opt-in) for high-stakes architecture, code, stats, or research plans. Trigger on \"综合检查\", \"多模型 check\", \"multi-check\", \"/multi-check\", \"lj-panel\", \"/lj-panel\", \"轻量 check\". Not for: trivial lookups, low-risk edits, or confidential unpublished peer-review manuscripts."
---

# lj-panel（多模型异构正交会诊台 · 原 `multi-check`）

Coordinate an **orthogonally diversified, cost-disciplined** verification panel across 5 active default pretraining/post-training lineages (plus opt-in 6th Opus 5.5 when quota >50%) — adjudicating disagreements by **code, math, and primary evidence rather than majority vote**:
1. **Lead Synthesizer (Current Antigravity Agent, e.g. Gemini 4 Carbon / Neon):** Forms an explicit independent baseline *before* reading external outputs, then adjudicates and synthesizes into a crisp verdict.
2. **OpenAI Codex (`codex` CLI):** Runs lean (`--ignore-user-config --ephemeral --sandbox read-only`) with local repo access (`-C`), concise output budget (`<=200 words`), and tiered effort (`gpt-6.2-sol · medium` routine; `gpt-6.2-sol · high` code/bug review; `gpt-6.2-astra · high` disclosed escalation for major architecture, concurrency/security, or critical scientific/statistical checks; never auto-enable `xhigh`).
3. **Grok (`grok` headless CLI — `grok-4.7` direct; explicit legacy grokbot fallback via `-GrokMode bot -BotName DeepCheck`):** Runs directly via `~/.grok/bin/grok.exe` (`-p --model grok-4.7 --no-memory --no-subagents`), with tiered reasoning effort (`-GrokEffort`: `medium` routine / auto-`high` on Astra escalation), zero desktop-app dependency, and optional isolated `-WebSearch` (`-SkipGrok` to omit). Inline-attached reviews run pure single-shot (`--max-turns 3`, tools disabled) so Grok never loops looking for already-attached files.
4. **OpenCode Go (`opencode` CLI — Cheap Orthogonal Pair ONLY):** Runs strictly the two inexpensive orthogonal models — Meta `muse-spark-1.3-contributor` and DeepSeek `deepseek-v4.1-flash` — isolated with empty [opencode-empty.json](scripts/opencode-empty.json) in a temp directory. **Never** run expensive OpenCode Go models (`kimi-k3`/`kimi-k3.1`, `deepseek-v4-pro`) by default (`-SkipOpenCodeGo` to omit).
5. **Claude Opus 5.5 (Antigravity `agy` CLI — OFF by Default):** Disabled by default (`skipOpus = true`) to protect limited Antigravity Opus quota. Pass `-IncludeOpus` only when user confirms Opus quota >50% (`medium` routine / auto-`high` on Astra escalation); includes a 24h automatic quota-exhaustion cooldown circuit breaker (`~/.cache/lj-panel/opus-cooldown.json`).

## Confidentiality & Anti-Sycophancy Rules
- **Confidentiality Gate:** Never transmit unpublished third-party peer-review manuscripts, grant proposals, `privacy: private` life notes, `.env` files, or credentials to external cloud CLIs.
- **Anti-Sycophancy Neutral Brief:** Ask independently for flaws, counterexamples, and failure boundaries without hinting at a preferred conclusion; include *"Research/verification only; do not post, send messages, edit files, or modify connected apps."*
- **Dual-Track Manuscript & Proposal Gate (Anti-Reviewer-Ratchet):** When auditing research proposals or manuscripts (`lj-write` outputs), evaluate **Track A (Senior-Editor Story & Domain Lexicon: `<=15`-word hook title, `ABT` opening tension, corpus-attested field vocabulary, zero defensive legalese)** alongside **Track B (Statistical & Methodological Rigor)**. Route any edge-case statistical patch (voids, ties, bitmasks, multiplicity hulls) strictly downstairs into `## Statistical & Technical Protocol` / SI—**never** allow reviewer edge cases to bloat main-text narrative, Title, Abstract, or main Hypothesis tables.
- **Graceful Cross-Platform Fallback:** If `agy`, `codex`, `grok`, or `opencode` is not installed/signed-in on a machine (declared in `evals/external-dependencies.json`), pass `-SkipOpus` / `-SkipCodex` / `-SkipGrok` / `-SkipOpenCodeGo` or run [`scripts/run-multi-check.mjs`](scripts/run-multi-check.mjs) directly via `node`, reporting exact active vs skipped lineages in the status bar.

## Execution & Mandatory Succinct Output Format
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "<skills-root>/lj-panel/scripts/run-panel.ps1" -PromptFile "<utf8-prompt.md>" -Cwd "<project-dir>"
# Backward-compatible alias `scripts/run-multi-check.ps1` accepts identical flags (-IncludeOpus, -SkipOpus, -OpusEffort, -OpusModel, -SkipCodex, -SkipGrok, -GrokModel, -GrokEffort, -SkipOpenCodeGo, -CodexModel, -CodexEffort, -AttachFiles, -WebSearch).
```

```markdown
> 核查：Gemini ✓ | Opus 5.5 (`med` / `high` / `skipped`) ✓ | Codex (`6.2-sol·med` / `6.2-astra·high[升档: 原因]` / `skipped`) ✓ | Grok 4.7 (`med` / `high` / `skipped`) ✓ | Muse-1.3 ✓ | DeepSeek-V4.1 ✓

**结论**：1–3 句直接给出最终判断与可执行动作。

**要点**：
- 3–5 条精炼单句结论，如实标注来源标签 `[共识]` / `[Gemini]` / `[Opus 5.5]` / `[Codex]` / `[Grok 4.7]` / `[Muse-1.3]` / `[DeepSeek]`

**分歧**：仅在存在实质分歧时保留 1–3 行说明采纳依据；无冲突时直接省略本节。
```

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md).
