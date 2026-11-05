import unittest

from examples.waiter_brain.nlu import RuleBasedUnderstander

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

    def test_asking_for_a_person(self):
        nlu = RuleBasedUnderstander(memory_waiter().g)
        for text in ("Can I speak to a human, please?", "Could you call the waiter?",
                     "I'd like to talk to a real person",
                     "Can I see the manager?", "Could someone from the staff come over?", "Can I get a waiter please?"):
            with self.subTest(text=text):
                self.assertEqual(nlu.understand(text).name, "call_staff")
        self.assertEqual(nlu.understand("A member of our party is allergic to nuts").name, "declare_allergy")
        for text in ("Two Estrellas please", "The bill please", "Is the salmon spicy?", "Can I see the desserts?",
                     "Is the paella enough for a person?", "We're two people, plus a person joining later",
                     "Your staff are lovely", "The staff were great, thanks", "Compliments to the manager!",
                     "Do you have a staff discount?", "Is that a manager's special?",
                     "Do you need someone to sign?", "I want someone to share the paella with",
                     "We want one person's portion", "I'd like to see the waiter's recommendation",
                     "Can I get a waiter's opinion on the wine?", "Can I get the person next to me a coke?"):
            with self.subTest(text=text):
                i = nlu.understand(text)
                self.assertNotEqual(i.name, "call_staff")
                self.assertFalse(i.staff)
        self.assertEqual(nlu.understand("Here you go, by the way the manager was lovely").name, "pay")

    def test_a_person_asked_for_alongside_another_request(self):
        nlu = RuleBasedUnderstander(memory_waiter().g)
        i = nlu.understand("Two Estrellas please, and get me the waiter")
        self.assertEqual((i.name, i.items, i.staff), ("order", [("item:estrella", 2)], True))
        # A question stays a question, even when the "?" belongs to the request for a person: nothing is ordered.
        i = nlu.understand("Two Estrellas and can I see the manager?")
        self.assertEqual((i.name, i.items, i.staff), ("describe", [("item:estrella", 2)], True))
        i = nlu.understand("Could you call the waiter? Also two colas")
        self.assertEqual((i.name, i.staff), ("describe", True))
        i = nlu.understand("Is the brownie ok for my nut allergy? Ask the manager")
        self.assertEqual((i.name, i.staff, i.declare), ("ask_allergens", True, ["allergen:nuts"]))

    def test_an_allergen_named_with_dishes_keeps_it_a_question(self):
        nlu = RuleBasedUnderstander(memory_waiter().g)
        open_q = {"allergy_question_open": True}
        for text, ctx in (("Nuts, two brownies, and can I see the manager?", open_q),
                          ("Nuts, and two Estrellas, and can I see the manager?", open_q),
                          ("Could I have the brownie? I'm allergic to nuts, can I see the waiter?", None),
                          ("Can I get the brownie and see the manager? I can't eat nuts", None),
                          ("Could you call the waiter? Could I have the prawns, is it safe for me?", None),
                          ("Can I see the manager, can I get a salad, are they ok for me?", None),
                          ("Two brownies, is that safe for me? Can I speak to a human?", None)):
            with self.subTest(text=text):
                i = nlu.understand(text, ctx)
                self.assertEqual((i.name, i.staff), ("ask_allergens", True))

    def test_an_allergy_named_while_asking_for_a_person_is_declared(self):
        nlu = RuleBasedUnderstander(memory_waiter().g)
        i = nlu.understand("No nuts please, get me the waiter")
        self.assertEqual((i.name, i.declare), ("call_staff", ["allergen:nuts"]))
        for text, allergen, ctx in (("Nuts. Can I speak to a human?", "allergen:nuts", {"allergy_question_open": True}),
                                    ("No nuts for me, can I talk to a real person?", "allergen:nuts", None),
                                    ("Gluten free please, can I get a member of staff?", "allergen:gluten", None)):
            with self.subTest(text=text):
                i = nlu.understand(text, ctx)
                self.assertEqual(i.name, "call_staff")
                self.assertEqual(i.declare, [allergen])

    def test_a_masked_card_mention_is_not_payment(self):
        nlu = RuleBasedUnderstander(memory_waiter().g)
        self.assertEqual(nlu.understand("I'll pay by card").name, "pay")  # unchanged
        for text in ("my card is [card]", "[card]", "card number [card] exp 12/27"):
            with self.subTest(text=text):
                self.assertNotEqual(nlu.understand(text).name, "pay")

    def test_kind_and_accents(self):
        nlu = RuleBasedUnderstander(memory_waiter().g)
        self.assertEqual(nlu.understand("Can you suggest a beer?").kind, "beer")
        self.assertEqual(nlu.understand("Un Albariño, por favor").items, [("item:albarino", 1)])

    def test_new_menu_item_is_understood_without_code_change(self):
        w = memory_waiter()
        from examples.waiter_brain.graph import FACT
        w.g.add_node("item:tiramisu", "item", FACT, name="Tiramisu", category="dessert", kind=None,
                     price=6.0, description="Coffee-soaked classic.", aliases=["tiramisu"])
        w.g.add_edge("restaurant:main", "serves", "item:tiramisu", FACT)
        self.assertEqual(RuleBasedUnderstander(w.g).understand("A tiramisu please").items, [("item:tiramisu", 1)])


if __name__ == "__main__":
    unittest.main()
