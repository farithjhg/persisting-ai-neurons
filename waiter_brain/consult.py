"""Consult -> serve -> learn: the pitch-defining layer.

A system in front of the Brain asks it every customer turn before spending an LLM
call. The Brain answers deterministically whenever it can (an allergen veto, a menu
fact, a scripted service-flow prompt, or a pairing it has learned above a confidence
threshold): a HIT, costing zero LLM calls. When it has no grounded answer, it is a
MISS: the consult layer compresses only the relevant neurons into a small context
slice and hands it to the host-injected resolver (the system's own LLM), counting one
LLM call. A resolved MISS is recorded as ordinary episodic evidence that feeds
``consolidation.consolidate`` on close -- never stored as a trusted answer string that
bypasses the allergen guard -- so the same turn can become a HIT on a later visit and
the Brain's LLM usage trends down as it learns.

The core stays standard-library-only and model-free. The resolver is a plain callable
injected into :class:`ConsultSession`; the Brain itself never calls a model. Allergen
decisions are always served from :mod:`waiter_brain.safety` and are never resolved by
the resolver.
"""

from dataclasses import dataclass

from neurons.graph import FACT, LEARNED, Graph

from . import safety
from .brunchit_seed import seed_from_json
from .graph import EPISODIC
from .nlu import _any, normalize
from .privacy import mask
from .recommender import rank
from .restaurant import KNOWLEDGE_VERSION, RESTAURANT_ID
from .waiter import Waiter

# A pairing is served from the Brain (a HIT) once its combined FACT prior + LEARNED
# weight reaches this line; below it the Brain is not yet sure, so the turn is a MISS.
# 1.0 matches the graph's long-term-memory threshold (LONG_TERM_AT): a pairing the
# Brain will stand behind without help.
CONFIDENCE = 1.0

# Customer intents the Brain answers deterministically and never pays an LLM call for.
_SAFETY_INTENTS = frozenset({"ask_allergens", "declare_allergy", "no_allergies", "confirm_allergies"})
_FLOW_INTENTS = frozenset({"greet", "order", "accept", "reject", "skip", "pay", "ask_bill",
                           "feedback", "call_staff", "ask_menu", "recommend"})

# A live-state question asks about something only the running business knows right now
# (is my order ready, how long, where is my table in the queue). No amount of learning
# can answer it from static neurons, so it is always handed off to the host's live data
# -- a MISS with ``live_state_required`` -- never served from FACT or LEARNED. The match
# is on words a guest uses about their in-flight order, in English and Spanish.
_LIVE_STATE_PHRASES = (
    "ready", "how long", "how much longer", "still coming", "on its way", "where is",
    "status of my order", "my order yet", "coming yet",
    "lista", "listo", "esta lista", "cuanto falta", "cuanto tarda", "cuanto queda",
    "ya viene", "ya esta", "en camino", "mi comida", "mi pedido", "mi plato",
)


@dataclass
class Consult:
    """The Brain's verdict on one customer turn.

    ``outcome`` is ``"HIT"`` (answered from FACT/LEARNED behind the allergen guard,
    ``llm_calls == 0``) or ``"MISS"`` (no grounded answer, resolved by the host and
    ``llm_calls == 1``). ``context_slice`` is ``None`` on a HIT and a compressed,
    dish-scoped dict on a MISS. ``live_state_required`` flags a turn that would need
    live business data a static Brain cannot hold (reserved for the live-data layer;
    always ``False`` here).
    """

    outcome: str
    answer: str
    reason: str
    visit_id: str
    llm_calls: int = 0
    context_slice: dict = None
    live_state_required: bool = False
    vetoed: dict = None             # allergen-guard: {item_id: {allergen_id: [source names]}}
    safe_alternatives: list = None  # allergen-guard: item ids safe for this table, best first


def brunchit_consult(seed_path_or_dict, *, resolver=None, understander=None, clock=None):
    """Build a :class:`ConsultSession` over a fresh Brunchit-seeded Waiter.

    ``seed_path_or_dict`` is passed straight to ``brunchit_seed.seed_from_json``. The
    restaurant node is pinned to the curated-knowledge version so the Waiter's own
    ``restaurant.seed`` is a no-op and does not overwrite the Brunchit menu.
    """
    graph = Graph(clock=clock) if clock is not None else Graph()
    seed_from_json(graph, seed_path_or_dict)
    # Keep Waiter.__init__'s seed(graph) a no-op: the Brunchit menu already fills the graph.
    graph.set_props(RESTAURANT_ID, version=KNOWLEDGE_VERSION)
    waiter = Waiter(graph, understander=understander)
    return ConsultSession(waiter, resolver=resolver)


