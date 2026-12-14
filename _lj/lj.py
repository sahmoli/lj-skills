#!/usr/bin/env python3
"""Local CLI. JSON to stdout, read-only, no plugins, no execution of submitted commands."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _lj.anchors import locate, replay
from _lj.bindings import check_bindings
from _lj.layout import LAYOUTS, layout_spec
from _lj.planner import CATALOG, CODES, plan, status
from _lj.store import sha256_file


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def load(path):
    raw = sys.stdin.buffer.read() if str(path) == "-" else path.read_bytes()
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite number")))


def route(name):
    op = CATALOG["aliases"].get(name, name)
    if op == "plan":
        return {"skill": "lj-question", "op": "plan"}
    if op in CATALOG["ops"]:
        return {"skill": CATALOG["ops"][op], "op": op}
    if op in CATALOG["ops"].values():
        return {"skill": op, "op": None}
    raise ValueError("unknown route")


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="verb", required=True)
    commands.add_parser("route", help="Resolve a public name, operation or legacy alias").add_argument("name")
    commands.add_parser("layout", help="Return pane roles without opening files").add_argument("name", choices=LAYOUTS)
    p = commands.add_parser("plan", help="Inspect one recipe without opening project files")
    p.add_argument("workflow", choices=CATALOG["recipes"])
    p.add_argument("--stop-after")
    p.add_argument("--medium", choices=["web", "slides"])
    p.add_argument("--text-only", action="store_true")
    p = commands.add_parser("status", help="Compute a frontier from host-verified state and decisions")
    p.add_argument("state", type=Path)
    p.add_argument("--decisions", type=Path, help="Trusted caller only: current challenge -> approval reference")
    p.add_argument("--stop-after")
    p = commands.add_parser("anchor", help="Locate a selector or verify a frozen anchor")
    p.add_argument("source", type=Path)
    p.add_argument("selector", type=Path)
    p.add_argument("--relocate", action="store_true", help="Recompute offsets and require review on changed bytes")
    p = commands.add_parser("bind", help="Check named result spans in one source against one sealed ledger")
    p.add_argument("source", type=Path)
    p.add_argument("ledger", type=Path)
    p.add_argument("bindings", type=Path)
    commands.add_parser("hash", help="Hash original bytes").add_argument("file", type=Path)
    return cli


def execute(args):
    if args.verb == "route":
        return route(args.name)
    if args.verb == "layout":
        return layout_spec(args.name)
    if args.verb == "plan":
        return {"workflow": args.workflow, "nodes": plan(args.workflow, stop_after=args.stop_after,
                                                         medium=args.medium, text_only=args.text_only)}
    if args.verb == "status":
        return status(load(args.state), decisions=load(args.decisions) if args.decisions else None,
                      stop_after=args.stop_after)
    if args.verb == "anchor":
        raw, spec = args.source.read_bytes(), load(args.selector)
        if "schema" in spec:
            result = replay(raw, spec, relocate=args.relocate)
            if result["relocated"]:
                result["status"] = "need_human"
            return result
        if args.relocate:
            raise ValueError("relocation requires a frozen anchor")
        return {"anchor": locate(raw, **spec), "quote_matched": True,
                "interpretation": "not_assessed", "use_permission": "not_granted"}
    if args.verb == "bind":
        return {"matches": check_bindings(args.source.read_bytes(), load(args.ledger), load(args.bindings)),
                "scope": "specified_spans_only", "reproduction": "not_assessed"}
    return {"sha256": sha256_file(args.file)}


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        reply = execute(args)
    except PermissionError:
        reply = {"status": "denied"}
    except RuntimeError:
        reply = {"status": "conflict", "code": 409}
    except FileNotFoundError:
        reply = {"status": "blocked", "reason": "missing_input"}
    except OSError:
        reply = {"status": "retryable", "reason": "io_error"}
    except (TypeError, ValueError, AttributeError, KeyError, IndexError, ArithmeticError):
        reply = {"status": "invalid", "reason": "malformed_input_or_mismatch"}
    reply.setdefault("status", "ok")
    reply["exit"] = CODES[reply["status"]]
    print(json.dumps(reply, ensure_ascii=True, sort_keys=True, allow_nan=False))
    return reply["exit"]


if __name__ == "__main__":
    raise SystemExit(main())
