import itertools
import unittest

from examples.waiter_brain.recommender import rank
from examples.waiter_brain.restaurant import menu_items
from examples.waiter_brain.safety import allergens_of, is_safe

from helpers import memory_waiter


class AllergenFactsTest(unittest.TestCase):
    def setUp(self):
        self.w = memory_waiter()
        self.g = self.w.g

    def test_allergens_are_traced_to_their_ingredient(self):
        found = allergens_of(self.g, "item:chocolate-brownie")
        self.assertEqual(found["allergen:nuts"], ["walnut"])
        self.assertEqual(set(found), {"allergen:nuts", "allergen:gluten", "allergen:egg", "allergen:dairy"})

    def test_direct_allergens_on_drinks(self):
        self.assertEqual(allergens_of(self.g, "item:ipa"), {"allergen:gluten": ["itself"]})
        self.assertEqual(allergens_of(self.g, "item:cola"), {})

    def test_no_recommendation_is_ever_unsafe(self):
        """Exhaustive over every combination of up to 2 allergies x every dish x every category."""
        allergens = [n.id for n in self.g.find(type="allergen")]
        dishes = [None] + [n.id for n in menu_items(self.g) if n.props["category"] in ("starter", "main")]
        combos = [c for k in (1, 2) for c in itertools.combinations(allergens, k)]
        for combo in combos:
            for dish in dishes:
                for cat in ("starter", "main", "dessert", "drink"):
                    for s in rank(self.g, dish, cat, allergens=combo):
                        self.assertTrue(is_safe(self.g, s.item, combo), (combo, dish, cat, s.item))

    def test_learning_can_never_override_an_allergy(self):
        for _ in range(30):  # the brownie becomes everyone's favourite
            self.g.reinforce("item:ribeye-steak", "pairs_with", "item:chocolate-brownie", 1.0)
        top = rank(self.g, "item:ribeye-steak", "dessert")[0]
        self.assertEqual(top.item, "item:chocolate-brownie")
        safe = rank(self.g, "item:ribeye-steak", "dessert", allergens=["allergen:nuts"])
        self.assertNotIn("item:chocolate-brownie", [s.item for s in safe])


class AllergyConversationTest(unittest.TestCase):
    def setUp(self):
        self.w = memory_waiter()
        self.vid = self.w.open_visit(2).visit_id

    def say(self, text):
        return self.w.handle(self.vid, text)

    def test_unsafe_order_is_refused_with_safe_alternative(self):
        self.say("I'm allergic to nuts")
        r = self.say("I'll have the chocolate brownie")
        self.assertIn("can't serve it", r.text)
        self.assertIn("Lemon Sorbet", r.text)
        self.assertEqual(self.w.bill(self.vid)["lines"], [])

    def test_safety_question_uses_declared_allergy(self):
        self.say("I'm allergic to nuts")
        self.assertIn("not safe", self.say("Is the pear salad safe for me?").text)
        self.assertIn("is safe", self.say("Is the risotto safe for me?").text)

    def test_allergy_declared_after_ordering_cancels_the_dish(self):
        self.say("We'll have the pear salad")
        r = self.say("Oh wait, I'm allergic to nuts")
        self.assertIn("cancelled", r.text)
        self.assertEqual(self.w.bill(self.vid)["total"], 0)

    def test_allergy_mentioned_inside_a_question_is_declared(self):
        r = self.say("Is the chocolate brownie ok for my nut allergy?")
        self.assertIn("flagged a nut allergy", r.text)
        self.assertIn("contains nuts", r.text)
        self.assertEqual([e.dst for e in self.w.g.out(self.vid, "declares_allergy")], ["allergen:nuts"])

    def test_menu_marks_unsafe_items(self):
        self.say("I'm allergic to nuts")
        r = self.say("Can I see the desserts?")
        self.assertIn("Chocolate Brownie (€7.00) [contains nuts]", r.text)
        self.assertIn("Lemon Sorbet (€5.50).", r.text)


if __name__ == "__main__":
    unittest.main()
