"""Independent observations for reading, synthesis, analysis and manuscript audits.

A successful check is local to its axis. This code cannot approve a scientific
interpretation, grant publication rights, or execute an input's command.
"""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from functools import lru_cache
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


_DASH = str.maketrans("−–—", "---")
_SCALAR = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
_NUMBER = re.compile(rf"(?<![\d.+-])({_SCALAR})(?!\d|\.\d|[eE][+-]?\d)")
_SIGNS = {
    "increase": 1, "increased": 1, "up": 1, "higher": 1, "positive": 1, "+": 1, "上升": 1, "增加": 1,
    "decrease": -1, "decreased": -1, "down": -1, "lower": -1, "negative": -1, "-": -1, "下降": -1, "减少": -1,
    "unchanged": 0, "zero": 0, "no_change": 0, "不变": 0,
}


def normalize_signs(value: str) -> str:
    return re.sub(r"(?<![\w.])([+-])\s+(?=\d|\.\d)", r"\1", value.translate(_DASH))


def _math_text(value: Any) -> str:
    return " ".join(normalize_signs(str(value if value is not None else "")).casefold().split())


def _normalized(value: Any) -> str:
    return re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", _math_text(value))


def _number(value: Any) -> Decimal | None:
    token = _normalized(value)
    if len(token) > 80 or not _NUMBER.fullmatch(token):
        return None
    try:
        number = Decimal(token)
        return number if number.is_finite() and abs(number.adjusted()) <= 308 else None
    except InvalidOperation:
        return None


def _numbers(text: str) -> set[Decimal]:
    return {n for m in _NUMBER.finditer(_normalized(text)) if (n := _number(m[1])) is not None}


def _anchored(value: Any, passage: str) -> bool:
    word = _normalized(value)
    if _number(word) is not None:
        return _number(word) in _numbers(passage)
    # A 24-sample denominator must not match 124, -24 or a decimal suffix.
    left = r"(?<![a-z0-9.+-])" if word[:1].isdigit() else r"(?<![a-z0-9.])"
    return bool(word and re.search(left + re.escape(word) + r"(?![a-z0-9]|\.\d)", _normalized(passage)))


def excerpt_span(excerpt: str, quote: str) -> tuple[int, int] | None:
    """Require a unique literal subrow. Never drop a sign by cutting the left edge."""
    if not excerpt.strip():
        return None
    start = quote.find(excerpt)
    if start < 0 or quote.find(excerpt, start + 1) >= 0:
        return None
    from .anchors import check_token_edges
    end = start + len(excerpt)
    try:
        check_token_edges(quote, start, end)
    except ValueError:
        return None
    return start, end


def _unit_text(value: Any) -> str:
    # SI case matters (mg vs Mg). Only the micro glyph and spacing at a slash are interchangeable.
    return re.sub(r"\s*/\s*", "/", normalize_signs(str(value)).replace("µ", "u").replace("μ", "u").strip())


def _denominator_fields(row: dict[str, Any]) -> tuple[str, str]:
    # Existing cards may join two distinct source spans as "n = 24 samples (ug/L)".
    legacy = str(row.get("denominator_and_unit") or "").strip()
    if legacy == "unreported_in_source":
        legacy = ""
    suffix = re.fullmatch(r"(.+?)\s*\(([^()]+)\)", legacy)
    if not suffix:
        # A unit alone (or after a count) is also common on legacy cards.
        suffix = re.fullmatch(r"(.*?)(?:\s+|^)([A-Za-zμµ°%]+(?:\s*/\s*[A-Za-zμµ°%]+)+[²³23]?|"
                              r"[kMGmnμµu]?(?:g|L|m[²³23]?|mol)|%|°C)", legacy)
    denom = row.get("denominator", suffix[1] if suffix else legacy)
    unit = row.get("unit", suffix[2] if suffix else "")
    return str(denom if denom is not None else "").strip(), _unit_text(unit or "")


def _denominator_key(row: dict[str, Any]) -> tuple[str, str]:
    denom, unit = _denominator_fields(row)
    return re.sub(r"^n\s*=\s*(?=\d)", "", _normalized(denom)), unit


def _denominator_flags(row: dict[str, Any], passage: str) -> list[str]:
    denom, unit = _denominator_fields(row)
    flags = []
    if not denom and not unit:
        flags.append("denominator_missing")
    if denom and not _anchored(denom, passage):
        # A normalized n-prefix is admissible only with its count noun.
        if not (re.fullmatch(r"n\s*=\s*[\d,]+\s+[^\d]+", denom, re.I)
                and _anchored(_denominator_key(row)[0], passage)):
            flags.append("denominator_and_unit_unanchored")
    if unit and not re.search(r"(?<![a-zA-Zµμ/])" + re.escape(unit) + r"(?![a-zA-Z0-9²³/])", _unit_text(passage)):
        flags.append("unit_unanchored")
    return flags


