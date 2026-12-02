"""The MCP interaction journal: one JSON line per tool call, so an observer (the Brain Console's Interactions view)
can see what an agent did on a brain, including what the brain itself never stores: a vetoed commit and its reason,
a suggestion's full ranking and the weights a close learned."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from neurons import open_brain
from neurons.mcp import Journal, LocalBackend, McpServer

from examples.repo_brain.seed import seed

ROOT = Path(__file__).resolve().parents[2]


def env():
    return dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))


def lines(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class JournalInProcessTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="mcp-journal-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.graph = open_brain(os.path.join(self.dir, "brain"))
        self.addCleanup(self.graph.log.close)
        seed(self.graph)
        self.path = os.path.join(self.dir, "journal", "interactions.jsonl")
        self.mcp = McpServer(LocalBackend(self.graph, name="repo-brain"), journal=Journal(self.path))
        self.calls = 0

    def call(self, name, arguments):
        self.calls += 1
        reply = self.mcp.handle_message({"jsonrpc": "2.0", "id": self.calls, "method": "tools/call",
                                         "params": {"name": name, "arguments": arguments}})
        return reply["result"]

    def test_a_task_is_journaled_with_its_veto_ranking_and_learning(self):
        ep = self.call("brain_open_episode", {"kind": "harness_task"})["structuredContent"]["id"]
        self.call("brain_record", {"episode": ep, "kind": "must_not_change", "mentions": ["scope:infra"]})
        self.assertTrue(self.call("brain_commit", {"episode": ep, "item": "area:infra"})["isError"])
        self.call("brain_commit", {"episode": ep, "item": "area:apps"})
        sug = self.call("brain_suggest", {"episode": ep, "need": "checks", "for": "area:apps",
                                          "candidates": [{"item": "check:all-tests", "prior": 0.4},
                                                         {"item": "check:dod", "prior": 0.3}]})["structuredContent"]
        self.call("brain_settle", {"episode": ep, "suggestion": sug["suggestion"], "outcome": "accepted"})
        self.call("brain_close_episode", {"episode": ep, "outcome": "complete"})

        journal = lines(self.path)
        self.assertEqual([e["tool"] for e in journal],
                         ["brain_open_episode", "brain_record", "brain_commit", "brain_commit", "brain_suggest",
                          "brain_settle", "brain_close_episode"])
        self.assertTrue(all(e["episode"] == ep for e in journal), "the open's own id is its episode")
        self.assertTrue(all(isinstance(e["ts"], float) and e["ms"] >= 0 for e in journal))

        veto = journal[2]
        self.assertFalse(veto["ok"])
        self.assertEqual(veto["error"]["code"], "vetoed")
        self.assertEqual(veto["error"]["item"], "area:infra")
        self.assertIn("constraint:task-scope", veto["error"]["reason"])
        self.assertNotIn("result", veto)

        ranked = journal[4]["result"]["ranked"]
        self.assertEqual([r["item"] for r in ranked], ["check:all-tests", "check:dod"])
        learned = journal[6]["result"]["learned"]
        self.assertEqual([(x["src"], x["dst"], x["delta"]) for x in learned], [("area:apps", "check:all-tests", 0.5)])

    def test_trust_tools_keep_only_their_name_and_outcome(self):
        self.call("brain_trust_stats", {})
        self.call("brain_trust_stats", {"unexpected": "personal data"})
        ok, refused = lines(self.path)
        self.assertEqual((ok["tool"], ok["ok"], ok["episode"]), ("brain_trust_stats", True, None))
        self.assertNotIn("args", ok)
        self.assertNotIn("result", ok)
        self.assertFalse(refused["ok"])
        self.assertEqual(set(refused["error"]), {"code"})
        self.assertNotIn("personal data", Path(self.path).read_text(encoding="utf-8"))

    def test_knowledge_calls_keep_the_key_and_state_never_the_value(self):
        event = {"event_id": "e1", "source": {"id": "t", "revision": "abc"}, "observed_at": 1.0,
                 "claim": {"key": "verify:x", "kind": "fact", "value": {"text": "SECRET-VALUE", "check": "true"}}}
        item = self.call("brain_observe_knowledge", {"event": event, "subject": "repo"})["structuredContent"]["id"]
        self.call("brain_observe_knowledge", {"event": "not an event", "subject": "repo"})
        [observed, refused] = lines(self.path)
        self.assertEqual(observed["args"], {"subject": "repo", "key": "verify:x", "kind": "fact"})
        self.assertEqual((observed["result"]["id"], observed["result"]["state"]), (item, "candidate"))
        self.assertEqual((refused["ok"], refused["args"]), (False, {"subject": "repo"}))
        self.assertIn("code", refused["error"])
        with open(self.path, encoding="utf-8") as f:
            self.assertNotIn("SECRET-VALUE", f.read())

    def test_a_journal_that_cannot_be_written_never_fails_a_call(self):
        os.makedirs(self.path)  # a directory where the file should be: every write fails
        reply = self.call("brain_open_episode", {"kind": "harness_task"})
        self.assertFalse(reply["isError"])
        self.assertTrue(self.mcp.journal._broken)
        self.assertFalse(self.call("brain_status", {})["isError"])

    def test_an_oversized_result_is_replaced_but_the_call_is_kept(self):
        self.mcp.journal.write("brain_query", {"query": "big"}, True, {"rows": ["x" * 100] * 1000}, 1.0)
        entry = lines(self.path)[-1]
        self.assertEqual(entry["args"], {"query": "big"})
        self.assertIn("truncated", entry["result"])


class JournalProcessTest(unittest.TestCase):
    """``python -m examples.repo_brain.mcp`` journals to ``<brain>/interactions.jsonl`` unless told not to."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="mcp-journal-proc-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def run_mcp(self, brain, *extra):
        msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                 "params": {"name": "brain_open_episode", "arguments": {"kind": "harness_task"}}}]
        proc = subprocess.run([sys.executable, "-m", "examples.repo_brain.mcp", "--brain", brain, *extra],
                              input="".join(json.dumps(m) + "\n" for m in msgs), capture_output=True, text=True,
                              timeout=60, cwd=ROOT, env=env())
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_the_repo_brain_journals_by_default(self):
        brain = os.path.join(self.dir, "brain")
        self.run_mcp(brain)
        session, entry = lines(os.path.join(brain, "interactions.jsonl"))
        self.assertEqual(session["tool"], "initialize", "a session line names the tools offered")
        self.assertIn("brain_commit", session["result"]["tools"])
        self.assertEqual((entry["tool"], entry["episode"]), ("brain_open_episode", "harness_task:0001"))
        self.assertEqual(os.stat(os.path.join(brain, "interactions.jsonl")).st_mode & 0o077, 0, "owner-only file")

    def test_no_journal_and_an_explicit_path(self):
        brain = os.path.join(self.dir, "brain")
        self.run_mcp(brain, "--no-journal")
        self.assertFalse(os.path.exists(os.path.join(brain, "interactions.jsonl")))
        elsewhere = os.path.join(self.dir, "watch", "calls.jsonl")
        self.run_mcp(brain, "--journal", elsewhere)
        self.assertEqual(len(lines(elsewhere)), 2)
        self.assertFalse(os.path.exists(os.path.join(brain, "interactions.jsonl")))


if __name__ == "__main__":
    unittest.main()
