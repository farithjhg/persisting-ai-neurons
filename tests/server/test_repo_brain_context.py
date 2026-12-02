"""The brain in the agent's context, and outcomes without the agent's help: the session-start briefing (lessons,
learned rankings, the open episode, a request for lessons right after a context summary), and a pending check
suggestion settled from the exit status of check commands the agent ran itself."""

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
BRAIN_TESTS = "python3 -m unittest discover -s tests/brain -t tests"
SERVER_TESTS = "python3 -m unittest discover -s tests/server -t tests"


class ContextTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="repo-brain-context-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.brain = os.path.join(self.root, "brain")

    def hook(self, mode, event):
        env = dict(os.environ, NEURONS_REPO_BRAIN=self.brain, CLAUDE_PROJECT_DIR=str(ROOT),
                   PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))
        env.pop("NEURONS_HOOK_TRACE", None)
        done = subprocess.run([sys.executable, "-m", "examples.repo_brain.hook", mode], input=json.dumps(event),
                              capture_output=True, text=True, cwd=ROOT, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"] if done.stdout.strip() else None

    def command(self, session, command, red):
        return self.hook("bash", {"session_id": session, "tool_name": "Bash", "tool_input": {"command": command},
                                  "hook_event_name": "PostToolUseFailure" if red else "PostToolUse"})

    def work(self, session):
        """An edit in area:neurons; the brain suggests check:brain-tests (the pack's best prior) for it."""
        self.hook("start", {"session_id": session, "source": "startup"})
        edit = {"session_id": session, "tool_name": "Edit", "tool_input": {"file_path": "neurons/hygiene.py"}}
        self.hook("pre", edit)
        told = self.hook("post", edit)
        self.assertIn("--check check:brain-tests", told)
        self.assertIn("red and then green", told)

    def settles(self):
        journal = Path(self.brain, "interactions.jsonl").read_text().splitlines()
        return [json.loads(line)["args"]["outcome"] for line in journal if '"brain_settle"' in line]

    def test_a_check_that_goes_red_then_green_is_accepted_and_briefed_to_the_next_session(self):
        self.work("s1")
        self.command("s1", f"cd {ROOT} && PATH=/opt/homebrew/bin:$PATH {BRAIN_TESTS} > /tmp/log 2>&1", red=True)
        self.assertEqual(self.settles(), [], "red alone settles nothing")
        self.command("s1", BRAIN_TESTS, red=False)
        self.assertEqual(self.settles(), ["accepted"])
        self.command("s1", BRAIN_TESTS, red=True)
        self.command("s1", BRAIN_TESTS, red=False)
        self.assertEqual(self.settles(), ["accepted"], "settled once")
        self.hook("end", {"session_id": "s1"})
        brief = self.hook("start", {"session_id": "s2", "source": "startup"})
        self.assertIn("area:neurons: check:brain-tests +", brief)
        self.assertIn("(1 caught, 0 missed)", brief)

    def test_the_suggested_check_that_ran_clean_is_rejected_when_another_catches(self):
        self.work("s1")
        self.command("s1", BRAIN_TESTS, red=False)
        self.command("s1", SERVER_TESTS, red=True)
        self.command("s1", "git status", red=False)
        self.command("s1", SERVER_TESTS, red=False)
        self.assertEqual(self.settles(), ["rejected"])

    def test_a_run_whose_exit_status_is_not_the_checks_is_not_counted(self):
        """A piped run reports the pipe's last status, a narrower run is another suite, and a command that only
        mentions the check runs something else: none of them is a red or a green of the check."""
        self.work("s1")
        for command in (f"{BRAIN_TESTS} 2>&1 | tail -3", f"{BRAIN_TESTS} -p test_store.py", f"{BRAIN_TESTS}; echo done",
                        f"python3 -m examples.repo_brain.learn propose --key k --text t --check \"{BRAIN_TESTS}\" "
                        "--expect pass"):
            self.command("s1", command, red=True)
        self.command("s1", BRAIN_TESTS, red=False)
        self.assertEqual(self.settles(), [], "no red of the check was seen, so its green caught nothing")
        self.command("s1", BRAIN_TESTS, red=True)
        self.command("s1", BRAIN_TESTS, red=False)
        self.assertEqual(self.settles(), ["accepted"])

    def test_a_check_that_only_stays_red_or_green_settles_nothing(self):
        self.work("s1")
        self.command("s1", BRAIN_TESTS, red=True)
        self.command("s1", SERVER_TESTS, red=False)
        self.command("s1", BRAIN_TESTS, red=True)
        self.assertEqual(self.settles(), [])

    def test_the_briefing_carries_lessons_the_open_episode_and_after_a_summary_asks_for_lessons(self):
        learn.propose("trap:context", "A lesson every session should start with.", "true", "pass", str(ROOT), self.brain, record=False)
        brief = self.hook("start", {"session_id": "s1", "source": "startup"})
        self.assertIn("A lesson every session should start with. [trap:context]", brief)
        self.assertNotIn("context was just summarized", brief)
        self.assertIsNone(self.hook("prompt", {"session_id": "s1", "prompt": "hi"}), "not told twice")
        edit = {"session_id": "s1", "tool_name": "Edit", "tool_input": {"file_path": "neurons/hygiene.py"}}
        self.hook("pre", edit)
        resumed = self.hook("start", {"session_id": "s1", "source": "compact"})
        self.assertIn("is still open (committed: area:neurons)", resumed)
        self.assertIn("context was just summarized", resumed)
        self.assertIn("examples.repo_brain.learn propose", resumed)

    def test_no_brain_briefs_only_the_committed_lessons_as_unproven(self):
        """A fresh clone or cloud session has no brain: it is told what lessons.jsonl commits, marked as not proved by
        this brain, and nothing else (no rankings, no episode, no request for lessons)."""
        told = self.hook("start", {"session_id": "s1", "source": "compact"})
        committed = learn.read_file(str(ROOT))
        if not committed:
            self.assertIsNone(told)
            return
        self.assertTrue(told.startswith("Repo lessons committed in lessons.jsonl that this brain has not proved yet"))
        for key in committed:
            self.assertIn(f"[{key}", told)
        self.assertNotIn("propose it now", told)


if __name__ == "__main__":
    unittest.main()
