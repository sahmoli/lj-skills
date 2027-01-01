# GitHub v5.0.0 Release & SEO Metadata Preset (Local Draft — Do Not Execute Until Approved)

> **LOCAL-ONLY DRAFT:** Nothing in this file has been pushed or applied to GitHub. Review the rendered READMEs and visual assets locally first, then run the commands below only after explicit approval.

---

## 1. GitHub Repository `About` Description

- **Recommended Description** *(212 characters — well within GitHub's 350-character limit)*:

```text
Verifiable AI research skills (12 core + 4 optional) & 5 human-gated workflows for Claude Code, Codex, Antigravity, Cursor & OpenCode. Zero-dep Python 3.11+ local citation, numeric-drift & offline airlock checks.
```

- **Website URL:** `https://juanli.me/resources/skills/`
- **Social Preview Image:** Upload `assets/social-preview.png` (`1280 × 640 px`, `< 100 KB`) under **Settings → General → Social preview**.

---

## 2. Curated GitHub Repository `Topics` (18 Topics)

```text
ai-agents, agent-skills, scientific-research, reproducible-research, citation-verification, literature-review, academic-writing, peer-review, claude-code, codex, cursor, antigravity, opencode, python, offline-first, research-workflows, ecology, science-communication
```

---

## 3. Installer Ecosystem Compatibility Note (`npx skills add` vs `scripts/install_skills.py`)

- All 16 `lj-*/SKILL.md` files conform to the core Agent Skills YAML frontmatter (`name` + `description`), and `lint/lint_skills.py` strictly enforces exact 2-line frontmatter closure.
- However, **48 scripts across 14 of the 16 skills** import shared verification helpers from sibling `_shared/` and `_lj/` directories, and 6 `SKILL.md` files link to `_lj/`, `_shared/`, or `templates/`.
- Single-directory installers such as `npx skills add` copy individual `lj-*` folders in isolation without `_shared/` or `_lj/`, which would cause `ModuleNotFoundError` at script runtime.
- Therefore, `scripts/install_skills.py` (and `./install.sh`, plus `--with-agents` for `~/.agents/skills`) remains the canonical installer and is highlighted alongside the zero-CLI Agent Self-Install prompt in both READMEs.

---

## 4. `v5.0.0` GitHub Release Title & Bilingual Notes

- **Tag:** `v5.0.0`
- **Title:** `lj-skills v5.0.0 — 16 Orthogonal Research Skills, 0+5+1 Architecture & Offline Verification`

### Release Body (Copy-Paste Ready)

```markdown
## lj-skills v5.0.0

**English** · [中文说明](#中文发布说明)

### Highlights

- **`0 + 5 + 1` Architecture (12 Core + 4 Optional Orthogonal Skills):** Start every task in Layer `0` (ordinary conversation, zero skill overhead) and escalate on demand to single-responsibility skills across Corpus, Evidence, Audit, Review, Studio (`*` optional), and Grant (`+1`).
- **5 Human-Gated Workflows (`WF01–WF05`):** Reproducible, read-only JSON planning (`_lj/lj.py`) with mandatory human sign-off gates (`scope`, `question`, `corpus`, `claim`, `permission`, `disposition`, `authorship`).
- **Zero-Dependency Python 3.11+ Core Verification:** Deterministic local checks for PDF physical page anchors (`pdf_to_md.py`), reported statistics (`verify_numerics.py`), manuscript drift (`check_drift.py`), offline/confidential citation auditing (`verify_claims.py --confidential`), and offline journal cards (`venues.py`, 23 bundled cards).
- **Multi-Host Installer & Topology Audit:** `scripts/install_skills.py` supports `link` and `copy` modes, `--profile core|full`, `--only`, `--optional`, `--with-agents`, and `--check-host-topology` across Claude Code, Codex, Antigravity, OpenCode, and custom destinations.
- **v4.1 Compatibility:** `lj-fetch` returns to core; `lj-design` → `lj-question` and `lj-journal` → `lj-review` ship with forwarding shims through v5.x (planned sunset in v6.0).

### Verification

- `python -B scripts/check_python_floor.py` (Python 3.11)
- `python -B lint/run_checks.py`
- `python -B -m unittest discover -s tests`

---

## 中文发布说明

- **`0 + 5 + 1` 架构（12 核心 + 4 可选正交技能）：** 默认停留在 `0 · 普通直聊`（零技能开销），仅在涉及本地文件、页码原句、统计复算、盲审隔离、视觉验收或基金规则时按需唤醒对应原子技能。
- **5 条人类门禁工作流（`WF01–WF05`）：** 覆盖立题、检索综述、分析成稿、盲审修回与教学图解全流程，关键节点均需研究者本人拍板。
- **零外部依赖 Python 3.11+ 本地核验底座：** 内置 PDF 页码锚点、统计数值一致性复核、改稿防漂移、默认离线气闸引文审计（`--confidential` 硬阻断外连）及 23 刊离线选刊卡。
- **多宿主一键安装与拓扑检查：** 支持 Claude Code、Codex、Antigravity、OpenCode 及自定义目录的 `link`/`copy` 安装、干跑预览与多客户端挂载审计。
- **v4.1 平滑迁移：** `lj-fetch` 回归核心；`lj-design`（→ `lj-question`）与 `lj-journal`（→ `lj-review`）保留向下兼容转发壳。
```

---

## 5. Exact Post-Approval Publish Commands *(DO NOT RUN BEFORE SIGN-OFF)*

After inspecting the local preview and merging this branch into `main`:

```sh
# 1. Push main and create annotated v5.0.0 tag
git push origin main
git tag -a v5.0.0 -m "lj-skills v5.0.0"
git push origin v5.0.0

# 2. Update GitHub repository About description, homepage, and 18 topics
gh repo edit sahmoli/lj-skills \
  --description "Verifiable AI research skills (12 core + 4 optional) & 5 human-gated workflows for Claude Code, Codex, Antigravity, Cursor & OpenCode. Zero-dep Python 3.11+ local citation, numeric-drift & offline airlock checks." \
  --homepage "https://juanli.me/resources/skills/" \
  --add-topic ai-agents --add-topic agent-skills --add-topic scientific-research \
  --add-topic reproducible-research --add-topic citation-verification --add-topic literature-review \
  --add-topic academic-writing --add-topic peer-review --add-topic claude-code \
  --add-topic codex --add-topic cursor --add-topic antigravity \
  --add-topic opencode --add-topic python --add-topic offline-first \
  --add-topic research-workflows --add-topic ecology --add-topic science-communication

# 3. Publish GitHub Release v5.0.0 (paste release notes above into a temp file notes.md)
gh release create v5.0.0 \
  --repo sahmoli/lj-skills \
  --title "lj-skills v5.0.0 — 16 Orthogonal Research Skills, 0+5+1 Architecture & Offline Verification" \
  --notes-file notes.md

# 4. Manual step in GitHub Web UI:
#    Settings -> General -> Social preview -> Upload assets/social-preview.png (1280x640)
```
