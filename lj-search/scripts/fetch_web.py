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
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.policy import boundary, external_args, public_json, require_external
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SCRIPT_DIR), str(SHARED_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, str(SHARED_DIR))

from corpus_schema import append_provenance, sha256_bytes, slugify_paper  # noqa: E402
from deepseek_tools import deepseek_fetch, has_deepseek_api_key, is_forbidden_url  # noqa: E402

from cpu_guard import recommended_io_workers
from file_cas import atomic_write, writer_lock
from fetch_oa import is_unsafe_or_forbidden_url, public_url_validator, redact_source_url
from transport import transport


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


def _interstitial_markdown(content):
    heading = re.sub(r"^[# >]+\s*", "", content.lstrip().split("\n", 1)[0]).lower()
    return any(heading.startswith(text) for text in (
        "just a moment", "making sure you're not a bot", "verify you are human",
        "captcha verification", "slider verification", "access denied", "滑块验证", "安全验证"))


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
    expected_sha256: str = "missing",
    timeout: int = 35,
) -> dict[str, Any]:
    clean_u = (url or "").strip()
    if not clean_u or is_forbidden_url(clean_u) or is_unsafe_or_forbidden_url(clean_u):
        return {"url": "", "status": "blocked", "error": "forbidden or invalid URL"}
    if redact_source_url(clean_u) != clean_u.split("#", 1)[0]:
        return {"url": redact_source_url(clean_u), "status": "blocked", "error": "URL contains credential fields"}
    if _is_pdf_url(clean_u):
        return {"url": clean_u, "status": "skipped_pdf", "error": "PDF URLs must use fetch_oa.py + verify_pdf.py"}

    if slug and (Path(slug).name != slug or "/" in slug or chr(92) in slug or slug in {".", ".."}):
        return {"url": clean_u, "status": "blocked", "error": "invalid slug"}
    used_backend = ""
    title = title_hint.strip()
    content = ""
    err = ""

    denied = False
    if backend in ("auto", "deepseek") and has_deepseek_api_key():
        res = deepseek_fetch(clean_u, timeout=timeout, retries=2)
        denied = res.get("http_status") in (403, 429) or _interstitial_markdown(res.get("content") or "")
        if not denied and res["ok"] and len((res.get("content") or "").strip()) >= 80:
            used_backend = "deepseek-fetch-api"
            title = res.get("title") or title
            content = res["content"].strip()
        else:
            err = res.get("error") or res.get("status") or "deepseek fetch failed"

    if not content and not denied and backend in ("auto", "defuddle") and public_url_validator(clean_u):
        ok_d, d_title, d_md, d_err = _fetch_via_defuddle(clean_u, timeout=timeout)
        if ok_d and not _interstitial_markdown(d_md):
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
    with writer_lock(md_path):
        if md_path.exists() and not overwrite:
            return {"url": clean_u, "slug": eff_slug, "status": "skipped_exists", "path": str(md_path)}
        try:
            atomic_write(md_path, raw_bytes, expected_sha256 if overwrite else "missing")
        except RuntimeError:
            return {"status": "conflict", "code": 409}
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


@boundary
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Acquire public non-PDF web essays/interviews as clean Markdown (`lj-fetch`).")
    ap.add_argument("--url", action="append", default=[], help="Public HTTP/HTTPS URL to fetch (repeatable)")
    ap.add_argument("--manifest", default="", help="Optional lj-fetch manifest.json (processes items where kind == 'web')")
    ap.add_argument("--out-dir", default=default_web_dir(), help="Target web corpus directory (default: $LJ_PAPERS_DIR/../web or ./web)")
    ap.add_argument("--backend", choices=["auto", "deepseek", "defuddle"], default="defuddle", help="Fetcher (external provider requires --allow-agent)")
    ap.add_argument("--timeout", type=int, default=35, help="Per-URL timeout in seconds (default: 35)")
    ap.add_argument("--overwrite", action="store_true", help="Replace one reviewed web extract")
    ap.add_argument("--expected-sha256", help="Digest captured at review time for --overwrite")
    ap.add_argument("--workers", type=int, default=min(6, recommended_io_workers()))
    external_args(ap, agents=True)
    args = ap.parse_args(argv)
    if args.workers < 1:
        ap.error("--workers must be positive")

    require_external(args, agent=args.backend in {"auto", "deepseek"})

    tasks: list[dict[str, Any]] = []
    for u in args.url or []:
        if u.strip():
            tasks.append({"url": u.strip()})
    if args.manifest:
        raw = public_json(Path(args.manifest).read_bytes())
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

    if args.overwrite and (len(tasks) != 1 or not re.fullmatch("[0-9a-f]{64}", args.expected_sha256 or "")):
        ap.error("--overwrite requires one destination and its reviewed --expected-sha256")
    out_dir = Path(args.out_dir)
    def fetch(t):
        if is_unsafe_or_forbidden_url(t["url"]):
            return {"url": "", "status": "blocked", "error": "forbidden or invalid URL"}
        try:
            with transport().pace(t["url"], interval=.35, timeout=args.timeout):
                return fetch_web_item(**t, out_dir=out_dir, backend=args.backend,
                                      overwrite=args.overwrite, expected_sha256=args.expected_sha256, timeout=args.timeout)
        except TimeoutError:
            return {"url": redact_source_url(t["url"]), "status": "failed", "error": "host pacing timeout"}

    with ThreadPoolExecutor(max_workers=min(args.workers, len(tasks))) as workers:
        results = list(workers.map(fetch, tasks))
    print(json.dumps({"out_dir": str(out_dir), "results": results}, ensure_ascii=False, indent=2))
    ok_cnt = sum(1 for r in results if r["status"] in ("ok", "skipped_exists"))
    if any(r["status"] == "conflict" for r in results):
        return 49
    return 0 if ok_cnt == len(results) else 11 if ok_cnt else 1


if __name__ == "__main__":
    raise SystemExit(main())
