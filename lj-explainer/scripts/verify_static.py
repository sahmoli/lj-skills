#!/usr/bin/env python3
"""Zero-dependency static QA gate for lj-explainer HTML artifacts & manifests (v2).

Enforces:
  - Strict JSON parsing (rejects NaN / Infinity) & full schema-equivalent validation
  - Single-tag HTMLParser extraction of #explainer-manifest + sidecar match check
  - Parser-based HTML + CSS offline integrity (ignores <a href> citations)
  - Film D1 real on-disk full-text & source-figure verification + blocking pilot/source_figure gates
  - Signed/decimal/scientific value+unit G-NUM grounding & verbatim quote inclusion check
  - CSS declaration anti-slop scan + CJK anti-NSimSun / font-synthesis checks
  - Breakable-space unit-split, reading speed (wpm/cpm/hold), and orphan checks
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from build_explainer import (  # noqa: E402
    _strip_css_comments_and_find_remote,
    file_sha256,
    load_strict_json,
    parse_strict_json_text,
    sanitize_public_manifest,
)

REQUIRED_KEYS = (
    "schema_version",
    "id",
    "title",
    "mode",
    "lang",
    "source",
    "core_finding",
    "representation",
    "entities",
    "numbers",
    "claims",
    "beats",
)
VALID_ARCHETYPES = {
    "spatial-dual",
    "unit-cohort",
    "conserved-flow",
    "axis-threshold",
    "math-morph",
    "matrix-comparison",
}
VALID_EVIDENCE = {"observed", "model_estimate", "theoretical", "counterfactual"}
VALID_NUM_STATUS = {"sourced", "derived_from_source", "unverified"}
RUBRIC_KEYS = ("finding", "process", "fidelity", "strip_text", "consistency", "clarity", "motion", "precedent_bar")

COLLAPSED_READOUT_RE = re.compile(r"(?<![A-Za-z0-9])\d+(?:\.\d+)?\s*·\s*\d+(?:\.\d+)?(?![A-Za-z0-9])")
NUM_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+\-−]?\.\d+)(?:[eE]([+\-−]?\d+))?"
    r"(?:[ \t\u00A0]*(%|km²|°C|mg/L|m/s|kg|mg|cm|mm|km|yrs|yr|m|s)(?![A-Za-z]))?"
)
BREAKABLE_UNIT_SPACE_RE = re.compile(r"\d[ \t]+(?:%|°C|km²|mg/L|m/s|kg|mg)\b|\d[ \t]+%(?!\w)")
SLOP_JS_PATTERNS = [
    ("slop.radial_pill", re.compile(r"\b(?:subjectPool|pill)\s*\(", re.I), "radial blur pill / oval subject spotlight helper is forbidden"),
]


class _ArtifactHTMLInspector(HTMLParser):
    """Single-pass HTMLParser extracting manifest scripts, styles, scripts, and external asset deps."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_tag: str | None = None
        self._in_manifest: bool = False
        self._buf: list[str] = []
        self.manifests: list[str] = []
        self.styles: list[str] = []
        self.inline_styles: list[str] = []
        self.scripts: list[str] = []
        self.visible_text: list[str] = []
        self.ext_deps: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        amap = {k.lower(): (v or "") for k, v in attrs if k}
        self._check_asset_attrs(t, amap)
        if "style" in amap and amap["style"].strip():
            self.inline_styles.append(amap["style"])
        if t == "script":
            self._in_tag = "script"
            self._buf = []
            self._in_manifest = (
                amap.get("id", "").strip() == "explainer-manifest"
                and amap.get("type", "").strip().lower() == "application/json"
            )
        elif t == "style":
            self._in_tag = "style"
            self._buf = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        amap = {k.lower(): (v or "") for k, v in attrs if k}
        self._check_asset_attrs(t, amap)
        if "style" in amap and amap["style"].strip():
            self.inline_styles.append(amap["style"])

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "script" and self._in_tag == "script":
            content = "".join(self._buf)
            if self._in_manifest:
                self.manifests.append(content)
            else:
                self.scripts.append(content)
            self._in_tag = None
            self._in_manifest = False
            self._buf = []
        elif t == "style" and self._in_tag == "style":
            self.styles.append("".join(self._buf))
            self._in_tag = None
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_tag in ("script", "style"):
            self._buf.append(data)
        else:
            self.visible_text.append(data)

    def _check_asset_attrs(self, t: str, amap: dict[str, str]) -> None:
        def _is_remote(u: str) -> bool:
            s = u.strip().lower()
            return s.startswith(("http://", "https://", "//"))

        if t in ("script", "img", "video", "audio", "source", "iframe", "embed", "track", "input"):
            for k in ("src", "poster"):
                if _is_remote(amap.get(k, "")):
                    self.ext_deps.append(f"<{t} {k}={amap[k][:72]!r}>")
            for k in ("srcset", "imagesrcset"):
                for cand in amap.get(k, "").split(","):
                    parts = cand.strip().split()
                    if parts and _is_remote(parts[0]):
                        self.ext_deps.append(f"<{t} {k}={parts[0][:72]!r}>")
        elif t == "object" and _is_remote(amap.get("data", "")):
            self.ext_deps.append(f"<object data={amap['data'][:72]!r}>")
        elif t == "link":
            rels = {r.lower() for r in amap.get("rel", "").split()}
            if rels & {"stylesheet", "preload", "modulepreload", "prefetch", "icon"}:
                if _is_remote(amap.get("href", "")):
                    self.ext_deps.append(f"<link href={amap['href'][:72]!r}>")


