"""The consult routes over HTTP: the same generic API an online shop and a restaurant use, with the brain token."""

import unittest

from .support import ADMIN, NAME, Running

C = f"/v1/brains/{NAME}/consult"


class ConsultApiTest(unittest.TestCase):
    def setUp(self):
        self.r = Running(seeded=False)

    def tearDown(self):
        self.r.close()

    def test_recall_miss_learn_then_hit_in_another_session(self):
        status, s1, _ = self.r.call("POST", f"{C}/sessions", {"labels": ["shop:main"]})
        self.assertEqual(status, 201)
        ctx = {"labels": ["product:aurora"], "mentions": ["aurora lamp"], "version": "v1"}
        status, miss, _ = self.r.call("POST", f"{C}/recall", {"session": s1["session"], "text": "What is the Aurora lamp?",
                                                               "language": "en", "context": ctx})
        self.assertEqual((status, miss["outcome"], miss["reason"]), (200, "MISS", "unknown"))
        self.assertEqual(miss["learn_key"], "product:aurora|describe|en")
        status, learned, _ = self.r.call("POST", f"{C}/learn", {"learn_key": miss["learn_key"],
                                                                 "answer": "A dimmable floor lamp.", "ttl_seconds": 3600})
        self.assertEqual((status, learned["learned"]), (201, True))
        self.assertIsNotNone(learned["expires_at"])
        status, hit, _ = self.r.call("POST", f"{C}/recall", {"text": "Tell me about the Aurora lamp", "language": "en",
                                                              "context": ctx})
        self.assertEqual((status, hit["outcome"], hit["answer"]), (200, "HIT", "A dimmable floor lamp."))
        self.assertNotEqual(hit["session"], s1["session"])
        status, metrics, _ = self.r.call("GET", f"{C}/metrics")
        self.assertEqual((metrics["total_llm_calls"], metrics["answer_hits"], metrics["answers_learned"]), (1, 1, 1))
        status, answers, _ = self.r.call("GET", f"{C}/answers")
        self.assertEqual([a["key"] for a in answers["answers"]], [miss["learn_key"]])

    def test_refusals_and_errors_use_the_error_table(self):
        _, miss, _ = self.r.call("POST", f"{C}/recall", {"text": "Do you ship abroad?", "language": "en"})
        status, body, _ = self.r.call("POST", f"{C}/learn", {"learn_key": miss["learn_key"],
                                                              "answer": "Write to help@shop.example and ask."})
        self.assertEqual((status, body["code"]), (422, "personal_data"))
        status, body, _ = self.r.call("POST", f"{C}/learn", {"learn_key": "*|nope|en", "answer": "x"})
        self.assertEqual((status, body["code"]), (404, "not_found"))
        status, body, _ = self.r.call("POST", f"{C}/recall", {"text": "hi"})
        self.assertEqual((status, body["code"]), (400, "bad_request"))
        status, body, _ = self.r.call("POST", f"{C}/recall", {"text": "hi", "language": "en", "session": "consult:s9"})
        self.assertEqual((status, body["code"]), (404, "not_found"))
        status, _, _ = self.r.call("POST", f"{C}/recall", {"text": "hi", "language": "en"}, token="wrong")
        self.assertEqual(status, 401)

    def test_rank_feedback_and_close(self):
        topics = ["topic:weather", "topic:history"]
        _, s, _ = self.r.call("POST", f"{C}/sessions", {"labels": ["guest:tourist"]})
        sid = s["session"]
        status, body, _ = self.r.call("POST", f"{C}/feedback", {"session": sid, "candidate": "topic:history",
                                                                 "outcome": "engaged"})
        self.assertEqual((status, body["recorded"]), (200, True))
        status, closed, _ = self.r.call("POST", f"{C}/sessions/{sid}/close", {"outcome": "paid"})
        self.assertEqual((status, closed["status"], closed["learned"]), (200, "closed", 2))
        status, ranked, _ = self.r.call("POST", f"{C}/rank", {"candidates": topics,
                                                               "context": {"labels": ["guest:tourist"]}})
        self.assertEqual([c["id"] for c in ranked["ranked"]], ["topic:history", "topic:weather"])
        status, body, _ = self.r.call("POST", f"{C}/feedback", {"session": sid, "candidate": "topic:history",
                                                                 "outcome": "engaged"})
        self.assertEqual((status, body["code"]), (409, "session_closed"))
        status, read, _ = self.r.call("GET", f"{C}/sessions/{sid}")
        self.assertEqual((status, read["status"]), (200, "closed"))

    def test_a_catalogue_needs_the_admin_token_and_then_checks_declared_exclusions(self):
        catalogue = {"version": "v1",
                     "items": {"product:steel": {"group": "watches"}, "product:titanium": {"group": "watches"},
                               "product:unlabelled": {"group": "watches", "known": False}},
                     "links": [["product:steel", "has", "material:nickel"]],
                     "rules": [{"name": "exclude-declared", "paths": [["has"]]}]}
        path = f"/v1/brains/{NAME}/admin/consult/catalogues/shop"
        status, _, _ = self.r.call("PUT", path, catalogue)
        self.assertEqual(status, 401)  # the brain token opens no admin route
        status, body, _ = self.r.call("PUT", path, catalogue, token=ADMIN)
        self.assertEqual((status, body["changed"], body["items"]), (200, True, 3))
        status, body, _ = self.r.call("GET", f"{C}/catalogues/shop")
        self.assertEqual((status, body["version"]), (200, "v1"))
        _, s, _ = self.r.call("POST", f"{C}/sessions", {})
        status, body, _ = self.r.call("POST", f"{C}/declare", {"session": s["session"], "properties": ["material:nickel"]})
        self.assertEqual((status, body["declared"]), (200, ["material:nickel"]))
        status, body, _ = self.r.call("POST", f"{C}/check", {"catalogue": "shop", "session": s["session"],
                                                              "items": ["product:steel", "product:titanium",
                                                                        "product:unlabelled"]})
        self.assertEqual([r["verdict"] for r in body["results"]], ["vetoed", "allowed", "unknown"])
        status, body, _ = self.r.call("POST", f"{C}/alternatives", {"catalogue": "shop", "group": "watches",
                                                                     "session": s["session"]})
        self.assertEqual((status, body["items"]), (200, ["product:titanium"]))
        status, body, _ = self.r.call("POST", f"{C}/check", {"catalogue": "nope", "items": ["x"]})
        self.assertEqual((status, body["code"]), (404, "not_found"))

    def test_observe_and_forget(self):
        _, s, _ = self.r.call("POST", f"{C}/sessions", {})
        status, body, _ = self.r.call("POST", f"{C}/observe", {"session": s["session"], "kind": "event",
                                                                "data": {"name": "greeted"}})
        self.assertEqual((status, body["observed"]), (200, 1))
        _, miss, _ = self.r.call("POST", f"{C}/recall", {"text": "Do you ship abroad?", "language": "en"})
        self.r.call("POST", f"{C}/learn", {"learn_key": miss["learn_key"], "answer": "Yes, to the EU."})
        status, body, _ = self.r.call("POST", f"{C}/forget", {"learn_key": miss["learn_key"]})
        self.assertEqual((status, body["forgotten"]), (200, True))


if __name__ == "__main__":
    unittest.main()
