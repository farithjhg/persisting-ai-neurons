"""LLM understanding layer: Claude turns a customer's words into an ``Intent``.

The LLM only *classifies*. It never answers the customer and never decides
what is safe; the waiter's code does that from the graph. Guarantees:

- Constrained output: the JSON schema enumerates the exact item and allergen ids
  currently in the graph, so the model cannot invent a dish or an allergen.
- Validation: the parsed result is checked again against the graph.
- Fallback: on any API error, refusal, truncation or invalid output, the
  rule-based understander answers instead, and the utterance records which one did.
- Allergy safety net: the rule-based detector always runs too. If either one
  hears an allergy, it is declared ("either detector hears it, it counts").
- Agreement for lasting effects: what can't be taken back counts only when both
  hear it. A payment Claude hears and the rules don't becomes a request for the
  bill, so the guest confirms how they pay. A "no allergies" Claude hears and the
  rules don't (the intent, the flag, or a decline while the allergy question is
  open) becomes ``confirm_allergies``: the waiter asks again.

This module needs the official ``anthropic`` SDK; the rest of the brain does not.
"""

import json
import logging
import os
from dataclasses import replace

from .nlu import Intent, RuleBasedUnderstander, Understander
from .restaurant import menu_items

log = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

INTENTS = {
    "greet": "greeting or small talk",
    "no_allergies": "says nobody at the table has food allergies or intolerances",
    "declare_allergy": "states that someone at the table has an allergy or intolerance",
    "ask_allergens": "asks whether a dish contains an allergen, or whether it is safe for them",
    "describe": "asks what a dish is, what is in it, or how it is prepared",
    "ask_menu": "asks to see or hear the options for a course or drink type",
    "recommend": "asks the waiter to suggest or pair something",
    "order": "orders one or more items",
    "accept": "agrees to the waiter's pending suggestion without naming an item",
    "reject": "declines the waiter's pending suggestion",
    "skip": "does not want the current course, or wants nothing more",
    "feedback": "says how the food or drink is (good or bad), e.g. when the waiter checks back",
    "call_staff": "asks to speak to a person: a human, a member of staff, the waiter or the manager",
    "ask_bill": "asks for the bill",
    "pay": "pays or hands over payment",
    "unknown": "anything else",
}

SYSTEM = """You are the listening ear of a restaurant's virtual waiter. You never talk to the customer.
For each customer message, classify what the customer wants and extract the items and allergens they mention.

Rules:
- Use only the item ids and allergen ids defined in the output schema. If the customer names something
  that is not on the menu, leave it out and choose the intent that best fits ("unknown" if nothing does).
- A question about a dish ("is the risotto vegetarian?", "is the salad safe for me?") is never an order.
- "accept" and "reject" only make sense when the waiter has a pending suggestion; if the customer names a
  different item instead of the suggestion, that is an "order" of the item they named.
- If the customer says nobody has allergies, set no_allergies to true, even when the main intent is something
  else (for example "no allergies, two beers please" is an order with no_allergies true).
- Allergies are safety-critical: if the customer mentions any allergy or intolerance, list the allergens.
- qty is how many of that item; default to 1.
- kind is "wine" or "beer" when the customer asks about wine or beer specifically, otherwise "none".
- category is the course or drink type the customer refers to, otherwise "none".
- sentiment is "positive" or "negative" when the customer gives feedback on the food or service, otherwise "none".

Intents:
{intents}

Menu (item id: name, category, aliases):
{menu}

Allergens (id: name, aliases):
{allergens}"""


def make_client():
    """An Anthropic client; sends ANTHROPIC_WORKSPACE_ID when set (needed for keys not scoped to a workspace)."""
    import anthropic  # only the LLM layers need the SDK

    workspace = os.environ.get("ANTHROPIC_WORKSPACE_ID")
    return anthropic.Anthropic(default_headers={"anthropic-workspace-id": workspace} if workspace else None)


def _menu_text(graph):
    rows = []
    for n in sorted(menu_items(graph), key=lambda n: n.id):
        p = n.props
        rows.append(f"- {n.id}: {p['name']}, {p['category']}{'/' + p['kind'] if p['kind'] else ''}, "
                    f"aka {', '.join(p.get('aliases', []))}")
    return "\n".join(rows)


def _allergen_text(graph):
    return "\n".join(f"- {n.id}: {n.props['name']}, aka {', '.join(n.props.get('aliases', []))}"
                     for n in sorted(graph.find(type="allergen"), key=lambda n: n.id))


def build_schema(graph):
    item_ids = sorted(n.id for n in menu_items(graph))
    allergen_ids = sorted(n.id for n in graph.find(type="allergen"))
    return {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": list(INTENTS)},
            "items": {"type": "array", "items": {
                "type": "object",
                "properties": {"item": {"type": "string", "enum": item_ids}, "qty": {"type": "integer"}},
                "required": ["item", "qty"], "additionalProperties": False}},
            "allergens": {"type": "array", "items": {"type": "string", "enum": allergen_ids}},
            "kind": {"type": "string", "enum": ["wine", "beer", "none"]},
            "category": {"type": "string", "enum": ["drink", "starter", "main", "dessert", "none"]},
            "no_allergies": {"type": "boolean"},
            "sentiment": {"type": "string", "enum": ["positive", "negative", "none"]},
        },
        "required": ["intent", "items", "allergens", "kind", "category", "no_allergies", "sentiment"],
        "additionalProperties": False,
    }


