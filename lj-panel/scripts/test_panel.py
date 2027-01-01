"""Synthetic offline tests for the portable helper."""
import unittest

import panel


class Consultation(unittest.TestCase):
    def setUp(self):
        self.spec = dict(question="严格复核统计结论", evidence_sha256="c"*64, privacy="published")
        self.reviews = [
            dict(slot=b["slot"], panel=b["panel"], evidence_sha256=b["evidence_sha256"],
                 lineage=name, modelId=name, realized_model=name, actual_tier="high", effort="high",
                 review_sha256=b["slot"]*64, content_returned=True, authorization="approved", identity_proof="matched")
            for b, name in zip(panel.prepare(self.spec), ("glm-test", "qwen-test"))
        ]

    def test_modes(self):
        for q, mode in [("新增什么服务或维持现状", "planning"), ("官网与下载仓如何分工", "comparison"),
                        ("商讨关键证据", "deliberation"), ("严格复核统计结论", "strict_review")]:
            self.assertEqual(panel.prepare(dict(self.spec, question=q))[0]["mode"], mode)
        self.assertTrue(panel.prepare(dict(self.spec, question="要求真实交叉回应"))[0]["cross_check"])
        self.assertEqual(panel.classify("text", "blind_review"), "strict_review")

    def test_leading_material(self):
        with self.assertRaises(ValueError):
            panel.prepare(dict(self.spec, question="主持人倾向A"))
        with self.assertRaises(ValueError):
            panel.prepare(dict(self.spec, roles={"a": "I prefer option A", "b": "test"}))

    def test_fail_closed(self):
        self.assertEqual(panel.collect(self.spec, self.reviews)["status"], "need_human")
        for delta in [dict(actual_tier="low"), dict(identity_proof="unknown"), dict(authorization="denied"),
                      dict(content_returned=False), dict(openCode={"matched": True, "upstream_model": "unknown"}), dict(modelId="glm-second", realized_model="glm-second"),
                      dict(speed_effort={"speed": "priority"}), dict(decisive_objection=True)]:
            result = panel.collect(self.spec, [self.reviews[0], dict(self.reviews[1], **delta)])
            self.assertEqual(result["status"], "partial", delta)
            self.assertFalse(result["dispatch_authorized"])

    def test_stale_and_missing(self):
        self.assertEqual(panel.collect(self.spec, self.reviews[:1])["retry"], ["b"])
        with self.assertRaisesRegex(RuntimeError, "409"):
            panel.collect(dict(self.spec, evidence_sha256="f"*64), self.reviews)

    def test_preserve_unverified_without_retry(self):
        result = panel.collect(self.spec, [self.reviews[0], dict(self.reviews[1], identity_proof="unknown")])
        self.assertEqual(result["retry"], [])
        self.assertEqual(result["evidence_pending"], ["b"])
        self.assertEqual(result["drafts_preserved"], ["b"])
        self.assertEqual(result["dimensions"]["b"]["content_status"], "returned")
        self.assertEqual(result["dimensions"]["b"]["identity_status"], "unknown")
        self.assertEqual(result["status"], "partial")
        conflict = panel.collect(self.spec, [self.reviews[0], dict(self.reviews[1], identityConflict=True)])
        self.assertEqual(conflict["quarantine"], ["b"])
        self.assertEqual(conflict["retry"], [])

    def _gateway_reviews(self, **changes):
        spec = dict(self.spec, question="讨论双网关独立席位", roles={"seat-alpha": "independent assessment",
                                                                      "seat-beta": "independent assessment"})
        rows = []
        for brief in panel.prepare(spec):
            model = brief["slot"]
            row = dict(slot=brief["slot"], panel=brief["panel"], evidence_sha256=brief["evidence_sha256"],
                       lineage="gateway/" + model, modelId=model, realized_model=model, actual_tier="high",
                       effort="high", review_sha256=("c" if model == "seat-alpha" else "d") * 64, content_returned=True,
                       authorization="approved", identity_proof="matched",
                       identity_receipt={"provider": "gateway", "model": model, "run_id": "run-" + model,
                                         "call_id": "call-" + model})
            row.update(changes.get(model, {}))
            rows.append(row)
        return spec, rows

    def test_gateway_identity_capability_missing_stops_and_preserves_body(self):
        spec, reviews = self._gateway_reviews(**{"seat-alpha": {"identity_capability": False}})
        result = panel.collect(spec, reviews)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["identity_gate"], "blocked")
        self.assertEqual(result["identity_blocked"], ["seat-alpha"])
        self.assertEqual(result["unverified_reasons"]["seat-alpha"], "identity_capability_missing")
        self.assertEqual(result["evidence_pending"], ["seat-alpha"])
        self.assertEqual(result["retry"], [])
        self.assertIn("response body returned", result["error"])

    def test_gateway_requires_structured_identity_receipt_for_formal_conclusion(self):
        spec, reviews = self._gateway_reviews(**{"seat-alpha": {"identity_receipt": None}})
        result = panel.collect(spec, reviews)
        self.assertFalse(result["formal_conclusion"])
        self.assertEqual(result["unverified_reasons"]["seat-alpha"], "identity_receipt_missing")
        self.assertEqual(result["dimensions"]["seat-alpha"]["content_status"], "returned")
        self.assertEqual(result["retry"], [])
        verified_reviews = self._gateway_reviews()[1]
        verified_reviews[0]["identity_proof"] = "unknown"
        verified = panel.collect(spec, verified_reviews)
        self.assertTrue(verified["formal_conclusion"])
        self.assertEqual(verified["status"], "need_human")

    def test_unverified_without_body_is_not_automatically_retried(self):
        result = panel.collect(self.spec, [self.reviews[0], dict(self.reviews[1], content_returned=False)])
        self.assertEqual(result["dimensions"]["b"]["content_status"], "missing")
        self.assertEqual(result["retry"], [])

    def test_multi_seat_identity_statuses_are_separate(self):
        spec, reviews = self._gateway_reviews(**{"seat-beta": {"identity_receipt": {"provider": "gateway", "model": "seat-beta"}}})
        result = panel.collect(spec, reviews)
        self.assertEqual(result["identity_blocked"], ["seat-beta"])
        self.assertEqual(result["dimensions"]["seat-alpha"]["identity_status"], "authenticated")
        self.assertEqual(result["dimensions"]["seat-beta"]["identity_status"], "unauthenticated")
        self.assertEqual(result["unverified"], ["seat-beta"])

    def test_explicit_identity_provider_rejects_forged_provider(self):
        spec, reviews = self._gateway_reviews(**{
            "seat-alpha": {
                "lineage": "direct/seat-alpha",
                "identity_receipt_required": True,
                "identity_provider": "trusted-broker",
                "identity_receipt": {"provider": "forged-broker", "model": "seat-alpha", "run_id": "r1", "call_id": "c1"},
            }
        })
        result = panel.collect(spec, reviews)
        self.assertEqual(result["unverified_reasons"]["seat-alpha"], "identity_receipt_provider_mismatch")
        self.assertFalse(result["formal_conclusion"])