def _simple_direction_hint(text: str) -> int:
    """Legacy alert for short, unambiguous clauses. Never supplies a checked numeric direction."""
    if len(text) > 140 or any(c in text for c in ",;:，；：") or text.count(". ") > 0:
        return 0
    up = bool(re.search(r"\b(?:increas(?:e|es|ing|ed)|rose|rising|higher|grew)\b|上升|增加|升高|增长", text, re.I))
    down = bool(re.search(r"\b(?:declin(?:e|es|ed|ing)|decreas(?:e|es|ed|ing)|fell|lower|reduced)\b|下降|降低|减少|减小", text, re.I))
    if up == down or re.search(r"\b(?:no|not|without|neither)\b|未|没有|并非", text, re.I):
        return 0
    return 1 if up else -1


def comparison_arms(row: dict[str, Any]) -> Any:
    if "comparison_arms" in row:
        return row["comparison_arms"]
    if "arm1" in row or "arm2" in row:
        return [row.get("arm1"), row.get("arm2")]
    return None


def _comparison_flags(quote: str, summary: str, proposed: dict[str, Any], direction: int | None) -> list[str]:
    kind = _normalized(proposed.get("comparison_type")).replace("-", "_")
    temporal = kind in {"before_after", "pre_post"} or bool(re.search(
        r"\b(?:before and after|pre[ /-]post|from \d[\d,.%]* to \d)\b|前后对比|(?:治理|干预|修复)后仍|从\s*[\d,.]+\s*[^。]{0,12}[降增升]至",
        summary, re.I))
    arms = comparison_arms(proposed)
    if arms is None and not temporal and kind not in {"between_subjects", "between_groups"}:
        return []
    if not isinstance(arms, list) or len(arms) != 2 or not all(isinstance(a, dict) for a in arms):
        return ["comparison_arms_missing"]
    flags: list[str] = []
    spans = []
    for arm in arms:
        excerpt = arm.get("excerpt") if isinstance(arm.get("excerpt"), str) else ""
        span = excerpt_span(excerpt, quote)
        if span is None:
            flags.append("comparison_excerpt_unanchored")
        else:
            spans.append(span)
        for name in ("subject", "time_window", "value", "outcome"):
            if name == "outcome" and not arm.get(name):
                continue
            if not _anchored(arm.get(name), excerpt):
                flags.append("comparison_" + name + "_unanchored")
        flags.extend("comparison_" + f for f in _denominator_flags(arm, excerpt))
        # A lone year or sample count cannot double as the outcome.
        value = _number(arm.get("value"))
        if value is not None and value in (_numbers(_denominator_key(arm)[0]) | _numbers(arm.get("time_window"))):
            if sum(_number(m[1]) == value for m in _NUMBER.finditer(_normalized(excerpt))) < 2:
                flags.append("comparison_value_ambiguous")
    if ((arms[0].get("excerpt") and arms[0].get("excerpt") == arms[1].get("excerpt"))
            or (len(spans) == 2 and max(s[0] for s in spans) < min(s[1] for s in spans))):
        flags.append("comparison_excerpts_overlap")
    left, right = arms
    subjects = [_normalized(a.get("subject")) for a in arms]
    windows = [_normalized(a.get("time_window")) for a in arms]
    if temporal:
        if subjects[0] != subjects[1]:
            flags.append("before_after_subject_changed")
        if windows[0] == windows[1]:
            flags.append("before_after_same_window")
        years = [re.fullmatch(r"(\d{4})(?:-(\d{4}))?", w) for w in windows]
        if (any(y and y[2] and y[2] < y[1] for y in years)
                or (all(years) and (years[0][2] or years[0][1]) >= years[1][1])):
            flags.append("before_after_time_order")
    elif kind in {"between_subjects", "between_groups"} and windows[0] != windows[1]:
        flags.append("comparison_time_window_changed")
    if proposed.get("subject") and _normalized(proposed["subject"]) != subjects[1]:
        flags.append("comparison_subject_mismatch")
    if proposed.get("comparator") and _normalized(proposed["comparator"]) != subjects[0]:
        flags.append("comparison_comparator_mismatch")
    target_denom, target_unit = _denominator_key(right)
    summary_denom, summary_unit = _denominator_key(proposed)
    if _denominator_key(left) != (target_denom, target_unit):
        flags.append("comparison_denominator_changed")
    if ((summary_denom and summary_denom != target_denom)
            or (summary_unit and summary_unit != target_unit)):
        flags.append("comparison_denominator_mismatch")
    if proposed.get("outcome") and _normalized(proposed["outcome"]) != _normalized(right.get("outcome")):
        flags.append("comparison_outcome_mismatch")
    if _normalized(left.get("outcome")) != _normalized(right.get("outcome")):
        flags.append("comparison_outcome_changed")
    a, b = (_number(arm.get("value")) for arm in arms)
    if a is None or b is None:
        flags.append("comparison_values_need_review")
    else:
        actual = (b > a) - (b < a)  # arm2 (target) relative to arm1 (reference)
        if direction is not None and direction != actual:
            flags.append("comparison_direction_conflict")
        elif direction is None and temporal and _simple_direction_hint(summary) not in (0, actual):
            flags.append("comparison_direction_conflict")
    return flags


