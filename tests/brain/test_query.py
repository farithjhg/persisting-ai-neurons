"""Deterministic graph query engine tests across the Virtual Waiter and E-commerce/Support use cases."""

import unittest

from neurons import EpisodeBrain, FACT, declare_constraint, declare_signal, query_graph

from brain.fakes import memory_graph


def seed_waiter(g):
    g.add_node("restaurant:main", "restaurant", FACT, name="La Neurona")
    for nid, name in (("allergen:nuts", "Nuts"), ("allergen:dairy", "Dairy"), ("allergen:gluten", "Gluten")):
        g.add_node(nid, "allergen", FACT, name=name)
    for nid, name, allergen in (
        ("ingredient:walnut", "Walnut", "allergen:nuts"),
        ("ingredient:butter", "Butter", "allergen:dairy"),
        ("ingredient:barley", "Barley", "allergen:gluten"),
    ):
        g.add_node(nid, "ingredient", FACT, name=name)
        g.add_edge(nid, "has_allergen", allergen, FACT)

    items = [
        ("item:ribeye-steak", {"name": "Ribeye Steak", "category": "main", "price": 28.0, "aliases": ["steak", "ribeye"]}),
        ("item:mushroom-risotto", {"name": "Mushroom Risotto", "category": "main", "price": 19.5, "vegetarian": True, "aliases": ["risotto"]}),
        ("item:grilled-sea-bass", {"name": "Grilled Sea Bass", "category": "main", "price": 24.0, "aliases": ["sea bass"]}),
        ("item:malbec", {"name": "Malbec Reserve", "category": "drink", "kind": "wine", "price": 8.5, "aliases": ["malbec"]}),
        ("item:rioja", {"name": "Rioja Crianza", "category": "drink", "kind": "wine", "price": 7.5, "aliases": ["rioja"]}),
        ("item:chocolate-brownie", {"name": "Chocolate Brownie", "category": "dessert", "price": 8.0, "aliases": ["brownie"]}),
        ("item:lemon-sorbet", {"name": "Lemon Sorbet", "category": "dessert", "price": 6.5, "aliases": ["sorbet"]}),
    ]
    for nid, props in items:
        g.add_node(nid, "item", FACT, **props)
        g.add_edge("restaurant:main", "serves", nid, FACT, weight=1.0)

    g.add_edge("item:mushroom-risotto", "contains", "ingredient:butter", FACT)
    g.add_edge("item:chocolate-brownie", "contains", "ingredient:walnut", FACT)
    g.add_edge("item:ribeye-steak", "pairs_with", "item:malbec", FACT, weight=0.9)
    g.add_edge("item:ribeye-steak", "pairs_with", "item:rioja", FACT, weight=0.6)

    declare_constraint(
        g,
        "constraint:allergens",
        paths=[["contains", "has_allergen"], ["has_allergen"]],
        record="declares_allergy",
        shape="path",
        expect="absent",
        owner="usecase:waiter",
        engine="constraint/v1",
    )
    declare_signal(g, "signal:pairing-accepted", on="accepted", relation="pairs_with", delta=0.4)
    declare_signal(g, "signal:pairing-rejected", on="rejected", relation="pairs_with", delta=-0.2)
    return g


def seed_ecommerce_support(g):
    g.add_node("brand:brunchit", "brand", FACT, name="BrunchIt", aliases=["brunch it"])
    g.add_node("branch:brunchit-chueca", "branch", FACT, name="BrunchIt Chueca", city="Madrid", seats=45)
    g.add_node("branch:brunchit-maria-de-molina", "branch", FACT, name="BrunchIt Maria de Molina", city="Madrid", seats=60)
    g.add_edge("branch:brunchit-chueca", "belongs_to", "brand:brunchit", FACT)
    g.add_edge("branch:brunchit-maria-de-molina", "belongs_to", "brand:brunchit", FACT)

    g.add_node("issue:slow-sync", "issue", FACT, name="Application sync is slow", aliases=["slow synchronization", "sync lag"])
    g.add_node("solution:restart-app", "solution", FACT, name="Restart the application", tier="self-service")
    g.add_node("solution:rebuild-cache", "solution", FACT, name="Rebuild cache from the service", tier="network")
    g.add_node("environment:offline", "environment", FACT, name="No network connection", aliases=["offline"])

    g.add_edge("issue:slow-sync", "helps_with", "solution:rebuild-cache", FACT, weight=0.6)
    g.add_edge("issue:slow-sync", "helps_with", "solution:restart-app", FACT, weight=0.5)
    g.add_edge("solution:rebuild-cache", "incompatible_with", "environment:offline", FACT, weight=1.0)

    declare_constraint(
        g,
        "constraint:offline",
        paths=[["incompatible_with"]],
        record="environment",
        shape="path",
        expect="absent",
        owner="usecase:support",
        engine="constraint/v1",
    )
    declare_signal(g, "signal:accepted", on="accepted", relation="helps_with", delta=0.2)
    declare_signal(g, "signal:rejected", on="rejected", relation="helps_with", delta=-0.1)
    return g


