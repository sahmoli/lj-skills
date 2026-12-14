"""File-independent pane geometry. A host binds roles to already authorized resources."""
from __future__ import annotations

LAYOUTS = {
    "deep-read": (("sources", 62), ("companion", 38)),
    "deep-read-wide": (("sources", 42), ("pins", 24), ("companion", 34)),
    "synthesis": (("comparison", 52), ("synthesis", 48)),
}


def layout_spec(name: str) -> dict:
    if name not in LAYOUTS:
        raise ValueError("unknown layout")
    regions = []
    for role, percent in LAYOUTS[name]:
        region = {"role": role, "width_percent": percent}
        if role == "comparison":
            region.update(stack="vertical", slots=2)
        regions.append(region)
    return {"schema": "lj-layout/v1", "layout": name, "regions": regions,
            "focus": regions[-1]["role"], "sidebars_collapsed": True}
