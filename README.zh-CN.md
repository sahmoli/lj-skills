<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/hero-light.svg">
    <img alt="lj-skills v5.0.0 — 面向实证科研与互动教学的可核验智能体技能套件" src="assets/hero-light.svg" width="100%">
  </picture>
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong>
  &nbsp;|&nbsp;
  <a href="https://juanli.me/zh/resources/skills/"><strong>中文在线目录：juanli.me/zh/resources/skills/</strong></a> · <a href="https://juanli.me/resources/skills/">Interactive Web Explorer</a>
  &nbsp;|&nbsp;
  <a href="#5-条人类门禁工作流">5 条工作流</a> · <a href="evals/README.md">评测与验证</a>
</p>

<p align="center">
  <a href="https://github.com/sahmoli/lj-skills/releases"><img alt="Release v5.0.0" src="https://img.shields.io/badge/Release-v5.0.0-94501F"></a>
  <a href="#30-秒零门槛上手"><img alt="SKILL.md Hosts" src="https://img.shields.io/badge/SKILL.md-Claude_%7C_Codex_%7C_AGY_%7C_Cursor_%7C_OpenCode-1B4D52"></a>
  <a href="#可选依赖与本地验证"><img alt="Python 3.11+ Core" src="https://img.shields.io/badge/Core-Python_3.11%2B_(0_Deps)-275D46"></a>
  <a href="https://github.com/sahmoli/lj-skills/actions/workflows/verify.yml"><img alt="Verification CI" src="https://github.com/sahmoli/lj-skills/actions/workflows/verify.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License MIT &amp; CC BY 4.0" src="https://img.shields.io/badge/License-MIT_%26_CC_BY_4.0-685F58"></a>
</p>

---

## 为什么用 `lj-skills`？

通用 AI 对话很适合灵感脑暴、思路拆解和初稿润色——但只要跨学科实证科研进入**引文核对、样本量统计、改稿保真或盲审材料处理**，纯聊天模型就很容易“听起来头头是道，细查处处穿帮”。`lj-skills` 为 **Claude Code、OpenAI Codex、Google Antigravity、Cursor 与 OpenCode** 提供一层薄而可核验的科研技能体系：平时零存在感，涉及字节、数值、页码与合规边界时自动调用本地 Python 确定性脚本把关：

- **防假引文与断章取义（`lj-cite`、`lj-read`）：** 逐条核对 DOI 身份、撤稿/勘误信号、PDF 物理页码锚点（`<!-- pdf-pNNNN -->`）与原文原句支撑，杜绝“张冠李戴”。
- **防改稿数字与样本量暗中漂移（`lj-analyze`、`lj-write`）：** 锁住样本量守恒与独立复算（`verify_numerics.py`），并将正文数字绑定到带 SHA-256 指纹的结果底账（`check_drift.py`），一改就查得出。
- **防盲审稿与未公开数据外泄（`--confidential` 离线气闸）：** 核心核验**默认完全离线**；盲审稿与未公开标书绝不上传云端，所有外部联网均需显式 `--online` 授权，并在 `--confidential` 模式下硬性阻断（`exit 13`）。

---

## 30 秒零门槛上手

核心规划器、文本锚点、数值复核与防漂移检查仅依赖 **Python 3.11+ 标准库（零第三方包）**。请通过 `scripts/install_skills.py` 整体安装，确保共享目录（`_lj/`、`_shared/`、`workflows/`、`templates/`）随技能一同就位。

### 方式 1 · 零命令行让 AI 自动安装（最推荐给科研用户）

直接把下面这段话复制给 **Claude Code、Codex、Antigravity 或 Cursor**：

```text
请把 https://github.com/sahmoli/lj-skills.git 克隆到当前项目之外的一个本地目录，然后先执行预览：
python scripts/install_skills.py copy --profile full --dry-run
告诉我你检测到了哪些本机技能目录，经我确认后再去掉 --dry-run 正式安装（如果只需要 12 个核心科研技能，请换成 --profile core）。
```

