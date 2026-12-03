"""Measure local corpus recall + holdings across cold, warm, and evicted caches."""
import argparse
import hashlib
import json
import math
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "lj-search/scripts/discover_sources.py"
sys.path.insert(0, str(ROOT / "_shared"))
from local_cache import cache_home


def run(scope, root, cached):
    start = time.perf_counter()
    heads = {}
    recs = scope["recall_local_all_media"](root, ["soil", "ecology", "生态", "环境"], **({"heads": heads} if cached else {}))
    scope["mark_local_holdings"](recs, None, root, **({"heads": heads} if cached else {}))
    return (time.perf_counter() - start) * 1000, hashlib.sha256(json.dumps(recs, sort_keys=True).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--runs", type=int, default=21)
    args = parser.parse_args()
    if not (args.root / "papers").is_dir():
        parser.error("expected raw root with papers/")
    datasets = {}
    for label, code in (("before", subprocess.check_output(["git", "show", "3409ed4:"+SCRIPT], cwd=ROOT)),
                        ("after", (ROOT/SCRIPT).read_bytes())):
        scope = {"__name__":"bench_search", "__file__": str(ROOT/SCRIPT)}
        exec(compile(code, SCRIPT, "exec"), scope)
        datasets[label] = scope
    samples = {key: [] for key in ("before cold", "before warm", "after cold", "after warm")}
    root = cache_home() / "benchmark"
    root.mkdir(parents=True, exist_ok=True)
    expected = None
    for i in range(args.runs):
        with tempfile.TemporaryDirectory(dir=root) as temp, patch("local_cache.cache_home", return_value=Path(temp)):
            order = ("before", "after") if i % 2 == 0 else ("after", "before")
            for label in order:
                for state in ("cold", "warm"):
                    elapsed, digest = run(datasets[label], args.root, label=="after")
                    if expected is not None and expected != digest:
                        raise SystemExit("corpus inputs or recall changed")
                    expected = digest
                    samples[f"{label} {state}"].append(elapsed)
    for key, times in samples.items():
        print(f"{key}: n={len(times)} p50={statistics.median(times):.2f}ms p95={sorted(times)[math.ceil(len(times)*.95)-1]:.2f}ms")
    print(f"projection_sha256={expected}")


if __name__ == "__main__":
    main()