class VirtualWaiterQueryTest(unittest.TestCase):
    def setUp(self):
        self.g = seed_waiter(memory_graph())
        self.brain = EpisodeBrain(self.g)

    def test_count_and_filter_dishes_by_category_and_price(self):
        mains_under_25 = query_graph(self.g, {
            "start": {"type": "item", "where": {"category": "main", "price": {"<=": 25.0}}},
            "select": "nodes",
        })
        self.assertEqual([n["id"] for n in mains_under_25["items"]], ["item:grilled-sea-bass", "item:mushroom-risotto"])

        count_res = query_graph(self.g, {
            "start": {"type": "item", "where": {"category": "main"}},
            "select": "count",
        })
        self.assertEqual(count_res, {"select": "count", "count": 3, "total": 3})

    def test_multi_hop_allergen_traversal(self):
        nut_dishes = query_graph(self.g, {
            "start": {"ids": ["allergen:nuts"]},
            "traverse": [
                {"rel": "has_allergen", "direction": "in", "type": "ingredient"},
                {"rel": "contains", "direction": "in", "type": "item"},
            ],
            "select": "nodes",
        })
        self.assertEqual([n["id"] for n in nut_dishes["items"]], ["item:chocolate-brownie"])

    def test_suggest_with_query_enforces_allergens_and_learns_wine_pairings(self):
        wine_query = {
            "start": {"ids": ["item:ribeye-steak"]},
            "traverse": [{"rel": "pairs_with", "direction": "out", "type": "item", "where": {"kind": "wine"}}],
        }
        ep1 = self.brain.open_episode("visit", context={"table": "4"})
        self.brain.record(ep1, "declares_allergy", mentions=["allergen:nuts"])

        # Dessert query discovers both desserts from restaurant:main -> serves -> item(category=dessert),
        # and the Brain deterministically vetoes the brownie.
        dessert_res = self.brain.suggest(ep1, "dessert", query={
            "start": {"ids": ["restaurant:main"]},
            "traverse": [{"rel": "serves", "type": "item", "where": {"category": "dessert"}}],
        })
        self.assertEqual(dessert_res["winner"]["item"], "item:lemon-sorbet")
        self.assertEqual([v["item"] for v in dessert_res["vetoed"]], ["item:chocolate-brownie"])

        # Wine pairing query for ribeye-steak: malbec (0.9) beats rioja (0.6) initially.
        s1 = self.brain.suggest(ep1, "wine", for_item="item:ribeye-steak", query=wine_query)
        self.assertEqual(s1["winner"]["item"], "item:malbec")
        self.brain.settle(ep1, s1["suggestion"], "rejected")
        s2 = self.brain.suggest(ep1, "wine", for_item="item:ribeye-steak", query=wine_query)
        self.assertEqual(s2["winner"]["item"], "item:rioja")
        self.brain.settle(ep1, s2["suggestion"], "accepted")
        self.brain.close_episode(ep1, "paid")

        # Next table: rioja (0.6 + 0.4 = 1.0) now outranks malbec (0.9 - 0.2 = 0.7).
        ep2 = self.brain.open_episode("visit", context={"table": "7"})
        s3 = self.brain.suggest(ep2, "wine", for_item="item:ribeye-steak", query=wine_query)
        self.assertEqual(s3["winner"]["item"], "item:rioja")
        self.assertEqual(s3["winner"]["score"], 1.0)


class EcommerceSupportQueryTest(unittest.TestCase):
    def setUp(self):
        self.g = seed_ecommerce_support(memory_graph())
        self.brain = EpisodeBrain(self.g)

    def test_count_branches_for_brand_without_llm(self):
        res = query_graph(self.g, {
            "start": {"type": "brand", "text": "BrunchIt"},
            "traverse": [{"rel": "belongs_to", "direction": "in", "type": "branch"}],
            "select": "count",
        })
        self.assertEqual(res["count"], 2)

    def test_support_troubleshooting_via_query_and_paths(self):
        matched_issue = query_graph(self.g, {
            "start": {"type": "issue", "text": "slow synchronization"},
            "select": "nodes",
        })
        self.assertEqual([n["id"] for n in matched_issue["items"]], ["issue:slow-sync"])

        solution_query = {
            "start": {"ids": ["issue:slow-sync"]},
            "traverse": [{"rel": "helps_with", "direction": "out", "type": "solution"}],
        }
        ep1 = self.brain.open_episode("support")
        self.brain.record(ep1, "environment", mentions=["environment:offline"])
        sug = self.brain.suggest(ep1, "solution", for_item="issue:slow-sync", query=solution_query)
        self.assertEqual(sug["winner"]["item"], "solution:restart-app")
        self.assertEqual([v["item"] for v in sug["vetoed"]], ["solution:rebuild-cache"])
        self.brain.settle(ep1, sug["suggestion"], "accepted")
        self.brain.close_episode(ep1, "resolved")

        paths = query_graph(self.g, {
            **solution_query,
            "select": "paths",
        })
        by_dst = {p["nodes"][-1]: p for p in paths["items"]}
        self.assertEqual(by_dst["solution:restart-app"]["prior"], 0.5)
        self.assertEqual(by_dst["solution:restart-app"]["learned"], 0.2)


if __name__ == "__main__":
    unittest.main()
