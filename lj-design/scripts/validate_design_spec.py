"""Legacy command. The active implementation lives in lj-question."""
from pathlib import Path
import runpy
import sys

target = Path(__file__).resolve().parents[2] / "lj-question/scripts/validate_design_spec.py"
sys.path.insert(0, str(target.parent))
globals().update(runpy.run_path(str(target), run_name=__name__))
