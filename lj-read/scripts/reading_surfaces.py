#!/usr/bin/env python3
"""Multi-Surface AI-Native & Spatial Delivery Engine (`lj-read` v5.0, stdlib only).

Combines classic spatial reading ergonomics (MarginNote Study-Sets, LiquidText Cross-Page
Squeeze, Heptabase Spatial Topology) with Agentero/Lexio/Lateral AI-native primitives on
100% open plain-text files (zero proprietary database lock-in):

  1. `canvas` : Compiles a JSON Canvas 1.0 (`.canvas`) spatial X-Ray board (single-paper cross-page
                squeeze or multi-paper Study-Set) placing live `PDF++` `&rect=` / verbatim crops
                of scattered tables, figures, SI, and code beside Situation-Model operators and
                Four-Validity / Rival-Hypothesis cards with zero sibling node overlap.
  2. `pin`    : Crystallizes a high-value verified finding from conversation into a non-destructive,
                idempotent 3-line `PDF++` margin pin (verifying verbatim substring existence on the
                cited page first; never mutates binary PDFs or clean-room `20_wiki/notes/`).
  3. `row`    : Upserts a verified, provenance-anchored estimand or method row into `.jsonl` / `.csv`
                and optionally emits an Obsidian `.base` database view configuration.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from extract_rcs import _count_words_or_cjk, _norm_for_match, _pdf_page_norm_variants, _split_anchored_chunks  # noqa: E402
from search_local_corpus import parse_frontmatter  # noqa: E402
from workbench import VALID_PROFILES, detect_workbench, format_pdf_locator  # noqa: E402

SURFACES_VERSION = "lj-reading-surfaces/v5.0"

VALID_CANVAS_NODE_TYPES = {"text", "file", "link", "group"}
VALID_CANVAS_SIDES = {"top", "right", "bottom", "left"}
VALID_CANVAS_ENDS = {"none", "arrow"}
HEX16_RE = re.compile(r"^[0-9a-f]{16}$")
COLOR_RE = re.compile(r"^(?:[1-6]|#[0-9A-Fa-f]{6})$")

PIN_KIND_META = {
    "discrepancy": ("danger", "red", "已验算硬伤"),
    "assumption": ("warning", "yellow", "隐含承重前提"),
    "exhaustion": ("example", "purple", "证据耗尽边界"),
    "judgment": ("tip", "yellow", "研究者结晶判断"),
}


def _hex16(seed: str, used: set[str]) -> str:
    salt = 0
    while True:
        cand = hashlib.sha256(f"{seed}::{salt}".encode("utf-8")).hexdigest()[:16]
        if cand not in used:
            used.add(cand)
            return cand
        salt += 1


def _snap20(v: float) -> int:
    return int(round(v / 20.0)) * 20


def _estimate_card_height(markdown_text: str, width: int = 440) -> int:
    lines = markdown_text.splitlines() or [""]
    has_embed = "![[" in markdown_text
    visual_lines = 0
    chars_per_line = max(18, int((width - 44) / 14.0))
    for ln in lines:
        if ln.lstrip().startswith("![["):
            continue
        cjk_count = len(re.findall(r"[\u4e00-\u9fff]", ln))
        eff_len = len(ln) + cjk_count
        visual_lines += max(1, (eff_len + chars_per_line - 1) // chars_per_line)
    embed_h = 250 if has_embed else 0
    base_h = 48 + visual_lines * 24 + embed_h
    return max(160, _snap20(min(base_h, 520)))


def validate_canvas_dict(canvas: dict[str, Any]) -> list[str]:
    """Run full 9-point JSON Canvas 1.0 specification & zero-overlap validation."""
    errors: list[str] = []
    nodes = canvas.get("nodes")
    edges = canvas.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return ["Canvas root must contain 'nodes' and 'edges' arrays."]

    seen_ids: set[str] = set()
    node_ids: set[str] = set()
    non_group_boxes: list[tuple[str, int, int, int, int]] = []

    for idx, n in enumerate(nodes):
        nid = str(n.get("id") or "")
        if not HEX16_RE.match(nid):
            errors.append(f"node[{idx}] id {nid!r} is not 16-char lowercase hex")
        if nid in seen_ids:
            errors.append(f"duplicate id {nid!r}")
        seen_ids.add(nid)
        node_ids.add(nid)

        ntype = n.get("type")
        if ntype not in VALID_CANVAS_NODE_TYPES:
            errors.append(f"node {nid}: invalid type {ntype!r}")
        for coord_k in ("x", "y", "width", "height"):
            if not isinstance(n.get(coord_k), int):
                errors.append(f"node {nid}: {coord_k} must be int")
        if "color" in n and not COLOR_RE.match(str(n["color"])):
            errors.append(f"node {nid}: invalid color {n['color']!r}")
        if ntype == "text" and not isinstance(n.get("text"), str):
            errors.append(f"text node {nid} missing 'text' string")
        if ntype == "file" and not isinstance(n.get("file"), str):
            errors.append(f"file node {nid} missing 'file' string")
        if ntype == "link" and not isinstance(n.get("url"), str):
            errors.append(f"link node {nid} missing 'url' string")

        if ntype != "group" and all(isinstance(n.get(k), int) for k in ("x", "y", "width", "height")):
            non_group_boxes.append((nid, n["x"], n["y"], n["x"] + n["width"], n["y"] + n["height"]))

    # Zero sibling bounding-box overlap check
    for i in range(len(non_group_boxes)):
        id_a, ax0, ay0, ax1, ay1 = non_group_boxes[i]
        for j in range(i + 1, len(non_group_boxes)):
            id_b, bx0, by0, bx1, by1 = non_group_boxes[j]
            if ax0 < bx1 and ax1 > bx0 and ay0 < by1 and ay1 > by0:
                errors.append(f"bounding-box overlap between nodes {id_a} and {id_b}")

    for idx, e in enumerate(edges):
        eid = str(e.get("id") or "")
        if not HEX16_RE.match(eid):
            errors.append(f"edge[{idx}] id {eid!r} is not 16-char lowercase hex")
        if eid in seen_ids:
            errors.append(f"duplicate edge id {eid!r}")
        seen_ids.add(eid)
        if e.get("fromNode") not in node_ids:
            errors.append(f"edge {eid} dangling fromNode={e.get('fromNode')!r}")
        if e.get("toNode") not in node_ids:
            errors.append(f"edge {eid} dangling toNode={e.get('toNode')!r}")
        for sk in ("fromSide", "toSide"):
            if sk in e and e[sk] not in VALID_CANVAS_SIDES:
                errors.append(f"edge {eid} invalid {sk}={e[sk]!r}")
        for ek in ("fromEnd", "toEnd"):
            if ek in e and e[ek] not in VALID_CANVAS_ENDS:
                errors.append(f"edge {eid} invalid {ek}={e[ek]!r}")
        if "color" in e and not COLOR_RE.match(str(e["color"])):
            errors.append(f"edge {eid} invalid color {e['color']!r}")

    return errors


def _format_trace_embed(pdf_file: str, trace: dict[str, Any], wb_profile: str) -> str:
    label = str(trace.get("label") or "原件切片")
    page = trace.get("page")
    rect = trace.get("rect_pts")  # PDF bottom-left [x0, y0, x1, y1]
    quote = str(trace.get("verbatim_quote") or "").strip()
    summary = str(trace.get("summary") or "").strip()
    lines = [f"**{label}**"]
    if summary:
        lines.append(summary)
    if pdf_file and page is not None:
        if wb_profile == "obsidian-hub" and isinstance(rect, list) and len(rect) == 4:
            r_str = ",".join(str(int(round(float(v)))) for v in rect)
            lines.append(f"![[{pdf_file}#page={int(page)}&rect={r_str}|{label} (P{int(page)})]]")
        else:
            jump = format_pdf_locator(pdf_file, int(page), f"直跳原件 P{int(page)}", profile=wb_profile, search=quote)
            lines.append(f"- **定位**：{jump}")
            if quote:
                lines.append(f"> {quote}")
    elif quote:
        lines.append(f"> {quote}")
    return "\n\n".join(lines)


def _place_2col_grid(
    items: list[dict[str, Any]],
    *,
    zone_x: int,
    zone_y: int,
    sub_w: int,
    pad: int = 24,
    h_gap: int = 20,
    v_gap: int = 24,
) -> tuple[list[dict[str, Any]], int]:
    """Pack cards into a compact 2-subcolumn landscape grid (full-spanning final odd card if wide)."""
    placed: list[dict[str, Any]] = []
    full_w = sub_w * 2 + h_gap
    cur_y = zone_y + pad + 36
    idx = 0
    n = len(items)
    while idx < n:
        if idx == n - 1 and (n % 2 == 1) and n >= 3 and items[idx].get("allow_span", True):
            item = items[idx]
            h = _estimate_card_height(item["text"], width=full_w)
            if item.get("min_h"):
                h = max(h, _snap20(item["min_h"]))
            placed.append({
                "id": item["id"],
                "type": "text",
                "x": zone_x + pad,
                "y": cur_y,
                "width": full_w,
                "height": h,
                "color": item["color"],
                "text": item["text"],
                "_grid_col": 0,
                "_key": item.get("key", ""),
            })
            cur_y += h + v_gap
            idx += 1
        elif idx + 1 < n:
            left_it, right_it = items[idx], items[idx + 1]
            hl = max(_estimate_card_height(left_it["text"], width=sub_w), _snap20(left_it.get("min_h", 0)))
            hr = max(_estimate_card_height(right_it["text"], width=sub_w), _snap20(right_it.get("min_h", 0)))
            row_h = max(hl, hr)
            for col_i, it in enumerate((left_it, right_it)):
                placed.append({
                    "id": it["id"],
                    "type": "text",
                    "x": zone_x + pad + col_i * (sub_w + h_gap),
                    "y": cur_y,
                    "width": sub_w,
                    "height": row_h,
                    "color": it["color"],
                    "text": it["text"],
                    "_grid_col": col_i,
                    "_key": it.get("key", ""),
                })
            cur_y += row_h + v_gap
            idx += 2
        else:
            it = items[idx]
            h = max(_estimate_card_height(it["text"], width=full_w), _snap20(it.get("min_h", 0)))
            placed.append({
                "id": it["id"],
                "type": "text",
                "x": zone_x + pad,
                "y": cur_y,
                "width": full_w,
                "height": h,
                "color": it["color"],
                "text": it["text"],
                "_grid_col": 0,
                "_key": it.get("key", ""),
            })
            cur_y += h + v_gap
            idx += 1
    return placed, cur_y


def build_reading_canvas(spec: dict[str, Any], *, workbench_profile: str = "obsidian-hub") -> dict[str, Any]:
    """Compile a 16:9 Widescreen Dual-Column Spatial X-Ray JSON Canvas (~1960x920 -> ~0.95x native zoom)."""
    papers = spec.get("papers") if isinstance(spec.get("papers"), list) else [spec]
    used_ids: set[str] = set()
    groups: list[dict[str, Any]] = []
    cards: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    # Widescreen 2:1 landscape proportions:
    # Left Zone (Primary PDF Evidence Crops, 2-subcol grid) | 120px Clean Corridor | Right Zone (2x2 Interrogation Grid)
    pad = 24
    h_gap = 24
    v_gap = 24
    left_sub_w = 450
    left_group_w = left_sub_w * 2 + h_gap + pad * 2
    corridor_w = 150
    right_sub_w = 430
    right_group_w = right_sub_w * 2 + h_gap + pad * 2
    left_x = 0
    right_x = left_group_w + corridor_w

    color_by_kind = {
        "discrepancy": "#8A3B32",   # Archival Brick: verified math/code/table discrepancy
        "assumption": "#8A5614",    # Warm Ochre: load-bearing premise / chalk-line
        "rival": "#355C6E",         # Slate Blue: Platt rival mechanism / post-pub battleground
        "vault_radar": "#275D46",   # Moss Green: local vault radar & concrete decision
        "usable": "#275D46",
    }
    short_edge_by_kind = {
        "discrepancy": "表码核账",
        "assumption": "承重前提",
        "rival": "发表后交锋",
        "vault_radar": "课题拍板",
        "usable": "可复用结论",
    }

    swimlane_y = 0
    for p_idx, p_spec in enumerate(papers):
        slug = str(p_spec.get("slug") or f"work-{p_idx + 1}")
        title = str(p_spec.get("title") or slug)
        short_title = title[:36] + ("…" if len(title) > 36 else "")
        pdf_file = str(p_spec.get("pdf_file") or "")
        why_read = str(p_spec.get("why_read") or "检验核心估计量、四重效度与迁移边界")

        # --- Left Zone: 2-subcolumn compact grid of primary PDF crops ---
        traces = p_spec.get("traces") or [
            {"id": "T1", "label": "核心图表 / 参数表", "page": 1, "summary": "跨页原始数据痕迹"}
        ]
        trace_items: list[dict[str, Any]] = []
        trace_node_map: dict[str, str] = {}
        for t_i, tr in enumerate(traces):
            t_key = str(tr.get("id") or f"T{t_i + 1}")
            nid = _hex16(f"{slug}:trace:{t_key}", used_ids)
            trace_node_map[t_key] = nid
            md_txt = _format_trace_embed(pdf_file, tr, workbench_profile)
            trace_items.append({
                "id": nid,
                "key": t_key,
                "text": md_txt,
                "color": "#355C6E",
                "min_h": 340 if "![[" in md_txt else 180,
                "allow_span": True,
            })

        placed_left, left_bottom = _place_2col_grid(
            trace_items, zone_x=left_x, zone_y=swimlane_y, sub_w=left_sub_w, pad=pad, h_gap=h_gap, v_gap=v_gap
        )

        # --- Right Zone: 2x2 grid (Core Mechanism + Constraints + Four-Validity Findings) ---
        op_spec = p_spec.get("situation_operator") or {}
        cons = p_spec.get("constraints") or {}
        op_lines = [
            f"**问题锁 & 核心机制**",
            f"- **问题**：{why_read}",
            f"- **判别 × 联结**：{op_spec.get('claimed_connection', op_spec.get('discrimination_proxy', '见左栏原表'))}",
            f"- **底层机制**：{op_spec.get('physical_process', '待核对原表分母')}",
        ]
        if cons.get("chalk_line"):
            op_lines.append(f"- **自设粉笔线（破局点）**：{cons['chalk_line']}")
        op_nid = _hex16(f"{slug}:operator", used_ids)

        right_items: list[dict[str, Any]] = [{
            "id": op_nid,
            "key": "OP",
            "text": "\n".join(op_lines),
            "color": "#2F6F6A",
            "min_h": 240,
            "allow_span": False,
        }]

        findings = p_spec.get("findings") or []
        finding_meta: list[tuple[str, str, str]] = []  # (f_nid, f_kind, target_trace)
        for f_i, fd in enumerate(findings):
            f_kind = str(fd.get("kind") or "assumption")
            c_code = color_by_kind.get(f_kind, "#8A5614")
            f_nid = _hex16(f"{slug}:finding:{f_i}", used_ids)
            f_title = str(fd.get("title") or f_kind)
            f_body = str(fd.get("detail") or "")
            mat = fd.get("material_state", "inspected")
            sup = fd.get("support_verdict", "conditional")
            f_md = f"**{f_title}** · `{mat}×{sup}`\n\n{f_body}"
            right_items.append({
                "id": f_nid,
                "key": f"F{f_i}",
                "text": f_md,
                "color": c_code,
                "min_h": 240,
                "allow_span": True,
            })
            finding_meta.append((f_nid, f_kind, str(fd.get("target_trace") or "")))

        placed_right, right_bottom = _place_2col_grid(
            right_items, zone_x=right_x, zone_y=swimlane_y, sub_w=right_sub_w, pad=pad, h_gap=h_gap, v_gap=v_gap
        )

        # Strip helper keys before appending to canvas cards
        right_col_by_id = {c["id"]: c["_grid_col"] for c in placed_right}
        for c in placed_left + placed_right:
            c.pop("_grid_col", None)
            c.pop("_key", None)
            cards.append(c)

        # Only place text labels across the wide 150px central corridor; omit text labels on tight internal
        # 24px grid gaps so edge text NEVER overlaps card borders (C1 zero-occlusion invariant).
        left_right_edge_nodes = [c["id"] for c in placed_left]
        if placed_left:
            top_left_source = placed_left[1]["id"] if len(placed_left) >= 2 else placed_left[0]["id"]
            edges.append({
                "id": _hex16(f"{slug}:edge:trace0->op", used_ids),
                "fromNode": top_left_source,
                "fromSide": "right",
                "toNode": op_nid,
                "toSide": "left",
                "toEnd": "arrow",
                "color": "#2F6F6A",
                "label": "逆向重建",
            })

        for f_i, (f_nid, f_kind, target_trace) in enumerate(finding_meta):
            c_code = color_by_kind.get(f_kind, "#8A5614")
            if right_col_by_id.get(f_nid, 0) == 0 and target_trace and target_trace in trace_node_map:
                src_nid = trace_node_map[target_trace]
                # Prefer routing from right-most trace card or bottom full-width trace card to avoid crossing left sibling
                if len(left_right_edge_nodes) >= 3 and src_nid == left_right_edge_nodes[0]:
                    src_nid = left_right_edge_nodes[1]
                edges.append({
                    "id": _hex16(f"{slug}:edge:trace->f{f_i}", used_ids),
                    "fromNode": src_nid,
                    "fromSide": "right",
                    "toNode": f_nid,
                    "toSide": "left",
                    "toEnd": "arrow",
                    "color": c_code,
                    "label": short_edge_by_kind.get(f_kind, "核对"),
                })
            else:
                from_side = "right" if right_col_by_id.get(f_nid, 0) == 1 and f_i == 0 else "bottom"
                to_side = "left" if from_side == "right" else "top"
                edges.append({
                    "id": _hex16(f"{slug}:edge:op->f{f_i}", used_ids),
                    "fromNode": op_nid,
                    "fromSide": from_side,
                    "toNode": f_nid,
                    "toSide": to_side,
                    "toEnd": "arrow",
                    "color": c_code,
                })

        lane_h = _snap20(max(left_bottom, right_bottom) - swimlane_y + 12)
        groups.append({
            "id": _hex16(f"{slug}:group:left", used_ids),
            "type": "group",
            "x": left_x,
            "y": swimlane_y,
            "width": left_group_w,
            "height": lane_h,
            "color": "#355C6E",
            "label": f"1 · 原版核心图表跨页挤压（{short_title}）",
        })
        groups.append({
            "id": _hex16(f"{slug}:group:right", used_ids),
            "type": "group",
            "x": right_x,
            "y": swimlane_y,
            "width": right_group_w,
            "height": lane_h,
            "color": "#2F6F6A",
            "label": "2 · 四重效度审讯、竞争机制与课题拍板",
        })
        swimlane_y += lane_h + 80

    canvas = {"nodes": groups + cards, "edges": edges}
    errs = validate_canvas_dict(canvas)
    if errs:
        raise ValueError("Generated canvas failed JSON Canvas 1.0 validation:\n- " + "\n- ".join(errs))
    return canvas


def crystallize_margin_pin(
    md_path: Path,
    pin_file: Path,
    *,
    page: int,
    verbatim_quote: str,
    note: str,
    kind: str = "judgment",
    workbench_profile: str = "auto",
    hub_root: Path | None = None,
    expected_sha256: str = "",
) -> dict[str, Any]:
    """Verify verbatim quote on page and append an idempotent non-destructive PDF++ margin pin."""
    resolved_parts = tuple(p.lower() for p in pin_file.resolve().parts)
    for i in range(len(resolved_parts) - 1):
        if resolved_parts[i : i + 2] in (("20_wiki", "notes"), ("wiki", "sources")):
            raise ValueError("Refusing to write automated reading pins directly into clean-room `20_wiki/notes/`.")

    quote_clean = re.sub(r"\s+", " ", verbatim_quote).strip()
    if _count_words_or_cjk(quote_clean) < 5:
        raise ValueError("Margin pin requires a verbatim evidentiary clause of >= 5 words to prevent misfiring.")

    raw = md_path.read_text(encoding="utf-8", errors="replace")
    meta, body = parse_frontmatter(raw)
    slug = str(meta.get("slug") or md_path.stem)
    pdf_file = str(meta.get("pdf_file") or "")

    chunks = _split_anchored_chunks(body)
    page_text_map: dict[int, str] = {}
    for ch in chunks:
        if ch.get("page") is not None:
            pno = int(ch["page"])
            page_text_map[pno] = page_text_map.get(pno, "") + " " + _norm_for_match(ch.get("text", ""))

    q_norm = _norm_for_match(quote_clean)
    if page_text_map:
        if page not in page_text_map or (
            q_norm not in page_text_map[page]
            and not any(q_norm in v for v in _pdf_page_norm_variants(md_path, pdf_file, page))
        ):
            raise ValueError(f"Verbatim quote not found on page {page} of {md_path.name}.")
    elif q_norm not in _norm_for_match(body):
        raise ValueError(f"Verbatim quote not found in {md_path.name}.")

    wb = detect_workbench(pin_file, profile=workbench_profile, hub_root=hub_root)
    callout_type, color, badge = PIN_KIND_META.get(kind, PIN_KIND_META["judgment"])
    locator = (
        format_pdf_locator(pdf_file, page, f"{slug}, P{page}", profile=wb["profile"], search=quote_clean, color=color)
        if pdf_file
        else f"`{slug}#page={page}`"
    )
    pin_id = hashlib.sha256(f"{slug}::{page}::{q_norm}::{note.strip()}".encode("utf-8")).hexdigest()[:12]
    date_str = dt.date.today().isoformat()

    pin_block = (
        f"<!-- lj-pin:{pin_id} -->\n"
        f"> [!{callout_type}] [{badge}] {locator} · `{date_str}`\n"
        f"> > {quote_clean}\n"
        f"> - **结晶判断**：{note.strip()}\n"
    )

    if pin_file.is_file():
        actual_sha = hashlib.sha256(pin_file.read_bytes()).hexdigest()
        if expected_sha256 and actual_sha != expected_sha256:
            raise RuntimeError(f"409 CAS conflict on {pin_file}: expected {expected_sha256}, actual {actual_sha}")
        existing = pin_file.read_text(encoding="utf-8")
        if f"<!-- lj-pin:{pin_id} -->" in existing:
            return {"status": "already_present", "pin_id": pin_id, "pin_file": str(pin_file), "locator": locator}
        existing_refreshed = re.sub(r"(?m)^updated:\s*\S+\s*$", f"updated: {date_str}", existing, count=1)
        updated = existing_refreshed.rstrip() + "\n\n" + pin_block
    else:
        updated = (
            f"---\ntype: pdf-margin-pins\nsource_slug: \"{slug}\"\nupdated: {date_str}\n---\n\n"
            f"# 非破坏性页边结晶钉 (`{slug}`)\n\n" + pin_block
        )

    pin_file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(pin_file.parent), delete=False, suffix=".tmp") as tf:
        tf.write(updated)
        tmp_name = tf.name
    os.replace(tmp_name, pin_file)
    return {"status": "pinned", "pin_id": pin_id, "pin_file": str(pin_file), "locator": locator}


def upsert_verified_row(
    jsonl_path: Path,
    row: dict[str, Any],
    *,
    csv_out: Path | None = None,
    base_out: Path | None = None,
) -> dict[str, Any]:
    """Upsert an idempotent, provenance-anchored estimand or method row into .jsonl (+ .csv / .base)."""
    for req in ("slug", "locator"):
        if not str(row.get(req) or "").strip():
            raise ValueError(f"Verified table row requires non-empty {req!r}.")
    row_id = str(row.get("row_id") or hashlib.sha256(
        f"{row.get('slug')}::{row.get('estimand_or_method', '')}::{row.get('locator')}".encode("utf-8")
    ).hexdigest()[:12])
    enriched = {
        "schema_version": SURFACES_VERSION,
        "row_id": row_id,
        "updated": dt.date.today().isoformat(),
        **row,
    }

    existing_rows: list[dict[str, Any]] = []
    replaced = False
    if jsonl_path.is_file():
        for ln in jsonl_path.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            obj = json.loads(ln)
            if obj.get("row_id") == row_id:
                existing_rows.append(enriched)
                replaced = True
            else:
                existing_rows.append(obj)
    if not replaced:
        existing_rows.append(enriched)

    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    payload = "\n".join(json.dumps(r, ensure_ascii=False) for r in existing_rows) + "\n"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(jsonl_path.parent), delete=False, suffix=".tmp") as tf:
        tf.write(payload)
        tmp_name = tf.name
    os.replace(tmp_name, jsonl_path)

    if csv_out is not None:
        cols: list[str] = []
        for r in existing_rows:
            for k in r.keys():
                if k not in cols:
                    cols.append(k)
        csv_out.parent.mkdir(parents=True, exist_ok=True)
        with csv_out.open("w", encoding="utf-8-sig", newline="") as cf:
            writer = csv.DictWriter(cf, fieldnames=cols)
            writer.writeheader()
            for r in existing_rows:
                flat = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v) for k, v in r.items()}
                writer.writerow(flat)

    if base_out is not None:
        rows_dir = base_out.resolve().parent / "rows"
        rows_dir.mkdir(parents=True, exist_ok=True)
        for r in existing_rows:
            rid = str(r.get("row_id") or "row")
            fm_lines = ["---", "type: reading-harvest-row"]
            for k, v in r.items():
                if isinstance(v, (dict, list)):
                    fm_lines.append(f"{k}: {json.dumps(v, ensure_ascii=False)}")
                elif isinstance(v, (int, float, bool)):
                    fm_lines.append(f"{k}: {v}")
                else:
                    safe_v = str(v).replace('"', '\\"')
                    fm_lines.append(f'{k}: "{safe_v}"')
            fm_lines.extend(["---", "", f"- **Source**: `{r.get('slug', '')}` · {r.get('locator', '')}", ""])
            (rows_dir / f"{rid}.md").write_text("\n".join(fm_lines), encoding="utf-8")

        resolved_rows_dir = rows_dir
        folder_rel = (base_out.parent / "rows").as_posix()
        for anc in [resolved_rows_dir] + list(resolved_rows_dir.parents):
            if (anc / ".obsidian").is_dir() or (anc / "10_raw").is_dir() or (anc / "30_work").is_dir():
                if resolved_rows_dir != anc:
                    folder_rel = resolved_rows_dir.relative_to(anc).as_posix()
                break
        base_yaml = (
            "filters:\n"
            "  and:\n"
            f'    - file.inFolder("{folder_rel}")\n'
            "views:\n"
            "  - type: table\n"
            "    name: Verified Reading Harvest\n"
            "    order:\n"
            "      - file.name\n"
            "      - slug\n"
            "      - estimand_or_method\n"
            "      - locator\n"
            "      - material_state\n"
            "      - support_verdict\n"
        )
        base_out.parent.mkdir(parents=True, exist_ok=True)
        base_out.write_text(base_yaml, encoding="utf-8")

    return {
        "status": "replaced" if replaced else "inserted",
        "row_id": row_id,
        "total_rows": len(existing_rows),
        "jsonl_path": str(jsonl_path),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Spatial Canvas, Margin Pin & Verified Table delivery surfaces (`lj-read` v5.0).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_can = sub.add_parser("canvas", help="Compile a LiquidText-Squeeze x Heptabase JSON Canvas (.canvas)")
    p_can.add_argument("--spec", required=True, type=Path, help="Input JSON specification for single paper or Study-Set")
    p_can.add_argument("--out", required=True, type=Path, help="Output .canvas path")
    p_can.add_argument("--workbench", choices=VALID_PROFILES, default="obsidian-hub")

    p_pin = sub.add_parser("pin", help="Crystallize a verified finding into a non-destructive PDF++ margin pin")
    p_pin.add_argument("--md", required=True, type=Path, help="Primary anchored Markdown file")
    p_pin.add_argument("--pin-file", required=True, type=Path, help="Sidecar Markdown file storing pins")
    p_pin.add_argument("--page", required=True, type=int, help="1-based physical page number")
    p_pin.add_argument("--quote", required=True, help="Exact verbatim clause (>= 5 words) on that page")
    p_pin.add_argument("--note", required=True, help="Crystallized forensic judgment")
    p_pin.add_argument("--kind", choices=tuple(PIN_KIND_META.keys()), default="judgment")
    p_pin.add_argument("--workbench", choices=VALID_PROFILES, default="auto")
    p_pin.add_argument("--hub-root", type=Path, default=None)
    p_pin.add_argument("--expected-sha256", default="")

    p_row = sub.add_parser("row", help="Upsert a verified estimand/method row into .jsonl (+ optional .csv / .base)")
    p_row.add_argument("--out", required=True, type=Path, help="Target .jsonl table file")
    p_row.add_argument("--inline-json", default="", help="Inline JSON dict for the row")
    p_row.add_argument("--input", type=Path, default=None, help="JSON file containing the row object")
    p_row.add_argument("--csv-out", type=Path, default=None, help="Optional mirrored CSV path")
    p_row.add_argument("--emit-base", type=Path, default=None, help="Optional Obsidian .base view file")

    args = ap.parse_args(argv)

    if args.cmd == "canvas":
        spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
        canvas = build_reading_canvas(spec, workbench_profile=args.workbench)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(canvas, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote validated JSON Canvas ({len(canvas['nodes'])} nodes, {len(canvas['edges'])} edges) -> {args.out}")
        return 0

    if args.cmd == "pin":
        res = crystallize_margin_pin(
            args.md,
            args.pin_file,
            page=args.page,
            verbatim_quote=args.quote,
            note=args.note,
            kind=args.kind,
            workbench_profile=args.workbench,
            hub_root=args.hub_root,
            expected_sha256=args.expected_sha256,
        )
        print(json.dumps(res, ensure_ascii=False))
        return 0

    if args.cmd == "row":
        row_obj = json.loads(args.inline_json) if args.inline_json else json.loads(args.input.read_text(encoding="utf-8-sig"))
        res = upsert_verified_row(args.out, row_obj, csv_out=args.csv_out, base_out=args.emit_base)
        print(json.dumps(res, ensure_ascii=False))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