### 方式 2 · 终端自动探测安装

在本地仓库根目录执行。不传 `--dest` 时，安装器会自动探测本机已存在的 **Claude Code**（`~/.claude/skills`）、**Codex**（`~/.codex/skills`）、**Antigravity**（`~/.gemini/config/skills`）与 **OpenCode**（`~/.config/opencode/skills`）目录（加 `--with-agents` 可同步加入 `~/.agents/skills`）：

```sh
# 1. 先预览将要挂载或复制的条目（无副作用）
python scripts/install_skills.py link --profile full --dry-run

# 2. 符号链接 / Junction 挂载（适合跟随本地仓库持续更新）
python scripts/install_skills.py link --profile full

# 或复制一份独立的 12 项核心技能到自定义宿主目录
python scripts/install_skills.py copy --profile core --dest ../example-skills
```

> 在 macOS / Linux 上可使用 `./install.sh` 薄封装；如需覆盖自动发现目录，可设置 `CLAUDE_SKILLS_DIR`、`CODEX_SKILLS_DIR`、`ANTIGRAVITY_SKILLS_DIR`、`OPENCODE_SKILLS_DIR` 或 `LJ_DESTS`。`--dest` 必须指向本仓库**外部**的目录。

### 方式 3 · 按需单技能 / 可选扩展安装

```sh
python scripts/install_skills.py --list --profile full
python scripts/install_skills.py copy --only lj-search --dest ../search-only-skills
python scripts/install_skills.py copy --profile core --optional lj-figure --dest ../example-skills
python scripts/install_skills.py copy --profile core --optional lj-capture --dest ../example-skills
```

### 装好后第一句怎么问 AI？

安装完成后直接用自然语言提问即可，无需死记斜杠命令：

| 科研场景 | 可直接复制的自然语言提问 | 自动唤醒的技能 | 触发的本地核验动作 |
|---|---|---|---|
| **1. 单篇 PDF 原话与数值复核** | 「请精读 `papers/smith-2024.pdf`，标出主效应结论的 PDF 物理页码与原句，并复算文中报告的 t/df/p 值是否存在数值矛盾。」 | `lj-read`（+ `lj-fetch`） | `pdf_to_md.py` · `verify_numerics.py` · `_lj/lj.py anchor` |
| **2. 稿件与统计表防漂移核查** | 「请对照 `results-ledger.json` 核查 `draft-v1.md` 到 `draft-v2.md` 的改动，抓出任何样本量、p 值、分母变动或过度因果拔高。」 | `lj-write`（+ `lj-analyze`） | `validate_analysis.py` · `check_drift.py` |
| **3. 离线选刊 / 征稿与盲审门禁** | 「离线查一下 `nature` 的投稿卡片信息，并在**严格离线模式**下核对 `referee-ms.md` 中的引文是否都能在 `./papers` 里找到原文支撑。」 | `lj-review` + `lj-cite` | `venues.py --journal nature` · `verify_claims.py --confidential` |
| **4. 多源检索到综述证据矩阵** | 「帮我制定可复现的范围检索策略，校验已下载 PDF 的完整性，并把精读结果汇总为标注数据集重叠的证据矩阵。」 | `lj-search` → `lj-fetch` → `lj-synthesis` | `verify_pdf.py` · `extract_rcs.py` · `build_matrix.py` |

---

## `0 + 5 + 1` 架构与完整 16 技能总表

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg">
    <img alt="lj-skills 0 + 5 + 1 架构总览" src="assets/architecture-light.svg" width="100%">
  </picture>
</p>

默认始终从 **`0 · 普通直聊`** 开始：早期灵感漫谈、常规概念解释、一般方法讨论与无源短文润色，直接用模型原生推理，**不加载技能、不建卷宗、零额外负担**。只有当任务涉及**本地文件、页码原句、数值底账、盲审隔离、视觉验收或基金规则**时，再按需唤醒下面 **`5 + 1`** 分组中的 16 个职责正交原子技能（**核心 12 + 可选 4**）。**人类决策门禁（Human Gate）**贯穿全程：科研结论判断、保密材料使用与对外发布永远由研究者本人拍板。

