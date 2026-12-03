#!/usr/bin/env python3
"""Pluggable workbench profile adapter for `lj-skills` (Scheme C, v4.0, stdlib only).

Keeps the core scientific workflow 100% portable (`plain` mode using standard Markdown links
and local `./corpus/` folders) while automatically unlocking Obsidian + PDF++ vault
workspace integration (`obsidian-hub` mode) whenever a Hub vault or PDF++ plugin is detected:
  - `layout="synthesis"` (default, multi-paper adjudication studio, v4.1):
      `52% Fixed Dual-Slot Evidence Confrontation Stage (stacked Pro/Con slots when 2+ sources) | 48% Synthesis Studio`
      with both sidebars collapsed cleanly so dual raw sources and the Synthesis Studio breathe without tab explosion.
  - `layout="deep-read"` (Panel-vetted `<1920px` single-work deep reading):
      `62% Source Stage (Primary PDF + Pinned Figure/SI/Code leaf tabs) | 38% Live-Preview Companion`
      with both Left and Right sidebars collapsed so zero 440px chrome crushes two-column PDFs.
  - `layout="deep-read-wide"` (`>=2560px` external widescreen monitor):
      `42% Primary PDF | 24% Pinned Figure/SI/Code Pane | 34% Live-Preview Companion`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.parse
from pathlib import Path
from typing import Any

VALID_PROFILES = ("auto", "plain", "obsidian-hub")
VALID_LAYOUTS = ("synthesis", "deep-read", "deep-read-wide")


def _check_vault_markers(candidate: Path) -> tuple[bool, bool]:
    is_hub = (
        (candidate / "10_raw").is_dir()
        and (candidate / "20_wiki").is_dir()
        and (candidate / "30_work").is_dir()
    )
    has_pdf_plus = (candidate / ".obsidian" / "plugins" / "pdf-plus").is_dir()
    return is_hub, has_pdf_plus


def detect_workbench(
    target_path: Path | None = None,
    profile: str = "auto",
    hub_root: Path | None = None,
) -> dict[str, Any]:
    """Detect active workbench profile (`plain` vs `obsidian-hub`) without assuming a fixed vault path."""
    if profile not in VALID_PROFILES:
        raise ValueError(f"Unsupported workbench profile {profile!r}; expected one of {VALID_PROFILES}")

    vault_root: Path | None = None
    detected_hub = False
    detected_pdf_plus = False

    if hub_root is not None:
        cand = Path(hub_root).expanduser().resolve()
        vault_root = cand
        detected_hub, detected_pdf_plus = _check_vault_markers(cand)
    else:
        env_root = os.environ.get("LJ_HUB_ROOT", "").strip()
        if env_root:
            cand = Path(env_root).expanduser().resolve()
            if cand.is_dir():
                vault_root = cand
                detected_hub, detected_pdf_plus = _check_vault_markers(cand)

    if vault_root is None and target_path is not None:
        resolved = Path(target_path).expanduser().resolve()
        for parent in [resolved] + list(resolved.parents):
            is_h, has_p = _check_vault_markers(parent)
            if is_h or has_p:
                vault_root = parent
                detected_hub, detected_pdf_plus = is_h, has_p
                break

    if vault_root is None:
        if profile == "obsidian-hub" and os.environ.get("LJ_VAULT_ROOT") and (Path(os.environ["LJ_VAULT_ROOT"]) / ".obsidian").is_dir():
            vault_root = Path(os.environ["LJ_VAULT_ROOT"]).expanduser().resolve()
            detected_hub, detected_pdf_plus = _check_vault_markers(vault_root)
        elif target_path is not None:
            rt = Path(target_path).expanduser().resolve()
            vault_root = rt.parent if (rt.is_file() or bool(rt.suffix)) else rt
        else:
            vault_root = Path.cwd().resolve()

    if profile == "auto":
        if detected_hub or detected_pdf_plus:
            resolved_profile = "obsidian-hub"
        elif hub_root is not None or bool(os.environ.get("LJ_HUB_ROOT", "").strip()):
            resolved_profile = "obsidian-hub" if vault_root.is_dir() and (vault_root / ".obsidian").is_dir() else "plain"
        else:
            resolved_profile = "plain"
    else:
        resolved_profile = profile

    if resolved_profile == "obsidian-hub":
        papers_dir = vault_root / "10_raw" / "papers"
        books_dir = vault_root / "10_raw" / "books"
        inbox_dir = vault_root / "00_inbox"
    else:
        env_papers = os.environ.get("LJ_PAPERS_DIR", "").strip()
        papers_dir = Path(env_papers).expanduser() if env_papers else (vault_root / "corpus")
        books_dir = vault_root / "books"
        inbox_dir = vault_root

    return {
        "profile": resolved_profile,
        "vault_root": vault_root,
        "is_hub_vault": detected_hub,
        "has_pdf_plus": detected_pdf_plus,
        "papers_dir": papers_dir,
        "books_dir": books_dir,
        "inbox_dir": inbox_dir,
    }


def format_pdf_locator(
    pdf_rel_path: str,
    page: int,
    label: str = "",
    *,
    profile: str = "plain",
    selection: str = "",
    rect: str = "",
    search: str = "",
    color: str = "",
    role_prefix: str = "",
    in_table: bool = False,
) -> str:
    """Format a PDF locator for either plain Markdown or Obsidian PDF++ (zero binary PDF mutation)."""
    rel = pdf_rel_path.replace("\\", "/").strip()
    if rel.startswith("./"):
        rel = rel[2:]
    lbl = label or f"P{page}"
    prefix = f"{role_prefix} " if role_prefix else ""

    if profile != "obsidian-hub":
        return f"{prefix}[{lbl}]({rel}#page={page})"

    frag = f"page={page}"
    if selection:
        frag += f"&selection={selection}"
        if color:
            frag += f"&color={color}"
    elif rect:
        frag += f"&rect={rect}"
        if color:
            frag += f"&color={color}"
    elif search:
        frag += f"&search={urllib.parse.quote(search)}"

    sep = r"\|" if in_table else "|"
    return f"{prefix}[[{rel}#{frag}{sep}{lbl}]]"


def _make_resource_leaf(leaf_id: str, rel_path: str, page_no: int = 1, title_prefix: str = "") -> dict[str, Any]:
    norm = rel_path.replace("\\", "/")
    ext = Path(norm).suffix.lower()
    stem = Path(norm).stem
    title = f"{title_prefix}{stem}" if title_prefix else stem
    if ext == ".pdf":
        return {
            "id": leaf_id,
            "type": "leaf",
            "state": {
                "type": "pdf",
                "state": {"file": norm, "page": max(1, int(page_no))},
                "icon": "lucide-file-text",
                "title": title,
            },
        }
    return {
        "id": leaf_id,
        "type": "leaf",
        "state": {
            "type": "markdown",
            "state": {"file": norm, "mode": "source", "source": False},
            "icon": "lucide-file-code",
            "title": title,
        },
    }


def upsert_obsidian_workspace(
    vault_root: Path,
    workspace_name: str,
    dossier_rel: str,
    sample_pdfs: list[tuple[str, int]],
    right_notes: list[str] | None = None,
    *,
    layout: str = "synthesis",
    pinned_leaves: list[tuple[str, int]] | None = None,
) -> bool:
    """Atomically add/update an Obsidian workspace preserving existing workspaces."""
    if layout not in VALID_LAYOUTS:
        raise ValueError(f"Unsupported workspace layout {layout!r}; expected one of {VALID_LAYOUTS}")

    obs_dir = vault_root / ".obsidian"
    ws_path = obs_dir / "workspaces.json"
    if ws_path.is_file():
        data = json.loads(ws_path.read_text(encoding="utf-8-sig"))
    else:
        obs_dir.mkdir(parents=True, exist_ok=True)
        data = {"workspaces": {}, "active": workspace_name}

    workspaces = data.setdefault("workspaces", {})
    slug_tag = re_slug(workspace_name)

    pdf_children: list[dict[str, Any]] = []
    for idx, (pdf_rel, page_no) in enumerate(sample_pdfs[:2], start=1):
        pdf_children.append(_make_resource_leaf(f"{slug_tag}-pdf-leaf-{idx}", pdf_rel, page_no))

    pin_children: list[dict[str, Any]] = []
    for idx, (pin_rel, pin_page) in enumerate(pinned_leaves or [], start=1):
        pin_children.append(_make_resource_leaf(f"{slug_tag}-pin-leaf-{idx}", pin_rel, pin_page, title_prefix="Pin · "))

    if not pdf_children:
        pdf_children.append({
            "id": f"{slug_tag}-pdf-empty",
            "type": "leaf",
            "state": {"type": "empty", "state": {}, "icon": "lucide-file-text", "title": "PDF"},
        })

    norm_dossier = dossier_rel.replace("\\", "/")
    pinned_id = f"{slug_tag}-dossier-pinned"
    is_deep_read = layout in ("deep-read", "deep-read-wide")

    companion_leaf = {
        "id": pinned_id,
        "type": "leaf",
        "pinned": True,
        "state": {
            "type": "markdown",
            "state": {
                "file": norm_dossier,
                "mode": "source" if is_deep_read else "preview",
                "source": False,
            },
            "pinned": True,
            "icon": "lucide-book-open-check" if is_deep_read else "lucide-file",
            "title": Path(norm_dossier).stem,
        },
    }

    if layout == "deep-read":
        # 62% Source Stage (Primary PDF + Pinned Figure/SI/Code tabs) | 38% Live-Preview Companion
        source_tabs = pdf_children + pin_children
        main_children = [
            {
                "id": f"{slug_tag}-source-pane",
                "type": "tabs",
                "dimension": 62.0,
                "children": source_tabs,
            },
            {
                "id": f"{slug_tag}-companion-pane",
                "type": "tabs",
                "dimension": 38.0,
                "children": [companion_leaf],
            },
        ]
    elif layout == "deep-read-wide":
        # >=2560px Widescreen: 42% Primary PDF | 24% Pinned Figure/SI/Code | 34% Live-Preview Companion
        wide_pin = pin_children or [
            _make_resource_leaf(f"{slug_tag}-pin-fallback", sample_pdfs[0][0], sample_pdfs[0][1], title_prefix="Fig · ")
            if sample_pdfs
            else {"id": f"{slug_tag}-pin-empty", "type": "leaf", "state": {"type": "empty", "state": {}, "icon": "lucide-image", "title": "Pin"}}
        ]
        main_children = [
            {
                "id": f"{slug_tag}-source-pane",
                "type": "tabs",
                "dimension": 42.0,
                "children": pdf_children[:1],
            },
            {
                "id": f"{slug_tag}-pin-pane",
                "type": "tabs",
                "dimension": 24.0,
                "children": wide_pin,
            },
            {
                "id": f"{slug_tag}-companion-pane",
                "type": "tabs",
                "dimension": 34.0,
                "children": [companion_leaf],
            },
        ]
    else:
        # Upgraded `synthesis` layout (v4.1):
        # 52% Fixed Dual-Slot Evidence Confrontation Stage (stacked horizontal split when 2+ sources) | 48% Synthesis Studio
        if len(pdf_children) >= 2:
            left_stage: dict[str, Any] = {
                "id": f"{slug_tag}-confront-split",
                "type": "split",
                "direction": "horizontal",
                "dimension": 52.0,
                "children": [
                    {
                        "id": f"{slug_tag}-slot-pro",
                        "type": "tabs",
                        "dimension": 50.0,
                        "children": [pdf_children[0]],
                    },
                    {
                        "id": f"{slug_tag}-slot-con",
                        "type": "tabs",
                        "dimension": 50.0,
                        "children": [pdf_children[1]],
                    },
                ],
            }
        else:
            left_stage = {
                "id": f"{slug_tag}-pdf-pane",
                "type": "tabs",
                "dimension": 52.0,
                "children": pdf_children,
            }
        main_children = [
            left_stage,
            {
                "id": "hub-pane-desk",
                "type": "tabs",
                "dimension": 48.0,
                "children": [companion_leaf],
            },
        ]

    right_children: list[dict[str, Any]] = []
    for idx, note_rel in enumerate(right_notes or [], start=1):
        norm_note = note_rel.replace("\\", "/")
        right_children.append({
            "id": f"{slug_tag}-right-note-{idx}",
            "type": "leaf",
            "state": {
                "type": "markdown",
                "state": {"file": norm_note, "mode": "source", "source": False},
                "icon": "lucide-compass",
                "title": Path(norm_note).stem,
            },
        })
    right_children.extend([
        {
            "id": "hub-leaf-agent",
            "type": "leaf",
            "state": {"type": "agent-client-chat-view", "state": {}, "icon": "bot-message-square", "title": "New session"},
        },
        {
            "id": "hub-leaf-qmd-search",
            "type": "leaf",
            "state": {"type": "qmd-vault-search-view", "state": {"query": "", "folder": ""}, "icon": "sparkles", "title": "Vault search"},
        },
        {
            "id": "hub-leaf-qmd-related",
            "type": "leaf",
            "state": {"type": "qmd-vault-related-view", "state": {}, "icon": "network", "title": "Related notes"},
        },
    ])

    now_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    workspaces[workspace_name] = {
        "main": {
            "id": f"hub-main-{layout}",
            "type": "split",
            "direction": "vertical",
            "children": main_children,
        },
        "left": {
            "id": "hub-left-sidebar",
            "type": "split",
            "direction": "horizontal",
            "width": 280,
            "collapsed": True,
            "children": [
                {
                    "id": "hub-left-tabs",
                    "type": "tabs",
                    "children": [
                        {
                            "id": "hub-leaf-files",
                            "type": "leaf",
                            "state": {
                                "type": "file-explorer",
                                "state": {"sortOrder": "alphabetical", "autoReveal": False, "showSearch": False, "searchQuery": ""},
                                "icon": "lucide-folder-closed",
                                "title": "Files",
                            },
                        },
                        {
                            "id": "hub-leaf-bookmarks",
                            "type": "leaf",
                            "state": {
                                "type": "bookmarks",
                                "state": {"showSearch": False, "searchQuery": ""},
                                "icon": "lucide-bookmark",
                                "title": "书签",
                            },
                        },
                    ],
                }
            ],
        },
        "right": {
            "id": "hub-right-sidebar",
            "type": "split",
            "direction": "horizontal",
            "width": 360,
            "collapsed": True,
            "children": [
                {
                    "id": "hub-right-tabs",
                    "type": "tabs",
                    "children": right_children,
                }
            ],
        },
        "left-ribbon": {
            "hiddenItems": {
                "workspaces:Manage workspace layouts": False,
                "agent-client:Open agent client": False,
                "qmd-vault-search:Open search panel": False,
                "switcher:Open quick switcher": False,
                "graph:Open graph view": False,
                "canvas:Create new canvas": False,
                "daily-notes:Open today's daily note": False,
                "templates:Insert template": False,
                "command-palette:Open command palette": False,
                "bases:Create new base": False,
                "pdf-plus:PDF++: Toggle auto-copy": False,
                "pdf-plus:PDF++: Toggle auto-focus": False,
                "pdf-plus:PDF++: Toggle auto-paste": False,
            }
        },
        "active": pinned_id,
        "mtime": now_iso,
    }

    tmp = ws_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, ws_path)
    return True


def re_slug(text: str) -> str:
    import re

    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return cleaned or "ws"


def _parse_leaf_arg(raw: str) -> tuple[str, int]:
    if ":" in raw:
        rel, p_s = raw.rsplit(":", 1)
        if p_s.isdigit():
            return (rel, int(p_s))
    return (raw, 1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Inspect workbench profile or manage Obsidian synthesis / deep-read workspaces.")
    ap.add_argument("--detect", action="store_true", help="Detect active workbench profile and paths")
    ap.add_argument("--upsert-workspace", action="store_true", help="Create or update an Obsidian workspace")
    ap.add_argument("--layout", choices=VALID_LAYOUTS, default="synthesis", help="Workspace geometry (synthesis|deep-read|deep-read-wide)")
    ap.add_argument("--target", type=Path, default=None, help="Target file or folder to inspect")
    ap.add_argument("--profile", choices=VALID_PROFILES, default="auto", help="Override workbench profile")
    ap.add_argument("--hub-root", type=Path, default=None, help="Explicit Hub/Obsidian vault root")
    ap.add_argument("--name", default="", help="Workspace display name (for --upsert-workspace)")
    ap.add_argument("--dossier", default="", help="Vault-relative dossier or reading-companion markdown path")
    ap.add_argument("--pdf", action="append", default=[], help="Vault-relative primary PDF and page '<rel_path>:<page>'")
    ap.add_argument("--pin", action="append", default=[], help="Vault-relative pinned Figure/SI/Code leaf '<rel_path>[:<page>]'")
    ap.add_argument("--right-note", action="append", default=[], help="Vault-relative right-sidebar note")
    ap.add_argument("--json", action="store_true", help="Print JSON output")
    args = ap.parse_args(argv)

    if args.upsert_workspace:
        wb = detect_workbench(args.target, profile="obsidian-hub" if args.hub_root else args.profile, hub_root=args.hub_root)
        if not args.name or not args.dossier:
            ap.error("--upsert-workspace requires --name and --dossier")
        samples = [_parse_leaf_arg(item) for item in args.pdf]
        pins = [_parse_leaf_arg(item) for item in args.pin]
        ok = upsert_obsidian_workspace(
            wb["vault_root"],
            args.name,
            args.dossier,
            samples,
            args.right_note,
            layout=args.layout,
            pinned_leaves=pins,
        )
        out = {"ok": ok, "workspace": args.name, "layout": args.layout, "vault_root": str(wb["vault_root"])}
        print(json.dumps(out, ensure_ascii=False, indent=2) if args.json else f"[OK] Upserted Obsidian workspace '{args.name}' ({args.layout})")
        return 0

    wb = detect_workbench(args.target, profile=args.profile, hub_root=args.hub_root)
    serial = {k: str(v) if isinstance(v, Path) else v for k, v in wb.items()}
    print(json.dumps(serial, ensure_ascii=False, indent=2) if args.json else f"profile={serial['profile']} vault_root={serial['vault_root']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