def _parse_css_decls(css_blocks: list[str], inline_styles: list[str]) -> list[tuple[str, str]]:
    """Strip /*...*/ comments and parse (prop, val) pairs cleanly without regex backtracking."""
    decls: list[tuple[str, str]] = []
    combined = "\n".join(css_blocks)
    combined = re.sub(r"/\*.*?\*/", " ", combined, flags=re.S)
    for block in re.findall(r"\{([^{}]*)\}", combined):
        for stmt in block.split(";"):
            if ":" in stmt:
                p, _, v = stmt.partition(":")
                decls.append((p.strip().lower(), v.strip()))
    for inl in inline_styles:
        cleaned = re.sub(r"/\*.*?\*/", " ", inl, flags=re.S)
        for stmt in cleaned.split(";"):
            if ":" in stmt:
                p, _, v = stmt.partition(":")
                decls.append((p.strip().lower(), v.strip()))
    return decls


def _is_real_bool(v) -> bool:
    return isinstance(v, bool)


def _is_finite_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _norm_num(raw_num: str, exp: str | None = None) -> str:
    s = raw_num.replace(",", "").replace("−", "-").strip()
    if exp:
        s += "e" + exp.replace("−", "-")
    try:
        d = Decimal(s)
        if not d.is_finite():
            return s
        # Format full exact precision without Decimal.normalize() rounding under default context
        txt = format(d, "f")
        if "." in txt:
            txt = txt.rstrip("0").rstrip(".")
        return "0" if txt in ("-0", "+0", "") else txt
    except InvalidOperation:
        return s


def _norm_unit(u: str | None) -> str:
    return (u or "").strip().casefold()


def _cjk_count(text: str) -> int:
    # PaperMotion heritage: numbers in Chinese captions read as ~2 chars each
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    nums = len(re.findall(r"\d+(?:[.,]\d+)*", text))
    return cjk + 2 * nums