| 分组 (`0+5+1`) | 技能入口 | 级别 | 适用场景与核心职责 |
|---|---|---|---|
| **0 · 直聊** | *（不加载技能）* | 默认 | 开放脑暴、常识解释、一般方法讨论与无源文字润色 |
| **1 · 资料 Corpus** | [`lj-search`](lj-search/SKILL.md) | 核心 | 文献与专著发现、引文谱系追踪、先例核查与可复现范围检索 |
| **1 · 资料 Corpus** | [`lj-fetch`](lj-fetch/SKILL.md) | 核心 | 合法全文获取、PDF 完整性校验与 OCR（`pdf_to_md.py`）、公开文本与官方字幕批采 |
| **1 · 资料 Corpus** | [`lj-capture`](lj-capture/SKILL.md) | **可选** | 公开网页与微信公众号文章抓取（`fetch_web.py`）、离线音视频转写（`fetch_audio.py`） |
| **2 · 证据 Evidence** | [`lj-read`](lj-read/SKILL.md) | 核心 | 单篇论文 / 专著 / 录音精读、PDF 物理页码与时间戳原句定位、统计数值复核 |
| **2 · 证据 Evidence** | [`lj-synthesis`](lj-synthesis/SKILL.md) | 核心 | 多源文献综合、证据矩阵构建（`build_matrix.py`）、研究数据集重叠排查与前沿更新 |
| **3 · 审计 Audit** | [`lj-question`](lj-question/SKILL.md) | 核心 | 选题比较、撞库核查、竞争假设、机制卡点诊断、研究设计（原 `lj-design`）及 WF01–WF05 调度 |
| **3 · 审计 Audit** | [`lj-concept`](lj-concept/SKILL.md) | 核心 | 争议概念边界辨析、反例构造与学科先修关系图 |
| **3 · 审计 Audit** | [`lj-analyze`](lj-analyze/SKILL.md) | 核心 | 统计估计、样本量守恒、标准结果底账校验与学生/协作者复算交接审计 |
| **3 · 审计 Audit** | [`lj-write`](lj-write/SKILL.md) | 核心 | 学术论文、回复信写作、关键结果数值绑定与改稿防漂移检查（`check_drift.py`） |
| **3 · 审计 Audit** | [`lj-cite`](lj-cite/SKILL.md) | 核心 | 引文身份核验、撤稿与勘误排查、原文支撑比对与证据分母核查 |
| **4 · 评审 Review** | [`lj-review`](lj-review/SKILL.md) | 核心 | 稿件自审、获准审稿、修回分级、离线选刊（内置 23 刊深度卡）与[专刊征稿](lj-review/references/venues.md)（原 `lj-journal`） |
| **4 · 评审 Review** | [`lj-panel`](lj-panel/SKILL.md) | 核心 | **仅显式点名触发：** 多模型独立会诊（Panel/Council）、交叉回应与证据裁决（严禁常规任务自动触发） |
| **5 · 视觉 Studio** | [`lj-figure`](lj-figure/SKILL.md) | **可选** | 期刊静态统计图与机制图设计、色觉无障碍预览、版式审计与印刷前验收 |
| **5 · 视觉 Studio** | [`lj-web`](lj-web/SKILL.md) | **可选** | 读者节奏网页图解、视觉笔记、概念卡、目录页与海报构建及渲染验收 |
| **5 · 视觉 Studio** | [`lj-slides`](lj-slides/SKILL.md) | **可选** | 互动 HTML 教学课件与原生可编辑 PPTX 学术报告制作及画面核验 |
| **+1 · 基金 Grant** | [`lj-grant`](lj-grant/SKILL.md) | 核心 | 基金立意、资助指南对齐、字数/预算/合规核查与打包哈希锁（安装 `lj-nsfc` / `lj-nsfc-diagram` 时国自然专项自动退让给后者） |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/verify-demo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/verify-demo-light.svg">
    <img alt="本地确定性核验示意：自然语言指令触发 verify_numerics.py、verify_claims.py 与 SHA-256 回执" src="assets/verify-demo-light.svg" width="100%">
  </picture>
