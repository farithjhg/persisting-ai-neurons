"""An online shop's support assistant as a consult host: the same brain API the restaurant uses, another business.

The shop owns every business rule. Order status is live data, so the shop answers it from its own order system and
never asks the brain. Everything else goes through consult -> answer -> learn: the brain answers what it learned,
and on a MISS the shop's model answers once and the shop teaches the brain, with an expiry for answers that change
(today's shipping cut-off). Before learning, the shop applies its own refusal: an answer that promises a refund is a
decision only its refund rules may make, so it is never learned. Help articles to show next are ranked by the brain
from how earlier customers engaged with them.

Run: ``python -m examples.ecommerce_support.support_bot`` (no model key needed: the model is a counting fake).
"""

import re
import tempfile

from neurons import ConsultBrain, open_brain

ORDER_STATUS = re.compile(r"\b(where is my order|order status|track(ing)? my order)\b", re.I)
REFUND_PROMISE = re.compile(r"\b(we will refund|you will get a refund|refund (is|has been) approved)\b", re.I)
PRODUCTS = {"product:aurora-lamp": ["aurora lamp", "aurora"], "product:nimbus-chair": ["nimbus chair", "nimbus"]}
ARTICLES = ["article:returns", "article:shipping", "article:warranty"]
DAY = 24 * 3600


class CountingModel:
    """Stands in for the shop's LLM: answers from a small script and counts every call."""

    def __init__(self):
        self.calls = 0

    def answer(self, question):
        self.calls += 1
        q = question.lower()
        if "return" in q:
            return "You can return any item within 30 days of delivery from your account page."
        if "ship" in q or "cut-off" in q:
            return "Orders placed before 14:00 ship the same day."
        if "aurora" in q:
            return "The Aurora lamp is a dimmable LED floor lamp with a linen shade."
        return "Let me pass you to a colleague who can help with that."


class SupportBot:
    def __init__(self, brain, model):
        self.brain = brain
        self.model = model

    def context_for(self, text):
        """The shop's own understanding: which products the question names, and the words those go by."""
        labels, mentions = [], []
        for pid, names in PRODUCTS.items():
            if any(n in text.lower() for n in names):
                labels.append(pid)
                mentions.extend(names)
        return {"labels": labels, "mentions": mentions}

    def ask(self, session, text):
        if ORDER_STATUS.search(text):
            return "Your order shipped yesterday and arrives tomorrow.", "shop-rules"  # the shop's live data
        result = self.brain.recall(text, "en", context=self.context_for(text), session=session)
        if result["outcome"] == "HIT":
            return result["answer"], "brain"
        answer = self.model.answer(text)
        if result["learn_key"] and not REFUND_PROMISE.search(answer):
            ttl = DAY if "ship" in text.lower() else None
            self.brain.learn(result["learn_key"], answer, ttl_seconds=ttl)
        return answer, "model"

    def suggest_articles(self, session):
        return [r["id"] for r in self.brain.rank(ARTICLES, session=session)["ranked"]]


def main():
    graph = open_brain(tempfile.mkdtemp(prefix="shop-brain-"))
    bot = SupportBot(ConsultBrain(graph), CountingModel())
    chats = [["What is your return policy?", "When is the shipping cut-off?", "Tell me about the Aurora lamp"],
             ["How do returns work? What is your return policy", "What is the shipping cut-off?"],
             ["Describe the Aurora lamp please", "What is your return policy?", "Where is my order?"]]
    for n, chat in enumerate(chats, 1):
        before = bot.model.calls
        session = bot.brain.open_session(labels=["shop:main"])["session"]
        for text in chat:
            answer, by = bot.ask(session, text)
            print(f"  [{by:10}] {text} -> {answer}")
        print(f"chat {n}: model calls {bot.model.calls - before}")
        bot.brain.close_session(session)
    graph.log.close()


if __name__ == "__main__":
    main()
