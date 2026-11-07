"""Outcome evidence on learned answers.

Every learned answer counts how often it was served and whether it was right. Wrong answers
are withdrawn by three fixed rules (a staff correction; more wrongs than confirmations; two
wrongs inside the trust ladder's negative window), and an optional host-injected auditor
samples learned-answer HITs against a fresh answer with a probability that falls as the
answer is confirmed. These tests pin the counters and their replay from the log, the
outcome API, each withdrawal rule, the audit and the metrics.
"""

import json
import os
import random
import shutil
import tempfile
import unittest

from examples.pilot.report import clopper_pearson_upper as pilot_upper
from neurons.trust import NEGATIVE_WINDOW
from examples.waiter_brain import consult_api
from examples.waiter_brain.answer_memory import AUDIT_FLOOR, AnswerMemory, OutcomeConflict
from examples.waiter_brain.consult import brunchit_consult
from examples.waiter_brain.stats import clopper_pearson_upper

from helpers import DAY, Clock
from test_waiter_consult import CountingLLM

SEED_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "docs", "brunchit-waiter-menu.json",
)
CROQUE_Q = "What is the Croque Madame?"
CROQUE_KEY = "item:croque-madame|describe|en"
CROQUE_ANSWER = "A toasted challah sandwich with bacon, two cheeses, truffle cream and a baked egg."


class Auditor:
    """Host-side auditor: answers the question afresh and says whether the learned answer agrees."""

    def __init__(self, agree=True, answer="audited answer"):
        self.agree = agree
        self.answer = answer
        self.requests = []

    @property
    def calls(self):
        return len(self.requests)

    def __call__(self, request):
        self.requests.append(request)
        return {"agree": self.agree, "answer": self.answer}


class OutcomeTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="answer-outcomes-")
        self.path = os.path.join(self.dir, "answers.jsonl")
        self.clock = Clock()
        self.llm = CountingLLM(default="resolver answer")
        self.session = self.make()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def make(self, **kw):
        return brunchit_consult(SEED_PATH, resolver=self.llm, clock=self.clock,
                                answers=AnswerMemory(self.path, clock=self.clock), **kw)

    def ask(self, text=CROQUE_Q, session=None, **kw):
        s = session or self.session
        return s.handle(s.open("4").visit_id, text, **kw)

    def learn(self, session=None, answer=CROQUE_ANSWER):
        s = session or self.session
        miss = self.ask(session=s, resolve=False)
        self.assertEqual(miss.learn_key, CROQUE_KEY)
        s.learn(miss.learn_key, answer)
        return miss.learn_key

    def entries(self, session=None, key=CROQUE_KEY):
        return [a for a in (session or self.session).learned_answers() if a["key"] == key]

    def entry(self, session=None, key=CROQUE_KEY):
        return self.entries(session, key)[-1]

    def counters(self, session=None):
        e = self.entry(session)
        return e["served"], e["confirmed"], e["wrong"], e["state"]


class CountersTest(OutcomeTestCase):
    def test_a_new_answer_starts_live_with_zero_counters(self):
        self.learn()
        e = self.entry()
        self.assertEqual(self.counters(), (0, 0, 0, "live"))
        self.assertIsNone(e["last_served"])
        self.assertIsNone(e.get("withdrawn_reason"))

    def test_every_learned_answer_hit_counts_as_served(self):
        self.learn()
        for _ in range(3):
            self.clock.now += 60
            c = self.ask()
            self.assertEqual((c.outcome, c.reason), ("HIT", "learned-answer"))
        self.assertEqual(self.counters(), (3, 0, 0, "live"))
        self.assertEqual(self.entry()["last_served"], self.clock.now)

    def test_counters_and_state_are_rebuilt_from_the_log_after_a_restart(self):
        self.learn()
        self.ask()
        self.ask()
        self.session.outcome(CROQUE_KEY, "g1", "confirmed", "guest")
        self.session.outcome(CROQUE_KEY, "g2", "wrong", "guest")
        before = self.entry()
        restarted = self.make()
        self.assertEqual(self.entry(restarted), before)
        self.assertEqual(consult_api.consult_metrics(restarted)["outcomes_confirmed"], 1)

    def test_a_log_written_before_counters_loads_with_zero_counters(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"key": CROQUE_KEY, "text": "Old.", "fingerprint": "x", "source": "host",
                                 "learned_at": 1.0}) + "\n")
            fh.write('{"key": "torn')
        e = self.entry(self.make())
        self.assertEqual((e["served"], e["confirmed"], e["wrong"], e["state"]), (0, 0, 0, "live"))

    def test_a_torn_counter_record_is_skipped_and_the_rest_replays(self):
        self.learn()
        self.ask()
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write('{"op": "outcome", "key": "item:croque')
        self.assertEqual(self.counters(self.make()), (1, 0, 0, "live"))


