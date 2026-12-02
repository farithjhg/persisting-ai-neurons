"""Hygiene: each kind of unsound knowledge, planted in a small brain, is found; a sound brain has no findings; the
report changes nothing."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from neurons import EpisodeBrain, declare_constraint, hygiene, open_brain
from neurons.graph import FACT, LEARNED

ROOT = Path(__file__).resolve().parents[2]
DAY = 86400.0


class HygieneTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-hygiene-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = [1_800_000_000.0]
        self.g = open_brain(self.dir, durable=False, clock=lambda: self.now[0])
        self.addCleanup(self.g.log.close)
        for nid, kind in (("area:a", "area"), ("check:x", "check"), ("check:y", "check"), ("scope:a", "scope")):
            self.g.add_node(nid, kind, FACT)
        self.g.add_edge("area:a", "verified_by", "check:x", FACT, weight=0.6)
        self.g.add_edge("area:a", "verified_by", "check:y", FACT, weight=0.4)
        self.g.add_edge("area:a", "in_scope", "scope:a", FACT)
        declare_constraint(self.g, "constraint:c", paths=[["in_scope"]], record="must_not_change")
        self.brain = EpisodeBrain(self.g)

    def kinds(self):
        return sorted(f["kind"] for f in hygiene.report(self.g)["findings"])

    def episode(self, outcome=None, check="check:x"):
        ep = self.brain.open_episode("task")
        sug = self.brain.suggest(ep, "checks", [{"item": "check:x", "prior": 0.6}, {"item": "check:y", "prior": 0.4}],
                                 for_item="area:a")
        if outcome:
            self.brain.settle(ep, sug["suggestion"], outcome)
        self.brain.close_episode(ep, "complete")

    def test_a_sound_brain_has_no_findings_and_nothing_is_written(self):
        self.episode("accepted")
        before = Path(self.dir, "events.jsonl").read_bytes()
        found = hygiene.report(self.g)
        self.assertEqual((found["ok"], found["findings"]), (True, []))
        self.assertEqual(found["learning"]["accepted"], 1)
        self.assertEqual(Path(self.dir, "events.jsonl").read_bytes(), before)

    def test_learning_starved(self):
        for _ in range(9):
            self.episode()
        self.assertEqual(self.kinds(), [], "too few suggestions to judge")
        self.episode()
        self.assertEqual(self.kinds(), ["learning_starved"])
        self.episode("accepted")
        self.episode("rejected")
        found = hygiene.report(self.g)
        self.assertEqual(found["learning"]["taught_share"], round(2 / 12, 3))
        self.assertEqual([f["kind"] for f in found["findings"]], ["learning_starved"])
        self.episode("accepted")
        self.episode("accepted")  # 4 of 14 taught: above the bar
        self.assertNotIn("learning_starved", self.kinds())

    def test_a_ranking_flipped_on_thin_evidence(self):
        self.g.reinforce("area:a", "verified_by", "check:y", 0.5, episode="ep:1")
        [flip] = hygiene.report(self.g)["findings"]
        self.assertEqual((flip["kind"], flip["evidence"]["fact_first"], flip["evidence"]["learned_first"]),
                         ("thin_evidence_flip", "check:x", "check:y"))
        for n in range(2, 6):  # five distinct episodes: no longer thin
            self.g.reinforce("area:a", "verified_by", "check:y", 0.05, episode=f"ep:{n}")
        self.assertNotIn("thin_evidence_flip", self.kinds())

    def test_a_flip_that_survives_without_its_thin_evidence_is_sound(self):
        for n in range(1, 6):  # check:y taught by five episodes: enough alone to put it first
            self.g.reinforce("area:a", "verified_by", "check:y", 0.1, episode=f"ep:{n}")
        self.g.reinforce("area:a", "verified_by", "check:x", -0.3, episode="ep:6")  # a thin demotion on top
        self.assertNotIn("thin_evidence_flip", self.kinds())
        self.g.reinforce("area:a", "verified_by", "check:y", -0.45, episode="ep:7")  # now y needs x's thin demotion
        self.assertIn("thin_evidence_flip", self.kinds())

    def test_a_contested_lesson(self):
        for n, delta in ((1, 0.5), (2, 0.5), (3, -0.3), (4, -0.3)):
            self.g.reinforce("area:a", "verified_by", "check:x", delta, episode=f"ep:{n}")
        self.assertIn("contested", self.kinds())

    def test_a_faded_weight_a_stale_episode_and_an_orphan(self):
        self.g.reinforce("area:a", "verified_by", "check:x", 0.1, episode="ep:1")
        self.brain.open_episode("task")  # never closed
        self.g.add_node("check:unused", "check", FACT)
        self.now[0] += 400 * DAY
        found = {f["kind"]: f for f in hygiene.report(self.g)["findings"]}
        self.assertEqual(set(found), {"faded", "stale_episode", "orphan"})
        self.assertEqual(found["orphan"]["subject"], "check:unused")
        self.assertEqual(found["faded"]["severity"], "info")
        self.assertFalse(hygiene.report(self.g)["ok"], "a stale episode needs attention")

    def lesson(self, key, revision, publish_for_days=None, subject="repo"):
        from neurons.knowledge import KnowledgeBrain
        knowledge = KnowledgeBrain(self.g)
        value = {"text": f"{key} holds.", "check": "true", "expect": "pass"}
        event = {"event_id": f"{key}-{revision}", "source": {"id": "test", "revision": revision},
                 "observed_at": self.now[0] - 1, "claim": {"key": key, "kind": "fact", "value": value}}
        item = knowledge.observe(event, subject=subject)
        if publish_for_days is not None:
            knowledge.publish(item["id"], valid_until=self.now[0] + publish_for_days * DAY)
        return item["id"]

    def test_lessons_stale_and_unproven(self):
        self.episode("accepted")
        fresh = self.lesson("verify:fresh", "abc1234", 30)
        self.lesson("verify:moved", "0ld0000", 30)
        soon = self.lesson("trap:expiring", "abc1234", 3)
        self.lesson("known-failure:never", "abc1234")
        self.lesson("other:subject", "0ld0000", 1, subject="tenant-a")  # not a repo lesson: not judged
        before = Path(self.dir, "events.jsonl").read_bytes()
        found = hygiene.report(self.g, head="abc1234")
        by_key = {lesson["key"]: lesson for lesson in found["lessons"]}
        self.assertEqual(set(by_key), {"verify:fresh", "verify:moved", "trap:expiring", "known-failure:never"})
        self.assertEqual((by_key["verify:fresh"]["state"], by_key["verify:fresh"]["stale"], by_key["verify:fresh"]["id"]),
                         ("published", [], fresh))
        self.assertEqual(by_key["verify:moved"]["stale"], ["moved"])
        self.assertEqual((by_key["trap:expiring"]["stale"], by_key["trap:expiring"]["id"]), (["expiring"], soon))
        self.assertEqual(by_key["known-failure:never"]["state"], "candidate")
        self.assertEqual(by_key["verify:fresh"]["text"], "verify:fresh holds.")
        kinds = sorted((f["kind"], f["subject"], f["severity"]) for f in found["findings"])
        self.assertEqual(kinds, [("stale_lesson", "trap:expiring", "warn"), ("stale_lesson", "verify:moved", "info"),
                                 ("unproven_candidate", "known-failure:never", "info")])
        self.assertFalse(found["ok"], "a lesson about to expire needs attention")
        self.assertEqual(Path(self.dir, "events.jsonl").read_bytes(), before, "the report writes nothing")
        self.assertNotIn("verify:moved", [f["subject"] for f in hygiene.report(self.g)["findings"]],
                         "without a head, a commit is not judged")
        self.now[0] += 10 * DAY
        expired = {l["key"]: l for l in hygiene.report(self.g, head="abc1234")["lessons"]}["trap:expiring"]
        self.assertEqual((expired["state"], expired["stale"]), ("expired", ["expired"]))

    def test_the_cli(self):
        for _ in range(10):
            self.episode()
        self.g.log.close()
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        run = lambda *a: subprocess.run([sys.executable, "-m", "neurons.maintain", *a, "--brain", self.dir],
                                        capture_output=True, text=True, cwd=ROOT, env=env, timeout=60)
        found = run("hygiene")
        self.assertEqual(found.returncode, 1, found.stderr)
        self.assertEqual(json.loads(found.stdout)["findings"][0]["kind"], "learning_starved")
        inspected = json.loads(run("inspect", "--hygiene").stdout)
        self.assertEqual(inspected["hygiene"]["learning"]["lapsed"], 10)
        self.assertNotIn("hygiene", json.loads(run("inspect").stdout))
        self.assertEqual(json.loads(run("inspect", "--hygiene", "--head", "abc").stdout)["hygiene"]["lessons"], [])


if __name__ == "__main__":
    unittest.main()
