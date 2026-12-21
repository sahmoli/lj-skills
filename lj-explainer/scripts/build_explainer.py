#!/usr/bin/env python3
"""Assemble a self-contained offline HTML5/SVG explainer from manifest + scene JS (v2.1).

Python 3.11+ standard library only.
Security & integrity properties:
  - Strict JSON parsing (rejects NaN / Infinity and duplicate object keys).
  - Single-pass slot substitution (never chained .replace() over inserted data).
  - Safe JSON script serialization (escapes <, >, &, U+2028, U+2029).
  - Rejects raw-text closing delimiters (</script, </style, <!--) in scene JS or overlay CSS.
  - Recursively allowlists public manifest fields (strips local paths & internal notes).
  - Rejects --demo when manifest.mode == "film".
  - Returns `artifact_sha256` (exact final HTML bytes) and `source_sha256`
    (digest of projected public manifest, scene JS, and overlay tokens/badge).
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_ROOT = HERE.parent
DEFAULT_SHELL = SKILL_ROOT / "templates" / "explainer-shell.html"

UNSAFE_SCRIPT_RE = re.compile(r"</script\b|<!--", re.I)
UNSAFE_STYLE_RE = re.compile(r"</style\b", re.I)
SLOT_RE = re.compile(
    r"__EX_LANG__|__EX_MODE__|__EX_TITLE__|/\* __EX_BRAND_CSS__ \*/|__EX_BRAND_BADGE__|__EX_HAS_BADGE__"
    r"|__EX_MANIFEST_JSON__|__EX_DEMO_FLAG__|/\* __EX_SCENE_JS__ \*/|__EX_SOURCE_HASH__"
)

PUBLIC_SOURCE_KEYS = ("title", "authors", "corresponding_authors", "year", "journal", "doi", "url", "full_text_verified")
PUBLIC_REP_KEYS = ("archetype", "master_stage", "strip_text_summary")
PUBLIC_ENTITY_KEYS = ("id", "role", "legend_label", "decorative")
PUBLIC_PARAM_KEYS = ("key", "label", "type", "min", "max", "step", "default", "options", "causal_note")
PUBLIC_NUMBER_KEYS = ("id", "value", "unit", "label", "source_loc", "exact_quote", "derivation", "inputs", "status")
PUBLIC_CLAIM_KEYS = ("id", "text", "source_loc", "entity_ids", "evidence_type")
PUBLIC_BEAT_KEYS = ("id", "title", "caption", "footer", "learning_purpose", "visual_mechanism", "entity_ids", "durationSec", "audioDurSec", "minHoldSec", "animDurationSec", "cueMarks", "audioDataUri")
PUBLIC_ASSET_KEYS = ("asset", "license", "attribution", "source_url")
PUBLIC_SERIES_KEYS = ("ep_label", "hub_url", "hub_label", "prev_url", "prev_label", "next_url", "next_label")


def _no_duplicate_keys_pairs(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate JSON key {k!r} is forbidden")
        out[k] = v
    return out


def parse_strict_json_text(raw: str) -> dict:
    def _reject_constant(token: str):
        raise ValueError(f"non-standard JSON constant {token!r} is forbidden")

    data = json.loads(raw, parse_constant=_reject_constant, object_pairs_hook=_no_duplicate_keys_pairs)
    if not isinstance(data, dict):
        raise ValueError("JSON root must be an object")
    return data


def load_strict_json(path: Path) -> dict:
    return parse_strict_json_text(path.read_text(encoding="utf-8"))


def _strip_css_comments_and_find_remote(css_text: str) -> list[str]:
    """String-safe O(N) scan for external URLs in CSS (@import or url(...))."""
    out: list[str] = []
    strings: list[str] = []
    n = len(css_text)
    i = 0
    while i < n:
        ch = css_text[i]
        if ch == "/" and i + 1 < n and css_text[i + 1] == "*":
            end = css_text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            out.append(" ")
        elif ch in ('"', "'"):
            q = ch
            i += 1
            buf = []
            while i < n:
                c = css_text[i]
                if c == "\\" and i + 1 < n:
                    buf.append(css_text[i + 1])
                    i += 2
                    continue
                if c == q:
                    i += 1
                    break
                buf.append(c)
                i += 1
            strings.append("".join(buf))
            out.append(f"\x00S{len(strings) - 1}\x00")
        else:
            out.append(ch)
            i += 1
    tokenized = "".join(out)
    restore = lambda s: re.sub(r"\x00S(\d+)\x00", lambda m: strings[int(m.group(1))], s)
    found: list[str] = []
    for m in re.finditer(r"@import\s+(?:url\(\s*)?([^\s;)]+)", tokenized, re.I):
        u = restore(m.group(1)).strip("\"' ")
        if re.match(r"^(?:https?:|//)", u, re.I):
            found.append(u)
    for m in re.finditer(r"url\(\s*([^)]+)\)", tokenized, re.I):
        u = restore(m.group(1)).strip("\"' ")
        if re.match(r"^(?:https?:|//)", u, re.I):
            found.append(u)
    return found


def _project_dict(obj: object, keys: tuple[str, ...]) -> dict:
    if not isinstance(obj, dict):
        return {}
    return {k: obj[k] for k in keys if k in obj}


def _project_list(items: object, keys: tuple[str, ...]) -> list[dict]:
    if not isinstance(items, list):
        return []
    return [_project_dict(item, keys) for item in items if isinstance(item, dict)]


def _clean_param_options(opts: object) -> list:
    if not isinstance(opts, list):
        return []
    out = []
    for item in opts:
        if isinstance(item, (str, int, float, bool)):
            out.append(item)
        elif isinstance(item, dict) and "value" in item:
            entry = {"value": item["value"]}
            if "label" in item and isinstance(item["label"], (str, int, float)):
                entry["label"] = item["label"]
            out.append(entry)
    return out


def _clean_str_list(items: object) -> list[str]:
    if not isinstance(items, list):
        return []
    return [str(x) for x in items if isinstance(x, str)]


def _clean_cue_marks(items: object) -> list[dict]:
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        if isinstance(item, dict):
            c = {k: item[k] for k in ("label", "u", "sec", "startSec", "endSec") if k in item and isinstance(item[k], (str, int, float))}
            if c:
                out.append(c)
    return out


def sanitize_public_manifest(manifest: dict) -> dict:
    """Deeply project allowlisted public fields only (zero arbitrary nested objects or local paths)."""
    params = []
    for p in _project_list(manifest.get("params", []), PUBLIC_PARAM_KEYS):
        if "options" in p:
            p["options"] = _clean_param_options(p["options"])
        params.append(p)
    numbers = []
    for n in _project_list(manifest.get("numbers", []), PUBLIC_NUMBER_KEYS):
        if "inputs" in n:
            n["inputs"] = _clean_str_list(n["inputs"])
        numbers.append(n)
    claims = []
    for c in _project_list(manifest.get("claims", []), PUBLIC_CLAIM_KEYS):
        if "entity_ids" in c:
            c["entity_ids"] = _clean_str_list(c["entity_ids"])
        claims.append(c)
    beats = []
    for b in _project_list(manifest.get("beats", []), PUBLIC_BEAT_KEYS):
        if "entity_ids" in b:
            b["entity_ids"] = _clean_str_list(b["entity_ids"])
        if "cueMarks" in b:
            b["cueMarks"] = _clean_cue_marks(b["cueMarks"])
        if "audioDataUri" in b:
            val = b["audioDataUri"]
            if not (isinstance(val, str) and val.startswith("data:audio/")):
                b.pop("audioDataUri", None)
        beats.append(b)
    out = {
        "schema_version": manifest.get("schema_version"),
        "id": manifest.get("id"),
        "title": manifest.get("title"),
        "mode": manifest.get("mode"),
        "lang": manifest.get("lang"),
        "source": _project_dict(manifest.get("source"), PUBLIC_SOURCE_KEYS),
        "core_finding": manifest.get("core_finding"),
        "representation": _project_dict(manifest.get("representation"), PUBLIC_REP_KEYS),
        "entities": _project_list(manifest.get("entities"), PUBLIC_ENTITY_KEYS),
        "params": params,
        "numbers": numbers,
        "claims": claims,
        "beats": beats,
    }
    if "third_party_assets" in manifest:
        out["third_party_assets"] = _project_list(manifest.get("third_party_assets"), PUBLIC_ASSET_KEYS)
    if isinstance(manifest.get("plates"), dict):
        clean_plates = {}
        for k, v in manifest["plates"].items():
            if isinstance(k, str) and isinstance(v, str) and re.match(r"^data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$", v):
                clean_plates[k] = v
        if clean_plates:
            out["plates"] = clean_plates
    if isinstance(manifest.get("series"), dict):
        s_clean = {}
        safe_rel_re = re.compile(r"^(?:\.\./|\./)?[A-Za-z0-9._/-]+\.html(?:[?#][A-Za-z0-9._=&%-]*)?$")
        for k in PUBLIC_SERIES_KEYS:
            v = manifest["series"].get(k)
            if isinstance(v, str) and v.strip():
                val = v.strip()
                if k.endswith("_url") and (any(ord(ch) < 32 for ch in val) or not safe_rel_re.fullmatch(val)):
                    continue
                s_clean[k] = val
        if s_clean:
            out["series"] = s_clean
    if type(manifest.get("sandbox_from_beat")) is int and manifest["sandbox_from_beat"] >= 0:
        out["sandbox_from_beat"] = manifest["sandbox_from_beat"]
    return out


def canonical_source_hash(manifest: dict, scene_js: str, brand_css: str, brand_badge: str = "") -> str:
    """SHA-256 over projected public manifest, scene JS, and overlay tokens/badge."""
    payload = json.dumps(
        {
            "public_manifest": sanitize_public_manifest(manifest),
            "scene_js": scene_js,
            "brand_css": brand_css,
            "brand_badge": brand_badge,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve_brand_dir(explicit: str | None) -> Path | None:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    for env in ("LJ_STUDIO_BRAND_DIR", "LJ_BRAND_DIR"):
        val = os.environ.get(env, "").strip()
        if val:
            candidates.append(Path(val) / "explainer")
    for c in candidates:
        if c.is_dir():
            return c
    return None


def load_overlay(brand_dir: Path | None) -> tuple[str, str, list[str]]:
    """Return (brand_css, brand_badge, warnings). Rejects remote URLs and unsafe delimiters."""
    if not brand_dir:
        return "", "", []
    warnings: list[str] = []
    brand_css = ""
    brand_badge = ""
    css_path = brand_dir / "tokens.css"
    if css_path.is_file():
        raw = css_path.read_text(encoding="utf-8")
        if UNSAFE_STYLE_RE.search(raw):
            warnings.append(f"overlay tokens.css rejected unsafe </style> delimiter ({css_path.name})")
        elif _strip_css_comments_and_find_remote(raw):
            warnings.append(f"overlay tokens.css ignored remote URL reference ({css_path.name})")
        else:
            brand_css = raw
    series_path = brand_dir / "series.json"
    if series_path.is_file():
        try:
            series = load_strict_json(series_path)
            brand_badge = str(series.get("badge_text", "")).strip()
        except (OSError, ValueError) as exc:
            warnings.append(f"could not parse overlay series.json: {exc}")
    policy_path = brand_dir / "policy.json"
    if policy_path.is_file():
        try:
            pol = load_strict_json(policy_path)
            for forbidden in ("disable_gnum", "disable_signoff", "disable_morph", "lower_font_floor"):
                if pol.get(forbidden):
                    warnings.append(f"overlay policy key {forbidden!r} is forbidden and ignored")
        except (OSError, ValueError) as exc:
            warnings.append(f"could not parse overlay policy.json: {exc}")
    return brand_css, brand_badge, warnings


def _safe_json_for_script(obj: dict) -> str:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def build_explainer(
    manifest_path: Path,
    scene_path: Path | None,
    out_path: Path,
    brand_dir: Path | None = None,
    shell_path: Path = DEFAULT_SHELL,
    demo: bool = False,
) -> dict:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest not found: {manifest_path}")
    manifest = load_strict_json(manifest_path)

    if demo and manifest.get("mode") == "film":
        raise ValueError("--demo is forbidden for film-mode manifests")

    if scene_path is not None:
        if not scene_path.is_file():
            raise FileNotFoundError(f"scene JS not found: {scene_path}")
        scene_js = scene_path.read_text(encoding="utf-8")
    elif demo:
        scene_js = ""
    else:
        raise ValueError("scene JS is required unless --demo is explicitly enabled")

    if UNSAFE_SCRIPT_RE.search(scene_js):
        raise ValueError("scene JS contains unsafe raw-text delimiter (</script or <!--)")

    if not demo:
        if "__EX_COMPUTE_STATE__" not in scene_js or "__EX_RENDER_STAGE__" not in scene_js:
            raise ValueError("scene JS must define both __EX_COMPUTE_STATE__ and __EX_RENDER_STAGE__ (or pass --demo)")

    resolved_brand = resolve_brand_dir(str(brand_dir) if brand_dir else None)
    brand_css, brand_badge, warnings = load_overlay(resolved_brand)
    source_hash = canonical_source_hash(manifest, scene_js, brand_css, brand_badge)
    public_manifest = sanitize_public_manifest(manifest)

    slots = {
        "__EX_LANG__": html.escape(str(manifest.get("lang", "en")), quote=True),
        "__EX_MODE__": html.escape(str(manifest.get("mode", "study")), quote=True),
        "__EX_TITLE__": html.escape(str(manifest.get("title", "Explainer"))),
        "/* __EX_BRAND_CSS__ */": brand_css,
        "__EX_BRAND_BADGE__": html.escape(brand_badge),
        "__EX_HAS_BADGE__": "1" if brand_badge else "0",
        "__EX_MANIFEST_JSON__": _safe_json_for_script(public_manifest),
        "__EX_DEMO_FLAG__": "true" if demo else "false",
        "/* __EX_SCENE_JS__ */": scene_js,
        "__EX_SOURCE_HASH__": source_hash,
    }
    shell = shell_path.read_text(encoding="utf-8")
    rendered = SLOT_RE.sub(lambda m: slots[m.group(0)], shell)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_bytes = rendered.encode("utf-8")
    out_path.write_bytes(out_bytes)
    artifact_hash = hashlib.sha256(out_bytes).hexdigest()

    return {
        "ok": True,
        "output": str(out_path),
        "mode": manifest.get("mode", "study"),
        "artifact_sha256": artifact_hash,
        "source_sha256": source_hash,
        "brand_overlay": str(resolved_brand) if resolved_brand else None,
        "demo": demo,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build an offline HTML5/SVG lj-explainer deliverable.")
    ap.add_argument("--manifest", required=True, type=Path, help="Path to manifest.json")
    ap.add_argument("--scene", type=Path, default=None, help="Scene JS implementing __EX_COMPUTE_STATE__ and __EX_RENDER_STAGE__")
    ap.add_argument("--out", required=True, type=Path, help="Output HTML path")
    ap.add_argument("--brand-dir", default=None, help="Optional brand overlay directory")
    ap.add_argument("--demo", action="store_true", help="Allow synthetic demo fallback scene (study mode only)")
    args = ap.parse_args(argv)

    try:
        result = build_explainer(
            args.manifest,
            args.scene,
            args.out,
            brand_dir=Path(args.brand_dir) if args.brand_dir else None,
            demo=args.demo,
        )
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
