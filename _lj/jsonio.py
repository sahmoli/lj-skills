"""Unambiguous UTF-8 data exchange across the local tools."""
from __future__ import annotations

import json
import math


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("nonfinite JSON number")
    return value


def loads(raw: bytes | str):
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig")
    try:
        return json.loads(raw.removeprefix("\ufeff"), object_pairs_hook=_unique,
                          parse_float=_number, parse_constant=_number)
    except RecursionError as exc:
        raise ValueError("nested JSON too deep") from exc
