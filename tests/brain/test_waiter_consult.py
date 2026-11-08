"""FEAT-001: deterministic Brunchit seed loader.

Loads docs/brunchit-waiter-menu.json into a fresh neurons.Graph and asserts the
emitted FACT node/edge shapes match examples/waiter_brain/restaurant.py conventions so that
safety.py, recommender.py, consolidation.py and the stage helpers all work unchanged.
"""

import json
import os
import unittest

from neurons.graph import FACT, Graph
from examples.waiter_brain import safety
from examples.waiter_brain.brunchit_seed import seed_from_json

SEED_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "docs", "brunchit-waiter-menu.json",
)


def load(seed):
    g = Graph()
    added = seed_from_json(g, seed)
    return g, added


class BrunchitSeedShapeTest(unittest.TestCase):
    def setUp(self):
        self.graph, self.added = load(SEED_PATH)

    def test_seed_from_path_returns_true(self):
        self.assertTrue(self.added)

    def test_seed_accepts_parsed_dict(self):
        with open(SEED_PATH) as fh:
            data = json.load(fh)
        g = Graph()
        self.assertTrue(seed_from_json(g, data))
        self.assertIsNotNone(g.node("restaurant:main"))

    def test_restaurant_node(self):
        r = self.graph.node("restaurant:main")
        self.assertIsNotNone(r)
        self.assertEqual(r.type, "restaurant")
        self.assertEqual(r.layer, FACT)
        self.assertEqual(r.props["name"], "Brunchit Chueca")
        self.assertIn("version", r.props)

    def test_allergen_nodes_with_aliases_and_label(self):
        gluten = self.graph.node("allergen:gluten")
        self.assertEqual(gluten.type, "allergen")
        self.assertEqual(gluten.layer, FACT)
        self.assertEqual(gluten.props["name"], "gluten")
        self.assertIn("celiaco", gluten.props["aliases"])
        self.assertEqual(gluten.props["label"], "gluten")
        # allergy_labels override
        self.assertEqual(self.graph.node("allergen:nuts").props["label"], "nut")
        self.assertEqual(self.graph.node("allergen:sulphites").props["label"], "sulphite")

    def test_ingredient_has_allergen_edge(self):
        self.assertIsNotNone(self.graph.node("ingredient:mozzarella"))
        dsts = {e.dst for e in self.graph.out("ingredient:mozzarella", "has_allergen")}
        self.assertIn("allergen:dairy", dsts)
        # a gluten+egg bread
        challah = {e.dst for e in self.graph.out("ingredient:pan-challah", "has_allergen")}
        self.assertEqual(challah, {"allergen:gluten", "allergen:egg"})
        # soy from tofu
        tofu = {e.dst for e in self.graph.out("ingredient:tofu-ahumado", "has_allergen")}
        self.assertEqual(tofu, {"allergen:soy"})

    def test_item_node_props(self):
        item = self.graph.node("item:croque-madame")
        self.assertEqual(item.type, "item")
        self.assertEqual(item.layer, FACT)
        self.assertEqual(item.props["name"], "Croque Madame")
        self.assertEqual(item.props["category"], "main")
        self.assertIsNone(item.props["kind"])  # kind null -> None
        self.assertEqual(item.props["price"], 14.5)  # price_eur -> price
        self.assertIn("description", item.props)
        self.assertIn("croque", item.props["aliases"])

    def test_item_kind_mapped_when_present(self):
        self.assertEqual(self.graph.node("item:zumo-green-detox").props["kind"], "juice")
        self.assertEqual(self.graph.node("item:cafe-con-leche").props["kind"], "coffee")

    def test_restaurant_serves_items(self):
        served = {e.dst for e in self.graph.out("restaurant:main", "serves")}
        self.assertIn("item:croque-madame", served)
        self.assertIn("item:agua-con-gas", served)
        self.assertEqual(len(served), 10)  # all items in the JSON

    def test_item_contains_ingredient_edge(self):
        contains = {e.dst for e in self.graph.out("item:croque-madame", "contains")}
        self.assertIn("ingredient:mozzarella", contains)
        self.assertIn("ingredient:pan-challah", contains)

    def test_item_direct_has_allergen_edge(self):
        pancakes = {e.dst for e in self.graph.out("item:pancakes", "has_allergen")}
        self.assertIn("allergen:dairy", pancakes)
        cafe = {e.dst for e in self.graph.out("item:cafe-con-leche", "has_allergen")}
        self.assertIn("allergen:dairy", cafe)

    def test_pairs_with_fact_edges_with_weight(self):
        e = self.graph.edge("item:next-level-avo-toast", "pairs_with", "item:zumo-green-detox", FACT)
        self.assertIsNotNone(e)
        self.assertEqual(e.layer, FACT)
        self.assertEqual(e.weight, 0.9)

    def test_pairings_comment_key_skipped(self):
        # a "_comment" key under pairings must not create an item edge
        for e in self.graph.out("item:_comment"):
            self.fail("unexpected edge from _comment pairing key")
        self.assertIsNone(self.graph.node("item:_comment"))

    def test_stage_nodes_and_next_edges(self):
        greeting = self.graph.node("stage:GREETING")
        self.assertEqual(greeting.type, "stage")
        self.assertEqual(greeting.props["order"], 0)
        self.assertIsNone(greeting.props["category"])
        self.assertIn("Brunchit", greeting.props["prompt"])
        drinks = self.graph.node("stage:DRINKS")
        self.assertEqual(drinks.props["category"], "drink")
        # order follows list order
        self.assertEqual(self.graph.node("stage:MAINS").props["order"], 3)
        # next edges chain the flow
        nxt = {e.dst for e in self.graph.out("stage:ALLERGIES", "next")}
        self.assertIn("stage:DRINKS", nxt)

    def test_tables_seeded(self):
        tables = self.graph.find(type="table")
        self.assertEqual(len(tables), 12)
        has_table = {e.dst for e in self.graph.out("restaurant:main", "has_table")}
        self.assertEqual(len(has_table), 12)

    def test_idempotent_second_seed_is_noop(self):
        again = seed_from_json(self.graph, SEED_PATH)
        self.assertFalse(again)


