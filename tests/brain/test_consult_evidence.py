"""Evidence on learned answers (neurons.consult): a learned answer is served only while its evidence holds.

Every learned answer counts how often it was served and whether it was right. The host reports outcomes; a staff
correction, more wrongs than confirmations, or two wrongs closer than the trust ladder's negative window withdraw the
answer. When the learn policy asks for audits, a HIT sometimes says so, and the host checks it once with its own model
(the core never calls one). The audited wrong rate has a one-sided Clopper-Pearson bound; above the policy's
``max_wrong_upper`` every HIT must be audited before it is shown. The domain is a workshop: the core knows none.
"""

import random
import shutil
import tempfile
import unittest

from examples.pilot.report import clopper_pearson_upper as pilot_upper
from neurons import ConsultBrain, ConsultError, open_brain
from neurons.stats import clopper_pearson_upper
from neurons.trust import NEGATIVE_WINDOW

from .fakes import DAY, Clock

Q = "How long is the steel bolt?"
CTX = {"labels": ["part:steel-bolt"], "mentions": ["steel bolt"]}
KEY = "part:steel-bolt|long|en"


class Spy(random.Random):
    """Records every draw, so a test can say when the core asked for one."""

    def __init__(self, seed=0):
        super().__init__(seed)
        self.draws = []

    def random(self):
        value = super().random()
        self.draws.append(value)
        return value


class Fixed:
    def __init__(self, value):
        self.value = value
        self.draws = 0

    def random(self):
        self.draws += 1
        return self.value


class EvidenceTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="consult-evidence-")
        self.clock = Clock()
        self.graph = open_brain(self.dir, clock=self.clock, durable=False)
        self.rng = Spy()
        self.brain = ConsultBrain(self.graph, rng=self.rng)

    def tearDown(self):
        self.graph.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def restart(self):
        self.graph.log.close()
        self.graph = open_brain(self.dir, clock=self.clock, durable=False)
        self.brain = ConsultBrain(self.graph, rng=self.rng)
        return self.brain

    def learn(self, answer="40 mm."):
        miss = self.brain.recall(Q, "en", context=CTX)
        self.assertEqual(miss["outcome"], "MISS")
        self.brain.learn(miss["learn_key"], answer)
        return miss["learn_key"]

    def ask(self, session=None):
        return self.brain.recall(Q, "en", context=CTX, session=session)

    def entry(self, key=KEY):
        return next(a for a in self.brain.answers() if a["key"] == key)

    def counters(self):
        e = self.entry()
        return e["served"], e["confirmed"], e["wrong"], e["state"]

    def outcome(self, event, verdict, source="user"):
        return self.brain.outcome(KEY, event, verdict, source)


class CountersTest(EvidenceTestCase):
    def test_a_new_answer_starts_live_with_zero_counters(self):
        self.assertEqual(self.learn(), KEY)
        self.assertEqual(self.counters(), (0, 0, 0, "live"))
        self.assertEqual((self.entry()["last_served"], self.entry()["withdrawn_reason"]), (None, None))

    def test_every_hit_counts_as_served(self):
        self.learn()
        for _ in range(3):
            self.clock.now += 60
            self.assertEqual(self.ask()["outcome"], "HIT")
        self.assertEqual(self.counters(), (3, 0, 0, "live"))
        self.assertEqual(self.entry()["last_served"], self.clock.now)

    def test_counters_survive_a_restart(self):
        self.learn()
        self.ask()
        self.outcome("g1", "confirmed")
        before = self.entry()
        self.restart()
        self.assertEqual(self.entry(), before)


class OutcomeTest(EvidenceTestCase):
    def test_an_outcome_returns_the_counters(self):
        self.learn()
        self.ask()
        r = self.outcome("g1", "confirmed")
        self.assertEqual((r["key"], r["served"], r["confirmed"], r["wrong"], r["state"], r["replayed"]),
                         (KEY, 1, 1, 0, "live", False))

    def test_an_event_counts_once_and_another_verdict_is_a_conflict(self):
        self.learn()
        self.outcome("g1", "confirmed")
        self.assertTrue(self.outcome("g1", "confirmed")["replayed"])
        with self.assertRaises(ConsultError) as caught:
            self.outcome("g1", "wrong")
        self.assertEqual(caught.exception.code, "conflict")
        self.assertEqual(self.counters(), (0, 1, 0, "live"))
        self.restart()
        self.assertTrue(self.outcome("g1", "confirmed")["replayed"])

    def test_bad_input_is_refused_and_writes_nothing(self):
        self.learn()
        for args in ((KEY, "", "wrong", "user"), (KEY, 5, "wrong", "user"), (KEY, "e", "maybe", "user"),
                     (KEY, "e", "wrong", "nobody"), (KEY, "x" * 201, "wrong", "user"), ("", "e", "wrong", "user")):
            with self.assertRaises(ConsultError, msg=args) as caught:
                self.brain.outcome(*args)
            self.assertEqual(caught.exception.code, "bad_request")
        self.assertEqual(self.counters(), (0, 0, 0, "live"))

    def test_an_unknown_key_is_not_found(self):
        with self.assertRaises(ConsultError) as caught:
            self.brain.outcome("*|wifi|en", "e", "wrong", "user")
        self.assertEqual(caught.exception.code, "not_found")


