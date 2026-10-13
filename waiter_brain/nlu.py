"""Understanding layer (the waiter's "ears").

``Understander`` is the seam: anything that turns text into an ``Intent``
can be plugged in (this keyword matcher, or later an LLM that is only allowed
to return ids that exist in the graph). The vocabulary is read from the graph,
so adding a dish to the menu makes it understandable with no code change.
"""

import re
import unicodedata
from dataclasses import dataclass, field

from .restaurant import menu_items

NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}

KINDS = {"wine": "wine", "wines": "wine", "red": "wine", "white": "wine",
         "beer": "beer", "beers": "beer"}
ORDER_PHRASES = ["have", "get", "take", "like", "want", "order", "please", "for me", "give", "bring"]

CATEGORIES = {"drink": "drink", "drinks": "drink", "starter": "starter", "starters": "starter",
              "main": "main", "mains": "main", "dessert": "dessert", "desserts": "dessert",
              "sweet": "dessert"}


@dataclass
class Intent:
    name: str
    items: list = field(default_factory=list)       # [(item_id, qty)]
    allergens: list = field(default_factory=list)   # [allergen_id]
    kind: str = None                                # wine | beer
    category: str = None                            # drink | starter | main | dessert
    text: str = ""


class Understander:
    def understand(self, text, context=None):
        raise NotImplementedError


def normalize(text):
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9& ]+", " ", text).split()


def _has(tokens, phrase):
    p = phrase.split()
    return any(tokens[i:i + len(p)] == p for i in range(len(tokens) - len(p) + 1))


def _any(tokens, phrases):
    return any(_has(tokens, p) for p in phrases)


class RuleBasedUnderstander(Understander):
    def __init__(self, graph):
        self.graph = graph

    def _lexicon(self, type_):
        """[(alias tokens, node id)] longest alias first."""
        if type_ == "item":
            nodes = menu_items(self.graph)
        else:
            nodes = self.graph.find(type=type_)
        lex = [(normalize(a), n.id) for n in nodes for a in n.props.get("aliases", [])]
        return sorted(lex, key=lambda x: -len(x[0]))

    @staticmethod
    def _match(tokens, lexicon, used):
        hits = []
        for alias, nid in lexicon:
            n = len(alias)
            for i in range(len(tokens) - n + 1):
                if any(j in used for j in range(i, i + n)):
                    continue
                window = tokens[i:i + n]
                if window[:-1] == alias[:-1] and window[-1] in (alias[-1], alias[-1] + "s", alias[-1] + "es"):
                    used.update(range(i, i + n))
                    hits.append((i, nid))
        return sorted(hits)

    def understand(self, text, context=None):
        t = normalize(text)
        used = set()
        items = []
        for pos, nid in self._match(t, self._lexicon("item"), used):
            prev = t[pos - 1] if pos else ""
            qty = int(prev) if prev.isdigit() else NUMBERS.get(prev, 1)
            items.append((nid, qty))
        allergens = []
        for _, aid in self._match(t, self._lexicon("allergen"), used):
            if aid not in allergens:
                allergens.append(aid)
        kind = next((KINDS[w] for w in t if w in KINDS), None)
        category = next((CATEGORIES[w] for w in t if w in CATEGORIES), None)
        question = text.strip().endswith("?") or _any(t, ["does", "do", "is", "are", "can", "what", "which"])

        def intent(name):
            return Intent(name, items, allergens, kind, category, text)

        if _any(t, ["card", "cash", "here you go", "paid", "pay now"]):
            return intent("pay")
        if _any(t, ["bill", "check", "pay"]):
            return intent("ask_bill")
        allergy_words = _any(t, ["allergic", "allergy", "allergies", "intolerant", "can t eat", "cannot eat"])
        safety_words = _any(t, ["safe", "suitable", "ok for me", "okay for me", "fine for me"])
        if (_any(t, ["allergen", "allergens", "contain", "contains"])
                or (items and question and (allergens or allergy_words or safety_words))):
            return intent("ask_allergens")
        if allergy_words or (allergens and not items and _any(t, ["no", "without", "free"])):
            return intent("declare_allergy")
        if _any(t, ["recommend", "suggest", "pair", "pairs", "goes well", "go well", "what would you"]):
            return intent("recommend")
        if items and _any(t, ["what is", "what s", "tell me about", "describe", "how is", "what comes"]):
            return intent("describe")
        if _any(t, ["menu", "what do you have", "options", "what kind", "what are"]) or (
                category and not items and _any(t, ["what", "which", "any", "see", "show", "list"])):
            return intent("ask_menu")
        if items and question and not _any(t, ORDER_PHRASES):
            return intent("describe")  # "is the risotto vegetarian?" is a question, never an order
        if items:
            return intent("order")
        if _any(t, ["no thanks", "no thank you", "something else", "not that", "nope", "rather not"]) or t[:1] == ["no"]:
            if _any(t, ["nothing", "that s all", "no dessert", "no starter", "skip", "we re fine", "i m fine", "we re good"]):
                return intent("skip")
            return intent("reject")
        if _any(t, ["nothing", "that s all", "skip", "we re fine", "i m fine", "we re good", "all good"]):
            return intent("skip")
        if _any(t, ["yes", "yeah", "sure", "ok", "okay", "sounds good", "go for it", "perfect", "lovely"]):
            return intent("accept")
        if _any(t, ["hi", "hello", "good evening", "good afternoon", "hey"]):
            return intent("greet")
        return intent("unknown")