def _en_words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9]+(?:['’\-–.][A-Za-z0-9]+)*", text)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("−", "-")).strip().casefold()


def _scan_js_remote_urls(scripts: list[str]) -> list[str]:
    hits: list[str] = []
    rx = re.compile(r"""["'`](https?://(?!www\.w3\.org/2000/svg|doi\.org/|json-schema\.org/)[^"'`\s]+)["'`]""", re.I)
    ext_rx = re.compile(r"\.(?:js|mjs|css|woff2?|ttf|otf|png|jpe?g|webp|svg|mp4|webm|json)(?:\?|$)", re.I)
    call_rx = re.compile(r"fetch\s*\(|import\s*\(|XMLHttpRequest|new\s+Image\b|src\s*=", re.I)
    for sc in scripts:
        for m in rx.finditer(sc):
            url = m.group(1)
            ctx = sc[max(0, m.start() - 40):m.end() + 12]
            if ext_rx.search(url) or call_rx.search(ctx):
                hits.append(url[:80])
    return hits


def check_artifact(
    html_path: Path | None,
    manifest_path: Path | None = None,
    scene_path: Path | None = None,
    source_text_path: Path | None = None,
    figures_dir: Path | None = None,
    mode_override: str | None = None,
) -> dict:
    errors: list[dict] = []
    warnings: list[dict] = []

    def err(code: str, msg: str) -> None:
        errors.append({"code": code, "msg": msg})

    def warn(code: str, msg: str) -> None:
        warnings.append({"code": code, "msg": msg})

    # Fail cleanly on missing explicitly supplied paths
    for label, p in (("html", html_path), ("manifest", manifest_path), ("scene", scene_path), ("source_text", source_text_path)):
        if p is not None and not p.is_file():
            err(f"io.missing_{label}", f"requested {label} file not found: {p}")

    if errors:
        return {"ok": False, "scope": "error", "error_count": len(errors), "warning_count": 0, "errors": errors, "warnings": warnings}

    scope = "artifact" if html_path is not None else "preflight-only"
    artifact_digest = file_sha256(html_path) if html_path is not None else None
    html_text = html_path.read_text(encoding="utf-8") if html_path is not None else ""
    insp: _ArtifactHTMLInspector | None = None
    embedded_manifest: dict | None = None

    if html_path is not None:
        if not html_text.strip():
            err("schema.empty_html", "HTML artifact is empty")
        else:
            insp = _ArtifactHTMLInspector()
            insp.feed(html_text)
            insp.close()
            if len(insp.manifests) != 1:
                err("schema.manifest_tag_count", f"expected exactly 1 <script id='explainer-manifest' type='application/json'>, found {len(insp.manifests)}")
            else:
                try:
                    embedded_manifest = parse_strict_json_text(insp.manifests[0].strip())
                except ValueError as exc:
                    err("schema.manifest_json_invalid", f"embedded manifest JSON invalid: {exc}")

    sidecar_manifest: dict | None = None
    if manifest_path is not None:
        try:
            sidecar_manifest = load_strict_json(manifest_path)
        except ValueError as exc:
            err("schema.sidecar_json_invalid", f"sidecar manifest JSON invalid: {exc}")

    # Sidecar vs embedded HTML consistency check
    if embedded_manifest is not None and sidecar_manifest is not None:
        if sanitize_public_manifest(sidecar_manifest) != embedded_manifest:
            err("artifact.manifest_mismatch", "embedded HTML manifest diverges from supplied sidecar manifest.json")

    manifest = sidecar_manifest if sidecar_manifest is not None else embedded_manifest
    if not isinstance(manifest, dict):
        err("schema.missing_manifest", "no valid manifest available to verify")
        return {"ok": False, "scope": scope, "artifact_sha256": artifact_digest, "error_count": len(errors), "warning_count": len(warnings), "errors": errors, "warnings": warnings}

    declared_mode = manifest.get("mode")
    if declared_mode not in ("study", "film"):
        err("schema.invalid_mode", f"manifest.mode must be 'study' or 'film', got {declared_mode!r}")
        mode = mode_override or "study"
    else:
        if mode_override == "study" and declared_mode == "film":
            err("mode.downgrade_forbidden", "cannot downgrade a 'film' manifest using --mode study")
        mode = mode_override or declared_mode

    # Required keys & strict schema validation
    for k in REQUIRED_KEYS:
        if k not in manifest:
            err("schema.missing_key", f"missing required manifest key: {k}")

    if type(manifest.get("schema_version")) is not int or manifest.get("schema_version") != 1:
        err("schema.version", f"schema_version must equal integer 1, got {manifest.get('schema_version')!r}")
    if manifest.get("lang") not in ("en", "zh"):
        err("schema.lang", f"lang must be 'en' or 'zh', got {manifest.get('lang')!r}")
    if not isinstance(manifest.get("core_finding"), str) or len(manifest["core_finding"].strip()) < 5:
        err("schema.core_finding", "core_finding must be a non-empty string (>=5 chars)")

    rep = manifest.get("representation")
    if not isinstance(rep, dict) or rep.get("archetype") not in VALID_ARCHETYPES:
        err("schema.bad_archetype", f"invalid representation.archetype: {rep.get('archetype') if isinstance(rep, dict) else rep!r}")

    # Entities
    entities = manifest.get("entities")
    known_entities: set[str] = set()
    if not isinstance(entities, list) or not entities:
        err("schema.empty_entities", "entities[] must be a non-empty array")
    else:
        for e in entities:
            eid = e.get("id") if isinstance(e, dict) else None
            if not isinstance(eid, str) or not eid.strip():
                err("schema.bad_entity", "every entity must have a non-empty string id")
            elif eid in known_entities:
                err("schema.dup_entity", f"duplicate entity id: {eid!r}")
            else:
                known_entities.add(eid)

    # Claims
    claims = manifest.get("claims")
    seen_claims: set[str] = set()
    if not isinstance(claims, list) or not claims:
        err("schema.empty_claims", "claims[] must be a non-empty array")
    else:
        for c in claims:
            if not isinstance(c, dict):
                err("schema.bad_claim", "claim entry must be an object")
                continue
            cid = c.get("id")
            if not isinstance(cid, str) or not cid.strip() or cid in seen_claims:
                err("schema.bad_claim_id", f"invalid or duplicate claim id: {cid!r}")
            else:
                seen_claims.add(cid)
            if c.get("evidence_type") not in VALID_EVIDENCE:
                err("schema.bad_evidence_type", f"claim {cid!r} has invalid evidence_type {c.get('evidence_type')!r}")
            ceids = c.get("entity_ids")
            if not isinstance(ceids, list) or not ceids:
                err("schema.claim_no_entities", f"claim {cid!r} must reference >= 1 entity_id")
            else:
                for eid in ceids:
                    if eid not in known_entities:
                        err("schema.claim_unknown_entity", f"claim {cid!r} references unknown entity {eid!r}")

    # Params conditional schema validation
    params = manifest.get("params", [])
    seen_params: set[str] = set()
    if not isinstance(params, list):
        err("schema.bad_params", "params must be an array")
    else:
        for p in params:
            if not isinstance(p, dict):
                err("schema.bad_param", "param entry must be an object")
                continue
            pk = p.get("key")
            pt = p.get("type")
            if not isinstance(pk, str) or not pk.strip() or pk in seen_params:
                err("schema.bad_param_key", f"invalid or duplicate param key: {pk!r}")
            else:
                seen_params.add(pk)
            if pt == "range":
                if not (_is_finite_num(p.get("min")) and _is_finite_num(p.get("max")) and _is_finite_num(p.get("step")) and _is_finite_num(p.get("default"))):
                    err("schema.bad_range_param", f"range param {pk!r} requires finite min/max/step/default")
                elif p["min"] >= p["max"] or p["step"] <= 0:
                    err("schema.bad_range_bounds", f"range param {pk!r} requires min < max and step > 0")
            elif pt == "toggle":
                if not _is_real_bool(p.get("default")):
                    err("schema.bad_toggle_param", f"toggle param {pk!r} requires boolean default")
            elif pt == "select":
                if not isinstance(p.get("options"), list) or not p["options"]:
                    err("schema.bad_select_param", f"select param {pk!r} requires non-empty options[]")
            else:
                err("schema.bad_param_type", f"param {pk!r} has invalid type {pt!r}")

    # Source & D1 evidence bundle resolution
    src = manifest.get("source")
    if not isinstance(src, dict):
        err("schema.bad_source", "source must be an object")
        src = {}
    ftv = src.get("full_text_verified")
    if not _is_real_bool(ftv):
        err("schema.bad_full_text_flag", "source.full_text_verified must be a literal boolean")

    base_dir = manifest_path.parent if manifest_path else (html_path.parent if html_path else Path.cwd())
    resolved_source_text: Path | None = source_text_path
    if resolved_source_text is None and isinstance(src.get("source_text"), str) and src["source_text"].strip():
        cand = Path(src["source_text"])
        resolved_source_text = cand if cand.is_absolute() else (base_dir / cand)

    source_corpus = ""
    if resolved_source_text is not None and resolved_source_text.is_file():
        source_corpus = resolved_source_text.read_text(encoding="utf-8")

    declared_fig_names: set[str] = set()
    if mode == "film":
        if html_text and "const DEMO_MODE = true;" in html_text:
            err("film.demo_forbidden", "film-mode artifact cannot be built with --demo synthetic fallback")
        if ftv is not True:
            err("gate.d1_no_full_text", "film mode requires source.full_text_verified === true")
        if not source_corpus.strip():
            err("gate.d1_missing_source_file", "film mode requires a readable full-text file (source.source_text or --source-text)")
        figs = src.get("source_figures")
        if not isinstance(figs, list) or not figs:
            err("gate.d1_no_figures", "film mode requires non-empty source.source_figures[]")
        else:
            fig_root = figures_dir or base_dir
            for fitem in figs:
                if not isinstance(fitem, str) or not fitem.strip():
                    err("gate.d1_bad_figure_entry", "source_figures[] entries must be non-empty strings")
                else:
                    declared_fig_names.add(fitem)
                    fp = Path(fitem)
                    if not fp.is_absolute():
                        fp = fig_root / fp
                    if not fp.is_file():
                        err("gate.d1_missing_figure_file", f"declared source figure not found on disk: {fitem}")

        design = manifest.get("design") if isinstance(manifest.get("design"), dict) else {}
        precs = design.get("precedents")
        if not isinstance(precs, list) or len([x for x in precs if isinstance(x, str) and x.strip()]) < 3:
            err("gate.d5_precedents", "film mode requires >= 3 non-empty visual precedents in design.precedents")
        rubric = design.get("rubric") if isinstance(design.get("rubric"), dict) else {}
        if not all(k in rubric for k in RUBRIC_KEYS):
            err("gate.d6_rubric_incomplete", "film mode requires all 8 design.rubric scores (0/1/2)")
        else:
            vals = [rubric[k] for k in RUBRIC_KEYS]
            if not all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 2 for v in vals):
                err("gate.d6_rubric_range", "all design.rubric scores must be integers in [0, 2]")
            else:
                if any(v == 0 for v in vals):
                    err("gate.d6_rubric_zero", "film mode rubric contains a 0 score")
                if sum(vals) < 12:
                    err("gate.d6_rubric_low", f"film mode rubric total {sum(vals)}/16 < 12")
        if design.get("pilot_approved") is not True:
            err("gate.d7_pilot_unapproved", "film mode requires design.pilot_approved === true (blocking)")

    # G-NUM source-number grounding (value + unit pairs + quote containment)
    numbers = manifest.get("numbers")
    registered_pairs: set[tuple[str, str]] = set()
    registered_unitless: set[str] = set()
    seen_num_ids: set[str] = set()
    norm_corpus = _norm_ws(source_corpus)

    if not isinstance(numbers, list):
        err("schema.bad_numbers", "numbers must be an array")
        numbers = []

    # Pre-collect all valid number IDs so derived_from_source inputs[] can be cross-checked
    all_num_ids = {str(x.get("id")) for x in numbers if isinstance(x, dict) and isinstance(x.get("id"), str) and x.get("id").strip()}

    for item in numbers:
        if not isinstance(item, dict):
            err("schema.bad_number_entry", "number entry must be an object")
            continue
        nid = item.get("id")
        if not isinstance(nid, str) or not nid.strip() or nid in seen_num_ids:
            err("schema.bad_number_id", f"invalid or duplicate number id: {nid!r}")
        else:
            seen_num_ids.add(nid)
        raw_val = str(item.get("value", "")).strip()
        norm_v = _norm_num(raw_val)
        unit = _norm_unit(item.get("unit"))
        if raw_val:
            registered_pairs.add((norm_v, unit))
            if not unit:
                registered_unitless.add(norm_v)
        status = item.get("status")
        if status not in VALID_NUM_STATUS:
            err("gnum.invalid_status", f"number {nid!r} has invalid status {status!r}")
            continue
        quote = str(item.get("exact_quote", "")).strip()
        if mode == "film":
            if status == "unverified":
                err("gnum.unverified_in_film", f"UNVERIFIED number {raw_val!r} is forbidden in film mode")
            if not str(item.get("source_loc", "")).strip():
                err("gnum.missing_loc", f"number {raw_val!r} lacks source_loc (page/table/fig)")
            if status == "derived_from_source":
                if not str(item.get("derivation", "")).strip():
                    err("gnum.missing_derivation", f"derived number {raw_val!r} requires explicit derivation formula")
                d_inputs = item.get("inputs")
                if not isinstance(d_inputs, list) or not d_inputs:
                    err("gnum.missing_derivation_inputs", f"derived number {raw_val!r} requires non-empty inputs[] ledger IDs")
                else:
                    for ref_id in d_inputs:
                        if not isinstance(ref_id, str) or ref_id not in all_num_ids or ref_id == nid:
                            err("gnum.unknown_derivation_input", f"derived number {raw_val!r} cites unknown/self input ID {ref_id!r}")
            elif status == "sourced":
                if not quote:
                    err("gnum.missing_quote", f"sourced number {raw_val!r} lacks exact_quote")
                elif norm_corpus:
                    nq = _norm_ws(quote)
                    if nq not in norm_corpus:
                        err("gnum.quote_mismatch", f"exact_quote for {raw_val!r} not found verbatim in source text")
                    # Strict exact (Decimal_value, unit) match inside exact_quote (12 kg cannot clear 12% OR unitless 12)
                    quote_pairs = {(_norm_num(m.group(1), m.group(2)), _norm_unit(m.group(3))) for m in NUM_UNIT_RE.finditer(quote)}
                    if (norm_v, unit) not in quote_pairs:
                        err("gnum.value_unit_not_in_quote", f"quantity {raw_val!r} (unit={unit!r}) does not match exact value+unit inside cited exact_quote")
        elif status == "unverified":
            warn("gnum.study_unverified", f"study mode number {raw_val!r} marked unverified")

    # Beats validation: pacing, subtitles, collapsed readouts, and value+unit G-NUM sweep
    beats = manifest.get("beats")
    lang = manifest.get("lang", "en")
    seen_beats: set[str] = set()
    if not isinstance(beats, list) or not beats:
        err("schema.empty_beats", "beats[] must be a non-empty array")
        beats = []

    for idx, beat in enumerate(beats):
        if not isinstance(beat, dict):
            err("schema.bad_beat", f"beat[{idx}] must be an object")
            continue
        bid = beat.get("id")
        if not isinstance(bid, str) or not bid.strip() or bid in seen_beats:
            err("schema.bad_beat_id", f"invalid or duplicate beat id: {bid!r}")
            bid = f"beat-{idx}"
        else:
            seen_beats.add(bid)

        cap = str(beat.get("caption", ""))
        title = str(beat.get("title", ""))
        footer = str(beat.get("footer", ""))
        raw_dur = beat.get("durationSec")
        if raw_dur is None:
            mh = beat.get("minHoldSec", 4.0)
            ad = beat.get("audioDurSec", 0.0)
            raw_dur = max(float(mh), float(ad) + 0.35) if (_is_finite_num(mh) and _is_finite_num(ad)) else None
        if not _is_finite_num(raw_dur):
            err("gpace.nonfinite_duration", f"beat {bid!r} has non-finite durationSec")
            dur = 0.0
        else:
            dur = float(raw_dur)
        raw_anim = beat.get("animDurationSec", 0.0)
        anim = float(raw_anim) if _is_finite_num(raw_anim) else 0.0
        hold = dur - anim

        beids = beat.get("entity_ids")
        if not isinstance(beids, list) or not beids:
            err("gmorph.no_entities", f"beat {bid!r} declares zero entity_ids")
        else:
            for eid in beids:
                if not isinstance(eid, str) or eid not in known_entities:
                    err("schema.unknown_entity", f"beat {bid!r} references undeclared entity {eid!r}")

        if mode == "film":
            sfig = str(beat.get("source_figure", "")).strip()
            if not sfig:
                err("gate.d4_no_source_figure", f"film beat {bid!r} lacks required source_figure mapping")
            elif declared_fig_names and sfig not in declared_fig_names:
                err("gate.d4_unknown_source_figure", f"film beat {bid!r} source_figure {sfig!r} not in source.source_figures[]")

        if dur < 2.8:
            err("gpace.duration_short", f"beat {bid!r} durationSec={dur:.2f} < 2.8s")
        if hold < 2.8:
            err("gpace.hold_short", f"beat {bid!r} net hold={hold:.2f}s < 2.8s after animation")

        if lang == "zh":
            cpm = _cjk_count(cap) / (dur / 60.0) if dur > 0 else 9999.0
            if cpm > 320.0:
                err("gpace.zh_fast", f"beat {bid!r} reading speed {cpm:.0f} cpm > 320")
            if _cjk_count(footer) > 55:
                err("gsub.footer_long", f"beat {bid!r} ZH footer exceeds 55 CJK chars")
            lines = [ln.strip() for ln in cap.splitlines() if ln.strip()]
            if len(lines) >= 2 and 0 < len(re.findall(r"[\u4e00-\u9fff]", lines[-1])) <= 2:
                err("gsub.zh_orphan", f"beat {bid!r} ZH caption ends on orphan line {lines[-1]!r}")
        else:
            wpm = len(_en_words(cap)) / (dur / 60.0) if dur > 0 else 9999.0
            if wpm > 200.0:
                err("gpace.en_fast", f"beat {bid!r} reading speed {wpm:.0f} wpm > 200")
            if len(footer) > 95:
                err("gsub.footer_long", f"beat {bid!r} EN footer exceeds 95 chars")
            lines = [ln.strip() for ln in cap.splitlines() if ln.strip()]
            if len(lines) >= 2 and len(_en_words(lines[-1])) == 1 and len(lines[-1]) <= 4:
                err("gsub.en_orphan", f"beat {bid!r} EN caption ends on orphan word {lines[-1]!r}")

        if BREAKABLE_UNIT_SPACE_RE.search(cap):
            warn("gsub.nbsp_unit", f"beat {bid!r} caption has breakable space between number and unit (use \\u00A0)")

        # Sweep title + caption for collapsed readouts and exact registered (value, unit) pairs
        combined_text = f"{title} {cap}"
        if COLLAPSED_READOUT_RE.search(combined_text):
            err("gnum.collapsed_readout", f"beat {bid!r} collapses values into ambiguous 'A · B' string")
        for m in NUM_UNIT_RE.finditer(combined_text):
            tok_v = _norm_num(m.group(1), m.group(2))
            tok_u = _norm_unit(m.group(3))
            # Exact unit match required when unit is present; unitless display token matches only unitless registered entry
            matched = (tok_v, tok_u) in registered_pairs
            if not matched:
                if mode == "film":
                    err("gnum.unregistered", f"beat {bid!r} mentions unregistered quantity {m.group(0)!r}")
                else:
                    warn("gnum.unregistered_study", f"beat {bid!r} mentions unregistered quantity {m.group(0)!r}")

    # Parser-based HTML / CSS / JS anti-slop & offline integrity audit
    styles_to_scan = list(insp.styles) if insp else []
    inline_to_scan = list(insp.inline_styles) if insp else []
    scripts_to_scan = list(insp.scripts) if insp else []
    if scene_path is not None:
        scripts_to_scan.append(scene_path.read_text(encoding="utf-8"))

    if insp is not None:
        if insp.ext_deps:
            err("offline.remote_html_asset", f"remote runtime HTML asset(s): {', '.join(insp.ext_deps[:4])}")
        css_remotes = _strip_css_comments_and_find_remote("\n".join(styles_to_scan))
        if css_remotes:
            err("offline.remote_css_asset", f"remote runtime CSS URL(s): {', '.join(css_remotes[:4])}")
        if "prefers-reduced-motion" not in html_text:
            err("a11y.reduced_motion", "missing prefers-reduced-motion handling")
        if "window.__seek" not in html_text:
            err("contract.missing_seek", "missing deterministic window.__seek hook")

    js_remotes = _scan_js_remote_urls(scripts_to_scan)
    if js_remotes:
        err("offline.remote_js_asset", f"remote runtime JS asset URL(s): {', '.join(js_remotes[:4])}")

    # Declaration-level CSS anti-slop scan (never false-positives 'text-shadow: none')
    for prop, val in _parse_css_decls(styles_to_scan, inline_to_scan):
        vl = val.lower()
        if prop == "text-shadow" and vl not in ("none", "initial", "inherit", "unset"):
            err("slop.text_shadow", f"text-shadow halo hack is forbidden ({val!r})")
        elif prop == "-webkit-text-stroke" and not re.fullmatch(r"0(?:px)?(?:\s+\S+)?|none", vl):
            err("slop.text_stroke", f"text stroke halo hack is forbidden ({val!r})")
        elif prop == "backdrop-filter" and "blur(" in vl:
            err("slop.blur_filter", f"blurred backdrop pill over stage is forbidden ({val!r})")

    # Also check JS string literals for inline style hacks (e.g. style="text-shadow: ...")
    js_blob = "\n".join(scripts_to_scan)
    for m in re.finditer(r"(text-shadow|-webkit-text-stroke|backdrop-filter)\s*:\s*([^;\"'`]+)", js_blob, re.I):
        p_l = m.group(1).lower()
        v_l = m.group(2).strip().lower()
        if p_l == "text-shadow" and v_l not in ("none", "initial", "inherit", "unset"):
            err("slop.text_shadow", f"JS sets forbidden text-shadow ({m.group(0)!r})")
        elif p_l == "-webkit-text-stroke" and not re.fullmatch(r"0(?:px)?(?:\s+\S+)?|none", v_l):
            err("slop.text_stroke", f"JS sets forbidden -webkit-text-stroke ({m.group(0)!r})")
        elif p_l == "backdrop-filter" and "blur(" in v_l:
            err("slop.blur_filter", f"JS sets forbidden backdrop-filter blur ({m.group(0)!r})")

    for code, rx, msg in SLOP_JS_PATTERNS:
        if rx.search(js_blob):
            err(code, msg)

    # Scoped Math.sin check: allow explicit analytical-equation block/file declaration for geometry/ODEs
    if "// analytical-equation-file" not in js_blob:
        for sin_m in re.finditer(r"Math\.sin\s*\(", js_blob):
            window_ctx = js_blob[max(0, sin_m.start() - 320):min(len(js_blob), sin_m.end() + 240)]
            if "analytical-equation" not in window_ctx:
                err("slop.math_sin", "Math.sin() curve found outside an explicit 'analytical-equation' series context")
                break

    return {
        "ok": len(errors) == 0,
        "scope": scope,
        "mode": mode,
        "artifact_sha256": artifact_digest,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Zero-dependency static QA gate for lj-explainer (v2).")
    ap.add_argument("html", nargs="?", type=Path, help="Built explainer HTML file")
    ap.add_argument("--manifest", type=Path, default=None, help="Optional standalone manifest.json")
    ap.add_argument("--scene", type=Path, default=None, help="Optional scene JS file")
    ap.add_argument("--source-text", type=Path, default=None, help="Full-text source file for verbatim G-NUM verification")
    ap.add_argument("--figures-dir", type=Path, default=None, help="Base directory for source_figures[]")
    ap.add_argument("--mode", choices=("study", "film"), default=None, help="Override mode (downgrading film -> study is rejected)")
    args = ap.parse_args(argv)

    result = check_artifact(
        html_path=args.html,
        manifest_path=args.manifest,
        scene_path=args.scene,
        source_text_path=args.source_text,
        figures_dir=args.figures_dir,
        mode_override=args.mode,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
