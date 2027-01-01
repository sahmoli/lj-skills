#!/usr/bin/env python3
"""Prepare neutral briefs and check independent return slots without calling a model."""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.anchors import identifier
from _lj.planner import CODES, checked_digest, digest
from _lj.policy import PUBLIC, check_payload, public_json


MODES = {
    "strict_review": r"严格(?:复核|审查|盲审|评审)|严审|盲审|strict[ _-]review|blind[ _-]review",
    "comparison": r"比较|对比|取舍|分工|二选一|compare|versus|\bvs\.?\s|trade.?off",
    "planning": r"从零|规划|计划|新增|怎样决定|from scratch|\bplan(?:ning)?\b",
    "deliberation": r".*",
}
# Gateway-routed seats can expose a model name in an otherwise ordinary text
# response.  When structured receipt gating is required (via
# `identity_receipt_required`, explicit `identity_provider`, or a gateway
# provider prefix), the seat needs an execution-bound identity receipt before
# its response can be used in a formal panel conclusion.
GATEWAY_IDENTITY_PROVIDERS = ("gateway",)
IDENTITY_RECEIPT_FIELDS = ("provider", "model", "run_id", "call_id")
LEAD = re.compile(r"主持人.{0,8}(?:偏好|倾向|结论|希望|首选|支持)|(?:我|我们)(?:更|已经|已|个人)?(?:倾向|偏好|首选|认定|更喜欢)"
                  r"|请(?:证明|支持|赞同|认同|只论证)|(?:moderator|chair|host|lead)(?:'s)?\s+(?:prefers?|preference|favou?rs?|conclusion|baseline)"
                  r"|\bi (?:prefer|favou?r|lean toward)|confirm (?:my|our)|argue (?:only )?for", re.I)


def neutral(value):
    text = identifier(value)
    if LEAD.search(re.sub(r"[\u200b-\u200f\ufeff]", "", unicodedata.normalize("NFKC", text))):
        raise ValueError("leading prompt")
    return text


def classify(question, override=None):
    if override == "blind_review":
        return "strict_review"
    if override is not None:
        if override not in MODES:
            raise ValueError("unknown consultation mode")
        return override
    return next(k for k, pattern in MODES.items() if re.search(pattern, question, re.I))


def _model_text(value):
    return identifier(value).casefold() if isinstance(value, str) and value.strip() else ""


def _gateway_requirement(receipt, review, *values):
    """Return (required, expected_provider) without self-trusting receipt['provider']."""
    explicit_provider = _model_text(review.get("identity_provider")) if isinstance(review, dict) else ""
    if explicit_provider:
        return True, explicit_provider
    texts = [_model_text(value) for value in values]
    if isinstance(receipt, dict):
        texts.extend(_model_text(receipt.get(key)) for key in ("provider", "backend", "model", "realized_model"))
    for provider in GATEWAY_IDENTITY_PROVIDERS:
        if any(re.search(rf"(?:^|[/_.:-]){re.escape(provider)}(?:$|[/_.:-])", text) or text == provider for text in texts):
            return True, provider
    if isinstance(review, dict) and review.get("identity_receipt_required") is True:
        return True, None
    return False, None