def read_checks(quote: str, proposed: dict[str, Any], *, source_sha256: str = "") -> dict[str, Any]:
    """Called only after source matching. A local arithmetic result never supplies permission."""
    flags: list[str] = []
    summary = str(proposed.get("claim_summary") or "").strip()
    if _simple_direction_hint(summary):
        if re.search(r"\b(?:no|not|without|neither)\b|未|没有|并非", quote, re.I):
            flags.append("negation_review")
        if _simple_direction_hint(quote) * _simple_direction_hint(summary) == -1:
            flags.append("direction_conflict")
    label = _normalized(proposed.get("claimed_direction", proposed.get("direction")))
    direction = _SIGNS.get(label)
    if label and direction is None:
        flags.append("direction_ambiguous")
    arms = comparison_arms(proposed)
    has_pair = isinstance(arms, list) and len(arms) == 2 and all(
        isinstance(a, dict) and _number(a.get("value")) is not None for a in arms)
    estimate = _number(proposed.get("estimate"))
    if label and estimate is None and not has_pair:
        flags.append("claimed_direction_unbound")
        if direction is not None and _simple_direction_hint(quote) * direction == -1:
            flags.append("direction_conflict")
    if "estimate" in proposed:
        if estimate is None or estimate not in _numbers(quote):
            flags.append("estimate_unanchored")
        elif direction is not None:
            scale = _normalized(proposed.get("effect_scale", "signed"))
            if scale not in {"signed", "difference", "log_ratio", "ratio", "odds_ratio", "risk_ratio"}:
                flags.append("effect_scale_unknown")
            else:
                neutral = 1 if scale in {"ratio", "odds_ratio", "risk_ratio"} else 0
                if neutral and estimate < 0:
                    flags.append("invalid_ratio")
                elif (estimate > neutral) - (estimate < neutral) != direction:
                    flags.append("estimate_direction_conflict")
    for key in ("subject", "comparator", "time_window", "outcome"):
        if proposed.get(key) and not _anchored(proposed[key], quote):
            flags.append(key + "_unanchored")
    if any(_denominator_fields(proposed)) or not has_pair:
        flags.extend(_denominator_flags(proposed, quote))
    flags.extend(_comparison_flags(quote, summary, proposed, direction))
    if proposed.get("material_state") != "inspected":
        flags.append("incomplete_material")
    audit = numeric_audit(quote, proposed.get("numeric_checks"), source_sha256)
    if audit["status"] not in {"not_run", "consistent"}:
        flags.append("numeric_" + audit["status"])
    result = checks(quote_matched=True, interpretation="needs_review" if flags else "pending_review",
                    flags=list(dict.fromkeys(flags)))
    result["numeric_audit"] = audit
    return result


# Observations must occur in the matched passage, not elsewhere in the paper.
# Method settings (e.g. a test's sidedness) remain declared assumptions.
_OBSERVATIONS = set("""
stat_value p_reported df df1 df2 n n1 n2 n_declared n_independent_clusters df_reported
mean mean1 mean2 spread spread1 spread2 ci95_low ci95_high t_reported mean_str sd_str
reported_total baseline_or_a treatment_or_b reported_result parts
""".split())
_INTEGERS = {"n", "n1", "n2", "n_declared", "n_independent_clusters", "items", "n_parameters"}


# One reported test per excerpt. Bind roles to mathematical tokens rather than
# accepting a statistic, degrees of freedom or p value borrowed from a nearby row.
_STAT = re.compile(
    rf"(?<![a-z])(?P<kind>t|f|z|r|chi2|chisq|χ²|χ2)\s*(?:\((?P<df>[\d.,\s]+)\))?\s*=\s*"
    rf"(?P<value>{_SCALAR})(?!\d|\.\d)")
