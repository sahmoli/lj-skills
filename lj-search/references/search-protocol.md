# Multi-Search Discovery, Query Ledger & Fast Bibliometrics Protocol (`lj-search` v4.0)

## 1. Mode Triage (EP27 Core Landscape vs. Side Crosscut)
- **`landscape` mode:** Use when opening a core research topic or unfamiliar discipline. Runs blind 4-lineage `multi_frame.py` → bounded `12–18` query batch execution in `discover_sources.py --landscape-stats` → `analyze_landscape.py --md-out --html-out`.
- **`crosscut` mode:** Use for minor side-details or quick verification (preventing over-research and hoarding). Skip multi-model framing; check authoritative handbook/review or 1–2 targeted queries and stop cleanly.
- **`systematic` mode:** Reproducible PRISMA-S audit trail with exact credential-free query strings, `total_available`, `fetched_count`, `unique_clusters_contributed`, and explicit separation of `zero_hits`, `truncated`, `rate_limited`, and `error`.

## 2. Turn-0 Local Seeds (`scripts/run_local_seeds.py`) & Blind Parallel 4-Lineage Multi-Search (`scripts/multi_frame.py`)
- Follow the [Deep Research protocol](deep-research.md) for provider launch, recovery, and report import. Run `scripts/run_local_seeds.py` asynchronously alongside discovery (`$LJ_OPENCODE_MODEL` for compact Chinese/cross-cultural seeds and headless `grok -p -m grok-4.7 --reasoning-effort low --tools web_search` with explicit `Bash/Edit/Write/Read/Grep/WebFetch/MCPTool` deny rules for live frontier signals; `--skip-grok` for classical/historical topics).
- **Blind 4-Lineage Framing (`wide-recall`):** Each lineage receives the exact same neutral prompt with **zero visibility** into other models' outputs via Job-Object & temp-file isolated `_shared/cli_runner.py`:
  1. **Primary** (`$LJ_AGENT_BIN -p -m $LJ_MODEL_FAST`, or `--primary-frame` from active session)
  2. **Codex** (`codex exec -m $LJ_CODEX_MODEL -c model_reasoning_effort="medium" --ignore-user-config --ephemeral --sandbox read-only`)
  3. **Grok** (headless `grok -p -m grok-4.7 --reasoning-effort low`, falling back to `grokbot ask configured Grok CLI` or skipping gracefully if unavailable)
  4. **DeepSeek V4.1-Flash** (`opencode` `$LJ_OPENCODE_MODEL`, isolated read-only config, hard 55s timeout)
- **EP27 Query Hygiene:** Strip meta-suffixes (`研究`, `分析`, `综述`, `study of`, `research on`), block ungrounded bare nouns (`瓷器` → `元朝 瓷器`), pair macro umbrella terms with concrete named micro-entities, and route regional languages to strong hosts (`fr` → `hal,openalex`; `zh` → `openalex,crossref,aminer`; `book` → `doab,openalex`; `dataset` → `datacite`).

## 3. Chinese Scholarly Metadata & Honest CNKI Boundary
- **Programmatic legal stack:** `openalex` (`language:zh`) + `crossref` (indexes Chinese core journal DOIs such as 生态学报, 生物多样性, 地理学报, 中国科学) + optional `aminer` (Tsinghua AMiner REST API when `$AMINER_API_KEY` is configured).
- **CNKI / Wanfang / 古籍 boundary:** Never bypass CNKI CAPTCHAs or anti-bot gates. Instead, `multi_frame.py` + `analyze_landscape.py` automatically compile ready-to-paste **CNKI 高级检索式 (`SU='...'`)** and monograph/primary leads inside the dashboard drawer, and explicitly mark OpenAlex/Crossref Chinese indexing gaps so unindexed CNKI literature is never mistaken for a research gap. Users who wish to query CNKI titles interactively may optionally mount a browser-backed `cnki-mcp` server.

