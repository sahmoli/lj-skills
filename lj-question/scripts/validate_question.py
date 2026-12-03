#!/usr/bin/env python3
"""Unified dispatcher for `lj-question v4.0` output validators (`pool` | `select` | `dig` | `constraint`)."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
MODE_SCRIPTS = {
    "pool": "validate_pool.py",
    "select": "validate_select.py",
    "dig": "validate_dig.py",
    "constraint": "validate_constraint.py",
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate saved lj-question artifacts by mode.")
    ap.add_argument("artifact", type=Path, help="Path to Markdown question artifact")
    ap.add_argument("--mode", choices=tuple(MODE_SCRIPTS), required=True, help="Validation mode")
    args = ap.parse_args(argv)

    target_script = SCRIPT_DIR / MODE_SCRIPTS[args.mode]
    proc = subprocess.run([sys.executable, str(target_script), str(args.artifact)], check=False)
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