_P = re.compile(rf"\bp\s*([<>=])\s*({_SCALAR})(?!\d|\.\d|%)")


def _bind_stat(item: dict[str, Any], passage: str) -> None:
    text = _math_text(passage)
    tests, prob = list(_STAT.finditer(text)), list(_P.finditer(text))
    if len(tests) != 1 or len(prob) != 1:
        raise ValueError("need_one_reported_test_per_excerpt")
    test, p = tests[0], prob[0]
    # Only connect adjacent tokens. A p value in a different result (or row)
    # cannot silently supply this statistic, even in a multi-line excerpt.
    if not re.fullmatch(r"\s*[,;，；]?\s*(?:df\s*=\s*\d+(?:\.\d+)?\s*[,;，；]\s*)?",
                        text[test.end():p.start()]) or p.start() < test.end():
        raise ValueError("test_and_p_not_adjacent")
    if re.search(r"[\r\n]", passage):
        lines = [_math_text(line) for line in passage.splitlines()]
        if not any(_STAT.search(line) and _P.search(line) for line in lines):
            raise ValueError("test_and_p_on_different_lines")
    kinds = {"χ²": "chi2", "χ2": "chi2", "chisq": "chi2"}
    kind = kinds.get(test["kind"], test["kind"])
    declared = _normalized(item.get("stat_type"))
    if kind != kinds.get(declared, declared) or _number(test["value"]) != _number(item.get("stat_value")):
        raise ValueError("statistic_unanchored")
    if p[1] != item.get("p_operator", "=") or _number(p[2]) != _number(item.get("p_reported")):
        raise ValueError("p_operator_or_value_unanchored")
    keys = {"f": ("df1", "df2"), "z": ()}.get(kind, ("df",))
    given_df = test["df"].split(",") if test["df"] else re.findall(r"\bdf\s*=\s*(\d+(?:\.\d+)?)", text)
    if (len(given_df) != len(keys) or any(_number(num) != _number(item.get(k)) or not _number(num)
                                         for num, k in zip(given_df, keys))):
        raise ValueError("df_unanchored")
    if set(item).intersection({"df", "df1", "df2"}) != set(keys):
        raise ValueError("unexpected_df")
    item["stat_type"] = kind
    if (kind in {"f", "chi2"} and float(test["value"]) < 0) or (kind == "r" and abs(float(test["value"])) > 1):
        raise ValueError("invalid_statistic")
    for key, token in (("stat_str", test["value"]), ("p_str", p[2])):
        if key in item and Decimal(item[key]).as_tuple().exponent != Decimal(token).as_tuple().exponent:
            raise ValueError("rounding_input_mismatch")
        item[key] = token  # preserve printed precision even if JSON represented 1.70 as 1.7


def _checked_item(item: dict[str, Any], quote: str) -> dict[str, Any]:
    excerpt = item.get("excerpt", quote)
    if not isinstance(excerpt, str) or excerpt_span(excerpt, quote) is None:
        raise ValueError("excerpt_unanchored")
    if "tolerance" in item:
        raise ValueError("custom_tolerance_requires_review")
    supplied = _numbers(excerpt)
    normalized = dict(item)
    for key in ("two_tailed", "mutually_exclusive", "same_observation_unit"):
        if key in item and not isinstance(item[key], bool):
            raise ValueError("invalid_option")
    for key in (_OBSERVATIONS | _INTEGERS | {"alpha"}) & item.keys():
        values = item[key] if key == "parts" else [item[key]]
        if not isinstance(values, list) or not values:
            raise ValueError("invalid_input")
        clean = []
        for value in values:
            number = _number(value)
            if number is None:
                raise ValueError("invalid_input")
            bound_stat = item.get("check") == "statcheck_p" and key in {"df", "df1", "df2", "stat_value", "p_reported"}
            if key in _OBSERVATIONS and not bound_stat and number not in supplied:
                raise ValueError("value_unanchored")
            if key in _INTEGERS and (number <= 0 or int(number) != number):
                raise ValueError("invalid_count")
            if key == "p_reported" and not 0 <= number <= 1:
                raise ValueError("invalid_p")
            if key == "alpha" and not 0 < number < 1:
                raise ValueError("invalid_option")
            if key.startswith(("df", "spread")) and number < 0:
                raise ValueError("invalid_input")
            clean.append(int(number) if key in _INTEGERS else _normalized(value) if isinstance(value,str) else value)
        normalized[key] = clean if key == "parts" else clean[0]
    for fmt, value in (("stat_str", "stat_value"), ("p_str", "p_reported"), ("reported_str", "reported_result")):
        if fmt in item:
            if _number(item[fmt]) is None or _number(item[fmt]) != _number(item.get(value)):
                raise ValueError("rounding_input_mismatch")
            normalized[fmt] = _normalized(item[fmt])
    if item.get("check") == "statcheck_p":
        _bind_stat(normalized, excerpt)
    if item.get("check") == "df_sample_audit" and _normalized(item.get("design")) not in {
            "two_group_t", "paired_t", "anova_f", "linear_model"}:
        raise ValueError("unsupported_df_design")
    if item.get("check") == "df_sample_audit":
        if not {"n_declared", "n_independent_clusters"} & item.keys():
            raise ValueError("sample_count_missing")
        dfs = re.findall(r"\bdf\s*[:=]\s*(\d+(?:\.\d+)?)", _normalized(excerpt))
        if len(dfs) != 1 or _number(dfs[0]) != _number(item.get("df_reported")):
            raise ValueError("df_unanchored")
    if item.get("check") == "se_vs_sd_trap":
        if not {"ci95_low", "ci95_high"} <= item.keys() and not {"t_reported","p_reported"} & item.keys():
            raise ValueError("spread_reference_missing")
        label = _normalized(item.get("reported_spread_label"))
        if label not in {"sd", "se"} or not re.search(r"\b"+label+r"\b", excerpt, re.I):
            raise ValueError("spread_label_missing")
    return normalized


