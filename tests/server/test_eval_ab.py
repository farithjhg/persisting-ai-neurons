"""The A/B harness's control arm keeps every hook but the repo brain's, and its summary is per arm."""

import json
import unittest
from pathlib import Path

from evals.ab import run

ROOT = Path(__file__).resolve().parents[2]


class AbHarnessTest(unittest.TestCase):
    def test_the_control_arm_drops_only_the_brain_hooks(self):
        settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        control = run.without_brain_hooks(settings)
        self.assertNotIn("examples.repo_brain.hook", json.dumps(control))
        self.assertIn("gate.sh", json.dumps(control["hooks"]["Stop"]))
        self.assertIn("resume.sh", json.dumps(control["hooks"]["SessionStart"]))
        self.assertEqual(control["permissions"], settings["permissions"])

    def test_the_summary_and_the_plan_only_default(self):
        rows = [{"arm": "brain", "success": True, "cost_usd": 0.2, "turns": 4, "seconds": 30},
                {"arm": "brain", "success": False, "cost_usd": None, "turns": 6, "seconds": 50},
                {"arm": "control", "success": False, "cost_usd": 0.3, "turns": 9, "seconds": 70}]
        summary = run.summarize(rows)
        self.assertEqual((summary["brain"]["success_rate"], summary["brain"]["cost_usd"], summary["control"]["turns"]),
                         (0.5, 0.2, 9))
        self.assertTrue(all("id" in t and "prompt" in t and "verify" in t for t in run.load(run.ROOT + "/evals/ab/tasks.jsonl")))
        self.assertEqual(run.main(["--repeats", "1"]), 0)


if __name__ == "__main__":
    unittest.main()
