# Dual Modes, Pre-Build Gates & Detached Release Approval

`lj-explainer` exposes **exactly two modes** in `manifest.mode`: `study` (default) and `film`. Truth and anti-slop vetoes apply in **both** modes; `study` skips cinema overhead, never scientific honesty.

## 1. Mode Matrix

| Dimension | `study` (Default — Personal Learning) | `film` (Opt-In — Public Graphical Abstract) |
|---|---|---|
| Human stop gates | **0** (iterate immediately; common vetoes still enforced) | **2** (Gate A: D0–D6 + pilot side-by-side choice; Gate B: detached approval file bound to exact HTML bytes) |
| Source evidence | Full text preferred; partial source shows `[STUDY SKETCH — SOURCE NOT FULLY VERIFIED]` banner; any `unverified` number also triggers an on-stage badge | **Hard fail** if `source_text` file is missing/unreadable or any `source_figures[]` file is missing on disk |
| `G-NUM` ledger | Every reported quantity registered or explicitly flagged `unverified` (visible to viewer) | **100% grounded**: zero `unverified`; every `sourced` number's value & `exact_quote` verified in `source_text`; `derived_from_source` requires `derivation` formula/inputs |
| Design record | Minimal manifest (`core_finding`, `representation`, `entities[]`, `claims[]`, `beats[]`) | Full **D0–D7**: `≥ 3` precedents, 8-item rubric (`≥ 12/16`, zero `0`s), `pilot_approved === true`, every beat mapped to `source_figure` |
| QA enforcement | `verify_static.py --mode study` (downgrading a `film` manifest via `--mode study` is rejected) | Artifact-level `verify_static.py --mode film` **plus** passing `verify_render.py` report matching exact `artifact_sha256` |
| MP4 Export (`export_media.py`) | **Blocked (`exit 2`)** unless `--watermark-draft` runs study QA and burns an external encoder/compositor watermark onto every frame | Unlocked **only** with a detached `--approval-file` matching exact `artifact_sha256`, literal `approved === true`, `scope`, optional `audio_sha256`, and passing static + render reports |

## 2. `film` Pre-Build Gates (D0–D7)

Record before writing scene code:

- **D0 · Context & prior assets**: check brand/series overlay tokens, prior feedback logs, and `third_party_assets[]` rights.
- **D1 · Full source & figures on disk**: verify readable full text (`source.source_text`) and extracted figures (`source.source_figures[]`).
- **D2 · One-sentence spine**: core finding (`≤ 35` words), 3–6 link causal chain, naive reader intuition, and input vs. output distinction.
- **D3 · Master representation & morph chain**: 1–2 persistent `data-entity` anchors plus `learning_purpose` and `visual_mechanism` per beat.
- **D4 · Step-to-source-figure map**: map every beat to its originating figure/table (`redraw` / `high-res crop` / `process`).
- **D5 · Precedents**: cite `≥ 3` top visual precedents for comparable data/stories.
- **D6 · Keyframe rubric & representative pilot**: build cover (live-drawn from the film's real core finding beat, never a generic chart) + 1–2 hardest hero beats. Score `0/1/2` on 8 criteria (finding, process, fidelity, strip-text, consistency, clarity, motion, precedent bar): **zero `0`s and total ≥ 12/16**.
- **D7 · Human Selection & Detached Release Approval**:
  - **Gate A (Pilot)**: show 2–3 conceptually distinct visual options in one self-contained side-by-side HTML prototype; record approval in `design.pilot_approved = true`.
  - **Gate B (Detached Approval Record)**: after `build_explainer.py` outputs `artifact_sha256` and both `verify_static.py` and `verify_render.py` pass on that exact HTML, the human-controlled release workflow writes a **separate** `approval.json` (kept outside authoring write authority and never embedded in public HTML):

```json
{
  "approved": true,
  "artifact_sha256": "<exact SHA-256 of final built HTML bytes>",
  "scope": "export_mp4",
  "approver": "Human Reviewer Name",
  "approver_quote": "Approved for MP4 export after reviewing rendered beats.",
  "channel": "direct-review",
  "timestamp": "2026-12-21T12:00:00+08:00",
  "fps": 30,
  "audio_sha256": null
}
```

Any 1-byte edit to the HTML, shell, overlay, or audio invalidates `artifact_sha256` / `audio_sha256` and re-locks `export_media.py`.

## 3. Public Manifest Hygiene

`build_explainer.py` embeds only an **allowlisted public manifest** inside the HTML (`id`, `title`, `mode`, `lang`, public citation fields, `representation`, `entities`, `params`, `numbers`, `claims`, `beats`, `third_party_assets`)—stripping local filesystem paths (`source_text`, `source_figures`), internal design notes, and approval metadata so public artifacts never leak private paths or workflow channels.

## 4. Roadmap Note (`v1.1` Optional Blind VLM Critic)

Run optional VLM checks only *after* deterministic static + Playwright gates pass:
- **Strip-Text** (captions hidden) + **6×6 Anchor-Grid** (`A1..F6` diagnostic overlay for semantic misplacement).
- **TeachQuiz with No-Video Baseline**: compute `score(with_video) - score(no_video_baseline)` so prior training knowledge never masks weak visual explanation.
- Advisory-plus-block for humans; never silent auto-repair.
