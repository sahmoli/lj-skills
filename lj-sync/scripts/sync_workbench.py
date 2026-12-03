#!/usr/bin/env python3
"""Portable CAS-protected Markdown workbench synchronizer (`lj-sync` v3.0, stdlib only).

Safely updates:
  - Project `STATUS.md` (`updated:` frontmatter + dated `## Changelog` bullet) with SHA-256 CAS
  - Root `TASKS.md` (deduplicated `- [ ] [<project>] <task>` under `## P0` / `## P1` / `## P2`)
  - Staging `sync-queue.md` (`00_inbox/agy-sync-queue.md` if `00_inbox/` exists) for unconfirmed items
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(path: Path, fallback: str, expected: str = "") -> tuple[str, str]:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        text, digest = fallback, "missing"
    else:
        text, digest = data.decode("utf-8-sig"), hashlib.sha256(data).hexdigest()
    if expected and expected.lower() != digest:
        raise RuntimeError(f"CAS 409 Conflict on {path}")
    return text, digest


def atomic_write(path: Path, content: str, expected_sha256: str) -> str:
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(f".{path.name}.cas-lock")
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise RuntimeError(f"CAS 409 Conflict on {path}: another writer") from exc
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, delete=False) as handle:
            tmp = Path(handle.name)
            data = content.encode("utf-8")
            handle.write(data)
        current = sha256_file(path) if path.exists() else "missing"
        if current != expected_sha256:
            raise RuntimeError(f"CAS 409 Conflict on {path}")
        os.replace(tmp, path)
        return hashlib.sha256(data).hexdigest()
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        lock.rmdir()


def update_status_md(status_path: Path, changelog_entry: str, expected_sha: str = "") -> str:
    today = dt.date.today().isoformat()
    text, expected_sha = snapshot(status_path, f"---\nupdated: {today}\n---\n\n# Project Status\n\n## Changelog\n", expected_sha)
    text = re.sub(r"(?m)^updated:\s*.*$", f"updated: {today}", text, count=1)
    bullet = f"- `{today}`: {changelog_entry.strip()}"
    if bullet not in text:
        if re.search(r"(?m)^## Changelog\b", text):
            text = re.sub(r"(?m)^## Changelog\s*$", f"## Changelog\n{bullet}", text, count=1)
        else:
            text = text.rstrip() + f"\n\n## Changelog\n{bullet}\n"
    return atomic_write(status_path, text, expected_sha)


def append_task_dedup(tasks_path: Path, project_id: str, task_text: str, priority: str = "P1", expected_sha: str = "") -> tuple[bool, str]:
    today = dt.date.today().isoformat()
    text, expected_sha = snapshot(tasks_path, f"---\nupdated: {today}\n---\n\n# Tasks\n\n## P0\n\n## P1\n\n## P2\n", expected_sha)

    line = f"- [ ] [{project_id}] {task_text.strip()}"
    existing_bullets = {
        re.sub(r"\s+", " ", re.sub(r"^\s*-\s*\[[ xX]\]\s*", "", ln)).strip().lower()
        for ln in text.splitlines()
        if re.match(r"^\s*-\s*\[[ xX]\]\s+", ln)
    }
    target_norm = re.sub(r"\s+", " ", f"[{project_id}] {task_text.strip()}").lower()
    if target_norm in existing_bullets:
        return False, sha256_file(tasks_path) if tasks_path.exists() else ""
    sec_pat = re.compile(rf"(?m)^##\s+{re.escape(priority)}\b[^\n]*$")
    m = sec_pat.search(text)
    if m:
        insert_at = m.end()
        text = text[:insert_at] + f"\n{line}" + text[insert_at:]
    else:
        text = text.rstrip() + f"\n\n## {priority}\n{line}\n"
    new_sha = atomic_write(tasks_path, text, expected_sha)
    return True, new_sha


def stage_unconfirmed(workbench: Path, project_id: str, idea: str, expected_sha: str = "") -> Path:
    inbox = workbench / "00_inbox"
    q_path = (inbox / "agy-sync-queue.md") if inbox.is_dir() else (workbench / "sync-queue.md")
    today = dt.date.today().isoformat()
    cur, expected_sha = snapshot(q_path, "# Unconfirmed Sync Queue\n", expected_sha)
    line = f"- [ ] `{today}` [{project_id}] {idea.strip()}"
    if line not in cur:
        cur = cur.rstrip() + f"\n{line}\n"
        atomic_write(q_path, cur, expected_sha)
    return q_path


def status_for(wb: Path, project: str, explicit: Path | None) -> Path:
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", project):
        raise RuntimeError("Invalid project_id")
    if not (wb / "30_work").is_dir():
        return explicit or wb / project / "STATUS.md"
    root = (wb / "30_work").resolve()
    matches = []
    for area in root.iterdir():
        if not area.is_dir() or area.name == "life":
            continue
        for p in area.rglob("STATUS.md"):
            if not p.resolve().is_relative_to(root) or p.resolve().is_relative_to(root / "life"):
                continue
            lines = p.read_text(encoding="utf-8-sig").splitlines()
            if lines[:1] != ["---"] or "---" not in lines[1:]:
                continue
            ids = [line.partition(":")[2].strip().strip("'\"") for line in
                   lines[1:lines.index("---", 1)] if line.startswith("project_id:")]
            if ids == [project]:
                matches.append(p.resolve())
    if len(matches) != 1 or (explicit and matches[0] != explicit.resolve()):
        raise RuntimeError(f"Expected one matching Hub STATUS.md for {project}")
    return matches[0]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CAS-safe Markdown workbench sync (`lj-sync` v3.0).")
    ap.add_argument("--workbench", type=Path, default=Path(os.environ.get("LJ_WORKBENCH_DIR") or os.environ.get("LJ_HUB_ROOT") or "."), help="Workbench root")
    ap.add_argument("--project", required=True, help="ASCII kebab-case project_id")
    ap.add_argument("--status-file", type=Path, default=None, help="Explicit STATUS.md path")
    ap.add_argument("--expected-status-sha256", default="", help="Optional SHA-256 CAS guard for STATUS.md")
    ap.add_argument("--changelog", default="", help="Confirmed 1-line decision/milestone to append to STATUS.md Changelog")
    ap.add_argument("--task", action="append", default=[], help="Confirmed next action to add to TASKS.md (repeatable)")
    ap.add_argument("--priority", choices=["P0", "P1", "P2"], default="P1")
    ap.add_argument("--stage-idea", action="append", default=[], help="Unconfirmed idea to stage into sync queue")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--expected-tasks-sha256", default="")
    ap.add_argument("--expected-queue-sha256", default="")
    args = ap.parse_args(argv)

    wb = args.workbench.resolve()
    for candidate in (wb, *wb.parents):
        if (candidate / "30_work").is_dir() and (candidate / "00_inbox").is_dir():
            wb = candidate
            break
    result: dict = {"ok": True, "project": args.project, "updated_files": []}
    try:
        if args.task and args.expected_tasks_sha256:
            snapshot(wb / "TASKS.md", "", args.expected_tasks_sha256)
        if args.stage_idea and args.expected_queue_sha256:
            inbox = wb / "00_inbox"
            queue = inbox / "agy-sync-queue.md" if inbox.is_dir() else wb / "sync-queue.md"
            snapshot(queue, "", args.expected_queue_sha256)
        if args.changelog:
            st_path = status_for(wb, args.project, args.status_file)
            sha = update_status_md(st_path, args.changelog, args.expected_status_sha256)
            result["updated_files"].append({"path": str(st_path), "sha256": sha})
        if args.task:
            t_path = wb / "TASKS.md"
            expected = args.expected_tasks_sha256
            for t in args.task:
                added, sha = append_task_dedup(t_path, args.project, t, priority=args.priority, expected_sha=expected)
                expected = sha
                result["updated_files"].append({"path": str(t_path), "added": added, "sha256": sha})
        expected = args.expected_queue_sha256
        for idea in args.stage_idea:
            qp = stage_unconfirmed(wb, args.project, idea, expected)
            expected = ""
            result["updated_files"].append({"path": str(qp), "staged": True})
    except RuntimeError as exc:
        result = {"ok": False, "error": str(exc)}
        print(json.dumps(result, ensure_ascii=False) if args.json else f"FAIL: {exc}", file=sys.stderr)
        return 49

    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else f"PASS: synced {len(result['updated_files'])} item(s) for [{args.project}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
