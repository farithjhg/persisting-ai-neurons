"""The gate (docs/ORCHESTRATOR_CONTRACT.md, step 2 and obligations 1, 2 and 9): every tool call is classified and
logged, edits and commands are checked as before, the hooks' wiring is guarded like the harness gate, and an act the
brain could not check is refused (fail closed) unless a human started the session with NEURONS_FAIL_OPEN=1."""

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from examples.repo_brain import hook
from neurons.store import open_brain

ROOT = Path(__file__).resolve().parents[2]


class GateTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="repo-brain-gate-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.brain = os.path.join(self.root, "brain")
        self.trace = os.path.join(self.root, "trace.jsonl")

    def run_hook(self, mode, tool="Edit", tool_input=None, session="g-1", env=None, raw=None, event_name=None):
        event = {"session_id": session, "tool_name": tool, "cwd": str(ROOT),
                 "tool_input": tool_input if tool_input is not None else {"file_path": "docs/x.md"}}
        if event_name:
            event["hook_event_name"] = event_name
        out, err = io.StringIO(), io.StringIO()
        environ = {"NEURONS_REPO_BRAIN": self.brain, "CLAUDE_PROJECT_DIR": str(ROOT), hook.TRACE: self.trace}
        environ.update(env or {})
        with mock.patch.dict(os.environ, environ), \
                mock.patch.object(sys, "stdin", io.StringIO(raw if raw is not None else json.dumps(event))), \
                redirect_stdout(out), redirect_stderr(err):
            status = hook.main([mode])
        return status, out.getvalue(), err.getvalue()

    def log(self):
        path = Path(self.brain, hook.GATE_LOG)
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def hold(self):
        held = open_brain(self.brain)
        self.addCleanup(held.log.close)
        patch = mock.patch.object(hook, "WAIT", 0.05)
        patch.start()
        self.addCleanup(patch.stop)

    def test_every_tool_call_is_classified_and_logged(self):
        calls = [("Read", {"file_path": "README.md"}, "read"), ("Grep", {"pattern": "x"}, "read"),
                 ("Edit", {"file_path": "docs/x.md"}, "act"), ("Bash", {"command": "true"}, "act"),
                 ("WebFetch", {"url": "https://example.invalid"}, "act"), ("mcp__other__write", {}, "act"),
                 ("mcp__repo-brain__brain_status", {}, "brain"), ("SomeNewTool", {}, "act")]
        for tool, tool_input, _ in calls:
            self.assertEqual(self.run_hook("gate", tool, tool_input)[0], 0, tool)
        rows = self.log()
        self.assertEqual([(r["tool"], r["class"], r["decision"]) for r in rows],
                         [(tool, kind, "allow") for tool, _, kind in calls])
        self.assertTrue(all(r["phase"] == "gate" and r["session"] == "g-1" for r in rows))
        self.assertEqual(rows[0]["target"], "README.md")

    def test_edits_still_commit_their_area_and_the_trace_names_the_step(self):
        self.run_hook("gate")
        self.run_hook("gate", "Read", {"file_path": "README.md"})
        journal = [json.loads(l) for l in Path(self.brain, "interactions.jsonl").read_text().splitlines()]
        self.assertIn(("brain_commit", "area:docs"), [(e["tool"], (e.get("args") or {}).get("item")) for e in journal])
        modes = [json.loads(l)["mode"] for l in Path(self.trace).read_text().splitlines()]
        self.assertEqual(modes, ["pre", "gate"], "an edit is traced as pre, so the A/B still sees its hooks fire")

    def test_the_hooks_wiring_is_guarded_like_the_harness_gate(self):
        status, _, err = self.run_hook("gate", "Edit", {"file_path": ".claude/settings.json"})
        self.assertEqual(status, 2)
        self.assertIn("constraint:human-only", err)
        self.assertEqual(self.log()[-1]["decision"], "veto")
        status, _, _ = self.run_hook("gate", "Edit", {"file_path": ".claude/settings.json"}, session="g-2")
        self.assertEqual(status, 2, "in every session")

    def test_a_busy_brain_refuses_an_act_and_lets_a_read_run(self):
        self.run_hook("gate")  # the brain exists and this session has an episode
        self.hold()
        status, _, err = self.run_hook("gate", "Edit", {"file_path": "tests/x.py"})
        self.assertEqual(status, 2)
        self.assertIn("fails closed", err)
        self.assertIn("busy", err)
        self.assertEqual(self.run_hook("gate", "Read", {"file_path": "tests/x.py"})[0], 0)
        self.assertEqual([r["decision"] for r in self.log()[-2:]], ["refused", "allow"])

    def test_a_human_can_open_the_gate_for_a_session_while_the_brain_is_down(self):
        self.run_hook("gate")
        self.hold()
        status, _, err = self.run_hook("gate", "Edit", {"file_path": "tests/x.py"}, env={hook.FAIL_OPEN: "1"})
        self.assertEqual(status, 0)
        self.assertIn("runs unchecked", err)
        self.assertEqual(self.log()[-1]["decision"], "unchecked")

    def test_an_unreadable_call_is_refused(self):
        self.assertEqual(self.run_hook("gate", raw="not json")[0], 2)
        self.assertEqual(self.run_hook("gate", raw="not json", env={hook.FAIL_OPEN: "1"})[0], 0)
        self.assertEqual(self.run_hook("pre", raw="not json")[0], 0, "the old modes keep their behavior")

    def test_observe_logs_every_result_and_tells_the_agent_its_episode_once(self):
        self.run_hook("gate")
        _, out, _ = self.run_hook("observe", event_name="PostToolUse")
        self.assertIn("session:0001", json.loads(out)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.run_hook("observe", event_name="PostToolUse")[1], "")
        self.run_hook("observe", "WebFetch", {"url": "https://example.invalid"}, event_name="PostToolUseFailure")
        results = [(r["tool"], r["ok"]) for r in self.log() if r["phase"] == "result"]
        self.assertEqual(results, [("Edit", True), ("Edit", True), ("WebFetch", False)])


if __name__ == "__main__":
    unittest.main()
