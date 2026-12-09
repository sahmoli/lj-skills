#!/usr/bin/env python3
"""Zero-hang isolated CLI subprocess runner & redacted telemetry (`lj-skills` v6.0, stdlib only).

Eliminates three recurring production failure classes across `opencode`, `grok`, and headless agent CLIs:
  1. Grandchild inherited-pipe deadlocks: redirects stdin/stdout/stderr to temporary files
     instead of anonymous pipes so `subprocess.communicate()` can never hang after child exit.
  2. Orphan process trees & PID-reuse races: attaches spawned processes to a dedicated
     Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, nesting cleanly inside
     `cpu_guard.py` on Windows 8+) or POSIX process group (`start_new_session=True`).
  3. Prompt-injection tool escalation & Windows argv limits: enforces strict deny-by-default
     tool/permission flags (`OPENCODE_CONFIG`, Grok `--tools web_search` + `--deny`, or agent CLI
     `--mode plan --sandbox`) and stages large prompts via `--add-dir` + temp files.
"""
from __future__ import annotations

import ctypes
import datetime as dt
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from contextvars import ContextVar
from pathlib import Path
from typing import Any

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
DEFAULT_GROK_MODEL = os.environ.get("LJ_GROK_MODEL", "grok-4.7")

if os.name == "nt":
    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", ctypes.c_uint32),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", ctypes.c_uint32),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", ctypes.c_uint32),
            ("SchedulingClass", ctypes.c_uint32),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _THREADENTRY32(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32),
            ("cntUsage", ctypes.c_uint32),
            ("th32ThreadID", ctypes.c_uint32),
            ("th32OwnerProcessID", ctypes.c_uint32),
            ("tpBasePri", ctypes.c_int32),
            ("tpDeltaPri", ctypes.c_int32),
            ("dwFlags", ctypes.c_uint32),
        ]

    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _KERNEL32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    _KERNEL32.CreateJobObjectW.restype = ctypes.c_void_p
    _KERNEL32.SetInformationJobObject.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    _KERNEL32.SetInformationJobObject.restype = ctypes.c_int
    _KERNEL32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    _KERNEL32.OpenProcess.restype = ctypes.c_void_p
    _KERNEL32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _KERNEL32.AssignProcessToJobObject.restype = ctypes.c_int
    _KERNEL32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    _KERNEL32.GetExitCodeProcess.restype = ctypes.c_int
    _KERNEL32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    _KERNEL32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    _KERNEL32.Thread32First.argtypes = [ctypes.c_void_p, ctypes.POINTER(_THREADENTRY32)]
    _KERNEL32.Thread32First.restype = ctypes.c_int
    _KERNEL32.Thread32Next.argtypes = [ctypes.c_void_p, ctypes.POINTER(_THREADENTRY32)]
    _KERNEL32.Thread32Next.restype = ctypes.c_int
    _KERNEL32.OpenThread.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    _KERNEL32.OpenThread.restype = ctypes.c_void_p
    _KERNEL32.ResumeThread.argtypes = [ctypes.c_void_p]
    _KERNEL32.ResumeThread.restype = ctypes.c_uint32
    _KERNEL32.CloseHandle.argtypes = [ctypes.c_void_p]
    _KERNEL32.CloseHandle.restype = ctypes.c_int

    _NTDLL = ctypes.WinDLL("ntdll", use_last_error=True)
    _NTDLL.NtResumeProcess.argtypes = [ctypes.c_void_p]
    _NTDLL.NtResumeProcess.restype = ctypes.c_long
else:
    _KERNEL32 = None
    _NTDLL = None


