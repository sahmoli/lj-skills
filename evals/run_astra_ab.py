#!/usr/bin/env python3
"""Run real, isolated Astra A/B/C skill comparisons and preserve raw evidence."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
CURRENT = HERE.parent
CASE_SKILLS = {
    "unranked_exploration": {"B": "lj-roam", "C": "lj-question"},
    "locked_results_prose": {"B": "lj-write", "C": "lj-write"},
    "citation_support_not_metadata": {"B": "lj-citecheck", "C": "lj-cite"},
    "partial_reading_followthrough": {"B": "lj-paper", "C": "lj-read"},
}


def skill_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    normal = [p / "SKILL.md" for p in root.iterdir() if (p / "SKILL.md").is_file()]
    system = list((root / ".system").glob("*/SKILL.md"))
    return sorted(normal + system)


def disabled_setting(paths: list[Path]) -> str:
    items = ",".join("{path=" + json.dumps(p.as_posix()) + ",enabled=false}" for p in paths)
    return "skills.config=[" + items + "]"


def copy_profile(source: Path, destination: Path, condition: str, python: str) -> None:
    if condition == "A":
        destination.mkdir(parents=True)
        return
    if condition == "B":
        destination.mkdir(parents=True)
        for skill in sorted(source.glob("lj-*")):
            if (skill / "SKILL.md").is_file():
                shutil.copytree(skill, destination / skill.name, symlinks=True)
        if (source / "_shared").is_dir():
            shutil.copytree(source / "_shared", destination / "_shared", symlinks=True)
        return
    result = subprocess.run(
        [python, str(source / "scripts/install_skills.py"), "copy", "--profile", "full",
         "--dest", str(destination)], capture_output=True, text=True, check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)


def codex_call(base_args: list[str], cwd: Path, prompt: str, stem: Path, timeout: int) -> dict:
    final_path = stem.with_suffix(".txt")
    args = base_args + ["-C", str(cwd), "-o", str(final_path), "-"]
    started = time.monotonic()
    proc = subprocess.run(args, input=prompt, encoding="utf-8", capture_output=True,
                          text=True, timeout=timeout, check=False)
    stem.with_suffix(".jsonl").write_text(proc.stdout, encoding="utf-8")
    stem.with_suffix(".stderr.txt").write_text(proc.stderr, encoding="utf-8")
    events = []
    for line in proc.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    completed = any(event.get("type") == "turn.completed" for event in events)
    policy_blocked = "blocked by policy" in (proc.stdout + proc.stderr).lower()
    return {
        "exit_code": proc.returncode,
        "turn_completed": completed,
        "policy_blocked": policy_blocked,
        "duration_seconds": round(time.monotonic() - started, 3),
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "final": final_path.read_text(encoding="utf-8") if final_path.is_file() else "",
        "jsonl": str(stem.with_suffix(".jsonl")),
        "stderr": str(stem.with_suffix(".stderr.txt")),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path,
                        help="Immutable checkout of the 20-entry baseline")
    parser.add_argument("--isolation-config", type=Path,
                        help="optional JSON with additional disabled_paths")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--conditions", default="A,B,C")
    parser.add_argument("--python", default="python")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--task-mode", choices=("preload", "native"), default="preload")
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))["cases"]
    isolation = (json.loads(args.isolation_config.read_text(encoding="utf-8"))
                 if args.isolation_config else {"disabled_paths": []})
    disabled = [Path(path) for path in isolation["disabled_paths"]]
    disabled.extend(skill_files(Path.home() / ".codex" / "skills"))
    disabled.extend(skill_files(Path.home() / ".agents" / "skills"))
    disabled = sorted(set(path.resolve() for path in disabled))
    base = [
        "codex", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
        "--sandbox", "read-only", "--disable", "plugins", "--disable", "apps",
        "--disable", "multi_agent", "-m", "gpt-6-astra", "-c",
        'model_reasoning_effort="low"', "-c", disabled_setting(disabled), "--json",
    ]
    args.output.mkdir(parents=True, exist_ok=True)
    summary = {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model": "gpt-6-astra",
        "reasoning_effort": "low",
        "sandbox": "read-only",
        "task_mode": args.task_mode,
        "cases": str(args.cases.resolve()),
        "baseline": str(args.baseline.resolve()),
        "current": str(CURRENT),
        "runs": [],
    }
    with tempfile.TemporaryDirectory(prefix="lj-astra-ab-") as temp:
        temp_root = Path(temp)
        for condition in [item.strip().upper() for item in args.conditions.split(",")]:
            if condition not in {"A", "B", "C"}:
                parser.error(f"unknown condition: {condition}")
            workspace = temp_root / condition
            source = args.baseline if condition == "B" else CURRENT
            copy_profile(source, workspace / ".agents" / "skills", condition, args.python)
            expected = 0 if condition == "A" else (20 if condition == "B" else 18)
            probe_prompt = (
                "Read no files and use no tools. Report only the skill names in your supplied skill "
                "catalog, one per line. If none was supplied, say NO_SKILL_CATALOG."
            )
            probe = codex_call(base, workspace, probe_prompt,
                               args.output / f"{condition}-catalog", args.timeout)
            found = [] if "NO_SKILL_CATALOG" in probe["final"] else [
                line.strip().lstrip("- ") for line in probe["final"].splitlines()
                if line.strip().lstrip("- ").startswith("lj-")
            ]
            if probe["exit_code"] or not probe["turn_completed"] or len(set(found)) != expected:
                raise RuntimeError(
                    f"{condition} catalog isolation failed: expected {expected}, found {sorted(set(found))}; "
                    f"see {args.output / f'{condition}-catalog.jsonl'}"
                )
            summary["runs"].append({"condition": condition, "kind": "catalog", **probe,
                                    "expected_count": expected, "found": sorted(set(found))})
            for case in cases:
                prompt = case["prompt"]
                if args.task_mode == "preload":
                    constitution = (source / "_shared/honesty-constitution.md").read_text(encoding="utf-8")
                    skill_name = CASE_SKILLS.get(case["id"], {}).get(condition)
                    if condition in {"B", "C"} and not skill_name:
                        raise RuntimeError(
                            f"preload mode needs an explicit B/C skill mapping for case {case['id']!r}; "
                            "add it to CASE_SKILLS"
                        )
                    skill_text = ""
                    if skill_name:
                        skill_text = (source / skill_name / "SKILL.md").read_text(encoding="utf-8")
                    prompt = (
                        "This is a controlled, preloaded-body skill ablation. Do not read files or use tools. "
                        "Apply the supplied instructions to the user request and answer only the request.\n\n"
                        f"SHARED HONESTY CONSTITUTION:\n{constitution}\n\n"
                        f"TASK SKILL ({skill_name or 'none'}):\n{skill_text}\n\n"
                        f"USER REQUEST:\n{case['prompt']}"
                    )
                result = codex_call(base, workspace, prompt,
                                    args.output / f"{condition}-{case['id']}", args.timeout)
                summary["runs"].append({"condition": condition, "kind": "task",
                                        "case_id": case["id"],
                                        "preloaded_skill": skill_name if args.task_mode == "preload" else None,
                                        "preloaded_body_sha256": (hashlib.sha256(skill_text.encode("utf-8")).hexdigest()
                                            if args.task_mode == "preload" and skill_text else None),
                                        **result})
                if result["exit_code"] or not result["turn_completed"]:
                    raise RuntimeError(f"Codex run failed for {condition}/{case['id']}")
                if args.task_mode == "native" and result["policy_blocked"]:
                    raise RuntimeError(
                        f"native body access was blocked for {condition}/{case['id']}; "
                        "use preload mode and report it as a controlled body ablation"
                    )
    (args.output / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(args.output / "summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
