"""Compatibility entry point for _lj.audit_handoff."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.audit_handoff import audit, compare_outputs, inventory, main

if __name__ == "__main__":
    raise SystemExit(main())
