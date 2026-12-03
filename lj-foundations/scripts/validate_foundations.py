#!/usr/bin/env python3
"""Deterministic DAG & epistemic-honesty validator for `lj-foundations` (v3.0, stdlib only).

Checks:
  1. Valid `nodes` (`commitment` | `definition` | `principle` | `empirical_anchor` | `result`) with unique IDs.
  2. Valid `edges` (`deductive_entailment` | `mechanistic_generation` | `empirical_constraint` | `contested_crux`)
     referencing existing node IDs, with non-empty `breakdown_condition` on empirical/mechanistic derivations.
  3. Strict DAG acyclicity across prerequisite edges (prevents circular derivations disguised as foundations).
  4. Non-empty `scope_note` and `open_controversies` (prevents false deductive closure in empirical fields).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

NODE_TYPES = {"commitment", "definition", "principle", "empirical_anchor", "result"}
EDGE_RELATIONS = {"deductive_entailment", "mechanistic_generation", "empirical_constraint", "contested_crux"}


def has_cycle(adj: dict[str, list[str]]) -> list[str] | None:
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    stack: list[str] = []

    def dfs(u: str) -> list[str] | None:
        state[u] = 1
        stack.append(u)
        for v in adj.get(u, []):
            st = state.get(v, 0)
            if st == 1:
                idx = stack.index(v)
                return stack[idx:] + [v]
            if st == 0:
                cyc = dfs(v)
                if cyc:
                    return cyc
        stack.pop()
        state[u] = 2
        return None

    for n in sorted(adj):
        if state.get(n, 0) == 0:
            cyc = dfs(n)
            if cyc:
                return cyc
    return None


def validate_graph(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not str(data.get("field") or "").strip():
        errors.append("missing non-empty `field`")
    if not str(data.get("scope_note") or "").strip():
        errors.append("missing non-empty `scope_note` (must declare omitted branches)")

    nodes = data.get("nodes")
    if not isinstance(nodes, list) or len(nodes) < 2:
        errors.append("`nodes` must contain at least 2 typed nodes")
        return errors

    node_ids: set[str] = set()
    for n in nodes:
        nid = str(n.get("id") or "").strip()
        ntype = n.get("type")
        lbl = str(n.get("label") or "").strip()
        if not nid or nid in node_ids:
            errors.append(f"missing or duplicate node id: {nid!r}")
        node_ids.add(nid)
        if ntype not in NODE_TYPES:
            errors.append(f"node `{nid}` invalid type {ntype!r} (expected one of {sorted(NODE_TYPES)})")
        if not lbl:
            errors.append(f"node `{nid}` missing `label`")

    edges = data.get("edges")
    if not isinstance(edges, list) or not edges:
        errors.append("`edges` must contain at least 1 derivation/constraint edge")
        return errors

    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
    for e in edges:
        eid = str(e.get("id") or "?").strip()
        rel = e.get("relation")
        prems = e.get("joint_premises")
        to_id = str(e.get("to") or "").strip()
        if rel not in EDGE_RELATIONS:
            errors.append(f"edge `{eid}` invalid relation {rel!r}")
        if not isinstance(prems, list) or not prems:
            errors.append(f"edge `{eid}` requires non-empty `joint_premises` list")
            continue
        if to_id not in node_ids:
            errors.append(f"edge `{eid}` target `to` ({to_id!r}) not in `nodes`")
        for p in prems:
            if p not in node_ids:
                errors.append(f"edge `{eid}` premise `{p}` not in `nodes`")
            elif to_id in node_ids and rel != "contested_crux":
                adj[p].append(to_id)
        if rel in ("mechanistic_generation", "empirical_constraint") and not str(e.get("breakdown_condition") or "").strip():
            errors.append(f"edge `{eid}` ({rel}) requires non-empty `breakdown_condition`")

    cyc = has_cycle(adj)
    if cyc:
        errors.append(f"Circular derivation cycle detected: {' -> '.join(cyc)}")

    controv = data.get("open_controversies")
    if not isinstance(controv, list) or not any(str(c).strip() for c in controv):
        errors.append("`open_controversies` must list at least one genuine unresolved tension or boundary question")

    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate an lj-foundations dependency graph JSON.")
    ap.add_argument("graph", type=Path, help="Path to foundations JSON artifact")
    args = ap.parse_args(argv)

    data = json.loads(args.graph.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        print("FAIL: graph root must be a JSON object", file=sys.stderr)
        return 1
    errs = validate_graph(data)
    if errs:
        print("FAIL:\n- " + "\n- ".join(errs), file=sys.stderr)
        return 1
    print(f"PASS: foundations graph verified ({len(data['nodes'])} nodes, {len(data['edges'])} edges, acyclic)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
