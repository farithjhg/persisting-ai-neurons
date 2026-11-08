"""The consult API with a business that is not a restaurant: an online shop's support assistant
(examples/ecommerce_support). Model calls fall to zero as the brain learns; the shop's own rules stay the shop's."""

import shutil
import tempfile
import unittest

from examples.ecommerce_support.support_bot import DAY, SupportBot
from neurons import ConsultBrain, open_brain

from .fakes import Clock


class RefundingModel:
    """A model that sometimes promises what only the shop's refund rules may decide."""

    def __init__(self):
        self.calls = 0

    def answer(self, question):
        self.calls += 1
        if "broken" in question.lower():
            return "Sorry about that, we will refund you in full."
        return "Orders placed before 14:00 ship the same day." if "ship" in question.lower() \
            else "You can return any item within 30 days."


class EcommerceSupportTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-shop-")
        self.clock = Clock()
        self.graph = open_brain(self.dir, clock=self.clock, durable=False)
        self.model = RefundingModel()
        self.bot = SupportBot(ConsultBrain(self.graph), self.model)

    def tearDown(self):
        self.graph.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def chat(self, *texts):
        before = self.model.calls
        session = self.bot.brain.open_session(labels=["shop:main"])["session"]
        answers = [self.bot.ask(session, t) for t in texts]
        self.bot.brain.close_session(session)
        return self.model.calls - before, answers

    def test_model_calls_per_chat_fall_to_zero(self):
        texts = ("What is your return policy?", "Tell me about the Aurora lamp")
        self.assertEqual(self.chat(*texts)[0], 2)
        calls, answers = self.chat("Your return policy?", "Describe the Aurora lamp please")
        self.assertEqual(calls, 0)
        self.assertEqual([by for _, by in answers], ["brain", "brain"])

    def test_live_order_status_never_reaches_the_brain(self):
        calls, answers = self.chat("Where is my order?")
        self.assertEqual((calls, answers[0][1]), (0, "shop-rules"))
        self.assertEqual(self.bot.brain.metrics()["total_llm_calls"], 0)

    def test_the_shop_refuses_to_teach_a_refund_promise(self):
        self.chat("My lamp arrived broken, what now?")
        self.assertEqual(self.chat("My lamp arrived broken, what now?")[0], 1)
        self.assertEqual(self.bot.brain.answers(), [])

    def test_the_shipping_cut_off_is_learned_for_a_day(self):
        self.chat("When is the shipping cut-off?")
        self.assertEqual(self.chat("When is the shipping cut-off?")[0], 0)
        self.clock.now += DAY
        self.assertEqual(self.chat("When is the shipping cut-off?")[0], 1)

    def test_help_articles_are_ranked_by_how_customers_engaged(self):
        for _ in range(2):
            s = self.bot.brain.open_session(labels=["shop:main"])["session"]
            self.bot.brain.feedback(s, "article:warranty", "engaged")
            self.bot.brain.feedback(s, "article:returns", "ignored")
            self.bot.brain.close_session(s)
        s = self.bot.brain.open_session(labels=["shop:main"])["session"]
        self.assertEqual(self.bot.suggest_articles(s), ["article:warranty", "article:shipping", "article:returns"])


if __name__ == "__main__":
    unittest.main()
