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
decisions are always served from :mod:`examples.waiter_brain.safety` and are never resolved by
the resolver.
"""

import random
import secrets
from collections import OrderedDict
from dataclasses import dataclass

from neurons.graph import FACT, LEARNED, Graph

from . import safety
from .answer_memory import (AUDIT_FLOOR, MAX_ANSWER_CHARS, AnswerMemory, fingerprint, has_masked_data,
                            makes_allergen_claim, parse_key, public, question_key)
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

# Words that put a question on the allergen topic: the FACT-only guard owns those, so they
# are never learned from a host answer nor served from learned memory.
_ALLERGY_TOPIC = ("allerg", "alerg", "intoleran", "celiac", "coeliac", "celiaq")

# Words that point back to something said earlier ("is it spicy?"): without a dish named in
# the question itself, its answer depends on the conversation, so it is never learned.
_ANAPHORA = frozenset("it its this that these those they them one ones eso esto este esta estos estas ese esa "
                      "esos esas ello lo".split())

# Learn keys issued by consult turns and not yet learned (bounded: a host learns right after).
_ISSUED_MAX = 10000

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
    learn_key: str = None           # on a learnable MISS: hand the host's answer back with this key
    audited: bool = False           # a learned answer checked against the host auditor this turn (1 LLM)


def _audit_verdict(verdict):
    """``True`` when the auditor agrees, ``False`` when it disagrees and gave its own answer. Anything else is the
    host's bug, not evidence about the learned answer: it raises ``TypeError`` before any outcome is recorded."""
    if not isinstance(verdict, dict) or not isinstance(verdict.get("agree"), bool):
        raise TypeError("the auditor must return {'agree': bool, 'answer': str}")
    if not verdict["agree"]:
        answer = verdict.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            raise TypeError("a disagreeing auditor must return its own answer as a non-blank string")
    return verdict["agree"]