class ConsultSession:
    """Wraps a Waiter, classifying each turn HIT/MISS and counting LLM calls.

    ``resolver`` is the host-injected callable the layer asks on a MISS. It receives a
    plain dict ``{"question": str, "context_slice": dict}`` and returns the answer
    string. It is never called for an allergen decision.
    """

    def __init__(self, waiter, resolver=None, confidence=CONFIDENCE):
        self.waiter = waiter
        self.g = waiter.g
        self.resolver = resolver
        self.confidence = confidence
        self._llm_calls = {}        # visit_id -> llm calls this layer paid
        self._turns = {}            # visit_id -> number of classified turns
        self._hits = {}             # visit_id -> number of HIT turns
        self._allergen_llm = 0      # allergen decisions ever resolved by an LLM (must stay 0)

    # --------------------------------------------------------------- lifecycle

    def open(self, table):
        """Seat a table (the greeting is the Brain's, not a consult turn)."""
        return self.waiter.open_visit(table)

    def handle(self, vid, text):
        """Classify one customer turn, let the Waiter act, resolve a MISS via the host."""
        self._turns[vid] = self._turns.get(vid, 0) + 1
        masked = mask(text)
        intent = self.waiter.nlu.understand(masked, context=self.waiter._context(vid))
        plan = self._classify(vid, masked, intent)

        # A live-state question is a structural hand-off to the host's live data, not an
        # LLM text guess and never a stored/learned answer: the Waiter does not act on it
        # (that would advance the visit), and the resolver is not called.
        if plan["reason"] == "live-state":
            return Consult("MISS", None, "live-state", vid, llm_calls=0,
                           context_slice=self._context_slice(vid, plan["items"]),
                           live_state_required=True)

        reply = self.waiter.handle(vid, text)

        if plan["outcome"] == "HIT":
            self._hits[vid] = self._hits.get(vid, 0) + 1
            answer = plan.get("answer", reply.text)
            return Consult("HIT", answer, plan["reason"], vid, llm_calls=0,
                           context_slice=None, live_state_required=False,
                           vetoed=plan.get("vetoed"), safe_alternatives=plan.get("safe_alternatives"))

        # MISS: build the compressed context slice and ask the host resolver.
        slice_ = self._context_slice(vid, plan["items"])
        answer = self._resolve(plan["question"], slice_)
        self._llm_calls[vid] = self._llm_calls.get(vid, 0) + 1
        # Record the resolution as episodic evidence (a learnable pairing) when there is
        # one; it rides the Waiter's own consolidation on close, never a trusted string.
        if plan.get("learn_pairing"):
            self._record_pairing(vid, *plan["learn_pairing"])
        return Consult("MISS", answer, plan["reason"], vid, llm_calls=1,
                       context_slice=slice_, live_state_required=False)

    # -------------------------------------------------------------- classify

    def _classify(self, vid, text, intent):
        """Decide HIT vs MISS for a turn from its understood intent, deterministically."""
        # A live-state question is time-sensitive business state, never a learned fact.
        if self._is_live_state(text):
            return {"outcome": "MISS", "reason": "live-state",
                    "items": [i for i, _ in intent.items]}
        name = intent.name
        if name in _SAFETY_INTENTS:
            # The allergen guard answers from FACT only; never the LLM.
            return self._classify_allergen(vid, intent)
        if name == "describe":
            return self._classify_describe(vid, text, intent)
        if name == "unknown":
            return {"outcome": "MISS", "reason": "ungrounded",
                    "question": intent.text, "items": [i for i, _ in intent.items]}
        if name in _FLOW_INTENTS:
            return {"outcome": "HIT", "reason": "service-flow"}
        return {"outcome": "MISS", "reason": "ungrounded",
                "question": intent.text, "items": [i for i, _ in intent.items]}

    def _classify_allergen(self, vid, intent):
        """An allergen decision, always served from the FACT-only guard (0 LLM). When a
        dish is named, attach the veto path (allergen -> sources) and the safe
        alternatives in that dish's category, so the host can see the decision is grounded."""
        plan = {"outcome": "HIT", "reason": "allergen-guard"}
        allergies = self._allergies(vid)
        if not intent.items or not allergies:
            return plan
        vetoed = {}
        categories = []
        for iid, _ in intent.items:
            bad = safety.conflicts(self.g, iid, allergies)
            if bad:
                vetoed[iid] = {a: list(src) for a, src in bad.items()}
            cat = self._category(iid)
            if cat and cat not in categories:
                categories.append(cat)
        if vetoed:
            plan["vetoed"] = vetoed
            # Safe, offerable items for this table in the categories the guest asked about.
            alts = []
            for cat in categories:
                alts += [s.item for s in rank(self.g, None, cat, allergens=allergies)]
            # If nothing in those categories is safe (e.g. no gluten-free main exists),
            # fall back to what the table *can* be served: safe drinks.
            if not alts:
                alts = [s.item for s in rank(self.g, None, "drink", allergens=allergies)]
            plan["safe_alternatives"] = alts
        return plan

    def _classify_describe(self, vid, text, intent):
        """A dish question. A price question is a menu FACT (a HIT). If it names a main
        and a drink it is a pairing question, a HIT once the Brain has learned that
        pairing above the confidence line; any other dish question is a free-text
        attribute the static menu cannot ground."""
        if self._is_price_question(text) and len(intent.items) == 1:
            return {"outcome": "HIT", "reason": "menu-fact",
                    "answer": self._price_answer(intent.items[0][0])}
        mains = [i for i, _ in intent.items if self._category(i) in ("main", "starter")]
        drinks = [i for i, _ in intent.items if self._category(i) == "drink"]
        if len(mains) == 1 and len(drinks) == 1:
            main, drink = mains[0], drinks[0]
            if self._pairing_score(main, drink) >= self.confidence:
                return {"outcome": "HIT", "reason": "learned-pairing"}
            return {"outcome": "MISS", "reason": "cold-pairing",
                    "question": intent.text, "items": [main, drink],
                    "learn_pairing": (main, drink)}
        return {"outcome": "MISS", "reason": "ungrounded",
                "question": intent.text, "items": [i for i, _ in intent.items]}

    @staticmethod
    def _is_live_state(text):
        return _any(normalize(text), _LIVE_STATE_PHRASES)

    @staticmethod
    def _is_price_question(text):
        return _any(normalize(text), ("how much", "price", "cost", "costs", "cuesta",
                                      "cuestan", "precio", "vale", "cuanto es"))

    def _price_answer(self, item_id):
        p = self.g.node(item_id).props
        return f"The {p['name']} is \u20ac{p['price']:.2f}."

    def _allergies(self, vid):
        return [e.dst for e in self.g.out(vid, "declares_allergy")]

    def _pairing_score(self, main, drink):
        return (self.g.effective_weight(main, "pairs_with", drink, FACT)
                + self.g.effective_weight(main, "pairs_with", drink, LEARNED))

    def _category(self, item_id):
        node = self.g.node(item_id)
        return node.props.get("category") if node else None

    # ----------------------------------------------------------- miss support

    def _context_slice(self, vid, item_ids):
        """Compress only the relevant neurons: the named dishes (props + their allergens
        via the FACT-only allergen guard), the current stage and the table's declared
        allergies. Not the whole menu."""
        items = []
        seen = set()
        for iid in item_ids:
            if iid in seen:
                continue
            seen.add(iid)
            node = self.g.node(iid)
            if node is None or node.type != "item":
                continue
            p = node.props
            items.append({
                "id": iid,
                "name": p.get("name"),
                "category": p.get("category"),
                "kind": p.get("kind"),
                "price": p.get("price"),
                "description": p.get("description"),
                "allergens": sorted(safety.allergens_of(self.g, iid)),
                # "unknown": the menu has no ingredient data, so an empty list is NOT "no allergens".
                "allergen_data": "known" if safety.has_allergen_data(self.g, iid) else "unknown",
            })
        return {
            "items": items,
            "stage": self.g.node(vid).props["stage"],
            "declared_allergies": [e.dst for e in self.g.out(vid, "declares_allergy")],
        }

    def _resolve(self, question, context_slice):
        if self.resolver is None:
            raise RuntimeError("consult MISS but no host resolver was injected")
        return self.resolver({"question": question, "context_slice": context_slice})

    def _record_pairing(self, vid, main, drink):
        """Write a pending recommendation (main -> drink) into the visit's episodic
        memory, mirroring Waiter._suggest_item, so that if the guest then orders the
        drink the Waiter credits it ACCEPTED and consolidation learns the pairing. The
        resolver's words are never stored; only the structured suggestion is."""
        recs = [self.g.node(e.dst) for e in self.g.out(vid, "recommended")]
        for r in recs:  # a pending suggestion is answered by this one
            if r.props.get("outcome") == "pending":
                self.g.set_props(r.id, outcome="ignored")
        rid = f"{vid}:cr{len(recs) + 1:03d}"
        self.g.add_node(rid, "recommendation", EPISODIC, item=drink, for_item=main,
                        outcome="pending", source="consult")
        self.g.add_edge(vid, "recommended", rid, EPISODIC)
        self.g.add_edge(rid, "suggests", drink, EPISODIC)
        self.g.add_edge(rid, "for", main, EPISODIC)

    # ----------------------------------------------------------- the metrics

    def llm_calls_for(self, vid):
        return self._llm_calls.get(vid, 0)

    def total_llm_calls(self):
        return sum(self._llm_calls.values())

    def allergen_llm_calls(self):
        """LLM calls ever paid for an allergen decision. By construction, always 0."""
        return self._allergen_llm

    def visits_seen(self):
        return len(self._turns)

    def hit_rate(self, visit_ids=None):
        """Share of classified turns that were HITs, over all visits or a subset."""
        ids = self._turns.keys() if visit_ids is None else visit_ids
        turns = sum(self._turns.get(v, 0) for v in ids)
        if not turns:
            return 0.0
        hits = sum(self._hits.get(v, 0) for v in ids)
        return hits / turns

    def avg_llm_calls_per_visit(self, visit_ids=None):
        ids = list(self._turns.keys() if visit_ids is None else visit_ids)
        if not ids:
            return 0.0
        return sum(self._llm_calls.get(v, 0) for v in ids) / len(ids)
