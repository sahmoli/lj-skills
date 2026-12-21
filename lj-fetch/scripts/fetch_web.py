"""Forward the legacy capture CLI to the optional lj-capture skill."""
from pathlib import Path
import runpy
import sys


if __name__ == "__main__":
    target = Path(__file__).absolute().parents[2] / "lj-capture/scripts" / Path(__file__).name
    if not target.is_file():
        sys.exit("This command requires lj-capture. Run the installer with --optional lj-capture.")
    runpy.run_path(str(target), run_name="__main__")
