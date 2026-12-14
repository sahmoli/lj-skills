"""Compatibility entry point for _lj.ledger."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.ledger import compute_canonical_ledger_hash, validate_ledger, main

if __name__ == "__main__":
    raise SystemExit(main())
