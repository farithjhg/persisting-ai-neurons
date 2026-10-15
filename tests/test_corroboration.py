"""One classification by Claude never has a lasting effect on its own: a payment, a table's "no allergies" and a
dish's popularity change only when the keyword matcher (or the waiter's own rules) agrees. Each class starts with the
repro that failed before the fix. Claude is a fake client: scripted answers for some messages; any other message
makes it fail, so the keyword matcher answers it, as it does in production."""

import json
import logging
import unittest
from types import SimpleNamespace

from waiter_brain import Graph, Waiter
from waiter_brain.llm import LLMUnderstander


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


if __name__ == "__main__":
    unittest.main()