def _identity_receipt_state(review, actual, requested, lineage):
    """Describe the identity gate without trusting model self-reporting.

    A structured receipt is intentionally small and transport-neutral.  The
    host may add fields, but these four bindings are required whenever a
    gateway-routed seat requires execution-bound identity proof.  Existing
    non-gateway receipts keep their legacy identity checks.
    """
    receipt = review.get("identity_receipt")
    required, expected_provider = _gateway_requirement(receipt, review, lineage, actual, requested)
    if not required:
        matched = review.get("identity_proof") == "matched"
        return {"required": False, "authenticated": matched, "status": "authenticated" if matched else "unknown",
                "reason": None, "receipt": None}
    if review.get("identity_capability") is False or review.get("identity_capability") in {
            "missing", "unavailable", "unsupported"}:
        return {"required": True, "authenticated": False, "status": "capability_missing",
                "reason": "identity_capability_missing", "receipt": None}
    if not isinstance(receipt, dict):
        return {"required": True, "authenticated": False, "status": "unauthenticated",
                "reason": "identity_receipt_missing", "receipt": None}
    missing = [key for key in IDENTITY_RECEIPT_FIELDS
               if not isinstance(receipt.get(key), str) or not receipt[key].strip()]
    if missing:
        return {"required": True, "authenticated": False, "status": "unauthenticated",
                "reason": "identity_receipt_incomplete:" + ",".join(missing), "receipt": None}
    provider = _model_text(receipt.get("provider"))
    model = _model_text(receipt.get("model"))
    expected = {_model_text(actual), _model_text(requested)} - {"", "unknown"}
    if expected_provider is not None and provider != expected_provider:
        reason = "identity_receipt_provider_mismatch"
    elif expected and not any(model == candidate or model.endswith("/" + candidate) or candidate.endswith("/" + model)
                              for candidate in expected):
        reason = "identity_receipt_model_mismatch"
    elif (receipt.get("status") in {"conflict", "mismatch", "unverified", "unauthenticated"}
          or receipt.get("verified") is False):
        reason = "identity_receipt_unverified"
    else:
        return {"required": True, "authenticated": True, "status": "authenticated", "reason": None,
                "receipt": {"provider": receipt["provider"], "model": receipt["model"],
                             "run_id": receipt["run_id"], "call_id": receipt["call_id"]}}
    return {"required": True, "authenticated": False, "status": "unauthenticated", "reason": reason, "receipt": None}


def prepare(spec):
    check_payload(spec)
    if spec.get("privacy") not in PUBLIC or spec.get("referee", False) is not False:
        raise PermissionError("restricted material")
    evidence = checked_digest(spec["evidence_sha256"])
    baseline = checked_digest(spec["baseline_sha256"]) if "baseline_sha256" in spec else None
    question = neutral(spec["question"].strip())
    mode = classify(question, spec.get("mode"))
    cross = spec.get("cross_check") is True or bool(re.search(
        r"互评|交叉回应|交叉质疑|彼此质疑|cross[- ]check|peer critique|rebuttal", question, re.I))
    roles = spec.get("roles", dict(a="independent assessment", b="independent assessment"))
    if not isinstance(roles, dict) or len(roles) < 2:
        raise ValueError("independent slots required")
    if len({identifier(slot).casefold() for slot in roles}) != len(roles):
        raise ValueError("ambiguous reviewer slots")
    panel = digest([spec["privacy"], baseline, evidence, question, roles, mode, cross])
    return [{"panel": panel, "slot": identifier(slot), "question": question,
             "evidence_sha256": evidence, "test": neutral(role), "mode": mode, "cross_check": cross}
            for slot, role in sorted(roles.items())]


