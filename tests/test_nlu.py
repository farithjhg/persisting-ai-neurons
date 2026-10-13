import unittest

from waiter_brain.nlu import RuleBasedUnderstander

from helpers import memory_waiter

CASES = [
    ("Hello!", "greet", [], []),
    ("A sparkling water please", "order", [("item:sparkling-water", 1)], []),
    ("Two Estrellas please", "order", [("item:estrella", 2)], []),
    ("3 IPAs and a cola", "order", [("item:ipa", 3), ("item:cola", 1)], []),
    ("I'll have the ribeye steak", "order", [("item:ribeye-steak", 1)], []),
    ("Actually, I'd prefer the Rioja", "order", [("item:rioja", 1)], []),
    ("What's in the garlic prawns?", "describe", [("item:garlic-prawns", 1)], []),
    ("Tell me about the risotto", "describe", [("item:mushroom-risotto", 1)], []),
    ("Is the salmon spicy?", "describe", [("item:grilled-salmon", 1)], []),
    ("Does the chocolate brownie contain nuts?", "ask_allergens", [("item:chocolate-brownie", 1)], ["allergen:nuts"]),
    ("Is the salmon gluten free?", "ask_allergens", [("item:grilled-salmon", 1)], ["allergen:gluten"]),
    ("What are the allergens in the risotto?", "ask_allergens", [("item:mushroom-risotto", 1)], []),
    ("Is the pear salad safe for me?", "ask_allergens", [("item:pear-walnut-salad", 1)], []),
    ("I'm allergic to nuts", "declare_allergy", [], ["allergen:nuts"]),
    ("I have a gluten allergy", "declare_allergy", [], ["allergen:gluten"]),
    ("Which wine would you recommend with the steak?", "recommend", [("item:ribeye-steak", 1)], []),
    ("Can you suggest a beer?", "recommend", [], []),
    ("Can I see the desserts?", "ask_menu", [], []),
    ("What do you have for starters?", "ask_menu", [], []),
    ("Yes please", "accept", [], []),
    ("No thanks, something else", "reject", [], []),
    ("No dessert, thanks", "skip", [], []),
    ("That's all", "skip", [], []),
    ("The bill please", "ask_bill", [], []),
    ("I'll pay by card", "pay", [], []),
    ("Here you go", "pay", [], []),
    ("Do you have parking?", "unknown", [], []),
]


class UnderstandTest(unittest.TestCase):
    def test_utterances(self):
        nlu = RuleBasedUnderstander(memory_waiter().g)
        for text, name, items, allergens in CASES:
            with self.subTest(text=text):
                i = nlu.understand(text)
                self.assertEqual(i.name, name)
                self.assertEqual(i.items, items)
                self.assertEqual(i.allergens, allergens)

    def test_kind_and_accents(self):
        nlu = RuleBasedUnderstander(memory_waiter().g)
        self.assertEqual(nlu.understand("Can you suggest a beer?").kind, "beer")
        self.assertEqual(nlu.understand("Un Albariño, por favor").items, [("item:albarino", 1)])

    def test_new_menu_item_is_understood_without_code_change(self):
        w = memory_waiter()
        from waiter_brain.graph import FACT
        w.g.add_node("item:tiramisu", "item", FACT, name="Tiramisu", category="dessert", kind=None,
                     price=6.0, description="Coffee-soaked classic.", aliases=["tiramisu"])
        w.g.add_edge("restaurant:main", "serves", "item:tiramisu", FACT)
        self.assertEqual(RuleBasedUnderstander(w.g).understand("A tiramisu please").items, [("item:tiramisu", 1)])


if __name__ == "__main__":
    unittest.main()