class OutcomeApiTest(OutcomeTestCase):
    def test_outcome_returns_the_counters_and_state(self):
        self.learn()
        self.ask()
        r = self.session.outcome(CROQUE_KEY, "g1", "confirmed", "guest")
        self.assertEqual((r["key"], r["served"], r["confirmed"], r["wrong"], r["state"], r["replayed"]),
                         (CROQUE_KEY, 1, 1, 0, "live", False))

    def test_the_same_event_twice_counts_once(self):
        self.learn()
        self.session.outcome(CROQUE_KEY, "g1", "confirmed", "guest")
        again = self.session.outcome(CROQUE_KEY, "g1", "confirmed", "guest")
        self.assertEqual((again["confirmed"], again["replayed"]), (1, True))
        self.assertEqual(self.counters(self.make())[1], 1)

    def test_the_same_event_with_another_verdict_is_a_conflict(self):
        self.learn()
        self.session.outcome(CROQUE_KEY, "g1", "confirmed", "guest")
        with self.assertRaises(OutcomeConflict):
            self.session.outcome(CROQUE_KEY, "g1", "wrong", "guest")
        self.assertEqual(self.counters(), (0, 1, 0, "live"))

    def test_bad_input_is_a_value_error(self):
        self.learn()
        for args in (("", "confirmed", "guest"), (5, "confirmed", "guest"), ("g", "maybe", "guest"),
                     ("g", "wrong", "nobody"), ("x" * 201, "wrong", "guest")):
            with self.assertRaises(ValueError, msg=args):
                self.session.outcome(CROQUE_KEY, *args)
        self.assertEqual(self.counters(), (0, 0, 0, "live"))

    def test_an_unknown_key_is_a_key_error(self):
        with self.assertRaises(KeyError):
            self.session.outcome("*|wifi|en", "g1", "confirmed", "guest")


