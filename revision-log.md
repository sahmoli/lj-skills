# Changelog

## v5.0.0 - 16 orthogonal public skills, 0+5+1 decision registry & host topology checks (2027-01-01)

- Release 16 orthogonal public skills (12 core research skills + 4 optional visual/capture extensions: `lj-figure`, `lj-web`, `lj-slides`, `lj-capture`) with 5 stage-gated workflows (`WF01`–`WF05`).
- Add machine-checked `config/decision-owners.json` aligned with `config/skill-inventory.json`, `_lj/recipes.json`, and the canonical `0 + 5 + 1` cluster map, documenting `v6.0` sunset metadata for `lj-design/scripts` and `lj-journal/scripts` forwarding shims.
- Upgrade `scripts/install_skills.py --check-host-topology` to cover all five client skill roots, `workflows` and `templates` junctions, `--nsfc-root` auto-resolution, dynamic private overlay discovery, and broken-junction safety.
- Harden public hygiene checks (`tests/test_public_hygiene_and_topology.py`), generalize `lj-panel` identity-receipt gating, enforce an explicit-only trigger guardrail in `lj-panel/SKILL.md`, clarify `lj-grant` companion handoff, and tighten `lj-question`/`lj-synthesis`/`lj-fetch` discovery boundaries.
- Fix CRLF handling in `scripts/measure_context.py --profile host` and report signed `delta_percent` alongside `reduction_percent`.

## Unreleased - ordinary-chat trigger boundaries and 0+5+1 mental map (2026-12-26)

- Group the quick-reference index in `README.md` into a `0 + 5 + 1` mental map (`0` ordinary conversation by default, five research/visual clusters, and explicit `Grant`) while keeping all 18 atomic skill entry points intact for direct one-hop routing.
- Add explicit negative trigger boundaries to `lj-question`, `lj-concept`, `lj-read`, and `lj-write` so open brainstorming, routine explanations, and plain copy-editing stay in ordinary conversation without unnecessary skill or reference loads.
- Replace fixed word and paragraph count quotas in `lj-write/references/prose-engine.md` and `lj-read/references/paper-engine.md` with venue- and question-proportional guidance for frontier reasoning models.

## Unreleased - visual-repair regression harness (2026-12-24)

- Add local `visual-repair` manifests with explicit target defects, preservation lists, evidence references, repair scope and acceptance criteria.
- Add executable figure and web sample checks with a documented same-construct-box allowlist, a source-level map whitespace heuristic and clean skips when external fixtures or Playwright are unavailable.

## Unreleased - lj-studio visual contract layer (2026-12-24)

- Add the thin `lj-studio` carrier x intent router, versioned manifest schema, local-only privacy and asset-rights gate, and `doctor`/`route`/`check` commands.
- Pilot adapters document how `lj-web` and `lj-figure` retain renderer and scientific acceptance ownership. Three structural golden manifests cover a warm-paper visual note, print-profile poster and journal-white figure.

## Unreleased · Research core (development line, 2026-12-14)

This is an upgrade path from the working v4.1 tree. Published releases and their citation metadata remain unchanged.

### Entry points and profiles