@lru_cache(maxsize=1)
def _numeric_engine():
    from . import numerics
    return numerics, sha256_file(Path(numerics.__file__))


def numeric_audit(quote: str, items: Any, source_sha256: str) -> dict[str, Any]:
    if items is None or items == []:
        return {"status": "not_run"}
    if not isinstance(items, list):
        return {"status": "needs_review", "reason": "expected_check_list"}
    try:
        encoded = json.dumps(items, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        engine, code_hash = _numeric_engine()
    except (ValueError, TypeError, ImportError, OSError):
        return {"status": "needs_review", "reason": "invalid_input_or_verifier_unavailable"}
    results = []
    for i, item in enumerate(items):
        try:
            if not isinstance(item, dict) or item.get("check") not in engine.DISPATCH:
                raise ValueError("unknown_check")
            if item["check"] == "transduce_estimand":
                raise ValueError("conversion_is_not_a_check")
            result = engine.run_batch([_checked_item(item, quote)])["results"][0]
            json.dumps(result, allow_nan=False)
        except (ValueError, TypeError, ArithmeticError) as exc:
            result = {"verdict": "error_invalid_input", "detail": str(exc)[:120]}
        results.append({**result, "index": i})
    verdicts = [r.get("verdict", "") for r in results]
    count = sum(v.startswith("confirmed_") for v in verdicts)
    status = "discrepancy" if count else "consistent" if all(v == "consistent" for v in verdicts) else "needs_review"
    return {"status": status, "schema_version": engine.VERIFIER_VERSION, "verifier_sha256": code_hash,
            "source_sha256": source_sha256, "quote_sha256": hashlib.sha256(quote.encode()).hexdigest(),
            "inputs_sha256": hashlib.sha256(encoded).hexdigest(), "total_checks": len(items),
            "confirmed_discrepancies": count, "results": results}


def comparison_proposal(row: dict[str, Any]) -> dict[str, Any]:
    """Retain only the inputs needed to recompute the interpretation flags."""
    fields = ("subject", "comparator", "time_window", "comparison_type", "outcome", "denominator",
              "denominator_and_unit", "unit", "estimate", "effect_scale", "claimed_direction", "direction")
    proposal = {key: row[key] for key in fields if key in row}
    arms = comparison_arms(row)
    if arms is not None:
        proposal["comparison_arms"] = arms
    return proposal


def evidence_digest(row: dict[str, Any]) -> str:
    """Detect stale handoffs without opening a path supplied by an RCS file."""
    payload = {k: row.get(k) for k in (
        "anchor", "claim_id", "study_cluster_id", "role", "match_basis", "md_sha256", "pdf_sha256", "md_file", "pdf_file", "page", "locator", "verbatim_quote",
        "claim_summary", "proposed_support_verdict", "epistemic_2d", "proposed_comparison", "numeric_checks",
        "work_cluster_id", "highlight_role", "locator_type", "quantitative_cues", "anti_generalization_slots",
    )}
    if "anchor_origin" in row:
        payload["anchor_origin"] = row["anchor_origin"]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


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
