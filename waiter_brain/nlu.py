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

POSITIVE = ["delicious", "great", "lovely", "excellent", "amazing", "perfect", "fantastic", "wonderful",
            "tasty", "good", "superb", "fine", "very nice", "really nice"]
NEGATIVE = ["cold", "salty", "bland", "overcooked", "undercooked", "burnt", "terrible", "awful", "disappointing",
            "not good", "not great", "too spicy", "tough", "dry", "not nice", "horrible"]
STRONG = ["delicious", "tasty", "superb", "overcooked", "undercooked", "burnt", "salty", "bland", "terrible",
          "awful", "disappointing", "horrible"]

# Asking for a person is request-shaped: a verb, a few filler words, then who ("can I speak to a human?",
# "could you call the waiter?", "can I get a member of staff?"). Bare nouns are not enough: "your staff are
# lovely" and "enough for a person" are not requests.
STAFF_VERBS = ["speak to", "speak with", "talk to", "talk with", "have a word with", "call", "get", "see", "send",
               "fetch", "ask"]
STAFF_WHO = {"human", "person", "someone", "somebody", "staff", "manager", "waiter", "waitress"}
STAFF_FILLER = {"a", "an", "the", "your", "some", "real", "actual", "member", "of", "from", "me", "us"}
# "the waiter's recommendation", "the person next to me": the person is not the one being asked for.
STAFF_NOT_AFTER = {"s", "next", "beside", "opposite"}
STAFF_PHRASES = ["someone from the staff", "someone from staff", "member of staff"]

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
    no_allergies: bool = False                      # "nobody has allergies", alongside any intent
    declare: list = field(default_factory=list)     # allergies to declare in addition to the intent
    source: str = "rules"                           # rules | llm | fallback
    sentiment: str = None                           # positive | negative, for feedback on the food
    staff: bool = False                             # asked for a person, alongside any intent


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


def asks_for_person(tokens):
    if _any(tokens, STAFF_PHRASES):
        return True
    for verb in STAFF_VERBS:
        v = verb.split()
        for i in range(len(tokens) - len(v) + 1):
            if tokens[i:i + len(v)] != v:
                continue
            rest = tokens[i + len(v):]
            for k, word in enumerate(rest[:5]):
                if word in STAFF_WHO:
                    if k + 1 < len(rest) and rest[k + 1] in STAFF_NOT_AFTER:
                        break
                    return True
                if word not in STAFF_FILLER:
                    break
    return False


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
        staff = asks_for_person(t)
        # Asking for a person never changes what counts as a question: "Two brownies, is that safe for me? Can I
        # speak to a human?" stays a question, so no dish is ordered unchecked.
        question = text.strip().endswith("?") or t[:1] in (["does"], ["do"], ["is"], ["are"], ["can"], ["what"],
                                                         ["which"], ["could"])

        no_allergies = _any(t, ["no allergies", "no allergy", "no food allergies", "nobody is allergic",
                                "no one is allergic", "none of us", "no intolerances"])
        if (context or {}).get("allergy_question_open") and not items and not allergens and (
                t[:1] in (["no"], ["none"], ["nope"], ["nothing"]) or _any(t, ["we re fine", "all good", "we re good"])):
            no_allergies = True

        allergy_words = not no_allergies and _any(
            t, ["allergic", "allergy", "allergies", "intolerant", "intolerance", "can t eat", "cannot eat"])
        # Safety-critical and conservative: any mention of an allergy with a named allergen declares it,
        # whatever else the sentence asks ("is the brownie ok for my nut allergy?").
        declare = list(allergens) if allergy_words else []

        # What the declare_allergy branch below would declare: needed when asking for a person wins instead.
        would_declare = list(allergens) if allergy_words or (allergens and not items and (
            _any(t, ["no", "without", "free"]) or (context or {}).get("allergy_question_open"))) else []

        negative = _any(t, NEGATIVE)
        sentiment = "negative" if negative else ("positive" if _any(t, POSITIVE) else None)
        ctx = context or {}

        def intent(name):
            return Intent(name, items, allergens, kind, category, text, no_allergies=no_allergies,
                          declare=would_declare if name == "call_staff" else declare,
                          sentiment=sentiment if name == "feedback" else None, staff=staff and name != "call_staff")

        # A card number typed into the chat arrives masked as "[card]": that is the guest sharing card details,
        # never a payment (card payments are taken at the table).
        pay_words = ["cash", "here you go", "paid", "pay now"] + ([] if "[card]" in text else ["card"])
        if _any(t, pay_words):
            return intent("pay")
        if _any(t, ["bill", "check", "pay"]):
            return intent("ask_bill")
        if no_allergies and not items:
            return intent("no_allergies")
        safety_words = _any(t, ["safe", "suitable", "ok for me", "okay for me", "fine for me"])
        if (_any(t, ["allergen", "allergens", "contain", "contains"])
                or (items and question and (allergens or allergy_words or safety_words))):
            return intent("ask_allergens")
        if staff and not items:  # an order or a question in the same message is answered, with staff called too
            return intent("call_staff")
        if allergy_words or (allergens and not items and (
                _any(t, ["no", "without", "free"]) or (context or {}).get("allergy_question_open"))):
            return intent("declare_allergy")
        if _any(t, ["recommend", "suggest", "pair", "pairs", "goes well", "go well", "what would you"]):
            return intent("recommend")
        if sentiment and not ctx.get("pending_suggestion") and not _any(t, ORDER_PHRASES) and (
                ctx.get("checking_back") or _any(t, STRONG)):
            return intent("feedback")  # "it's delicious", "the steak is a bit cold"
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