class WithdrawalTest(OutcomeTestCase):
    def assert_withdrawn(self, reason, session=None):
        e = self.entry(session)
        self.assertEqual((e["state"], e["withdrawn_reason"]), ("withdrawn", reason))

    def test_a_staff_correction_withdraws_at_once(self):
        self.learn()
        for i in range(3):
            self.session.outcome(CROQUE_KEY, f"g{i}", "confirmed", "guest")
        self.session.outcome(CROQUE_KEY, "s1", "wrong", "staff")
        self.assert_withdrawn("staff-correction")

    def test_more_wrongs_than_confirmations_withdraws(self):
        self.learn()
        self.session.outcome(CROQUE_KEY, "g1", "wrong", "guest")
        self.assert_withdrawn("net-wrong")

    def test_two_wrongs_inside_the_window_withdraw_despite_confirmations(self):
        self.learn()
        for i in range(3):
            self.session.outcome(CROQUE_KEY, f"c{i}", "confirmed", "guest")
        self.session.outcome(CROQUE_KEY, "w1", "wrong", "guest")
        self.assertEqual(self.entry()["state"], "live")
        self.clock.now += NEGATIVE_WINDOW - DAY
        self.session.outcome(CROQUE_KEY, "w2", "wrong", "guest")
        self.assert_withdrawn("two-wrong-in-window")

    def test_wrongs_further_apart_than_the_window_and_outweighed_do_not_withdraw(self):
        self.learn()
        for i in range(4):
            self.session.outcome(CROQUE_KEY, f"c{i}", "confirmed", "guest")
        self.session.outcome(CROQUE_KEY, "w1", "wrong", "guest")
        self.clock.now += NEGATIVE_WINDOW + DAY
        self.session.outcome(CROQUE_KEY, "w2", "wrong", "guest")
        self.session.outcome(CROQUE_KEY, "c9", "confirmed", "guest")
        self.assertEqual(self.counters(), (0, 5, 2, "live"))

    def test_two_wrongs_exactly_the_window_apart_do_not_withdraw_on_that_rule(self):
        self.learn()
        for i in range(3):
            self.session.outcome(CROQUE_KEY, f"c{i}", "confirmed", "guest")
        self.session.outcome(CROQUE_KEY, "w1", "wrong", "guest")
        self.clock.now += NEGATIVE_WINDOW
        self.session.outcome(CROQUE_KEY, "w2", "wrong", "guest")
        self.assertEqual(self.counters(), (0, 3, 2, "live"))

    def test_retrying_the_outcome_that_withdrew_the_answer_is_a_replay(self):
        self.learn()
        first = self.session.outcome(CROQUE_KEY, "s1", "wrong", "staff")
        again = self.session.outcome(CROQUE_KEY, "s1", "wrong", "staff")
        self.assertEqual((again["state"], again["wrong"], again["replayed"]), ("withdrawn", 1, True))
        self.assertEqual(dict(again, replayed=False), first)
        with self.assertRaises(OutcomeConflict):
            self.session.outcome(CROQUE_KEY, "s1", "confirmed", "staff")
        with self.assertRaises(KeyError):
            self.session.outcome(CROQUE_KEY, "s2", "wrong", "staff")

    def test_an_event_id_counts_once_per_key_across_relearned_answers(self):
        self.learn()
        self.session.outcome(CROQUE_KEY, "e1", "wrong", "guest")      # withdraws the first answer
        self.learn(answer="A better answer.")
        for session in (self.session, self.make()):
            retry = session.outcome(CROQUE_KEY, "e1", "wrong", "guest")
            self.assertEqual((retry["replayed"], retry["state"]), (True, "withdrawn"))
            self.assertEqual(self.counters(session), (0, 0, 0, "live"))
            with self.assertRaises(OutcomeConflict):
                session.outcome(CROQUE_KEY, "e1", "confirmed", "guest")
        self.assertEqual(consult_api.consult_metrics(self.make())["outcomes_wrong"], 1)

    def test_a_hand_edited_log_with_malformed_counter_lines_still_loads(self):
        self.learn()
        with open(self.path, "a", encoding="utf-8") as fh:
            for rec in ({"op": "outcome", "key": CROQUE_KEY, "event_id": ["x"], "verdict": "wrong", "at": 1.0},
                        {"op": "outcome", "key": CROQUE_KEY, "event_id": "y", "verdict": "wrong"},
                        {"op": "served", "key": CROQUE_KEY, "at": "noon"}):
                fh.write(json.dumps(rec) + "\n")
        s = self.make()
        self.assertEqual(self.counters(s), (0, 0, 0, "live"))
        s.outcome(CROQUE_KEY, "z", "confirmed", "guest")
        s.outcome(CROQUE_KEY, "w", "wrong", "guest")
        self.assertEqual(self.counters(s), (0, 1, 1, "live"))

    def test_a_withdrawn_answer_is_not_served_and_the_question_is_learnable_again(self):
        self.learn()
        self.session.outcome(CROQUE_KEY, "s1", "wrong", "staff")
        miss = self.ask(resolve=False)
        self.assertEqual((miss.outcome, miss.learn_key), ("MISS", CROQUE_KEY))
        with self.assertRaises(KeyError):
            self.session.outcome(CROQUE_KEY, "g9", "confirmed", "guest")

    def test_relearning_starts_a_new_entry_and_keeps_the_withdrawn_one_listed(self):
        self.learn()
        self.ask()
        self.session.outcome(CROQUE_KEY, "s1", "wrong", "staff")
        self.learn(answer="A better answer.")
        c = self.ask()
        self.assertEqual((c.outcome, c.answer), ("HIT", "A better answer."))
        states = [(e["state"], e["text"]) for e in self.entries()]
        self.assertEqual(states, [("withdrawn", CROQUE_ANSWER), ("live", "A better answer.")])
        self.assertEqual(self.counters(), (1, 0, 0, "live"))
        self.assertEqual(self.session.answers_learned(), 1)
        self.assertEqual([(e["state"], e["text"]) for e in self.entries(self.make())], states)

    def test_withdrawal_survives_a_restart(self):
        self.learn()
        self.session.outcome(CROQUE_KEY, "g1", "wrong", "guest")
        restarted = self.make()
        self.assert_withdrawn("net-wrong", restarted)
        self.assertEqual(self.ask(session=restarted, resolve=False).outcome, "MISS")


