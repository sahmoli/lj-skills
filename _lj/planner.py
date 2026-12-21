"""Pure scheduling over public recipes and host-verified receipts. No job execution."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from .anchors import DIGEST, identifier

CATALOG = json.loads(Path(__file__).with_name("recipes.json").read_bytes())
CODES = {"ok": 0, "invalid": 2, "need_human": 10, "partial": 11, "blocked": 12,
         "denied": 13, "conflict": 49, "retryable": 75}
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}")


def route(name):
    """Resolve a named operation, skill default or legacy alias."""
    op = CATALOG["aliases"].get(name, name)
    if op == "plan":
        return {"skill": "lj-question", "op": "plan"}
    if op in CATALOG["ops"]:
        return {"skill": CATALOG["ops"][op], "op": op}
    if op in CATALOG["ops"].values():
        return {"skill": op, "op": None}
    raise ValueError("unknown route")


def digest(value):
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()


def checked_digest(value):
    if not isinstance(value, str) or not DIGEST.fullmatch(value):
        raise ValueError("expected lowercase SHA-256")
    return value


def _key(value):
    if not isinstance(value, str) or not KEY.fullmatch(value):
        raise ValueError("invalid task or shard key")
    return value


def plan(workflow, *, stop_after=None, medium=None, text_only=False):
    """A recipe must already be in topological order. A stop keeps only ancestors."""
    if (medium is not None and workflow != "WF05") or (text_only and workflow != "WF03"):
        raise ValueError("inapplicable plan option")
    nodes = {}
    for original in CATALOG["recipes"][workflow]:
        node = dict(original)
        key = _key(node["id"])
        if key in nodes or len(set(node["after"])) != len(node["after"]):
            raise ValueError("duplicate node or edge")
        if text_only:
            if key == "figure":
                continue
            node["after"] = [p for p in node["after"] if p != "figure"]
        if not set(node["after"]) <= nodes.keys():
            raise ValueError("forward dependency or cycle")
        if "choices" in node:
            if medium is not None and medium not in node["choices"]:
                raise ValueError("invalid output medium")
            node["op"] = medium or node["op"]
        node["skill"] = CATALOG["ops"][node["op"]]
        nodes[key] = node
    if stop_after:
        if stop_after not in nodes:
            raise ValueError("unknown stop")
        wanted = {stop_after}
        for key, node in reversed(nodes.items()):
            if key in wanted:
                wanted.update(node["after"])
        nodes = {k: v for k, v in nodes.items() if k in wanted}
    return list(nodes.values())


def _receipts(rows):
    if not isinstance(rows, list):
        raise ValueError("receipts must be an array")
    indexed = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("schema") != "lj-receipt/v1":
            raise ValueError("invalid receipt")
        allowed = {"schema", "task_id", "task_sha256", "status", "output_sha256", "checks"}
        if row["task_id"] == "reconcile":
            allowed.add("coverage")
        if set(row) - allowed:
            raise ValueError("unexpected receipt fields")
        key = identifier(row["task_id"])
        if row["status"] not in CODES:
            raise ValueError("unknown receipt status")
        checked_digest(row["task_sha256"])
        if key in indexed and digest(indexed[key]) != digest(row):
            raise RuntimeError("409: conflicting receipts for one task")
        indexed[key] = row
    return indexed


def _coverage(groups, expected):
    if not isinstance(groups, dict) or set(groups) != {"obtained", "missing", "mismatched", "unresolved"}:
        raise ValueError("invalid acquisition coverage")
    if not all(isinstance(group, list) for group in groups.values()):
        raise ValueError("expected coverage arrays")
    recorded = [k for group in groups.values() for k in group]
    if sorted(recorded) != sorted(expected):
        raise ValueError("acquisition coverage must partition all work IDs")
    return {k: sorted(v) for k, v in groups.items()}


def status(request: dict, *, decisions=None, stop_after=None) -> dict:
    """Return the currently executable frontier. Only the trusted caller supplies decisions.

    Hashes detect stale or inconsistent inputs. The host authenticates the decisions
    and checks output bytes before submitting receipts. Reading this file authorizes
    no network, model, publication or filesystem operation.
    """
    if request.get("schema") != "lj-state/v1":
        raise ValueError("unsupported state")
    allowed = {"schema", "project_id", "workflow", "privacy", "input_sha256", "receipts", "shards",
               "medium", "text_only"}
    if set(request) - allowed:
        raise ValueError("unexpected state fields")
    workflow = request["workflow"]
    privacy = request["privacy"]
    if privacy not in {"private", "lab-internal", "public-candidate", "published"}:
        raise PermissionError("unknown privacy")
    if type(request.get("text_only", False)) is not bool:
        raise ValueError("invalid text_only")
    nodes = plan(workflow, medium=request.get("medium"), text_only=request.get("text_only", False),
                 stop_after=stop_after)
    context = {"project_id": identifier(request["project_id"]), "workflow": workflow,
               "input_sha256": checked_digest(request["input_sha256"]), "privacy": privacy,
               "catalog_sha256": digest(CATALOG), "medium": request.get("medium"),
               "text_only": request.get("text_only", False)}
    shards = request.get("shards", {})
    if not isinstance(shards, dict) or set(shards) - {"query", "work"}:
        raise ValueError("invalid shard dimensions")
    for parts in shards.values():
        if not isinstance(parts, list) or len({_key(p) for p in parts}) != len(parts):
            raise ValueError("duplicate or invalid shard")
    receipts = _receipts(request.get("receipts", []))
    decisions = {} if decisions is None else decisions
    if not isinstance(decisions, dict):
        raise ValueError("decisions must map challenge digests to host approval references")
    ready, gates, waiting, done = [], {}, [], {}
    coverage = None
    dimensions = {n["id"]: n.get("each") for n in nodes}
    consumed = set()
    for node in nodes:
        key, parents, each = node["id"], node["after"], node.get("each")
        if not all(p in done for p in parents):
            continue
        parts = sorted(shards.get(each, [])) if each else [None]
        if each == "work" and coverage is not None:
            parts = coverage["obtained"]
        if not parts:
            waiting.append({"node": key, "reason": "no_eligible_shards", "each": each})
            continue
        inputs = {p: digest(done[p]) for p in parents}
        gate = node.get("before")
        approval = challenge = None
        if gate:
            challenge = digest([context, gate, inputs, parts])
            if challenge not in decisions:
                pending = gates.setdefault(challenge, {"gate": gate, "challenge": challenge, "nodes": []})
                pending["nodes"].append(key)
                continue
            approval = identifier(decisions[challenge], "approval reference")
        successes = {}
        for part in parts:
            tid = f"{key}/{part}" if part else key
            # Only maps over the same dimension can select one parent shard.
            # A work ID may coincide with a query ID. Such edges are joins.
            lineage = {p: done[p][part] if each and each == dimensions[p] else inputs[p] for p in parents}
            task = {"schema": "lj-task/v1", **context, "task_id": tid, "op": node["op"],
                    "skill": node["skill"], "inputs": lineage, "approval_ref": approval,
                    "approval_challenge": challenge, "checks": node.get("checks", [])}
            task["task_sha256"] = digest(task)
            if tid not in receipts:
                ready.append(task)
                continue
            consumed.add(tid)
            row = receipts[tid]
            if row["task_sha256"] != task["task_sha256"]:
                raise RuntimeError("409: stale task receipt")
            if row["status"] != "ok":
                waiting.append({"node": tid, "reason": row["status"]})
                continue
            checks = row.get("checks", {})
            if (not isinstance(checks, dict) or not set(task["checks"]) <= checks.keys()
                    or any(value is not True for value in checks.values())):
                raise ValueError("missing or failed evidence checks")
            checked_digest(row["output_sha256"])
            if key == "reconcile":
                coverage = _coverage(row["coverage"], shards["work"])
            successes[part or "_"] = digest(row)
        if len(successes) == len(parts):
            done[key] = successes
    unused = sorted(set(receipts) - consumed)
    if unused and not (gates or waiting):
        raise RuntimeError("409: receipt outside the active plan")
    if gates:
        outcome = "need_human"
    elif waiting:
        causes = {w["reason"] for w in waiting}
        outcome = next((k for k in ("denied", "conflict", "invalid", "blocked", "need_human",
                                     "retryable", "partial") if k in causes), "blocked")
    else:
        outcome = "partial" if ready else "ok"
    return {"schema": "lj-status/v1", **context, "status": outcome,
            "ready": ready, "gates": list(gates.values()), "waiting": waiting,
            "complete": list(done), "unused_receipts": unused, "coverage": coverage,
            "stop_after": stop_after, "publication_authorized": False}
