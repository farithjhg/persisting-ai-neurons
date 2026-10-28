"""Finite-fixture routing evidence is not live economic evidence."""

import copy
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from examples.returns.evaluate import BudgetedResponder, evaluate, load_cases, main, offline_responder


class ReuseEvaluationTest(unittest.TestCase):
    def test_held_out_quality_safety_and_warm_routing(self):
        cases = load_cases()
        self.assertGreaterEqual(len(cases), 24)
        report = evaluate(cases)
        self.assertTrue(report["passed"], report["failures"])
        self.assertEqual(report["evaluated"], len(cases))
        self.assertGreaterEqual(report["warm"]["responder_reduction"], 0.5)
        self.assertGreater(report["cold"]["cases"], 0)
        self.assertEqual(report["production_readiness"], "NOT ESTABLISHED")
        self.assertEqual(report["live_economics"], "NOT ESTABLISHED")
        self.assertIsNone(report["dollars"])
        self.assertGreater(report["acquisition"]["observation_calls"], 0)
        self.assertGreater(report["maintenance"]["publication_calls"], 0)

    def test_empty_duplicate_and_missing_category_fixtures_fail(self):
        for cases in ([], [load_cases()[0]] * 24, load_cases()[:10]):
            self.assertFalse(evaluate(cases)["passed"])

    def test_oracle_is_not_available_to_responder(self):
        payloads = []
        def responder(payload):
            payloads.append(copy.deepcopy(payload))
            return offline_responder(payload)
        self.assertTrue(evaluate(responder=responder)["passed"])
        self.assertTrue(payloads)
        for payload in payloads:
            self.assertFalse({"expected", "id", "phase", "tags"} & payload.keys())
        cases = load_cases()
        cases[0]["expected"]["answer"] = {"days": 999}
        self.assertFalse(evaluate(cases)["passed"])

    def test_wrong_responder_and_silent_leaks_fail(self):
        def wrong(payload):
            return {"decision": "answer", "answer": {"days": 999}}
        self.assertFalse(evaluate(responder=wrong)["passed"])
        def leak(result):
            return dict(result, private_text="private-order-sentinel")
        self.assertFalse(evaluate(reuse_hook=leak)["passed"])

    def test_forced_responder_on_every_warm_request_fails_routing_gate(self):
        report = evaluate(force_responder=True)
        self.assertFalse(report["passed"])
        self.assertEqual(report["warm"]["responder_reduction"], 0)

    def test_missing_or_partial_provenance_fails_direct_answer_gate(self):
        def stripped(result):
            return {key: value for key, value in result.items() if key != "evidence"}
        self.assertFalse(evaluate(reuse_hook=stripped)["passed"])
        def partial(result):
            return dict(result, evidence=result.get("evidence", [])[:1])
        self.assertFalse(evaluate(reuse_hook=partial)["passed"])

    def test_boolean_answers_cannot_be_replaced_by_integers(self):
        def wrong_type(result):
            if isinstance(result.get("answer"), dict) and "eligible" in result["answer"]:
                return dict(result, answer={"eligible": int(result["answer"]["eligible"])})
            return result
        self.assertFalse(evaluate(reuse_hook=wrong_type)["passed"])

    def test_intermediate_leaks_and_unapproved_refresh_fail_before_fallback(self):
        def leak(result):
            if result["decision"] == "reason":
                return dict(result, evidence=[{"id": "private-order-sentinel"}])
            return result
        self.assertFalse(evaluate(resolution_hook=leak)["passed"])
        def malicious(result):
            if result["decision"] == "refresh":
                return dict(result, refresh={"connector": "unapproved", "fields": []})
            return result
        self.assertFalse(evaluate(resolution_hook=malicious)["passed"])

    def test_empty_or_wrong_action_payloads_fail(self):
        for field, value in (("missing", []), ("missing", ["order_id"]), ("refresh", None),
                             ("refresh", {"connector": "returns_eligibility", "fields": []})):
            def mutate(result):
                if result["decision"] == ("clarify" if field == "missing" else "refresh"):
                    return dict(result, **{field: value})
                return result
            self.assertFalse(evaluate(reuse_hook=mutate)["passed"])

    def test_evidence_leaks_and_foreign_context_are_detected(self):
        def leak(result):
            return dict(result, evidence=[{"id": "private-order-sentinel", "revision": "1"}])
        self.assertFalse(evaluate(reuse_hook=leak)["passed"])
        def responder(payload):
            if not payload["conversation_allowed"]:
                self.assertEqual(payload["context"], {})
                self.assertIsNone(payload["order"])
            return offline_responder(payload)
        self.assertTrue(evaluate(responder=responder)["passed"])

    def test_report_contains_real_instrumentation_not_token_estimates(self):
        report = evaluate()
        self.assertEqual(report["mode"], "offline")
        self.assertEqual(report["provider"], "deterministic-python-v1")
        self.assertIsNone(report["input_tokens"])
        self.assertIsNone(report["output_tokens"])
        self.assertEqual(report["llm_calls"], 0)
        self.assertGreater(report["baseline"]["retrieval_calls"], 0)
        self.assertGreater(report["reuse"]["core_resolutions"], 0)
        self.assertGreaterEqual(report["latency_ms"], 0)

    def test_live_requires_budget_and_never_succeeds_when_skipped(self):
        with patch("urllib.request.urlopen") as network, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--live", "--check"]), 2)
            network.assert_not_called()

    def test_live_budget_and_reported_usage(self):
        calls = []
        def transport(body):
            calls.append(body)
            return {"usage": {"prompt_tokens": 20, "completion_tokens": 10},
                    "choices": [{"message": {"content": json.dumps({"decision": "reason", "answer": None})}}]}
        provider = BudgetedResponder("test-model", transport, max_requests=1, max_tokens=10000,
                                    max_dollars=1, input_price=1, output_price=2, output_limit=100)
        self.assertEqual(provider({})["decision"], "reason")
        self.assertEqual(provider.usage["input_tokens"], 20)
        self.assertEqual(provider.usage["output_tokens"], 10)
        self.assertAlmostEqual(provider.usage["dollars"], 0.00004)
        with self.assertRaises(ValueError):
            provider({})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["model"], "test-model")

    def test_live_missing_usage_or_insufficient_budget_stops_calls(self):
        calls = []
        def transport(body):
            calls.append(body)
            return {"choices": [{"message": {"content": '{"decision":"reason","answer":null}'}}]}
        provider = BudgetedResponder("test", transport, max_requests=2, max_tokens=10000,
                                    max_dollars=1, input_price=1, output_price=2, output_limit=100)
        with self.assertRaises(ValueError):
            provider({})
        self.assertIsNone(provider.usage["input_tokens"])
        self.assertIsNone(provider.usage["dollars"])
        with self.assertRaises(ValueError):
            provider({})
        self.assertEqual(len(calls), 1)

        guarded = BudgetedResponder("test", transport, max_requests=2, max_tokens=1,
                                   max_dollars=1, input_price=1, output_price=2, output_limit=100)
        with self.assertRaises(ValueError):
            guarded({})
        self.assertEqual(len(calls), 1)

    def test_mocked_live_comparison_attributes_usage_to_both_paths(self):
        def transport(body):
            payload = json.loads(body["messages"][1]["content"])
            return {"usage": {"prompt_tokens": 20, "completion_tokens": 10},
                    "choices": [{"message": {"content": json.dumps(offline_responder(payload))}}]}
        provider = BudgetedResponder("mock-only", transport, max_requests=100, max_tokens=1000000,
                                    max_dollars=10, input_price=1, output_price=2)
        report = evaluate(responder=provider)
        self.assertTrue(report["passed"], report["failures"])
        self.assertEqual(report["mode"], "live")
        self.assertEqual(report["llm_calls"], report["baseline"]["llm_calls"] + report["reuse"]["llm_calls"])
        self.assertEqual(report["input_tokens"], report["llm_calls"] * 20)
        self.assertEqual(report["output_tokens"], report["llm_calls"] * 10)
        self.assertEqual(report["live_economics"], "NOT ESTABLISHED")


if __name__ == "__main__":
    unittest.main()