## 4. Stratified Family-Capped RRF & Fast Bibliometric Cockpit (`scripts/analyze_landscape.py`)
- **Stratified RRF:** Caps repeated hits within the same `(lang, query_family)` to `max` rank contribution so 5 near-synonym English queries cannot drown out 1 Rank-1 French or Chinese record; rewards genuine cross-bucket, multi-framer, and citation-graph convergence while flagging `is_blindspot_gem`.
- **Fast Bibliometrics (Backfill-Cautioned):**
  - Combines OpenAlex `group_by` complete-year counts with local pool co-word statistics.
  - Marks sharp year spikes as `⚡ 候选拐点` (never automated causal claims; always check database backfill/language-mix artifacts before attributing to policy/historical turns).
  - Extracts `litsearchr`-style **emergent unqueried sub-themes** as suggestion-only chips (never runaway auto-recursion).
  - Adapts Strict-Out citation thresholds to estimated field density (`高密度 ≥20` / `中等 ≥8` / `稀疏 ≥0`), emitting a single-file one-screen horizontal editorial cockpit (`#FBF9F6` W3 bone paper, `Newsreader` + `Noto Sans SC` + `IBM Plex Mono`, zero `#FFFFFF` cards, interactive checkboxes + 1-click `manifest.json` export).

## 5. Epistemic Guardrails: Counterexample Quota, Stopping Rule & Boolean `NOT` Audit

### 5.1 Counterexample & Null-Result Minimum Quota (`反向/零结果最低配额护栏`)
- **Why:** Publication funnels (`Franco et al. 2014`) filter out null findings before indexing, and adaptive multi-turn LLM search agents amplify early confirmation bias into one-sided evidence pools (`Xiao et al. 2026`).
- **Mandatory Quota:**
  1. **Query-plan level:** Reserve at least **`2` dedicated disconfirming / null / failure-boundary queries** in `query-plan.json` (pairing the focal mechanism with `null OR "no effect" OR replication OR failure OR boundary OR critique OR alternative`—never only confirmatory synonyms).
  2. **Shortlist level (`manifest.json`):** Verify that at least **`>= 15%`** (or `>= 2` items for small manifests `< 15`) represent counter-evidence, null results, failure boundaries, or orthogonal non-English/grey sources (`Amano et al. 2016`), and inject **`~10%` atypical/cross-domain tail leads** (`Uzzi et al. 2013`) to prevent citation-network lock-in (`Chu & Evans 2021`).
  3. **Honest Zero-Hit Logging:** When a disconfirming query returns 0 hits, record it explicitly in the query ledger (`zero_hits`, database scope, language coverage) rather than silently dropping it or claiming "no counter-evidence exists."

