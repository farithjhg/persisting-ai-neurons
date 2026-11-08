"""Consult -> host answers -> learn -> reuse.

A question the Brain cannot ground is a MISS; the host's own flow answers it and hands the
answer back with the ``learn_key`` the MISS carried. The next guest asking the same question
(same dishes, same content, same language, however it is worded around that) is answered
from memory: a HIT with zero LLM calls. These tests pin what is learnable, what is refused,
when an answer goes stale, and that learned answers survive a restart.
"""

import json
import os
import tempfile
import unittest

from examples.waiter_brain.answer_memory import AnswerMemory, makes_allergen_claim, question_key
from examples.waiter_brain.brunchit_seed import reseed_from_json
from examples.waiter_brain.consult import LearnRefused, brunchit_consult

from helpers import Clock
from test_waiter_consult import CountingLLM

SEED_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "docs", "brunchit-waiter-menu.json",
)
CROQUE_ANSWER = "A toasted challah sandwich with bacon, two cheeses, truffle cream and a baked egg."
WIFI_ANSWER = "Yes: the network is Brunchit-Guest, no password."


class LearnLoopTest(unittest.TestCase):
    def setUp(self):
        self.llm = CountingLLM(default="resolver answer")
        self.session = brunchit_consult(SEED_PATH, resolver=self.llm, clock=Clock())

    def visit(self):
        return self.session.open("4").visit_id

    def miss(self, text, **kw):
        c = self.session.handle(self.visit(), text, resolve=False, **kw)
        self.assertEqual(c.outcome, "MISS", text)
        return c

    def test_a_learned_answer_turns_the_next_ask_into_a_zero_llm_hit(self):
        first = self.miss("What is the Croque Madame?")
        self.assertEqual(first.learn_key, "item:croque-madame|describe|en")
        self.assertEqual(first.llm_calls, 1)
        self.session.learn(first.learn_key, CROQUE_ANSWER)

        again = self.session.handle(self.visit(), "What is the Croque Madame?")
        self.assertEqual((again.outcome, again.reason, again.llm_calls), ("HIT", "learned-answer", 0))
        self.assertEqual(again.answer, CROQUE_ANSWER)
        self.assertIsNone(again.learn_key)
        self.assertEqual(self.session.answer_hits(), 1)

    def test_the_same_question_worded_differently_is_reused(self):
        self.session.learn(self.miss("What is the Croque Madame?").learn_key, CROQUE_ANSWER)
        for text in ("Tell me about the croque madame", "Describe the Croque Madame please"):
            c = self.session.handle(self.visit(), text)
            self.assertEqual((c.outcome, c.reason), ("HIT", "learned-answer"), text)

    def test_a_different_question_about_the_same_dish_is_not_reused(self):
        self.session.learn(self.miss("What is the Croque Madame?").learn_key, CROQUE_ANSWER)
        spicy = self.miss("Is the croque madame spicy?")
        self.assertEqual(spicy.learn_key, "item:croque-madame|spicy|en")

    def test_questions_without_a_dish_are_learned_by_their_content(self):
        self.session.learn(self.miss("Do you have wifi?").learn_key, WIFI_ANSWER)
        c = self.session.handle(self.visit(), "Is there wifi?")
        self.assertEqual((c.outcome, c.reason, c.answer), ("HIT", "learned-answer", WIFI_ANSWER))

    def test_answers_are_reused_only_in_the_language_they_were_learned_in(self):
        self.session.learn(self.miss("Do you have wifi?").learn_key, WIFI_ANSWER)
        es = self.miss("Do you have wifi?", language="es")
        self.assertEqual(es.learn_key, "*|wifi|es")

    def test_resolve_false_leaves_the_miss_to_the_host_and_counts_its_call(self):
        c = self.miss("Do you have wifi?")
        self.assertIsNone(c.answer)
        self.assertEqual(self.llm.calls, 0)
        self.assertEqual(self.session.total_llm_calls(), 1)

    def test_resolve_true_still_asks_the_resolver_and_issues_a_key(self):
        c = self.session.handle(self.visit(), "Do you have wifi?")
        self.assertEqual((c.answer, self.llm.calls), ("resolver answer", 1))
        self.assertEqual(c.learn_key, "*|wifi|en")

    def test_service_flow_live_state_and_allergen_turns_are_never_learnable(self):
        vid = self.visit()
        for text in ("Can I get the bill?", "Is my food ready?", "Does the croque madame contain egg?",
                     "I am allergic to nuts", "Is the croque madame ok for my allergy?"):
            c = self.session.handle(vid, text, resolve=False)
            self.assertIsNone(c.learn_key, text)

    def test_a_follow_up_that_points_back_without_naming_a_dish_is_never_learnable(self):
        for text in ("Is it spicy?", "How big is that one?", "¿Eso pica?"):
            c = self.session.handle(self.visit(), text, resolve=False)
            self.assertIsNone(c.learn_key, text)
        named = self.session.handle(self.visit(), "Is the croque madame spicy?", resolve=False)
        self.assertEqual(named.learn_key, "item:croque-madame|spicy|en")

    def test_a_question_with_personal_data_is_never_learnable(self):
        c = self.session.handle(self.visit(), "Can you email the menu to ana@example.com?", resolve=False)
        self.assertIsNone(c.learn_key)

    def test_an_answer_with_an_allergen_claim_is_refused(self):
        key = self.miss("Is the croque madame spicy?").learn_key
        with self.assertRaises(LearnRefused) as ctx:
            self.session.learn(key, "Not spicy at all, and it is gluten-free.")
        self.assertEqual(ctx.exception.code, "allergen-claim")
        self.assertEqual(self.session.answers_learned(), 0)

    def test_an_answer_with_personal_data_is_refused(self):
        key = self.miss("Do you have wifi?").learn_key
        with self.assertRaises(LearnRefused) as ctx:
            self.session.learn(key, "Ask Ana on 612 345 678 for the password.")
        self.assertEqual(ctx.exception.code, "personal-data")

    def test_an_empty_answer_is_refused(self):
        with self.assertRaises(LearnRefused):
            self.session.learn(self.miss("Do you have wifi?").learn_key, "   ")

    def test_only_keys_the_brain_issued_can_be_learned_and_only_once(self):
        with self.assertRaises(KeyError):
            self.session.learn("*|wifi|en", WIFI_ANSWER)
        key = self.miss("Do you have wifi?").learn_key
        self.session.learn(key, WIFI_ANSWER)
        with self.assertRaises(KeyError):
            self.session.learn(key, "a different answer")

    def test_a_changed_dish_description_makes_the_answer_stale(self):
        self.session.learn(self.miss("What is the Croque Madame?").learn_key, CROQUE_ANSWER)
        with open(SEED_PATH, encoding="utf-8") as fh:
            menu = json.load(fh)
        menu["items"]["croque-madame"]["description"] = "Now with sourdough and no truffle."
        reseed_from_json(self.session.g, menu)

        c = self.session.handle(self.visit(), "What is the Croque Madame?", resolve=False)
        self.assertEqual(c.outcome, "MISS")
        self.assertEqual(c.learn_key, "item:croque-madame|describe|en")
        self.assertTrue(self.session.learned_answers()[0]["stale"])

    def test_a_forgotten_answer_is_asked_again(self):
        key = self.miss("Do you have wifi?").learn_key
        self.session.learn(key, WIFI_ANSWER)
        self.assertTrue(self.session.forget(key))
        self.assertEqual(self.miss("Do you have wifi?").learn_key, key)


