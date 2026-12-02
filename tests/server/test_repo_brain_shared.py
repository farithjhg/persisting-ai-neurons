"""One repo brain for every session: the shared MCP backend (the lock held per call), the brain's location in the Git
directory all worktrees share, the finer neurons areas, and the edit hook that opens, commits and vetoes on its own."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from neurons import open_brain
from neurons.mcp import McpServer, McpToolError, SharedBackend

from examples.repo_brain import hook
from examples.repo_brain.location import shared_brain
from examples.repo_brain.seed import load_pack, seed

ROOT = Path(__file__).resolve().parents[2]


def env(**extra):
    return dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])),
                **extra)


def call(server, name, arguments=None):
    reply = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": name, "arguments": arguments or {}}})["result"]
    return reply["isError"], reply["structuredContent"]


class Temp(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="repo-brain-shared-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.brain = os.path.join(self.root, "brain")


class SharedBackendTest(Temp):
    def test_two_servers_take_turns_on_one_brain(self):
        a = McpServer(SharedBackend(self.brain, "repo-brain", prepare=seed))
        b = McpServer(SharedBackend(self.brain, "repo-brain", prepare=seed))
        _, ep = call(a, "brain_open_episode", {"kind": "session"})
        self.assertFalse(call(b, "brain_commit", {"episode": ep["id"], "item": "area:docs"})[0])
        _, seen = call(a, "brain_get_episode", {"episode": ep["id"]})
        self.assertEqual([c["item"] for c in seen["commitments"]], ["area:docs"])
        g = open_brain(self.brain)  # nothing is left holding the lock between calls
        g.log.close()

    def test_a_held_brain_answers_busy_after_the_wait(self):
        held = open_brain(self.brain)
        self.addCleanup(held.log.close)
        backend = SharedBackend(self.brain, "x", wait=0.05)
        with self.assertRaises(McpToolError) as busy:
            backend.call("brain_status", {})
        self.assertEqual(busy.exception.code, "busy")

    def test_a_long_log_is_compacted_after_a_call(self):
        backend = SharedBackend(self.brain, "x", prepare=seed, compact_at=10)
        backend.call("brain_status", {})
        self.assertTrue(os.path.exists(os.path.join(self.brain, "snapshot.json")))
        self.assertEqual(Path(self.brain, "events.jsonl").read_text(), "")

    def test_two_processes_serve_one_brain_at_once(self):
        def start():
            return subprocess.Popen([sys.executable, "-m", "examples.repo_brain.mcp"], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT,
                                    env=env(NEURONS_REPO_BRAIN=self.brain))

        def ask(proc, tool, arguments, id):
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": id, "method": "tools/call",
                                         "params": {"name": tool, "arguments": arguments}}) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())["result"]

        first, second = start(), start()
        try:
            opened = ask(first, "brain_open_episode", {"kind": "session"}, 1)
            self.assertFalse(opened["isError"], opened)
            committed = ask(second, "brain_commit", {"episode": opened["structuredContent"]["id"], "item": "area:docs"}, 1)
            self.assertFalse(committed["isError"], committed)
        finally:
            for proc in (first, second):
                proc.stdin.close()
                proc.wait(timeout=30)
                proc.stdout.close()
                proc.stderr.close()
        self.assertTrue(Path(self.brain, "interactions.jsonl").exists(), "the shared brain journals by default")


class LocationTest(Temp):
    def git(self, *args, cwd):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                       env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                                GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid"))

    def test_every_worktree_finds_the_same_brain_inside_the_git_directory(self):
        main = os.path.join(self.root, "repo")
        os.makedirs(main)
        self.git("init", "-q", cwd=main)
        self.git("commit", "-q", "--allow-empty", "-m", "x", cwd=main)
        other = os.path.join(self.root, "other")
        self.git("worktree", "add", "-q", other, cwd=main)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NEURONS_REPO_BRAIN", None)
            here, there = shared_brain(main), shared_brain(other)
        self.assertEqual(here, there)
        self.assertEqual(os.path.realpath(here), os.path.realpath(os.path.join(main, ".git", "neurons", "repo-brain")))

    def test_the_environment_and_a_directory_outside_git(self):
        with mock.patch.dict(os.environ, {"NEURONS_REPO_BRAIN": self.brain}):
            self.assertEqual(shared_brain(), self.brain)
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": self.root}):
            os.environ.pop("NEURONS_REPO_BRAIN", None)
            self.assertEqual(shared_brain(self.root), os.path.join(self.root, ".neurons", "repo-brain"))


class FinerAreasTest(unittest.TestCase):
    def test_the_servers_and_the_storage_have_their_own_areas_and_checks(self):
        pack = load_pack()
        self.assertEqual(hook.area_for("neurons/mcp.py", pack), "area:neurons-api")
        self.assertEqual(hook.area_for("neurons/store.py", pack), "area:neurons-store")
        self.assertEqual(hook.area_for("neurons/trust.py", pack), "area:neurons")
        self.assertEqual(hook.area_for("README.md", pack), "area:docs")
        self.assertEqual(hook.area_for("docs/x.md", pack), "area:docs")
        self.assertEqual(hook.area_for(".harness/active", pack), "area:harness-gate")
        self.assertEqual(hook.area_for(".claude/settings.json", pack), "area:wiring")
        self.assertIsNone(hook.area_for("neurons", pack))
        priors = {(s["src"], s["dst"]): s["weight"] for s in pack["synapses"] if s["rel"] == "verified_by"}
        api = {dst: w for (src, dst), w in priors.items() if src == "area:neurons-api"}
        self.assertEqual(max(api, key=api.get), "check:server-tests")


class HookTest(Temp):
    def run_hook(self, mode, tool="Edit", path="docs/x.md", session="s-1"):
        event = {"session_id": session, "tool_name": tool, "tool_input": {"file_path": path}, "cwd": str(ROOT)}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"NEURONS_REPO_BRAIN": self.brain, "CLAUDE_PROJECT_DIR": str(ROOT)}), \
                mock.patch.object(sys, "stdin", io.StringIO(json.dumps(event))), redirect_stdout(out), redirect_stderr(err):
            status = hook.main([mode])
        return status, out.getvalue(), err.getvalue()

    def journal(self):
        return [json.loads(line) for line in Path(self.brain, "interactions.jsonl").read_text().splitlines()]

    def test_an_edit_opens_the_session_episode_and_commits_its_area_once(self):
        self.assertEqual(self.run_hook("pre")[0], 0)
        self.assertEqual(self.run_hook("pre", path="docs/y.md")[0], 0)  # same area: no brain call
        self.assertEqual(self.run_hook("pre", path=str(ROOT / "neurons" / "mcp.py"))[0], 0)  # absolute path
        self.assertEqual([(e["tool"], (e.get("args") or {}).get("item")) for e in self.journal()],
                         [("brain_list_episodes", None), ("brain_open_episode", None),
                          ("brain_commit", "area:docs"), ("brain_commit", "area:neurons-api")])
        self.assertEqual(self.journal()[1]["result"]["kind"], "session")

    def test_a_vetoed_area_blocks_the_edit_with_the_brains_reason(self):
        status, _, err = self.run_hook("pre", path=".harness/active")
        self.assertEqual(status, 2)
        self.assertIn("constraint:human-only", err)
        status, _, err = self.run_hook("pre", path=".harness/.approved", session="s-2")
        self.assertEqual(status, 2, "in every session")

    def test_a_must_not_change_record_blocks_that_area(self):
        self.run_hook("pre")
        episode = json.loads(Path(self.brain, "sessions", "s-1.json").read_text())["episode"]
        server = McpServer(SharedBackend(self.brain, "repo-brain"))
        call(server, "brain_record", {"episode": episode, "kind": "must_not_change", "mentions": ["scope:apps"]})
        status, _, err = self.run_hook("pre", path="apps/main.mjs")
        self.assertEqual(status, 2)
        self.assertIn("constraint:task-scope", err)

    def test_files_in_no_area_other_tools_and_bad_input_pass_untouched(self):
        for kwargs in ({"path": "notes.txt"}, {"path": "/etc/hosts"}, {"tool": "Read"},
                       {"session": "../escape"}):
            self.assertEqual(self.run_hook("pre", **kwargs)[0], 0, kwargs)
        self.assertFalse(os.path.exists(self.brain), "nothing touched the brain")
        with mock.patch.object(sys, "stdin", io.StringIO("not json")), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(hook.main(["pre"]), 0)
        self.assertIn("not checked", err.getvalue())

    def test_a_busy_brain_never_blocks_an_edit(self):
        self.run_hook("pre")
        held = open_brain(self.brain)
        self.addCleanup(held.log.close)
        with mock.patch.object(hook, "WAIT", 0.05):
            status, _, err = self.run_hook("pre", path="tests/x.py")
        self.assertEqual(status, 0)
        self.assertIn("busy", err)

    def test_the_agent_is_told_its_episode_once_and_the_session_end_closes_it(self):
        self.run_hook("pre")
        _, first, _ = self.run_hook("post")
        context = json.loads(first)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("session:0001", context)
        self.assertEqual(self.run_hook("post")[1], "")
        self.assertEqual(self.run_hook("end")[0], 0)
        self.assertFalse(Path(self.brain, "sessions", "s-1.json").exists())
        closed = self.journal()[-1]
        self.assertEqual((closed["tool"], closed["args"]["outcome"]), ("brain_close_episode", "ended"))
        self.assertEqual(self.run_hook("pre")[0], 0)  # a new edit in that session opens a new episode
        self.assertEqual(self.journal()[-1]["episode"], "session:0002")

    def test_the_state_file_is_owner_only(self):
        self.run_hook("pre")
        self.assertEqual(os.stat(Path(self.brain, "sessions", "s-1.json")).st_mode & 0o077, 0)
        self.assertEqual(os.stat(Path(self.brain, "sessions")).st_mode & 0o077, 0)


class BashTest(Temp):
    """Files a shell command changed are committed to their areas; a vetoed one is reported to revert."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.root, "repo")
        for path in ("docs/a.md", "apps/main.mjs", ".harness/PLAN.md", "notes.txt"):
            os.makedirs(os.path.dirname(os.path.join(self.repo, path)) or self.repo, exist_ok=True)
            Path(self.repo, path).write_text("v1\n")
        git = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@example.invalid")
        for args in (("init", "-q"), ("add", "."), ("commit", "-q", "-m", "base")):
            subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, env=git)

    def run_hook(self, mode, session="b-1"):
        event = {"session_id": session, "tool_name": "Bash", "tool_input": {"command": "..."}, "cwd": self.repo}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"NEURONS_REPO_BRAIN": self.brain, "CLAUDE_PROJECT_DIR": self.repo}), \
                mock.patch.object(sys, "stdin", io.StringIO(json.dumps(event))), redirect_stdout(out), redirect_stderr(err):
            status = hook.main([mode])
        return status, err.getvalue()

    def commits(self):
        journal = Path(self.brain, "interactions.jsonl")
        lines = journal.read_text().splitlines() if journal.exists() else []
        return [(json.loads(x).get("args") or {}).get("item") for x in lines if '"brain_commit"' in x]

    def test_a_changed_file_commits_its_area_and_one_changed_before_the_session_does_not(self):
        Path(self.repo, "apps/main.mjs").write_text("changed before the session\n")
        self.run_hook("start")
        Path(self.repo, "docs/a.md").write_text("by sed\n")
        Path(self.repo, "docs/new.md").write_text("by a script\n")
        self.assertEqual(self.run_hook("bash"), (0, ""))
        self.assertEqual(self.commits(), ["area:docs"])
        self.assertEqual(self.run_hook("bash"), (0, ""), "nothing new")
        self.assertEqual(self.commits(), ["area:docs"])

    def test_a_vetoed_area_changed_by_a_command_is_reported_to_revert(self):
        self.run_hook("start")
        Path(self.repo, "docs/a.md").write_text("x\n")
        self.run_hook("bash")
        episode = json.loads(Path(self.brain, "sessions", "b-1.json").read_text())["episode"]
        call(McpServer(SharedBackend(self.brain, "repo-brain")), "brain_record",
             {"episode": episode, "kind": "must_not_change", "mentions": ["scope:apps"]})
        Path(self.repo, "apps/main.mjs").write_text("changed by a command\n")
        Path(self.repo, "notes.txt").write_text("in no area\n")
        status, err = self.run_hook("bash")
        self.assertEqual(status, 2)
        self.assertIn("apps/main.mjs (area:apps)", err)
        self.assertIn("constraint:task-scope", err)
        self.assertNotIn("notes.txt", err)

    def test_without_a_start_the_first_command_only_takes_note(self):
        Path(self.repo, "docs/a.md").write_text("x\n")
        self.assertEqual(self.run_hook("bash"), (0, ""))
        self.assertEqual(self.commits(), [])
        Path(self.repo, "docs/a.md").write_text("y\n")
        self.run_hook("bash")
        self.assertEqual(self.commits(), ["area:docs"])

    def ignore_the_gate(self):
        """The gate files are gitignored, as in this repository, so ``git status`` never shows them."""
        Path(self.repo, ".gitignore").write_text(".harness/active\n.harness/.approved\n")

    def test_an_ignored_gate_file_a_command_creates_is_reported_to_revert(self):
        self.ignore_the_gate()
        self.run_hook("start")
        self.run_hook("bash-pre")
        Path(self.repo, ".harness/active").write_text("")  # touch .harness/active
        status, err = self.run_hook("bash")
        self.assertEqual(status, 2, err)
        self.assertIn(".harness/active (area:harness-gate)", err)
        self.assertIn("constraint:human-only", err)

    def test_a_gate_file_the_human_creates_between_commands_is_not_blamed_on_the_next_one(self):
        self.ignore_the_gate()
        self.run_hook("start")
        self.run_hook("bash-pre")
        self.assertEqual(self.run_hook("bash"), (0, ""))
        Path(self.repo, ".harness/active").write_text("")  # the human runs approve.sh in their own terminal
        Path(self.repo, ".harness/.approved").write_text("abc\n")
        self.run_hook("bash-pre")
        Path(self.repo, "docs/a.md").write_text("by the next command\n")
        self.assertEqual(self.run_hook("bash"), (0, ""))
        self.assertEqual(self.commits(), ["area:docs"])

    def test_without_a_snapshot_before_the_command_an_ignored_file_is_not_judged(self):
        self.ignore_the_gate()
        self.run_hook("start")
        Path(self.repo, ".harness/active").write_text("")
        self.assertEqual(self.run_hook("bash"), (0, ""), "no bash-pre ran (an older settings.json): no guess")


