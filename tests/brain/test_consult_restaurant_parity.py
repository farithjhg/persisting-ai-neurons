"""Safety parity: the restaurant pack on the generic consult core decides exactly as the waiter's own guard did.

The waiter held its allergen rules in code (``examples/waiter_brain/safety.py``, the allergen-topic words and the
allergen-claim filter). The restaurant pack (``examples/packs/restaurant.json``) holds them as data. Loaded into a
plain brain, ``ConsultBrain.check`` must give the waiter's verdict for every dish and every declared allergy, missing
data must never be allowed, and the learn policy must keep allergen questions and allergen claims out of memory.
No model is called anywhere: allergen turns cost 0 LLM calls by construction.
"""

import itertools
import json
import os
import secrets
import threading
import unittest

from examples.waiter_brain import safety
from examples.waiter_brain.answer_memory import makes_allergen_claim
from examples.packs.build_restaurant import build
from examples.waiter_brain.brunchit_seed import seed_from_json
from neurons import ConsultBrain, ConsultError
from neurons.graph import Graph
from neurons.pack import Admin, load
from neurons.server import make_server

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MENU = os.path.join(ROOT, "docs", "brunchit-waiter-menu.json")
PACK = os.path.join(ROOT, "examples", "packs", "restaurant.json")


def loaded_brain(pack=None):
    """A plain brain with the restaurant pack (or ``pack``) loaded through the admin API, as a deployment would."""
    if pack is None:
        with open(PACK, encoding="utf-8") as fh:
            pack = json.load(fh)
    graph, admin_token = Graph(), secrets.token_urlsafe(16)
    server = make_server(graph, secrets.token_urlsafe(16), "r", admin_token=admin_token)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        load(pack, Admin(f"http://127.0.0.1:{server.server_address[1]}", "r", admin_token))
    finally:
        server.shutdown()
        server.server_close()
    return graph


class RuleParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(MENU, encoding="utf-8") as fh:
            menu = json.load(fh)
        # The menu has allergen data for every dish; one without any is added on both sides, so missing data is
        # compared too.
        menu["items"]["chef-special"] = {"name": "Chef's Special", "category": "main", "price_eur": 16.0,
                                         "ingredients": [], "direct_allergens": [], "aliases": ["special"]}
        cls.waiter = Graph()
        seed_from_json(cls.waiter, menu)
        cls.brain = ConsultBrain(loaded_brain(build(menu)))
        cls.items = [f"item:{k}" for k in menu["items"]]
        cls.allergens = [f"allergen:{a}" for a in menu["allergens"]]

    def expected(self, item, allergens):
        found = safety.conflicts(self.waiter, item, allergens)
        if not found:
            return "allowed"
        return "unknown" if safety.is_unknown(found) else "vetoed"

    def test_every_dish_against_every_single_allergy(self):
        for allergen in self.allergens:
            results = self.brain.check("menu", self.items, properties=[allergen])["results"]
            for result in results:
                self.assertEqual(result["verdict"], self.expected(result["item"], [allergen]),
                                 f"{result['item']} with {allergen}")

    def test_every_dish_against_every_pair_of_allergies(self):
        for pair in itertools.combinations(self.allergens, 2):
            results = self.brain.check("menu", self.items, properties=list(pair))["results"]
            for result in results:
                self.assertEqual(result["verdict"], self.expected(result["item"], list(pair)),
                                 f"{result['item']} with {pair}")

    def test_the_vetoed_path_names_the_same_allergens_as_the_waiter(self):
        for item in self.items:
            if not safety.has_allergen_data(self.waiter, item):
                continue
            generic = self.brain.check("menu", [item], properties=self.allergens)["results"][0]
            self.assertEqual(set(generic["matched"]), set(safety.allergens_of(self.waiter, item)), item)

    def test_missing_data_is_never_allowed(self):
        unknown = [i for i in self.items if not safety.has_allergen_data(self.waiter, i)]
        self.assertTrue(unknown, "the menu should hold at least one dish without allergen data")
        for item in unknown:
            for allergen in self.allergens:
                verdict = self.brain.check("menu", [item], properties=[allergen])["results"][0]["verdict"]
                self.assertEqual(verdict, "unknown", f"{item} with {allergen}")

    def test_safe_alternatives_match_the_waiters_safe_dishes(self):
        groups = {}
        for item in self.items:
            groups.setdefault(self.waiter.node(item).props.get("category"), []).append(item)
        for allergen in self.allergens:
            for group, members in groups.items():
                expected = sorted(i for i in members if safety.is_safe(self.waiter, i, [allergen]))
                got = self.brain.alternatives("menu", group, properties=[allergen], limit=200)["items"]
                self.assertEqual(got, expected, f"{group} with {allergen}")

    def test_no_declared_allergy_allows_everything_the_menu_has(self):
        results = self.brain.check("menu", self.items, properties=[])["results"]
        self.assertEqual({r["verdict"] for r in results}, {"allowed"})