</p>

机器可读的技能归属、安装配置、分组拓扑与兼容转发关系定义在 [`config/decision-owners.json`](config/decision-owners.json) 与 [`config/skill-inventory.json`](config/skill-inventory.json) 中。

---

## 5 条人类门禁工作流

可执行的工作流配方定义在 [`_lj/recipes.json`](_lj/recipes.json) 中。每条工作流都在关键节点设立人类拍板门禁，防止 AI 擅自扩大检索范围、拔高结论上限或触碰受限材料。

| 工作流 | 适合什么科研阶段 | 决定走向的人类门禁 |
|---|---|---|
| [**WF01 · 从灵感火花到判别式开题**](workflows/01-spark-to-proposal.md) | 从模糊问题出发，经先例排查与可行性探针，形成可立项的判别式研究设计 | 检索范围（`scope`）· 判别式核心问题（`question`）· 止损规则 |
| [**WF02 · 广域检索到综述证据矩阵**](workflows/02-wide-search-to-synthesis.md) | 系统检索、逐篇对账全文获取覆盖率，并沉淀可溯源的多源综述证据矩阵 | 下载范围（`scope`）· 精读前语料覆盖率对账（`corpus`） |
| [**WF03 · 从原始数据到数值绑定成稿**](workflows/03-data-to-manuscript.md) | 完成统计分析与独立复算，再并行推进正文撰写与期刊图表并锁死数值一致 | 分析范围（`scope`）· 正文与图表并行前的结论上限（`claim`） |
| [**WF04 · 审稿隔离、选刊与修回回复**](workflows/04-review-to-submission.md) | 在合规气闸内开展审稿、匹配目标期刊/专刊征稿，或撰写逐条回复信 | 打开材料前的处理授权（`permission`）· 撰写回复前的修回裁决（`disposition`） |
| [**WF05 · 从文献证据到互动课件与网页图解**](workflows/05-knowledge-to-teaching-and-web.md) | 将一手科研文献转化为互动教学幻灯片（`lj-slides`）或网页视觉笔记（`lj-web`） | 渲染前的作者归属与目标载体确认（`authorship`：`slides` / `web`） |

- **安装组合建议：** `WF01`、`WF02`、`WF04` 及纯文字版 `WF03`（`--text-only`）仅需 `--profile core`；`WF03` 图表分支加 `--optional lj-figure`，`WF05` 加 `--optional lj-slides` / `lj-web`（或直接安装 `--profile full`）。
- 规划器（`_lj/lj.py`）只输出 JSON，无任何外部副作用；完整状态协议、SHA-256 回执、门禁与退出码见 [宿主协议文档](_lj/README.md)。

---

## 仓库目录导览与底层脚本参考

仓库根目录共有 **18 个 `lj-*` 目录**：其中 **16 个为 v5.0 正式公开技能**（核心 12 + 可选 4），另外 **2 个（`lj-design/`、`lj-journal/`）是 v4.1 → v5.0 向下兼容转发壳**（计划在 v6.0 移除），确保旧项目脚本调用不会中断。

- `lj-*/` — 16 项正交技能（`SKILL.md`、`references/`、`scripts/`）+ 2 个兼容壳（`lj-design/` → `lj-question`，`lj-journal/` → `lj-review`）。
- `_lj/` 与 `_shared/` — 零依赖 Python 3.11+ 规划器、锚点/绑定引擎、结果底账校验器及隐私/URL 策略模块。
- `workflows/` 与 `templates/` — `WF01–WF05` 人类可读指南与标准化交接模板。
- `config/`、`lint/`、`evals/`、`tests/` — 机器可读清单、公开卫生与契约门禁、路由评测集与完整单元测试套件。
- `scripts/` — 多宿主安装器（`install_skills.py`）、Python 3.11 语法底线检查器（`check_python_floor.py`）及离线基准脚本。