### 5.2 Marginal Information-Scent Stopping Rule (`边际信息气味停止判据`)
- **Why:** Without an explicit stopping criterion, researchers oscillate between premature closure (stopping on Page 1 of a ranked feed) and **hoarding paralysis** (endlessly downloading PDFs without reading, i.e., Collector's Fallacy). Grounded in Information Foraging's Marginal Value Theorem (`Pirolli & Card 1999`) and hypergeometric stopping (`Callaghan & Müller-Hansen 2020`):
- **Three Operational Stopping Triggers (Stop Expanding Patch When Met):**
  1. **Exploratory / `landscape` & `seed-first`:** Stop adding new query rounds or snowball hops when **marginal novel-cluster yield** ($\Delta U / \Delta Q$) drops below **`5%`** across 2 consecutive query batches (or `< 1` genuinely new mechanism/cluster in the last `50` screened titles), OR when bidirectional citation chasing (`coref` / `cociting`) yields **`>= 85%` duplicate `work_cluster_id`s**.
  2. **`crosscut` mode:** Hard cap at `1–2` authoritative handbook/review or primary-source queries and **`<= 1` minute** wall-clock; leave the patch immediately once the single side-detail is verified.
  3. **`systematic` / Meta-Analysis mode:** Never stop on arbitrary record counts (`"top 200"`). Use pre-registered frozen Boolean frames + statistical stopping criteria (e.g., hypergeometric recall bound `>= 95%` at $\alpha = 0.05$, or stratified probability audit of excluded pools with explicit `Unresolved` sensitivity bounds).

### 5.3 No Silent Boolean `NOT` Exclusion & Set-Difference Audit (`禁止布尔 NOT 静默误杀审计规则`)
- **Why:** Audit of 137 systematic reviews (`Salvador-Oliván et al. 2019`) found `92.7%` contained search errors and `78.1%` damaged recall; Boolean `NOT` (e.g., `NOT urban`, `NOT review`, `NOT clinical`) is a notorious silent killer because any valid primary paper that merely mentions the excluded term in its Introduction, Discussion, or Limitations is irreversibly dropped before screening.
- **Hard Rule:**
  1. **Default Ban in Primary Discovery:** Do **not** use `NOT` / `-term` in `multi_frame.py` or `discover_sources.py` primary queries to filter out neighboring domains or study types. Prefer positive inclusion blocks (`(A1 OR A2) AND (B1 OR B2)`) plus post-retrieval screening (`semantic_screen.py` or human TiAb).
  2. **Mandatory Set-Difference Audit (`去 NOT 差集审计`) when `NOT` is unavoidable** (e.g., extreme API/database hit overflow or disambiguating homonyms):
     - Run the explicit difference query: `Q_dropped = Q_base AND (excluded_terms)`.
     - Record `|Q_dropped|` in the query ledger and inspect a **random sample (`n >= 20`, or 100% census if `|Q_dropped| < 20`)** of titles/abstracts.
     - If **any true positive (`>= 1`)** appears in `Q_dropped`, **revoke the `NOT` clause** (or narrow it to title-only/controlled-vocabulary fields and re-audit) before freezing the search frame.
  3. **Neural/Vector Negation Parity Warning:** Never assume vector/semantic search solves negation—neural retrievers systematically fail on negated queries (`Weller et al. 2024`, NevIR). Keep negation/exclusion logic strictly in structured post-retrieval screening, never inside embedding queries or un-audited Boolean `NOT` clauses.

## Execution fast paths

- Discovery caches validated public metadata by default. `--cache-dir default` uses the user cache's `lj-search` namespace, while `--no-cache` bypasses it. Private runs bypass it too. Allowlisted registry credentials do not enter the cache key or files.
- SQLite FTS5 ranks local Markdown candidates, then exact anchored scoring produces snippets. Warm page lookups use the last synchronized snapshot. All-media recall and holdings lookups refresh changed files incrementally. Missing FTS5 or empty nominations fall back to scanning.
- OpenAlex lexical and graph requests project fields with `select`. Lexical results use up to 200 records per page, with `cursor=*` for systematic mode, `--paginate`, or limits above 200. `--max-results` bounds each paginated query (default 2,000). `--semantic` adds a separate positive-concept track, paced at one request per second and capped at 50 results. Never use it for negation or exclusions (see section 5.3). See [OpenAlex semantic search](https://help.openalex.org/api/semantic-search/).
- Semantic Scholar uses `/paper/search/bulk` with continuation tokens for systematic, large, or unauthenticated searches, and falls back to bulk on a relevance-endpoint 429. An unauthenticated 429 opens a per-run breaker. Acquisition uses `/paper/batch` for missing IDs. Europe PMC supports up to 1,000 records per page and `cursorMark` for systematic runs. See [Semantic Scholar Graph API](https://api.semanticscholar.org/api-docs/graphs).
- Direct JSON REST framing uses `DEEPSEEK_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`, or `XAI_API_KEY` for the corresponding lineage and retains CLI fallbacks. Screening prefers keyed DeepSeek then Gemini. It sends a fixed rubric/topic system prompt and separate item payloads. Exploratory REST defaults to batches of 10 and at most 225 items. Systematic mode sends one record per request and defaults to unlimited items (`--max-items 0`). Set `--checkpoint scores.jsonl` to resume the same topic and scope, and `--workers` to override the portable default. A 401/402 stops new requests and preserves completed checkpoint rows.
