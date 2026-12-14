"""Locate a selector in UTF-8 source bytes. A match never grants semantic approval."""
from __future__ import annotations

import hashlib
import json
import re

PAGE = re.compile(r"<!--\s*pdf-p([0-9]+)\s*-->")
TIME = re.compile(r"<!--\s*audio-t(\d\d+:[0-5]\d:[0-5]\d)\s*-->")
HEADING = re.compile(r"(?m)^(#{1,6})[ \t]+(.+?)\s*$")
DIGEST = re.compile(r"[0-9a-f]{64}")


def identifier(value, kind="id"):
    if not isinstance(value, str) or not value.strip() or value.strip() != value or any(
            ord(ch) < 32 for ch in value):
        raise ValueError(f"missing or ambiguous {kind}")
    return value


def _lf(value):
    if not isinstance(value, str):
        raise ValueError("expected text selector")
    return value.replace("\r\n", "\n")


def _bounds(text: str, scope: dict) -> tuple[int, int]:
    """Reject nonexistent or duplicated structural locators. Skip metadata."""
    start = 0
    if text.startswith("---\n"):
        end = re.search(r"(?m)^(?:---|\.\.\.)[ \t]*$", text[4:])
        if end is None:
            raise ValueError("frontmatter has no end")
        start = 4 + end.end()
    if not scope:
        return start, len(text)
    if len(scope) != 1:
        raise ValueError("choose one structural locator")
    kind, requested = next(iter(scope.items()))
    if kind == "page":
        if type(requested) is not int or requested <= 0:
            raise ValueError("invalid page number")
        marks = [(int(m[1]), m.start(), m.end()) for m in PAGE.finditer(text, start)]
        if not marks:  # Legacy extracts use level-two page headings.
            legacy = re.compile(r"(?m)^##[ \t]+Page[ \t]+(\d+)\b.*$")
            marks = [(int(m[1]), m.start(), m.end()) for m in legacy.finditer(text, start)]
    elif kind == "time":
        marks = [(m[1], m.start(), m.end()) for m in TIME.finditer(text, start)]
    elif kind == "jats":
        pattern = re.compile(r"<!--\s*jats-sec:([^\s>]+?)\s*-->")
        marks = [(m[1], m.start(), m.end()) for m in pattern.finditer(text, start)]
    elif kind == "section":
        marks = [(m[2].strip(), m.start(), m.end()) for m in HEADING.finditer(text, start)]
    else:
        raise ValueError("unknown locator")
    found = [i for i, (name, _, _) in enumerate(marks) if name == requested]
    if len(found) != 1:
        raise ValueError(f"cited page {requested} does not exist or is duplicated" if kind == "page" else f"{kind} absent or ambiguous")
    i = found[0]
    return marks[i][2], marks[i+1][1] if i+1 < len(marks) else len(text)


def check_token_edges(text: str, start: int, end: int) -> None:
    """Don't validate a clipped number, comparator, sign or unit exponent as a full token."""
    quote = text[start:end]
    left = text[:start]
    right = text[end:]
    # Leading whitespace cannot be used to leave a detached minus outside
    # a selector. A page comment ending in "-->" is not an inequality.
    if re.match(r"\s*(?:\d|\.\d)", quote) and re.search(r"[-+−–—±]\s*$", left):
        raise ValueError("numeric sign clipped at start")
    if quote[0].isdecimal() or re.match(r"\.\d", quote):
        if (re.search(r"[\d.+−<>=≤≥±≈≠-]$", left) or re.search(r"[+−<>≤≥±≈≠-][ \t]+$", left)
                or re.search(r"\d,$", left)):
            raise ValueError("numeric token clipped at start")
    if ((quote[-1].isdecimal() and re.match(r"\d|[.,]\d|[eE][+\-−]?\d|[%‰]", right))
            or (quote[-1].isalpha() and re.match(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]", right))):
        raise ValueError("numeric token clipped at end")


def locate(raw: bytes, *, source_id: str, exact: str, claim_id: str | None = None,
           prefix: str = "", suffix: str = "", scope: dict | None = None,
           expected_sha256: str | None = None) -> dict:
    """Only CRLF/LF transport differs. No NFKC, case folding or whitespace collapse."""
    source_id = identifier(source_id, "source_id")
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise RuntimeError("409: source changed")
    if scope is None:
        scope = {}
    if not isinstance(scope, dict):
        raise ValueError("expected structural locator")
    exact, prefix, suffix = map(_lf, (exact, prefix, suffix))
    if not exact.strip():
        raise ValueError("empty quote")
    original = raw.decode("utf-8-sig")
    text = _lf(original)
    lo, hi = _bounds(text, scope)
    needle = prefix + exact + suffix
    i = text.find(needle, lo, hi)
    if i == -1:
        raise ValueError("quote not found in specified scope")
    if text.find(needle, i + 1, hi) != -1:
        raise ValueError("ambiguous quote: supply prefix, suffix or narrower scope")
    start = i + len(prefix)
    end = start + len(exact)
    check_token_edges(text, start, end)
    # Differences in character indices are precisely the CR bytes of CRLFs.
    def byte_index(pos):
        if "\r\n" not in original:
            n = pos
        else:
            # Handle mixed newline files without normalizing the source bytes.
            n = pos
            for match in re.finditer("\r\n", original):
                if match.start() >= n:
                    break
                n += 1
        return (3 if raw.startswith(b"\xef\xbb\xbf") else 0) + len(original[:n].encode("utf-8"))

    a, b = byte_index(start), byte_index(end)
    if _lf(raw[a:b].decode("utf-8")) != exact:
        raise ValueError("source byte mapping failed")
    selector = {"type": "TextQuoteSelector", "exact": exact, "prefix": prefix, "suffix": suffix}
    if claim_id is None:
        key = json.dumps([source_id, scope, selector], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        claim_id = "q-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    return {
        "schema": "lj-anchor/v1", "source_id": source_id, "claim_id": identifier(claim_id, "claim_id"),
        "scope": scope, "selector": selector,
        "snapshot": {"sha256": digest, "byte_start": a, "byte_end": b},
    }


def replay(raw: bytes, anchor: dict, *, relocate=False) -> dict:
    """Frozen replay validates both selector and bytes. Relocation is always a new review."""
    if not isinstance(anchor, dict) or anchor.get("schema") != "lj-anchor/v1":
        raise ValueError("unknown anchor schema")
    selector, previous = anchor["selector"], anchor["snapshot"]
    if (not isinstance(selector, dict) or selector.get("type") != "TextQuoteSelector"
            or not isinstance(previous, dict) or not DIGEST.fullmatch(str(previous.get("sha256", "")))
            or any(type(previous.get(k)) is not int for k in ("byte_start", "byte_end"))
            or not 0 <= previous["byte_start"] < previous["byte_end"]):
        raise ValueError("invalid selector or snapshot")
    new = locate(raw, source_id=anchor["source_id"], claim_id=identifier(anchor["claim_id"]),
                 scope=anchor["scope"], exact=selector["exact"], prefix=selector["prefix"],
                 suffix=selector["suffix"], expected_sha256=None if relocate else previous["sha256"])
    changed = new["snapshot"]["sha256"] != previous["sha256"]
    if not changed and new != anchor:
        raise ValueError("frozen locator differs from computed bytes")
    return {"anchor": new, "relocated": changed, "quote_matched": True,
            "interpretation": "needs_review" if changed else "not_assessed",
            "use_permission": "not_granted"}
