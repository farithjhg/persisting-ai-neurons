"""MCP server and HTTP query tests for both Virtual Waiter and E-commerce/Support use cases."""

import io
import json
import subprocess
import sys
import tempfile
import shutil
import unittest

from neurons import open_brain
from neurons.mcp import HttpBackend, LocalBackend, McpServer
from server.support import ADMIN, NAME, TOKEN, Running


class McpAndHttpQueryTest(unittest.TestCase):
    def setUp(self):
        self.srv = Running(seeded=False)
        host, port = self.srv.server.server_address[:2]
        self.url = f"http://{host}:{port}"

    def tearDown(self):
        self.srv.close()

    def rpc(self, mcp, method, params=None, msg_id=1):
        resp = mcp.handle_message({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}})
        self.assertNotIn("error", resp, resp)
        return resp["result"]

    def tool(self, mcp, name, arguments=None, expect_error=False):
        res = self.rpc(mcp, "tools/call", {"name": name, "arguments": arguments or {}})
        self.assertEqual(res["isError"], expect_error, res)
        return res["structuredContent"]

    def test_admin_tools_are_gated_by_enable_admin(self):
        readonly = McpServer(LocalBackend(self.srv.graph, name=NAME), enable_admin=False)
        tools = {t["name"] for t in self.rpc(readonly, "tools/list")["tools"]}
        self.assertIn("brain_query", tools)
        self.assertIn("brain_suggest", tools)
        self.assertNotIn("brain_declare_fact", tools)
        err = readonly.handle_message({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "brain_declare_fact", "arguments": {"id": "x:1", "type": "x"}},
        })
        self.assertIn("error", err)

    def test_co_committed_and_recorded_signals_declare_through_both_backends(self):
        from neurons.graph import FACT
        self.srv.graph.add_node("store:main", "store", FACT)
        then = {"on": "co_committed", "relation": "then", "delta": 0.2, "dst_where": {"kind": ["extra"]}}
        asked = {"on": "recorded", "relation": "asked_about", "delta": 0.1, "src": "store:main", "record": "inquiry",
                 "where": {"channel": ["phone"]}}
        local = McpServer(LocalBackend(self.srv.graph, name=NAME), enable_admin=True)
        http = McpServer(HttpBackend(self.url, NAME, token=TOKEN, admin_token=ADMIN), enable_admin=True)
        schema = next(t for t in self.rpc(local, "tools/list")["tools"] if t["name"] == "brain_declare_signal")
        self.assertIn("recorded", schema["inputSchema"]["properties"]["on"]["enum"])
        for mcp, suffix in ((local, "local"), (http, "http")):
            with self.subTest(backend=suffix):
                self.assertEqual(self.tool(mcp, "brain_declare_signal", dict(then, id=f"then_{suffix}")),
                                 dict(then, id=f"signal:then_{suffix}", src=None))
                self.assertEqual(self.tool(mcp, "brain_declare_signal", dict(asked, id=f"asked_{suffix}")),
                                 dict(asked, id=f"signal:asked_{suffix}"))
                self.tool(mcp, "brain_declare_signal", dict(asked, id="bad", src=None), expect_error=True)

    def test_virtual_waiter_end_to_end_over_http_mcp(self):
        http_mcp = McpServer(
            HttpBackend(self.url, NAME, token=TOKEN, admin_token=ADMIN),
            enable_admin=True,
        )
        init = self.rpc(http_mcp, "initialize")
        self.assertIn("neurons-mcp", init["serverInfo"]["name"])

        # Seed waiter facts, pairings, allergen constraint, and signals via MCP tools over HTTP.
        for nid, kind, props in (
            ("restaurant:main", "restaurant", {"name": "La Neurona"}),
            ("allergen:dairy", "allergen", {"name": "Dairy"}),
            ("ingredient:milk", "ingredient", {"name": "Milk"}),
            ("drink:flat-white", "drink", {"name": "Flat White", "category": "drink", "price": 4.2}),
            ("drink:espresso", "drink", {"name": "Espresso", "category": "drink", "price": 3.0}),
            ("drink:oat-latte", "drink", {"name": "Oat Latte", "category": "drink", "price": 4.5}),
            ("cake:carrot", "cake", {"name": "Carrot Cake", "category": "dessert", "price": 6.0}),
        ):
            self.tool(http_mcp, "brain_declare_fact", {"id": nid, "type": kind, "props": props})

        self.tool(http_mcp, "brain_declare_synapse", {"src": "drink:flat-white", "rel": "contains", "dst": "ingredient:milk"})
        self.tool(http_mcp, "brain_declare_synapse", {"src": "ingredient:milk", "rel": "has_allergen", "dst": "allergen:dairy"})
        for dst, w in (("drink:flat-white", 1.0), ("drink:espresso", 0.7), ("drink:oat-latte", 0.6)):
            self.tool(http_mcp, "brain_declare_synapse", {"src": "cake:carrot", "rel": "pairs_with", "dst": dst, "weight": w})

        c = self.tool(http_mcp, "brain_declare_constraint", {
            "id": "constraint:allergens",
            "shape": "path",
            "expect": "absent",
            "paths": [["contains", "has_allergen"]],
            "record": "declares_allergy",
            "owner": "usecase:waiter",
            "engine": "constraint/v1",
        })
        self.assertTrue(c["enforced"])
        self.tool(http_mcp, "brain_declare_signal", {"id": "signal:pairs", "on": "accepted", "relation": "pairs_with", "delta": 0.5})
        self.tool(http_mcp, "brain_declare_signal", {"id": "signal:rejected", "on": "rejected", "relation": "pairs_with", "delta": -0.3})

        # Deterministic query: count drinks under €4.40
        q_count = self.tool(http_mcp, "brain_query", {
            "start": {"type": "drink", "where": {"price": {"<=": 4.4}}},
            "select": "count",
        })
        self.assertEqual(q_count["count"], 2)

        # Open a waiter visit, declare dairy allergy, and suggest a drink using a server-side query.
        ep = self.tool(http_mcp, "brain_open_episode", {"kind": "visit", "context": {"table": "4"}})["id"]
        self.tool(http_mcp, "brain_record", {"episode": ep, "kind": "declares_allergy", "mentions": ["allergen:dairy"]})

        drink_query = {
            "start": {"ids": ["cake:carrot"]},
            "traverse": [{"rel": "pairs_with", "direction": "out", "type": "drink"}],
        }
        sug1 = self.tool(http_mcp, "brain_suggest", {"episode": ep, "need": "drink", "for": "cake:carrot", "query": drink_query})
        self.assertEqual(sug1["winner"]["item"], "drink:espresso")
        self.assertEqual([v["item"] for v in sug1["vetoed"]], ["drink:flat-white"])

        # Guest declines espresso, accepts oat-latte, and pays.
        self.tool(http_mcp, "brain_settle", {"episode": ep, "suggestion": sug1["suggestion"], "outcome": "rejected"})
        sug2 = self.tool(http_mcp, "brain_suggest", {"episode": ep, "need": "drink", "for": "cake:carrot", "query": drink_query})
        self.assertEqual(sug2["winner"]["item"], "drink:oat-latte")
        self.tool(http_mcp, "brain_commit", {"episode": ep, "item": "drink:oat-latte", "qty": 1})
        closed = self.tool(http_mcp, "brain_close_episode", {"episode": ep, "outcome": "paid"})
        self.assertEqual(len(closed["learned"]), 2)

        # Next visit reuses the learned pairing.
        ep2 = self.tool(http_mcp, "brain_open_episode", {"kind": "visit", "context": {"table": "5"}})["id"]
        sug3 = self.tool(http_mcp, "brain_suggest", {"episode": ep2, "need": "drink", "for": "cake:carrot", "query": drink_query})
        self.assertEqual(sug3["winner"]["item"], "drink:oat-latte")
        self.assertEqual(sug3["winner"]["score"], 1.1)

    def test_ecommerce_support_end_to_end_over_local_mcp_and_stdio(self):
        tmpdir = tempfile.mkdtemp(prefix="neurons-mcp-support-")
        try:
            g = open_brain(tmpdir, durable=False)
            try:
                local_mcp = McpServer(LocalBackend(g, name="support"), enable_admin=True)
                for nid, kind, props in (
                    ("brand:brunchit", "brand", {"name": "BrunchIt"}),
                    ("branch:chueca", "branch", {"name": "BrunchIt Chueca", "city": "Madrid"}),
                    ("branch:molina", "branch", {"name": "BrunchIt Maria de Molina", "city": "Madrid"}),
                    ("issue:slow-sync", "issue", {"name": "Application sync is slow", "aliases": ["sync lag"]}),
                    ("solution:restart-app", "solution", {"name": "Restart the application"}),
                    ("solution:rebuild-cache", "solution", {"name": "Rebuild cache from the service"}),
                    ("environment:offline", "environment", {"name": "No network connection"}),
                ):
                    self.tool(local_mcp, "brain_declare_fact", {"id": nid, "type": kind, "props": props})
                self.tool(local_mcp, "brain_declare_synapse", {"src": "branch:chueca", "rel": "belongs_to", "dst": "brand:brunchit"})
                self.tool(local_mcp, "brain_declare_synapse", {"src": "branch:molina", "rel": "belongs_to", "dst": "brand:brunchit"})
                self.tool(local_mcp, "brain_declare_synapse", {"src": "issue:slow-sync", "rel": "helps_with", "dst": "solution:rebuild-cache", "weight": 0.6})
                self.tool(local_mcp, "brain_declare_synapse", {"src": "issue:slow-sync", "rel": "helps_with", "dst": "solution:restart-app", "weight": 0.5})
                self.tool(local_mcp, "brain_declare_synapse", {"src": "solution:rebuild-cache", "rel": "incompatible_with", "dst": "environment:offline", "weight": 1.0})
                self.tool(local_mcp, "brain_declare_constraint", {
                    "id": "constraint:offline",
                    "shape": "path",
                    "expect": "absent",
                    "paths": [["incompatible_with"]],
                    "record": "environment",
                    "owner": "usecase:support",
                    "engine": "constraint/v1",
                })
                self.tool(local_mcp, "brain_declare_signal", {"id": "signal:accepted", "on": "accepted", "relation": "helps_with", "delta": 0.2})

                # Test stdio JSON-RPC loop
                inp = io.StringIO(json.dumps({
                    "jsonrpc": "2.0",
                    "id": 99,
                    "method": "tools/call",
                    "params": {
                        "name": "brain_query",
                        "arguments": {
                            "start": {"ids": ["brand:brunchit"]},
                            "traverse": [{"rel": "belongs_to", "direction": "in", "type": "branch"}],
                            "select": "count",
                        },
                    },
                }) + "\n")
                out = io.StringIO()
                local_mcp.serve_stdio(instream=inp, outstream=out)
                stdio_resp = json.loads(out.getvalue().strip())
                self.assertEqual(stdio_resp["result"]["structuredContent"]["count"], 2)
            finally:
                g.log.close()

            # Subprocess CLI help check
            proc = subprocess.run([sys.executable, "-m", "neurons.mcp", "--help"], capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
