"""Offline OA probe benchmark. Use --revision to run the original implementation."""
import argparse
import hashlib
import json
import math
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "lj-search/scripts/fetch_oa.py"
TITLE = "Matched scientific evidence for ecological change"


def implementation(revision=None):
    code = (subprocess.check_output(["git", "show", f"{revision}:{SCRIPT}"], cwd=ROOT)
            if revision else (ROOT / SCRIPT).read_bytes())
    scope = {"__name__": "offline_fetch", "__file__": str(ROOT / SCRIPT)}
    exec(compile(code, SCRIPT, "exec"), scope)
    return scope


def response(url):
    host = urlsplit(url).hostname
    link = "https://example.org/paper.pdf"
    fixtures = {
        "www.ebi.ac.uk": {"resultList": {"result": [{"title": TITLE, "pubYear": "2020"}]}},
        "api.openaire.eu": {"results": [{"mainTitle": TITLE, "instances": [{"urls": [link]}]}]},
        "api.archives-ouvertes.fr": {"response": {"docs": [{"fileMain_s": link}]}},
        "api.unpaywall.org": {"doi": "10.1000/example", "title": "Another title", "oa_locations": []},
        "api.openalex.org": {"id": "W1", "title": TITLE, "results": [], "locations": []},
        "api.fatcat.wiki": {"files": []},
        "directory.doabooks.org": [],
        "archive.org": {"response": {"docs": []}},
        "api.semanticscholar.org": {"paperId": "P1", "data": []},
        "api.crossref.org": {"message": {"title": [TITLE]}},
    }
    return 200, fixtures[host], None


def replay(scope, seed, delay_ms):
    def offline(url, **kwargs):
        rng = random.Random(f"{seed}/{url}")
        time.sleep(rng.uniform(0.25, 1.75) * delay_ms / 1000)
        return response(url)
    scope["http_get_json"] = offline
    begin = time.perf_counter()
    meta, candidates = scope["discover_oa_candidates"](doi="10.1000/example", email="fixture@example.invalid")
    twins = scope["discover_title_twin_candidates"](TITLE)
    elapsed = (time.perf_counter() - begin) * 1000
    assert meta["title"] == TITLE and candidates[0]["source_api"] == "openaire-repo"
    result = json.dumps([meta, candidates, twins], sort_keys=True).encode()
    return elapsed, hashlib.sha256(result).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--revision")
    ap.add_argument("--oracle", default="3409ed4")
    ap.add_argument("--runs", type=int, default=31)
    ap.add_argument("--delay-ms", type=float, default=3.0)
    args = ap.parse_args()
    _, expected = replay(implementation(args.oracle), 0, 0)
    scope = implementation(args.revision)
    values = []
    for seed in range(args.runs):
        elapsed, result = replay(scope, seed, args.delay_ms)
        if result != expected:
            raise SystemExit(f"recall drift at seed {seed}")
        values.append(elapsed)
    print(json.dumps({"runs": len(values), "semantic_sha256": expected,
                      "p50_ms": round(statistics.median(values), 2),
                      "p95_ms": round(sorted(values)[math.ceil(len(values)*0.95)-1], 2)}))


if __name__ == "__main__":
    main()
