"""Patch top-level YAML fields while preserving unrelated bytes and nested values."""
import json
import re


def patch_fields(text, updates):
    import yaml
    text = text.replace("\r\n", "\n")
    m = re.match(r"\A---\n(.*?)^---(?=\n|\Z)", text, re.S | re.M)
    raw = m[1] if m else ""
    body = text[m.end():] if m else "\n" + text
    tree = yaml.compose(raw, Loader=yaml.SafeLoader)
    if tree is not None and not isinstance(tree, yaml.MappingNode):
        raise ValueError("frontmatter must be a mapping")
    fields = {}
    edits = []
    for key, value in tree.value if tree else []:
        if key.value in fields:
            raise ValueError(f"duplicate frontmatter key {key.value}")
        fields[key.value] = (key, value)
    for key, value in updates.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", key):
            raise ValueError("invalid frontmatter key")
        rendered = json.dumps(value, ensure_ascii=False, allow_nan=False)
        if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]*", value) and yaml.safe_load(value) == value:
            rendered = value
        if key in fields:
            key_node, node = fields[key]
            start = node.start_mark.index
            end = node.end_mark.index
            colon = raw.index(":", key_node.end_mark.index) + 1
            if start < colon:  # The composed alias points back at its anchor declaration.
                alias = re.match(r"[ \t]*(\*[^\s,#]+)", raw[colon:])
                if not alias:
                    raise ValueError(f"cannot locate alias for {key}")
                start, end = colon + alias.start(1), colon + alias.end(1)
            if raw[start:end].lstrip().startswith("&"):
                raise ValueError(f"updating referenced YAML anchors requires an explicit migration: {key}")
            if start == colon:
                rendered = " " + rendered
            trailing = "\n" if raw[start:end].endswith("\n") else ""
            edits.append((start, end, rendered + trailing))
        else:
            raw += f"{key}: {rendered}\n"
    for start, end, replacement in sorted(edits, reverse=True):
        raw = raw[:start] + replacement + raw[end:]
    result = "---\n" + raw + "---" + body
    after = yaml.safe_load(raw)
    if any(after[k] != v or type(after[k]) != type(v) for k, v in updates.items()):
        raise ValueError("frontmatter type mismatch")
    return result
