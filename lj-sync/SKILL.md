---
name: lj-sync
description: "Sync confirmed research/architecture decisions, artifact links, and next actions to local workbench (STATUS.md, TASKS.md, sync-queue.md) with SHA-256 CAS and authorship guard. Trigger on \"/lj-sync\", \"/hub-sync\", \"同步到工作台\", \"落盘到 hub\", \"更新项目状态和任务\". Not for: manuscripts (lj-write) or concept cards (lj-concept)."
---

# lj-sync

Persist confirmed project state, architecture pointers, and deduplicated next actions into a local Markdown workbench without overwriting human-written reflections or creating `_v2`/`.bak` duplicates.

## Core Safety Rules
1. **Separate Confirmed Decisions from Unconfirmed Ideas:**
   - **Confirmed decisions** update the target project's canonical `STATUS.md` in place (appending a dated 1-line `## Changelog` entry).
   - **Confirmed next actions** append `- [ ] [<project_id>] <action>` under `## P0` / `## P1` / `## P2` in `TASKS.md` (deduplicated against open tasks).
   - **Unconfirmed / exploratory ideas** stage cleanly into `sync-queue.md` (`<workbench>/00_inbox/agy-sync-queue.md` on `<vault-root>`) so `TASKS.md` and `NOW.md` stay zero-noise.
2. **Optimistic SHA-256 CAS & Zero Code/Data Copying:**
   - Run [scripts/sync_workbench.py](scripts/sync_workbench.py) with `--expected-status-sha256`, `--expected-tasks-sha256`, or `--expected-queue-sha256` to bind a reviewed snapshot; every write verifies the digest of the exact bytes it read; abort on `409 Conflict` if modified concurrently.
   - Never copy code repositories or heavy datasets into a Markdown workbench — reference them via `workspace_paths` and `architecture_docs`.
3. **Vault Adapter (`<vault-root>`):** When `$LJ_WORKBENCH_DIR` or auto-detection resolves to `<vault-root>`, read [references/adapter-hub.md](references/adapter-hub.md) and obey `<vault-root>\AGENTS.md` (`20_wiki/` cleanroom, `30_work/life/` isolation, and optional `apply-agy-pulse.mjs` queue promotion).
4. **Scoped Note & Ledger Hygiene ([note_hygiene.py](../_shared/note_hygiene.py)):** On explicitly named files only (never whole-vault sweeps), run `ledger-lint <file>` for quantitative ledgers (6 required metadata fields + `0` vs `NA` hygiene), `supersede <old.md> --by <new.md>` (dry-run by default, cycle-checked, SHA-256 CAS) to retire outdated notes without mutating immutable IDs or `10_raw/`, and `cleanroom-guard` before any `20_wiki/` AI-block update.

Follow the [suite honesty and authorization rules](../_shared/honesty-constitution.md), [disk handoff protocol](../_shared/handoff-protocol.md), and [unified Markdown note contract](../_shared/note-output.md).
