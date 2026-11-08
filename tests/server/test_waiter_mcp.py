"""FEAT-002 (MCP): the waiter consult capability over JSON-RPC 2.0 (stdio).

examples/waiter_brain/mcp.py mirrors neurons/mcp.py::McpServer (initialize / ping / tools/list /
tools/call) over an injected ConsultSession. It exposes two tools:

- ``waiter_consult`` {visit_id?, message} -> the Consult JSON (HIT 0 LLM for a
  service-flow / allergen turn, MISS 1 LLM for a novel question).
- ``waiter_consult_metrics`` (no args) -> the aggregate + per-visit metrics.

The resolver is injected by the host (the counting fake here); the core stays
model-free. The returned shapes are identical to the HTTP routes'.
"""

import json
import os
import unittest

from examples.waiter_brain.consult import brunchit_consult
from examples.waiter_brain.mcp import ConsultBackend, WaiterMcpServer

from helpers import Clock
from test_waiter_consult import SCRIPT, SPICE_Q, CountingLLM

SEED_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "docs", "brunchit-waiter-menu.json",
)


CONSULT_TOKEN = "test-consult-token"


class WaiterMcpTest(unittest.TestCase):
    def setUp(self):
        self.llm = CountingLLM(SCRIPT)
        self.session = brunchit_consult(SEED_PATH, resolver=self.llm, clock=Clock())
        # The stdio MCP surface carries no header, so the consult tools are gated behind
        # the scoped consult credential supplied at construction (opt-in, like admin tools).
        self.mcp = WaiterMcpServer(ConsultBackend(self.session), consult_token=CONSULT_TOKEN)

    def rpc(self, method, params=None, msg_id=1):
        resp = self.mcp.handle_message(
            {"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}})
        self.assertNotIn("error", resp, resp)
        return resp["result"]

    def tool(self, name, arguments=None, expect_error=False):
        res = self.rpc("tools/call", {"name": name, "arguments": arguments or {}})
        self.assertEqual(res["isError"], expect_error, res)
        return res["structuredContent"]

    def test_initialize_reports_the_waiter_server(self):
        init = self.rpc("initialize")
        self.assertIn("waiter", init["serverInfo"]["name"])

    def test_tools_list_exposes_consult_and_metrics_with_schemas(self):
        tools = {t["name"]: t for t in self.rpc("tools/list")["tools"]}
        self.assertIn("waiter_consult", tools)
        self.assertIn("waiter_consult_metrics", tools)
        self.assertIn("message", tools["waiter_consult"]["inputSchema"]["properties"])
        self.assertIn("visit_id", tools["waiter_consult"]["inputSchema"]["properties"])

    def test_consult_service_flow_turn_is_a_hit_with_zero_llm(self):
        out = self.tool("waiter_consult", {"message": "Hello"})
        self.assertEqual(out["outcome"], "HIT")
        self.assertEqual(out["llm_calls"], 0)
        self.assertTrue(out["visit_id"])

    def test_consult_allergen_turn_is_a_hit_with_zero_llm(self):
        vid = self.tool("waiter_consult", {"message": "I'm allergic to gluten"})["visit_id"]
        out = self.tool("waiter_consult",
                        {"visit_id": vid, "message": "Is the croque madame safe for me?"})
        self.assertEqual(out["outcome"], "HIT")
        self.assertEqual(out["reason"], "allergen-guard")
        self.assertEqual(out["llm_calls"], 0)
        self.assertIn("item:croque-madame", out["vetoed"])

    def test_consult_novel_question_is_a_miss_with_one_llm(self):
        vid = self.tool("waiter_consult", {"message": "No allergies"})["visit_id"]
        out = self.tool("waiter_consult", {"visit_id": vid, "message": SPICE_Q})
        self.assertEqual(out["outcome"], "MISS")
        self.assertEqual(out["llm_calls"], 1)
        self.assertEqual(out["answer"], SCRIPT[SPICE_Q])
        self.assertEqual([it["id"] for it in out["context_slice"]["items"]], ["item:tofu-scramble"])

    def test_metrics_shape_and_zero_allergen_llm(self):
        vid = self.tool("waiter_consult", {"message": "I'm allergic to gluten"})["visit_id"]
        self.tool("waiter_consult", {"visit_id": vid, "message": "Is the croque madame safe for me?"})
        m = self.tool("waiter_consult_metrics")
        for key in ("total_llm_calls", "hit_rate", "avg_llm_calls_per_visit",
                    "visits_seen", "allergen_llm_calls", "per_visit"):
            self.assertIn(key, m)
        self.assertEqual(m["allergen_llm_calls"], 0)
        self.assertIn(vid, m["per_visit"])


class WaiterMcpWithoutCredentialTest(unittest.TestCase):
    """Without the scoped consult credential the consult tools are neither listed nor callable."""

    def setUp(self):
        self.session = brunchit_consult(SEED_PATH, resolver=CountingLLM(SCRIPT), clock=Clock())
        self.mcp = WaiterMcpServer(ConsultBackend(self.session))  # no consult_token

    def test_tools_list_is_empty_without_the_credential(self):
        resp = self.mcp.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        self.assertEqual(resp["result"]["tools"], [])

    def test_consult_tool_is_refused_without_the_credential(self):
        resp = self.mcp.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "waiter_consult", "arguments": {"message": "Hello"}}})
        self.assertIn("error", resp)