class BrunchitSafetyTest(unittest.TestCase):
    """The loaded graph answers allergen queries deterministically via safety.py."""

    def setUp(self):
        self.graph, _ = load(SEED_PATH)

    def test_gluten_conflicts_with_croque_madame(self):
        conf = safety.conflicts(self.graph, "item:croque-madame", ["allergen:gluten"])
        self.assertTrue(conf)
        self.assertIn("allergen:gluten", conf)

    def test_gluten_conflicts_with_avo_toast(self):
        self.assertFalse(
            safety.is_safe(self.graph, "item:next-level-avo-toast", ["allergen:gluten"])
        )

    def test_shakshuka_and_tofu_scramble_are_not_gluten_free(self):
        # Both mains are built on pan-masa-madre (gluten) in the actual JSON, so
        # despite the feature's prose they are NOT gluten-safe. Assert the truth.
        self.assertFalse(safety.is_safe(self.graph, "item:shakshuka", ["allergen:gluten"]))
        self.assertFalse(safety.is_safe(self.graph, "item:tofu-scramble", ["allergen:gluten"]))

    def test_exactly_one_main_is_gluten_free(self):
        mains = [n.id for n in self.graph.find(type="item") if n.props.get("category") == "main"]
        self.assertTrue(mains)
        gluten_safe = [mid for mid in mains
                       if safety.is_safe(self.graph, mid, ["allergen:gluten"])]
        # FEAT-001: exactly one gluten-free main exists; it is Huevos Rotos con Aguacate.
        self.assertEqual(gluten_safe, ["item:huevos-rotos"])
        # Every other main still carries gluten (via its bread).
        for mid in mains:
            if mid == "item:huevos-rotos":
                continue
            self.assertFalse(
                safety.is_safe(self.graph, mid, ["allergen:gluten"]),
                f"{mid} unexpectedly gluten-free",
            )

    def test_huevos_rotos_is_a_gluten_free_main_with_egg(self):
        item = self.graph.node("item:huevos-rotos")
        self.assertIsNotNone(item)
        self.assertEqual(item.props["category"], "main")
        self.assertEqual(item.props["price"], 12.5)
        contains = {e.dst for e in self.graph.out("item:huevos-rotos", "contains")}
        self.assertIn("ingredient:huevo", contains)
        self.assertIn("ingredient:patata", contains)
        # Safe for a celiac, but honestly carries egg (via the huevo ingredient).
        self.assertTrue(safety.is_safe(self.graph, "item:huevos-rotos", ["allergen:gluten"]))
        self.assertFalse(safety.is_safe(self.graph, "item:huevos-rotos", ["allergen:egg"]))

    def test_cafe_con_leche_has_dairy_flat_white_avena_safe(self):
        self.assertFalse(safety.is_safe(self.graph, "item:cafe-con-leche", ["allergen:dairy"]))
        self.assertTrue(safety.is_safe(self.graph, "item:flat-white-avena", ["allergen:dairy"]))
        self.assertTrue(safety.is_safe(self.graph, "item:agua-con-gas", ["allergen:dairy"]))

    def test_tofu_scramble_has_soy(self):
        self.assertFalse(safety.is_safe(self.graph, "item:tofu-scramble", ["allergen:soy"]))


if __name__ == "__main__":
    unittest.main()
