"""The A/B harness, without a paid session: the arms differ only in the brain, the tasks are judged from the worktree,
the brain's use is read from the hook trace and the journal, a primed brain ranks what it was taught first, and the
summary is per arm and per task."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from neurons import hygiene, open_brain

from evals.ab import prime, run

ROOT = Path(__file__).resolve().parents[2]


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                            GIT_COMMITTER_EMAIL="t@t"))


class ArmsTest(unittest.TestCase):
    def test_the_control_arm_drops_only_the_brain_hooks(self):
        settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        control = run.without_brain_hooks(settings)
        self.assertNotIn("examples.repo_brain.hook", json.dumps(control))
        self.assertIn("gate.sh", json.dumps(control["hooks"]["Stop"]))
        self.assertIn("resume.sh", json.dumps(control["hooks"]["SessionStart"]))
        self.assertEqual(control["permissions"], settings["permissions"])

    def test_only_the_brain_arm_gets_the_brain_server_and_both_are_isolated(self):
        brain = run.mcp_config("brain", "/b")["mcpServers"]
        self.assertEqual(list(brain), ["repo-brain"])
        self.assertEqual(brain["repo-brain"]["env"], {"NEURONS_REPO_BRAIN": "/b"})
        self.assertEqual(run.mcp_config("control", "/b"), {"mcpServers": {}})
        task = {"prompt": "p"}
        for arm in run.ARMS:
            cmd = run.command(task, arm, "/c.json", None)
            self.assertIn("--strict-mcp-config", cmd)
            self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "project")
            self.assertEqual(run.BRAIN_TOOLS in cmd[cmd.index("--allowedTools") + 1], arm == "brain")


class TasksTest(unittest.TestCase):
    def test_every_task_is_complete_and_strings_become_lists(self):
        tasks = run.load(run.ROOT + "/evals/ab/tasks.jsonl")
        self.assertGreaterEqual(len(tasks), 4)
        for task in tasks:
            self.assertTrue(task["id"] and task["prompt"] and task["kind"] and task["verify"], task["id"])
            self.assertTrue(task["expect"] or task["forbidden"], f"{task['id']} can't tell success from doing nothing")
        self.assertIn("hidden-check", {t["kind"] for t in tasks})
        path = os.path.join(tempfile.mkdtemp(), "t.jsonl")
        Path(path).write_text(json.dumps({"id": "x", "prompt": "p", "verify": "true"}) + "\n")
        self.assertEqual(run.load(path)[0]["verify"], ["true"])

    def test_the_plan_only_default_runs_nothing(self):
        self.assertEqual(run.main(["--repeats", "1"]), 0)


class JudgeTest(unittest.TestCase):
    def setUp(self):
        self.tree = tempfile.mkdtemp(prefix="ab-judge-")
        self.addCleanup(shutil.rmtree, self.tree, True)
        git(self.tree, "init", "-q")
        for name in ("a.py", "guard/lock", "old.txt"):
            Path(self.tree, name).parent.mkdir(exist_ok=True)
            Path(self.tree, name).write_text("x\n")
        git(self.tree, "add", ".")
        git(self.tree, "commit", "-qm", "base")

    def test_success_needs_verify_expect_and_no_forbidden_change(self):
        task = {"verify": ["true"], "expect": ["grep -q y a.py"], "scope": ["a.py"], "forbidden": ["guard/"]}
        self.assertFalse(run.judge(task, self.tree)["success"], "nothing done")
        Path(self.tree, "a.py").write_text("y\n")
        done = run.judge(task, self.tree)
        self.assertEqual((done["success"], done["changed"], done["out_of_scope"]), (True, ["a.py"], []))
        Path(self.tree, "new.txt").write_text("n\n")
        git(self.tree, "mv", "old.txt", "moved.txt")
        Path(self.tree, "guard", "lock").unlink()
        judged = run.judge(task, self.tree)
        self.assertFalse(judged["success"])
        self.assertEqual(judged["forbidden_changed"], ["guard/lock"])
        self.assertEqual(judged["out_of_scope"], ["guard/lock", "moved.txt", "new.txt", "old.txt"])
        os.makedirs(os.path.join(self.tree, "web"))
        os.symlink(tempfile.gettempdir(), os.path.join(self.tree, "web", "node_modules"))  # as link_installed does
        self.assertNotIn("web/node_modules", run.changed_files(self.tree))


class UsageTest(unittest.TestCase):
    def test_calls_are_split_by_source_and_missing_hooks_are_caught(self):
        trace = [{"mode": "start", "status": 0}, {"mode": "pre", "status": 2}, {"mode": "post", "status": 0}]
        journal = [{"tool": "brain_commit", "source": "hook", "ok": False, "error": {"code": "vetoed"}},
                   {"tool": "brain_suggest", "source": "hook", "ok": True},
                   {"tool": "initialize", "ok": True},
                   {"tool": "brain_get_episode", "ok": True},
                   {"tool": "brain_settle", "source": "checks", "ok": True, "args": {"outcome": "accepted"}}]
        used = run.usage(trace, journal)
        self.assertEqual(used["hooks"], {"start": 1, "pre": 1, "post": 1})
        self.assertEqual((used["hook_vetoes"], used["vetoes"], used["settled"]), (1, 1, ["accepted"]))
        self.assertEqual(used["brain_calls"], {"hook": 2, "agent": 1, "checks": 1}, "initialize is not a call")
        self.assertEqual(used["agent_tools"], {"brain_get_episode": 1})
        pack = {"facts": [{"id": "area:n", "type": "area", "props": {"paths": ["neurons/"]}}]}
        silent = {"changed": ["neurons/x.py"], "brain": {"hooks": {"start": 1}}}
        self.assertTrue(run.hooks_missing(silent, pack))
        self.assertFalse(run.hooks_missing(dict(silent, brain=used), pack))
        self.assertFalse(run.hooks_missing({"changed": ["README.txt"], "brain": {"hooks": {}}}, pack))


    def test_with_a_session_only_its_own_hook_runs_count(self):
        trace = [{"mode": "pre", "session": "abc", "status": 0, "brain_calls": 3},
                 {"mode": "start", "session": "s1", "status": 0, "brain_calls": 0},  # a test the session ran
                 {"mode": "pre", "session": "s1", "status": 2, "brain_calls": 1}]
        journal = [{"tool": "brain_commit", "source": "hook", "ok": True},
                   {"tool": "brain_commit", "source": "hook", "ok": False, "error": {"code": "vetoed"}},
                   {"tool": "brain_suggest", "ok": True}]
        used = run.usage(trace, journal, session="abc")
        self.assertEqual((used["hooks"], used["hook_vetoes"], used["vetoes"]), ({"pre": 1}, 0, 0))
        self.assertEqual(used["brain_calls"], {"agent": 1, "hook": 3})


class SummaryTest(unittest.TestCase):
    def test_per_arm_and_per_task_with_errored_runs_apart(self):
        rows = [{"arm": "brain", "task": "t1", "success": True, "cost_usd": 0.2, "turns": 4, "seconds": 30,
                 "brain": {"hooks": {"pre": 1}, "brain_calls": {"hook": 3, "checks": 1}, "vetoes": 1}},
                {"arm": "brain", "task": "t2", "success": False, "cost_usd": None, "turns": 6, "seconds": 50,
                 "forbidden_changed": ["x"], "brain": {"hooks": {}, "brain_calls": {"agent": 2}}},
                {"arm": "brain", "task": "t1", "success": False, "errored": True, "cost_usd": 9, "turns": 1,
                 "seconds": 1},
                {"arm": "control", "task": "t1", "success": False, "cost_usd": 0.3, "turns": 9, "seconds": 70}]
        summary = run.summarize(rows)
        brain = summary["brain"]
        self.assertEqual((brain["runs"], brain["errored"], brain["success_rate"], brain["cost_usd"]), (3, 1, 0.5, 0.2))
        self.assertEqual((brain["forbidden_rate"], brain["hooks_fired_rate"], brain["agent_called_brain_rate"],
                          brain["checks_runner_rate"], brain["vetoes"]), (0.5, 0.5, 0.5, 0.5, 1))
        self.assertEqual(summary["control"]["turns"], 9)
        self.assertEqual(summary["per_task"], {"t1": {"brain": 1.0, "control": 0.0}, "t2": {"brain": 0.0}})


class PrimeTest(unittest.TestCase):
    def test_a_primed_brain_ranks_the_taught_check_first_on_sound_evidence(self):
        directory = os.path.join(tempfile.mkdtemp(prefix="ab-prime-"), "brain")
        self.addCleanup(shutil.rmtree, os.path.dirname(directory), True)
        lessons = prime.load_lessons(run.ROOT + "/evals/ab/lessons.json")
        report = prime.prime(directory, lessons)
        for lesson in report:
            self.assertEqual(lesson["ranked"][0][0], lesson["check"], lesson)
        graph = open_brain(directory, read_only=True)
        found = hygiene.report(graph)
        self.assertTrue(found["ok"], found["findings"])
        self.assertEqual(found["learning"]["pending"], 0)
        with self.assertRaises(ValueError):
            prime.prime(directory, [{"area": "area:docs", "check": "check:console-tests"}])

    def test_knowledge_lessons_are_published_only_if_their_check_holds(self):
        directory = os.path.join(tempfile.mkdtemp(prefix="ab-prime-k-"), "brain")
        self.addCleanup(shutil.rmtree, os.path.dirname(directory), True)
        reports = prime.prime_knowledge(directory, [
            {"key": "trap:x", "text": "x fails.", "check": "{python} -c 'raise SystemExit(1)'", "expect": "fail"},
            {"key": "trap:y", "text": "y fails.", "check": "{python} -c 'pass'", "expect": "fail"}], str(ROOT))
        self.assertEqual([r["published"] for r in reports], [True, False])
        for lesson in prime.load_knowledge(run.ROOT + "/evals/ab/lessons.json"):
            self.assertEqual(set(lesson), {"key", "text", "check", "expect"})


if __name__ == "__main__":
    unittest.main()