def collect(spec, reviews):
    slots = {b["slot"]: b for b in prepare(spec)}
    outputs, lineages, hashes = {}, set(), set()
    dimensions, quarantine, unverified = {}, [], []
    unverified_reasons, identity_blocked = {}, []
    strict = next(iter(slots.values()))["mode"] == "strict_review"
    peer = next(iter(slots.values()))["cross_check"]
    models, verdicts, families = set(), set(), set()
    if not isinstance(reviews, list):
        raise ValueError("review receipts must be an array")
    check_payload(reviews)
    for r in reviews:
        slot = r["slot"]
        if slot not in slots or slot in outputs or r["panel"] != slots[slot]["panel"] or r["evidence_sha256"] != slots[slot]["evidence_sha256"]:
            raise RuntimeError("409: duplicate or stale review")
        outputs[slot] = checked_digest(r["review_sha256"])
        hashes.add(outputs[slot])
        lineages.add(identifier(r["lineage"]).casefold())
        actual, requested = r.get("realized_model"), r.get("modelId")
        tier, effort = r.get("actual_tier"), r.get("effort")
        proof, grant = r.get("identity_proof"), r.get("authorization")
        done = r.get("peer_critique_completed") is True
        identity = _identity_receipt_state(r, actual, requested, r.get("lineage"))
        dimensions[slot] = dict(content_returned=r.get("content_returned") is True,
                                content_status="returned" if r.get("content_returned") is True else "missing",
                                identity_proof=proof or "unknown", actual_tier=tier or "unknown",
                                authorization=grant or "unknown", peer_critique_completed=done,
                                identity_required=identity["required"],
                                identity_authenticated=identity["authenticated"],
                                identity_status=identity["status"],
                                identity_receipt=identity["receipt"])
        if actual and actual != "unknown":
            model = identifier(actual).casefold().split("/")[-1]
            models.add(model)
            family = re.match(r"^(gpt|claude|gemini|grok|qwen|glm|doubao|minimax|deepseek|muse)(?=[-.\d]|$)", model)
            families.add(family[1] if family else model)
        route = r.get("openCode") or {}
        if (route.get("conflict") or proof == "conflict" or r.get("identityConflict") or r.get("modelStatus") == "mismatch"
                or r.get("speed_effort", {}).get("speed") in ("fast", "priority", "ultrafast")
                or grant == "denied" or r.get("disposition") == "quarantined"
                or (actual and requested and actual != "unknown" and actual != requested)
                or (tier and effort and tier != "unknown" and tier != effort)):
            quarantine.append(slot)
        elif (route or r.get("verified") is False or r.get("ok") is False or r.get("modelStatus") == "unverified"
              or not dimensions[slot]["content_returned"] or (proof != "matched" and not identity["authenticated"])
              or grant not in ("panel-approved", "local-read-only", "approved")
              or not actual or actual == "unknown" or actual != requested
              or tier not in ("low", "medium", "high", "xhigh", "max", "ultra") or tier != effort
              or not identity["authenticated"]):
            unverified.append(slot)
            reason = identity["reason"]
            if reason is None:
                reason = "content_missing" if not dimensions[slot]["content_returned"] else "identity_unverified"
            unverified_reasons[slot] = reason
        if identity["required"] and not identity["authenticated"]:
            identity_blocked.append(slot)
            dimensions[slot]["identity_error"] = identity["reason"] or "identity_unverified"
        if r.get("verdict"):
            verdicts.add(identifier(r["verdict"]).casefold())
        peer |= r.get("decisive_objection") is True
    missing = sorted(set(slots) - set(outputs))
    peer |= len(verdicts) > 1
    partial = (missing or len(lineages) < 2 or len(hashes) != len(outputs) or quarantine
               or (models and len(families) < len(outputs))
               or (peer and any(not v["peer_critique_completed"] for v in dimensions.values()))
               or (strict and (unverified or len(models) < 2))
               or identity_blocked)
    retained = sorted(k for k in unverified if dimensions[k]["content_returned"])
    # Unverified calls are retained as drafts. Retrying requires an explicit
    # host action, so this helper never schedules an automatic retry.
    retry = sorted(set(missing))
    if identity_blocked:
        returned = any(dimensions[slot]["content_returned"] for slot in identity_blocked)
        identity_error = ("unverified_identity: response body returned but provider identity was not authenticated"
                          if returned else
                          "unverified_identity: response body was not returned and provider identity was not "
                          "authenticated")
    elif unverified:
        identity_error = "unverified: response body or identity requirements remain unresolved"
    else:
        identity_error = None
    return {"status": "partial" if partial else "need_human",
            "dimensions": dimensions, "unverified": unverified, "quarantine": quarantine,
            "unverified_reasons": unverified_reasons,
            "identity_blocked": sorted(identity_blocked),
            "identity_gate": "blocked" if identity_blocked else "clear",
            "formal_conclusion": not bool(identity_blocked or missing or quarantine or unverified),
            "error": identity_error,
            "peer_retry": sorted(k for k, d in dimensions.items()
                                  if peer and k not in retained + quarantine + unverified
                                  and not d["peer_critique_completed"]),
            "peer_required": peer, "retry": retry, "evidence_pending": retained,
            "drafts_preserved": retained,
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
