"""Check explicit manuscript spans against keyed results, without interpreting prose."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import re

from .anchors import identifier, locate
from .evidence_contract import canonical_ledger_hash
from .ledger import validate_ledger


def value_for(model: dict, estimate: dict, field: str):
    if field in ("n_analysis", "n_clusters"):
        return model[field]
    if field in ("lower", "upper"):
        return estimate["interval"][int(field == "upper")]
    if field in ("estimate", "se", "p_value", "numerator", "denominator", "weight", "delta_ic"):
        return estimate[field]
    raise ValueError("unsupported result field")


def _printed(value, digits: int, scale: int) -> str:
    if type(digits) is not int or not 0 <= digits <= 16 or type(value) not in (int, float):
        raise ValueError("invalid precision or result")
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("nonfinite result")
    with localcontext() as ctx:
        ctx.rounding = ROUND_HALF_EVEN
        return format(number * scale, f".{digits}f")


def check_bindings(raw: bytes, ledger: dict, request: dict) -> list[dict]:
    """A binding covers exactly one labelled result. Other sentences stay unverified."""
    if not isinstance(request, dict) or request.get("schema") != "lj-bindings/v1":
        raise ValueError("unsupported bindings schema")
    errors, _ = validate_ledger(ledger)
    if errors:
        raise ValueError("invalid result ledger")
    seal = canonical_ledger_hash(ledger)
    if ledger.get("ledger_sha256") != seal or request.get("ledger_sha256") != seal:
        raise ValueError("wrong ledger snapshot")
    records = request.get("bindings")
    if not isinstance(records, list) or not records:
        raise ValueError("missing result bindings")
    index = {(m["model_id"], e["term"]): (m, e) for m in ledger["models"] for e in m.get("estimates", [])}
    matched, ids, spans = [], set(), []
    for row in records:
        if not isinstance(row, dict):
            raise ValueError("invalid binding")
        cid = identifier(row["claim_id"], "claim_id")
        if cid in ids:
            raise ValueError("duplicate claim_id")
        ids.add(cid)
        model, estimate = index[(row["model_id"], row["term"])]
        if type(row.get("n")) is not int or row["n"] != model["n_analysis"]:
            raise ValueError("wrong analysis population")
        field = row["field"]
        value = value_for(model, estimate, field)
        unit = estimate.get("unit", "") if field in ("estimate", "lower", "upper", "se") else ""
        if not isinstance(unit, str) or row["unit"] != unit:
            raise ValueError("wrong unit")
        scale = row.get("scale", 1)
        if type(scale) is not int or (scale != 1 and not (
                scale == 100 and field in ("estimate", "lower", "upper", "se")
                and unit == "proportion")):
            raise ValueError("invalid scale conversion")
        label = identifier(estimate.get("label", row["term"]), "label")
        printed = _printed(value, row["digits"], scale)
        suffix = "%" if scale == 100 else unit
        # The target cannot supply its own group label. No extra groups, numbers
        # or qualifiers may be hidden between the label and the selected value.
        field_tag = "" if field == "estimate" else r"\s+" + re.escape(field)
        pattern = (re.escape(label) + field_tag + r"(?:\s+|\s*[:=：]\s*)" +
                   re.escape(printed) + (r"[ \t]*" + re.escape(suffix) if suffix else ""))
        exact = row["exact"]
        if not isinstance(exact, str) or not re.fullmatch(pattern, exact.replace("−", "-")):
            raise ValueError("label, value, field or unit mismatch")
        anchor = locate(raw, source_id=request["source_id"], claim_id=cid, exact=exact,
                        prefix=row.get("prefix", ""), suffix=row.get("suffix", ""), scope=row.get("scope"),
                        expected_sha256=request.get("source_sha256"))
        span = anchor["snapshot"]
        a, b = span["byte_start"], span["byte_end"]
        left, right = raw[:a].decode("utf-8"), raw[b:].decode("utf-8")
        if re.search(r"[\w-]$", left) or re.match(r"(?:[\w%²³]|[.,]\d|\s*%)", right):
            raise ValueError("partial label or numeric token")
        if any(a < stop and start < b for start, stop in spans):
            raise ValueError("overlapping result bindings")
        spans.append((a, b))
        matched.append({"model_id": row["model_id"], "term": row["term"], "field": field,
                        "anchor": anchor, "ledger_sha256": seal})
    return matched


def labelled_swaps(before: str, after: str, ledger: dict | None) -> list[str]:
    """Conservative diff alarm for explicit 'group value' permutations, never a proof."""
    number = r"[-+−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?%?"
    labels = {str(e.get("label") or e["term"]) for m in (ledger or {}).get("models", [])
              for e in m.get("estimates", []) if e.get("term")}
    pattern = "|".join(re.escape(t) for t in sorted(labels, key=len, reverse=True)) if labels else r"[^\W\d]\w*"
    pairs = re.compile(r"(?<!\w)(" + pattern + r")(?:\s+|\s*[:=：]\s*)(" + number + r")(?!\w)", re.I)

    def groups(text):
        found = {}
        for name, value in pairs.findall(text):
            found.setdefault(name.lower(), []).append(value.replace("−", "-"))
        return {k: sorted(v) for k, v in found.items()}

    old, new = groups(before), groups(after)
    moved = [key for key in old.keys() & new.keys() if old[key] != new[key]]
    if (len(moved) >= 2 and sorted(v for k in moved for v in old[k]) ==
            sorted(v for k in moved for v in new[k])):
        return sorted(moved)
    return []
