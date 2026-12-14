#!/usr/bin/env python3
"""Verify legacy dossiers. Human-authored regions and evidence upgrades have independent guards."""
from __future__ import annotations

import argparse
import hashlib
import json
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

AUTHOR_HEADING = re.compile(
    r"^ {0,3}##[ \t]+(?:我的直觉、困惑与主线草稿 \(Author Lock\)|我的判断(?: \(My Take\))?|My Take|Author Lock)[ \t]*$",
    re.I,
)

WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\]|#\\]+)(?:#([^\]|\\]+))?(?:\\?\|[^\]]*)?\]\]")
MD_PDF_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s#]+\.pdf)(?:#([^)\s]+))?\)")


from file_cas import atomic_write, render_revision
from _lj.anchors import locate
from _lj.pages import page_count as get_pdf_page_count, within


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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


def lock_spans(text: str) -> list[tuple[int, int]]:
    """Track physical lines, including thematic breaks and fenced examples, without normalizing bytes."""
    start = None
    spans = []
    fence = ""
    offset = 0
    for row in text.splitlines(keepends=True):
        line = row.rstrip("\r\n")
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}[ \t]*", line):
                fence = ""
        elif match := re.match(r"^ {0,3}(\x60{3,}|~{3,})", line):
            fence = match[1]
        elif re.match(r"^ {0,3}##(?:[ \t]|$)", line):
            if start is not None:
                spans.append((start, offset))
                start = None
            if AUTHOR_HEADING.fullmatch(line):
                start = offset
        offset += len(row)
    if start is not None:
        spans.append((start, offset))
    return spans


def author_section(text: str) -> str:
    spans = lock_spans(text)
    if len(spans) != 1:
        raise ValueError("expected one author section")
    return text[slice(*spans[0])]


def splice_lock_section(draft_text: str, original_lock: str) -> str:
    spans = lock_spans(draft_text)
    if len(spans) > 1:
        raise ValueError("ambiguous author sections")
    if spans:
        begin, end = spans[0]
        suffix = draft_text[end:]
        if suffix and not original_lock.endswith(("\n", "\r")):
            original_lock += "\n"
        return draft_text[:begin] + original_lock + suffix
    heading = re.search(r"(?m)^##[ \t]+", draft_text)
    if heading:
        pos = heading.start()
        return draft_text[:pos] + original_lock.rstrip("\r\n") + "\n\n" + draft_text[pos:]
    return draft_text.rstrip() + "\n\n" + original_lock


def managed_privacy(text: str) -> str:
    """Only an explicitly AI-authored draft may be refreshed in place."""
    meta = extract_frontmatter(text)
    if meta.get("provenance") != "ai-draft" or meta.get("privacy") not in {"private", "lab-internal", "public-candidate"}:
        raise ValueError("a draft requires local provenance and privacy")
    header = text.lstrip("\ufeff").replace("\r\n", "\n").split("\n---", 1)[0]
    for name in ("privacy", "provenance"):
        keys = re.findall(rf"(?im)^[ \t]*['\"]?{name}['\"]?[ \t]*:", header)
        if len(keys) != 1:
            raise ValueError("ambiguous metadata")
    return meta["privacy"]


