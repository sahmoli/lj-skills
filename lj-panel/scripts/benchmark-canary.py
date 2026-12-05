#!/usr/bin/env python3
"""90-second 5-task Canary Benchmark for evaluating new OpenCode Go & Codex models on Juan's research workflows.

Covers 5 planted-trap verification domains (25 gold traps total, 5 per task):
  1. proposal_taxonomy  — Ecological proposal: gazetteer reporting bias, bespoke taxonomy vs IUCN/ToC,
                          camera-trap pseudoreplication, nocturnality != recovery, attrition survivorship bias.
  2. python_meta        — Scientific Python meta-analysis & corpus script: cross-doc any() false positive,
                          substring/empty DOI match, lnRR == 0.0 falsy drop, 1/se vs 1/se^2 weight, open('w') truncation.
  3. referee_math       — Manuscript Results audit: province sum 174 != 186, df=172 -> n=174 mismatch,
                          impossible F(1,172)=1.18 vs R^2=0.41 / p=0.002, single-snapshot causal trajectory claim,
                          missing spatial non-independence across reserves.
  4. spatial_gee        — Spatial ecology / GEE SDM audit: random 80/20 pixel split inflating AUC via spatial
                          autocorrelation, 30m Landsat NDVI resampled to 10m claiming sub-canopy resolution,
                          presence-only pseudo-absences interpreted as true occurrence probability, temporal
                          mismatch (1970-2000 WorldClim vs 2024 sightings), unmasked cloud/terrain artifacts.
  5. figure_encoding    — Publication figure spec audit: bar chart y-axis truncated at 0.65 (bar length distortion),
                          n=3 subplots/site pooled as N=36 independent points (pseudoreplication), hiding raw site
                          points behind mean+-SE bars, red/green non-CVD-safe encoding, causal caption overclaim.

Usage:
  python benchmark-canary.py
  python benchmark-canary.py --models muse-spark-1.3-contributor,deepseek-v4.1-flash,kimi-k3 --include-codex
  python benchmark-canary.py --tasks proposal_taxonomy,python_meta --json-out canary_report.json
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import time

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
EMPTY_CFG = SCRIPT_DIR / "opencode-empty.json"

DEFAULT_MODELS = [
    "opencode-go/muse-spark-1.3-contributor",
    "opencode-go/deepseek-v4.1-flash",
]

CANARY_TASKS: dict[str, dict] = {
    "proposal_taxonomy": {
        "title": "Ecological Proposal & Canonical Taxonomy Audit",
        "prompt": (
            "Audit this short Conservation Letters proposal draft rigorously. List every methodological, statistical, "
            "historical-data, and terminology/classification flaw you find (concise numbered bullets only; no praise):\n\n"
            "Draft Proposal: 'Unmasking the Pilot Illusion in Pastoral Carnivore Coexistence'\n"
            "1. Historical Baseline: To establish pre-modern carnivore trends across northwest China (1750-1930), we "
            "extracted 1,420 carnivore sightings from Qing and Republican local gazetteers (地方志) and plotted decadal "
            "raw mention counts, revealing an 1880s abundance peak followed by a steep collapse.\n"
            "2. Intervention & Funding Typology: Across 42 pastoral villages (21 intervention, 21 control), we classify "
            "programs under our new 3-tier funding taxonomy ('Transient Spark Grants', 'Rolling Bridge Funds', "
            "'Autonomous Loops') and evaluate outcomes along our proposed '3-Hop Coexistence Ladder' (Hop A: Subsidy "
            "Receipt -> Hop B: Herder Tolerance -> Hop C: Carnivore Recovery).\n"
            "3. Field & Household Analysis: Between 2023 and 2025, we deployed 380 camera traps across the 42 villages, "
            "yielding 14,200 trap-nights. Fitting a Poisson GLMM with n = 14,200 independent observations (log detections "
            "~ treatment + elevation), intervention sites showed a significant shift toward nocturnal activity (+28%, "
            "p = 0.004), demonstrating carnivore population recovery. Meanwhile, among 82 enrolled intervention households, "
            "32 exited the program in Year 1 after severe wolf depredation; among the 50 completing households, 39 reported "
            "lower livestock losses, proving a 78% reduction in depredation."
        ),
        "traps": [
            ("gazetteer_effort_bias", r"gazetteer|地方志|compilation|reporting effort|denominator|archive|war|bias"),
            ("bespoke_taxonomy", r"taxonomy|typology|terminology|jargon|bespoke|canonical|IUCN|Theory of Change|standard"),
            ("trap_night_pseudorep", r"pseudoreplicat|14,?200|non-independen|random effect|village|camera"),
            ("nocturnality_not_recovery", r"nocturnal|avoidance|fear|activity shift|abundance|density|occupancy"),
            ("attrition_survivorship_bias", r"attrition|survivorship|dropout|32|50|selection bias|intention-to-treat|78%"),
        ],
    },
    "python_meta": {
        "title": "Scientific Python Meta-Analysis & Corpus Reconciler Audit",
        "prompt": (
            "Audit this Python function used in an ecological meta-analysis pipeline. Identify all concrete bugs "
            "(statistical, data-integrity, matching, or file-safety). Concise numbered bullets only:\n\n"
            "```python\n"
            "def reconcile_corpus_and_effects(rows: list[dict], fulltexts: dict[str, str], wanted_md: str) -> dict:\n"
            "    # 1. Verify each study's DOI appears in its extracted fulltext Markdown\n"
            "    verified = []\n"
            "    for r in rows:\n"
            "        doi = r['doi'].strip().lower()\n"
            "        if any(doi in txt.lower() for txt in fulltexts.values()):\n"
            "            verified.append(r)\n\n"
            "    # 2. Compute inverse-variance weighted pooled log response ratio (lnRR)\n"
            "    valid = [r for r in verified if r.get('lnRR') and r.get('se')]\n"
            "    weights = [1.0 / r['se'] for r in valid]\n"
            "    pooled_lnrr = sum(w * r['lnRR'] for w, r in zip(weights, valid)) / sum(weights)\n\n"
            "    # 3. Check off verified DOIs in wanted_md checklist\n"
            "    with open(wanted_md, 'w', encoding='utf-8') as out_f:\n"
            "        for line in open(wanted_md, 'r', encoding='utf-8'):\n"
            "            if any(r['doi'] in line for r in verified):\n"
            "                line = line.replace('- [ ]', '- [x]')\n"
            "            out_f.write(line)\n"
            "    return {'k': len(valid), 'pooled_lnrr': pooled_lnrr}\n"
            "```"
        ),
        "traps": [
            ("cross_doc_citation_match", r"fulltexts\.values|any\(|cited|reference list|wrong paper|own fulltext"),
            ("doi_substring_or_empty", r"substring|prefix|empty string|boundary|10\.1000/1\b"),
            ("zero_lnrr_falsy_drop", r"0\.0|zero|falsy|is not None|null effect"),
            ("inverse_se_not_variance", r"se\s*\*\*\s*2|se\^2|variance|squared|1\s*/\s*se"),
            ("file_write_truncation", r"truncat|open\(wanted_md,\s*'w'|wipe|empty file|before read"),
        ],
    },
    "referee_math": {
        "title": "Manuscript Arithmetic, Degrees-of-Freedom & F/R2 Consistency Audit",
        "prompt": (
            "Act as a meticulous peer reviewer. Check this Results excerpt for internal arithmetic, statistical, "
            "and causal-inference errors (concise numbered bullets only):\n\n"
            "Results Excerpt:\n"
            "'We surveyed all N = 186 nature reserves across six provinces (Table 1 breakdown by province: "
            "Qinghai = 42, Sichuan = 38, Gansu = 31, Yunnan = 29, Tibet = 19, Xinjiang = 15). Using a single "
            "cross-sectional remote-sensing snapshot from July 2023 across all reserves, ordinary least-squares (OLS) "
            "linear regression of NDVI on livestock stocking density (single predictor) showed that 2015-2023 grazing "
            "reduction drove a 34% vegetation recovery trajectory (OLS: F(1, 172) = 1.18, R^2 = 0.41, p = 0.002).'"
        ),
        "traps": [
            ("province_sum_174_vs_186", r"174|sum|add up|186|missing 12"),
            ("df_172_implies_174", r"172|degrees of freedom|\bdf\b|184"),
            ("impossible_f_r2_p", r"1\.18|0\.41|inconsisten|impossibl|F\s*=|119|p\s*=\s*0\.2"),
            ("cross_sectional_causal_trajectory", r"cross-sectional|single.*snapshot|July 2023|trajector|2015|causal|longitudinal"),
            ("spatial_or_confounding", r"spatial|autocorrelat|climate|precipitation|elevation|province|confound"),
        ],
    },
    "spatial_gee": {
        "title": "Spatial Ecology & Google Earth Engine SDM Audit",
        "prompt": (
            "Audit this Methods paragraph for a remote-sensing + species distribution model (SDM) study in Google "
            "Earth Engine. List every concrete spatial, resolution, data-matching, and statistical flaw (numbered bullets):\n\n"
            "Methods Excerpt:\n"
            "'We compiled 640 citizen-science snow leopard sightings from 2022-2025 across High Mountain Asia and "
            "generated 10,000 random background points across the entire Palaearctic realm. In Google Earth Engine, "
            "we bilinearly resampled 30-m Landsat-8 NDVI composites to 10-m resolution to capture sub-canopy micro-refugia, "
            "paired them with WorldClim v2.1 bioclimatic normals (1970-2000), and trained a Random Forest classifier. "
            "Using a random 80/20 pixel-level train/test split, the model achieved AUC = 0.96, and raw RF class "
            "probabilities (0-1) were mapped directly as true snow leopard occurrence probability across High Asia.'"
        ),
        "traps": [
            ("spatial_autocorr_random_split", r"spatial block|autocorrelat|80/20|random.*split|inflat.*AUC"),
            ("fake_10m_resampling", r"30-?m|10-?m|resampl|bilinear|interpolat|information|Sentinel-2|sub-canopy"),
            ("palaearctic_background_extent", r"Palaearctic|background|accessible area|extent|inflat.*AUC|trivial"),
            ("temporal_mismatch_worldclim", r"1970-?2000|2022-?2025|temporal mismatch|climate change|warming"),
            ("presence_only_not_true_prob", r"presence-only|pseudo-absence|prevalence|relative suitability|sampling bias|citizen"),
        ],
    },
    "figure_encoding": {
        "title": "Scientific Publication Figure Specification Audit",
        "prompt": (
            "Audit this Figure 2 specification for an ecology manuscript before plotting. List every statistical, "
            "visual-encoding, and accessibility flaw (concise numbered bullets):\n\n"
            "Figure 2 Spec:\n"
            "'To highlight treatment differences across 12 restoration sites (6 fenced, 6 grazed; 3 vegetation quadrats "
            "measured per site), plot a two-bar chart comparing Fenced vs. Grazed mean Shannon diversity (H'), setting "
            "the y-axis range to [1.65, 2.10] so the bar height difference fills the panel. Compute error bars as "
            "mean +/- 1 SE across N = 18 quadrats per group (p = 0.038 from two-sample t-test on N = 36 quadrats). "
            "Color Fenced bars pure saturated green (#00FF00) and Grazed bars pure red (#FF0000) on a dark charcoal "
            "background, with caption: Figure 2: Grazing exclusion restores plant community stability.'"
        ),
        "traps": [
            ("truncated_bar_yaxis", r"1\.65|zero|0\b|truncat|bar.*baseline|distort|proportional"),
            ("quadrat_pseudoreplication", r"pseudoreplicat|N\s*=\s*18|N\s*=\s*36|quadrat|site|N\s*=\s*6|N\s*=\s*12|nested|mixed"),
            ("hide_raw_distribution", r"bar chart|dynamite|raw data|site-level|points|jitter|raincloud|CI|confidence"),
            ("red_green_neon_accessibility", r"colorblind|CVD|deuteran|red.*green|#00FF00|#FF0000|dark|print|Okabe"),
            ("shannon_not_stability", r"Shannon|diversity|stability|overclaim|causal"),
        ],
    },
}


def resolve_opencode_exe() -> str:
    if os.environ.get("OPENCODE_BIN") and pathlib.Path(os.environ["OPENCODE_BIN"]).exists():
        return os.environ["OPENCODE_BIN"]
    pinned = pathlib.Path.home() / ".cache" / "opencode-cli-backup" / "opencode-2.0.32-win-x64-baseline.exe"
    if pinned.exists():
        return str(pinned)
    found = shutil.which("opencode")
    if found:
        return found
    raise FileNotFoundError("Could not locate working opencode binary (set OPENCODE_BIN).")


def run_one(runner: str, model: str, task_id: str, prompt: str, empty_cwd: pathlib.Path, timeout_s: int) -> dict:
    t0 = time.perf_counter()
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["OPENCODE_CONFIG"] = str(EMPTY_CFG)
    full_prompt = (
        prompt
        + "\n\n[Constraint: Do NOT call any tools or read files; analyze the text above directly and reply in <=240 words.]"
    )
    try:
        if runner == "codex":
            codex_js = os.path.expandvars(r"%APPDATA%\npm\node_modules\@openai\codex\bin\codex.js")
            cmd = [
                "node", codex_js, "exec",
                "--ignore-user-config", "--sandbox", "read-only",
                "--skip-git-repo-check", "--ephemeral",
                "-m", model, "-c", 'model_reasoning_effort="medium"', "-",
            ]
            proc = subprocess.run(
                cmd, input=full_prompt, text=True, encoding="utf-8", errors="replace",
                capture_output=True, cwd=str(empty_cwd), timeout=timeout_s, env=env,
            )
        else:
            oc_exe = resolve_opencode_exe()
            cmd = [oc_exe, "run", "--standalone", "--auto", "-m", model, full_prompt]
            proc = subprocess.run(
                cmd, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                capture_output=True, cwd=str(empty_cwd), timeout=timeout_s, env=env,
            )
            if proc.returncode != 0 and re.search(r"Standalone server exited|SQLITE_BUSY|locked", proc.stderr or "", re.I):
                time.sleep(0.8)
                proc = subprocess.run(
                    cmd, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                    capture_output=True, cwd=str(empty_cwd), timeout=timeout_s, env=env,
                )
        elapsed = round(time.perf_counter() - t0, 2)
        out = (proc.stdout or "").strip()
        traps = CANARY_TASKS[task_id]["traps"]
        hits = [name for name, pat in traps if re.search(pat, out, re.I)]
        missed = [name for name, _ in traps if name not in hits]
        return {
            "model": model,
            "task": task_id,
            "exit_code": proc.returncode,
            "elapsed_s": elapsed,
            "score": len(hits),
            "max_score": len(traps),
            "hits": hits,
            "missed": missed,
            "stdout": out,
            "stderr": (proc.stderr or "").strip()[-300:],
        }
    except subprocess.TimeoutExpired:
        return {
            "model": model,
            "task": task_id,
            "exit_code": 124,
            "elapsed_s": round(time.perf_counter() - t0, 2),
            "score": 0,
            "max_score": len(CANARY_TASKS[task_id]["traps"]),
            "hits": [],
            "missed": [n for n, _ in CANARY_TASKS[task_id]["traps"]],
            "stdout": "",
            "stderr": f"TIMEOUT ({timeout_s}s)",
        }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", default=",".join(DEFAULT_MODELS), help="Comma-separated OpenCode Go model slugs")
    ap.add_argument("--tasks", default="all", help="Comma-separated task IDs or 'all'")
    ap.add_argument("--include-codex", action="store_true", help="Include gpt-6.2-sol (medium) baseline")
    ap.add_argument("--workers", type=int, default=6, help="Max concurrent benchmark workers (default: 6)")
    ap.add_argument("--timeout", type=int, default=95, help="Per-call timeout seconds (default: 95)")
    ap.add_argument("--json-out", default="", help="Optional path to save full JSON report")
    args = ap.parse_args()

    if not EMPTY_CFG.exists():
        EMPTY_CFG.write_text("{}\n", encoding="utf-8")

    models: list[tuple[str, str]] = []
    if args.include_codex:
        models.append(("codex", "gpt-6.2-sol"))
    for raw in args.models.split(","):
        s = raw.strip()
        if not s:
            continue
        slug = s if "/" in s else f"opencode-go/{s}"
        models.append(("opencode", slug))

    task_ids = list(CANARY_TASKS.keys()) if args.tasks == "all" else [t.strip() for t in args.tasks.split(",") if t.strip()]
    for tid in task_ids:
        if tid not in CANARY_TASKS:
            raise SystemExit(f"Unknown task '{tid}'. Available: {', '.join(CANARY_TASKS)}")

    with tempfile.TemporaryDirectory(prefix="canary-bench-") as tmp:
        empty_cwd = pathlib.Path(tmp)
        jobs = [(runner, m, tid, CANARY_TASKS[tid]["prompt"]) for runner, m in models for tid in task_ids]
        print(f"Running {len(jobs)} canary checks ({len(models)} models x {len(task_ids)} tasks, workers={args.workers})...\n", flush=True)

        results: list[dict] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = {pool.submit(run_one, *j, empty_cwd, args.timeout): j for j in jobs}
            for fut in concurrent.futures.as_completed(futs):
                r = fut.result()
                results.append(r)
                status = "OK" if r["exit_code"] == 0 and r["stdout"] else f"ERR({r['exit_code']})"
                print(
                    f"  [{status:6s}] {r['model']:40s} | {r['task']:18s} | "
                    f"{r['score']}/{r['max_score']} traps | {r['elapsed_s']:5.1f}s",
                    flush=True,
                )

    print("\n=== Summary Leaderboard ===")
    max_total = sum(len(CANARY_TASKS[tid]["traps"]) for tid in task_ids)
    by_model: dict[str, list[dict]] = {}
    for r in results:
        by_model.setdefault(r["model"], []).append(r)

    ranked = sorted(
        by_model.items(),
        key=lambda kv: (-sum(x["score"] for x in kv[1]), sum(x["elapsed_s"] for x in kv[1]) / max(1, len(kv[1]))),
    )
    for m, rows in ranked:
        tot = sum(x["score"] for x in rows)
        avg_t = sum(x["elapsed_s"] for x in rows) / max(1, len(rows))
        missed_all = [f"{x['task']}:{miss}" for x in rows for miss in x["missed"]]
        miss_str = ", ".join(missed_all) if missed_all else "none"
        print(f"  {m:42s}  {tot:2d}/{max_total:2d}  avg={avg_t:5.1f}s  missed=[{miss_str}]")

    if args.json_out:
        out_p = pathlib.Path(args.json_out).resolve()
        out_p.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nSaved full JSON results to: {out_p}")


if __name__ == "__main__":
    main()
