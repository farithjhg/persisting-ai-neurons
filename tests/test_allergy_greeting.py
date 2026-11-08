import unittest
from unittest import mock

from examples.waiter_brain import restaurant
from examples.waiter_brain.restaurant import stage_order

from helpers import BrainTestCase, memory_waiter

ALLERGY_Q = "does anyone at the table have any food allergies or intolerances?"


class GreetingAsksAllergiesTest(unittest.TestCase):
    def setUp(self):
        self.w = memory_waiter()
        self.r = self.w.open_visit(1)
        self.vid = self.r.visit_id

    def say(self, text):
        return self.w.handle(self.vid, text)

    def check(self):
        return self.w.g.node(self.vid).props["allergy_check"]

    def test_greeting_asks_about_allergies_first(self):
        self.assertIn(ALLERGY_Q, self.r.text)
        self.assertEqual(self.r.stage, "ALLERGIES")
        self.assertEqual(self.check(), "pending")

    def test_no_allergies_moves_on_to_drinks(self):
        r = self.say("No allergies, thanks")
        self.assertEqual((r.intent, r.stage, self.check()), ("no_allergies", "DRINKS", "none"))
        self.assertIn("What can I get you to drink?", r.text)

    def test_a_bare_no_answers_the_question(self):
        self.assertEqual(self.say("No").intent, "no_allergies")
        self.assertEqual(self.check(), "none")

    def test_yes_then_naming_the_allergen(self):
        r = self.say("Yes")
        self.assertIn("Which allergy", r.text)
        r = self.say("Nuts")
        self.assertEqual((r.intent, self.check()), ("declare_allergy", "declared"))
        self.assertIn("nut allergy", r.text)

    def test_no_allergies_alongside_an_order(self):
        r = self.say("No allergies, two Estrellas please")
        self.assertEqual(r.intent, "order")
        self.assertEqual(self.check(), "none")
        self.assertEqual(self.w.bill(self.vid)["lines"][0]["qty"], 2)

    def test_skipped_question_is_asked_once_more_as_the_only_question(self):
        r = self.say("Two Estrellas please")
        self.assertTrue(r.text.endswith(ALLERGY_Q))
        self.assertNotIn("starter", r.text)  # one question at a time
        r = self.say("No")                   # answers the allergy question, not the starter one
        self.assertEqual((r.intent, self.check()), ("no_allergies", "none"))
        self.assertIn("Would you like a starter", r.text)

    def test_asked_at_most_twice_then_left_for_staff(self):
        self.say("A cola please")
        r = self.say("Hello")
        self.assertNotIn(ALLERGY_Q, r.text)
        r = self.say("The ribeye please")
        self.assertNotIn(ALLERGY_Q, r.text)
        self.assertEqual(self.check(), "pending")

    def test_no_allergies_never_erases_a_declared_allergy(self):
        self.say("I'm allergic to nuts")
        r = self.say("No allergies")
        self.assertIn("keep the nut allergy on file", r.text)
        self.assertEqual(self.check(), "declared")
        self.assertIn("can't serve", self.say("The pear salad please").text)


class KnowledgeUpgradeTest(BrainTestCase):
    def setUp(self):
        # Build a brain the way version 1 did: no ALLERGIES stage.
        old_stages = [s for s in restaurant.STAGES if s[0] != "ALLERGIES"]
        with mock.patch.object(restaurant, "STAGES", old_stages), \
                mock.patch.object(restaurant, "KNOWLEDGE_VERSION", 1):
            super().setUp()
        assert "ALLERGIES" not in stage_order(self.waiter.g)

    def test_old_brain_is_upgraded_on_wake_up(self):
        self.restart()
        self.assertEqual(stage_order(self.waiter.g)[:3], ["GREETING", "ALLERGIES", "DRINKS"])
        self.assertEqual(self.waiter.g.node(restaurant.RESTAURANT_ID).props["version"],
                         restaurant.KNOWLEDGE_VERSION)
        self.assertIn(ALLERGY_Q, self.waiter.open_visit(1).text)

    def test_upgrade_happens_once(self):
        self.restart()
        with open(self.events_path()) as f:
            n = sum(1 for _ in f)
        self.restart()
        with open(self.events_path()) as f:
            self.assertEqual(sum(1 for _ in f), n)


if __name__ == "__main__":
    unittest.main()