if __name__ == "__main__":
    unittest.main()


class WaiterMcpRemoteTest(unittest.TestCase):
    """``--url``: the same three tools against a running consult server over HTTP, with the same JSON and codes."""

    def setUp(self):
        import threading

        from test_waiter_consult import CountingLLM as Llm

        from examples.waiter_brain.mcp import HttpConsultBackend
        from examples.waiter_brain.server import serve

        self.llm = Llm(default="resolver answer")
        session = brunchit_consult(SEED_PATH, resolver=self.llm, clock=Clock())
        self.server = serve(None, port=0, consult=session, consult_token=CONSULT_TOKEN)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.mcp = WaiterMcpServer(HttpConsultBackend(url, CONSULT_TOKEN), consult_token=CONSULT_TOKEN)
        self.wrong = WaiterMcpServer(HttpConsultBackend(url, "not-the-token"), consult_token="not-the-token")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def tool(self, name, arguments=None, mcp=None):
        resp = (mcp or self.mcp).handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}})
        self.assertNotIn("error", resp, resp)
        return resp["result"]

    def test_consult_learn_and_reuse_over_http(self):
        allergen = self.tool("waiter_consult", {"message": "Does the brownie contain nuts?", "resolve": False})
        self.assertFalse(allergen["isError"], allergen)
        self.assertEqual((allergen["structuredContent"]["outcome"], allergen["structuredContent"]["llm_calls"]), ("HIT", 0))
        miss = self.tool("waiter_consult", {"message": "Do you have wifi?", "resolve": False})["structuredContent"]
        self.assertEqual((miss["outcome"], miss["learn_key"]), ("MISS", "*|wifi|en"))
        learned = self.tool("waiter_consult_learn", {"learn_key": miss["learn_key"], "answer": "Yes, Brunchit-Guest."})
        self.assertFalse(learned["isError"], learned)
        hit = self.tool("waiter_consult", {"message": "Is there wifi?", "resolve": False})["structuredContent"]
        self.assertEqual((hit["outcome"], hit["reason"], hit["answer"]), ("HIT", "learned-answer", "Yes, Brunchit-Guest."))
        metrics = self.tool("waiter_consult_metrics")["structuredContent"]
        self.assertEqual((metrics["allergen_llm_calls"], metrics["answers_learned"]), (0, 1))
        self.assertEqual(self.llm.calls, 0)

    def test_server_errors_keep_the_backend_codes(self):
        again = self.tool("waiter_consult_learn", {"learn_key": "*|wifi|en", "answer": "x"})
        self.assertEqual((again["isError"], again["structuredContent"]["code"]), (True, "conflict"))
        unknown = self.tool("waiter_consult", {"message": "hi", "visit_id": "visit:9999"})
        self.assertEqual(unknown["structuredContent"]["code"], "not_found")
        blank = self.tool("waiter_consult", {"message": " "})
        self.assertEqual(blank["structuredContent"]["code"], "bad_request")
        denied = self.tool("waiter_consult_metrics", mcp=self.wrong)
        self.assertEqual((denied["isError"], denied["structuredContent"]["code"]), (True, "unauthorized"))
        self.assertNotIn("not-the-token", json.dumps(denied))

    def test_outcome_tool_over_http_keeps_the_backend_codes(self):
        miss = self.tool("waiter_consult", {"message": "Do you have wifi?", "resolve": False})["structuredContent"]
        self.tool("waiter_consult_learn", {"learn_key": miss["learn_key"], "answer": "Yes, Brunchit-Guest."})
        args = {"learn_key": miss["learn_key"], "event_id": "g1", "verdict": "confirmed", "source": "guest"}
        ok = self.tool("waiter_consult_outcome", args)
        self.assertFalse(ok["isError"], ok)
        self.assertEqual(ok["structuredContent"]["confirmed"], 1)
        clash = self.tool("waiter_consult_outcome", dict(args, verdict="wrong"))
        self.assertEqual((clash["isError"], clash["structuredContent"]["code"]), (True, "conflict"))
        unknown = self.tool("waiter_consult_outcome", dict(args, learn_key="*|menu|en"))
        self.assertEqual(unknown["structuredContent"]["code"], "not_found")
        listed = {t["name"] for t in self.mcp.handle_message(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]}
        self.assertIn("waiter_consult_outcome", listed)

    def test_url_must_be_an_origin(self):
        from examples.waiter_brain.mcp import HttpConsultBackend
        for bad in ("ftp://x", "https://x/consult", "https://u:p@x", "x"):
            with self.assertRaises(ValueError):
                HttpConsultBackend(bad, CONSULT_TOKEN)
