"""The repo-brain hook's evidence for evaluations: a trace line per hook run (only when asked), its brain calls
journaled as the hook's, and the first edit's context carrying the brain's check ranking with a suggestion to run."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class HookTraceTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="repo-brain-trace-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.brain = os.path.join(self.root, "brain")
        self.trace = os.path.join(self.root, "hooks.jsonl")

    def hook(self, mode, event, trace=True):
        env = dict(os.environ, NEURONS_REPO_BRAIN=self.brain, CLAUDE_PROJECT_DIR=str(ROOT),
                   PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))
        env.pop("NEURONS_HOOK_TRACE", None)
        if trace:
            env["NEURONS_HOOK_TRACE"] = self.trace
        return subprocess.run([sys.executable, "-m", "examples.repo_brain.hook", mode], input=json.dumps(event),
                              capture_output=True, text=True, cwd=ROOT, env=env, timeout=60)

    def edit(self, path, session="s1"):
        return {"session_id": session, "tool_name": "Edit", "tool_input": {"file_path": path}}

    def test_each_run_is_traced_and_the_first_edit_gets_the_ranking(self):
        self.hook("start", {"session_id": "s1"})
        self.assertEqual(self.hook("pre", self.edit("neurons/hygiene.py")).returncode, 0)
        told = self.hook("post", self.edit("neurons/hygiene.py"))
        context = json.loads(told.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("For area:neurons the brain ranks the checks: check:brain-tests (+0.60)", context)
        self.assertIn("check:console-tests", context)
        self.assertIn("--check check:brain-tests --suggestion session:0001:s001", context)
        self.assertEqual(self.hook("post", self.edit("neurons/hygiene.py")).stdout, "", "told once")
        vetoed = self.hook("pre", self.edit(".harness/active"))
        self.assertEqual(vetoed.returncode, 2)
        self.hook("end", {"session_id": "s1"})
        rows = [json.loads(line) for line in Path(self.trace).read_text().splitlines()]
        self.assertEqual([(r["mode"], r["status"]) for r in rows],
                         [("start", 0), ("pre", 0), ("post", 0), ("post", 0), ("pre", 2), ("end", 0)])
        self.assertEqual([r["brain_calls"] for r in rows], [0, 3, 1, 0, 1, 1])
        self.assertTrue(all(r["session"] == "s1" for r in rows))
        journal = [json.loads(line) for line in Path(self.brain, "interactions.jsonl").read_text().splitlines()]
        self.assertEqual({e.get("source") for e in journal}, {"hook"})
        self.assertIn("brain_suggest", [e["tool"] for e in journal])

    def test_a_worktree_session_is_seen_in_its_own_checkout(self):
        tree = os.path.join(self.root, "wt")
        subprocess.run(["git", "worktree", "add", "--detach", "-q", tree, "HEAD"], cwd=ROOT, check=True)
        self.addCleanup(subprocess.run, ["git", "worktree", "remove", "--force", tree], cwd=ROOT, capture_output=True)
        gate = {"session_id": "w1", "cwd": tree, "tool_name": "Write",
                "tool_input": {"file_path": os.path.join(tree, ".harness", "active")}}
        vetoed = self.hook("pre", gate)  # CLAUDE_PROJECT_DIR is the main checkout, as in a worktree session
        self.assertEqual(vetoed.returncode, 2, vetoed.stderr)
        self.assertIn(".harness/active is in area:harness-gate", vetoed.stderr)
        edit = {"session_id": "w2", "tool_name": "Edit",
                "tool_input": {"file_path": os.path.join(tree, "neurons", "graph.py")}}
        self.assertEqual(self.hook("pre", edit).returncode, 0)
        journal = Path(self.brain, "interactions.jsonl").read_text()
        self.assertIn('"item": "area:neurons-store"', journal, "the worktree's edit is committed to its area")

    def test_no_trace_unless_asked_and_a_bad_event_is_traced_not_raised(self):
        self.hook("start", {"session_id": "s1"}, trace=False)
        self.assertFalse(os.path.exists(self.trace))
        env = dict(os.environ, NEURONS_REPO_BRAIN=self.brain, NEURONS_HOOK_TRACE=self.trace)
        bad = subprocess.run([sys.executable, "-m", "examples.repo_brain.hook", "pre"], input="not json",
                             capture_output=True, text=True, cwd=ROOT, env=env, timeout=60)
        self.assertEqual(bad.returncode, 0)
        self.assertIn("the edit is not checked", bad.stderr)
        [row] = [json.loads(line) for line in Path(self.trace).read_text().splitlines()]
        self.assertEqual((row["mode"], row["status"], row["session"]), ("pre", 0, None))


if __name__ == "__main__":
    unittest.main()
