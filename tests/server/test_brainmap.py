"""The Brain map's data (``python -m neurons.maintain map``): every neuron and synapse with learned weights as they
rank now, each session with what it committed and what its suggestions taught, and the lessons the brain keeps, read
without writing anything."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from examples.repo_brain import learn
from examples.repo_brain.hook import Brain, checks_for
from examples.repo_brain.seed import load_pack

ROOT = Path(__file__).resolve().parents[2]


class BrainMapTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="brain-map-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.brain = os.path.join(self.root, "brain")

    def map(self):
        done = subprocess.run([sys.executable, "-m", "neurons.maintain", "map", "--brain", self.brain],
                              capture_output=True, text=True, cwd=ROOT, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_session_its_learning_and_a_lesson_are_on_the_map(self):
        brain = Brain(self.brain)
        _, opened = brain.call("brain_open_episode", {"kind": "session", "context": {"session": "map"}})
        episode = opened["id"]
        brain.call("brain_commit", {"episode": episode, "item": "area:apps"})
        _, found = brain.call("brain_suggest", {"episode": episode, "need": "checks", "for": "area:apps",
                                                 "candidates": checks_for("area:apps", load_pack())})
        brain.call("brain_settle", {"episode": episode, "suggestion": found["suggestion"], "outcome": "accepted"})
        brain.call("brain_close_episode", {"episode": episode, "outcome": "done"})
        learn.propose("trap:map", "A lesson the map shows.", "true", "pass", str(ROOT), self.brain, record=False)
        before = {name: Path(self.brain, name).stat().st_mtime_ns for name in os.listdir(self.brain)}

        snapshot = self.map()
        nodes = {n["id"]: n for n in snapshot["nodes"]}
        self.assertEqual(nodes["area:apps"]["layer"], "fact")
        self.assertEqual((nodes[episode]["type"], nodes[episode]["status"], nodes[episode]["outcome"]),
                         ("episode", "closed", "done"))
        [lesson] = [n for n in snapshot["nodes"] if n["type"] == "lesson"]
        self.assertEqual((lesson["label"], lesson["state"], lesson["text"]), ("trap:map", "published", "A lesson the map shows."))
        self.assertFalse({"knowledge_registry", "episode_counter"} & {n["type"] for n in snapshot["nodes"]}, "no bookkeeping")
        rels = {(e["src"], e["rel"], e["dst"]) for e in snapshot["edges"]}
        winner = found["winner"]["item"]
        self.assertIn((episode, "committed", "area:apps"), rels)
        [suggested] = [e for e in snapshot["edges"] if e["rel"] == "suggested"]
        self.assertEqual((suggested["src"], suggested["dst"], suggested["outcome"]), (episode, winner, "accepted"))
        [learned] = [e for e in snapshot["edges"] if e["layer"] == "learned"]
        self.assertEqual((learned["src"], learned["dst"]), ("area:apps", winner))
        self.assertGreater(learned["effective"], 0)
        self.assertEqual(learned["evidence"], {"+": 1, "-": 0})
        self.assertEqual(snapshot["stats"]["learned"], 1)
        self.assertEqual(snapshot["stats"]["lessons"], 1)
        after = {name: Path(self.brain, name).stat().st_mtime_ns for name in os.listdir(self.brain)}
        self.assertEqual(before, after, "reading the map writes nothing")


if __name__ == "__main__":
    unittest.main()
