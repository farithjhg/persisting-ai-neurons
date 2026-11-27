"""The honest check runner: a check counts as caught only for a test that fails now and passes on HEAD, judged
against a clean checkout of HEAD; only then is the suggestion settled as accepted."""

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from unittest import mock

from neurons.mcp import McpServer, SharedBackend

from examples.repo_brain import checks
from examples.repo_brain.hook import Brain
from examples.repo_brain.seed import seed

SUITE = textwrap.dedent('''\
    import sys
    broken = open("broken.txt").read().split()
    for name in broken:
        print(f"FAIL: test_{name} (suite.Tests)")
    sys.exit(1 if broken else 0)
''')


class ParseTest(unittest.TestCase):
    def test_unittest_node_and_bare_exit_status(self):
        out = "ERROR: server.test_demo (unittest.loader._FailedTest.server.test_demo)\nFAIL: test_a (x.Y)\n" \
              "  not ok 3 - the endpoint answers\n"
        self.assertEqual(checks.failures(out, 1), {"server.test_demo (unittest.loader._FailedTest.server.test_demo)",
                                                   "test_a (x.Y)", "the endpoint answers"})
        self.assertEqual(checks.failures("boom", 2), {"<exit 2>"})
        self.assertEqual(checks.failures("all good", 0), set())


class JudgeTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="repo-brain-checks-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(self.repo)
        git = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@example.invalid")
        self.git = lambda *a: subprocess.run(["git", *a], cwd=self.repo, check=True, capture_output=True, env=git)
        self.git("init", "-q")
        with open(os.path.join(self.repo, "suite.py"), "w") as f:
            f.write(SUITE)
        self.write("known")  # already broken on HEAD, like the missing dotenv here
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        self.brain = os.path.join(self.root, "brain")
        self.patch = mock.patch.object(checks, "command_of", return_value="python3 suite.py")
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def write(self, broken):
        with open(os.path.join(self.repo, "broken.txt"), "w") as f:
            f.write(broken)

    def suggestion(self):
        server = McpServer(SharedBackend(self.brain, "repo-brain", prepare=seed))
        call = lambda tool, args: server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params":
                                                        {"name": tool, "arguments": args}})["result"]["structuredContent"]
        episode = call("brain_open_episode", {"kind": "session"})["id"]
        sug = call("brain_suggest", {"episode": episode, "need": "checks", "for": "area:neurons-api",
                                     "candidates": [{"item": "check:server-tests", "prior": 0.7}]})
        return call, episode, sug["suggestion"]

    def test_a_failure_already_on_head_teaches_nothing(self):
        call, episode, sug = self.suggestion()
        report = checks.judge("check:server-tests", self.repo, self.brain, sug)
        self.assertEqual((report["caught"], report["already_failing_on_head"], report["settled"]),
                         (False, ["test_known (suite.Tests)"], None))
        self.assertEqual(call("brain_close_episode", {"episode": episode, "outcome": "complete"})["learned"], [])

    def test_a_new_failure_settles_accepted_and_the_close_learns(self):
        call, episode, sug = self.suggestion()
        self.write("known regression")  # the working tree's change breaks a test that passes on HEAD
        report = checks.judge("check:server-tests", self.repo, self.brain, sug)
        self.assertEqual((report["caught"], report["new_failures"], report["settled"]),
                         (True, ["test_regression (suite.Tests)"], "accepted"))
        learned = call("brain_close_episode", {"episode": episode, "outcome": "complete"})["learned"]
        self.assertEqual([(x["src"], x["dst"], x["delta"]) for x in learned],
                         [("area:neurons-api", "check:server-tests", 0.5)])

    def test_a_suggested_check_that_ran_clean_and_missed_what_another_caught_is_rejected(self):
        call, episode, sug = self.suggestion()
        clean = checks.judge("check:server-tests", self.repo, self.brain, sug)
        self.assertEqual((clean["caught"], clean["settled"]), (False, None), "a clean run settles nothing")
        self.write("known regression")  # the broader check finds what the suggested one let through
        report = checks.judge("check:all-tests", self.repo, self.brain, sug)
        self.assertEqual((report["caught"], report["settled"]), (True, "rejected"))
        learned = call("brain_close_episode", {"episode": episode, "outcome": "complete"})["learned"]
        self.assertEqual([(x["dst"], x["delta"]) for x in learned], [("check:server-tests", -0.3)])

    def test_another_check_catching_without_a_clean_run_of_the_suggested_one_settles_nothing(self):
        _, _, sug = self.suggestion()
        self.write("known regression")
        self.assertIsNone(checks.judge("check:all-tests", self.repo, self.brain, sug)["settled"])

    def test_the_baseline_runs_on_a_clean_head_once_per_commit(self):
        self.write("known regression")
        checks.judge("check:server-tests", self.repo, self.brain)
        with open(os.path.join(self.repo, "broken.txt")) as f:
            self.assertEqual(f.read(), "known regression", "the working tree is untouched")
        [cache] = os.listdir(os.path.join(self.brain, "baselines"))
        with open(os.path.join(self.brain, "baselines", cache), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["failures"], ["test_known (suite.Tests)"])
        with mock.patch.object(checks, "run", wraps=checks.run) as runs:
            checks.judge("check:server-tests", self.repo, self.brain)
        self.assertEqual(runs.call_count, 1, "HEAD's result is cached")
        worktrees = subprocess.run(["git", "worktree", "list"], cwd=self.repo, capture_output=True, text=True).stdout
        self.assertEqual(len(worktrees.strip().splitlines()), 1, "the temporary worktree is removed")


if __name__ == "__main__":
    unittest.main()