def _context_text(context, text):
    ctx = context or {}
    lines = [f"Service stage: {ctx.get('stage', 'unknown')}"]
    if ctx.get("allergy_question_open"):
        lines.append("The waiter's open question: does anyone at the table have food allergies or intolerances?")
    if ctx.get("checking_back"):
        lines.append("The waiter just asked how the food is.")
    if ctx.get("pending_suggestion"):
        lines.append(f"Waiter's pending suggestion: {ctx['pending_suggestion']}")
    if ctx.get("declared_allergies"):
        lines.append(f"Allergies already declared: {', '.join(ctx['declared_allergies'])}")
    if ctx.get("recent"):
        lines.append("Recent conversation:")
        lines += [f"  {speaker}: {said}" for speaker, said in ctx["recent"]]
    lines.append(f"Customer's new message: {text}")
    return "\n".join(lines)


class LLMUnderstander(Understander):
    def __init__(self, graph, client=None, model=MODEL, effort="low", max_tokens=2048):
        self.graph = graph
        self.rules = RuleBasedUnderstander(graph)
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        if client is None:
            client = make_client()
        self.client = client

    def request(self, text, context=None):
        """The exact Messages API request for one customer message."""
        system = SYSTEM.format(
            intents="\n".join(f"- {k}: {v}" for k, v in INTENTS.items()),
            menu=_menu_text(self.graph), allergens=_allergen_text(self.graph))
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
            # Stable prefix (rules + menu) is cached; the per-turn context goes in the message.
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "output_config": {"effort": self.effort,
                              "format": {"type": "json_schema", "schema": build_schema(self.graph)}},
            "messages": [{"role": "user", "content": _context_text(context, text)}],
        }

    def understand(self, text, context=None):
        heard = self.rules.understand(text, context)
        try:
            intent = self._ask(text, context)
        except Exception as exc:  # any failure: the waiter keeps working on the rules
            log.warning("LLM understanding failed, using rules: %s", exc)
            return replace(heard, source="fallback")
        return self._merge_safety(intent, heard, context)

    def _ask(self, text, context):
        response = self.client.beta.messages.create(**self.request(text, context))
        if response.stop_reason in ("refusal", "max_tokens"):
            raise ValueError(f"unusable response: stop_reason={response.stop_reason}")
        raw = next((b.text for b in response.content if b.type == "text"), None)
        if raw is None:
            raise ValueError("response has no text block")
        return self._validate(json.loads(raw), text)

    def _validate(self, data, text):
        if data.get("intent") not in INTENTS:
            raise ValueError(f"unknown intent {data.get('intent')!r}")
        items = []
        for entry in data.get("items", []):
            node = self.graph.node(entry.get("item", ""))
            if node is None or node.type != "item":
                raise ValueError(f"unknown item {entry.get('item')!r}")
            qty = entry.get("qty", 1)
            items.append((node.id, qty if isinstance(qty, int) and 1 <= qty <= 20 else 1))
        allergens = []
        for a in data.get("allergens", []):
            node = self.graph.node(a)
            if node is None or node.type != "allergen":
                raise ValueError(f"unknown allergen {a!r}")
            if a not in allergens:
                allergens.append(a)
        kind = data.get("kind") if data.get("kind") in ("wine", "beer") else None
        category = data.get("category") if data.get("category") in ("drink", "starter", "main", "dessert") else None
        sentiment = data.get("sentiment") if data.get("sentiment") in ("positive", "negative") else None
        return Intent(data["intent"], items, allergens, kind, category, text,
                      no_allergies=bool(data.get("no_allergies")), source="llm", sentiment=sentiment)

    @staticmethod
    def _merge_safety(intent, heard, context=None):
        """If the rules hear an allergy declaration or a request for a person the LLM missed, keep it anyway;
        what can't be taken back (a payment, a table's "no allergies") counts only when the rules hear it too."""
        heard_allergies = heard.allergens if heard.name == "declare_allergy" else heard.declare
        if intent.name == "declare_allergy":
            extra = [a for a in heard_allergies if a not in intent.allergens]
            intent = replace(intent, allergens=intent.allergens + extra)
        else:
            extra = [a for a in heard_allergies if a not in intent.declare]
            if extra:
                intent = replace(intent, declare=intent.declare + extra)
        if intent.name == "declare_allergy" or intent.declare:
            intent = replace(intent, no_allergies=False)  # an allergy always beats "no allergies"
        if (heard.staff or heard.name == "call_staff") and intent.name != "call_staff":
            intent = replace(intent, staff=True)  # a request for a person is never lost either
        if intent.name == "pay" and heard.name != "pay":
            intent = replace(intent, name="ask_bill")  # paying closes the visit for good: Claude alone isn't enough
        if not heard.no_allergies and not intent.declare and intent.name != "declare_allergy":
            ctx = context or {}
            # While the allergy question is open, the waiter takes a skip, or a decline with nothing suggested, as "no".
            declined = ctx.get("allergy_question_open") and (
                intent.name == "skip" or (intent.name == "reject" and not ctx.get("pending_suggestion")))
            if intent.name == "no_allergies" or declined:
                intent = replace(intent, name="confirm_allergies", no_allergies=False)  # ask again, never assume
            elif intent.no_allergies:
                intent = replace(intent, no_allergies=False)  # the rest of the message is handled as usual
        return intent
