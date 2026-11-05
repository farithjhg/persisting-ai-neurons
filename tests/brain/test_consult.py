"""Consult -> answer -> learn -> reuse, and rank by feedback: the generic host API (neurons.consult).

Nothing here is a restaurant: the labels and candidates are the workshop's and an online shop's, and the brain never
looks inside them.
"""

import os
import re
import shutil
import tempfile
import unittest

from neurons import ConsultBrain, ConsultError, open_brain
from neurons.consult import answer_key

from .fakes import DAY, Clock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))


class ConsultTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-consult-")
        self.clock = Clock()
        self.graph = open_brain(self.dir, clock=self.clock, durable=False)
        self.brain = ConsultBrain(self.graph)
        self.s = self.brain.open_session(labels=["shop:main"])["session"]

    def tearDown(self):
        self.graph.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def miss_then_learn(self, text, answer, context=None, **learn):
        miss = self.brain.recall(text, "en", context=context, session=self.s)
        self.assertEqual(miss["outcome"], "MISS")
        self.brain.learn(miss["learn_key"], answer, **learn)
        return miss["learn_key"]

    # ------------------------------------------------------------------ recall and learn

    def test_a_learned_answer_is_a_hit_for_the_same_question_in_other_words(self):
        ctx = {"labels": ["tool:saw"], "mentions": ["saw", "the saw"]}
        key = self.miss_then_learn("What is the saw?", "A hand saw for oak.", ctx)
        self.assertEqual(key, "tool:saw|describe|en")
        for text in ("Tell me about the saw", "Describe the saw please", "what's the SAW?"):
            hit = self.brain.recall(text, "en", context=ctx, session=self.s)
            self.assertEqual((hit["outcome"], hit["answer"], hit["source"]), ("HIT", "A hand saw for oak.", "host"), text)

    def test_another_question_label_or_language_is_a_miss(self):
        ctx = {"labels": ["tool:saw"], "mentions": ["saw"]}
        self.miss_then_learn("What is the saw?", "A hand saw.", ctx)
        self.assertEqual(self.brain.recall("Is the saw sharp?", "en", context=ctx, session=self.s)["reason"], "unknown")
        self.assertEqual(self.brain.recall("What is the drill?", "en", context={"labels": ["tool:drill"],
                         "mentions": ["drill"]}, session=self.s)["reason"], "unknown")
        self.assertEqual(self.brain.recall("What is the saw?", "es", context=ctx, session=self.s)["reason"], "unknown")

    def test_a_new_version_of_the_context_makes_the_answer_stale(self):
        ctx = {"labels": ["tool:saw"], "mentions": ["saw"], "version": "v1"}
        self.miss_then_learn("What is the saw?", "A hand saw.", ctx)
        self.assertEqual(self.brain.recall("What is the saw?", "en", context=ctx, session=self.s)["outcome"], "HIT")
        stale = self.brain.recall("What is the saw?", "en", context=dict(ctx, version="v2"), session=self.s)
        self.assertEqual((stale["outcome"], stale["reason"]), ("MISS", "stale"))
        self.brain.learn(stale["learn_key"], "A newer saw.")
        hit = self.brain.recall("What is the saw?", "en", context=dict(ctx, version="v2"), session=self.s)
        self.assertEqual(hit["answer"], "A newer saw.")

    def test_an_answer_expires_after_its_ttl_and_never_without_one(self):
        self.miss_then_learn("When do you close today?", "At 20:00.", ttl_seconds=DAY)
        self.miss_then_learn("Do you have parking?", "Yes, behind the shop.")
        self.clock.now += DAY - 1
        self.assertEqual(self.brain.recall("When do you close today?", "en", session=self.s)["outcome"], "HIT")
        self.clock.now += 2
        expired = self.brain.recall("When do you close today?", "en", session=self.s)
        self.assertEqual((expired["outcome"], expired["reason"]), ("MISS", "expired"))
        self.clock.now += 3650 * DAY
        self.assertEqual(self.brain.recall("Do you have parking?", "en", session=self.s)["outcome"], "HIT")

    def test_personal_data_is_masked_in_questions_and_refused_in_answers(self):
        miss = self.brain.recall("Email me at ana@example.com the opening hours", "en", session=self.s)
        self.assertEqual((miss["reason"], miss["learn_key"]), ("not_learnable", None))
        miss = self.brain.recall("What are your opening hours?", "en", session=self.s)
        with self.assertRaises(ConsultError) as e:
            self.brain.learn(miss["learn_key"], "Call 612 345 678 to ask.")
        self.assertEqual(e.exception.code, "personal_data")
        self.assertEqual(self.brain.answers(), [])

    def test_a_follow_up_without_a_label_is_not_learnable(self):
        for text in ("Is it sharp?", "what about that one", "?"):
            miss = self.brain.recall(text, "en", session=self.s)
            self.assertIsNone(miss["learn_key"], text)

    def test_a_learn_key_is_used_once_and_must_have_been_handed_out(self):
        key = self.miss_then_learn("Do you have parking?", "Yes.")
        for k in (key, "*|made up|en"):
            with self.assertRaises(ConsultError) as e:
                self.brain.learn(k, "No.")
            self.assertEqual(e.exception.code, "not_found")

    def test_empty_and_too_long_answers_are_refused(self):
        miss = self.brain.recall("Do you have parking?", "en", session=self.s)
        for answer, code in (("  ", "empty"), ("x" * 4001, "too_long")):
            with self.assertRaises(ConsultError) as e:
                self.brain.learn(miss["learn_key"], answer)
            self.assertEqual(e.exception.code, code)

    def test_forget_drops_an_answer(self):
        key = self.miss_then_learn("Do you have parking?", "Yes.")
        self.assertEqual([a["key"] for a in self.brain.answers()], [key])
        self.assertTrue(self.brain.forget(key))
        self.assertFalse(self.brain.forget(key))
        self.assertEqual(self.brain.recall("Do you have parking?", "en", session=self.s)["reason"], "unknown")

    def test_recall_without_a_session_opens_one_and_a_closed_session_refuses(self):
        miss = self.brain.recall("Do you have parking?", "en")
        self.assertEqual(self.brain.session(miss["session"])["status"], "open")
        self.brain.close_session(miss["session"])
        with self.assertRaises(ConsultError) as e:
            self.brain.recall("Do you have parking?", "en", session=miss["session"])
        self.assertEqual(e.exception.code, "session_closed")
        with self.assertRaises(ConsultError) as e:
            self.brain.recall("Do you have parking?", "en", session="consult:s999999")
        self.assertEqual(e.exception.code, "not_found")

    def test_metrics_count_every_miss_as_one_host_model_call(self):
        self.miss_then_learn("Do you have parking?", "Yes.")
        self.brain.recall("Do you have parking?", "en", session=self.s)
        self.brain.recall("Do you deliver?", "en", session=self.s)
        m = self.brain.metrics()
        self.assertEqual((m["total_llm_calls"], m["answer_hits"], m["answers_learned"]), (2, 1, 1))
        self.assertAlmostEqual(m["hit_rate"], 1 / 3)
        self.assertEqual(m["per_session"][self.s], {"llm_calls": 2, "hits": 1})

    # ------------------------------------------------------------------ rank and feedback

    def test_rank_keeps_the_hosts_order_until_feedback_is_learned_at_close(self):
        topics = ["topic:weather", "topic:history", "topic:football"]
        ctx = {"labels": ["guest:tourist"]}
        self.assertEqual([r["id"] for r in self.brain.rank(topics, context=ctx)["ranked"]], topics)
        for n in range(3):
            s = self.brain.open_session(labels=["guest:tourist"])["session"]
            self.brain.feedback(s, "topic:history", "engaged")
            self.brain.feedback(s, "topic:weather", "rejected")
            ranked = [r["id"] for r in self.brain.rank(topics, session=s)["ranked"]]
            if n == 0:
                self.assertEqual(ranked, topics, "feedback is learned when the session closes, not before")
            self.brain.close_session(s)
        ranked = self.brain.rank(topics, context=ctx)["ranked"]
        self.assertEqual([r["id"] for r in ranked], ["topic:history", "topic:football", "topic:weather"])
        self.assertGreater(ranked[0]["learned"], 0)
        self.assertLess(ranked[-1]["learned"], 0)

    def test_the_last_feedback_for_a_candidate_decides_and_a_close_teaches_once(self):
        s = self.brain.open_session()["session"]
        self.brain.feedback(s, "article:returns", "rejected")
        self.brain.feedback(s, "article:returns", "engaged")
        first = self.brain.close_session(s)
        self.assertEqual(self.brain.close_session(s), first)
        learned = self.brain.rank(["article:returns"])["ranked"][0]["learned"]
        self.assertAlmostEqual(learned, 0.5)

    def test_a_host_prior_counts_and_labels_scope_what_was_learned(self):
        s = self.brain.open_session(labels=["guest:local"])["session"]
        self.brain.feedback(s, "topic:neighbourhood", "engaged")
        self.brain.close_session(s)
        local = self.brain.rank(["topic:city", "topic:neighbourhood"], context={"labels": ["guest:local"]})["ranked"]
        self.assertEqual(local[0]["id"], "topic:neighbourhood")
        boosted = self.brain.rank([{"id": "topic:city", "prior": 2.0}, "topic:neighbourhood"])["ranked"]
        self.assertEqual(boosted[0]["id"], "topic:city")

    def test_feedback_outcomes_are_checked(self):
        with self.assertRaises(ConsultError):
            self.brain.feedback(self.s, "topic:x", "loved")

    def test_observe_keeps_masked_evidence_only(self):
        self.brain.observe(self.s, "turn", {"text": "my card is 4111 1111 1111 1111", "by": "guest"})
        session = self.graph.node(self.s).props
        self.assertEqual(session["observed"], 1)
        self.assertNotIn("4111", str(session["observations"]))
        self.assertEqual(self.brain.answers(), [])

    # ------------------------------------------------------------------ persistence

    def test_answers_sessions_and_learned_weights_survive_a_restart(self):
        self.miss_then_learn("Do you have parking?", "Yes.")
        self.brain.feedback(self.s, "article:shipping", "engaged")
        self.brain.close_session(self.s)
        self.graph.log.close()
        self.graph = open_brain(self.dir, clock=self.clock, durable=False)
        self.brain = ConsultBrain(self.graph)
        s = self.brain.open_session()["session"]
        self.assertNotEqual(s, self.s)
        self.assertEqual(self.brain.recall("Do you have parking?", "en", session=s)["answer"], "Yes.")
        ranked = self.brain.rank(["article:returns", "article:shipping"])["ranked"]
        self.assertEqual(ranked[0]["id"], "article:shipping")


