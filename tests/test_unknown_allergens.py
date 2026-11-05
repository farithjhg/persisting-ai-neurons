"""A dish with no ingredient or allergen data is UNKNOWN, never safe.

The allergen guard used to decide "safe" when no path linked a dish to an
allergen, so a dish the restaurant added without ingredients was offered to an
allergic table and described as "free from the major allergens". That is the
failure ai-waiter-pro's logs showed in production ("no contiene alérgenos" for a
dish with egg). Missing data must fail closed: the guard treats such a dish as
conflicting with every declared allergy, the waiter says it has no information,
and only an explicit ``allergen_free`` declaration makes an ingredient-less dish
safe.
"""

import copy
import json
import os
import unittest
from unittest import mock

from neurons.graph import FACT

from examples.waiter_brain import restaurant
from examples.waiter_brain.brunchit_seed import items_without_allergen_data
from examples.waiter_brain.consult import brunchit_consult
from examples.waiter_brain.recommender import rank
from examples.waiter_brain.safety import UNKNOWN_SOURCE, conflicts, has_allergen_data, is_safe

from helpers import BrainTestCase, memory_waiter

SEED_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "docs", "brunchit-waiter-menu.json",
)

MYSTERY = "item:mystery-croquettes"
GLUTEN = "allergen:gluten"


def add_unknown_dish(graph, category="main", iid=MYSTERY, name="Mystery Croquettes", alias="croquettes"):
    """A dish added to the menu with no ingredients, no direct allergens and no declaration."""
    graph.add_node(iid, "item", FACT, name=name, category=category, kind=None, price=9.0,
                   description="House croquettes.", aliases=[alias])
    graph.add_edge(restaurant.RESTAURANT_ID, "serves", iid, FACT)


class UnknownFactsTest(unittest.TestCase):
    def setUp(self):
        self.w = memory_waiter()
        self.g = self.w.g
        add_unknown_dish(self.g)

    def test_a_dish_without_data_has_no_allergen_data(self):
        self.assertFalse(has_allergen_data(self.g, MYSTERY))
        self.assertTrue(has_allergen_data(self.g, "item:chocolate-brownie"))

    def test_it_conflicts_with_every_declared_allergy(self):
        found = conflicts(self.g, MYSTERY, [GLUTEN, "allergen:nuts"])
        self.assertEqual(found, {GLUTEN: [UNKNOWN_SOURCE], "allergen:nuts": [UNKNOWN_SOURCE]})
        self.assertFalse(is_safe(self.g, MYSTERY, [GLUTEN]))

    def test_with_no_allergy_declared_it_is_still_servable(self):
        self.assertEqual(conflicts(self.g, MYSTERY, []), {})
        self.assertIn(MYSTERY, [s.item for s in rank(self.g, None, "main")])

    def test_it_is_never_offered_to_an_allergic_table(self):
        self.assertNotIn(MYSTERY, [s.item for s in rank(self.g, None, "main", allergens=[GLUTEN])])

    def test_declared_allergen_free_drinks_stay_safe(self):
        for drink in ("item:cola", "item:sparkling-water"):
            self.assertTrue(has_allergen_data(self.g, drink), drink)
            self.assertTrue(is_safe(self.g, drink, [GLUTEN, "allergen:nuts"]), drink)


class UnknownConversationTest(unittest.TestCase):
    def setUp(self):
        self.w = memory_waiter()
        add_unknown_dish(self.w.g)
        self.vid = self.w.open_visit(3).visit_id

    def say(self, text):
        return self.w.handle(self.vid, text).text

    def test_an_order_for_an_allergic_table_is_refused(self):
        self.say("I'm allergic to gluten")
        text = self.say("I'll have the croquettes")
        self.assertIn("can't serve it", text)
        self.assertIn("no ingredient information", text)
        self.assertEqual(self.w.bill(self.vid)["lines"], [])

    def test_is_it_safe_for_me_is_answered_no(self):
        self.say("I'm allergic to gluten")
        text = self.say("Are the croquettes safe for me?")
        self.assertTrue(text.startswith("No,"), text)
        self.assertNotIn("is safe for your", text)

    def test_asking_for_one_allergen_never_says_it_is_absent(self):
        text = self.say("Do the croquettes contain gluten?")
        self.assertNotIn("does not contain", text)
        self.assertIn("no ingredient information", text)

    def test_asking_for_its_allergens_never_says_free_from(self):
        text = self.say("What allergens do the croquettes have?")
        self.assertNotIn("free from the major allergens", text)
        self.assertIn("no ingredient information", text)

    def test_describing_it_never_says_free_from(self):
        text = self.say("Tell me about the croquettes")
        self.assertNotIn("free from the major allergens", text)
        self.assertIn("no ingredient information", text)

    def test_menu_listing_marks_it_unknown_for_an_allergic_table(self):
        self.say("I'm allergic to gluten")
        text = self.say("What mains do you have?")
        self.assertIn("Mystery Croquettes (", text)
        self.assertIn("[allergens unknown]", text)

    def test_declared_allergen_free_drinks_are_still_described_as_free(self):
        self.assertIn("free from the major allergens", self.say("What allergens does the cola have?"))


