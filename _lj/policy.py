"""Outbound admission for optional adapters. A source can veto, never grant."""
from __future__ import annotations

import json
import re
import sys
from functools import wraps


PUBLIC = frozenset({"published", "public-candidate"})
PRIVACY = PUBLIC | {"private", "lab-internal"}
_FALSE = {"false", "no", "0"}
_RULES = {
    "privacy": PUBLIC,
    "confidential": _FALSE,
    "referee": _FALSE,
    "blind_review": _FALSE,
    "local_only": _FALSE,
    "allow_external": {"true", "yes", "1"},
}
for _key in ("processor", "permitted_processor", "allowed_processor", "processing", "tdm_scope"):
    _RULES[_key] = {"public", "remote", "approved-remote", "cloud-allowed", "unrestricted",
                    "local-and-cloud-llm"}


class Denied(PermissionError):
    """No source text or file names in errors."""


def boundary(main):
    @wraps(main)
    def guarded(*args, **kwargs):
        try:
            return main(*args, **kwargs)
        except Denied:
            print("denied: external scope missing, restricted or ambiguous", file=sys.stderr)
            return 13
    return guarded


def external_args(parser, *, agents=False, online=True):
    parser.add_argument("--privacy", choices=sorted(PRIVACY), default="private",
                        help="Classification of this invocation and its inputs (default private)")
    if online:
        parser.add_argument("--online", action="store_true", help="Authorize external requests for this public input")
    if agents:
        parser.add_argument("--allow-agent", action="store_true", help="Also authorize the selected external processor")


def require_external(args, *, agent=False):
    if not args.online or args.privacy not in PUBLIC or (agent and not args.allow_agent):
        raise Denied()


def _field(key, value):
    if key in _RULES:
        if not isinstance(value, (str, int)) or str(value).strip().lower().replace("_", "-") not in _RULES[key]:
            raise Denied()


def check_payload(payload):
    """Check every nested source before allowing the first item in a batch."""
    if isinstance(payload, dict):
        for name, value in payload.items():
            _field(name.strip().lower().replace("-", "_"), value)
            check_payload(value)
    elif isinstance(payload, list):
        for value in payload:
            check_payload(value)


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Denied()
    return obj


def public_json(raw):
    try:
        data = json.loads(raw, object_pairs_hook=_unique)
        check_payload(data)
        return data
    except (ValueError, RecursionError) as exc:
        raise Denied() from exc


def check_agent_source(text: str) -> None:
    """Veto restricted or ambiguous Markdown frontmatter on the exact outgoing bytes.

    This deliberately accepts only plain field names and simple policy scalars.
    A host must classify and authorize the input before opening any source.
    """
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").lstrip()
    if not re.match(r"---(?:\s|$)", text):
        return
    parts = re.split(r"(?m)^---[ \t]*$", text, maxsplit=2)
    if len(parts) != 3 or parts[0]:
        raise Denied()
    keys = set()
    for line in parts[1].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, colon, value = line.partition(":")
        if (not re.fullmatch(r"[\w .-]+", key) or re.search(r"(^|\s)[&*!]|[{}]", value)
                or re.search(r"^\s*(?:\?|\[|---|\.\.\.)", line)):
            raise Denied()
        key = key.strip().lower().replace("-", "_")
        if key not in _RULES:
            continue
        if key in keys or not colon:
            raise Denied()
        keys.add(key)
        scalar = re.fullmatch(r"""[ \t]*(["']?)([\w-]+)\1(?:[ \t]+#.*)?[ \t]*""", value)
        if not scalar:
            raise Denied()
        _field(key, scalar[2])