class AnswerKeyTest(unittest.TestCase):
    def test_mentions_and_numbers_are_dropped_and_word_order_does_not_matter(self):
        self.assertEqual(answer_key(["p:1"], "is the aurora lamp dimmable", "en", ["aurora lamp"]), "p:1|dimmable|en")
        self.assertEqual(answer_key([], "parking free?", "en"), answer_key([], "free parking", "en"))
        self.assertEqual(answer_key(["b", "a"], "describe it", "EN"), "a,b|describe|en")


class DomainAgnosticTest(unittest.TestCase):
    """The core package names no business. "order" and "ordered" are left out of the search: the core uses them only
    for sequence (sorting, a task's place in a process). "table" is allowed only as the server's "error table", and
    "Diners" only as the card brand masking knows."""

    TERMS = re.compile(r"\b(menus?|dish(?:es)?|allerg\w*|tables?|bills?|waiter\w*|restaurants?|kitchen|guests?|"
                       r"sommelier|coeliac|celiac|wine|drinks?|meals?|food|diners?|cart|checkout|shop)\b", re.I)
    ALLOWED = re.compile(r"\berror table\b|\bDiners(?= \d)")

    def test_the_core_names_no_business(self):
        hits = []
        for path in sorted(os.listdir(os.path.join(ROOT, "neurons"))):
            if not path.endswith(".py"):
                continue
            with open(os.path.join(ROOT, "neurons", path), encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    cleaned = self.ALLOWED.sub(" ", line)
                    for m in self.TERMS.finditer(cleaned):
                        hits.append(f"neurons/{path}:{n}: {m.group(0)}: {line.strip()}")
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
