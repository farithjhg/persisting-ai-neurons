"""One classification by Claude never has a lasting effect on its own: a payment, a table's "no allergies" and a
dish's popularity change only when the keyword matcher (or the waiter's own rules) agrees. Each class starts with the
repro that failed before the fix. Claude is a fake client: scripted answers for some messages; any other message
makes it fail, so the keyword matcher answers it, as it does in production."""

import json
import logging
import unittest
from types import SimpleNamespace

from examples.waiter_brain import Graph, Waiter
from examples.waiter_brain.graph import LEARNED
from examples.waiter_brain.llm import LLMUnderstander


def result(intent, items=(), no_allergies=False, sentiment="none"):
    return {"intent": intent, "items": [{"item": i, "qty": q} for i, q in items], "allergens": [], "kind": "none",
            "category": "none", "no_allergies": no_allergies, "sentiment": sentiment}


class ScriptedClaude:
    def __init__(self, script):
        self.script = script
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        said = request["messages"][-1]["content"].rsplit("Customer's new message: ", 1)[1]
        if said not in self.script:
            raise ConnectionError("not scripted: the keyword matcher answers")
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps(self.script[said]))])


class CorroborationTestCase(unittest.TestCase):
    script = {}

    def setUp(self):
        logging.disable(logging.WARNING)  # the scripted fallbacks are expected
        self.addCleanup(logging.disable, logging.NOTSET)
        g = Graph()
        self.waiter = Waiter(g)
        self.waiter.nlu = LLMUnderstander(g, client=ScriptedClaude(self.script))

    def visit(self, *lines, table=1):
        vid = self.waiter.open_visit(table).visit_id
        reply = None
        for text in lines:
            reply = self.waiter.handle(vid, text)
        return vid, reply

    def props(self, vid):
        return self.waiter.g.node(vid).props


class PaymentNeedsAgreementTest(CorroborationTestCase):
    script = {"I think we're ready to settle up": result("pay"), "Card": result("pay"), "Here you go": result("pay")}

    def test_a_payment_only_claude_hears_shows_the_bill_instead_of_closing(self):
        vid, r = self.visit("No allergies", "A cola please", "I think we're ready to settle up")
        self.assertEqual(self.props(vid)["status"], "open")
        self.assertEqual(r.intent, "ask_bill")
        self.assertIn("Total", r.text)
        self.assertIn("How would you like to pay?", r.text)

    def test_the_payment_that_follows_closes_the_visit(self):
        vid, _ = self.visit("No allergies", "A cola please", "I think we're ready to settle up", "Card")
        self.assertEqual((self.props(vid)["status"], self.props(vid)["outcome"]), ("closed", "paid"))

    def test_a_payment_both_hear_still_closes_without_asking_for_the_bill(self):
        vid, _ = self.visit("No allergies", "A cola please", "Here you go")
        self.assertEqual((self.props(vid)["status"], self.props(vid)["outcome"]), ("closed", "paid"))