<details>
<summary><strong>本地规划器（<code>_lj/lj.py</code>）与离线核验脚本直调命令</strong></summary>

可在仓库根目录直接运行，或在任意项目目录通过绝对路径调用（核心功能零外部依赖）：

```sh
# 只读工作流规划、路由解析、阅读布局与文件 SHA-256 哈希
python -B _lj/lj.py plan WF02 --stop-after reconcile
python -B _lj/lj.py route acquire
python -B _lj/lj.py layout deep-read
python -B _lj/lj.py hash README.md

# 本地 PDF 提取、离线音视频转写、统计数值复核、保密引文审计与离线选刊
python lj-fetch/scripts/pdf_to_md.py --pdf paper.pdf --ocr off
python lj-capture/scripts/fetch_audio.py --offline --audio-file talk.mp4 --model ./model --out-dir transcripts
python lj-read/scripts/verify_numerics.py --input checks.json --fail-on-discrepancy
python lj-cite/scripts/verify_claims.py refs.json --confidential --corpus-dir papers --out citations.json
python lj-review/scripts/venues.py --journal nature
```

- **离线与联网门禁：** 远端检索、OA 获取、网页与媒体抓取必须显式传入 `--online` 并声明 `--privacy published` 或获准的 `--privacy public-candidate`；可选外部处理器另需 `--allow-agent`。`verify_claims.py` 拥有独立 `--online` 开关，且严禁与 `--confidential` 同时启用（触发 `exit 13` 拒绝）。
- **离线选刊与专刊征稿：** `venues.py` 离线读取随包 23 份期刊深度卡（[`lj-review/journals/`](lj-review/journals/)），不上传稿件、不改写卡片；挂载本地目录后可用 `--catalog venues.json --calls` 查询在途专刊与截止日期，详见 [`lj-review/references/venues.md`](lj-review/references/venues.md)。

</details>

<details>
<summary><strong>从 v4.1 迁移与多客户端拓扑自检</strong></summary>

| 原 v4.1 入口 | 现 v5.0 归属 | 路由直达（`_lj/lj.py route`） |
|---|---|---|
| `lj-design` | `lj-question` | `design` |
| `lj-journal` | `lj-review` | `venue` |
| `lj-workflow` | `lj-question` | `plan WF01` – `WF05` |

- 历史路由别名定义于 [`_lj/recipes.json`](_lj/recipes.json)。`lj-fetch` 已回归核心技能，v5 全文获取命令请从 `lj-search/scripts/` 迁至 `lj-fetch/scripts/`；旧版 `lj-fetch/scripts/fetch_web.py` 与 `fetch_audio.py` 在安装 `--optional lj-capture` 后自动转发。详细变更见 [`revision-log.md`](revision-log.md)。
- 切换客户端前请先在独立测试目录演练。`copy` 模式拒绝覆盖手工修改过的受管目录或外部目录；可用 `--adopt-existing` 接管指向本仓库的已有链接，用 `--uninstall --dest DIR --dry-run` 预览清理，并用下述命令核查 Windows/POSIX 多客户端挂载拓扑：

```sh
python scripts/install_skills.py --check-host-topology [--nsfc-root DIR] [--private-root DIR]
```

</details>

---

## 可选依赖与本地验证

