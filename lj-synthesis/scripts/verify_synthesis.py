#!/usr/bin/env python3
"""Deterministic truthfulness, privacy, CAS & human-lock verifier for `lj-synthesis` (v3.0).

Portable across standalone project folders (`plain`) and Obsidian-style vaults (`obsidian-hub`):
  1. Cleanroom & privacy firewall: blocks writing syntheses inside `20_wiki/`; enforces
     `privacy: private` -> `30_work/life/` when inside a Hub vault.
  2. Human authorship lock + SHA-256 optimistic CAS (`exit 49` on 409 Conflict): preserves
     `## 我的直觉、困惑与主线草稿 (Author Lock)` or `## 我的判断 (My Take)` byte-for-byte.
  3. Multi-format source anchor verification:
     - PDF wikilinks `[[.../<slug>.pdf#page=K&selection=...&color=...\\|...]]` -> PDF exists,
       `1 <= K <= page_count`, valid PDF++ `selection` / `rect` / `search` syntax, and exact
       `PDF.js` text-layer bounds when `--pdfjs-dump` / `--verify-pdfjs` is supplied.
     - Standard Markdown PDF links `[label](rel.pdf#page=K)` -> PDF exists & `1 <= K <= page_count`.
     - JATS / Markdown wikilinks -> target `.md` exists; rejects fake `#Page K` headings on PDFs.
     - `obsidian://open?...` URIs -> enforces `%23page%3D` percent-encoding.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from pdf_highlight import dump_pdfjs_pages, parse_pdf_plus_anchor, verify_selection_bounds  # noqa: E402
from workbench import detect_workbench  # noqa: E402

LOCK_PATTERNS = (
    r"(## 我的直觉、困惑与主线草稿 \(Author Lock\)\n[\s\S]*?)(?=\n## |\n---\n|\Z)",
    r"(## 我的判断 \(My Take\)\n[\s\S]*?)(?=\n## |\n---\n|\Z)",
    r"(## My Take\n[\s\S]*?)(?=\n## |\n---\n|\Z)",
)

WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\]|#\\]+)(?:#([^\]|\\]+))?(?:\\?\|[^\]]*)?\]\]")
MD_PDF_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s#]+\.pdf)(?:#([^)\s]+))?\)")


from file_cas import atomic_write, render_revision


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def default_vault_root(target: Path) -> Path:
    return detect_workbench(target, profile="auto")["vault_root"]


def extract_frontmatter(text: str) -> dict[str, str]:
    norm = text.replace("\r\n", "\n").lstrip("\ufeff")
    m = re.match(r"^---\n([\s\S]*?)\n---\n", norm)
    if not m:
        return {}
    out: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def extract_lock_section(text: str) -> tuple[str | None, str | None]:
    norm = text.replace("\r\n", "\n")
    for pat in LOCK_PATTERNS:
        m = re.search(pat, norm)
        if m:
            return pat, m.group(1)
    return None, None


def splice_lock_section(draft_text: str, original_lock: str) -> str:
    norm = draft_text.replace("\r\n", "\n")
    for pat in LOCK_PATTERNS:
        if re.search(pat, norm):
            return re.sub(pat, lambda _: original_lock, norm, count=1)
    m_h2 = re.search(r"(?m)^##\s+", norm)
    if m_h2:
        return norm[: m_h2.start()] + original_lock + "\n\n" + norm[m_h2.start() :]
    return norm.rstrip() + "\n\n" + original_lock + "\n"


def get_pdf_page_count(pdf_path: Path) -> int | None:
    try:
        import pymupdf  # type: ignore

        doc = pymupdf.open(pdf_path)
        n = len(doc)
        doc.close()
        return n
    except Exception:
        pass
    try:
        import pypdf  # type: ignore

        return len(pypdf.PdfReader(str(pdf_path)).pages)
    except Exception:
        pass
    companion_md = pdf_path.with_suffix(".md")
    if companion_md.exists():
        try:
            head = companion_md.read_text(encoding="utf-8", errors="replace")[:2048]
            m = re.search(r"^page_count:\s*(\d+)\s*$", head, re.M)
            if m:
                return int(m.group(1))
        except Exception:
            pass
    return None


def normalize_ws(s: str) -> str:
    return re.sub(r"[\s\u00ad\xad\-–—_*`>]+", "", s.lower())


def verify_content(
    text: str,
    target_path: Path,
    vault_root: Path,
    check_quotes: bool = False,
    pdfjs_dump: dict[str, dict[str, Any]] | None = None,
    allow_missing_changelog: bool = False,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    norm = text.replace("\r\n", "\n")
    fm = extract_frontmatter(norm)

    if not fm:
        errors.append("Missing YAML frontmatter (`--- ... ---`).")
    else:
        for req_key in ("provenance", "privacy", "updated"):
            if not fm.get(req_key):
                errors.append(f"Missing required frontmatter key: `{req_key}`.")

    is_hub_vault = (vault_root / "20_wiki").is_dir() and (vault_root / "30_work").is_dir()
    try:
        rel_target = target_path.resolve().relative_to(vault_root.resolve()).as_posix()
    except ValueError:
        rel_target = target_path.as_posix()

    if "/20_wiki/" in f"/{rel_target}":
        errors.append(f"Cleanroom violation: synthesis dossier cannot live inside `20_wiki/` ({rel_target}).")

    privacy = fm.get("privacy", "")
    if is_hub_vault and privacy == "private" and not rel_target.startswith("30_work/life/"):
        errors.append(f"Privacy violation: `privacy: private` synthesis in Hub vault MUST reside under `30_work/life/`, got `{rel_target}`.")

    _, lock_txt = extract_lock_section(norm)
    if lock_txt is None:
        errors.append("Missing mandatory human-lock section (`## 我的直觉、困惑与主线草稿 (Author Lock)` or `## 我的判断 (My Take)`).")
    if not allow_missing_changelog and not re.search(r"^## Changelog\b", norm, re.M):
        errors.append("Missing mandatory `## Changelog` section.")

    page_count_cache: dict[str, int | None] = {}

    def cached_pages(pdf_file: Path) -> int | None:
        key = str(pdf_file)
        if key not in page_count_cache:
            page_count_cache[key] = get_pdf_page_count(pdf_file)
        return page_count_cache[key]

    for m_uri in re.finditer(r"obsidian://open\?[^\s)\]>\"']+", norm):
        uri = m_uri.group(0)
        if "#page=" in uri:
            errors.append(f"Unencoded `#page=` in Obsidian URI: `{uri}` -> use `%23page%3D`.")
        parsed = urllib.parse.urlparse(uri)
        qs = urllib.parse.parse_qs(parsed.query)
        if "file" in qs:
            raw_file = urllib.parse.unquote(qs["file"][0])
            file_part, _, frag = raw_file.partition("#")
            cand = vault_root / file_part
            if not cand.exists() and not cand.with_suffix(".md").exists():
                errors.append(f"Obsidian URI target does not exist: `{file_part}`.")
            if frag:
                info = parse_pdf_plus_anchor(frag)
                if info.get("page") is not None:
                    pno = info["page"]
                    pc = cached_pages(cand)
                    if pc is not None and (pno < 1 or pno > pc):
                        errors.append(f"Obsidian URI page out of range: `{file_part}#page={pno}` (page_count={pc}).")

    stripped_code = re.sub(r"```[\s\S]*?```", "", norm)
    stripped_code = re.sub(r"`[^`\n]+`", "", stripped_code)

    checked_pdf_links = 0
    checked_md_links = 0
    checked_selections = 0
    checked_rects = 0

    def check_pdf_ref(raw_rel: str, anchor: str) -> None:
        nonlocal checked_pdf_links, checked_selections, checked_rects
        norm_rel = raw_rel.replace("\\", "/")
        pdf_file = vault_root / norm_rel
        if not pdf_file.exists():
            errors.append(f"Broken PDF link: `{raw_rel}` not found under `{vault_root}`.")
            return
        checked_pdf_links += 1
        if not anchor:
            warnings.append(f"PDF link `{raw_rel}` has no `#page=K` locator.")
            return

        info = parse_pdf_plus_anchor(anchor)
        if not info.get("ok"):
            errors.append(f"Invalid PDF++ anchor `#{anchor}` on `{raw_rel}`: {'; '.join(info.get('errors') or [])}")
            return

        pno = info["page"]
        pc = cached_pages(pdf_file)
        if pc is not None and (pno < 1 or pno > pc):
            errors.append(f"PDF page out of bounds: `{raw_rel}#page={pno}` (total pages={pc}).")
            return

        if info["kind"] in ("selection", "rect"):
            page_items: list[str] | None = None
            if pdfjs_dump is not None and info["kind"] == "selection":
                pobj = pdfjs_dump.get(norm_rel, {}).get(str(pno))
                if isinstance(pobj, dict) and "items" in pobj:
                    page_items = pobj["items"]
            ok_bounds, b_errs, _ = verify_selection_bounds(info, page_items=page_items)
            if not ok_bounds:
                errors.append(f"PDF++ coordinate error in `{raw_rel}#{anchor}`: {'; '.join(b_errs)}")
            elif info["kind"] == "selection":
                checked_selections += 1
            else:
                checked_rects += 1

    for m_wl in WIKILINK_RE.finditer(stripped_code):
        raw_rel = m_wl.group(1).strip()
        anchor = (m_wl.group(2) or "").strip()
        if raw_rel.startswith(("<", "example")) or "example.pdf" in raw_rel:
            continue
        if raw_rel.lower().endswith(".pdf"):
            check_pdf_ref(raw_rel, anchor)
        else:
            md_file = vault_root / (raw_rel if raw_rel.lower().endswith(".md") else f"{raw_rel}.md")
            if not md_file.exists():
                errors.append(f"Broken Markdown wikilink: `{raw_rel}` not found at `{md_file}`.")
                continue
            checked_md_links += 1
            if anchor and re.match(r"^page\s+\d+$", anchor, re.I):
                errors.append(f"Broken `.md` heading anchor `[[{raw_rel}#{anchor}]]`: link to `.pdf#page=K` instead.")

    for m_ml in MD_PDF_LINK_RE.finditer(stripped_code):
        raw_rel = m_ml.group(1).strip()
        anchor = (m_ml.group(2) or "").strip()
        if raw_rel.startswith(("http://", "https://", "file://", "example")) or "example.pdf" in raw_rel:
            continue
        check_pdf_ref(raw_rel, anchor)

    checked_quotes = 0
    if check_quotes:
        for directive in re.finditer(r"<!--\s*quote-check\s*:(.*?)(?:-->|\Z)", norm, re.S):
            m_q = re.fullmatch(r"\s*([^|#\s]+)#(p|sec)=([^|\s]+)\s*\|\s*(.*?)\s*", directive[1], re.S)
            if not m_q or not normalize_ws(m_q[4]).strip("- "):
                errors.append("Malformed quote-check: require source, page or section, and quotation.")
                continue
            q_rel, kind, locator, q_snip = m_q.groups()
            q_file = (vault_root / q_rel).resolve()
            if not q_file.is_relative_to(vault_root.resolve()):
                errors.append("Quote-check source outside vault.")
                continue
            if not q_file.exists():
                errors.append(f"Quote-check source file missing: `{q_rel}`.")
                continue
            src_txt = q_file.read_text(encoding="utf-8", errors="replace")
            if kind == "p":
                pno = int(locator) if locator.isascii() and locator.isdigit() and len(locator) <= 8 else 0
                m_sec = re.search(rf"<!-- pdf-p{pno:04d} -->([\s\S]*?)(?=<!-- pdf-p\d{{4}} -->|## Page \d+|\Z)", src_txt)
                if pno < 1 or m_sec is None:
                    errors.append(f"unverified_page: {q_rel}#p={pno}")
                    continue
                haystack = m_sec.group(1)
            else:
                section = re.search(r"<!--\s*jats-sec:" + re.escape(locator) + r"\s*-->([\s\S]*?)(?=<!--\s*jats-sec:|\Z)", src_txt)
                if not section:
                    errors.append(f"unverified_section: {q_rel}#sec={locator}")
                    continue
                haystack = section[1]
            checked_quotes += 1
            if normalize_ws(q_snip) not in normalize_ws(haystack):
                errors.append(f"Quote mismatch in `{q_rel}`: snippet `{q_snip[:60]}...` not found.")

    return {
        "ok": len(errors) == 0,
        "target": str(target_path),
        "sha256": sha256_bytes(text.encode("utf-8")),
        "checked_pdf_links": checked_pdf_links,
        "checked_selections": checked_selections,
        "checked_rects": checked_rects,
        "checked_md_links": checked_md_links,
        "checked_quotes": checked_quotes,
        "errors": errors,
        "warnings": warnings,
    }


def _collect_pdf_pages_from_text(text: str) -> dict[str, list[int]]:
    pages: dict[str, list[int]] = {}
    for m in WIKILINK_RE.finditer(text):
        rel = m.group(1).strip().replace("\\", "/")
        anch = (m.group(2) or "").strip()
        if rel.lower().endswith(".pdf") and anch:
            info = parse_pdf_plus_anchor(anch)
            if info.get("kind") == "selection" and info.get("page"):
                pages.setdefault(rel, []).append(int(info["page"]))
    return pages


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify & atomically write synthesis dossiers with CAS + Human Lock + PDF++.")
    ap.add_argument("dossier", nargs="?", type=Path, help="Existing synthesis/dossier .md to verify")
    ap.add_argument("--hub-root", type=Path, default=None, help="Vault/workspace root for relative link checks")
    ap.add_argument("--write-from", type=Path, help="Draft file to validate and atomically write to --target")
    ap.add_argument("--target", type=Path, help="Destination synthesis .md for --write-from")
    ap.add_argument("--expected-sha256", default="", help="Expected SHA-256 of existing --target (409 CAS guard)")
    ap.add_argument("--preserve-lock", action="store_true", help="Automatically splice existing human lock section into draft")
    ap.add_argument("--check-quotes", action="store_true", help="Verify `<!-- quote-check: ... -->` snippets against .md")
    ap.add_argument("--pdfjs-dump", type=Path, default=None, help="Cached PDF.js page dump JSON to verify selection bounds")
    ap.add_argument("--verify-pdfjs", action="store_true", help="Query Obsidian CLI to verify live PDF.js selection bounds")
    ap.add_argument("--claims-dir", type=Path, default=None, help="Optional v4.0 `claims/` directory to validate via validate_claims.py")
    ap.add_argument("--strict-claim-status", action="store_true", help="Restrict claim `status` strictly to `supported | contested | underdetermined`")
    ap.add_argument("--allow-missing-changelog", action="store_true", help="Allow legacy dossiers without ## Changelog during read-only audit")
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON result")
    args = ap.parse_args(argv)

    def run_claims_gate(vroot: Path, res_obj: dict[str, Any]) -> None:
        if not args.claims_dir:
            return
        if str(SCRIPT_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPT_DIR))
        from validate_claims import validate_claims_dir  # noqa: E402

        c_report = validate_claims_dir(
            args.claims_dir.resolve(),
            vault_root=vroot,
            strict_status=args.strict_claim_status,
        )
        res_obj["claims"] = c_report
        if not c_report["ok"]:
            res_obj["ok"] = False
            for e in c_report.get("errors", []):
                res_obj["errors"].append(f"[claims] {e}")
            for r in c_report.get("results", []):
                if not r["ok"]:
                    for e in r.get("errors", []):
                        res_obj["errors"].append(f"[claims:{Path(r['file']).name}] {e}")
            if c_report.get("base") and not c_report["base"]["ok"]:
                for e in c_report["base"].get("errors", []):
                    res_obj["errors"].append(f"[claims.base] {e}")

    def load_dump(text: str, vroot: Path) -> dict[str, dict[str, Any]] | None:
        if args.pdfjs_dump and args.pdfjs_dump.is_file():
            return json.loads(args.pdfjs_dump.read_text(encoding="utf-8-sig"))
        if args.verify_pdfjs:
            needed = _collect_pdf_pages_from_text(text)
            return dump_pdfjs_pages(vroot, needed) if needed else {}
        return None

    if args.write_from:
        if not args.target:
            ap.error("--write-from requires --target")
        draft_text = args.write_from.read_text(encoding="utf-8")
        target = args.target.resolve()
        vroot = args.hub_root.resolve() if args.hub_root else default_vault_root(target)

        original = b""
        disk_sha = "missing"
        if target.exists():
            original = target.read_bytes()
            disk_sha = sha256_bytes(original)
            if args.expected_sha256 and args.expected_sha256.lower() != disk_sha.lower():
                msg = {"ok": False, "status": 409, "error": f"CAS 409 Conflict: `{target}` changed on disk."}
                print(json.dumps(msg, ensure_ascii=False) if args.json else msg["error"], file=sys.stderr)
                return 49

            orig_text = original.decode("utf-8-sig")
            _, orig_lock = extract_lock_section(orig_text)
            if orig_lock is not None:
                if args.preserve_lock:
                    draft_text = splice_lock_section(draft_text, orig_lock)
                    if orig_lock not in draft_text.replace("\r\n", "\n"):
                        print("FAIL: failed to preserve original human lock bytes.", file=sys.stderr)
                        return 43
                else:
                    _, new_lock = extract_lock_section(draft_text)
                    if new_lock != orig_lock:
                        msg = {"ok": False, "status": 403, "error": "Human Authorship Lock violation: lock block differs. Pass --preserve-lock."}
                        print(json.dumps(msg, ensure_ascii=False) if args.json else msg["error"], file=sys.stderr)
                        return 43

        if args.expected_sha256 and args.expected_sha256.lower() != disk_sha:
            print("CAS 409 Conflict: target no longer matches snapshot", file=sys.stderr)
            return 49
        dump = load_dump(draft_text, vroot)
        res = verify_content(draft_text, target, vroot, check_quotes=args.check_quotes, pdfjs_dump=dump)
        run_claims_gate(vroot, res)
        if not res["ok"]:
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else "\n".join(["[FAIL]"] + res["errors"]), file=sys.stderr)
            return 1

        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            digest = atomic_write(target, render_revision(original, draft_text), disk_sha)
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 49
        res["written"] = True
        res["sha256"] = digest
        print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else f"[OK] Wrote & verified {target} (sha256={res['sha256'][:12]})")
        return 0

    if not args.dossier:
        ap.error("Provide <dossier.md> or --write-from <draft.md> --target <dossier.md>")

    target = args.dossier.resolve()
    vroot = args.hub_root.resolve() if args.hub_root else default_vault_root(target)
    text = target.read_text(encoding="utf-8")
    dump = load_dump(text, vroot)
    res = verify_content(
        text,
        target,
        vroot,
        check_quotes=args.check_quotes,
        pdfjs_dump=dump,
        allow_missing_changelog=args.allow_missing_changelog,
    )
    run_claims_gate(vroot, res)
    print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else ("[OK] " + str(target) if res["ok"] else "\n".join(["[FAIL]"] + res["errors"])))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