def _create_kill_on_close_job() -> int | None:
    """Create a Windows Job Object configured with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE."""
    if os.name != "nt" or _KERNEL32 is None:
        return None
    try:
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
        JobObjectExtendedLimitInformation = 9

        h_job = _KERNEL32.CreateJobObjectW(None, None)
        if not h_job:
            return None
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = _KERNEL32.SetInformationJobObject(
            ctypes.c_void_p(h_job),
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            _KERNEL32.CloseHandle(ctypes.c_void_p(h_job))
            return None
        return int(h_job)
    except Exception:
        return None


def _assign_pid_to_job(h_job: int | None, pid: int, proc_handle: int | None = None) -> bool:
    if os.name != "nt" or _KERNEL32 is None or not h_job or pid <= 0:
        return False
    try:
        if proc_handle:
            return bool(_KERNEL32.AssignProcessToJobObject(ctypes.c_void_p(h_job), ctypes.c_void_p(int(proc_handle))))
        PROCESS_SET_QUOTA = 0x0100
        PROCESS_TERMINATE = 0x0001
        h_proc = _KERNEL32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, 0, int(pid))
        if not h_proc:
            return False
        try:
            return bool(_KERNEL32.AssignProcessToJobObject(ctypes.c_void_p(h_job), ctypes.c_void_p(h_proc)))
        finally:
            _KERNEL32.CloseHandle(ctypes.c_void_p(h_proc))
    except Exception:
        return False


def _close_win_handle(h_job: int | None) -> None:
    if os.name == "nt" and _KERNEL32 is not None and h_job:
        try:
            _KERNEL32.CloseHandle(ctypes.c_void_p(h_job))
        except Exception:
            pass


def _is_windows_process_exited(pid: int, proc_handle: int | None = None) -> bool:
    if os.name != "nt" or _KERNEL32 is None:
        return True
    STILL_ACTIVE = 259
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    exit_code = ctypes.c_uint32(0)
    if proc_handle:
        if _KERNEL32.GetExitCodeProcess(ctypes.c_void_p(int(proc_handle)), ctypes.byref(exit_code)):
            return exit_code.value != STILL_ACTIVE
        return False
    h_proc = _KERNEL32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, int(pid))
    if not h_proc:
        return False
    try:
        if _KERNEL32.GetExitCodeProcess(ctypes.c_void_p(h_proc), ctypes.byref(exit_code)):
            return exit_code.value != STILL_ACTIVE
        return False
    finally:
        _KERNEL32.CloseHandle(ctypes.c_void_p(h_proc))


def _resume_windows_process(pid: int, proc_handle: int | None = None) -> bool:
    """Atomically resume a Windows child started with CREATE_SUSPENDED."""
    if os.name != "nt" or pid <= 0 or _KERNEL32 is None:
        return True
    try:
        if proc_handle and _NTDLL is not None:
            if _NTDLL.NtResumeProcess(ctypes.c_void_p(int(proc_handle))) == 0:
                return True

        TH32CS_SNAPTHREAD = 0x00000004
        THREAD_SUSPEND_RESUME = 0x0002
        invalid_handle = ctypes.c_void_p(-1).value
        for attempt in range(3):
            if attempt > 0:
                time.sleep(0.005)
            snap = _KERNEL32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
            if not snap or snap == invalid_handle:
                continue
            resumed = 0
            try:
                te = _THREADENTRY32()
                te.dwSize = ctypes.sizeof(_THREADENTRY32)
                ok = _KERNEL32.Thread32First(ctypes.c_void_p(snap), ctypes.byref(te))
                while ok:
                    if te.th32OwnerProcessID == int(pid):
                        ht = _KERNEL32.OpenThread(THREAD_SUSPEND_RESUME, 0, te.th32ThreadID)
                        if ht:
                            try:
                                prev = _KERNEL32.ResumeThread(ctypes.c_void_p(ht))
                                if prev != 0xFFFFFFFF and prev >= 1:
                                    resumed += 1
                            finally:
                                _KERNEL32.CloseHandle(ctypes.c_void_p(ht))
                    te.dwSize = ctypes.sizeof(_THREADENTRY32)
                    ok = _KERNEL32.Thread32Next(ctypes.c_void_p(snap), ctypes.byref(te))
            finally:
                _KERNEL32.CloseHandle(ctypes.c_void_p(snap))
            if resumed > 0:
                return True
        return _is_windows_process_exited(pid, proc_handle=proc_handle)
    except Exception:
        return False