class AuditTest(OutcomeTestCase):
    def test_without_an_auditor_nothing_is_audited(self):
        self.learn()
        for _ in range(20):
            c = self.ask()
            self.assertEqual((c.outcome, c.llm_calls, c.audited), ("HIT", 0, False))
        m = consult_api.consult_metrics(self.session)
        self.assertEqual((m["audits"], m["total_llm_calls"]), (0, 1))

    def test_a_new_answer_is_always_audited_first(self):
        auditor = Auditor(agree=True)
        s = self.make(auditor=auditor, rng=random.Random(3))
        self.learn(s)
        c = self.ask(session=s)
        self.assertEqual((c.outcome, c.reason, c.answer, c.llm_calls, c.audited),
                         ("HIT", "learned-answer", CROQUE_ANSWER, 1, True))
        req = auditor.requests[0]
        self.assertEqual(set(req), {"question", "learned_answer", "context_slice"})
        self.assertEqual(req["learned_answer"], CROQUE_ANSWER)
        self.assertEqual([i["id"] for i in req["context_slice"]["items"]], ["item:croque-madame"])
        self.assertEqual(self.counters(s), (1, 1, 0, "live"))

    def test_the_audit_rate_follows_the_formula(self):
        class Spy(random.Random):
            draws = []

            def random(self):
                value = super().random()
                Spy.draws.append(value)
                return value

        auditor = Auditor(agree=True)
        s = self.make(auditor=auditor, rng=Spy(11))
        self.learn(s)
        confirmed = 0
        for _ in range(300):
            c = self.ask(session=s)
            p = max(AUDIT_FLOOR, 1 / (1 + confirmed))
            self.assertEqual(c.audited, Spy.draws[-1] < p)
            confirmed += c.audited
        self.assertEqual(AUDIT_FLOOR, 0.05)
        self.assertEqual(auditor.calls, confirmed)
        self.assertEqual(len(Spy.draws), 300)

    def test_a_disagreeing_audit_serves_the_fresh_answer_and_records_a_wrong(self):
        auditor = Auditor(agree=False, answer="It is a croque with a fried egg.")
        s = self.make(auditor=auditor, rng=random.Random(1))
        self.learn(s)
        c = self.ask(session=s)
        self.assertEqual((c.outcome, c.reason, c.answer, c.llm_calls, c.audited),
                         ("MISS", "audit-disagreement", "It is a croque with a fried egg.", 1, True))
        self.assertEqual(self.llm.calls, 0)
        e = self.entry(s)
        self.assertEqual((e["served"], e["wrong"], e["state"], e["withdrawn_reason"]),
                         (0, 1, "withdrawn", "net-wrong"))

    def test_a_disagreement_on_a_well_confirmed_answer_keeps_it_live(self):
        s = self.make(auditor=Auditor(agree=False), rng=random.Random(1))
        self.learn(s)
        for i in range(3):
            s.outcome(CROQUE_KEY, f"c{i}", "confirmed", "guest")
        s.rng = type("Always", (), {"random": lambda self: 0.0})()
        c = self.ask(session=s)
        self.assertEqual(c.reason, "audit-disagreement")
        self.assertEqual(self.counters(s), (0, 3, 1, "live"))
        self.assertEqual(self.ask(session=s).reason, "audit-disagreement")
        e = self.entry(s)
        self.assertEqual((e["wrong"], e["state"], e["withdrawn_reason"]), (2, "withdrawn", "two-wrong-in-window"))

    def test_a_malformed_auditor_reply_records_nothing(self):
        for reply in (None, "yes", {"agree": "true", "answer": "x"}, {"agree": 1}, {"agree": False},
                      {"agree": False, "answer": 123}, {"agree": False, "answer": "  "}):
            auditor = type("Bad", (), {"__call__": lambda self, request: reply})()
            s = self.make(auditor=auditor, rng=random.Random(0))
            if not self.entries(s):
                self.learn(s)
            with self.assertRaises(TypeError, msg=reply):
                self.ask(session=s)
            self.assertEqual(self.counters(s), (0, 0, 0, "live"), reply)
            self.assertEqual(consult_api.consult_metrics(s)["audits"], 0, reply)

    def test_an_answer_withdrawn_by_an_audit_can_be_learned_from_that_turn(self):
        s = self.make(auditor=Auditor(agree=False), rng=random.Random(1))
        self.learn(s)
        c = self.ask(session=s)
        self.assertEqual(c.learn_key, CROQUE_KEY)
        s.learn(c.learn_key, "A corrected answer.")
        s.rng = type("Never", (), {"random": lambda self: 1.0})()
        hit = self.ask(session=s)
        self.assertEqual((hit.outcome, hit.answer), ("HIT", "A corrected answer."))

    def test_only_learned_answer_hits_are_audited(self):
        auditor = Auditor(agree=True)
        s = self.make(auditor=auditor, rng=random.Random(0))
        self.learn(s)
        s.rng = type("Always", (), {"random": lambda self: 0.0})()
        for text in ("Does the Croque Madame contain gluten?", "How much is the Croque Madame?",
                     "Is my order ready?", "Hello", "Do you have wifi?"):
            c = self.ask(text, session=s, resolve=False)
            self.assertFalse(c.audited, text)
        self.assertEqual(auditor.calls, 0)


