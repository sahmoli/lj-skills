"""Legacy command. The active implementation lives in lj-search."""
from pathlib import Path
import runpy
import sys

target = Path(__file__).resolve().parents[2] / "lj-search/scripts/ingest_local.py"
sys.path.insert(0, str(target.parent))
globals().update(runpy.run_path(str(target), run_name=__name__))
