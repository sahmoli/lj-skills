# Vault Workbench Adapter (`lj-sync`)

Load this adapter when syncing to an Obsidian vault workbench (detected via `$LJ_WORKBENCH_DIR` or `<vault-root>/AGENTS.md`):

1. **Read Governance First:** Respect `<vault-root>/AGENTS.md` and `<vault-root>/_system/SPEC-Naming-and-Changelog.md` (ASCII `kebab-case` project folders, single canonical `STATUS.md`, zero `_v2`/`.bak` files, `20_wiki/` cleanroom, `30_work/life/` privacy isolation).
2. **Locate Project `STATUS.md`:** Scan `<vault-root>/30_work/**/STATUS.md` by `project_id` or `workspace_paths`. Ask before creating a new `STATUS.md` if none matches.
3. **Confirmed vs Pulse Queue:**
   - Confirmed status/tasks: resolve the unique frontmatter `project_id` under `30_work/`. Writes compare the digest of the bytes read; use `--expected-status-sha256`, `--expected-tasks-sha256` and `--expected-queue-sha256` to bind an earlier review. Use `scripts/sync_workbench.py` (`--workbench <vault-root>`).
   - Unconfirmed background pulse or `[x]` queue promotion: when `<vault-root>/_system/scripts/apply-agy-pulse.mjs` is present, run:
     ```powershell
     node <vault-root>/_system/scripts/apply-agy-pulse.mjs --apply <payload.json> --git-commit
     node <vault-root>/_system/scripts/apply-agy-pulse.mjs --accept-checked
     ```