class LearnRefused(ValueError):
    """The Brain will not learn this answer; ``code`` says why (allergen-claim, personal-data, ...)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def brunchit_consult(seed_path_or_dict, *, resolver=None, understander=None, clock=None, answers=None,
                     auditor=None, rng=None):
    """Build a :class:`ConsultSession` over a fresh Brunchit-seeded Waiter.

    ``seed_path_or_dict`` is passed straight to ``brunchit_seed.seed_from_json``. The
    restaurant node is pinned to the curated-knowledge version so the Waiter's own
    ``restaurant.seed`` is a no-op and does not overwrite the Brunchit menu. ``answers`` is
    the :class:`~examples.waiter_brain.answer_memory.AnswerMemory` that keeps learned answers (in
    memory when omitted; pass one with a path to keep them across restarts).
    """
    graph = Graph(clock=clock) if clock is not None else Graph()
    seed_from_json(graph, seed_path_or_dict)
    # Keep Waiter.__init__'s seed(graph) a no-op: the Brunchit menu already fills the graph.
    graph.set_props(RESTAURANT_ID, version=KNOWLEDGE_VERSION)
    waiter = Waiter(graph, understander=understander)
    return ConsultSession(waiter, resolver=resolver, answers=answers, auditor=auditor, rng=rng)


class ConsultSession:
    """Wraps a Waiter, classifying each turn HIT/MISS and counting LLM calls.

    ``resolver`` is the host-injected callable the layer asks on a MISS. It receives a
    plain dict ``{"question": str, "context_slice": dict}`` and returns the answer
    string. It is never called for an allergen decision.
    """

    def __init__(self, waiter, resolver=None, confidence=CONFIDENCE, answers=None, auditor=None, rng=None):
        self.waiter = waiter
        self.auditor = auditor      # host-injected: audits learned answers when given (see _serve_learned)
        self.rng = rng if rng is not None else random.Random()
        self.g = waiter.g
        self.resolver = resolver
        self.confidence = confidence
        self._llm_calls = {}        # visit_id -> llm calls this layer paid
        self._turns = {}            # visit_id -> number of classified turns
        self._hits = {}             # visit_id -> number of HIT turns
        self._allergen_llm = 0      # allergen decisions ever resolved by an LLM (must stay 0)
        self.answers = answers if answers is not None else AnswerMemory()
        self._issued = OrderedDict()  # learn_key -> True, issued on a learnable MISS
        self._answer_hits = 0       # turns answered from learned memory

    # --------------------------------------------------------------- lifecycle

    def open(self, table):
        """Seat a table (the greeting is the Brain's, not a consult turn)."""
        return self.waiter.open_visit(table)

    def handle(self, vid, text, language="en", resolve=True):
        """Classify one customer turn, let the Waiter act, resolve a MISS via the host.

        ``language`` is the language the host answers in: part of the learn key, so an
        answer is reused only for the same language. ``resolve=False`` leaves a MISS to the
        host's own flow: the resolver is not called, ``answer`` is ``None``, and the turn still
        counts the one LLM call the host will pay.
        """
        self._turns[vid] = self._turns.get(vid, 0) + 1
        masked = mask(text)
        intent = self.waiter.nlu.understand(masked, context=self.waiter._context(vid))
        plan = self._classify(vid, masked, intent)

        # consult -> host answers -> learn -> reuse: a question the Brain could not ground but
        # has since learned from the host is answered from memory, unless the menu facts it
        # was about changed since it was learned.
        key = self._learn_key(masked, intent, plan, language)
        learned = None
        if key is not None:
            learned = self.answers.get(key)
            if learned and learned.get("fingerprint") == fingerprint(self.g, parse_key(key)[0]):
                asked, plan = plan, {"outcome": "HIT", "reason": "learned-answer", "answer": learned["text"]}
                key = None
            else:
                learned = None

        # A live-state question is a structural hand-off to the host's live data, not an
        # LLM text guess and never a stored/learned answer: the Waiter does not act on it
        # (that would advance the visit), and the resolver is not called.
        if plan["reason"] == "live-state":
            return Consult("MISS", None, "live-state", vid, llm_calls=0,
                           context_slice=self._context_slice(vid, plan["items"]),
                           live_state_required=True)

        reply = self.waiter.handle(vid, text)

        if learned is not None:
            return self._serve_learned(vid, learned, asked)

        if plan["outcome"] == "HIT":
            self._hits[vid] = self._hits.get(vid, 0) + 1
            answer = plan.get("answer", reply.text)
            return Consult("HIT", answer, plan["reason"], vid, llm_calls=0,
                           context_slice=None, live_state_required=False,
                           vetoed=plan.get("vetoed"), safe_alternatives=plan.get("safe_alternatives"))

        # MISS: build the compressed context slice and ask the host resolver (or leave the
        # answer to the host's own flow when it resolves the MISS itself).
        slice_ = self._context_slice(vid, plan["items"])
        answer = self._resolve(plan["question"], slice_) if resolve else None
        self._llm_calls[vid] = self._llm_calls.get(vid, 0) + 1
        if key is not None:
            self._issue(key)
        # Record the resolution as episodic evidence (a learnable pairing) when there is
        # one; it rides the Waiter's own consolidation on close, never a trusted string.
        if plan.get("learn_pairing"):
            self._record_pairing(vid, *plan["learn_pairing"])
        return Consult("MISS", answer, plan["reason"], vid, llm_calls=1,
                       context_slice=slice_, live_state_required=False, learn_key=key)

    # ------------------------------------------------------- learned answers

    def _serve_learned(self, vid, learned, asked):
        """Serve a learned answer, or audit it first when an auditor is injected and the draw says so.

        The audit asks the host's auditor for a fresh answer to the same question: agreement confirms the learned
        answer (a HIT that paid one LLM call), disagreement marks it wrong and serves the auditor's answer as a MISS.
        """
        key = learned["key"]
        audited = False
        if self.auditor is not None and self.rng.random() < max(AUDIT_FLOOR, 1 / (1 + learned["confirmed"])):
            audited = True
            slice_ = self._context_slice(vid, asked["items"])
            verdict = self.auditor({"question": asked["question"], "learned_answer": learned["text"],
                                    "context_slice": slice_})
            self._llm_calls[vid] = self._llm_calls.get(vid, 0) + 1
            agree = _audit_verdict(verdict)
            # Minted here, never by a host: unique per audit, so concurrent audits never collide.
            event = f"audit#{secrets.token_hex(8)}"
            if not agree:
                try:
                    state = self.answers.outcome(key, event, "wrong", "audit")["state"]
                except KeyError:  # forgotten or withdrawn by a concurrent turn since it was read
                    state = "withdrawn"
                learn_key = None
                if state == "withdrawn":
                    learn_key = key
                    self._issue(key)
                return Consult("MISS", verdict["answer"], "audit-disagreement", vid, llm_calls=1,
                               context_slice=slice_, learn_key=learn_key, audited=True)
            try:
                self.answers.outcome(key, event, "confirmed", "audit")
            except KeyError:  # withdrawn by a concurrent turn: the auditor still agreed with what is served now
                pass
        self.answers.served(key)
        self._answer_hits += 1
        self._hits[vid] = self._hits.get(vid, 0) + 1
        return Consult("HIT", learned["text"], "learned-answer", vid, llm_calls=1 if audited else 0,
                       audited=audited)

    def _issue(self, key):
        self._issued[key] = True
        self._issued.move_to_end(key)
        while len(self._issued) > _ISSUED_MAX:
            self._issued.popitem(last=False)

    def outcome(self, key, event_id, verdict, source):
        """Record whether the learned answer under ``key`` was right (see :meth:`AnswerMemory.outcome`)."""
        return self.answers.outcome(key, event_id, verdict, source)

    def _learn_key(self, masked, intent, plan, language):
        """The key under which a host answer to this turn may be learned, or ``None``.

        Only knowledge questions the Brain could not ground are learnable: not live state,
        not service-flow turns (orders, the bill: the host owns those), never an allergen
        topic (the FACT-only guard owns it) and never a question carrying personal data.
        """
        if plan.get("outcome") != "MISS" or plan.get("reason") not in ("ungrounded", "cold-pairing"):
            return None
        if intent.allergens or intent.declare or intent.no_allergies or has_masked_data(masked):
            return None
        tokens = normalize(masked)
        if any(marker in t for t in tokens for marker in _ALLERGY_TOPIC):
            return None
        items = [i for i, _ in intent.items]
        alias_words = set()
        for iid in items:
            p = self.g.node(iid).props
            for alias in [p.get("name", "")] + list(p.get("aliases", [])):
                alias_words.update(normalize(alias))
        residual = [t for t in tokens if t not in alias_words and not t.isdigit()]
        if not items and (not residual or any(t in _ANAPHORA for t in residual)):
            return None
        return question_key(items, residual, language)

    def learn(self, key, answer, source="host"):
        """Keep the host's answer to a question this session issued ``key`` for.

        Raises ``KeyError`` for a key this session did not issue (or already learned), and
        :class:`LearnRefused` for an answer the Brain will not keep: empty or too long, with
        personal data, or making an allergen claim (only the FACT-only guard may).
        """
        if key not in self._issued:
            raise KeyError(key)
        items = parse_key(key)[0]
        text = mask(answer.strip()) if isinstance(answer, str) else ""
        if not text:
            raise LearnRefused("empty", "'answer' is required")
        if len(text) > MAX_ANSWER_CHARS:
            raise LearnRefused("too-long", f"'answer' is longer than {MAX_ANSWER_CHARS} characters")
        if has_masked_data(text):
            raise LearnRefused("personal-data", "the answer contains personal data")
        if makes_allergen_claim(text):
            raise LearnRefused("allergen-claim", "the answer makes an allergen claim; only the allergen guard may")
        rec = self.answers.put(key, text, fingerprint(self.g, items), source=source)
        del self._issued[key]
        return rec

    def forget(self, key):
        """Drop a learned answer (a staff correction). True when there was one."""
        return self.answers.forget(key)

    def learned_answers(self):
        """Every learned answer with its counters and state, flagged ``stale`` when its dishes' menu facts changed
        since; withdrawn answers are listed before the live one under the same key."""
        live, withdrawn = self.answers.all(), self.answers.withdrawn()
        out = []
        for key in sorted(set(live) | set(withdrawn)):
            fp = fingerprint(self.g, parse_key(key)[0])
            for rec in withdrawn.get(key, []) + ([live[key]] if key in live else []):
                out.append({**public(rec), "text": rec["text"], "source": rec.get("source"),
                            "learned_at": rec.get("learned_at"), "stale": rec.get("fingerprint") != fp})
        return out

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

    def answer_hits(self):
        """Turns answered from learned memory: HITs a host answer taught the Brain."""
        return self._answer_hits

    def answers_learned(self):
        return len(self.answers)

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