class WithdrawalTest(EvidenceTestCase):
    def assert_withdrawn(self, reason):
        e = self.entry()
        self.assertEqual((e["state"], e["withdrawn_reason"]), ("withdrawn", reason))

    def test_a_staff_correction_withdraws_at_once(self):
        self.learn()
        for i in range(3):
            self.outcome(f"c{i}", "confirmed")
        self.outcome("s1", "wrong", "staff")
        self.assert_withdrawn("staff-correction")

    def test_more_wrongs_than_confirmations_withdraws(self):
        self.learn()
        self.outcome("g1", "wrong")
        self.assert_withdrawn("net-wrong")

    def test_two_wrongs_inside_the_window_withdraw_despite_confirmations(self):
        self.learn()
        for i in range(3):
            self.outcome(f"c{i}", "confirmed")
        self.outcome("w1", "wrong")
        self.assertEqual(self.entry()["state"], "live")
        self.clock.now += NEGATIVE_WINDOW - DAY
        self.outcome("w2", "wrong")
        self.assert_withdrawn("two-wrong-in-window")

    def test_two_wrongs_exactly_the_window_apart_and_outweighed_do_not_withdraw(self):
        self.learn()
        for i in range(3):
            self.outcome(f"c{i}", "confirmed")
        self.outcome("w1", "wrong")
        self.clock.now += NEGATIVE_WINDOW
        self.outcome("w2", "wrong")
        self.assertEqual(self.counters(), (0, 3, 2, "live"))

    def test_a_withdrawn_answer_is_not_served_and_is_learnable_again(self):
        self.learn()
        self.ask()
        self.outcome("s1", "wrong", "staff")
        miss = self.ask()
        self.assertEqual((miss["outcome"], miss["reason"], miss["learn_key"]), ("MISS", "withdrawn", KEY))
        with self.assertRaises(ConsultError) as caught:
            self.outcome("g9", "confirmed")
        self.assertEqual(caught.exception.code, "not_found")
        self.brain.learn(miss["learn_key"], "45 mm.")
        self.assertEqual(self.counters(), (0, 0, 0, "live"))
        self.assertEqual(self.ask()["answer"], "45 mm.")

    def test_an_event_counts_once_per_key_across_relearned_answers(self):
        self.learn()
        self.outcome("e1", "wrong")
        self.brain.learn(self.ask()["learn_key"], "45 mm.")
        retry = self.outcome("e1", "wrong")
        self.assertTrue(retry["replayed"])
        self.assertEqual(self.counters(), (0, 0, 0, "live"))
        self.restart()
        self.assertTrue(self.outcome("e1", "wrong")["replayed"])
        self.assertEqual(self.counters(), (0, 0, 0, "live"))
        self.assertEqual(self.brain.metrics()["outcomes_wrong"], 1)

    def test_outcomes_have_no_cap_and_the_log_grows_linearly(self):
        import os
        self.learn()
        log = os.path.join(self.dir, "events.jsonl")
        sizes = []
        for n in range(6000):
            self.outcome(f"c{n}", "confirmed", "audit")
            if n in (999, 1999):
                sizes.append(os.path.getsize(log))
        self.assertLess(sizes[1] / sizes[0], 2.5)
        self.outcome("s1", "wrong", "staff")
        self.assert_withdrawn("staff-correction")

    def test_withdrawal_survives_a_restart(self):
        self.learn()
        self.outcome("g1", "wrong")
        self.restart()
        self.assert_withdrawn("net-wrong")
        self.assertEqual(self.ask()["reason"], "withdrawn")


