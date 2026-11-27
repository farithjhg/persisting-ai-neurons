"""Tools as sparse, well-labeled connections: profiles limit what a model is offered, every episode tool says when to
fire, a use case adds its own notes, and the journal's session lines let hygiene find tools never used."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from neurons import hygiene, open_brain
from neurons.mcp import ADMIN_TOOLS, AGENT_TOOLS, PROFILES, Journal, LocalBackend, McpServer, tool_names

from examples.repo_brain import mcp as repo_mcp

ROOT = Path(__file__).resolve().parents[2]


def listed(server):
    return {t["name"]: t for t in server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            ["result"]["tools"]}


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="mcp-profiles-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.graph = open_brain(os.path.join(self.dir, "brain"), durable=False)
        self.addCleanup(self.graph.log.close)
        self.backend = LocalBackend(self.graph, name="b")

    def test_specs(self):
        self.assertEqual(len(tool_names(None)), len(tool_names("all")))
        self.assertEqual(set(tool_names("episodes")), set(PROFILES["episodes"]))
        self.assertEqual(set(tool_names("trust,brain_status")), set(PROFILES["trust"]) | {"brain_status"})
        with self.assertRaises(ValueError):
            tool_names("episodes,nope")

    def test_a_profile_limits_what_is_offered_and_what_can_be_called(self):
        server = McpServer(self.backend, tools="episodes")
        self.assertEqual(set(listed(server)), set(PROFILES["episodes"]))
        reply = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                       "params": {"name": "brain_trust_stats", "arguments": {}}})
        self.assertIn("unknown or disabled tool", reply["error"]["message"])
        admin = McpServer(self.backend, tools="episodes", enable_admin=True)
        self.assertTrue({t["name"] for t in ADMIN_TOOLS} <= set(listed(admin)), "admin follows --enable-admin")

    def test_every_episode_tool_says_when_to_fire(self):
        for tool in AGENT_TOOLS:
            if tool["name"] in PROFILES["episodes"]:
                self.assertIn("Use when", tool["description"], tool["name"])
        settle = next(t for t in AGENT_TOOLS if t["name"] == "brain_settle")["description"]
        self.assertIn("Never settle from your own opinion", settle)
        self.assertIn("previous pending one lapses", next(t for t in AGENT_TOOLS
                                                           if t["name"] == "brain_suggest")["description"])

    def test_notes_and_the_session_line(self):
        journal = os.path.join(self.dir, "j.jsonl")
        server = McpServer(self.backend, tools="brain_status,brain_commit", notes={"brain_commit": "Here: rarely."},
                           journal=Journal(journal))
        self.assertTrue(listed(server)["brain_commit"]["description"].endswith("Here: rarely."))
        server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        [line] = [json.loads(x) for x in Path(journal).read_text().splitlines()]
        self.assertEqual((line["tool"], line["result"]["tools"]), ("initialize", ["brain_status", "brain_commit"]))

    def test_the_repo_brain_offers_nine_tools_with_its_notes(self):
        tools = listed(McpServer(self.backend, tools=repo_mcp.TOOLS, notes=repo_mcp.NOTES))
        self.assertEqual(len(tools), 9)
        self.assertFalse(set(tools) & set(PROFILES["trust"] + PROFILES["knowledge"]))
        self.assertIn("examples.repo_brain.checks", tools["brain_settle"]["description"])
        self.assertIn("edit hook", tools["brain_open_episode"]["description"])

    def test_an_unknown_tools_spec_is_refused_on_the_command_line(self):
        proc = subprocess.run([sys.executable, "-m", "neurons.mcp", "--brain", os.path.join(self.dir, "x"),
                               "--tools", "nope"], capture_output=True, text=True, cwd=ROOT, timeout=30,
                              env=dict(os.environ, PYTHONPATH=str(ROOT)))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unknown tool or profile", proc.stderr)


class ToolHygieneTest(unittest.TestCase):
    def test_unused_and_failing_tools_are_found_and_vetoes_are_not_failures(self):
        directory = tempfile.mkdtemp(prefix="tool-hygiene-")
        self.addCleanup(shutil.rmtree, directory, True)
        graph = open_brain(directory, durable=False)
        self.addCleanup(graph.log.close)
        lines = [{"tool": "initialize", "ok": True, "result": {"tools": ["brain_commit", "brain_query",
                                                                          "brain_withdraw"]}}] * 10
        lines += [{"tool": "brain_commit", "ok": False, "error": {"code": "vetoed"}}] * 12
        lines += [{"tool": "brain_query", "ok": False, "error": {"code": "bad_request"}}] * 8
        lines += [{"tool": "brain_query", "ok": True}] * 3
        journal = os.path.join(directory, "interactions.jsonl")
        Path(journal).write_text("".join(json.dumps(x) + "\n" for x in lines) + "not json\n")
        found = hygiene.report(graph, journal=journal)
        kinds = {(f["kind"], f["subject"]) for f in found["findings"]}
        self.assertEqual(kinds, {("unused_tool", "brain_withdraw"), ("failing_tool", "brain_query")})
        self.assertEqual(found["tools"]["sessions"], 10)
        self.assertEqual(found["tools"]["tools"]["brain_commit"]["errors"], {"vetoed": 12})
        self.assertTrue(found["ok"], "tool findings are pruning advice, not unsound knowledge")


if __name__ == "__main__":
    unittest.main()
