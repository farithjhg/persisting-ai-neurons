"""Lessons in the repository: a published lesson is written to lessons.jsonl for review, a revoked one is removed from
it, CI re-proves the file without a brain (verify), a fresh brain proves it before serving it (sync), and a session
whose brain has not proved a committed lesson is told so."""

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


class LessonsFileTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="repo-brain-file-")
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

    def lines(self):
        path = Path(self.repo, learn.LESSONS_FILE)
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def cli(self, *args):
        env = dict(os.environ, NEURONS_REPO_BRAIN=self.brain,
                   PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))
        return subprocess.run([sys.executable, "-m", "examples.repo_brain.learn", *args], cwd=self.repo, env=env,
                              capture_output=True, text=True, timeout=120)

    def test_published_lessons_are_written_sorted_and_a_refused_one_is_not(self):
        learn.propose("verify:keep", "keep exists.", "test -e keep", "pass", self.repo, self.brain)
        learn.propose("trap:a", "A first.", "true", "pass", self.repo, self.brain)
        learn.propose("verify:nope", "Never holds.", "false", "pass", self.repo, self.brain)
        self.assertEqual([entry["key"] for entry in self.lines()], ["trap:a", "verify:keep"])
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True).stdout.strip()
        self.assertEqual(self.lines()[1], {"key": "verify:keep", "text": "keep exists.", "check": "test -e keep",
                                           "expect": "pass", "proven_at": sha})
        learn.propose("trap:a", "A second wording.", "true", "pass", self.repo, self.brain)
        self.assertEqual(self.lines()[0]["text"], "A second wording.", "same key: replaced, not duplicated")

    def test_recheck_moves_proven_at_and_removes_a_revoked_lesson(self):
        learn.propose("verify:keep", "keep exists.", "test -e keep", "pass", self.repo, self.brain)
        learn.propose("verify:gone", "gone exists.", "test -e gone", "pass", self.repo, self.brain)
        Path(self.repo, "gone").unlink()
        self.commit("two")
        actions = {r["key"]: r["action"] for r in learn.recheck(self.repo, self.brain)}
        self.assertEqual(actions, {"verify:keep": "republished", "verify:gone": "revoked"})
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True).stdout.strip()
        self.assertEqual([(e["key"], e["proven_at"]) for e in self.lines()], [("verify:keep", sha)])

    def test_verify_needs_no_brain_and_fails_on_a_lesson_that_no_longer_holds(self):
        learn.write_file(self.repo, {"verify:keep": {"key": "verify:keep", "text": "k", "check": "test -e keep",
                                                     "expect": "pass", "proven_at": None},
                                     "verify:gone": {"key": "verify:gone", "text": "g", "check": "test -e gone",
                                                     "expect": "pass", "proven_at": None}})
        done = self.cli("verify")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        Path(self.repo, "gone").unlink()
        done = self.cli("verify")
        self.assertEqual(done.returncode, 1)
        self.assertIn("STALE  verify:gone", done.stdout)
        self.assertIn("holds  verify:keep", done.stdout)
        self.assertFalse(os.path.exists(self.brain), "verify never opens a brain")

    def test_a_bad_line_fails_loudly(self):
        Path(self.repo, learn.LESSONS_FILE).write_text('{"key": "x"}\n')
        with self.assertRaises(ValueError):
            learn.read_file(self.repo)
        self.assertEqual(self.cli("verify").returncode, 2)

    def test_sync_proves_committed_lessons_into_a_fresh_brain_and_only_once(self):
        learn.write_file(self.repo, {"verify:keep": {"key": "verify:keep", "text": "keep exists.",
                                                     "check": "test -e keep", "expect": "pass", "proven_at": "abc"},
                                     "verify:lie": {"key": "verify:lie", "text": "Not true here.", "check": "false",
                                                    "expect": "pass", "proven_at": "abc"}})
        self.assertEqual([k for k, _, _ in learn.unproven(self.repo, self.brain)], ["verify:keep", "verify:lie"])
        reports = {r["key"]: r["published"] for r in learn.sync(self.repo, self.brain)}
        self.assertEqual(reports, {"verify:keep": True, "verify:lie": False}, "a line in the file is still proven")
        self.assertEqual([k for k, _, _ in learn.recall(self.brain, self.repo)], ["verify:keep"])
        self.assertEqual([k for k, _, _ in learn.unproven(self.repo, self.brain)], ["verify:lie"])
        self.assertEqual([r["key"] for r in learn.sync(self.repo, self.brain)], ["verify:lie"], "keep is held now")
        self.assertEqual(len(self.lines()), 2, "sync never rewrites the reviewed file")

    def test_a_session_is_told_committed_lessons_its_brain_has_not_proved(self):
        learn.write_file(self.repo, {"trap:x": {"key": "trap:x", "text": "X is a trap.", "check": "true",
                                                "expect": "pass", "proven_at": "0123456789"}})
        env = dict(os.environ, NEURONS_REPO_BRAIN=self.brain, CLAUDE_PROJECT_DIR=self.repo,
                   PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))
        done = subprocess.run([sys.executable, "-m", "examples.repo_brain.hook", "start"], cwd=self.repo, env=env,
                              input=json.dumps({"session_id": "s1", "source": "startup"}), capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        told = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("has not proved yet", told)
        self.assertIn("- X is a trap. [trap:x, proven at 0123456]", told)
        learn.sync(self.repo, self.brain)
        done = subprocess.run([sys.executable, "-m", "examples.repo_brain.hook", "start"], cwd=self.repo, env=env,
                              input=json.dumps({"session_id": "s2", "source": "startup"}), capture_output=True,
                              text=True, timeout=60)
        told = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("has not proved yet", told)
        self.assertIn("- X is a trap. [trap:x]", told)


if __name__ == "__main__":
    unittest.main()
