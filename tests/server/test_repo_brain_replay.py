"""Replay before promoting a pack change: the journal replayed under the current and the candidate pack shows every
commit and suggestion whose outcome the change would flip, and nothing else."""

import copy
import json
import os
import shutil
import tempfile
import unittest

from examples.repo_brain import replay
from examples.repo_brain.hook import Brain, checks_for
from examples.repo_brain.seed import load_pack


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="repo-brain-replay-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.brain_dir = os.path.join(self.root, "brain")
        self.pack = load_pack()
        brain = Brain(self.brain_dir)
        for _ in range(2):  # two sessions: edit docs and neurons, try the gate, settle the suggestion
            _, ep = brain.call("brain_open_episode", {"kind": "session", "context": {"session": "x"}})
            ep = ep["id"]
            brain.call("brain_commit", {"episode": ep, "item": "area:docs"})
            brain.call("brain_commit", {"episode": ep, "item": "area:neurons"})
            brain.call("brain_commit", {"episode": ep, "item": "area:harness-gate"})
            _, found = brain.call("brain_suggest", {"episode": ep, "need": "checks", "for": "area:neurons",
                                                    "candidates": checks_for("area:neurons", self.pack)})
            brain.call("brain_settle", {"episode": ep, "suggestion": found["suggestion"], "outcome": "accepted"})
            brain.call("brain_close_episode", {"episode": ep, "outcome": "ended"})
        self.journal = os.path.join(self.brain_dir, "interactions.jsonl")

    def rows(self):
        return replay.read_journal(self.journal)

    def test_the_same_pack_changes_nothing_and_reproduces_the_journal(self):
        report = replay.replay(self.rows(), self.pack, self.pack)
        self.assertEqual((report["changed"], report["unreproduced"], report["diverged_settles"]), (0, 0, 0))
        self.assertEqual(report["replayed"], report["journal_calls"])

    def test_a_new_guard_shows_the_commits_it_would_have_vetoed(self):
        candidate = copy.deepcopy(self.pack)
        candidate["synapses"].append({"src": "area:docs", "rel": "guarded_as", "dst": "guard:human-only"})
        report = replay.replay(self.rows(), self.pack, candidate)
        self.assertEqual([(c["tool"], c["subject"], c["before"], c["after"]) for c in report["changes"]],
                         [("brain_commit", "area:docs", "committed", "vetoed")] * 2)

    def test_a_moved_prior_shows_the_new_winner_and_its_settle_lapses(self):
        candidate = copy.deepcopy(self.pack)
        for s in candidate["synapses"]:
            if (s["src"], s["rel"], s["dst"]) == ("area:neurons", "verified_by", "check:console-tests"):
                s["weight"] = 0.9
        report = replay.replay(self.rows(), self.pack, candidate)
        self.assertEqual([(c["subject"], c["before"], c["after"]) for c in report["changes"]],
                         [("area:neurons", "check:brain-tests", "check:console-tests")] * 2)
        self.assertEqual(report["diverged_settles"], 2, "an outcome seen for one check never teaches another")

    def test_a_journal_that_starts_mid_episode_still_replays(self):
        rows = [r for r in self.rows() if r["tool"] != "brain_open_episode"]
        report = replay.replay(rows, self.pack, self.pack)
        self.assertEqual((report["changed"], report["unreproduced"]), (0, 0))
        self.assertEqual(report["replayed"], len(rows))

    def test_the_cli_gate(self):
        candidate = copy.deepcopy(self.pack)
        candidate["synapses"].append({"src": "area:docs", "rel": "guarded_as", "dst": "guard:human-only"})
        path = os.path.join(self.root, "candidate.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(candidate, f)
        self.assertEqual(replay.main(["--journal", self.journal, "--pack", path, "--fail-on-change"]), 1)
        self.assertEqual(replay.main(["--journal", self.journal, "--pack", path]), 0)
        self.assertEqual(replay.main(["--journal", self.journal, "--fail-on-change"]), 0, "the working pack is HEAD's")
        self.assertEqual(replay.main(["--journal", self.journal, "--base", "no-such-ref"]), 2)


if __name__ == "__main__":
    unittest.main()
