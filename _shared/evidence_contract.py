"""Compatibility entry point for _lj.evidence_contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _lj.evidence_contract import canonical_ledger_hash, checks, input_digests, read_checks, sha256_file
