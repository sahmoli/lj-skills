#!/usr/bin/env python3
"""Public web-page Markdown acquirer (`lj-fetch`, Python stdlib only).

Acquires non-PDF public essays, scholar interviews, policy briefings, and NGO/government web
pages (`kind == "web"` or explicit `--url`) as clean YAML-frontmattered Markdown into
`$LJ_CORPUS_DIR/../web/` (or `--out-dir`) plus `_provenance.jsonl`.

Uses official DeepSeek Fetch API (`POST /v1/tools/fetch`, ¥5 / 1,000 calls) when
`DEEPSEEK_API_KEY` is set, with graceful local `defuddle` CLI fallback when no key is set.

Non-Negotiable Boundaries:
  - Strictly public non-PDF web pages ONLY: explicitly refuses `.pdf` URLs (route PDFs to
    `fetch_oa.py` + `verify_pdf.py` to preserve binary verification & `<!-- pdf-pNNNN -->` anchors).
  - Enforces Privacy Gate 0 (`--privacy private` blocked) and forbidden piracy domain blocklist.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SCRIPT_DIR), str(SHARED_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, str(SHARED_DIR))

from corpus_schema import append_provenance, sha256_bytes, slugify_paper  # noqa: E402
from deepseek_tools import deepseek_fetch, has_deepseek_api_key, is_forbidden_url  # noqa: E402


def default_web_dir() -> str:
    env_papers = os.environ.get("LJ_PAPERS_DIR", "").strip()
    if env_papers:
        p = Path(env_papers)
        if p.name.lower() == "papers":
            return str(p.parent / "web")
    return str(Path.cwd() / "web")


def _is_pdf_url(url: str) -> bool:
    low = (url or "").lower().split("?", 1)[0]
    return low.endswith(".pdf") or "/pdfdirect/" in low or "/bitstreams/" in low


def _fetch_via_defuddle(url: str, timeout: int = 40) -> tuple[bool, str, str, str]:
    defuddle_bin = shutil.which("defuddle") or shutil.which("defuddle.cmd")
    if not defuddle_bin:
        return False, "", "", "defuddle CLI not found"
    try:
        proc = subprocess.run(
            [defuddle_bin, "parse", url, "--md"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        txt = (proc.stdout or "").strip()
        if proc.returncode == 0 and len(txt) >= 80:
            title_m = re.search(r"^#\s+(.+)$", txt, re.M)
            return True, (title_m.group(1).strip() if title_m else ""), txt, ""
        return False, "", "", (proc.stderr or f"exit={proc.returncode}")[:200]
    except Exception as exc:
        return False, "", "", str(exc)[:200]


def fetch_web_item(
    *,
    url: str,
    out_dir: Path,
    slug: str = "",
    title_hint: str = "",
    authors_year: str = "",
    year: int | None = None,
    backend: str = "auto",
    overwrite: bool = False,
    timeout: int = 35,
) -> dict[str, Any]:
    clean_u = (url or "").strip()
    if not clean_u or is_forbidden_url(clean_u):
        return {"url": clean_u, "status": "blocked", "error": "forbidden or invalid URL"}
    if _is_pdf_url(clean_u):
        return {"url": clean_u, "status": "skipped_pdf", "error": "PDF URLs must use fetch_oa.py + verify_pdf.py"}

    used_backend = ""
    title = title_hint.strip()
    content = ""
    err = ""

    if backend in ("auto", "deepseek") and has_deepseek_api_key():
        res = deepseek_fetch(clean_u, timeout=timeout, retries=2)
        if res["ok"] and len((res.get("content") or "").strip()) >= 80:
            used_backend = "deepseek-fetch-api"
            title = res.get("title") or title
            content = res["content"].strip()
        else:
            err = res.get("error") or res.get("status") or "deepseek fetch failed"

    if not content and backend in ("auto", "defuddle"):
        ok_d, d_title, d_md, d_err = _fetch_via_defuddle(clean_u, timeout=timeout)
        if ok_d:
            used_backend = "defuddle-cli"
            title = d_title or title
            content = d_md
        else:
            err = err or d_err

    if not content:
        return {"url": clean_u, "status": "failed", "error": err or "no extractable Markdown content"}

    host = urllib.parse.urlparse(clean_u).netloc
    eff_slug = (slug or slugify_paper(year, host.split(".")[0] if host else "web", title or clean_u)).strip()
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / f"{eff_slug}.md"
    if md_path.exists() and not overwrite:
        return {"url": clean_u, "slug": eff_slug, "status": "skipped_exists", "path": str(md_path)}

    today = dt.date.today().isoformat()
    safe_title = (title or eff_slug).replace('"', "'")
    doc = "\n".join([
        "---",
        f'slug: "{eff_slug}"',
        "kind: web",
        f'title: "{safe_title}"',
        f'source_url: "{clean_u}"',
        f'source_host: "{host}"',
        f'authors_year: "{authors_year.replace(chr(34), chr(39))}"',
        f"fetched_via: {used_backend}",
        "licence_scope: personal-research-only",
        f"created: {today}",
        f"updated: {today}",
        "---",
        "",
        f"# {title or eff_slug}",
        "",
        f"> Source: {clean_u}  ",
        f"> Fetched via `{used_backend}` on `{today}`.",
        "",
        content,
        "",
    ])
    raw_bytes = doc.encode("utf-8")
    with tempfile.NamedTemporaryFile("wb", dir=out_dir, prefix=f".{eff_slug}-", suffix=".tmp", delete=False) as tf:
        tf.write(raw_bytes)
        tmp_name = tf.name
    os.replace(tmp_name, md_path)

    append_provenance(out_dir / "_provenance.jsonl", {
        "ts": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "slug": eff_slug,
        "kind": "web",
        "title": title or eff_slug,
        "source_url": clean_u,
        "source_api": used_backend,
        "md_file": md_path.name,
        "sha256": sha256_bytes(raw_bytes),
        "bytes": len(raw_bytes),
        "licence_scope": "personal-research-only",
        "permitted_processor": "deepseek-fetch-api" if used_backend == "deepseek-fetch-api" else "local-defuddle",
        "status": "verified-web",
    })
    return {
        "url": clean_u,
        "slug": eff_slug,
        "status": "ok",
        "backend": used_backend,
        "path": str(md_path),
        "chars": len(content),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Acquire public non-PDF web essays/interviews as clean Markdown (`lj-fetch`).")
    ap.add_argument("--url", action="append", default=[], help="Public HTTP/HTTPS URL to fetch (repeatable)")
    ap.add_argument("--manifest", default="", help="Optional lj-fetch manifest.json (processes items where kind == 'web')")
    ap.add_argument("--out-dir", default=default_web_dir(), help="Target web corpus directory (default: $LJ_PAPERS_DIR/../web or ./web)")
    ap.add_argument("--backend", choices=["auto", "deepseek", "defuddle"], default="auto", help="Fetch backend (default: auto -> deepseek if key set, else defuddle)")
    ap.add_argument("--privacy", choices=["private", "lab-internal", "public-candidate", "published"], default="lab-internal")
    ap.add_argument("--timeout", type=int, default=35, help="Per-URL timeout in seconds (default: 35)")
    ap.add_argument("--overwrite", action="store_true", help="Overwrite existing Markdown files")
    args = ap.parse_args(argv)

    if args.privacy == "private":
        ap.error("Privacy Gate 0: --privacy private forbids fetching via external cloud web fetchers.")

    tasks: list[dict[str, Any]] = []
    for u in args.url or []:
        if u.strip():
            tasks.append({"url": u.strip()})
    if args.manifest:
        raw = json.loads(Path(args.manifest).read_text(encoding="utf-8-sig"))
        rows = raw if isinstance(raw, list) else raw.get("papers", [])
        for r in rows:
            if isinstance(r, dict) and (r.get("kind") or "").lower() == "web":
                u = (r.get("known_oa_url") or r.get("source_url") or r.get("url") or "").strip()
                if u:
                    tasks.append({
                        "url": u,
                        "slug": r.get("slug") or "",
                        "title_hint": r.get("title") or "",
                        "authors_year": r.get("authors_year") or "",
                        "year": r.get("year"),
                    })

    if not tasks:
        ap.error("Provide --url <https://...> and/or --manifest <manifest.json> with kind=='web' items.")

    out_dir = Path(args.out_dir)
    results = [
        fetch_web_item(
            url=t["url"],
            out_dir=out_dir,
            slug=t.get("slug", ""),
            title_hint=t.get("title_hint", ""),
            authors_year=t.get("authors_year", ""),
            year=t.get("year"),
            backend=args.backend,
            overwrite=args.overwrite,
            timeout=args.timeout,
        )
        for t in tasks
    ]
    print(json.dumps({"out_dir": str(out_dir), "results": results}, ensure_ascii=False, indent=2))
    ok_cnt = sum(1 for r in results if r["status"] in ("ok", "skipped_exists"))
    return 0 if ok_cnt > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