class DoctorTest(Temp):
    def diagnose(self):
        from examples.repo_brain import doctor
        with mock.patch.dict(os.environ, {"NEURONS_REPO_BRAIN": self.brain}):
            return {r["check"]: r for r in doctor.diagnose(str(ROOT))}

    def test_a_healthy_brain_and_this_checkouts_wiring(self):
        McpServer(SharedBackend(self.brain, "repo-brain", prepare=seed)).handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "brain_status", "arguments": {}}})
        found = self.diagnose()
        for name in ("python", "brain integrity", "brain lock", "pack version", "hooks", "mcp server"):
            self.assertEqual(found[name]["status"], "ok", found[name])

    def test_a_damaged_brain_fails_with_the_fix(self):
        os.makedirs(self.brain)
        Path(self.brain, "events.jsonl").write_text('{"op": "node", "id": "x"\n')
        found = self.diagnose()
        self.assertEqual(found["brain integrity"]["status"], "fail")
        self.assertIn("neurons.maintain repair", found["brain integrity"]["fix"])

    def test_a_gate_that_does_not_see_every_tool_fails(self):
        from examples.repo_brain import doctor
        root = os.path.join(self.root, "checkout")
        os.makedirs(os.path.join(root, ".claude"))
        settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        settings["hooks"]["PreToolUse"][0]["matcher"] = "Edit"
        Path(root, ".claude", "settings.json").write_text(json.dumps(settings))
        with mock.patch.dict(os.environ, {"NEURONS_REPO_BRAIN": self.brain}):
            found = {r["check"]: r for r in doctor.diagnose(root)}
        self.assertEqual(found["hooks"]["status"], "fail")
        self.assertIn("gate on PreToolUse for every tool", found["hooks"]["detail"])


class SettingsTest(unittest.TestCase):
    def test_every_tool_call_goes_through_the_gate_and_the_session_is_hooked(self):
        hooks = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))["hooks"]
        command = lambda entry: entry["hooks"][0]["command"]
        for event, mode in (("PreToolUse", "gate"), ("PostToolUse", "observe"), ("PostToolUseFailure", "observe")):
            self.assertEqual([(e["matcher"], command(e).rsplit(" ", 1)[1]) for e in hooks[event]], [("*", mode)], event)
        self.assertTrue(any(command(e).endswith("hook start") and "matcher" not in e for e in hooks["SessionStart"]))
        self.assertTrue(hooks["SessionEnd"][0]["hooks"][0]["command"].endswith("examples.repo_brain.hook end"))
        self.assertIn("Stop", hooks, "the harness gate hook is kept")


if __name__ == "__main__":
    unittest.main()
