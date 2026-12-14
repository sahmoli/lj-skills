#!/usr/bin/env python3
"""Prepare neutral briefs and check independent return slots without calling a model."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.anchors import identifier
from _lj.planner import CODES, checked_digest, digest
from _lj.policy import PUBLIC, check_payload, public_json


def prepare(spec):
    check_payload(spec)
    if spec.get("privacy") not in PUBLIC or spec.get("referee", False) is not False:
        raise PermissionError("restricted material")
    evidence = checked_digest(spec["evidence_sha256"])
    baseline = checked_digest(spec["baseline_sha256"])
    question = identifier(spec["question"].strip(), "neutral question")
    roles = spec["roles"]
    if not isinstance(roles, dict) or len(roles) < 2:
        raise ValueError("independent slots required")
    if len({identifier(slot).casefold() for slot in roles}) != len(roles):
        raise ValueError("ambiguous reviewer slots")
    panel = digest([spec["privacy"], baseline, evidence, question, roles])
    return [{"panel": panel, "slot": identifier(slot), "question": question,
             "evidence_sha256": evidence, "test": identifier(role)}
            for slot, role in sorted(roles.items())]


def collect(spec, reviews):
    slots = {b["slot"]: b for b in prepare(spec)}
    outputs, lineages, hashes = {}, set(), set()
    if not isinstance(reviews, list):
        raise ValueError("review receipts must be an array")
    check_payload(reviews)
    for r in reviews:
        slot = r["slot"]
        if slot in outputs or r["panel"] != slots[slot]["panel"] or r["evidence_sha256"] != slots[slot]["evidence_sha256"]:
            raise RuntimeError("409: duplicate or stale review")
        outputs[slot] = checked_digest(r["review_sha256"])
        hashes.add(outputs[slot])
        lineages.add(identifier(r["lineage"]).casefold())
    missing = sorted(set(slots) - set(outputs))
    return {"status": "partial" if missing or len(lineages) < 2 or len(hashes) != len(outputs) else "need_human",
            "missing": missing, "review_sha256": outputs, "declared_lineages": len(lineages),
            "duplicate_outputs": len(outputs) - len(hashes), "independence": "not_assessed",
            "adjudication": "pending", "dispatch_authorized": False}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("spec", type=Path, help="Public metadata and baseline digest only")
    ap.add_argument("--returns", type=Path, help="Host-verified array of review receipts")
    args = ap.parse_args(argv)
    try:
        spec = public_json(args.spec.read_bytes())
        briefs = prepare(spec)
        if args.returns:
            result = collect(spec, public_json(args.returns.read_bytes()))
        else:
            result = {"status": "ok", "briefs": briefs, "dispatch_authorized": False}
    except PermissionError:
        result = {"status": "denied"}
    except RuntimeError:
        result = {"status": "conflict"}
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        result = {"status": "invalid"}
    print(json.dumps(result, sort_keys=True))
    return CODES[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
