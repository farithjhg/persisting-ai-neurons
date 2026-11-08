"""The learn loop over the wire: POST /consult {resolve, language} issues a learn_key on a
learnable MISS; POST /consult/learn keeps the host's answer (201), refuses an allergen claim
(422) or an unknown key (409); GET /consult/answers lists what was learned; POST
/consult/forget drops it; the metrics count learned-answer HITs. Same consult token as the
other consult routes. The MCP tool ``waiter_consult_learn`` mirrors /consult/learn.
"""

import json
import os
import threading
import unittest
import urllib.error
import urllib.request

from examples.waiter_brain.consult import brunchit_consult
from examples.waiter_brain.mcp import ConsultBackend, McpToolError
from examples.waiter_brain.server import serve

from helpers import Clock
from test_waiter_consult import CountingLLM

SEED_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "docs", "brunchit-waiter-menu.json",
)
CONSULT_TOKEN = "test-consult-token"
WIFI_ANSWER = "Yes: the network is Brunchit-Guest, no password."


class ConsultLearnHttpTest(unittest.TestCase):
    def setUp(self):
        self.llm = CountingLLM(default="resolver answer")
        self.session = brunchit_consult(SEED_PATH, resolver=self.llm, clock=Clock())
        self.server = serve(None, port=0, consult=self.session, consult_token=CONSULT_TOKEN)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def call(self, method, path, body=None, token=CONSULT_TOKEN):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def test_host_answer_is_learned_and_reused_with_zero_llm(self):
        code, miss = self.call("POST", "/consult", {"message": "Do you have wifi?", "resolve": False})
        self.assertEqual(code, 200)
        self.assertEqual((miss["outcome"], miss["answer"], miss["learn_key"]), ("MISS", None, "*|wifi|en"))
        self.assertEqual(self.llm.calls, 0)

        code, learned = self.call("POST", "/consult/learn", {"learn_key": miss["learn_key"], "answer": WIFI_ANSWER})
        self.assertEqual(code, 201)
        self.assertTrue(learned["learned"])

        code, hit = self.call("POST", "/consult", {"message": "Is there wifi?"})
        self.assertEqual((hit["outcome"], hit["reason"], hit["llm_calls"], hit["answer"]),
                         ("HIT", "learned-answer", 0, WIFI_ANSWER))

        _, metrics = self.call("GET", "/consult/metrics")
        self.assertEqual((metrics["answer_hits"], metrics["answers_learned"], metrics["total_llm_calls"]), (1, 1, 1))

        _, listing = self.call("GET", "/consult/answers")
        self.assertEqual([a["key"] for a in listing["answers"]], ["*|wifi|en"])
        self.assertFalse(listing["answers"][0]["stale"])

        code, forgot = self.call("POST", "/consult/forget", {"learn_key": "*|wifi|en"})
        self.assertEqual((code, forgot["forgotten"]), (200, True))
        _, again = self.call("POST", "/consult", {"message": "Is there wifi?", "resolve": False})
        self.assertEqual(again["outcome"], "MISS")

    def test_an_allergen_claim_is_refused_with_422(self):
        _, miss = self.call("POST", "/consult", {"message": "Is the croque madame spicy?", "resolve": False})
        code, body = self.call("POST", "/consult/learn",
                               {"learn_key": miss["learn_key"], "answer": "Mild, and it is gluten-free."})
        self.assertEqual((code, body["refused"]), (422, "allergen-claim"))

    def test_an_unknown_key_is_409_and_a_missing_key_is_400(self):
        self.assertEqual(self.call("POST", "/consult/learn", {"learn_key": "*|wifi|en", "answer": WIFI_ANSWER})[0], 409)
        self.assertEqual(self.call("POST", "/consult/learn", {"answer": WIFI_ANSWER})[0], 400)

    def test_bad_language_or_resolve_values_are_400(self):
        self.assertEqual(self.call("POST", "/consult", {"message": "hi", "language": 5})[0], 400)
        self.assertEqual(self.call("POST", "/consult", {"message": "hi", "resolve": "no"})[0], 400)

    def test_the_new_routes_need_the_consult_token(self):
        for method, path, body in (("POST", "/consult/learn", {"learn_key": "x", "answer": "y"}),
                                   ("POST", "/consult/forget", {"learn_key": "x"}),
                                   ("GET", "/consult/answers", None)):
            self.assertEqual(self.call(method, path, body, token=None)[0], 401, path)
            self.assertEqual(self.call(method, path, body, token="wrong")[0], 401, path)


