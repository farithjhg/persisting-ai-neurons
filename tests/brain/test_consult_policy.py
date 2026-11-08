"""The consult learn policy: what may be learned and served is the domain's to declare, as data the core enforces.

The policy here is a workshop's, not a restaurant's: the core knows neither. ``never_labels`` keeps questions on a
topic out of memory, ``refuse_answers_mentioning`` keeps answers naming a kind of node out of memory (and off the
counter when a name is added later), and ``check_answers`` keeps a learned answer from naming an item a session's
declarations exclude.
"""

import unittest

from neurons import ConsultBrain, ConsultError
from neurons.graph import Graph

from .fakes import Clock

PARTS = {"items": {"part:steel-bolt": {"group": "fixings"}, "part:brass-bolt": {"group": "fixings"},
                   "part:mystery-bolt": {"group": "fixings", "known": False}},
         "links": [["part:steel-bolt", "contains", "metal:nickel"], ["part:brass-bolt", "contains", "metal:zinc"]],
         "rules": [{"name": "metals", "paths": [["contains"]]}],
         "names": {"part:steel-bolt": ["steel bolt"], "part:brass-bolt": ["brass bolt"],
                   "part:mystery-bolt": ["mystery bolt"], "metal:nickel": ["nickel"], "metal:zinc": ["zinc"],
                   "metal:cobalt": ["cobalt"], "decision:warranty": ["warranty is approved", "garantía aprobada"]}}
POLICY = {"never_labels": ["topic:safety-data"], "refuse_answers_mentioning": {"parts": ["metal", "decision"]},
          "check_answers": "parts", "max_wrong_upper": 0.02, "audit_floor": 0.05}


class PolicyTestCase(unittest.TestCase):
    def setUp(self):
        self.graph = Graph(clock=Clock())
        self.brain = ConsultBrain(self.graph)
        self.brain.put_catalogue("parts", **PARTS)
        self.brain.put_policy(POLICY, owner="pack:workshop")

    def teach(self, text, answer, labels=()):
        miss = self.brain.recall(text, "en", context={"labels": list(labels)})
        self.assertEqual(miss["outcome"], "MISS")
        self.brain.learn(miss["learn_key"], answer)
        return miss["learn_key"]


class DeclarationTest(PolicyTestCase):
    def test_the_policy_is_stored_read_and_removed(self):
        self.assertEqual(self.brain.policy(), {"policy": POLICY, "owner": "pack:workshop"})
        self.assertTrue(self.brain.delete_policy())
        self.assertFalse(self.brain.delete_policy())
        with self.assertRaises(ConsultError) as caught:
            self.brain.policy()
        self.assertEqual(caught.exception.code, "not_found")

    def test_a_malformed_policy_is_refused(self):
        for bad in ([], {"unknown": 1}, {"never_labels": "x"}, {"never_labels": ["a|b"]},
                    {"never_labels": ["x"] * 65}, {"refuse_answers_mentioning": ["metal"]},
                    {"refuse_answers_mentioning": {"parts": []}}, {"refuse_answers_mentioning": {"parts": ["a:b"]}},
                    {"check_answers": ""}, {"max_wrong_upper": 0}, {"max_wrong_upper": 1.5},
                    {"audit_floor": True}, {"audit_floor": float("nan")}):
            with self.assertRaises(ConsultError, msg=bad):
                self.brain.put_policy(bad)
        self.assertEqual(self.brain.policy()["policy"], POLICY)

    def test_names_are_kept_with_the_catalogue_and_read_back(self):
        content = self.brain.catalogue_content("parts")
        self.assertEqual(content["names"]["metal:cobalt"], ["cobalt"])  # named only: a node of its own
        self.assertEqual(content["names"]["part:steel-bolt"], ["steel bolt"])
        for bad in ({"part:x": "x"}, {"part:x": []}, {"bad id": ["x"]}, {"part:x": ["!!!"]}, ["x"]):
            with self.assertRaises(ConsultError, msg=bad):
                self.brain.put_catalogue("parts", PARTS["items"], names=bad)


