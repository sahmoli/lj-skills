"""Independent observations for reading, synthesis, analysis and manuscript audits.

A successful check is local to its axis. This code cannot approve a scientific
interpretation, grant publication rights, or execute an input's command.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .store import sha256_file


def checks(*, quote_matched: bool | None = None, interpretation: str = "not_assessed",
           reproduction: str = "not_run", flags: list[str] | None = None) -> dict[str, Any]:
    return {
        "quote_matched": quote_matched,
        "interpretation": interpretation,
        "reproduction": reproduction,
        "use_permission": "not_granted",
        "flags": list(flags or []),
    }


def _direction(text: str) -> int:
    # Conservative triage only. Ambiguous wording always goes to review.
    up = bool(re.search(r"\b(?:increas(?:e|es|ing|ed)|rose|rising|higher|grew)\b|上升|增加|升高|增长", text, re.I))
    down = bool(re.search(r"\b(?:declin(?:e|es|ed|ing)|decreas(?:e|es|ed|ing)|fell|lower|reduced)\b|下降|降低|减少|减小", text, re.I))
    if up == down or re.search(r"\b(?:no|not|without|neither)\b|未|没有|并非", text, re.I):
        return 0
    return 1 if up else -1


def _normalized(value: Any) -> str:
    text = " ".join(str(value if value is not None else "").casefold().split())
    return re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)


def _anchored(value: Any, passage: str) -> bool:
    word = _normalized(value)
    left = r"(?<![a-z0-9.+−-])" if word[:1].isdigit() else r"(?<![a-z0-9.])"
    return bool(word and re.search(left + re.escape(word) +
                                   r"(?![a-z0-9]|\.\d)", _normalized(passage)))


def _comparison_flags(quote: str, summary: str, proposed: dict[str, Any]) -> list[str]:
    """Check two supplied row excerpts. Never infer subject identity from a shared page."""
    kind = _normalized(proposed.get("comparison_type")).replace("-", "_")
    temporal = kind in {"before_after", "pre_post"} or bool(re.search(
        r"\b(?:before and after|pre[ /-]post|from \d[\d,.%]* to \d)\b|前后对比|(?:治理|干预|修复)后仍|从\s*[\d,.]+\s*[^。]{0,12}[降增升]至",
        summary, re.I))
    arms = proposed.get("comparison_arms")
    if arms is None and not temporal and kind not in {"between_subjects", "between_groups"}:
        return []
    if not isinstance(arms, list) or len(arms) != 2 or not all(isinstance(a, dict) for a in arms):
        return ["comparison_arms_missing"]
    flags = []
    spans = []
    for arm in arms:
        excerpt = arm.get("excerpt")
        if not isinstance(excerpt, str):
            excerpt = ""
        start = quote.find(excerpt)
        if not excerpt or start < 0 or quote.find(excerpt, start + 1) >= 0:
            flags.append("comparison_excerpt_unanchored")
        else:
            spans.append((start, start + len(excerpt)))
        if arm.get("outcome") and not _anchored(arm["outcome"], excerpt):
            flags.append("comparison_outcome_unanchored")
        for name in ("subject", "time_window", "value", "denominator_and_unit"):
            if not _anchored(arm.get(name), excerpt):
                flags.append("comparison_" + name + "_unanchored")
    if len(spans) == 2 and max(s[0] for s in spans) < min(s[1] for s in spans):
        flags.append("comparison_excerpts_overlap")
    left, right = arms
    if temporal:
        if _normalized(left.get("subject")) != _normalized(right.get("subject")):
            flags.append("before_after_subject_changed")
        earlier, later = (_normalized(arm.get("time_window")) for arm in arms)
        if earlier == later:
            flags.append("before_after_same_window")
        elif all(re.fullmatch(r"[0-9]{4}", year) for year in (earlier, later)) and earlier > later:
            flags.append("before_after_reversed_window")
        try:
            a, b = (float(_normalized(arm.get("value"))) for arm in arms)
            direction = _direction(summary)
            if direction and (b - a) * direction <= 0:
                flags.append("comparison_direction_conflict")
        except (ValueError, OverflowError):
            flags.append("comparison_values_need_review")
    if _normalized(left.get("denominator_and_unit")) != _normalized(right.get("denominator_and_unit")):
        flags.append("comparison_denominator_changed")
    if _normalized(left.get("outcome")) != _normalized(right.get("outcome")):
        flags.append("comparison_outcome_changed")
    return list(dict.fromkeys(flags))


def read_checks(quote: str, proposed: dict[str, Any]) -> dict[str, Any]:
    """Run only after an independent source substring check. Never echo supplied approvals."""
    flags: list[str] = []
    summary = str(proposed.get("claim_summary") or "").strip()
    if summary and re.search(r"\b(?:no|not|without|neither)\b|未|没有|并非", quote, re.I) and _direction(summary):
        flags.append("negation_review")
    if summary and _direction(quote) * _direction(summary) == -1:
        flags.append("direction_conflict")
    for key in ("denominator_and_unit", "subject", "comparator", "time_window"):
        value = str(proposed.get(key) or "").strip()
        if not value or value == "unreported_in_source":
            if key == "denominator_and_unit":
                flags.append("denominator_missing")
            continue
        if not _anchored(value, quote):
            flags.append(key + "_unanchored")
    flags.extend(_comparison_flags(quote, summary, proposed))
    if proposed.get("material_state") != "inspected":
        flags.append("incomplete_material")
    return checks(quote_matched=True, interpretation="needs_review" if flags else "pending_review", flags=flags)


def canonical_ledger_hash(data: dict[str, Any]) -> str:
    # Preserve the old digest for simple v3 ledgers. Include all declared run inputs
    # (including nested parameters) without incorporating timestamps or the seal itself.
    payload = {
        "stage": data.get("stage"), "claim_ceiling": data.get("claim_ceiling"),
        "data_sha256": data.get("data_sha256", ""), "script_sha256": data.get("script_sha256", ""),
        "models": data.get("models", []),
    }
    for key in ("command", "deterministic", "seed", "random_seed", "design_spec_sha256", "design_sha256",
                "environment_sha256", "environment", "parameters", "run_manifest", "input_files",
                "data_path", "script_path", "design_spec_path", "environment_path", "tolerance",
                "analysis_data_sha256", "result_sha256", "result_path", "run_sha256", "run_manifest_sha256", "analysis_set"):
        if key in data:
            payload[key] = data[key]
    if data.get("schema_version") == "lj-results-ledger/v4":
        payload = {k: v for k, v in data.items() if k != "ledger_sha256"}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def input_digests(ledger: dict[str, Any], paths: dict[str, Path | None]) -> tuple[dict[str, str], list[str]]:
    """Only the operator supplies paths. No traversal of untrusted ledger filenames."""
    observed: dict[str, str] = {}
    errors: list[str] = []
    for key, path in paths.items():
        if path is None:
            continue
        if not path.is_file():
            errors.append(f"{key}: input missing")
            continue
        try:
            observed[key] = sha256_file(path)
        except OSError:
            errors.append(f"{key}: cannot read input")
            continue
        if str(ledger.get(key + "_sha256", "")).lower() != observed[key]:
            errors.append(f"{key}_sha256 does not match input bytes or was not supplied")
    return observed, errors
