"""FEAT-002 (HTTP): expose the model-free consult capability over the waiter's own server.

POST /consult {visit_id?, message} runs one consult turn and returns the Consult JSON;
GET /consult/metrics returns the per-visit + aggregate metrics the UI charts as a
falling-LLM trend. Both ride the existing STAFF token scheme (consult is a host-system
integration call, matching the staff channel's role): no Authorization -> 403, wrong
token -> 401, right token -> 200.

The resolver is injected only at this HTTP edge: the counting fake ``CountingLLM`` (0
LLM on a HIT, +1 on a MISS) stands in for the host's model, exactly as the consult unit
tests do. The core (consult.py / waiter.py) is never touched.
"""

import json
import os
import threading
import unittest
import urllib.error
import urllib.request

from examples.waiter_brain.consult import brunchit_consult
from examples.waiter_brain.server import serve

from helpers import Clock
from test_waiter_consult import COFFEE_Q, SCRIPT, SPICE_Q, CountingLLM

SEED_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "docs", "brunchit-waiter-menu.json",
)
# The consult edge owns its OWN scoped token, separate from staff (kitchen) and admin.
CONSULT_TOKEN = "test-consult-token"
STAFF_TOKEN = "test-staff-token"
ADMIN_TOKEN = "test-admin-token"
FOOD_READY = "¿está lista mi comida?"


class ConsultHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.llm = CountingLLM(SCRIPT)
        cls.session = brunchit_consult(SEED_PATH, resolver=cls.llm, clock=Clock())
        cls.server = serve(None, port=0, staff_token=STAFF_TOKEN, admin_token=ADMIN_TOKEN,
                           consult=cls.session, consult_token=CONSULT_TOKEN)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None, token=CONSULT_TOKEN, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    # --------------------------------------------------------------- auth

    def test_consult_rejects_missing_or_wrong_consult_token(self):
        # No/absent Authorization or a wrong token -> 401 on a server with a consult token set.
        self.assertEqual(self.call("POST", "/consult", {"message": "Hello"}, token=None)[0], 401)
        self.assertEqual(self.call("POST", "/consult", {"message": "Hello"}, token="wrong")[0], 401)

    def test_metrics_rejects_missing_or_wrong_consult_token(self):
        self.assertEqual(self.call("GET", "/consult/metrics", token=None)[0], 401)
        self.assertEqual(self.call("GET", "/consult/metrics", token="wrong")[0], 401)

    def test_consult_refuses_the_staff_and_admin_tokens_and_accepts_only_its_own(self):
        # Every token is refused on routes it does not own: the consult edge is not opened
        # by the staff (kitchen) or admin credential, only by the scoped consult token.
        for borrowed in (STAFF_TOKEN, ADMIN_TOKEN):
            self.assertEqual(self.call("POST", "/consult", {"message": "Hello"}, token=borrowed)[0], 401,
                             f"{borrowed!r} must not open the consult edge")
            self.assertEqual(self.call("GET", "/consult/metrics", token=borrowed)[0], 401,
                             f"{borrowed!r} must not open the consult metrics")
        # The scoped consult token is accepted.
        self.assertEqual(self.call("POST", "/consult", {"message": "Hello"}, token=CONSULT_TOKEN)[0], 200)
        self.assertEqual(self.call("GET", "/consult/metrics", token=CONSULT_TOKEN)[0], 200)

    def test_consult_is_403_when_the_consult_edge_is_disabled(self):
        # A server started without a consult token: the consult edge is off -> 403.
        session = brunchit_consult(SEED_PATH, resolver=CountingLLM(SCRIPT), clock=Clock())
        server = serve(None, port=0, staff_token=STAFF_TOKEN, consult=session, consult_token=None)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            req = urllib.request.Request(base + "/consult", data=json.dumps({"message": "Hi"}).encode(),
                                         method="POST", headers={"Content-Type": "application/json"})
            try:
                urllib.request.urlopen(req)
                code = 200
            except urllib.error.HTTPError as err:
                code = err.code
            self.assertEqual(code, 403)
        finally:
            server.shutdown()
            server.server_close()

    # --------------------------------------------------------------- turns

    def test_service_flow_turn_is_a_hit_with_zero_llm(self):
        code, r = self.call("POST", "/consult", {"message": "Hello"})
        self.assertEqual(code, 200)
        self.assertEqual(r["outcome"], "HIT")
        self.assertEqual(r["llm_calls"], 0)
        self.assertTrue(r["visit_id"])

    def test_missing_visit_id_opens_a_visit_and_returns_its_id(self):
        code, r = self.call("POST", "/consult", {"message": "Hello"})
        self.assertEqual(code, 200)
        vid = r["visit_id"]
        # A follow-up with that visit id stays on the same visit.
        code, r2 = self.call("POST", "/consult", {"visit_id": vid, "message": "No allergies"})
        self.assertEqual((code, r2["visit_id"]), (200, vid))

    def test_allergen_turn_is_a_hit_with_veto_and_safe_alternatives(self):
        vid = self.call("POST", "/consult", {"message": "I'm allergic to gluten"})[1]["visit_id"]
        code, r = self.call("POST", "/consult",
                            {"visit_id": vid, "message": "Is the croque madame safe for me?"})
        self.assertEqual(code, 200)
        self.assertEqual(r["outcome"], "HIT")
        self.assertEqual(r["reason"], "allergen-guard")
        self.assertEqual(r["llm_calls"], 0)
        self.assertIn("item:croque-madame", r["vetoed"])
        self.assertIn("allergen:gluten", r["vetoed"]["item:croque-madame"])
        self.assertTrue(r["safe_alternatives"])

    def test_novel_question_is_a_miss_with_one_llm_and_a_dish_scoped_slice(self):
        vid = self.call("POST", "/consult", {"message": "No allergies"})[1]["visit_id"]
        code, r = self.call("POST", "/consult", {"visit_id": vid, "message": SPICE_Q})
        self.assertEqual(code, 200)
        self.assertEqual(r["outcome"], "MISS")
        self.assertEqual(r["llm_calls"], 1)
        self.assertEqual(r["answer"], SCRIPT[SPICE_Q])
        self.assertEqual([it["id"] for it in r["context_slice"]["items"]], ["item:tofu-scramble"])

    def test_live_state_question_is_a_miss_that_needs_live_state_with_zero_llm(self):
        vid = self.call("POST", "/consult", {"message": "No allergies"})[1]["visit_id"]
        self.call("POST", "/consult", {"visit_id": vid, "message": "A cafe con leche please"})
        self.call("POST", "/consult", {"visit_id": vid, "message": "The croque madame please"})
        code, r = self.call("POST", "/consult", {"visit_id": vid, "message": FOOD_READY})
        self.assertEqual(code, 200)
        self.assertEqual(r["outcome"], "MISS")
        self.assertTrue(r["live_state_required"])
        self.assertEqual(r["llm_calls"], 0)

    # --------------------------------------------------------------- validation

    def test_blank_or_missing_message_is_400(self):
        self.assertEqual(self.call("POST", "/consult", {"message": "   "})[0], 400)
        self.assertEqual(self.call("POST", "/consult", {})[0], 400)

    def test_unknown_visit_id_is_404(self):
        self.assertEqual(self.call("POST", "/consult",
                                   {"visit_id": "visit:9999", "message": "Hello"})[0], 404)

    # --------------------------------------------------------------- metrics

    def test_metrics_shape_and_zero_allergen_llm(self):
        vid = self.call("POST", "/consult", {"message": "No allergies"})[1]["visit_id"]
        self.call("POST", "/consult", {"visit_id": vid, "message": COFFEE_Q})
        code, m = self.call("GET", "/consult/metrics")
        self.assertEqual(code, 200)
        for key in ("total_llm_calls", "hit_rate", "avg_llm_calls_per_visit",
                    "visits_seen", "allergen_llm_calls", "per_visit"):
            self.assertIn(key, m)
        self.assertEqual(m["allergen_llm_calls"], 0)
        self.assertIn(vid, m["per_visit"])
        self.assertIn("llm_calls", m["per_visit"][vid])


if __name__ == "__main__":
    unittest.main()
