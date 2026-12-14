#!/usr/bin/env python3
"""PDF++ sentence-level highlight coordinate resolver & bounds verifier (`_shared`, stdlib only).

Supports:
  1. Extracting exact Obsidian `PDF.js` (`window.pdfjsLib`) `textContent.items` + `viewBox` via
     Obsidian CLI (`Obsidian.com` / `obsidian`) when running inside an Obsidian vault, with local
     JSON caching and graceful empty fallback if Obsidian CLI is offline.
  2. Ligature/hyphenation-aware sentence matching (`resolve_page_highlight`) with column-jump
     clamping, pure-figure `rect=` fallback (`<3` text items), and zero silent false highlights
     (returns `("unmatched", "", "")` when an explicit phrase cannot be found).
  3. Parsing and bounds-checking `PDF++` anchors (`#page=K&selection=bIdx,bOff,eIdx,eOff&color=...`,
     `#page=K&rect=x0,y0,x1,y1&color=...`, `#page=K&search=...`).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from typing import Any

LIGATURES = str.maketrans({
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "\u2010": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u00a0": " ",
})

BOILERPLATE_RE = re.compile(
    r"(downloaded from|all rights reserved|terms and conditions|creative commons license|"
    r"wiley online library|sciencedirect|copyright ©|issn \d|permissions https://)",
    re.IGNORECASE,
)

VALID_COLORS = {"yellow", "red", "note", "important", "blue", "green", "purple"}


def find_obsidian_cli() -> Path | None:
    """Locate Obsidian CLI binary on Windows or POSIX without hardcoding failure."""
    env_cli = os.environ.get("LJ_OBSIDIAN_CLI", "").strip()
    if env_cli and Path(env_cli).is_file():
        return Path(env_cli)
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            cand = Path(local_app) / "Programs" / "Obsidian" / "Obsidian.com"
            if cand.is_file():
                return cand
    for name in ("Obsidian.com", "obsidian"):
        w = shutil.which(name)
        if w:
            return Path(w)
    return None


def dump_pdfjs_pages(
    vault_root: Path,
    pages_by_pdf: dict[str, list[int]],
    cache_path: Path | None = None,
    batch_size: int = 25,
) -> dict[str, dict[str, Any]]:
    """Extract PDF.js textContent items for requested (pdf_rel, pages) via Obsidian CLI.

    Never crashes if Obsidian CLI is unavailable or closed; returns cached + newly fetched pages.
    """
    dump: dict[str, dict[str, Any]] = {}
    if cache_path and cache_path.is_file():
        try:
            dump = json.loads(cache_path.read_text(encoding="utf-8-sig"))
        except Exception:
            dump = {}

    needed: dict[str, list[int]] = {}
    for rel, pages in pages_by_pdf.items():
        norm_rel = rel.replace("\\", "/")
        from _lj.pages import within
        within(vault_root, norm_rel)
        existing = dump.get(norm_rel, {})
        missing_p = sorted({int(p) for p in pages if int(p) >= 1 and str(int(p)) not in existing})
        if missing_p:
            needed[norm_rel] = missing_p

    if not needed:
        return dump

    cli = find_obsidian_cli()
    if cli is None:
        return dump

    vault_name = vault_root.name
    pdf_items = list(needed.items())
    for i in range(0, len(pdf_items), max(1, batch_size)):
        chunk = dict(pdf_items[i : i + max(1, batch_size)])
        tmp_fd, tmp_name = tempfile.mkstemp(prefix="lj-pdfjs-", suffix=".json")
        os.close(tmp_fd)
        tmp_out = Path(tmp_name)
        try:
            req_json = json.dumps(chunk, ensure_ascii=False)
            out_posix = tmp_out.as_posix()
            js = (
                "(async () => {\n"
                "  const fs = require('fs');\n"
                "  const path = require('path');\n"
                "  if (!window.pdfjsLib && typeof loadPdfJs === 'function') { await loadPdfJs(); }\n"
                "  if (!window.pdfjsLib) { throw new Error('window.pdfjsLib unavailable'); }\n"
                f"  const req = {req_json};\n"
                "  const res = {};\n"
                "  const baseDir = (app && app.vault && app.vault.adapter && app.vault.adapter.basePath) || '';\n"
                "  for (const [rel, pages] of Object.entries(req)) {\n"
                "    const af = app.vault.getAbstractFileByPath(rel);\n"
                "    let doc = null;\n"
                "    if (af) {\n"
                "      doc = await window.pdfjsLib.getDocument(app.vault.getResourcePath(af)).promise;\n"
                "    } else if (baseDir) {\n"
                "      const full = path.join(baseDir, rel);\n"
                "      if (fs.existsSync(full)) {\n"
                "        const buf = fs.readFileSync(full);\n"
                "        doc = await window.pdfjsLib.getDocument({ data: new Uint8Array(buf) }).promise;\n"
                "      }\n"
                "    }\n"
                "    if (!doc) continue;\n"
                "    res[rel] = {};\n"
                "    for (const p of pages) {\n"
                "      if (p < 1 || p > doc.numPages) continue;\n"
                "      const page = await doc.getPage(p);\n"
                "      const vp = page.getViewport({ scale: 1 });\n"
                "      const tc = await page.getTextContent();\n"
                "      res[rel][String(p)] = { viewBox: vp.viewBox, items: tc.items.map(it => it.str || '') };\n"
                "    }\n"
                "    await doc.destroy();\n"
                "  }\n"
                f"  fs.writeFileSync({json.dumps(out_posix)}, JSON.stringify(res), 'utf8');\n"
                "  return JSON.stringify({ pdfCount: Object.keys(res).length });\n"
                "})()"
            )
            b64 = base64.b64encode(js.encode("utf-8")).decode("ascii")
            cmd = [str(cli), f"vault={vault_name}", "eval", f"code=eval(atob('{b64}'))"]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90, check=False)
            combined = (proc.stdout or "") + (proc.stderr or "")
            if proc.returncode == 0 and "not enabled" not in combined.lower() and tmp_out.is_file() and tmp_out.stat().st_size > 2:
                partial = json.loads(tmp_out.read_text(encoding="utf-8-sig"))
                for rel, pmap in partial.items():
                    dump.setdefault(rel, {}).update(pmap)
        except Exception:
            pass
        finally:
            try:
                tmp_out.unlink(missing_ok=True)
            except OSError:
                pass

    if cache_path and dump:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_c = cache_path.with_suffix(".json.tmp")
        tmp_c.write_text(json.dumps(dump, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_c, cache_path)
    return dump


def build_page_index(items: list[str]) -> tuple[str, list[tuple[int, int, int]]]:
    """Return `(norm_text, pos_map)` where `pos_map[k] = (item_idx, start_off, end_off)`."""
    chars: list[str] = []
    pos_map: list[tuple[int, int, int]] = []

    def next_nonempty(start_i: int) -> str:
        for j in range(start_i, min(len(items), start_i + 6)):
            s = str(items[j] or "")
            if s.strip():
                return s.lstrip()
        return ""

    for idx, raw_obj in enumerate(items):
        raw = str(raw_obj or "")
        if not raw:
            continue
        if len(raw) > 25 and BOILERPLATE_RE.search(raw):
            continue

        nxt = next_nonempty(idx + 1)
        trim_hyphen = (
            raw.endswith("-")
            and len(raw) >= 2
            and raw[-2].isalpha()
            and bool(nxt)
            and nxt[0].islower()
        )
        eff_len = len(raw) - 1 if trim_hyphen else len(raw)

        for off in range(eff_len):
            ch = raw[off]
            exp = ch.translate(LIGATURES)
            for sub_ch in exp:
                if sub_ch.isspace():
                    if chars and chars[-1] != " ":
                        chars.append(" ")
                        pos_map.append((idx, off, off + 1))
                else:
                    chars.append(sub_ch)
                    pos_map.append((idx, off, off + 1))

        if not trim_hyphen and chars and chars[-1] != " ":
            chars.append(" ")
            pos_map.append((idx, max(0, len(raw) - 1), len(raw)))

    return "".join(chars), pos_map


def resolve_page_highlight(
    page_obj: dict[str, Any],
    phrase: str,
    max_chars: int = 195,
) -> tuple[str, str, str]:
    """Resolve `phrase` on one `PDF.js` page into `(kind, param, preview)`.

    `kind` is one of `'selection'`, `'rect'`, or `'unmatched'`.
    Never silently highlights an arbitrary sentence when an explicit phrase does not match;
    only the explicit sentinel `phrase == "__LEAD__"` selects the opening substantive text.
    """
    items: list[str] = [str(x or "") for x in (page_obj.get("items") or [])]
    vbox = page_obj.get("viewBox") or [0, 0, 612, 792]
    if len(vbox) != 4:
        vbox = [0, 0, 612, 792]

    nonempty_items = [x.strip() for x in items if x.strip()]
    total_chars = sum(len(x) for x in nonempty_items)
    if not items or phrase == "__RECT_FIG__" or (len(nonempty_items) < 3 and total_chars < 40):
        x0, y0, x1, y1 = (float(v) for v in vbox)
        w, h = x1 - x0, y1 - y0
        rect_s = f"{round(x0 + w * 0.08)},{round(y0 + h * 0.22)},{round(x1 - w * 0.08)},{round(y0 + h * 0.90)}"
        return "rect", rect_s, "[RECT_FIG]"

    norm_text, pos_map = build_page_index(items)
    if not norm_text.strip() or not pos_map:
        return "unmatched", "", ""

    if phrase == "__LEAD__":
        start_fb = min(80, max(0, len(norm_text) // 6))
        end_fb = min(len(pos_map) - 1, start_fb + min(120, max_chars))
        while start_fb < end_fb and norm_text[start_fb] == " ":
            start_fb += 1
        while end_fb > start_fb and norm_text[end_fb] == " ":
            end_fb -= 1
        bi, bo, _ = pos_map[start_fb]
        ei, _, eo = pos_map[end_fb]
        return "selection", f"{bi},{bo},{ei},{eo}", norm_text[start_fb : end_fb + 1]

    norm_phrase = " ".join(phrase.translate(LIGATURES).split())
    if not norm_phrase:
        return "unmatched", "", ""

    def try_match(q: str):
        if not q:
            return None
        m = re.search(re.escape(q), norm_text, re.IGNORECASE)
        if m:
            return m
        words = [re.escape(w) for w in re.findall(r"[A-Za-z0-9\u4e00-\u9fff.%+-]+", q) if w]
        if len(words) >= 2:
            pat = r"[\s,;:()\[\]\"'/*†‡§—–-]{0,16}".join(words)
            return re.search(pat, norm_text, re.IGNORECASE)
        return None

    m = try_match(norm_phrase)
    if not m:
        toks = norm_phrase.split()
        for win in (10, 7, 5, 4):
            if len(toks) >= win:
                m = (
                    try_match(" ".join(toks[:win]))
                    or try_match(" ".join(toks[-win:]))
                    or try_match(" ".join(toks[len(toks) // 2 - win // 2 : len(toks) // 2 + win // 2 + 1]))
                )
                if m:
                    break
    if not m:
        return "unmatched", "", ""

    start_k = m.start()
    end_k = min(m.end() - 1, start_k + max_chars, len(pos_map) - 1)
    while end_k > start_k and norm_text[end_k] == " ":
        end_k -= 1
    while start_k < end_k and norm_text[start_k] == " ":
        start_k += 1

    bi, bo, _ = pos_map[start_k]
    ei, _, eo = pos_map[end_k]
    if ei - bi > 45:
        k = start_k
        while k + 1 <= end_k and pos_map[k + 1][0] - bi <= 40:
            k += 1
        end_k = k
        while end_k > start_k and norm_text[end_k] == " ":
            end_k -= 1
        ei, _, eo = pos_map[end_k]

    return "selection", f"{bi},{bo},{ei},{eo}", norm_text[start_k : end_k + 1]


def parse_pdf_plus_anchor(anchor: str) -> dict[str, Any]:
    """Parse Obsidian `PDF++` fragment parameters (`page=K&selection=...&color=...`)."""
    raw = anchor.lstrip("#").strip()
    if not raw:
        return {"ok": False, "kind": "empty", "page": None, "errors": ["Empty PDF anchor"]}

    params: dict[str, str] = {}
    errors: list[str] = []
    for part in raw.split("&"):
        if "=" not in part:
            errors.append(f"Malformed anchor segment `{part}`")
            continue
        k, v = part.split("=", 1)
        key = k.strip().lower()
        if key in params:
            errors.append("Duplicate PDF anchor parameter")
        params[key] = v.strip()

    if "page" not in params:
        errors.append("Missing `page=K` in PDF anchor")
        return {"ok": False, "kind": "invalid", "page": None, "params": params, "errors": errors}

    try:
        if not re.fullmatch(r"[0-9]{1,7}", params["page"]):
            raise ValueError("invalid page")
        page_no = int(params["page"])
        if page_no < 1:
            errors.append(f"Page number must be >= 1, got {page_no}")
    except ValueError:
        page_no = None
        errors.append(f"Invalid integer page number: `{params['page']}`")

    color = params.get("color", "").lower()
    if color and color not in VALID_COLORS and not re.match(r"^#[0-9a-f]{6}$", color):
        errors.append(f"Invalid PDF++ color `{color}`")

    if "selection" in params:
        parts = params["selection"].split(",")
        if len(parts) != 4:
            errors.append(f"Selection must have 4 integers `bIdx,bOff,eIdx,eOff`, got `{params['selection']}`")
            return {"ok": False, "kind": "selection", "page": page_no, "color": color, "errors": errors}
        try:
            coords = tuple(int(x) for x in parts)
        except ValueError:
            errors.append(f"Non-integer coordinates in selection `{params['selection']}`")
            return {"ok": False, "kind": "selection", "page": page_no, "color": color, "errors": errors}
        return {
            "ok": len(errors) == 0,
            "kind": "selection",
            "page": page_no,
            "selection": coords,
            "color": color,
            "errors": errors,
        }

    if "rect" in params:
        parts = params["rect"].split(",")
        if len(parts) != 4:
            errors.append(f"Rect must have 4 numbers `x0,y0,x1,y1`, got `{params['rect']}`")
            return {"ok": False, "kind": "rect", "page": page_no, "color": color, "errors": errors}
        try:
            coords = tuple(float(x) for x in parts)
        except ValueError:
            errors.append(f"Non-numeric coordinates in rect `{params['rect']}`")
            return {"ok": False, "kind": "rect", "page": page_no, "color": color, "errors": errors}
        return {
            "ok": len(errors) == 0,
            "kind": "rect",
            "page": page_no,
            "rect": coords,
            "color": color,
            "errors": errors,
        }

    if "search" in params:
        q = urllib.parse.unquote(params["search"]).strip()
        if not q:
            errors.append("Empty `search=` value")
        return {"ok": len(errors) == 0, "kind": "search", "page": page_no, "search": q, "color": color, "errors": errors}

    if set(params) <= {"page", "color"}:
        return {"ok": len(errors) == 0, "kind": "page", "page": page_no, "color": color, "errors": errors}

    unknown = sorted(set(params) - {"page", "selection", "rect", "search", "color"})
    errors.append(f"Unsupported PDF++ parameter(s): {unknown}")
    return {"ok": False, "kind": "invalid", "page": page_no, "params": params, "errors": errors}


def verify_selection_bounds(
    anchor_info: dict[str, Any],
    page_items: list[str] | None = None,
) -> tuple[bool, list[str], str]:
    """Validate structural bounds of `selection` / `rect` and check against `PDF.js` `items` when given."""
    errs = list(anchor_info.get("errors") or [])
    if errs:
        return False, errs, ""

    kind = anchor_info.get("kind")
    if kind == "rect":
        x0, y0, x1, y1 = anchor_info["rect"]
        if not (x1 > x0 and y1 > y0):
            return False, [f"Invalid rect bounds `{anchor_info['rect']}` (expected x1>x0 and y1>y0)"], ""
        return True, [], "[RECT]"

    if kind != "selection":
        return True, [], ""

    bi, bo, ei, eo = anchor_info["selection"]
    if bi < 0 or ei < bi or bo < 0 or eo < 0 or (bi == ei and eo <= bo):
        return False, [f"Invalid selection ordering `{bi},{bo},{ei},{eo}`"], ""

    if page_items is None:
        return True, [], ""

    n_items = len(page_items)
    if ei >= n_items:
        return False, [f"Selection end item {ei} >= item count {n_items}"], ""
    if bo > len(page_items[bi]):
        return False, [f"Selection begin offset {bo} > len(items[{bi}])={len(page_items[bi])}"], ""
    if eo > len(page_items[ei]):
        return False, [f"Selection end offset {eo} > len(items[{ei}])={len(page_items[ei])}"], ""

    if bi == ei:
        snippet = page_items[bi][bo:eo]
    else:
        segs = [page_items[bi][bo:]] + [str(page_items[k] or "") for k in range(bi + 1, ei)] + [page_items[ei][:eo]]
        snippet = " ".join(s for s in segs if s)
    if not snippet.strip():
        return False, [f"Selection `{bi},{bo},{ei},{eo}` selects only whitespace"], ""
    return True, [], snippet.strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Inspect and resolve Obsidian PDF++ highlight coordinates.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_dump = sub.add_parser("dump", help="Dump PDF.js page items for `<rel_path>:<page>` entries via Obsidian CLI")
    p_dump.add_argument("--hub-root", required=True, type=Path)
    p_dump.add_argument("--pdf", action="append", required=True, help="Vault-relative `<rel_path>:<page>`")
    p_dump.add_argument("--out", required=True, type=Path)

    p_res = sub.add_parser("resolve", help="Resolve a phrase against a cached pdfjs dump JSON")
    p_res.add_argument("--dump", required=True, type=Path)
    p_res.add_argument("--pdf", required=True, help="Vault-relative PDF key inside dump JSON")
    p_res.add_argument("--page", required=True, type=int)
    p_res.add_argument("--phrase", required=True)

    args = ap.parse_args(argv)
    if args.cmd == "dump":
        pages_by_pdf: dict[str, list[int]] = {}
        for item in args.pdf:
            rel, p_s = item.rsplit(":", 1)
            pages_by_pdf.setdefault(rel.replace("\\", "/"), []).append(int(p_s))
        data = dump_pdfjs_pages(args.hub_root.resolve(), pages_by_pdf, cache_path=args.out.resolve())
        print(json.dumps({"pdfs": len(data), "out": str(args.out)}, ensure_ascii=False))
        return 0

    if args.cmd == "resolve":
        dump = json.loads(args.dump.read_text(encoding="utf-8-sig"))
        pobj = dump.get(args.pdf.replace("\\", "/"), {}).get(str(args.page), {})
        kind, param, preview = resolve_page_highlight(pobj, args.phrase)
        print(json.dumps({"kind": kind, "param": param, "preview": preview}, ensure_ascii=False, indent=2))
        return 0 if kind != "unmatched" else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
