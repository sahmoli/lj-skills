"""Policy decisions take explicit inputs. No file content may grant a capability."""
from __future__ import annotations

import re


PUBLIC = frozenset({"published", "public-candidate"})
PRIVACY = PUBLIC | {"private", "lab-internal"}


def check_agent_source(text: str) -> None:
    """Additional veto on the exact text to be dispatched, never an authorization.

    The host classifies inputs *before* opening them and must independently
    authorize the processor. Ambiguous declarations fall back to local review.
    """
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").lstrip()
    if not re.match(r"---[ \t]*(?:\n|$)", text):
        return
    parts = re.split(r"(?m)^---[ \t]*$", text, maxsplit=2)
    if len(parts) != 3:
        raise PermissionError("ambiguous source header")
    keys = set()
    for line in parts[1].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, colon, value = line.partition(":")
        # Only unambiguous, plain field names are eligible for automated dispatch.
        # Inline mappings, YAML merge keys and escaped aliases require local review.
        if (not re.fullmatch(r"[\w .-]+", key) or re.search(r"(^|\s)[&*!]|[{}]", value)
                or re.search(r"^\s*(?:\?|\[|---|\.\.\.)", line)):
            raise PermissionError("ambiguous source metadata")
        key = key.strip().lower().replace("-", "_")
        if key not in {"privacy", "processor", "allowed_processor", "permitted_processor", "processing",
                       "confidential", "local_only", "allow_external", "tdm_scope"}:
            continue
        if key in keys or not colon:
            raise PermissionError("ambiguous source policy")
        keys.add(key)
        value = value.split("#", 1)[0].strip(' \t"\'').lower().replace("_", "-")
        if key == "privacy":
            ok = value in PUBLIC
        elif key in {"confidential", "local_only"}:
            ok = value in {"no", "false", "0"}
        elif key == "allow_external":
            ok = value in {"yes", "true", "1"}
        else:
            ok = value in {"public", "remote", "approved-remote", "cloud-allowed", "unrestricted",
                            "local-and-cloud-llm"}
        if not ok:
            raise PermissionError("restricted source")