class MetricsTest(OutcomeTestCase):
    def test_audit_calls_count_as_llm_calls(self):
        s = self.make(auditor=Auditor(agree=True), rng=random.Random(5))
        self.learn(s)
        for _ in range(50):
            self.ask(session=s)
        m = consult_api.consult_metrics(s)
        self.assertGreater(m["audits"], 0)
        self.assertEqual(m["total_llm_calls"], 1 + m["audits"])
        self.assertEqual(m["outcomes_confirmed"], m["audits"])
        self.assertEqual(m["answer_hits"], 50)

    def test_outcome_metrics_survive_a_restart_and_span_relearned_entries(self):
        s = self.make(auditor=Auditor(agree=False), rng=random.Random(1))
        self.learn(s)
        self.ask(session=s)                       # audit disagreement, withdrawn
        self.learn(s, answer="Second answer.")
        s.outcome(CROQUE_KEY, "g1", "confirmed", "guest")
        s.outcome(CROQUE_KEY, "g2", "confirmed", "guest")
        for session in (s, self.make()):
            m = consult_api.consult_metrics(session)
            self.assertEqual((m["audits"], m["audit_disagreements"], m["answers_withdrawn"],
                              m["outcomes_confirmed"], m["outcomes_wrong"], m["answers_learned"]),
                             (1, 1, 1, 2, 1, 1))
            self.assertAlmostEqual(m["wrong_rate"], 1 / 3)
            self.assertAlmostEqual(m["wrong_rate_upper_95"], pilot_upper(1, 3), places=9)

    def test_the_wrong_rate_is_zero_without_outcomes_and_the_bound_is_one(self):
        m = consult_api.consult_metrics(self.session)
        self.assertEqual((m["wrong_rate"], m["wrong_rate_upper_95"]), (0.0, 1.0))

    def test_existing_metric_keys_are_kept(self):
        m = consult_api.consult_metrics(self.session)
        for k in ("total_llm_calls", "hit_rate", "avg_llm_calls_per_visit", "visits_seen", "allergen_llm_calls",
                  "answer_hits", "answers_learned", "per_visit"):
            self.assertIn(k, m)

    def test_the_bound_matches_the_pilot_replay(self):
        for wrong, n in ((0, 0), (0, 1), (0, 30), (1, 10), (3, 40), (7, 7), (12, 500)):
            self.assertAlmostEqual(clopper_pearson_upper(wrong, n), pilot_upper(wrong, n), places=9)


if __name__ == "__main__":
    unittest.main()