class NoAllergiesNeedsAgreementTest(CorroborationTestCase):
    script = {"Nobody here is allergic to anything": result("no_allergies", no_allergies=True),
              "Two Estrellas, we can eat anything": result("order", [("item:estrella", 2)], no_allergies=True),
              "Nah, we're sorted": result("reject"),
              "Nah, we don't need to": result("skip"),
              "None of us, thanks": result("no_allergies", no_allergies=True),
              "No, well actually I'm allergic to nuts": result("no_allergies", no_allergies=True)}

    def test_no_allergies_only_claude_hears_is_asked_again(self):
        vid, r = self.visit("Nobody here is allergic to anything")
        self.assertEqual(r.intent, "confirm_allergies")
        self.assertIn("Just to be sure", r.text)
        self.assertEqual(self.props(vid)["allergy_check"], "pending")
        self.assertTrue(self.props(vid)["allergy_question_open"])

    def test_the_answer_to_asking_again_is_recorded(self):
        vid, _ = self.visit("Nobody here is allergic to anything")
        self.assertEqual(self.props(vid)["allergy_check"], "pending")
        self.waiter.handle(vid, "No allergies")
        self.assertEqual(self.props(vid)["allergy_check"], "none")

    def test_an_order_carrying_claudes_flag_is_placed_but_doesnt_confirm(self):
        vid, r = self.visit("Two Estrellas, we can eat anything")
        self.assertEqual(self.waiter.bill(vid)["total"], 8.0)
        self.assertEqual(self.props(vid)["allergy_check"], "pending")
        self.assertIn("does anyone at the table have any food allergies", r.text)  # asked once more, as today

    def test_a_decline_or_skip_only_claude_hears_while_the_question_is_open_is_asked_again(self):
        for i, text in enumerate(("Nah, we're sorted", "Nah, we don't need to")):
            with self.subTest(text=text):
                vid, r = self.visit(text, table=i + 1)
                self.assertEqual(self.props(vid)["allergy_check"], "pending")
                self.assertIn("Just to be sure", r.text)

    def test_no_allergies_both_hear_is_recorded_straight_away(self):
        vid, _ = self.visit("None of us, thanks")
        self.assertEqual(self.props(vid)["allergy_check"], "none")

    def test_an_allergy_still_beats_a_contradictory_no(self):
        vid, r = self.visit("No, well actually I'm allergic to nuts")
        self.assertEqual(self.props(vid)["allergy_check"], "declared")
        self.assertNotIn("Just to be sure", r.text)

    def test_a_settled_allergy_check_isnt_asked_again(self):
        vid, _ = self.visit("No allergies", "A cola please")
        r = self.waiter.handle(vid, "Nobody here is allergic to anything")
        self.assertNotIn("Just to be sure", r.text)
        self.assertEqual(self.props(vid)["allergy_check"], "none")

    def test_asking_again_later_in_the_meal_asks_once_and_keeps_the_question_open(self):
        vid, _ = self.visit("A cola please", "The garlic prawns please")  # skipped the question; reminded once
        r = self.waiter.handle(vid, "Nobody here is allergic to anything")
        self.assertEqual(r.text.count("food allergies or intolerances"), 1)
        self.assertEqual(self.props(vid)["allergy_check"], "pending")
        self.assertTrue(self.props(vid)["allergy_question_open"])


class FeedbackWithoutSentimentIsNeutralTest(CorroborationTestCase):
    script = {"The steak was certainly interesting": result("feedback", [("item:ribeye-steak", 1)])}
    ORDERED = ("No allergies", "The ribeye please", "No thanks", "No thanks")

    def popularity(self, item="item:ribeye-steak"):
        g = self.waiter.g
        return g.effective_weight("restaurant:main", "popular", item) if g.edge("restaurant:main", "popular", item,
                                                                               LEARNED) else 0.0

    def test_feedback_without_a_sentiment_is_recorded_as_neutral(self):
        vid, r = self.visit(*self.ORDERED, "The steak was certainly interesting")
        self.assertEqual([self.waiter.g.node(e.dst).props["sentiment"] for e in self.waiter.g.out(vid, "gave_feedback")],
                         ["neutral"])
        self.assertNotIn("enjoying", r.text)
        self.assertFalse(self.props(vid).get("needs_staff"))

    def test_neutral_feedback_changes_no_popularity(self):
        self.visit(*self.ORDERED, "The steak was certainly interesting", "Here you go")
        self.assertAlmostEqual(self.popularity(), 0.1, places=6)  # the order alone

    def test_praise_and_complaints_still_count(self):
        for text, expected, staff in (("Delicious, thank you", 0.4, False), ("The steak is overcooked", -0.4, True)):
            with self.subTest(text=text):
                self.setUp()
                vid, _ = self.visit(*self.ORDERED, text)
                self.assertEqual(bool(self.props(vid).get("needs_staff")), staff)
                self.waiter.handle(vid, "Here you go")
                self.assertAlmostEqual(self.popularity(), expected, places=6)


if __name__ == "__main__":
    unittest.main()