def _resume_windows_process_threads(pid: int) -> bool:
    """Backwards-compatible alias for resuming a suspended Windows child."""
    return _resume_windows_process(pid)


# Set only by callers that own a short-lived group of speculative CLI jobs.
CLI_CANCEL_EVENT = ContextVar("lj_cli_cancel_event", default=None)


def run_isolated_cli(
    cmd: list[str],
    *,
    timeout_sec: int = 60,
    stdin_text: str | None = None,
    cwd: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run a CLI command using temp files (zero pipe deadlock) and OS process-group/Job cleanup."""
    own_tmp = cwd is None
    work_dir = Path(tempfile.mkdtemp(prefix="lj_cli_")) if own_tmp else Path(cwd)
    work_dir.mkdir(parents=True, exist_ok=True)
    io_dir = Path(tempfile.mkdtemp(prefix="lj_io_"))
    stdout_path = io_dir / "stdout.txt"
    stderr_path = io_dir / "stderr.txt"
    stdin_path = io_dir / "stdin.txt"

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    if extra_env:
        env.update(extra_env)

    h_job = _create_kill_on_close_job()
    job_assigned = False
    proc: subprocess.Popen[bytes] | None = None
    t0 = time.monotonic()
    timed_out = False
    fin = None

    try:
        if stdin_text is not None:
            stdin_path.write_text(stdin_text, encoding="utf-8")
            fin = stdin_path.open("rb")
            stdin_arg: Any = fin
        else:
            stdin_arg = subprocess.DEVNULL

        popen_kwargs: dict[str, Any] = {
            "cwd": str(work_dir),
            "env": env,
            "stdin": stdin_arg,
        }
        use_suspended = bool(os.name == "nt" and h_job)
        if os.name == "nt":
            CREATE_NO_WINDOW = 0x08000000
            CREATE_SUSPENDED = 0x00000004
            popen_kwargs["creationflags"] = CREATE_NO_WINDOW | (CREATE_SUSPENDED if use_suspended else 0)
        else:
            popen_kwargs["start_new_session"] = True

        with stdout_path.open("wb") as fout, stderr_path.open("wb") as ferr:
            proc = subprocess.Popen(cmd, stdout=fout, stderr=ferr, **popen_kwargs)
            if os.name == "nt":
                proc_handle = getattr(proc, "_handle", None)
                job_assigned = _assign_pid_to_job(h_job, proc.pid, proc_handle=proc_handle)
                if use_suspended and not _resume_windows_process(proc.pid, proc_handle=proc_handle):
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    _close_win_handle(h_job)
                    h_job = None
                    try:
                        proc.wait(timeout=2)
                    except Exception:
                        pass
                    return {
                        "returncode": 1,
                        "timed_out": False,
                        "elapsed_sec": round(time.monotonic() - t0, 2),
                        "stdout": "",
                        "stderr": "Failed to resume suspended Windows child process",
                    }
            try:
                cancel = CLI_CANCEL_EVENT.get()
                if cancel is None:
                    rc = proc.wait(timeout=max(1, int(timeout_sec)))
                else:
                    deadline = t0 + max(1, timeout_sec)
                    while (rc := proc.poll()) is None:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0 or cancel.wait(min(remaining, 0.1)):
                            raise subprocess.TimeoutExpired(cmd, timeout_sec)
            except subprocess.TimeoutExpired:
                timed_out = True
                if os.name != "nt":
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except Exception:
                        pass
                elif not job_assigned:
                    try:
                        subprocess.run(
                            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=4,
                            check=False,
                        )
                    except Exception:
                        pass
                try:
                    proc.kill()
                except Exception:
                    pass
                _close_win_handle(h_job)
                h_job = None
                try:
                    proc.wait(timeout=2)
                except Exception:
                    pass
                rc = 124
            finally:
                if os.name != "nt" and proc is not None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except Exception:
                        pass
        elapsed = round(time.monotonic() - t0, 2)
        out_s = stdout_path.read_text(encoding="utf-8", errors="replace") if stdout_path.is_file() else ""
        err_s = stderr_path.read_text(encoding="utf-8", errors="replace") if stderr_path.is_file() else ""
        return {
            "returncode": rc,
            "timed_out": timed_out,
            "elapsed_sec": elapsed,
            "stdout": out_s,
            "stderr": err_s,
        }
    except Exception as exc:
        elapsed = round(time.monotonic() - t0, 2)
        return {
            "returncode": 1,
            "timed_out": False,
            "elapsed_sec": elapsed,
            "stdout": "",
            "stderr": str(exc)[:300],
        }
    finally:
        if fin is not None:
            try:
                fin.close()
            except Exception:
                pass
        _close_win_handle(h_job)
        shutil.rmtree(io_dir, ignore_errors=True)
        if own_tmp:
            shutil.rmtree(work_dir, ignore_errors=True)


def resolve_opencode_bin(prefer_baseline: bool = True) -> tuple[str | None, bool]:
    """Return `(binary_path, is_baseline_v20)` for OpenCode CLI."""
    env_bin = os.environ.get("OPENCODE_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin, ("baseline" in Path(env_bin).name.lower() or "2.0." in Path(env_bin).name)

    if os.name == "nt":
        if prefer_baseline:
            backup_dir = Path.home() / ".cache" / "opencode-cli-backup"
            pinned = backup_dir / "opencode-2.0.32-win-x64-baseline.exe"
            if pinned.is_file():
                return str(pinned), True
            if backup_dir.is_dir():
                cands = sorted(
                    (p for p in backup_dir.glob("*baseline*.exe") if p.is_file()),
                    reverse=True,
                )
                if cands:
                    return str(cands[0]), True

        win_exe = shutil.which("opencode.exe")
        if win_exe and Path(win_exe).is_file():
            return win_exe, False

        cmd_path = shutil.which("opencode.cmd")
        if cmd_path and Path(cmd_path).is_file():
            cmd_dir = Path(cmd_path).resolve().parent
            try:
                cmd_txt = Path(cmd_path).read_text(encoding="utf-8", errors="ignore")
                m = re.search(r'"%~?dp0%\\([^"]+?opencode\.exe)"', cmd_txt, re.I)
                if m:
                    cand = (cmd_dir / m.group(1)).resolve()
                    if cand.is_file():
                        return str(cand), False
            except OSError:
                pass
            for rel in (
                r"node_modules\@opencode\cli\bin\opencode.exe",
                r"node_modules\@opencode\cli\node_modules\@opencode\cli-windows-x64\bin\opencode.exe",
            ):
                cand = cmd_dir / rel
                if cand.is_file():
                    return str(cand), False

        appdata = os.environ.get("APPDATA", "")
        if appdata:
            for rel in (
                r"npm\node_modules\@opencode\cli\bin\opencode.exe",
                r"npm\node_modules\@opencode\cli\node_modules\@opencode\cli-windows-x64\bin\opencode.exe",
            ):
                cand = Path(appdata) / rel
                if cand.is_file():
                    return str(cand), False

    found = shutil.which("opencode")
    return (found, False) if found else (None, False)


def extract_opencode_text(raw_stdout: str) -> str:
    """Extract assistant text from either OpenCode JSONL event output or plain stdout."""
    if not raw_stdout:
        return ""
    parts: list[str] = []
    for line in raw_stdout.splitlines():
        s = line.strip()
        if not s or not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        if isinstance(ev, dict) and ev.get("type") == "text":
            part = ev.get("part")
            if isinstance(part, dict) and part.get("text"):
                parts.append(str(part["text"]))
    if parts:
        return "".join(parts).strip()
    return ANSI_ESCAPE_RE.sub("", raw_stdout).strip()


def run_opencode_prompt(
    prompt: str,
    *,
    model: str = os.environ.get("LJ_OPENCODE_MODEL", "opencode-go/deepseek-v4.1-flash"),
    timeout_sec: int = 60,
    allow_websearch: bool = False,
    prefer_baseline: bool = True,
) -> dict[str, Any]:
    """Execute a strictly read-only OpenCode prompt with isolated config, cwd, and SQLite retry."""
    oc_bin, is_baseline = resolve_opencode_bin(prefer_baseline=prefer_baseline)
    if not oc_bin:
        return {
            "ok": False,
            "status": "unavailable",
            "elapsed_sec": 0.0,
            "text": "",
            "error": "opencode binary not found",
            "bin": "",
        }

    perms: dict[str, Any] = {
        "bash": "deny",
        "edit": "deny",
        "write": "deny",
        "webfetch": "deny",
    }
    if not allow_websearch:
        perms["websearch"] = "deny"

    last_res: dict[str, Any] = {}
    t_start = time.monotonic()
    for attempt in range(2):
        tmp_dir = Path(tempfile.mkdtemp(prefix="lj_oc_"))
        try:
            use_inline = (not is_baseline) or len(prompt) <= 6500
            run_perms = dict(perms)
            if use_inline:
                run_perms["read"] = "deny"
            cfg_path = tmp_dir / "opencode-readonly.json"
            cfg_path.write_text(json.dumps({"permission": run_perms}) + "\n", encoding="utf-8")
            extra_env = {
                "OPENCODE_CONFIG": str(cfg_path),
                "PWD": str(tmp_dir),
            }
            if is_baseline and use_inline:
                cmd = [
                    oc_bin,
                    "run",
                    "--standalone",
                    "--auto",
                    "-m",
                    model,
                    prompt,
                ]
            elif is_baseline:
                pfile = tmp_dir / "prompt.md"
                pfile.write_text(prompt, encoding="utf-8")
                cmd = [
                    oc_bin,
                    "run",
                    "--standalone",
                    "--auto",
                    "-m",
                    model,
                    "--file",
                    str(pfile),
                    "Follow all instructions in prompt.md concisely. Do not edit files or run shell commands.",
                ]
            else:
                cmd = [
                    oc_bin,
                    "run",
                    "--standalone",
                    "--archived",
                    "--auto",
                    "--format",
                    "json",
                    "-m",
                    model,
                    prompt,
                ]
            rem = max(5, int(timeout_sec - (time.monotonic() - t_start)))
            last_res = run_isolated_cli(cmd, timeout_sec=rem, cwd=tmp_dir, extra_env=extra_env)
            txt = extract_opencode_text(last_res.get("stdout", ""))
            if last_res["returncode"] == 0 and txt:
                return {
                    "ok": True,
                    "status": "ok",
                    "elapsed_sec": round(time.monotonic() - t_start, 2),
                    "text": txt,
                    "error": "",
                    "bin": oc_bin,
                }
            err_blob = f"{last_res.get('stderr', '')} {last_res.get('stdout', '')}"
            if attempt == 0 and not last_res.get("timed_out") and re.search(
                r"Standalone server exited|SQLITE_BUSY|database is locked", err_blob, re.I
            ):
                time.sleep(0.6)
                continue
            break
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    status = "timeout" if last_res.get("timed_out") else "error"
    err_msg = (last_res.get("stderr") or last_res.get("stdout") or f"exit={last_res.get('returncode')}")[:240]
    return {
        "ok": False,
        "status": status,
        "elapsed_sec": round(time.monotonic() - t_start, 2),
        "text": "",
        "error": f"timeout>{timeout_sec}s" if status == "timeout" else err_msg,
        "bin": oc_bin,
    }


def resolve_grok_bin() -> str | None:
    """Resolve headless `grok` CLI binary (`$LJ_GROK_BIN` / `$GROK_BIN` -> PATH)."""
    env_bin = (os.environ.get("LJ_GROK_BIN") or os.environ.get("GROK_BIN") or "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    return shutil.which("grok")


def run_grok_prompt(
    prompt: str,
    *,
    model: str = DEFAULT_GROK_MODEL,
    effort: str = "low",
    timeout_sec: int = 120,
    search_only: bool = False,
    max_turns: int = 3,
) -> dict[str, Any]:
    """Execute headless `grok -p` in an empty temp cwd with strict tool-allowlist & deny guards.

    Security invariant:
      - NEVER passes unrestricted `--always-approve`.
      - When `search_only=True`, restricts `--tools` strictly to `web_search` and applies
        explicit `--deny` rules across `Bash`, `Edit`, `Write`, `Read`, `Grep`, `WebFetch`,
        and `MCPTool` (where deny rules override allow rules in Grok CLI).
      - When `search_only=False`, disables web search completely and strips all local tools.
    """
    grok_bin = resolve_grok_bin()
    if not grok_bin:
        return {
            "ok": False,
            "status": "unavailable",
            "elapsed_sec": 0.0,
            "text": "",
            "error": "grok CLI binary not found",
            "bin": "",
            "model": model,
        }

    tmp_dir = Path(tempfile.mkdtemp(prefix="lj_grok_"))
    try:
        cmd = [
            grok_bin,
            "-p",
            "--cwd",
            str(tmp_dir),
            "-m",
            model,
            "--reasoning-effort",
            effort,
            "--no-memory",
            "--no-subagents",
            "--output-format",
            "plain",
        ]
        if search_only:
            cmd.extend([
                "--tools",
                "web_search",
                "--deny", "Bash",
                "--deny", "Edit",
                "--deny", "Write",
                "--deny", "Read",
                "--deny", "Grep",
                "--deny", "WebFetch",
                "--deny", "MCPTool",
                "--always-approve",
                "--max-turns",
                str(max(1, min(int(max_turns), 4))),
            ])
        else:
            cmd.extend([
                "--disable-web-search",
                "--max-turns",
                "1",
                "--disallowed-tools",
                "run_terminal_cmd,search_replace,write,read_file,grep,list_dir,todo_write,task",
            ])

        res = run_isolated_cli(cmd, timeout_sec=timeout_sec, stdin_text=prompt, cwd=tmp_dir)
        txt = ANSI_ESCAPE_RE.sub("", res.get("stdout") or "").strip()
        if res["returncode"] == 0 and txt:
            return {
                "ok": True,
                "status": "ok",
                "elapsed_sec": res["elapsed_sec"],
                "text": txt,
                "error": "",
                "bin": grok_bin,
                "model": model,
            }
        status = "timeout" if res.get("timed_out") else "error"
        err_msg = (res.get("stderr") or txt or f"exit={res.get('returncode')}")[:240]
        return {
            "ok": False,
            "status": status,
            "elapsed_sec": res["elapsed_sec"],
            "text": "",
            "error": f"timeout>{timeout_sec}s" if status == "timeout" else err_msg,
            "bin": grok_bin,
            "model": model,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def resolve_agy_bin() -> str | None:
    """Resolve headless agent CLI binary (`LJ_AGENT_BIN` / `AGY_BIN` -> PATH)."""
    env_bin = (os.environ.get("LJ_AGENT_BIN") or os.environ.get("AGY_BIN") or "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    if os.name == "nt":
        cand = Path(os.environ.get("LJ_AGENT_BIN", ""))
        if cand.is_file():
            return str(cand)
    return shutil.which(os.environ.get("LJ_AGENT_CLI_NAME", "claude"))


def run_agy_prompt(
    prompt: str,
    *,
    model: str = os.environ.get("LJ_MODEL_FAST", "gemini-2.5-flash"),
    timeout_sec: int = 180,
    add_dirs: list[Path] | None = None,
    inline_limit: int = 8000,
) -> dict[str, Any]:
    """Execute headless agent CLI in read-only plan sandbox, staging large prompts via `--add-dir`."""
    agy_bin = resolve_agy_bin()
    if not agy_bin:
        return {
            "ok": False,
            "status": "unavailable",
            "elapsed_sec": 0.0,
            "text": "",
            "error": "agent CLI binary not found (set LJ_AGENT_BIN)",
            "bin": "",
        }

    tmp_dir = Path(tempfile.mkdtemp(prefix="lj_agent_"))
    try:
        print_timeout = max(15, int(timeout_sec) - 10) if int(timeout_sec) > 25 else max(10, int(timeout_sec))
        cmd = [
            agy_bin,
            "--model",
            model,
            "--mode",
            "plan",
            "--disable-slash-commands",
            "--output-format",
            "text",
            "--sandbox",
            "--print-timeout",
            f"{print_timeout}s",
        ]
        seen_dirs: set[str] = set()

        def _append_add_dir(d: Path) -> None:
            resolved = str(Path(d).resolve())
            key = resolved.lower() if os.name == "nt" else resolved
            if key not in seen_dirs:
                seen_dirs.add(key)
                cmd.extend(["--add-dir", resolved])

        if add_dirs:
            for d in add_dirs:
                p = Path(d)
                if p.is_dir():
                    _append_add_dir(p)

        use_file = len(prompt) > inline_limit or "\n" in prompt or '"' in prompt
        if use_file:
            pfile = tmp_dir / "agent-prompt.md"
            pfile.write_text(prompt, encoding="utf-8")
            _append_add_dir(tmp_dir)
            cmd.append(
                f'-p=Read the entire file "{pfile}" from start to finish '
                "(continue reading if truncated) and follow all instructions inside it completely. "
                "Output ONLY the requested content. Do not edit any files or run shell commands."
            )
        else:
            cmd.append(f"-p={prompt}")

        res = run_isolated_cli(cmd, timeout_sec=timeout_sec, cwd=tmp_dir)
        txt = ANSI_ESCAPE_RE.sub("", res.get("stdout") or "").strip()
        if res["returncode"] == 0 and txt:
            return {
                "ok": True,
                "status": "ok",
                "elapsed_sec": res["elapsed_sec"],
                "text": txt,
                "error": "",
                "bin": agy_bin,
            }
        err_blob = f"{res.get('stderr', '')} {txt}".strip()
        if res.get("timed_out"):
            status = "timeout"
            err_msg = f"timeout>{timeout_sec}s"
        elif re.search(r"quota|rate.?limit|429|capacity", err_blob, re.I):
            status = "quota"
            err_msg = err_blob[:240]
        else:
            status = "error"
            err_msg = (err_blob or f"exit={res.get('returncode')}")[:240]
        return {
            "ok": False,
            "status": status,
            "elapsed_sec": res["elapsed_sec"],
            "text": "",
            "error": err_msg,
            "bin": agy_bin,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def log_stage_telemetry(
    out_dir: Path | None,
    *,
    stage: str,
    engine: str,
    model: str,
    status: str,
    elapsed_sec: float,
    items_count: int = 0,
) -> None:
    """Append secret-free, prompt-free JSONL stage telemetry using atomic O_APPEND write."""
    if out_dir is None:
        return
    try:
        from local_cache import cache_home
        out_dir = cache_home() / "telemetry"
        out_dir.mkdir(parents=True, exist_ok=True)
        rec = {
            "ts": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
            "stage": str(stage)[:64],
            "engine": str(engine)[:64],
            "model": str(model)[:80],
            "status": str(status)[:32],
            "elapsed_sec": round(float(elapsed_sec), 2),
            "items_count": int(items_count),
        }
        line_bytes = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
        tpath = out_dir / "_telemetry.jsonl"
        fd = os.open(str(tpath), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            os.write(fd, line_bytes)
        finally:
            os.close(fd)
    except Exception:
        pass