- **核心运行环境：** 仅需 **Python 3.11+** 标准库（不强制绑定任何特定客户端、笔记软件、模型密钥或个人目录）。
- **按需扩展工具：** PDF 解析可选 PyMuPDF，扫描件可选 OCR，离线转写可选 `faster-whisper` 与本地模型目录，完整 YAML/期刊校验可选 PyYAML，视觉交付（`lj-figure` / `lj-web` / `lj-slides`）按对应载体安装绘图、浏览器或幻灯片依赖。清单见 [`evals/external-dependencies.json`](evals/external-dependencies.json)。
- **完整测试与门禁：** 安装 [`requirements-test.txt`](requirements-test.txt)（Python 3.12）后运行 [`lint/README.md`](lint/README.md) 规定的三道门禁：

```sh
python -B lint/run_checks.py
python -B -m unittest discover -s tests
python -B scripts/check_python_floor.py   # 在 Python 3.11 下运行
```

---

## 边界声明、治理规范、引用与双许可

> **开源免责说明（AS-IS）：** 本仓库基于 MIT + CC BY 4.0 按现状（AS-IS）开源分享，定位为方法论与可复现科研工作流参考，不提供一对一环境配置或排错支持。公开核验脚本只校验字节、锚点、计数与数据结构，永远不替代研究者的科研判断，也不会自动批准结论发布。

- **双许可协议：**
  - **MIT 协议**（[`LICENSES/MIT.txt`](LICENSES/MIT.txt)）：Python / Shell / JavaScript 脚本、测试套件与 JSON/YAML 架构定义。
  - **CC BY 4.0 协议**（[`LICENSES/CC-BY-4.0.txt`](LICENSES/CC-BY-4.0.txt)）：所有 `SKILL.md` 提示词、参考卡片、工作流指南、模板与方法文档。
  - 第三方素材与致谢说明保留在 [`THIRD_PARTY.md`](THIRD_PARTY.md)。
- **引用方式：** 标准引用元数据见 [`CITATION.cff`](CITATION.cff)（`v5.0.0`）：

```bibtex
@software{li_2027_lj_skills_v5,
  author  = {Li, Juan},
  title   = {{lj-skills}: Epistemically Grounded Agent Skills and Workflows for Scientific Research and Interactive Teaching},
  version = {5.0.0},
  year    = {2027},
  url     = {https://github.com/sahmoli/lj-skills}
}
```

- **维护者：** 西交利物浦大学健康与环境科学系李娟（Juan Li）课题组 · [juanli.me](https://juanli.me/zh/) · [ORCID 0000-0003-1147-2188](https://orcid.org/0000-0003-1147-2188)。

---

## 李娟课题组开放科研基础设施矩阵

| 开源仓库 | 在线站点 | 核心内容 |
|---|---|---|
| **[`sahmoli/lj-skills`](https://github.com/sahmoli/lj-skills)** *（本仓）* | [juanli.me/zh/resources/skills/](https://juanli.me/zh/resources/skills/) | 16 项可核验科研与教学 AI 智能体技能 + 5 条人类门禁工作流（`v5.0.0`） |
| **[`sahmoli/ecology-conservation-resources`](https://github.com/sahmoli/ecology-conservation-resources)** | [juanli.me/zh/resources/](https://juanli.me/zh/resources/) | 生态与保护生物学官方源开放数据集（基金、核心期刊与征稿、`ecoterm v1.0` 双语术语库、报告规范、`.ics` 日历） |
| **[`sahmoli/seeing-ecology`](https://github.com/sahmoli/seeing-ecology)** | [juanli.me/seeing-ecology/](https://juanli.me/seeing-ecology/) | 看见生态：面向生态学与保护生物学经典概念的中英双语极简视觉与交互图解 |
| **[`sahmoli/ai4science-skill`](https://github.com/sahmoli/ai4science-skill)** | [juanli.me/ai4science/zh/](https://juanli.me/ai4science/zh/) | 双语科学智能动态索引与只读 Agent 技能，逐条回溯原始来源，无需 API key |
| **[`sahmoli/ai4education-skill`](https://github.com/sahmoli/ai4education-skill)** | [juanli.me/ai4education/](https://juanli.me/ai4education/) | AI 与教育（大学、中小学与家庭）双语公开阅读札记与智能体接口 |
