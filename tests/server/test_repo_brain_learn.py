"""Propose and confirm: a lesson is served to later sessions only if the command it names does what it says; the
prompt hook recalls proven lessons once per change, and the stop hook asks once per session that did work."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from examples.repo_brain import learn

ROOT = Path(__file__).resolve().parents[2]


class LearnTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="repo-brain-learn-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.brain = os.path.join(self.root, "brain")

    def propose(self, key, text, check, expect):
        return learn.propose(key, text, check, expect, str(ROOT), self.brain, record=False)

    def test_only_a_reproduced_lesson_is_published_and_recalled(self):
        kept = self.propose("trap:shell", "The shell's python3 may be 3.9.", "exit 3", "fail")
        self.assertEqual((kept["confirmed"], kept["published"]), (True, True))
        self.assertIn("exit 3", kept["run"])
        refused = self.propose("verify:docs", "true verifies the docs.", "exit 1", "pass")
        self.assertEqual((refused["confirmed"], refused["published"]), (False, False))
        self.assertIn("stays a candidate", refused["why"])
        self.assertEqual(learn.recall(self.brain, str(ROOT)), [("trap:shell", "The shell's python3 may be 3.9.", "")])

    def test_fail_on_head_runs_on_a_clean_checkout_not_here(self):
        marker = "tmp-learn-marker-not-in-head"
        Path(ROOT, marker).write_text("x")
        self.addCleanup(lambda: Path(ROOT, marker).unlink(missing_ok=True))
        held = self.propose("known-failure:marker", "The marker is absent on HEAD.", f"test -e {marker}",
                            "fail-on-head")
        self.assertTrue(held["published"], held)
        self.assertIn("clean checkout of HEAD", held["run"])
        self.assertFalse(self.propose("known-failure:readme", "README is absent on HEAD.", "test -e README.md",
                                      "fail-on-head")["published"])

    def test_a_new_lesson_supersedes_the_old_one_with_its_key(self):
        self.propose("verify:x", "First wording.", "true", "pass")
        self.propose("verify:x", "Second wording.", "true", "pass")
        self.assertEqual([text for _, text, _ in learn.recall(self.brain, str(ROOT))], ["Second wording."])

    def test_bad_proposals_are_refused_before_anything_runs(self):
        for key, text, expect in (("X", "t", "pass"), ("ok-key", "", "pass"), ("ok-key", "t", "maybe")):
            with self.assertRaises(ValueError):
                self.propose(key, text, "true", expect)
        self.assertFalse(os.path.exists(self.brain))


class RecheckTest(unittest.TestCase):
    """A lesson proven at an older commit is proven again at HEAD: published anew if its check still holds, revoked
    if not. A fresh lesson is left alone."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="repo-brain-recheck-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo, self.brain = os.path.join(self.root, "repo"), os.path.join(self.root, "brain")
        os.makedirs(self.repo)
        self.git("init", "-q")
        Path(self.repo, "keep").write_text("x")
        Path(self.repo, "gone").write_text("x")
        self.commit("one")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=self.repo,
                       check=True, capture_output=True)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def test_stale_lessons_are_proven_again_or_revoked(self):
        for key, check in (("verify:keep", "test -e keep"), ("verify:gone", "test -e gone")):
            self.assertTrue(learn.propose(key, f"{key} holds.", check, "pass", self.repo, self.brain)["published"])
        self.assertEqual(learn.recheck(self.repo, self.brain), [], "nothing is stale at the commit it was proven at")
        Path(self.repo, "gone").unlink()
        self.commit("two")
        reports = {r["key"]: r for r in learn.recheck(self.repo, self.brain)}
        self.assertEqual((reports["verify:keep"]["action"], reports["verify:keep"]["stale"]), ("republished", ["moved"]))
        self.assertEqual(reports["verify:gone"]["action"], "revoked")
        self.assertFalse(reports["verify:gone"]["confirmed"])
        self.assertEqual(learn.recall(self.brain, self.repo), [("verify:keep", "verify:keep holds.", "")])
        from neurons import hygiene
        from neurons.store import open_brain
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True).stdout.strip()
        states = {(l["key"], l["state"]) for l in hygiene.report(open_brain(self.brain, read_only=True), head=sha)["lessons"]}
        self.assertEqual(states, {("verify:keep", "published"), ("verify:keep", "superseded"), ("verify:gone", "revoked")})
        self.assertEqual(learn.recheck(self.repo, self.brain), [], "proven again: no longer stale")
        journal = [json.loads(line) for line in Path(self.brain, "interactions.jsonl").read_text().splitlines()]
        self.assertIn("brain_revoke_knowledge", {entry.get("tool") for entry in journal if entry.get("source") == "learn"})


class HookTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="repo-brain-learn-hook-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.brain = os.path.join(self.root, "brain")

    def hook(self, mode, event):
        env = dict(os.environ, NEURONS_REPO_BRAIN=self.brain, CLAUDE_PROJECT_DIR=str(ROOT),
                   PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))
        env.pop("NEURONS_HOOK_TRACE", None)
        return subprocess.run([sys.executable, "-m", "examples.repo_brain.hook", mode], input=json.dumps(event),
                              capture_output=True, text=True, cwd=ROOT, env=env, timeout=60)

    def test_the_prompt_hook_recalls_once_per_change(self):
        self.hook("start", {"session_id": "s1"})
        self.assertEqual(self.hook("prompt", {"session_id": "s1"}).stdout, "", "nothing proven yet")
        learn.propose("trap:shell", "The shell's python3 may be 3.9.", "false", "fail", str(ROOT), self.brain, record=False)
        told = json.loads(self.hook("prompt", {"session_id": "s1"}).stdout)["hookSpecificOutput"]
        self.assertEqual(told["hookEventName"], "UserPromptSubmit")
        self.assertIn("python3 may be 3.9. [trap:shell]", told["additionalContext"])
        self.assertEqual(self.hook("prompt", {"session_id": "s1"}).stdout, "", "told once")
        learn.propose("verify:x", "true verifies x.", "true", "pass", str(ROOT), self.brain, record=False)
        self.assertIn("verify:x", self.hook("prompt", {"session_id": "s1"}).stdout, "told again when one is added")

    def test_the_stop_hook_asks_once_and_only_after_work(self):
        self.hook("start", {"session_id": "s2"})
        self.assertEqual(self.hook("stop", {"session_id": "s2"}).stdout, "", "no work, no question")
        self.hook("pre", {"session_id": "s2", "tool_name": "Edit", "tool_input": {"file_path": "docs/QUICKSTART.md"}})
        self.assertEqual(self.hook("stop", {"session_id": "s2", "stop_hook_active": True}).stdout, "",
                         "never inside a stop the hook itself caused")
        asked = json.loads(self.hook("stop", {"session_id": "s2"}).stdout)
        self.assertEqual(asked["decision"], "block")
        self.assertIn("python3 -m examples.repo_brain.learn propose", asked["reason"])
        self.assertEqual(self.hook("stop", {"session_id": "s2"}).stdout, "", "asked once per session")


if __name__ == "__main__":
    unittest.main()