class ConsultLearnMcpTest(unittest.TestCase):
    def setUp(self):
        self.backend = ConsultBackend(brunchit_consult(SEED_PATH, clock=Clock()))

    def test_the_learn_tool_mirrors_the_http_route(self):
        miss = self.backend.call("waiter_consult", {"message": "Do you have wifi?", "resolve": False})
        self.assertEqual(self.backend.call("waiter_consult_learn",
                                           {"learn_key": miss["learn_key"], "answer": WIFI_ANSWER})["learned"], True)
        hit = self.backend.call("waiter_consult", {"message": "Is there wifi?"})
        self.assertEqual((hit["outcome"], hit["reason"]), ("HIT", "learned-answer"))
        with self.assertRaises(McpToolError):
            self.backend.call("waiter_consult_learn", {"learn_key": miss["learn_key"], "answer": WIFI_ANSWER})


class ConsultOutcomeHttpTest(ConsultLearnHttpTest):
    """POST /consult/outcome: the host reports whether a learned answer was right."""

    def learned(self):
        _, miss = self.call("POST", "/consult", {"message": "Do you have wifi?", "resolve": False})
        self.call("POST", "/consult/learn", {"learn_key": miss["learn_key"], "answer": WIFI_ANSWER})
        return miss["learn_key"]

    def outcome(self, **body):
        return self.call("POST", "/consult/outcome", body)

    def test_an_outcome_is_recorded_and_returns_the_counters(self):
        key = self.learned()
        self.call("POST", "/consult", {"message": "Is there wifi?"})
        code, body = self.outcome(learn_key=key, event_id="g1", verdict="confirmed", source="guest")
        self.assertEqual(code, 200)
        self.assertEqual((body["served"], body["confirmed"], body["wrong"], body["state"]), (1, 1, 0, "live"))
        _, metrics = self.call("GET", "/consult/metrics")
        self.assertEqual((metrics["outcomes_confirmed"], metrics["wrong_rate"]), (1, 0.0))

    def test_a_staff_correction_withdraws_the_answer(self):
        key = self.learned()
        code, body = self.outcome(learn_key=key, event_id="s1", verdict="wrong", source="staff")
        self.assertEqual((code, body["state"], body["withdrawn_reason"]), (200, "withdrawn", "staff-correction"))
        _, again = self.call("POST", "/consult", {"message": "Is there wifi?", "resolve": False})
        self.assertEqual((again["outcome"], again["learn_key"]), ("MISS", key))
        _, listing = self.call("GET", "/consult/answers")
        self.assertEqual(listing["answers"][0]["state"], "withdrawn")

    def test_outcome_errors_map_to_400_404_409(self):
        key = self.learned()
        self.assertEqual(self.outcome(learn_key=key, event_id="g1", verdict="maybe", source="guest")[0], 400)
        self.assertEqual(self.outcome(event_id="g1", verdict="wrong", source="guest")[0], 400)
        self.assertEqual(self.outcome(learn_key="*|menu|en", event_id="g1", verdict="wrong", source="guest")[0], 404)
        self.assertEqual(self.outcome(learn_key=key, event_id="g1", verdict="confirmed", source="guest")[0], 200)
        self.assertEqual(self.outcome(learn_key=key, event_id="g1", verdict="wrong", source="guest")[0], 409)

    def test_the_outcome_route_needs_the_consult_token(self):
        body = {"learn_key": "*|wifi|en", "event_id": "g1", "verdict": "wrong", "source": "guest"}
        self.assertEqual(self.call("POST", "/consult/outcome", body, token=None)[0], 401)
        self.assertEqual(self.call("POST", "/consult/outcome", body, token="wrong")[0], 401)


class ConsultOutcomeMcpTest(unittest.TestCase):
    def setUp(self):
        self.backend = ConsultBackend(brunchit_consult(SEED_PATH, clock=Clock()))

    def test_the_outcome_tool_mirrors_the_http_route(self):
        miss = self.backend.call("waiter_consult", {"message": "Do you have wifi?", "resolve": False})
        self.backend.call("waiter_consult_learn", {"learn_key": miss["learn_key"], "answer": WIFI_ANSWER})
        args = {"learn_key": miss["learn_key"], "event_id": "g1", "verdict": "wrong", "source": "guest"}
        body = self.backend.call("waiter_consult_outcome", args)
        self.assertEqual((body["state"], body["withdrawn_reason"]), ("withdrawn", "net-wrong"))
        with self.assertRaises(McpToolError) as gone:
            self.backend.call("waiter_consult_outcome", dict(args, event_id="g2"))
        self.assertEqual(gone.exception.code, "not_found")
        with self.assertRaises(McpToolError) as bad:
            self.backend.call("waiter_consult_outcome", dict(args, verdict="maybe"))
        self.assertEqual(bad.exception.code, "bad_request")


if __name__ == "__main__":
    unittest.main()
