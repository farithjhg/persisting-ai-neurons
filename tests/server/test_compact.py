"""Compaction while the brain is served: the admin route ``POST .../admin/compact`` and the MCP admin tool
``brain_compact`` (in process and through the HTTP backend) remove a deleted value from disk; nothing else opens them."""

import os
import unittest
from pathlib import Path

from neurons import FACT
from neurons.mcp import HttpBackend, LocalBackend, McpServer

from server.support import A, ADMIN, NAME, TOKEN, Running

SECRET = "Ana Secret"


def on_disk(directory):
    return "".join(Path(directory, name).read_text(encoding="utf-8")
                   for name in ("events.jsonl", "snapshot.json") if os.path.exists(os.path.join(directory, name)))


class CompactRouteTest(unittest.TestCase):
    def setUp(self):
        self.brain = Running()
        self.addCleanup(self.brain.close)
        self.brain.graph.add_node("guest:1", "guest", FACT, name=SECRET)
        self.brain.graph.delete_node("guest:1")

    def test_the_admin_token_compacts_and_the_value_leaves_the_disk(self):
        self.assertIn(SECRET, on_disk(self.brain.dir))
        status, body, _ = self.brain.call("POST", f"{A}/compact", token=ADMIN)
        self.assertEqual(status, 200, body)
        self.assertEqual(set(body), {"seq", "events_removed", "snapshot_bytes"})
        self.assertGreater(body["events_removed"], 0)
        self.assertNotIn(SECRET, on_disk(self.brain.dir))
        self.assertEqual(self.brain.call("GET", f"/v1/brains/{NAME}")[0], 200, "still serving")
        self.assertIsNotNone(self.brain.graph.node("drink:espresso"), "nothing live was lost")

    def test_only_the_admin_token_and_an_empty_request(self):
        self.assertEqual(self.brain.call("POST", f"{A}/compact", token=TOKEN)[0], 401)
        self.assertEqual(self.brain.call("POST", f"{A}/compact", token=None)[0], 401)
        self.assertEqual(self.brain.call("POST", f"{A}/compact", {"now": True}, token=ADMIN)[0], 400)
        self.assertEqual(self.brain.call("POST", f"{A}/compact?x=1", token=ADMIN)[0], 400)
        self.assertEqual(self.brain.call("GET", f"{A}/compact", token=ADMIN)[0], 404)
        self.assertIn(SECRET, on_disk(self.brain.dir), "a refused request compacts nothing")


class CompactToolTest(unittest.TestCase):
    def rpc(self, server, name, arguments=None):
        reply = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                       "params": {"name": name, "arguments": arguments or {}}})
        return reply["result"]

    def tools(self, server):
        return {t["name"] for t in server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
                ["result"]["tools"]}

    def setUp(self):
        self.brain = Running()
        self.addCleanup(self.brain.close)
        self.brain.graph.add_node("guest:1", "guest", FACT, name=SECRET)
        self.brain.graph.delete_node("guest:1")

    def test_listed_only_for_admin(self):
        local = LocalBackend(self.brain.graph, name=NAME)
        self.assertNotIn("brain_compact", self.tools(McpServer(local)))
        self.assertIn("brain_compact", self.tools(McpServer(local, enable_admin=True)))

    def test_in_process(self):
        result = self.rpc(McpServer(LocalBackend(self.brain.graph, name=NAME), enable_admin=True), "brain_compact")
        self.assertFalse(result["isError"], result)
        self.assertGreater(result["structuredContent"]["events_removed"], 0)
        self.assertNotIn(SECRET, on_disk(self.brain.dir))

    def test_arguments_are_refused(self):
        result = self.rpc(McpServer(LocalBackend(self.brain.graph, name=NAME), enable_admin=True), "brain_compact",
                          {"now": True})
        self.assertTrue(result["isError"])
        self.assertIn(SECRET, on_disk(self.brain.dir))

    def test_through_the_http_backend(self):
        host, port = self.brain.server.server_address[:2]
        backend = HttpBackend(f"http://{host}:{port}", NAME, token=TOKEN, admin_token=ADMIN)
        result = self.rpc(McpServer(backend, enable_admin=True), "brain_compact")
        self.assertFalse(result["isError"], result)
        self.assertNotIn(SECRET, on_disk(self.brain.dir))


if __name__ == "__main__":
    unittest.main()
