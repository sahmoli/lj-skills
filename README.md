# lj-skills

Research skills for a single investigator or a host that coordinates independent agents. The v5.0 release has twelve core research skills, four optional skills and five [workflow recipes](_lj/recipes.json). Use ordinary conversation for reasoning. Call a local check when the answer depends on bytes, counts, calculations or geometry. Keep scientific interpretation, use of confidential material and release under human control.

> **Open-source release note (AS-IS):** This repository is shared open-source as-is under MIT + CC BY 4.0 as a methodological and reproducible-workflow reference. No 1-on-1 environment or setup troubleshooting is provided.

[中文速览](#中文速览) · [Host protocol](_lj/README.md) · [Migration](#migration-from-v41) · [Methods and test cases](evals/README.md)

## 2-Minute Quickstart

Python 3.11 or later runs the planner, text anchors, bindings and numerical checks without installing packages. Run these from the checkout or invoke the same files by absolute path from an empty project.

```sh
python -B _lj/lj.py plan WF02 --stop-after reconcile
python -B _lj/lj.py route acquire
python -B _lj/lj.py layout deep-read
python -B _lj/lj.py hash README.md
python -B scripts/install_skills.py --list --profile full
```

For an agent host, choose its **skills directory**. Keep the installed tree together so relative resources resolve. Set `--dest` explicitly for a project or a particular client. Use `link` for one maintained checkout, `copy` for a standalone installation. Preview changes first.

```sh
python scripts/install_skills.py copy --profile core --dest ../example-skills --dry-run
python scripts/install_skills.py copy --profile core --dest ../example-skills
python scripts/install_skills.py copy --profile core --optional lj-figure --dest ../example-skills
python scripts/install_skills.py copy --profile core --optional lj-capture --dest ../example-skills
python scripts/install_skills.py copy --only lj-search --dest ../search-only-skills
python scripts/install_skills.py copy --profile full --dest ../example-skills
```

Replace `../example-skills` with an empty or managed destination **outside** this checkout. The same commands work in PowerShell. On POSIX `./install.sh` is a thin wrapper. With no destination, the installer considers configured Claude Code, Codex, Antigravity and OpenCode skill directories when their parents exist. Set `CLAUDE_SKILLS_DIR`, `CODEX_SKILLS_DIR`, `ANTIGRAVITY_SKILLS_DIR`, `OPENCODE_SKILLS_DIR` or `LJ_DESTS` to override discovery. Use an explicit destination when the host layout differs. No client, notebook, model key or personal folder is required by the core.

## 中文速览

**`0 + 5 + 1` 心智地图：** 默认从 **`0 · 普通对话`** 开始——早期灵感漫谈、常规概念问答、无源短文润色或一般方法讨论，直接用模型原生推理，不加载技能、不建卷宗。只有当任务涉及**本地资料、原文锚点、数值底账、盲审隔离、视觉验收或具体基金规则**时，再按下面 **`5 + 1`** 分组调用对应的原子技能（底层保持 16 个职责正交的薄契约，模型一步直达，无需二次跳转）。私密材料只在获准的隔离环境处理；公开核验工具不会替人批准科研结论或对外发布。

| 分组 (`0+5+1`) | Entry | Use it for |
|---|---|---|
| **0 · 直聊** | *(不加载技能)* | 开放脑暴、常识解释、一般方法讨论与无源文字润色 |
| **1 · 资料 Corpus** | [lj-search](lj-search/SKILL.md) | 学术发现、引文谱系、系统检索与候选清单 |
| **1 · 资料 Corpus** | [lj-fetch](lj-fetch/SKILL.md) | 合法全文、PDF 核验与提取、公开文本和官方字幕批采 |
| **1 · 资料 Corpus** | [lj-capture](lj-capture/SKILL.md) | 可选 · 公开网页、微信公众号文章与音视频转写 |
| **2 · 证据 Evidence** | [lj-read](lj-read/SKILL.md) | 单篇精读、页码原句和统计复核 |
| **2 · 证据 Evidence** | [lj-synthesis](lj-synthesis/SKILL.md) | 多源综合、证据矩阵、研究重叠和前沿变化 |
| **3 · 审计 Audit** | [lj-question](lj-question/SKILL.md) | 选题、机制、竞争解释、判别式设计及流程调度 |
| **3 · 审计 Audit** | [lj-concept](lj-concept/SKILL.md) | 概念边界、反例和基础原理推导 |
| **3 · 审计 Audit** | [lj-analyze](lj-analyze/SKILL.md) | 估计、底账、样本与独立复算核对 |
| **3 · 审计 Audit** | [lj-write](lj-write/SKILL.md) | 稿件、回复信、关键结果绑定与改稿差异 |
| **3 · 审计 Audit** | [lj-cite](lj-cite/SKILL.md) | 引文身份、更新或撤稿、原文支撑与证据上限 |
| **4 · 评审 Review** | [lj-review](lj-review/SKILL.md) | 自审、获准审稿、修回、选刊与[专刊征稿](lj-review/references/venues.md) |
| **4 · 评审 Review** | [lj-panel](lj-panel/SKILL.md) | 显式点名的多模型会诊、独立交叉核查与证据裁决（禁止隐式触发） |
| **5 · 视觉 Studio** | [lj-figure](lj-figure/SKILL.md) | 可选 · 期刊静态图与实际导出检查 |
| **5 · 视觉 Studio** | [lj-web](lj-web/SKILL.md) | 可选 · 图解、网页、概念卡和海报 |
| **5 · 视觉 Studio** | [lj-slides](lj-slides/SKILL.md) | 可选 · 互动 HTML 课件与原生 PPTX |
| **+1 · 基金 Grant** | [lj-grant](lj-grant/SKILL.md) | 基金申报立意、资助规则、可行性与联署终审（国自然专项在安装 `lj-nsfc` / `lj-nsfc-diagram` 时自动退让给后者） |

Machine-readable ownership, profiles, cluster topology, and deprecation shims are defined in [config/decision-owners.json](config/decision-owners.json) alongside [config/skill-inventory.json](config/skill-inventory.json). Verify multi-client mounts on Windows/POSIX with `python scripts/install_skills.py --check-host-topology [--nsfc-root DIR] [--private-root DIR]`.

Discovery uses the Python standard library and hands a reviewed `manifest.json` to `lj-fetch`. For local import, supply a local extraction engine and keep the originals. A PDF text extraction alone makes no identity claim. Transcription needs a local faster-whisper installation and a complete model directory. Remote discovery, OA, web and media requests require `--online` and either `--privacy published` or an authorized `--privacy public-candidate`. Optional external processors also require `--allow-agent` and a configured service. The citation tool has its own `--online` opt-in. Never grant it for private or referee material. The examples below refer to files in the researcher's project.

```sh
python lj-fetch/scripts/pdf_to_md.py --pdf paper.pdf --ocr off
python lj-capture/scripts/fetch_audio.py --offline --audio-file talk.mp4 --model ./model --out-dir transcripts
python lj-read/scripts/verify_numerics.py --input checks.json --fail-on-discrepancy
python lj-cite/scripts/verify_claims.py refs.json --confidential --corpus-dir papers --out citations.json
```

选刊可离线查询。运行 `python lj-review/scripts/venues.py --journal nature` 定位随包深度卡。另接[本地目录](lj-review/references/venues.md)后，`--catalog venues.json --calls` 可查专刊、跨刊合集及日期。工具不上传稿件，不改写卡片。

## Workflows

| Workflow | Decisions that change the run |
|---|---|
| [WF01 · Spark to proposal](workflows/01-spark-to-proposal.md) | Acquisition scope, discriminating question, stop rule |
| [WF02 · Search to synthesis](workflows/02-wide-search-to-synthesis.md) | Scope before acquisition, evidence coverage before reading |
| [WF03 · Data to manuscript](workflows/03-data-to-manuscript.md) | Analysis scope and claim ceiling before parallel text and figure |
| [WF04 · Review to submission](workflows/04-review-to-submission.md) | Processing permission before opening material, then disposition |
| [WF05 · Knowledge to teaching](workflows/05-knowledge-to-teaching-and-web.md) | Authorship and medium before rendering |

Use `core` for WF01, WF02, WF04 and text-only WF03. Add `lj-figure` for the WF03 figure branch or `lj-slides` / `lj-web` for WF05. The planner produces no external side effects. A host command such as `/run-workflow` must explicitly consume its JSON. The [protocol](_lj/README.md) describes state, receipts, gates, evidence anchors and exit codes. An answer in chat does not require a dossier.

## Migration from v4.1

| Previous trigger | Current owner | Direct route |
|---|---|---|
| `lj-design` | `lj-question` | `design` |
| `lj-journal` | `lj-review` | `venue` |
| `lj-workflow` | `lj-question` | `plan WF01` through `WF05` |

Resolve the historical names through [route aliases](_lj/recipes.json). Host-specific slash aliases require a host mapping. `lj-fetch` is a core skill again. Move any v5 acquisition commands from `lj-search/scripts/` to `lj-fetch/scripts/`. The legacy `lj-fetch` web and audio commands forward when optional `lj-capture` is installed. Old design and guideline paths still forward. Journal cards live in [lj-review/journals](lj-review/journals/). See the [workflow pages](workflows/) and [migration notes](revision-log.md).

Test in a separate directory before switching clients. Copy installs refuse to overwrite edited managed trees and foreign directories. `--adopt-existing` accepts exact links to this checkout. On a fresh destination, `--only NAME` installs the named skill with shared resources. On a managed destination it refreshes named directories without pruning. Select a complete profile when migrating. Profile changes can remove clean managed components. Preview `--uninstall --dest DIR --dry-run` before uninstalling managed entries.

## Prerequisites and verification

- Optional local tools include PyMuPDF for PDF inspection, OCR for scans, faster-whisper for ASR, PyYAML for full YAML and journal checks, and plotting, browser or presentation dependencies for the requested visual medium. See [optional dependencies](evals/external-dependencies.json).
- [Test dependencies](requirements-test.txt) support the full Python suite. R, office and browser checks still need their own runtimes. A skipped render is unverified.
- Run `python -B lint/run_checks.py`, `python -B -m unittest discover -s tests` and, with Python 3.11, `python -B scripts/check_python_floor.py`. See [checks](lint/README.md). Routing fixtures cover intended choices. Only host trials can measure actual trigger accuracy.

## License and citation

Python and other code are [MIT licensed](LICENSES/MIT.txt). Prompts, references, workflows, recipes and metadata use [CC BY 4.0](LICENSES/CC-BY-4.0.txt). Third-party materials retain their [notices](THIRD_PARTY.md). See [CITATION.cff](CITATION.cff) for the v5.0.0 release citation.