class AllergenFreeUpgradeTest(BrainTestCase):
    """A brain seeded before allergen_free existed gets the declaration on wake-up."""

    def setUp(self):
        with mock.patch.object(restaurant, "ALLERGEN_FREE", frozenset()), \
                mock.patch.object(restaurant, "KNOWLEDGE_VERSION", 3):
            super().setUp()
        assert not self.waiter.g.node("item:cola").props.get("allergen_free")

    def test_old_brain_learns_the_declaration_on_wake_up(self):
        self.restart()
        g = self.waiter.g
        self.assertTrue(g.node("item:cola").props.get("allergen_free"))
        self.assertTrue(g.node("item:sparkling-water").props.get("allergen_free"))
        self.assertEqual(g.node(restaurant.RESTAURANT_ID).props["version"], restaurant.KNOWLEDGE_VERSION)
        self.assertTrue(is_safe(g, "item:cola", [GLUTEN]))


def brunchit_menu_with_unknown_dish():
    with open(SEED_PATH, encoding="utf-8") as f:
        data = json.load(f)
    data = copy.deepcopy(data)
    data["items"]["tortilla-casera"] = {
        "name": "Tortilla Casera", "category": "main", "kind": None, "price_eur": 9.0,
        "description": "", "aliases": ["tortilla casera", "tortilla"],
    }
    return data


class MenuLoaderTest(unittest.TestCase):
    def test_the_curated_menu_has_no_dish_without_data(self):
        with open(SEED_PATH, encoding="utf-8") as f:
            self.assertEqual(items_without_allergen_data(json.load(f)), [])

    def test_a_dish_without_data_is_reported(self):
        self.assertEqual(items_without_allergen_data(brunchit_menu_with_unknown_dish()), ["tortilla-casera"])

    def test_loading_such_a_menu_logs_a_warning(self):
        with self.assertLogs("examples.waiter_brain.brunchit_seed", level="WARNING") as logs:
            brunchit_consult(brunchit_menu_with_unknown_dish())
        self.assertIn("tortilla-casera", "\n".join(logs.output))


class ConsultUnknownTest(unittest.TestCase):
    def setUp(self):
        self.session = brunchit_consult(brunchit_menu_with_unknown_dish())
        self.vid = self.session.open("1").visit_id

    def test_the_guard_vetoes_it_with_zero_llm(self):
        self.session.handle(self.vid, "I'm coeliac")
        c = self.session.handle(self.vid, "Is the tortilla casera safe for me?")
        self.assertEqual(c.outcome, "HIT")
        self.assertEqual(c.vetoed["item:tortilla-casera"][GLUTEN], [UNKNOWN_SOURCE])
        self.assertNotIn("item:tortilla-casera", c.safe_alternatives)
        self.assertEqual(self.session.allergen_llm_calls(), 0)

    def test_a_miss_tells_the_model_the_allergens_are_unknown(self):
        asked = []
        session = brunchit_consult(brunchit_menu_with_unknown_dish(),
                                   resolver=lambda req: asked.append(req) or "Es suave.")
        vid = session.open("1").visit_id
        session.handle(vid, "No allergies")
        c = session.handle(vid, "Is the tortilla casera spicy?")
        self.assertEqual(c.outcome, "MISS")
        dish = asked[0]["context_slice"]["items"][0]
        self.assertEqual((dish["id"], dish["allergens"], dish["allergen_data"]),
                         ("item:tortilla-casera", [], "unknown"))

    def test_the_offline_fallback_never_calls_an_unknown_dish_allergen_free(self):
        from examples.waiter_brain.server import _counting_fallback
        unknown = {"name": "Tortilla Casera", "description": "", "allergens": [], "allergen_data": "unknown"}
        text = _counting_fallback({"context_slice": {"items": [unknown]}})
        self.assertNotIn("No consta ningún alérgeno", text)
        self.assertIn("consulta los alérgenos con el personal", text)
        known_free = dict(unknown, allergen_data="known")
        self.assertIn("No consta ningún alérgeno", _counting_fallback({"context_slice": {"items": [known_free]}}))

    def test_declared_allergen_free_water_is_still_offered(self):
        self.assertIn("item:agua-con-gas",
                      [s.item for s in rank(self.session.g, None, "drink", allergens=[GLUTEN])])


if __name__ == "__main__":
    unittest.main()
