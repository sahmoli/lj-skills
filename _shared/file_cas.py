"""Compatibility imports for pre-core scripts and callers."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _lj.store import (atomic_write, digest_or_missing, render_revision,  # noqa: E402, F401
                       sha256_file, snapshot, write_revision, writer_lock)
