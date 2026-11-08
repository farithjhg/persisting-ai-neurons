"""Evidence on learned answers over HTTP: POST .../consult/outcome, the audit field on a HIT, the evidence metrics."""

import unittest

from .support import ADMIN, NAME, Running

C = f"/v1/brains/{NAME}/consult"
A = f"/v1/brains/{NAME}/admin/consult"
CTX = {"labels": ["product:aurora"], "mentions": ["aurora lamp"]}


class ConsultEvidenceApiTest(unittest.TestCase):
    def setUp(self):
        self.r = Running(seeded=False)
        _, miss, _ = self.r.call("POST", f"{C}/recall", {"text": "What is the Aurora lamp?", "language": "en",
                                                          "context": CTX})
        self.key = miss["learn_key"]
        self.r.call("POST", f"{C}/learn", {"learn_key": self.key, "answer": "A dimmable floor lamp."})

    def tearDown(self):
        self.r.close()

    def outcome(self, event, verdict, source="user", **extra):
        body = {"learn_key": self.key, "event_id": event, "verdict": verdict, "source": source, **extra}
        return self.r.call("POST", f"{C}/outcome", body)

    def recall(self):
        return self.r.call("POST", f"{C}/recall", {"text": "Tell me about the Aurora lamp", "language": "en",
                                                    "context": CTX})[1]

    def test_an_outcome_is_recorded_and_a_wrong_one_withdraws(self):
        self.assertEqual(self.recall()["outcome"], "HIT")
        status, body, _ = self.outcome("g1", "confirmed")
        self.assertEqual((status, body["served"], body["confirmed"], body["state"]), (200, 1, 1, "live"))
        status, body, _ = self.outcome("s1", "wrong", "staff")
        self.assertEqual((status, body["state"], body["withdrawn_reason"]), (200, "withdrawn", "staff-correction"))
        miss = self.recall()
        self.assertEqual((miss["outcome"], miss["reason"], miss["learn_key"]), ("MISS", "withdrawn", self.key))
        _, metrics, _ = self.r.call("GET", f"{C}/metrics")
        self.assertEqual((metrics["outcomes_confirmed"], metrics["outcomes_wrong"], metrics["answers_withdrawn"]),
                         (1, 1, 1))
        _, answers, _ = self.r.call("GET", f"{C}/answers")
        self.assertEqual(answers["answers"][0]["state"], "withdrawn")

    def test_errors_map_to_400_404_409_and_the_token_is_required(self):
        self.assertEqual(self.outcome("g1", "maybe")[0], 400)
        self.assertEqual(self.outcome("g1", "wrong", extra=1)[0], 400)
        status, body, _ = self.r.call("POST", f"{C}/outcome", {"learn_key": "*|nope|en", "event_id": "g1",
                                                                "verdict": "wrong", "source": "user"})
        self.assertEqual((status, body["code"]), (404, "not_found"))
        self.assertEqual(self.outcome("g1", "confirmed")[0], 200)
        status, body, _ = self.outcome("g1", "wrong")
        self.assertEqual((status, body["code"]), (409, "conflict"))
        status, _, _ = self.r.call("POST", f"{C}/outcome", {"learn_key": self.key, "event_id": "g2",
                                                             "verdict": "wrong", "source": "user"}, token="wrong")
        self.assertEqual(status, 401)

    def test_the_fact_routes_can_not_change_consult_neurons(self):
        F = f"/v1/brains/{NAME}/admin/facts"
        status, body, _ = self.r.call("PUT", f"{F}/consult%3Acat%3Amenu%3Ax", {"type": "consult_node"}, token=ADMIN)
        self.assertEqual((status, body["code"]), (409, "conflict"))
        status, _, _ = self.r.call("PUT", f"{F}/x", {"type": "consult_item"}, token=ADMIN)
        self.assertEqual(status, 409)
        status, _, _ = self.r.call("DELETE", f"{F}/consult%3Astate", token=ADMIN)
        self.assertEqual(status, 409)
        link = f"{F}/consult%3Acat%3Am%3Aa/synapses/made_of/consult%3Acat%3Am%3Ab"
        self.assertEqual(self.r.call("PUT", link, {}, token=ADMIN)[0], 409)
        self.assertEqual(self.r.call("DELETE", link, token=ADMIN)[0], 409)

    def test_a_hit_carries_the_audit_the_policy_asks_for(self):
        self.assertIsNone(self.recall()["audit"])
        status, _, _ = self.r.call("PUT", f"{A}/policy", {"policy": {"audit_floor": 0.05, "max_wrong_upper": 0.05}},
                                   token=ADMIN)
        self.assertEqual(status, 200)
        self.assertEqual(self.recall()["audit"], "required")  # no audits yet: nothing is bounded
        _, metrics, _ = self.r.call("GET", f"{C}/metrics")
        self.assertEqual((metrics["audits"], metrics["wrong_rate_upper_95"], metrics["audit_required"]),
                         (0, 1.0, True))


if __name__ == "__main__":
    unittest.main()