class NeverLabelsTest(PolicyTestCase):
    def test_a_never_label_question_is_never_learnable(self):
        result = self.brain.recall("Which coating does it have?", "en",
                                   context={"labels": ["part:steel-bolt", "topic:safety-data"]})
        self.assertEqual((result["outcome"], result["reason"], result["learn_key"]), ("MISS", "not_learnable", None))

    def test_an_answer_learned_before_the_policy_is_not_served_under_it(self):
        self.brain.delete_policy()
        self.teach("Which coating does it have?", "Zinc plated.", labels=["topic:safety-data"])
        self.brain.put_policy(POLICY)
        again = self.brain.recall("Which coating does it have?", "en", context={"labels": ["topic:safety-data"]})
        self.assertEqual((again["outcome"], again["reason"]), ("MISS", "not_learnable"))

    def test_a_key_issued_before_the_policy_can_not_be_learned_under_it(self):
        self.brain.delete_policy()
        miss = self.brain.recall("Which coating does it have?", "en", context={"labels": ["topic:safety-data"]})
        self.brain.put_policy(POLICY)
        with self.assertRaises(ConsultError) as caught:
            self.brain.learn(miss["learn_key"], "A plain coating.")
        self.assertEqual(caught.exception.code, "refused_by_policy")


class RefusedAnswersTest(PolicyTestCase):
    def test_an_answer_naming_a_refused_kind_is_not_learned(self):
        for answer in ("It is nickel free.", "Contains NICKEL.", "Your warranty is approved!",
                       "Sí, la garantia aprobada.", "No cobalt at all."):
            miss = self.brain.recall("Is the steel bolt skin safe?", "en", context={"labels": ["part:steel-bolt"]})
            with self.assertRaises(ConsultError, msg=answer) as caught:
                self.brain.learn(miss["learn_key"], answer)
            self.assertEqual(caught.exception.code, "refused_by_policy")
        self.assertEqual(self.brain.answers(), [])

    def test_names_match_whole_words_only(self):
        self.teach("How long is it?", "It is 40 mm; the nickelodeon finish is cosmetic.", labels=["part:steel-bolt"])
        hit = self.brain.recall("How long is it?", "en", context={"labels": ["part:steel-bolt"]})
        self.assertEqual(hit["outcome"], "HIT")

    def test_a_learned_answer_is_withheld_when_a_refused_name_is_added_later(self):
        self.teach("What finish does it have?", "A satin chrome finish.", labels=["part:steel-bolt"])
        names = dict(PARTS["names"], **{"metal:chrome": ["chrome"]})
        self.brain.put_catalogue("parts", PARTS["items"], PARTS["links"], PARTS["rules"], names=names)
        again = self.brain.recall("What finish does it have?", "en", context={"labels": ["part:steel-bolt"]})
        self.assertEqual((again["outcome"], again["reason"]), ("MISS", "policy"))
        self.assertIsNotNone(again["learn_key"])  # it may be learned again, under the new names

    def test_a_policy_naming_an_undeclared_catalogue_refuses_everything(self):
        self.brain.put_policy({"refuse_answers_mentioning": {"nowhere": ["metal"]}})
        miss = self.brain.recall("How long is it?", "en", context={"labels": ["part:steel-bolt"]})
        with self.assertRaises(ConsultError):
            self.brain.learn(miss["learn_key"], "40 mm.")