- Twelve research skills form the core. The full profile adds `lj-figure`, `lj-web`, `lj-slides`, `lj-explainer`, `lj-capture` and `lj-studio`. Explicitly include `--optional lj-figure` when upgrading a core installation that needs figures.
- `lj-question` owns design and workflow planning, `lj-search` owns stdlib-only scholarly discovery, core `lj-fetch` owns scholarly acquisition and text batch intake, optional `lj-capture` owns public web capture and local transcription, and `lj-review` owns journal targeting. Keep `lj-concept` and `lj-panel` separate for their distinct decisions. See [aliases and migration](README.md#migration-from-v41).
- Legacy design, journal and web/audio CLI shims forward to their active owners. Web and audio shims require optional `lj-capture`. Host-specific slash names require host mapping. The five workflow pages and the earlier shared handoff and note links remain available. A fresh `--only lj-search` installs discovery with its shared resources. Existing managed installations retain targeted refresh.
- Checking out this branch leaves projects, private skills and client installations untouched. Preview changes against a separate destination. Retain the previous working checkout for rollback. If managed files have been edited, use a clean destination and review local changes separately.
- Add `lj-grant` v0.3 for call-aware proposals. The standalone Python 3.11+ CLI checks brief length, budget arithmetic, draft and evidence hygiene, attachment presence, declared cross-file numbers, and SHA-256 submission locks. Add consent-aware drafting, on-demand concept and empirical design checks, two-pass cold review and resubmission triage, portable evidence ledger formats, and adversarial grant scenarios.

### Evidence and boundaries

- Add `lj-fetch` public text batches for isolated, resumable intake, item-level rights and role receipts, sensitive coordinate screening, official caption times, and a single local corpus snapshot with retrieval checks.

- Add portable zero-credential Bilibili (`bilibili.com`/`b23.tv`) 2-tier subtitle & public-audio fallback (`lj-capture/scripts/fetch_audio.py`: DNS-pinned SSRF-safe `b23.tv` expansion, optional `bilibili-cli` / `LJ_BILI_BIN` in credential-isolated default mode with explicit `--allow-bili-auth` opt-in, and optional `yt-dlp` / `LJ_YTDLP_BIN` subtitle or local-ASR audio fallback) and WeChat public article (`mp.weixin.qq.com`) `#js_content` Markdown & metadata extraction (`lj-capture/scripts/fetch_web.py`: DNS-pinned 8 MB envelope strictly scoped to `mp.weixin.qq.com`, 2 MB cap for all other domains, and structural verification-wall refusal).
- Add pure-stdlib multi-format tabular & DOCX supplement parsing (`_shared/tabular_parse.py`), opt-in validated PMC S3 non-PDF data supplement retrieval (`oa_assets.py` + `fetch_oa.py --fetch-data-si`), high-throughput `--oa-fast` public-cloud mode and opt-in identity-checked OpenAlex Grobid TEI XML fast-track (`--prefer-xml`, explicitly tagged `grobid_tei_heuristic`), unified `--paper-dir` SHA-256 manifest indexing (`preflight_work.py`), strict cell-level provenance & normalization verification (`lj-read/scripts/verify_dataset.py` + `reading_surfaces.py row --verify`), and conflict-aware deterministic dataset merging (`lj-synthesis/scripts/merge_curated.py` + `lj-read/references/curation-protocol.md`).
- Retain physical PDF corroboration for notes citing papers or books in the same vault and replay the exact PDF or Markdown source before synthesis. Preserve flags and non-approval states when carrying evidence into a matrix. Cover these handoffs with offline round-trip counterexamples.
- Recover the portable panoramic drawing kit, standalone HTML packer, bilingual prose reference and slide motion guidance. Local courseware assets and fonts remain mountable through `LJ_STUDIO_BRAND_DIR`.
- Collect the reading, analysis and handoff changes under [the local protocol](_lj/README.md). Keep literal anchors, version digests and recomputed byte ranges. Human interpretation and permission are separate decisions. Recheck PDF pages, preserve counterevidence during ranking and distinguish reports from underlying studies.
- Retain `lj-design-spec/v3`. Prefer `lj-results-ledger/v4` for new records. V3 digests retain legacy semantics. Check unit/visit identities, analysis membership, signed comparisons, directional tails and label-to-result bindings. A rerun report compares supplied outputs without executing the recorded command.
- The `lj-verify-numerics/v6` report separates `review_*` flags from arithmetic discrepancies. Review possible SD/SE confusion and sample dependencies before changing a value. Converted spreads have conditional names (`sd_if_se` and `se_if_sd`). Only explicitly declared percentages permit rounding in a count partition.
- [Recipes](_lj/recipes.json) and the stateless planner replace a workflow prompt. A trusted host supplies verified receipts, approval references and isolation. It may map the reading and synthesis roles onto existing project folders and views.
- Public network and external processor adapters require explicit scope. Registry lookups default offline. Referee material requires prior permission and isolation. Local audio/video works without a discovery step when local ASR assets exist. Panel transport belongs to the host.
- Existing managed text updates require a read-time digest and respect protected author sections. A changed artifact normally needs a new destination. Use a review diff when editors cannot participate in the write protocol.

### Maintenance and evaluation

- Replace generic phase reports, keyword policing, vendor-bound panel scripts and redundant validator aliases with [behavioral evaluation](evals/README.md). Retired question worksheets, standalone design-output, dossier, weave, outline, citation-report and blind-spot format checks have no automatic replacement. Keep useful methods in the relevant skill, use references for exceptions, and test concrete failure modes.
- Inspect actual exported figures, browser text and SVG geometry, low contrast on supported backgrounds, offline interaction and backward navigation. Presentation preferences and teaching heuristics no longer decide whether pixels collide. Unrendered states remain unverified.
- Test upgrades with the previous installer before deployment. Legacy script forwarding covers CLI invocation only. Personal brand resources and host-specific operations stay outside this repository.

---

## v4.0.0 (2026-12-03) — Orthogonal Consolidation (`15` Atomic Skills + `5` Workflows), Night/Day Gates, Anti-Laundering Claims & Public Portability

- **Orthogonal Skill Consolidation (`22 → 15` non-overlapping skills + `lj-workflow`):**
  - Merged `lj-pptx` into **`lj-slides`** (dual-engine: Engine A interactive `1280×720` HTML teaching scenes + Engine B native editable `.pptx` decks, enriched with panoramic pedagogy and `filmstrip_audit.py`).
  - Merged `lj-transcribe` into **`lj-fetch`** (unified legal all-media corpus writer: 9-source OA PDFs/monographs + 100% local `faster-whisper` audio/video transcripts).
  - Merged `lj-reframe` into **`lj-question`** (Phase 0 Multi-Lens Reframing + Phase 1 Night Mode Explore + Phase 2 Day Mode Select/Explain/Constraints).
  - Merged `lj-foundations` into **`lj-concept`** (Mode A single-concept dissection + Mode B typed field-foundations derivation DAG).
  - Folded optional orthogonal multi-model audit protocol into **`lj-review`** (`references/multi-model-panel.md`) and moved personal workspace synchronization (`lj-sync`) out of the public suite.
  - Enriched **`lj-web`** with full portable visual-note, `表图合一` portal, motion, and warm-paper token references.
- **Epistemic & Verification Upgrades:**
  - `lj-question v4.0`: Night/Day two-phase protocol, Honest Descriptive Exit, Construct-Proxy Gap / Proxy-Circularity hard screen, and Yarkoni generalizability gate (`validate_select.py`).
  - `lj-search v5.1` & `WF02`: Stage 0 Unaided Human Seed, 4-Quadrant First-Principles Balance, Relevance × Epistemic-Weight dual screening, `>=2` disconfirming/null-result query audit, cross-clique stopping rule, and Boolean `NOT` set-difference audit.
  - `lj-fetch v5.0`: Parallel OA probes, resumable corpus caching, streaming PDF identity/role verification, and atomic staged page-anchored Markdown conversion (`file_cas.py`, `transport.py`, `pdf_facts.py`).
  - `lj-read v4.2`: 0-token completeness preflight (`preflight_work.py`), verbatim/denominator-locked `rcs.jsonl`, and clean-room `promote_to_wiki.py`.
  - `lj-synthesis v4.0`: First-Principles Spine upstairs × forensic audit ledger downstairs, `claims/*.md` anti-laundering validator (`validate_claims.py`), and `52:48` confrontation workbench.
  - `WF05`: Author `My Take` (`Author Lock`) first, 90% citation kill rule for foreground outputs, and orthogonal prose / interactive-web / unfamiliar-transfer division.
- **Full Public Portability & Hygiene Gate:**
  - Parameterized all model IDs, CLI runners, and corpus/vault directories via environment variables (`$LJ_CORPUS_DIR`, `$LJ_VAULT_ROOT`, `$LJ_MODEL_FAST`, `$LJ_MODEL_REASONING`).
  - Replaced personal lock labels with universal `Author Lock` / `author-confirmed` (with silent backward compatibility for existing user locks).
  - Added automated `public_hygiene_gate` in `lint/run_checks.py` to block local drive paths, private model codenames, and personal lock strings.

---

## v3.0.0 (2026-11-25) — Modular Lego Re-Architecture & 5 Workflows

- Re-architected `v2.1` monolithic skills into single-responsibility Lego skills connected by deterministic disk artifacts (`manifest.json`, `_provenance.jsonl`, `rcs.jsonl`, `design-spec.json`, `results-ledger.json`, `cite-report.json`, `verified.bib`) and 5 stage-gated playbooks (`WF01–WF05`).
- Added dual-axis PDF verification (`verify_pdf.py`), safe local download harvesting (`ingest_local.py`), dual-registry citation support verification (`lj-cite`), and cross-client installer (`scripts/install_skills.py`) supporting Antigravity, Codex, Claude Code, and OpenCode.

---

## v2.1.0 (2026-10-15) — Initial Public Open-Source Release

- Released 12 core research skills and 3 workflows under dual MIT (code) + CC BY 4.0 (prompts & references) licenses with offline lint and unit-test harness.