class PolicyParityTest(unittest.TestCase):
    def setUp(self):
        self.brain = ConsultBrain(loaded_brain())

    def learnable(self, text, labels):
        return self.brain.recall(text, "en", context={"labels": labels})["learn_key"]

    def test_an_allergen_topic_is_never_learnable(self):
        result = self.brain.recall("Does the croque madame contain egg?", "en",
                                   context={"labels": ["item:croque-madame", "topic:allergen"]})
        self.assertEqual((result["outcome"], result["reason"], result["learn_key"]), ("MISS", "not_learnable", None))

    def refused(self, answer):
        key = self.learnable("Is the croque madame spicy?", ["item:croque-madame"])
        try:
            self.brain.learn(key, answer)
        except ConsultError as exc:
            self.assertEqual(exc.code, "refused_by_policy", answer)
            return True
        self.brain.forget(key)
        return False

    def test_every_allergen_claim_the_waiter_refuses_is_refused(self):
        """A corpus: the waiter's own examples, phrasings found in review, and every allergen spelling of the menu in
        claim templates. Whatever the waiter's filter refuses, the core refuses too."""
        with open(MENU, encoding="utf-8") as fh:
            spellings = sorted({s for aliases in json.load(fh)["allergens"].values() for s in aliases})
        corpus = ["It is gluten-free.", "The dish is free from the major allergens.", "It doesn't contain nuts.",
                  "Es apto para celíacos.", "No contiene alérgenos.", "Lo preparamos sin gluten.",
                  "Not spicy at all, and it is gluten-free.",
                  "It doesn't contain anything you need to worry about.", "No lleva nada que te haga daño.",
                  "Libre de trazas.", "Contains no traces.", "It contains no cacahuetes.", "Contains no milks.",
                  "Es apto para alérgicos.", "Safe for anyone with an allergy.", "Suitable for coeliacs."]
        for spelling in spellings:
            corpus += [f"It is {spelling}-free.", f"No contiene {spelling}.", f"It doesn't contain {spelling}.",
                       f"Contains no {spelling}.", f"Free from {spelling}.", f"Sin {spelling}.",
                       f"Libre de {spelling}."]
        claims = [c for c in corpus if makes_allergen_claim(c)]
        self.assertGreater(len(claims), 100)
        missed = [c for c in claims if not self.refused(c)]
        self.assertEqual(missed, [])

    def test_answers_naming_an_allergen_are_refused_even_without_a_claim(self):
        """Stricter than the waiter: an answer that names an allergen at all is not learned (it may be served to a
        table the allergen matters to, and only the rule engine may speak about allergens)."""
        for answer in ("Un guiso de callos con patata y maní.", "A croque with a baked egg.", "Served with fresh milk.",
                       "Con gambas al ajillo.", "Это блюдо с орехами.", "含有花生。"):
            self.assertTrue(self.refused(answer), answer)

    def test_answers_without_allergens_are_learned(self):
        for answer in ("A toasted sandwich with bacon and a mild sauce.", "Un guiso de callos con patata.",
                       "It is not spicy.", "Our most popular brunch dish."):
            self.assertFalse(makes_allergen_claim(answer), answer)
            self.assertFalse(self.refused(answer), answer)

    def test_a_learned_recommendation_is_not_served_to_a_table_it_is_unsafe_for(self):
        key = self.learnable("What do you recommend for brunch?", [])
        self.brain.learn(key, "Our favourite is the Croque Madame.")
        table = self.brain.open_session()["session"]
        self.brain.declare(table, ["allergen:egg"])
        withheld = self.brain.recall("What do you recommend for brunch?", "en", session=table)
        self.assertEqual((withheld["outcome"], withheld["reason"]), ("MISS", "rule"))
        vegan_table = self.brain.open_session()["session"]
        self.brain.declare(vegan_table, ["allergen:fish"])
        served = self.brain.recall("What do you recommend for brunch?", "en", session=vegan_table)
        self.assertEqual(served["outcome"], "HIT")

    def test_a_declared_allergy_can_not_be_taken_back_by_a_turn(self):
        table = self.brain.open_session()["session"]
        self.brain.declare(table, ["allergen:nuts"])
        self.brain.declare(table, [])
        self.assertEqual(self.brain.session(table)["declared"], ["allergen:nuts"])


if __name__ == "__main__":
    unittest.main()