def guarded_revision(original: bytes, draft: str, *, preserve: bool) -> bytes:
    """Bind the original section to the actual output bytes after line-ending conversion."""
    privacy = managed_privacy(draft)
    if not original:
        return draft.encode("utf-8")
    old = original.decode("utf-8-sig")
    if managed_privacy(old) != privacy:
        raise ValueError("a revision cannot promote or reclassify a document")
    locked = author_section(old)
    revised = render_revision(original, draft).decode("utf-8")
    if not preserve and author_section(revised).replace("\r\n", "\n") != locked.replace("\r\n", "\n"):
        raise ValueError("changed author section")
    revised = splice_lock_section(revised, locked)
    if author_section(revised) != locked:
        raise ValueError("cannot preserve exact author bytes")
    return revised.encode("utf-8")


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

    if "/20_wiki/" in f"/{target_path.resolve().as_posix().casefold()}":
        errors.append(f"Cleanroom violation: synthesis dossier cannot live inside `20_wiki/` ({rel_target}).")

    privacy = fm.get("privacy", "")
    if privacy and privacy not in {"private", "lab-internal", "public-candidate", "published"}:
        errors.append("Unknown privacy classification.")
    if is_hub_vault and rel_target.casefold().startswith("30_work/life/"):
        errors.append("Personal material is outside the research workspace.")
    if len(lock_spans(norm)) != 1:
        errors.append("Expected exactly one human lock section (Author Lock or My Take).")
    if not allow_missing_changelog and not re.search(r"^## Changelog\b", norm, re.M):
        errors.append("Missing mandatory `## Changelog` section.")

    page_count_cache: dict[str, int | None] = {}

    def cached_pages(pdf_file: Path) -> int | None:
        key = str(pdf_file)
        if key not in page_count_cache:
            page_count_cache[key] = get_pdf_page_count(pdf_file)
        return page_count_cache[key]

    stripped_code = re.sub(r"```[\s\S]*?```", "", norm)
    stripped_code = re.sub(r"`[^`\n]+`", "", stripped_code)

    checked_pdf_links = 0
    checked_md_links = 0
    checked_selections = 0
    checked_rects = 0

    def check_pdf_ref(raw_rel: str, anchor: str) -> None:
        nonlocal checked_pdf_links, checked_selections, checked_rects
        norm_rel = raw_rel.replace("\\", "/")
        try:
            pdf_file = within(vault_root, norm_rel)
        except (OSError, ValueError, RuntimeError):
            errors.append("PDF outside workspace")
            return
        if not pdf_file.exists():
            errors.append(f"Broken PDF link: `{raw_rel}` not found under `{vault_root}`.")
            return
        checked_pdf_links += 1
        if not anchor:
            errors.append(f"PDF link `{raw_rel}` has no `#page=K` locator.")
            return

        info = parse_pdf_plus_anchor(anchor)
        if not info.get("ok"):
            errors.append(f"Invalid PDF++ anchor `#{anchor}` on `{raw_rel}`: {'; '.join(info.get('errors') or [])}")
            return

        pno = info["page"]
        pc = cached_pages(pdf_file)
        if pc is None or pno < 1 or pno > pc:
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

    for m_uri in re.finditer(r"obsidian://open\?[^\s)\]>\"']+", norm):
        uri = m_uri.group(0)
        if "#page=" in uri:
            errors.append(f"Unencoded `#page=` in Obsidian URI: `{uri}` -> use `%23page%3D`.")
        parsed = urllib.parse.urlparse(uri)
        qs = urllib.parse.parse_qs(parsed.query)
        if "file" in qs:
            raw_file = urllib.parse.unquote(qs["file"][0])
            file_part, _, frag = raw_file.partition("#")
            if file_part.lower().endswith(".pdf"):
                check_pdf_ref(file_part, frag)
                continue
            try:
                cand = within(vault_root, file_part)
            except (OSError, ValueError, RuntimeError):
                errors.append("URI outside workspace")
                continue
            if not cand.exists() and not cand.with_suffix(".md").exists():
                errors.append(f"URI target does not exist: {file_part}")

    for m_wl in WIKILINK_RE.finditer(stripped_code):
        raw_rel = m_wl.group(1).strip()
        anchor = (m_wl.group(2) or "").strip()
        if raw_rel.lower().endswith(".pdf"):
            check_pdf_ref(raw_rel, anchor)
        else:
            try:
                md_file = within(vault_root, raw_rel if raw_rel.lower().endswith(".md") else f"{raw_rel}.md")
            except (OSError, ValueError, RuntimeError):
                errors.append("Markdown outside workspace")
                continue
            if not md_file.exists():
                errors.append(f"Broken Markdown wikilink: `{raw_rel}` not found at `{md_file}`.")
                continue
            checked_md_links += 1
            if anchor and re.match(r"^page\s+\d+$", anchor, re.I):
                errors.append(f"Broken `.md` heading anchor `[[{raw_rel}#{anchor}]]`: link to `.pdf#page=K` instead.")

    for m_ml in MD_PDF_LINK_RE.finditer(stripped_code):
        raw_rel = m_ml.group(1).strip()
        anchor = (m_ml.group(2) or "").strip()
        if raw_rel.startswith(("http://", "https://")):
            warnings.append("Remote PDF identity is not checked by the local verifier.")
            continue
        check_pdf_ref(raw_rel, anchor)

    checked_quotes = 0
    if check_quotes:
        for directive in re.finditer(r"<!--\s*quote-check\s*:(.*?)(?:-->|\Z)", norm, re.S):
            m_q = re.fullmatch(r"\s*([^|#\s]+)#(p|sec)=([^|\s]+)\s*\|\s*(.*?)\s*", directive[1], re.S)
            if not m_q or not m_q[4].strip() or not directive[0].endswith("-->"):
                errors.append("Malformed quote-check: require source, page or section, and quotation.")
                continue
            q_rel, kind, locator, q_snip = m_q.groups()
            try:
                q_file = within(vault_root, q_rel)
                if q_file.suffix.lower() not in {".md", ".txt"}:
                    raise ValueError("expected a text extract")
                if kind == "p" and not re.fullmatch(r"[0-9]{1,7}", locator):
                    raise ValueError("invalid page")
                scope = {"page": int(locator)} if kind == "p" else {"jats": locator}
                locate(q_file.read_bytes(), source_id=q_rel, exact=q_snip, scope=scope)
                checked_quotes += 1
            except (OSError, ValueError, RuntimeError):
                errors.append("quote-check failed: passage absent, ambiguous or outside scope")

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
    ap.add_argument("--require-confronted", action="store_true", help="Require contested-claim decisions with --claims-dir")
    ap.add_argument("--strict-claim-status", action="store_true", help="Restrict claim `status` strictly to `supported | contested | underdetermined`")
    ap.add_argument("--allow-missing-changelog", action="store_true", help="Allow legacy dossiers without ## Changelog during read-only audit")
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON result")
    args = ap.parse_args(argv)

    if args.require_confronted and not args.claims_dir:
        ap.error("--require-confronted requires --claims-dir")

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
            require_confronted=args.require_confronted,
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
        draft_text = args.write_from.read_text(encoding="utf-8-sig")
        if args.target.is_symlink():
            print("CAS 409: redirected target", file=sys.stderr)
            return 49
        target = args.target.resolve()
        vroot = args.hub_root.resolve() if args.hub_root else default_vault_root(target)

        original = b""
        disk_sha = "missing"
        if target.exists():
            original = target.read_bytes()
            if not original:
                print("403: no protected region in empty destination", file=sys.stderr)
                return 43
            disk_sha = sha256_bytes(original)
            if args.expected_sha256.lower() != disk_sha.lower():
                msg = {"ok": False, "status": 409, "error": f"CAS 409 Conflict: `{target}` changed on disk."}
                print(json.dumps(msg, ensure_ascii=False) if args.json else msg["error"], file=sys.stderr)
                return 49

        if args.expected_sha256 and args.expected_sha256.lower() != disk_sha:
            print("CAS 409 Conflict: target no longer matches snapshot", file=sys.stderr)
            return 49
        try:
            output = guarded_revision(original, draft_text, preserve=args.preserve_lock)
            draft_text = output.decode("utf-8-sig")
        except ValueError:
            print("403: ambiguous, protected or reclassified draft. Submit a review diff.", file=sys.stderr)
            return 43
        dump = load_dump(draft_text, vroot)
        res = verify_content(draft_text, target, vroot, check_quotes=args.check_quotes, pdfjs_dump=dump)
        run_claims_gate(vroot, res)
        if not res["ok"]:
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else "\n".join(["[FAIL]"] + res["errors"]), file=sys.stderr)
            return 1

        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            digest = atomic_write(target, output, disk_sha)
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
