#!/usr/bin/env python3
"""Optional vault adapter. Portable layouts and workflow plans live in _lj."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.parse
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _lj.layout import LAYOUTS, layout_spec
from _lj.pages import within
from _lj.store import snapshot, write_revision

VALID_PROFILES = ("auto", "plain", "obsidian-hub")
VALID_LAYOUTS = tuple(LAYOUTS)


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
    """Update one named view. Do not activate it or configure host plugins."""
    spec = layout_spec(layout)
    root = vault_root.resolve()
    config = root / ".obsidian"
    if not config.is_dir() or config.resolve() != config or not workspace_name.strip():
        raise ValueError("choose an existing local vault and a nonempty workspace name")
    path = config / "workspaces.json"
    raw, digest = snapshot(path, '{"workspaces": {}}')
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.setdefault("workspaces", {}), dict):
        raise ValueError("invalid workspace registry")
    registry = data["workspaces"]
    previous = registry.get(workspace_name, {})
    if not isinstance(previous, dict):
        raise ValueError("invalid workspace")
    slug = re_slug(workspace_name)

    def leaf(tag, relative, page=1):
        # Slots may be planned before a file exists, but must remain vault-relative.
        name = within(root, relative).relative_to(root).as_posix()
        if name == "." or page < 1:
            raise ValueError("invalid resource")
        return _make_resource_leaf(f"{slug}-{tag}", name, page)

    def pane(role, children, kind="tabs", **attrs):
        return dict(id=f"{slug}-{role}", type=kind, children=children, **attrs)

    sources = [leaf(f"source-{i}", rel, page) for i, (rel, page) in enumerate(sample_pdfs[:2])]
    pins = [leaf(f"pin-{i}", rel, page) for i, (rel, page) in enumerate(pinned_leaves or [])]
    notes = [leaf(f"note-{i}", rel) for i, rel in enumerate(right_notes or [])]
    focus = leaf("document", dossier_rel)
    if focus["state"]["type"] != "markdown":
        raise ValueError("expected a companion or synthesis document")
    focus["pinned"] = focus["state"]["pinned"] = True
    if layout == "synthesis":
        focus["state"]["state"]["mode"] = "preview"

    def tabs(role, items, **attrs):
        empty = {"id": f"{slug}-{role}-empty", "type": "leaf", "state": {"type": "empty", "state": {}}}
        return pane(role, items or [empty], **attrs)

    groups = []
    for region in spec["regions"]:
        role, width = region["role"], region["width_percent"]
        if role == "comparison" and len(sources) > 1:
            slots = [tabs(f"slot-{i}", [item], dimension=100 / len(sources)) for i, item in enumerate(sources)]
            groups.append(pane(role, slots, "split", direction="horizontal", dimension=width))
        else:
            items = {"sources": sources + (pins if layout == "deep-read" else []),
                     "pins": pins, "comparison": sources}.get(role, [focus])
            groups.append(tabs(role, items, dimension=width))
    view = dict(previous, main=pane("main", groups, "split", direction="vertical"),
                active=focus["id"], mtime=dt.datetime.now(dt.timezone.utc).isoformat())
    for side in ("left", "right"):
        old = view.get(side) or pane(side, [], "split", direction="horizontal")
        view[side] = dict(old, collapsed=spec["sidebars_collapsed"])
    if right_notes is not None:
        view["right"]["children"] = [tabs("notes", notes)] if notes else []
    registry[workspace_name] = view
    data.setdefault("active", workspace_name)
    write_revision(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", digest)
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
    try:
        raise SystemExit(main())
    except RuntimeError:
        print("CAS 409: workspace changed or redirected", file=sys.stderr)
        raise SystemExit(49)
    except (ValueError, OSError, TypeError):
        print("Invalid vault, resource or workspace", file=sys.stderr)
        raise SystemExit(2)