class AuditTest(EvidenceTestCase):
    def test_without_audits_in_the_policy_no_hit_asks_for_one_and_no_draw_is_made(self):
        self.learn()
        for _ in range(20):
            self.assertIsNone(self.ask()["audit"])
        self.assertEqual(self.rng.draws, [])

    def test_the_sample_rate_follows_the_formula(self):
        self.brain.put_policy({"audit_floor": 0.05})
        self.learn()
        confirmed = 0
        for n in range(300):
            hit = self.ask()
            p = max(0.05, 1 / (1 + confirmed))
            self.assertEqual(hit["audit"], "sample" if self.rng.draws[-1] < p else None)
            if hit["audit"]:
                self.outcome(f"a{n}", "confirmed", "audit")
                confirmed += 1
        self.assertEqual(len(self.rng.draws), 300)
        self.assertGreater(confirmed, 5)

    def test_a_bound_above_the_policys_maximum_requires_an_audit_on_every_hit(self):
        self.brain.put_policy({"audit_floor": 0.05, "max_wrong_upper": 0.05})
        self.learn()
        self.assertEqual(self.ask()["audit"], "required")  # no audits yet: the bound is 1.0
        for n in range(80):
            self.outcome(f"a{n}", "confirmed", "audit")
        m = self.brain.metrics()
        self.assertLess(m["wrong_rate_upper_95"], 0.05)
        self.assertFalse(m["audit_required"])
        self.brain.rng = Fixed(0.99)
        self.assertIsNone(self.ask()["audit"])

    def test_audit_disagreements_trip_the_gate_again(self):
        self.brain.put_policy({"audit_floor": 0.05, "max_wrong_upper": 0.05})
        key = self.learn()
        for n in range(80):
            self.outcome(f"a{n}", "confirmed", "audit")
        self.assertFalse(self.brain.metrics()["audit_required"])
        miss = self.brain.recall("Which thread does the steel bolt have?", "en", context=CTX)
        self.brain.learn(miss["learn_key"], "M6.")
        for n in range(3):
            other = self.brain.recall("Which thread does the steel bolt have?", "en", context=CTX)
            if other["outcome"] != "HIT":
                self.brain.learn(other["learn_key"], f"M{6 + n}.")
                continue
            self.brain.outcome(other["key"], f"d{n}", "wrong", "audit")
        self.assertTrue(self.brain.metrics()["audit_required"])
        self.assertEqual(self.brain.recall(Q, "en", context=CTX)["audit"], "required")
        self.assertEqual(self.entry(key)["state"], "live")

    def test_user_and_staff_outcomes_do_not_feed_the_bound(self):
        self.brain.put_policy({"max_wrong_upper": 0.05})
        self.learn()
        for n in range(80):
            self.outcome(f"g{n}", "confirmed", "user")
        m = self.brain.metrics()
        self.assertEqual((m["audits"], m["wrong_rate_upper_95"], m["audit_required"]), (0, 1.0, True))


class MetricsTest(EvidenceTestCase):
    def test_metrics_count_outcomes_and_survive_a_restart(self):
        self.brain.put_policy({"audit_floor": 0.05})
        self.learn()
        self.outcome("a1", "confirmed", "audit")
        self.outcome("a2", "confirmed", "audit")
        self.outcome("g1", "wrong", "user")      # 1 wrong vs 2 confirmed: stays live
        self.outcome("s1", "wrong", "staff")      # withdrawn
        for brain in (self.brain, self.restart()):
            m = brain.metrics()
            self.assertEqual((m["audits"], m["audit_disagreements"], m["answers_withdrawn"], m["outcomes_confirmed"],
                              m["outcomes_wrong"]), (2, 0, 1, 2, 2))
            self.assertAlmostEqual(m["wrong_rate"], 0.5)
            self.assertAlmostEqual(m["wrong_rate_upper_95"], pilot_upper(0, 2), places=9)

    def test_empty_metrics(self):
        m = self.brain.metrics()
        self.assertEqual((m["wrong_rate"], m["wrong_rate_upper_95"], m["audits"]), (0.0, 1.0, 0))

    def test_the_core_bound_matches_the_pilot_replay(self):
        for wrong, n in ((0, 0), (0, 1), (0, 30), (1, 10), (3, 40), (7, 7), (12, 500)):
            self.assertAlmostEqual(clopper_pearson_upper(wrong, n), pilot_upper(wrong, n), places=9)


if __name__ == "__main__":
    unittest.main()
