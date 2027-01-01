#!/usr/bin/env python3
"""Install explicitly inventoried lj-skills without traversing junctions."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _lj.store import atomic_write, digest_or_missing, writer_lock

ROOT = Path(__file__).resolve().parents[1]
INVENTORY_PATH = ROOT / "config" / "skill-inventory.json"
STATE_NAME = ".lj-skills-install-state.json"
IGNORED_DIR_NAMES = {"__pycache__"}
IGNORED_FILE_SUFFIXES = {".pyc", ".pyo"}
COPY_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")


class ProfileUpgradeRequired(RuntimeError):
    """A partial refresh would mix incompatible installed resources."""


def _resolve_nsfc_root(nsfc_root: Path) -> Path:
    """Accept either the lj-nsfc repo root or its skills/ subdirectory."""
    if (nsfc_root / "skills" / "lj-nsfc").is_dir():
        return nsfc_root / "skills"
    return nsfc_root


def _discover_private_overlays(private_root: Path) -> dict[str, Path]:
    """Discover private lj-* overlay skills dynamically without hardcoding names."""
    overlays: dict[str, Path] = {}
    if not private_root.is_dir():
        return overlays
    for child in sorted(private_root.iterdir()):
        if child.is_dir() and child.name.startswith("lj-") and (child / "SKILL.md").is_file():
            overlays[child.name] = child
    return overlays


def _safe_resolve(path: Path) -> Path | None:
    try:
        return path.resolve()
    except OSError:
        return None


def host_topology_status(host_roots: list[Path] | None = None,
                         nsfc_root: Path | None = None,
                         private_root: Path | None = None) -> int:
    """Check managed host mounts across all clients without following or modifying them."""
    roots = host_roots or [
        Path.home() / ".agents" / "skills",
        Path.home() / ".claude" / "skills",
        Path.home() / ".codex" / "skills",
        Path.home() / ".gemini" / "skills",
        Path.home() / ".gemini" / "config" / "skills",
    ]
    data = inventory()
    expected = {name: ROOT / name for name in data["profiles"]["full"]}
    expected.update({
        "_lj": ROOT / "_lj",
        "_shared": ROOT / "_shared",
        "workflows": ROOT / "workflows",
        "templates": ROOT / "templates",
    })
    if nsfc_root:
        nsfc_base = _resolve_nsfc_root(nsfc_root)
        expected.update({"lj-nsfc": nsfc_base / "lj-nsfc",
                         "lj-nsfc-diagram": nsfc_base / "lj-nsfc-diagram"})
    if private_root:
        expected.update(_discover_private_overlays(private_root))
    errors = 0
    for root in roots:
        print(f"==> topology {root}")
        for name, source in sorted(expected.items()):
            target = root / name
            if not target.exists() and not is_reparse(target):
                print(f"  missing {name}")
                errors += 1
                continue
            if not is_reparse(target):
                print(f"  warning physical-copy {target}")
                errors += 1
                continue
            try:
                if target.resolve() != source.resolve():
                    print(f"  drift {name}: {target.resolve()} != {source.resolve()}")
                    errors += 1
            except OSError as exc:
                print(f"  unreadable {name}: {exc}")
                errors += 1
        if root.name == "skills" and root.parent.name == ".gemini":
            for child in root.iterdir() if root.exists() else ():
                if child.name.startswith("lj-") or child.name in {"_lj", "_shared", "workflows", "templates"}:
                    if not is_reparse(child):
                        print(f"  warning unmanaged physical duplicate {child}")
                        errors += 1
    print(f"TOPOLOGY_OK hosts={len(roots)} entries={len(expected)}" if not errors else f"TOPOLOGY_ERRORS={errors}")
    return 0 if not errors else 2


def replace_staged_directory(staged: Path, target: Path) -> None:
    """Allow a briefly locked Windows copy to settle; preserve other errors."""
    for attempt in range(6):
        try:
            os.replace(staged, target)
            return
        except OSError as exc:
            if os.name != "nt" or getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == 5:
                raise
            time.sleep(0.05 * (2 ** attempt))


def inventory() -> dict:
    return json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))


def declared_name(skill_dir: Path) -> str | None:
    skill_file = skill_dir / "SKILL.md"
    if not skill_file.is_file():
        return None
    for line in skill_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("name:"):
            return line.split(":", 1)[1].strip().strip("'\"")
    return None


def is_reparse(path: Path) -> bool:
    try:
        attrs = path.lstat().st_file_attributes
    except (AttributeError, FileNotFoundError):
        return path.is_symlink()
    return bool(attrs & 0x400)


def tree_digest(path: Path) -> str:
    """Hash a managed directory tree, ignoring transient Python bytecode caches."""
    digest = hashlib.sha256()
    for current, dirs, files in os.walk(path, followlinks=False):
        base = Path(current)
        kept = []
        for name in sorted(dirs):
            if name in IGNORED_DIR_NAMES:
                continue
            child = base / name
            rel = child.relative_to(path).as_posix()
            if is_reparse(child):
                link = os.readlink(child) if child.is_symlink() else "reparse"
                digest.update(f"L\0{rel}\0{link}".encode())
            else:
                kept.append(name)
        dirs[:] = kept
        for name in sorted(files):
            if Path(name).suffix in IGNORED_FILE_SUFFIXES:
                continue
            child = base / name
            if is_reparse(child):
                raise RuntimeError(f"redirected file in managed directory: {child.name}")
            digest.update(f"F\0{child.relative_to(path).as_posix()}\0".encode())
            with child.open("rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(block)
    return digest.hexdigest()


def resource_digest(root_name: str, paths: list[str]) -> str:
    digest = hashlib.sha256()
    for relative in sorted(paths):
        source = ROOT / relative
        digest.update(relative.encode())
        digest.update(tree_digest(source).encode() if source.is_dir() else source.read_bytes())
    return digest.hexdigest()


def safe_target(dest: Path, name: str) -> Path:
    if not name or Path(name).is_absolute() or len(Path(name).parts) != 1 or name in {".", ".."}:
        raise RuntimeError(f"unsafe managed name: {name!r}")
    resolved_dest = dest.resolve()
    target = resolved_dest / name
    if target.parent != resolved_dest:
        raise RuntimeError(f"target escapes destination: {target}")
    return target


def read_state(dest: Path) -> dict:
    path = dest / STATE_NAME
    if is_reparse(path):
        raise RuntimeError("refusing redirected install state")
    if not path.is_file():
        return {"schema_version": 1, "managed": {}}
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("schema_version") != 1 or not isinstance(state.get("managed"), dict):
        raise RuntimeError(f"unsupported installer state: {path}")
    return state


def remove_managed(dest: Path, name: str, record: dict, dry_run: bool) -> None:
    target = safe_target(dest, name)
    if not target.exists() and not is_reparse(target):
        return
    if is_reparse(target):
        raw_source = record.get("source", "")
        resolved_target = _safe_resolve(target)
        resolved_source = _safe_resolve(Path(raw_source)) if raw_source else None
        if not raw_source or resolved_target is None or resolved_source is None or resolved_target != resolved_source:
            raise RuntimeError(f"refusing to remove retargeted link or junction: {target}")
        if not dry_run:
            target.unlink() if target.is_symlink() else os.rmdir(target)
        return
    if record.get("mode") not in {"copy", "resource"} or not target.is_dir():
        raise RuntimeError(f"refusing to remove unrecognized target: {target}")
    if tree_digest(target) != record.get("digest"):
        raise RuntimeError(f"refusing to overwrite modified managed directory: {target}")
    if not dry_run:
        shutil.rmtree(target)


def create_link(source: Path, target: Path) -> str:
    if os.name != "nt":
        os.symlink(source, target, target_is_directory=True)
        return "link"
    # Paths are data passed to PowerShell, never interpolated into CMD syntax.
    env = dict(os.environ, LJ_JUNCTION_SOURCE=str(source), LJ_JUNCTION_TARGET=str(target))
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "$ErrorActionPreference='Stop'; New-Item -ItemType Junction "
         "-Path $env:LJ_JUNCTION_TARGET -Target $env:LJ_JUNCTION_SOURCE | Out-Null"],
        env=env, capture_output=True, text=True, check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    return "junction"


def install_one(source: Path, target: Path, mode: str, dry_run: bool) -> dict:
    if dry_run:
        return {"mode": mode, "source": str(source)}
    if mode == "link":
        actual_mode = create_link(source, target)
        return {"mode": actual_mode, "source": str(source)}
    temp_dir = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=target.parent))
    staged = temp_dir / target.name
    try:
        shutil.copytree(source, staged, symlinks=True, ignore=COPY_IGNORE)
        replace_staged_directory(staged, target)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    return {"mode": "copy", "source": str(source), "digest": tree_digest(target)}


def install_resource_shadow(root_name: str, paths: list[str], target: Path, dry_run: bool) -> dict:
    """Materialize selected non-skill resource directories (such as templates/)."""
    if dry_run:
        return {"mode": "resource", "source": str(ROOT / root_name), "paths": paths,
                "source_digest": resource_digest(root_name, paths)}
    temp_dir = Path(tempfile.mkdtemp(prefix=f".{root_name}-", dir=target.parent))
    staged = temp_dir / root_name
    staged.mkdir()
    try:
        for relative in paths:
            source = ROOT / relative
            destination = staged / Path(relative).relative_to(root_name)
            if source.is_dir():
                shutil.copytree(source, destination, symlinks=True, ignore=COPY_IGNORE)
            elif source.is_file():
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
            else:
                raise RuntimeError(f"inventoried resource is missing: {source}")
        replace_staged_directory(staged, target)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    return {"mode": "resource", "source": str(ROOT / root_name), "paths": paths,
            "source_digest": resource_digest(root_name, paths),
            "digest": tree_digest(target)}


def selected_names(data: dict, profile: str, optional: list[str]) -> list[str]:
    if profile not in data["profiles"]:
        raise ValueError(f"unknown profile: {profile}")
    # Former option names can select an existing canonical entry, never an
    # additional SKILL.md. Fresh inventories publish one trigger per skill.
    aliases = {Path(p).parts[0]: owner for owner, paths in data.get("resource_closure", {}).items()
               for p in paths}
    optional = [aliases.get(n, n) for n in optional]
    unknown = sorted(set(optional) - set(data["profiles"]["full"]))
    if unknown:
        raise ValueError("unknown optional skill(s): " + ", ".join(unknown))
    return list(dict.fromkeys(data["profiles"][profile] + optional))


def standalone_names(data: dict, names: list[str]) -> list[str]:
    unknown = sorted(set(names) - set(data["profiles"]["full"]))
    if unknown:
        raise ValueError("--only on a fresh destination requires skill names: " + ", ".join(unknown))
    return list(dict.fromkeys(names))


def install_dest(dest: Path, names: list[str], mode: str, uninstall: bool, dry_run: bool,
                 data: dict, adopt_existing: bool = False, only: list[str] | None = None) -> None:
    if dest.resolve() == ROOT.resolve() or dest.resolve().is_relative_to(ROOT.resolve()):
        raise RuntimeError("installation destination must be outside the source checkout")
    if dry_run:
        return _install(dest, names, mode, uninstall, dry_run, data, adopt_existing, only)
    with writer_lock(dest / STATE_NAME):
        _install(dest, names, mode, uninstall, dry_run, data, adopt_existing, only)


def _install(dest, names, mode, uninstall, dry_run, data, adopt_existing, only):
    state_digest = digest_or_missing(dest / STATE_NAME)
    state = read_state(dest) if dest.exists() else {"schema_version": 1, "managed": {}}
    managed = state["managed"]
    if only and (uninstall or adopt_existing):
        raise RuntimeError("--only cannot be combined with --uninstall or --adopt-existing")
    refresh = bool(only and state_digest != "missing")
    if only and not refresh:
        names = standalone_names(data, only)
    # Old public inventories listed a now-private extension as retired.
    # Relinquish ownership without touching that extension's files.
    managed.pop("lj-sync", None)
    shadows: dict[str, list[str]] = {}
    if not uninstall:
        for skill in names:
            for relative in data.get("resource_closure", {}).get(skill, []):
                root_name = Path(relative).parts[0]
                if root_name not in names:
                    shadows.setdefault(root_name, []).append(relative)
        if mode != "link":
            for relative in data.get("templates", []):
                shadows.setdefault(Path(relative).parts[0], []).append(relative)
        for relative in data.get("template_closure", []):
            root_name = Path(relative).parts[0]
            if root_name not in names:
                shadows.setdefault(root_name, []).append(relative)
    linked_shared = list(data.get("shared", []))
    if not uninstall and mode == "link" and data.get("templates") and "templates" not in linked_shared:
        linked_shared.append("templates")
    desired = [] if uninstall else names + linked_shared + sorted(shadows)
    if refresh:
        promoted = any(managed.get(name, {}).get("mode") == "resource" for name in names)
        needs_provider_tools = {"lj-search", "lj-fetch", "lj-capture"}.intersection(only)
        missing_shared = (needs_provider_tools and "_shared" not in only
                          and any(not (dest / "_shared" / name).is_file()
                                  for name in ("provider_tools.py", "url_policy.py")))
        # Discovery and its shared corpus index must agree on the role filter and cache schema.
        corpus_index = Path("_shared/corpus_index.py")
        stale_index = ("lj-search" in only and "_shared" not in only
                       and digest_or_missing(dest / corpus_index) != digest_or_missing(ROOT / corpus_index))
        if promoted or missing_shared or stale_index:
            raise ProfileUpgradeRequired(
                "--only would leave an incompatible skill layout or shared resources. "
                "Run a complete upgrade with --profile core or --profile full."
            )
        unavailable = sorted(set(only) - (set(desired) & managed.keys()))
        if unavailable:
            raise RuntimeError("--only requires directories already managed in this profile: "
                               + ", ".join(unavailable))
        desired = [name for name in desired if name in only]
    known = set().union(
        *map(set, data["profiles"].values()),
        data.get("shared", []),
        data.get("retired_names", []),
        (Path(path).parts[0] for group in data.get("resource_closure", {}).values() for path in group),
        (Path(path).parts[0] for path in data.get("template_closure", [])),
        (Path(path).parts[0] for path in data.get("templates", [])),
    )
    for name in desired:
        safe_target(dest, name)
        if name in shadows:
            for rel in shadows[name]:
                source = ROOT / rel
                if not source.exists() or not source.resolve().is_relative_to((ROOT / name).resolve()):
                    raise RuntimeError(f"invalid resource: {rel}")
        elif not (ROOT / name).is_dir() or (name.startswith("lj-") and declared_name(ROOT / name) != name):
            raise RuntimeError(f"invalid inventoried source: {name}")
    if adopt_existing:
        adopt_candidates = known - ({"_compat"} if mode == "link" else {"_compat", "templates"})
        for name in sorted(adopt_candidates):
            target = safe_target(dest, name)
            source = ROOT / name
            if name not in managed and source.exists() and (target.exists() or is_reparse(target)):
                if is_reparse(target) and _safe_resolve(target) == _safe_resolve(source):
                    managed[name] = {"mode": "junction" if not target.is_symlink() else "link",
                                     "source": str(source)}
    for name in list(managed):
        safe_target(dest, name)
        if name not in known:
            raise RuntimeError(f"state contains a name outside inventory: {name}")
    obsolete = [] if refresh else sorted(set(managed) - set(desired))
    # Preflight the complete operation before mutating any target.
    for name in obsolete:
        target = safe_target(dest, name)
        record = managed[name]
        if target.exists() or is_reparse(target):
            if is_reparse(target):
                raw_source = record.get("source", "")
                if not raw_source or _safe_resolve(target) != _safe_resolve(Path(raw_source)):
                    raise RuntimeError(f"refusing to remove retargeted link or junction: {target}")
                continue
            if record.get("mode") not in {"copy", "resource"} or tree_digest(target) != record.get("digest"):
                raise RuntimeError(f"refusing to overwrite modified managed directory: {target}")
    for name in desired:
        target = safe_target(dest, name)
        if not (target.exists() or is_reparse(target)) or name in managed:
            continue
        source = ROOT / name
        if (adopt_existing and name in known and source.exists() and is_reparse(target)
                and _safe_resolve(target) == _safe_resolve(source)):
            managed[name] = {"mode": "junction" if not target.is_symlink() else "link",
                             "source": str(source)}
        else:
            raise RuntimeError(f"refusing to overwrite unknown target: {target}")
    for name in desired:
        target = safe_target(dest, name)
        record = managed.get(name)
        if not record or not (target.exists() or is_reparse(target)):
            continue
        if is_reparse(target):
            raw_source = record.get("source", "")
            if not raw_source or _safe_resolve(target) != _safe_resolve(Path(raw_source)):
                raise RuntimeError(f"refusing to overwrite retargeted link or junction: {target}")
        elif record.get("mode") in {"copy", "resource"} and tree_digest(target) != record.get("digest"):
            raise RuntimeError(f"refusing to overwrite modified managed directory: {target}")
        elif record.get("mode") not in {"copy", "resource"}:
            raise RuntimeError(f"refusing to overwrite unrecognized target: {target}")
    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)
    for name in obsolete:
        print(f"  remove  {name}")
        remove_managed(dest, name, managed[name], dry_run)
        managed.pop(name, None)
    for name in desired:
        if name in shadows:
            target = safe_target(dest, name)
            if target.exists() or is_reparse(target):
                record = managed.get(name)
                expected_paths = sorted(set(shadows[name]))
                if (record.get("mode") == "resource" and record.get("paths") == expected_paths
                        and record.get("source_digest") == resource_digest(name, expected_paths)
                        and tree_digest(target) == record.get("digest")):
                    print(f"  ok      {name} (resources only)")
                    continue
                remove_managed(dest, name, record, dry_run)
            print(f"  resource {name}")
            paths = sorted(set(shadows[name]))
            managed[name] = install_resource_shadow(name, paths, target, dry_run)
            continue
        source, target = ROOT / name, safe_target(dest, name)
        if not source.is_dir():
            raise RuntimeError(f"inventoried source directory is missing: {source}")
        if name.startswith("lj-") and declared_name(source) != name:
            raise RuntimeError(f"frontmatter name mismatch: {source}")
        if target.exists() or is_reparse(target):
            record = managed.get(name)
            if (mode == "link" and record.get("mode") in {"link", "junction"} and is_reparse(target)
                    and target.resolve() == source.resolve()):
                print(f"  ok      {name}")
                continue
            if (mode == "copy" and record.get("mode") == "copy"
                    and tree_digest(target) == record.get("digest")
                    and tree_digest(source) == record.get("digest")):
                print(f"  ok      {name}")
                continue
            remove_managed(dest, name, record, dry_run)
        print(f"  {mode:7} {name}")
        managed[name] = install_one(source, target, mode, dry_run)
    if not dry_run:
        path = dest / STATE_NAME
        atomic_write(path, json.dumps(state, indent=2, ensure_ascii=False) + "\n", state_digest)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", choices=("link", "copy"), default="link")
    parser.add_argument("--profile", choices=("core", "full"), default="core")
    parser.add_argument("--optional", action="append", default=[], metavar="SKILL")
    parser.add_argument("--only", action="append", metavar="NAME",
                        help="install only the named skills on a fresh destination, or refresh named managed directories")
    parser.add_argument("--dest", action="append", default=[], type=Path)
    parser.add_argument("--with-agents", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--adopt-existing", action="store_true",
                        help="adopt only known links/junctions that resolve to this repository")
    parser.add_argument("--dry-run", "-n", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--check-host-topology", action="store_true",
                        help="check cross-client junctions and warn on physical copies")
    parser.add_argument("--host-root", action="append", type=Path,
                        help="host skills root to include in topology checks")
    parser.add_argument("--nsfc-root", type=Path,
                        help="optional root containing lj-nsfc and lj-nsfc-diagram")
    parser.add_argument("--private-root", type=Path,
                        help="optional root containing private overlay skills")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.check_host_topology:
        return host_topology_status(args.host_root, args.nsfc_root, args.private_root)
    if args.only and (args.uninstall or args.adopt_existing):
        parser.error("--only cannot be combined with --uninstall or --adopt-existing")
    data = inventory()
    try:
        names = selected_names(data, args.profile, args.optional)
        if args.list and args.only:
            names = standalone_names(data, args.only)
    except ValueError as exc:
        parser.error(str(exc))
    if args.list:
        print("\n".join(names))
        return 0
    dests = list(args.dest)
    if args.with_agents:
        dests.append(Path.home() / ".agents" / "skills")
    env_dests = os.environ.get("LJ_DESTS")
    if env_dests and not dests:
        dests.extend(Path(item) for item in env_dests.split(os.pathsep) if item)
    if not dests:
        auto = [
            Path(os.environ.get("CLAUDE_SKILLS_DIR", Path.home() / ".claude" / "skills")),
            Path(os.environ.get("CODEX_SKILLS_DIR", Path.home() / ".codex" / "skills")),
            Path(os.environ.get("OPENCODE_SKILLS_DIR", Path.home() / ".config" / "opencode" / "skills")),
            Path(os.environ.get("ANTIGRAVITY_SKILLS_DIR", Path.home() / ".gemini" / "config" / "skills")),
        ]
        dests.extend(path for path in auto if path.parent.is_dir())
    if not dests:
        parser.error("no installed tool target found; pass --dest DIR")
    for dest in dict.fromkeys(path.resolve() for path in dests):
        print(f"==> {dest}")
        try:
            install_dest(dest, names, args.mode, args.uninstall, args.dry_run, data,
                         args.adopt_existing, args.only)
        except ProfileUpgradeRequired as exc:
            parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
