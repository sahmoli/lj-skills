"""Compile repository sources with the actual minimum-supported Python parser."""
import subprocess
import sys
from pathlib import Path


def main():
    if sys.version_info[:2] != (3, 11):
        raise SystemExit("G06 requires a Python 3.11 interpreter")
    root = Path(__file__).resolve().parents[1]
    paths = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "*.py"],
        cwd=root,
    ).decode("utf-8").split("\0")
    count = 0
    for name in filter(None, paths):
        path = root / name
        if path.is_file():
            compile(path.read_bytes(), name, "exec", dont_inherit=True)
            count += 1
    print(f"G06: {count} sources compiled under {sys.version.split()[0]}")


if __name__ == "__main__":
    main()