class ReviewFindingsTest(PolicyTestCase):
    def test_a_catalogue_deleted_and_declared_again_is_never_read_from_an_old_cache(self):
        self.assertTrue(self.brain._refused("It has cobalt.", POLICY))
        self.brain.delete_catalogue("parts")
        names = {"part:steel-bolt": ["steel bolt"], "metal:titanium": ["titanium"]}
        self.brain.put_catalogue("parts", PARTS["items"], PARTS["links"], PARTS["rules"], names=names)
        self.assertTrue(self.brain._refused("It has titanium.", POLICY))
        self.assertFalse(self.brain._refused("It has cobalt.", POLICY))
        miss = self.brain.recall("Which metal is it?", "en", context={"labels": ["part:steel-bolt"]})
        with self.assertRaises(ConsultError):
            self.brain.learn(miss["learn_key"], "Solid titanium.")

    def test_answers_matching_a_declared_pattern_are_refused(self):
        self.brain.put_policy(dict(POLICY, refuse_answers_matching=[r"\bguaranteed\b", r"\bsin garant[ií]a\b"]))
        for answer in ("It is GUARANTEED to fit.", "Sin garantía, lo siento."):
            miss = self.brain.recall("Will it fit?", "en", context={"labels": ["part:steel-bolt"]})
            with self.assertRaises(ConsultError, msg=answer):
                self.brain.learn(miss["learn_key"], answer)
        for bad in (["("], [""], ["x" * 401], "x", [1]):
            with self.assertRaises(ConsultError, msg=bad):
                self.brain.put_policy({"refuse_answers_matching": bad})

    def test_text_the_name_matcher_can_not_read_is_refused_when_names_are_refused(self):
        for answer in ("Это никель.", "ニッケル", "Straße"):
            miss = self.brain.recall("What is it made of?", "en", context={"labels": ["part:steel-bolt"]})
            with self.assertRaises(ConsultError, msg=answer):
                self.brain.learn(miss["learn_key"], answer)
        self.brain.put_policy({"check_answers": "parts"})  # nothing refused by name: other scripts may be learned
        miss = self.brain.recall("What is it made of?", "en", context={"labels": ["part:steel-bolt"]})
        self.brain.learn(miss["learn_key"], "Это сталь.")

    def test_screening_a_long_answer_against_a_full_catalogue_is_fast(self):
        import time
        items = {f"part:p{i}": {"group": "g"} for i in range(5000)}
        names = {f"part:p{i}": [f"part {i} variant {j}" for j in range(32)] for i in range(5000)}
        self.brain.put_catalogue("big", items, names=names)
        policy = {"refuse_answers_mentioning": {"big": ["metal"]}}
        answer = " ".join(f"word{i} part {i}" for i in range(300))
        self.brain._refused(answer, policy)  # builds the index
        start = time.perf_counter()
        for _ in range(10):
            self.assertFalse(self.brain._refused(answer, policy))
        self.assertLess((time.perf_counter() - start) / 10, 0.5)


class CheckedAnswersTest(PolicyTestCase):
    def test_an_answer_naming_an_excluded_item_is_not_served_to_that_session(self):
        self.brain.put_policy({"check_answers": "parts"})
        self.teach("Which bolt do you recommend?", "Take the steel bolt.")
        careful = self.brain.open_session()["session"]
        self.brain.declare(careful, ["metal:nickel"])
        withheld = self.brain.recall("Which bolt do you recommend?", "en", session=careful)
        self.assertEqual((withheld["outcome"], withheld["reason"], withheld["learn_key"]), ("MISS", "rule", None))
        other = self.brain.recall("Which bolt do you recommend?", "en")
        self.assertEqual(other["outcome"], "HIT")
        zinc = self.brain.open_session()["session"]
        self.brain.declare(zinc, ["metal:zinc"])
        self.assertEqual(self.brain.recall("Which bolt do you recommend?", "en", session=zinc)["outcome"], "HIT")

    def test_an_answer_naming_an_item_without_data_is_not_served_to_a_declaring_session(self):
        self.brain.put_policy({"check_answers": "parts"})
        self.teach("Which bolt is cheapest?", "The mystery bolt.")
        careful = self.brain.open_session()["session"]
        self.brain.declare(careful, ["metal:zinc"])
        self.assertEqual(self.brain.recall("Which bolt is cheapest?", "en", session=careful)["reason"], "rule")

    def test_declarations_are_add_only(self):
        s = self.brain.open_session()["session"]
        self.brain.declare(s, ["metal:nickel"])
        self.assertEqual(self.brain.declare(s, [])["declared"], ["metal:nickel"])
        self.assertEqual(self.brain.declare(s, ["metal:zinc"])["declared"], ["metal:nickel", "metal:zinc"])

    def test_the_policy_survives_a_restart(self):
        import shutil
        import tempfile

        from neurons import open_brain

        d = tempfile.mkdtemp(prefix="consult-policy-")
        try:
            g = open_brain(d, clock=Clock(), durable=False)
            ConsultBrain(g).put_catalogue("parts", **PARTS)
            ConsultBrain(g).put_policy(POLICY)
            g.log.close()
            g = open_brain(d, clock=Clock(), durable=False)
            b = ConsultBrain(g)
            self.assertEqual(b.policy()["policy"], POLICY)
            miss = b.recall("Is it safe?", "en", context={"labels": ["part:steel-bolt"]})
            with self.assertRaises(ConsultError):
                b.learn(miss["learn_key"], "Yes, nickel free.")
            g.log.close()
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
