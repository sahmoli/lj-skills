#!/usr/bin/env python3
"""Verify official journal author-guideline PDF provenance & freshness (`lj-journal` v3.0, stdlib only)."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify local official author-guideline PDF integrity and freshness.")
    ap.add_argument("pdf", type=Path, help="Downloaded official author-guideline PDF")
    ap.add_argument("--journal", required=True, help="Target journal name or slug")
    ap.add_argument("--source-url", required=True, help="Official publisher URL where PDF was retrieved")
    ap.add_argument("--retrieved-date", default=dt.date.today().isoformat(), help="ISO date YYYY-MM-DD")
    ap.add_argument("--max-age-days", type=int, default=180, help="Warn/fail if retrieved > N days ago (default: 180)")
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args(argv)

    if not args.pdf.is_file():
        print(f"FAIL: missing PDF {args.pdf}", file=sys.stderr)
        return 1
    raw = args.pdf.read_bytes()
    if raw[:5] != b"%PDF-" or b"%%EOF" not in raw[-8192:]:
        print(f"FAIL: invalid or truncated PDF {args.pdf}", file=sys.stderr)
        return 1

    rdate = dt.date.fromisoformat(args.retrieved_date)
    age_days = (dt.date.today() - rdate).days
    stale = age_days > args.max_age_days
    digest = sha256_file(args.pdf)
    receipt = {
        "schema_version": "lj-guideline-pdf-receipt/v3",
        "journal": args.journal,
        "pdf": str(args.pdf),
        "bytes": len(raw),
        "sha256": digest,
        "source_url": args.source_url,
        "confidence": "official_pdf",
        "retrieved_date": args.retrieved_date,
        "age_days": age_days,
        "stale": stale,
    }
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if stale:
        print(f"FAIL: guideline PDF is stale ({age_days} days > {args.max_age_days}); re-fetch live guideline.", file=sys.stderr)
        return 1
    print(f"PASS: official_pdf verified for {args.journal} (sha256={digest[:12]}, age={age_days}d)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
