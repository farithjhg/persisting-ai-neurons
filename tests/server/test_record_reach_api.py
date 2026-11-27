"""Over HTTP and MCP: a wrong-type mention in a constrained record is ``bad_request``, and a refused open uses up no id.

The café of ``server.support`` reads ``declares_allergy`` records along ``contains -> has_allergen``, so its paths end
at ``allergen`` neurons. A record naming a drink there would veto nothing.
"""

import unittest

from neurons.mcp import LocalBackend, McpServer
from server.support import NAME, Running

E = f"/v1/brains/{NAME}/episodes"


class RecordReachOverHttpTest(unittest.TestCase):
    def setUp(self):
        self.srv = Running()

    def tearDown(self):
        self.srv.close()

    def open(self, body=None):
        status, ep, _ = self.srv.call("POST", E, body or {"kind": "visit"})
        self.assertEqual(status, 201, ep)
        return ep["id"]

    def test_a_wrong_type_mention_is_400_and_writes_nothing(self):
        ep = self.open()
        seq = self.srv.graph.seq
        status, body, _ = self.srv.call("POST", f"{E}/{ep}/record",
                                        {"kind": "declares_allergy", "mentions": ["drink:espresso"]})
        self.assertEqual((status, body.get("code")), (400, "bad_request"), body)
        self.assertIn("'drink'", body["error"])
        self.assertEqual(self.srv.graph.seq, seq)
        status, body, _ = self.srv.call("POST", f"{E}/{ep}/record",
                                        {"kind": "declares_allergy", "mentions": ["allergen:dairy"]})
        self.assertEqual(status, 200, body)
        status, body, _ = self.srv.call("POST", f"{E}/{ep}/commit", {"item": "drink:flat_white"})
        self.assertEqual((status, body["code"]), (409, "vetoed"), body)

    def test_a_refused_open_is_400_and_uses_up_no_id(self):
        seq = self.srv.graph.seq
        status, body, _ = self.srv.call("POST", E, {"kind": "probe", "context": {"task": "nope"}})
        self.assertEqual((status, body["code"]), (400, "bad_request"), body)
        self.assertEqual(self.srv.graph.seq, seq)
        self.assertEqual(self.open({"kind": "probe"}), "probe:0001")


class RecordReachOverMcpTest(unittest.TestCase):
    def setUp(self):
        self.srv = Running()
        self.mcp = McpServer(LocalBackend(self.srv.graph, name=NAME), enable_admin=False)

    def tearDown(self):
        self.srv.close()

    def tool(self, name, arguments, expect_error=False):
        resp = self.mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": name, "arguments": arguments}})
        res = resp["result"]
        self.assertEqual(res["isError"], expect_error, res)
        return res["structuredContent"]

    def test_brain_record_with_a_wrong_type_mention_is_bad_request(self):
        ep = self.tool("brain_open_episode", {"kind": "visit"})["id"]
        seq = self.srv.graph.seq
        out = self.tool("brain_record", {"episode": ep, "kind": "declares_allergy", "mentions": ["cake:carrot"]},
                        expect_error=True)
        self.assertEqual(out["code"], "bad_request")
        self.assertIn("'cake:carrot'", out["error"])
        self.assertEqual(self.srv.graph.seq, seq)

    def test_brain_open_episode_refused_uses_up_no_id(self):
        out = self.tool("brain_open_episode", {"kind": "visit", "context": {"task": "nope"}}, expect_error=True)
        self.assertEqual(out["code"], "bad_request")
        self.assertEqual(self.tool("brain_open_episode", {"kind": "visit"})["id"], "visit:0001")


if __name__ == "__main__":
    unittest.main()
