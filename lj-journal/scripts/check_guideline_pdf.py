#!/usr/bin/env python3
"""Check a publisher PDF against an independently supplied acquisition receipt."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.store import atomic_write


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--journal", required=True)
    ap.add_argument("--source-url", required=True)
    ap.add_argument("--publisher-host", help="Independently approved hostname, exact HTTPS match")
    ap.add_argument("--sha256", help="Expected original digest from the trusted download")
    ap.add_argument("--retrieved-date", help="Actual acquisition date (YYYY-MM-DD)")
    ap.add_argument("--max-age-days", type=int, default=180)
    ap.add_argument("--json-out", type=Path)
    args = ap.parse_args(argv)
    try:
        raw = args.pdf.read_bytes()
        url = urlsplit(args.source_url)
        valid_host = bool(args.publisher_host and url.scheme == "https"
                          and url.hostname == args.publisher_host.lower() and not url.username
                          and not url.password and url.port in (None, 443))
        day = dt.date.fromisoformat(args.retrieved_date) if args.retrieved_date else None
    except (OSError, ValueError):
        print("Invalid file, date or URL", file=sys.stderr)
        return 2
    digest = hashlib.sha256(raw).hexdigest()
    if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-8192:]:
        return 1
    try:
        import pymupdf
    except ImportError:
        print("PDF inspection requires PyMuPDF", file=sys.stderr)
        return 12
    try:
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            if doc.is_repaired or doc.needs_pass or not len(doc):
                return 1
            for page in doc:
                if page.rect.is_empty:
                    return 1
    except (RuntimeError, ValueError):
        return 1
    age = (dt.date.today() - day).days if day else None
    fresh = age is not None and 0 <= age <= args.max_age_days
    pinned = bool(args.sha256 and digest == args.sha256.lower())
    ok = fresh and valid_host and pinned
    result = {
        "schema_version": "lj-guideline-pdf-receipt/v4", "journal": args.journal,
        "bytes": len(raw), "sha256": digest, "publisher_host": url.hostname,
        "retrieved_date": args.retrieved_date, "age_days": age, "stale": not fresh,
        "host_matched": valid_host, "digest_matched": pinned,
        "confidence": "pinned_pdf" if ok else "needs_review",
        "journal_and_current_rules": "not_assessed",
    }
    report = json.dumps(result, ensure_ascii=False, indent=2)
    if args.json_out:
        try:
            atomic_write(args.json_out, report + "\n", "missing")
        except RuntimeError:
            return 49
    print(report)
    return 0 if ok else 11


if __name__ == "__main__":
    raise SystemExit(main())
