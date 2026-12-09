#!/usr/bin/env python3
"""OS-level CPU, priority, and ML-thread guard for heavy `lj-skills` Python workloads.

Prevents background OCR / PDF / ASR / scientific Python jobs from saturating all CPU
cores or starving the Windows desktop UI:
  1. Sets conservative OpenMP/BLAS/MKL/PyTorch thread defaults & passive wait policies
     (disables busy-spin waits that cause 100% CPU livelocks under oversubscription).
  2. Lowers process priority to BELOW_NORMAL (Windows) / nice +10 (POSIX) so interactive
     UI, editor, and browser threads always preempt background compute.
  3. On Windows, attaches the process (and all child processes) to a Job Object with
     kernel-enforced JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP (default 50% total CPU;
     override via `LJ_MAX_CPU_PCT`, set `0` to disable).
  4. Provides a single thread-safe, thread-capped RapidOCR accessor + serialization lock
     so parallel workers never spawn N x 3 x 32 ONNX spinning threads.
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import threading
from typing import Any

_GUARD_LOCK = threading.Lock()
_GUARD_APPLIED = False
_ORT_PATCHED = False
_WIN_JOB_HANDLE: int | None = None

_OCR_INIT_LOCK = threading.Lock()
OCR_RUN_LOCK = threading.Lock()
_RAPIDOCR_SINGLETON: Any = None
_RAPIDOCR_INITIALIZED = False


def _patch_onnxruntime_sessions(intra_threads: int) -> bool:
    """Cap threads and disable CPU busy-spinning for ALL ONNX Runtime sessions in this process.

    Covers RapidOCR, pymupdf4llm/pymupdf_layout, Docling, Silero VAD, etc.
    """
    global _ORT_PATCHED
    if _ORT_PATCHED:
        return True
    try:
        import onnxruntime as ort  # type: ignore

        orig_init = ort.InferenceSession.__init__

        def _guarded_init(self, path_or_bytes, sess_options=None, *args, **kwargs):
            so = sess_options if sess_options is not None else ort.SessionOptions()
            cur_intra = getattr(so, "intra_op_num_threads", 0)
            if cur_intra <= 0 or cur_intra > intra_threads:
                so.intra_op_num_threads = intra_threads
            cur_inter = getattr(so, "inter_op_num_threads", 0)
            if cur_inter <= 0 or cur_inter > 1:
                so.inter_op_num_threads = 1
            for cfg_key in ("session.intra_op.allow_spinning", "session.inter_op.allow_spinning"):
                try:
                    so.add_session_config_entry(cfg_key, "0")
                except Exception:
                    pass
            return orig_init(self, path_or_bytes, sess_options=so, *args, **kwargs)

        ort.InferenceSession.__init__ = _guarded_init  # type: ignore[method-assign]
        _ORT_PATCHED = True
        return True
    except Exception:
        return False


def _cap_opencv_threads(num_threads: int) -> None:
    try:
        import cv2  # type: ignore

        cv2.setNumThreads(max(1, int(num_threads)))
    except Exception:
        pass


def recommended_num_threads(default_cap: int = 6) -> int:
    """Return a conservative CPU thread budget (~25% of logical cores, capped)."""
    raw = os.environ.get("LJ_CPU_THREADS", "").strip()
    if raw.isdigit() and int(raw) >= 1:
        return int(raw)
    logical = os.cpu_count() or 4
    return max(2, min(default_cap, logical // 4))


def recommended_ocr_threads(default_cap: int = 4) -> int:
    """Return ONNX intra-op thread count for RapidOCR (fast without spin-wait thrashing)."""
    raw = os.environ.get("LJ_OCR_THREADS", "").strip()
    if raw.isdigit() and int(raw) >= 1:
        return int(raw)
    logical = os.cpu_count() or 4
    return max(2, min(default_cap, logical // 6))


def available_memory_mb() -> int:
    """Estimate available physical memory, without requiring a native extension."""
    try:
        if sys.platform == "win32":
            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
                    (name, ctypes.c_uint64) for name in (
                        "total_phys", "avail_phys", "total_page", "avail_page",
                        "total_virtual", "avail_virtual", "avail_extended")]
            state = MemoryStatus()
            state.length = ctypes.sizeof(state)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
                return state.avail_phys // 1048576
        elif sys.platform.startswith("linux"):
            with open("/proc/meminfo", encoding="ascii") as source:
                for line in source:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) // 1024
        elif sys.platform == "darwin":
            stats = subprocess.check_output(["vm_stat"], text=True, timeout=2)
            page = re.search(r"page size of (\d+) bytes", stats)
            size = int(page[1]) if page else int(subprocess.check_output(
                ["sysctl", "-n", "hw.pagesize"], text=True, timeout=2))
            counts = re.findall(r"(?m)^Pages (?:free|inactive|speculative):\s+(\d+)", stats)
            if counts:
                return sum(map(int, counts)) * size // 1048576
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        pass
    return 4096


def _worker_override(name: str) -> int:
    try:
        return max(0, int(os.environ.get(name, "")))
    except ValueError:
        return 0


def recommended_pdf_workers(default_cap: int = 4) -> int:
    return _worker_override("LJ_PDF_WORKERS") or max(
        1, min(default_cap, (os.cpu_count() or 1) // 4, max(1, available_memory_mb() // 2048)))


def recommended_io_workers(default_cap: int = 16) -> int:
    return _worker_override("LJ_IO_WORKERS") or max(
        4, min(default_cap, (os.cpu_count() or 1) * 2, max(4, available_memory_mb() // 512)))


def pdf_pool_options(workers: int) -> dict:
    """Share spawn/recycling policy between PDF batch entry points."""
    from multiprocessing import get_context

    options = dict(max_workers=min(workers, 61) if os.name == "nt" else workers,
                   mp_context=get_context("spawn"), initializer=apply_cpu_guard)
    if sys.version_info >= (3, 11):
        options["max_tasks_per_child"] = 20
    return options


def _set_windows_below_normal_priority() -> bool:
    if os.name != "nt":
        return False
    try:
        BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.SetPriorityClass.restype = ctypes.c_int
        return bool(kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS))
    except Exception:
        return False


def _apply_windows_cpu_hard_cap(max_cpu_pct: int) -> bool:
    """Attach current process tree to a Windows Job Object with a hard CPU % cap."""
    global _WIN_JOB_HANDLE
    if os.name != "nt" or max_cpu_pct <= 0 or max_cpu_pct >= 100:
        return False
    if _WIN_JOB_HANDLE is not None:
        return True
    try:
        JOB_OBJECT_CPU_RATE_CONTROL_ENABLE = 0x1
        JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP = 0x4
        JobObjectCpuRateControlInformation = 15

        class _RateUnion(ctypes.Union):
            _fields_ = [
                ("CpuRate", ctypes.c_uint32),
                ("Weight", ctypes.c_uint32),
            ]

        class JOBOBJECT_CPU_RATE_CONTROL_INFORMATION(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [
                ("ControlFlags", ctypes.c_uint32),
                ("u", _RateUnion),
            ]

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        kernel32.SetInformationJobObject.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        kernel32.SetInformationJobObject.restype = ctypes.c_int
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        kernel32.AssignProcessToJobObject.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

        h_job = kernel32.CreateJobObjectW(None, None)
        if not h_job:
            return False

        info = JOBOBJECT_CPU_RATE_CONTROL_INFORMATION()
        info.ControlFlags = JOB_OBJECT_CPU_RATE_CONTROL_ENABLE | JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP
        # CpuRate is in units of 0.01% (e.g., 5000 = 50.00%, valid range 1..10000)
        info.CpuRate = max(100, min(9900, int(max_cpu_pct) * 100))

        ok_set = kernel32.SetInformationJobObject(
            h_job,
            JobObjectCpuRateControlInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok_set:
            kernel32.CloseHandle(h_job)
            return False

        ok_assign = kernel32.AssignProcessToJobObject(h_job, kernel32.GetCurrentProcess())
        if not ok_assign:
            kernel32.CloseHandle(h_job)
            return False

        # Keep handle alive for process lifetime so kernel enforces the rate cap.
        _WIN_JOB_HANDLE = int(h_job)
        return True
    except Exception:
        return False


def apply_cpu_guard(
    max_cpu_pct: int | None = None,
    num_threads: int | None = None,
    below_normal: bool = True,
) -> dict[str, Any]:
    """Apply process-level thread limits, lower priority, and Windows hard CPU cap."""
    global _GUARD_APPLIED
    with _GUARD_LOCK:
        t_budget = num_threads if (num_threads and num_threads > 0) else recommended_num_threads()
        if max_cpu_pct is None:
            env_cap = os.environ.get("LJ_MAX_CPU_PCT", "").strip()
            max_cpu_pct = int(env_cap) if env_cap.isdigit() else 50

        t_str = str(t_budget)
        for var in (
            "OMP_NUM_THREADS",
            "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS",
            "VECLIB_MAXIMUM_THREADS",
            "NUMEXPR_NUM_THREADS",
            "BLIS_NUM_THREADS",
            "TORCH_NUM_THREADS",
            "ORT_NUM_THREADS",
        ):
            os.environ.setdefault(var, t_str)
        os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")
        os.environ.setdefault("KMP_BLOCKTIME", "0")
        os.environ.setdefault("OPENCV_FOR_THREADS_NUM", t_str)

        ort_ok = _patch_onnxruntime_sessions(recommended_ocr_threads())

        prio_ok = False
        job_ok = False
        if not _GUARD_APPLIED:
            if below_normal:
                if os.name == "nt":
                    prio_ok = _set_windows_below_normal_priority()
                else:
                    try:
                        os.nice(10)
                        prio_ok = True
                    except Exception:
                        prio_ok = False
            if os.name == "nt" and max_cpu_pct > 0:
                job_ok = _apply_windows_cpu_hard_cap(max_cpu_pct)
            _GUARD_APPLIED = True
        else:
            job_ok = _WIN_JOB_HANDLE is not None

        return {
            "num_threads": t_budget,
            "ocr_threads": recommended_ocr_threads(),
            "max_cpu_pct": max_cpu_pct,
            "below_normal_applied": prio_ok,
            "win_job_cap_applied": job_ok,
            "ort_patched": ort_ok,
        }


def get_shared_rapidocr():
    """Return a single thread-capped RapidOCR instance (never spawns N x 3 x 32 ONNX threads)."""
    global _RAPIDOCR_SINGLETON, _RAPIDOCR_INITIALIZED
    if _RAPIDOCR_INITIALIZED:
        return _RAPIDOCR_SINGLETON
    with _OCR_INIT_LOCK:
        if _RAPIDOCR_INITIALIZED:
            return _RAPIDOCR_SINGLETON
        apply_cpu_guard()
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore

            threads = recommended_ocr_threads()
            _cap_opencv_threads(threads)
            _RAPIDOCR_SINGLETON = RapidOCR(
                intra_op_num_threads=threads,
                inter_op_num_threads=1,
            )
        except Exception:
            _RAPIDOCR_SINGLETON = None
        _RAPIDOCR_INITIALIZED = True
        return _RAPIDOCR_SINGLETON