class AnswerMemoryPersistenceTest(unittest.TestCase):
    def test_learned_answers_survive_a_restart(self):
        path = os.path.join(tempfile.mkdtemp(prefix="answers-"), "answers.jsonl")
        first = brunchit_consult(SEED_PATH, clock=Clock(), answers=AnswerMemory(path))
        c = first.handle(first.open("1").visit_id, "Do you have wifi?", resolve=False)
        first.learn(c.learn_key, WIFI_ANSWER)

        restarted = brunchit_consult(SEED_PATH, clock=Clock(), answers=AnswerMemory(path))
        again = restarted.handle(restarted.open("2").visit_id, "Do you have wifi?")
        self.assertEqual((again.outcome, again.reason, again.answer), ("HIT", "learned-answer", WIFI_ANSWER))

    def test_a_forget_survives_a_restart_and_a_torn_last_line_is_skipped(self):
        path = os.path.join(tempfile.mkdtemp(prefix="answers-"), "answers.jsonl")
        mem = AnswerMemory(path)
        mem.put("*|wifi|en", WIFI_ANSWER, "fp")
        mem.put("*|parking|en", "There is a car park on Calle Barbieri.", "fp")
        mem.forget("*|wifi|en")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write('{"key": "*|torn')
        reloaded = AnswerMemory(path)
        self.assertIsNone(reloaded.get("*|wifi|en"))
        self.assertEqual(reloaded.get("*|parking|en")["text"], "There is a car park on Calle Barbieri.")


class KeyAndClaimTest(unittest.TestCase):
    def test_word_order_and_filler_do_not_change_the_key(self):
        self.assertEqual(question_key([], ["do", "you", "have", "wifi"], "en"),
                         question_key([], ["is", "there", "wifi", "please"], "EN"))

    def test_negation_changes_the_key(self):
        self.assertNotEqual(question_key(["item:x"], ["is", "it", "spicy"], "en"),
                            question_key(["item:x"], ["is", "it", "not", "spicy"], "en"))

    def test_allergen_claims_are_detected_in_english_and_spanish(self):
        for text in ("It is gluten-free.", "The dish is free from the major allergens.", "It doesn't contain nuts.",
                     "Es apto para celíacos.", "No contiene alérgenos.", "Lo preparamos sin gluten."):
            self.assertTrue(makes_allergen_claim(text), text)
        for text in ("A toasted sandwich with bacon and cheese.", "Un guiso de callos con patata y maní."):
            self.assertFalse(makes_allergen_claim(text), text)


if __name__ == "__main__":
    unittest.main()
