"""Consult: a host asks the brain before it spends a model call, and teaches it what it answered.

The host (any application with its own model) runs every conversation as a *session* and, for each question it
cannot answer by its own rules:

1. ``recall``: the brain answers from what it learned before (a HIT, no model call), or says it does not know (a
   MISS) and hands out a ``learn_key`` when the question can be learned;
2. the host answers the MISS with its own model, once;
3. ``learn``: the host hands that answer back with the key, so the next session asking the same question gets it
   from the brain.

For safety the host does not leave to a model, the brain is also a small rule engine. The host declares a *catalogue*
as data: items, what each one has (directly or through components), whether the host has data for it at all, and
exclusion rules (relation paths). A session ``declare``s the properties it excludes; ``check`` returns a verdict per
item (``allowed``, ``vetoed`` with the path that reached an excluded property, or ``unknown`` when the item has no data:
missing data is never allowed), and ``alternatives`` lists the allowed items of a group. The brain never knows what
the items or properties mean; the host turns the verdict into words.

For choices the host makes on its own initiative (which topic to bring up, which article to show), ``rank`` orders
the host's candidates by what worked before and ``feedback`` says how each one landed; closing the session turns
that feedback into LEARNED synapses (``context label -engages-> candidate``) that fade when unused.

The brain knows nothing about the host's business. Context labels, candidates and ``version`` are opaque strings the
host chooses; the brain only compares them. What counts as "the same question" is generic: the context labels, the
content words of the masked text (without the words the host lists in ``mentions``) and the answer language.
Personal data is masked in every text and an answer carrying any is never learned.

What may be learned and served is the domain's to declare, as data: the *learn policy* (``put_policy``, an admin
declaration, usually from a domain pack). ``never_labels`` are context labels whose questions are never learned nor
answered from memory (the host labels a turn with a topic only its own rules may answer).
``refuse_answers_mentioning`` names, per catalogue, kinds of node (the part of a node's id before ``:``) whose
``names`` an answer may never contain: such an answer is refused when learned and not served if a name was added
later. ``check_answers`` names a catalogue whose items an answer may mention: before a learned answer is served, every
item it names is checked against what the session declared, and an answer naming an item that is not ``allowed`` is
not served. Names match whole words, without case or accents. ``refuse_answers_matching`` lists regular expressions
(case-insensitive) an answer may never match, for claims that name nothing: an answer matching one is refused like one
naming a refused kind. Names are read in the Latin script only: when the policy refuses answers by name, an answer
holding letters the name matcher can't read (another script) is refused too, because it could not be checked.

Every learned answer carries its evidence: how often it was served and how often the host reported it right or
wrong (``outcome``, from a ``user``, ``staff`` or an ``audit``; one event id counts once per question). A staff
correction, more wrongs than confirmations, or two wrongs closer than the trust ladder's negative window withdraw it:
it is no longer served and the question can be learned again. When the learn policy declares ``audit_floor``, a HIT
says ``audit: "sample"`` with probability ``max(audit_floor, 1 / (1 + confirmed))``: the host checks that answer once
with its own model and reports the result (the brain never calls a model). The wrong rate of audited answers has a
one-sided 95% Clopper-Pearson bound; while it is above the policy's ``max_wrong_upper`` every HIT says ``audit:
"required"``: the host checks it before showing it. User and staff reports withdraw answers but don't feed the bound,
because they are not a random sample.

State lives in the graph, so it is written ahead to the event log and survives a restart: sessions are EPISODIC
neurons, learned answers LEARNED neurons, labels and candidates the ends of LEARNED synapses. Learn keys handed out
and not yet used are kept in memory only (bounded): after a restart the host simply asks again. Standard library only.
"""

import hashlib
import math
import random
import re
import secrets
import threading
import unicodedata
from collections import OrderedDict

from .graph import EPISODIC, FACT, LEARNED
from .privacy import mask
from .stats import clopper_pearson_upper
from .trust import NEGATIVE_WINDOW

STATE = "consult:state"
STATE_TYPE = "consult_state"
SESSION_TYPE = "consult_session"
ANSWER_TYPE = "consult_answer"
LABEL_TYPE = "consult_label"
CANDIDATE_TYPE = "consult_candidate"
ENGAGES = "engages"
ANY_LABEL = "*"                 # every ranking also learns and reads this label: what works whatever the context

OUTCOMES = ("engaged", "ignored", "rejected")
DELTAS = {"engaged": 0.5, "ignored": -0.1, "rejected": -0.5}

MAX_ANSWER_CHARS = 4000
MAX_TEXT_CHARS = 4000
MAX_LABELS = 16
MAX_LABEL_CHARS = 200
MAX_MENTIONS = 64
MAX_CANDIDATES = 200
MAX_FEEDBACK = 500              # feedback entries kept per session
MAX_OBSERVATIONS = 50           # observations kept per session (the count goes on)
MAX_TTL = 10 * 365 * 24 * 3600
ISSUED_MAX = 10000              # learn keys handed out and not yet used

CATALOGUE_TYPE = "consult_catalogue"
ITEM_TYPE = "consult_item"
NODE_TYPE = "consult_node"
CHECK_VERDICTS = ("allowed", "vetoed", "unknown")
UNKNOWN_POLICIES = ("unsafe", "safe")
ITSELF = "itself"               # the source of a property linked to the item directly
MAX_CATALOGUE_ITEMS = 5000
MAX_CATALOGUE_LINKS = 20000
MAX_RULES = 16
MAX_PATH = 4                    # relations in one rule path: its hop limit
MAX_CHECK = 200                 # items in one check
MAX_DECLARED = 32               # properties one session may exclude
MAX_NAMES = 32                  # names one catalogue node goes by
POLICY = "consult:policy"
POLICY_TYPE = "consult_policy"
POLICY_FIELDS = ("never_labels", "refuse_answers_mentioning", "refuse_answers_matching", "check_answers",
                 "max_wrong_upper", "audit_floor")
MAX_PATTERNS = 64
MAX_PATTERN_CHARS = 400
MAX_POLICY_LABELS = 64
MAX_POLICY_KINDS = 16
EVENT_TYPE = "consult_event"
VERDICTS = ("confirmed", "wrong")
SOURCES = ("user", "staff", "audit")
MAX_EVENT_ID_CHARS = 200
TOTALS = ("outcomes_confirmed", "outcomes_wrong", "audits", "audit_disagreements", "answers_withdrawn")

# Words that carry no meaning for "is this the same question" (English and Spanish). Negations ("not", "no", "sin",
# "without") are deliberately NOT here.
STOPWORDS = frozenset("""
a an the is are was be been am i im i'm you we they he she it its it's this that these those my your our their me us
do does did have has had there here can could would will should may might please pls tell about of to for in on at
with from by and or so any some what whats what's s which who how when where why time
el la los las lo un una unos unas de del al a que es son hay tiene tienen tienes teneis tenéis tenemos por favor me mi
mis tu tus su sus se te nos os y o en con para como cual cuál cuales qué cómo puedo puede podeis podéis podemos
quiero queria quería saber dime decir cuentame cuéntame sobre este esta esto ese esa eso cuando cuándo donde dónde hora
""".split())

# Phrasings that only ask what something is: they all mean the same "describe" question.
DESCRIBE_WORDS = frozenset("""
describe explain explanation detail details tell about whats what what's is it like
explica explicame explícame describe describeme descríbeme detalle detalles cuentame cuéntame como cómo es
que qué lleva hablame háblame habla""".split())

# Words that point back to something said earlier ("is it any good?"): without a context label, the answer depends on
# the conversation, so it is never learned.
ANAPHORA = frozenset("it its this that these those they them one ones eso esto este esta estos estas ese esa "
                     "esos esas ello lo".split())

# Placeholders privacy.mask leaves where personal data was.
_MASKED = re.compile(r"\[(?:email|phone|card)\]")


class ConsultError(ValueError):
    """A consult operation refused; ``code`` is stable (bad_request, not_found, session_closed, empty, too_long,
    personal_data) and the message never repeats the caller's text."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _fold(word):
    return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))


_STOP = frozenset(_fold(w) for w in STOPWORDS)
_DESCRIBE = frozenset(_fold(w) for w in DESCRIBE_WORDS)


def tokens(text):
    """Lower-case words without accents: what "the same words" means here."""
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9& ]+", " ", text).split()


def has_personal_data(text):
    """True when masking found personal data in ``text`` (it holds a placeholder)."""
    return bool(_MASKED.search(text or ""))


def topic(words):
    """``describe`` when the words only ask what something is, else their content words, sorted and unique."""
    content = [w for w in words if w not in _STOP]
    if not content or all(w in _DESCRIBE for w in content):
        return "describe"
    return " ".join(sorted(set(content)))


def answer_key(labels, text, language, mentions=()):
    """``<labels or *>|<topic>|<language>``, or None when the question can't be learned.

    ``text`` must already be masked. Words of ``mentions`` (the names the host's labels go by) and numbers are
    dropped before the topic is taken, so "what is the X?" and "tell me about the X" are one question. A question
    with no label that only points back ("is it good?"), or says nothing at all once those words are gone, can't be
    learned."""
    if has_personal_data(text):
        return None
    named = {w for m in mentions for w in tokens(m)}
    residual = [w for w in tokens(text) if w not in named and not w.isdigit()]
    if not labels and (not residual or any(w in ANAPHORA for w in residual)):
        return None
    lang = language.strip().lower()[:8]
    return f"{','.join(sorted(set(labels))) or '*'}|{topic(residual)}|{lang}"


def _short(value, what, limit=MAX_LABEL_CHARS):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ConsultError("bad_request", f"{what} must be 1 to {limit} printable characters")
    return value


def _labels(value, what="'labels'"):
    if value is None:
        return []
    if not isinstance(value, (list, tuple)) or len(value) > MAX_LABELS:
        raise ConsultError("bad_request", f"{what} must be a list of at most {MAX_LABELS} strings")
    out = []
    for label in value:
        _short(label, "a label")
        if "|" in label or "," in label:
            raise ConsultError("bad_request", "a label can't contain '|' or ','")
        if label not in out:
            out.append(label)
    return out


def _context(value):
    """(labels, version, mentions) from ``{"labels", "version", "mentions"}``, all optional."""
    if value is None:
        return [], None, []
    if not isinstance(value, dict):
        raise ConsultError("bad_request", "'context' must be an object")
    unknown = sorted(set(value) - {"labels", "version", "mentions"})
    if unknown:
        raise ConsultError("bad_request", f"unknown context field(s): {', '.join(unknown)}")
    version = value.get("version")
    if version is not None:
        _short(version, "'version'")
    mentions = value.get("mentions") or []
    if not isinstance(mentions, (list, tuple)) or len(mentions) > MAX_MENTIONS:
        raise ConsultError("bad_request", f"'mentions' must be a list of at most {MAX_MENTIONS} strings")
    for m in mentions:
        _short(m, "a mention")
    return _labels(value.get("labels")), version, list(mentions)


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


class ConsultBrain:
    """recall, learn, rank, feedback, observe and sessions over one graph. Every method takes the graph's lock."""

    def __init__(self, graph, rng=None):
        self.graph = graph
        self.rng = rng if rng is not None else random.Random()  # audit sampling; injectable for tests
        self._issued = OrderedDict()   # learn_key -> version of the context it was issued for
        self._issued_lock = threading.Lock()
        self._names = {}               # catalogue -> (its version, [(ref, kind, [name token tuples])])

    # ------------------------------------------------------------------ sessions

    def open_session(self, labels=None):
        """A new session; ``labels`` are its default context for ``rank`` and ``feedback``."""
        labels = _labels(labels)
        with self.graph.lock:
            n = self._state()["sessions"] + 1
            self.graph.set_props(STATE, sessions=n)
            sid = f"consult:s{n:06d}"
            self.graph.add_node(sid, SESSION_TYPE, EPISODIC, labels=labels, status="open",
                                opened_at=self.graph.clock(), closed_at=None, outcome=None, turns=0, hits=0,
                                misses=0, feedback=[], observations=[], observed=0, learned=None, declared=[])
            return self.session(sid)

    def session(self, sid):
        with self.graph.lock:
            p = self._node(sid).props
            return {"session": sid, "labels": list(p["labels"]), "status": p["status"],
                    "opened_at": p["opened_at"], "closed_at": p["closed_at"], "outcome": p["outcome"],
                    "turns": p["turns"], "hits": p["hits"], "llm_calls": p["misses"], "feedback": len(p["feedback"]),
                    "observed": p["observed"], "learned": p["learned"],
                    "declared": list(p.get("declared", []))}

    def close_session(self, sid, outcome=None):
        """Close ``sid`` and learn from its feedback, once. Closing again replays the first close.

        For each candidate the last feedback decides (an episode teaches a synapse once): ``label -engages->
        candidate`` moves by ``DELTAS[outcome]`` for every label of that feedback and for :data:`ANY_LABEL`."""
        if outcome is not None:
            _short(outcome, "'outcome'")
        with self.graph.lock:
            node = self._node(sid)
            p = node.props
            if p["status"] == "closed":
                return self.session(sid)
            last = {}
            for f in p["feedback"]:
                last.pop(f["candidate"], None)  # re-insert so the order is the order of the deciding feedback
                last[f["candidate"]] = f
            learned = []
            for candidate, f in last.items():
                cand = self._end(CANDIDATE_TYPE, candidate)
                for label in f["labels"] + [ANY_LABEL]:
                    weight = self.graph.reinforce(self._end(LABEL_TYPE, label), ENGAGES, cand, DELTAS[f["outcome"]],
                                                  episode=sid)
                    learned.append({"label": label, "candidate": candidate, "outcome": f["outcome"],
                                    "weight": weight})
            self.graph.set_props(sid, status="closed", closed_at=self.graph.clock(), outcome=outcome,
                                 learned=len(learned))
            return self.session(sid)

    # ------------------------------------------------------------------ recall and learn

    def recall(self, text, language, context=None, session=None):
        """A HIT ``{"outcome": "HIT", "answer", "source", "key"}`` from a learned answer, or a MISS
        ``{"outcome": "MISS", "reason", "learn_key"}``. ``reason`` is ``unknown`` (never learned), ``stale`` (learned
        for another ``version``), ``expired`` (past its ``ttl_seconds``), ``not_learnable`` (``learn_key`` is null:
        the question can't be learned, or a label is one of the learn policy's ``never_labels``), ``policy`` (the
        learned answer names something the learn policy now refuses; it may be learned again), ``rule`` (the learned
        answer names an item that isn't allowed for what this session declared; ``learn_key`` is null) or
        ``withdrawn`` (its outcomes withdrew it; it may be learned again). A HIT also carries ``audit``: None,
        ``"sample"`` or ``"required"`` (see the module's docstring). Without ``session`` a new one is opened; the result
        always names it."""
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
            raise ConsultError("bad_request", f"'text' must be 1 to {MAX_TEXT_CHARS} characters")
        _short(language, "'language'", limit=8)
        labels, version, mentions = _context(context)
        with self.graph.lock:
            sid = session if session is not None else self.open_session()["session"]
            p = self._open(sid).props
            policy = self._policy()
            blocked = bool(set(labels) & set(policy.get("never_labels", ())))
            key = None if blocked else answer_key(labels, mask(text), language, mentions)
            found = self.graph.node(self._answer_id(key)) if key is not None else None
            now = self.graph.clock()
            if key is None:
                reason = "not_learnable"
            elif found is None:
                reason = "unknown"
            elif found.props.get("version") != version:
                reason = "stale"
            elif found.props.get("expires_at") is not None and now >= found.props["expires_at"]:
                reason = "expired"
            elif found.props.get("state") == "withdrawn":
                reason = "withdrawn"
            else:
                reason = self._screen(found.props["text"], policy, sid)
                if reason is None:
                    self.graph.set_props(sid, turns=p["turns"] + 1, hits=p["hits"] + 1)
                    hits = self._state()["answer_hits"] + 1
                    self.graph.set_props(STATE, answer_hits=hits)
                    self.graph.set_props(found.id, served=found.props.get("served", 0) + 1, last_served=now)
                    self.graph.activate(found.id)
                    return {"outcome": "HIT", "answer": found.props["text"], "source": found.props["source"],
                            "key": key, "session": sid, "audit": self._audit(found.props, policy)}
                if reason == "rule":
                    key = None  # the answer stands for others; this session needs the host's own answer
            self.graph.set_props(sid, turns=p["turns"] + 1, misses=p["misses"] + 1)
        if key is not None:
            with self._issued_lock:
                self._issued[key] = version
                self._issued.move_to_end(key)
                while len(self._issued) > ISSUED_MAX:
                    self._issued.popitem(last=False)
        return {"outcome": "MISS", "reason": reason, "learn_key": key, "session": sid}

    def learn(self, learn_key, answer, ttl_seconds=None, source="host"):
        """Keep the host's ``answer`` for a key a MISS handed out; it is served until ``ttl_seconds`` pass (forever
        when omitted) or the host recalls with another ``version``. A key is used once."""
        if not isinstance(learn_key, str) or not learn_key:
            raise ConsultError("bad_request", "'learn_key' is required")
        if ttl_seconds is not None:
            try:
                valid = (not isinstance(ttl_seconds, bool) and isinstance(ttl_seconds, (int, float))
                         and math.isfinite(ttl_seconds) and 0 < ttl_seconds <= MAX_TTL)
            except OverflowError:
                valid = False
            if not valid:
                raise ConsultError("bad_request", f"'ttl_seconds' must be more than 0 and at most {MAX_TTL}")
        _short(source, "'source'")
        with self._issued_lock:
            if learn_key not in self._issued:
                raise ConsultError("not_found", "no such learn key: it was never handed out, or was already used")
            version = self._issued[learn_key]
        text = mask(answer.strip()) if isinstance(answer, str) else ""
        if not text:
            raise ConsultError("empty", "'answer' is required")
        if len(text) > MAX_ANSWER_CHARS:
            raise ConsultError("too_long", f"'answer' is longer than {MAX_ANSWER_CHARS} characters")
        if has_personal_data(text):
            raise ConsultError("personal_data", "the answer contains personal data")
        with self.graph.lock:
            policy = self._policy()
            labels = learn_key.split("|", 1)[0].split(",")
            if set(labels) & set(policy.get("never_labels", ())):
                raise ConsultError("refused_by_policy", "the learn policy never learns this question")
            if self._refused(text, policy):
                raise ConsultError("refused_by_policy", "the answer names something the learn policy refuses")
            now = self.graph.clock()
            expires_at = now + ttl_seconds if ttl_seconds is not None else None
            self.graph.add_node(self._answer_id(learn_key), ANSWER_TYPE, LEARNED, key=learn_key, text=text,
                                version=version, source=source, learned_at=now, expires_at=expires_at,
                                served=0, confirmed=0, wrong=0, last_served=None, state="live",
                                withdrawn_reason=None, wrong_at=[])
        with self._issued_lock:
            self._issued.pop(learn_key, None)
        return {"learned": True, "key": learn_key, "learned_at": now, "expires_at": expires_at}

    def answers(self):
        """Every learned answer, for review: key, text, version, source, when learned, when it expires, and its
        evidence (served, confirmed, wrong, last_served, state, withdrawn_reason)."""
        with self.graph.lock:
            now = self.graph.clock()
            out = [dict(_evidence(n.props), text=n.props["text"], version=n.props["version"],
                        source=n.props["source"], learned_at=n.props["learned_at"],
                        expires_at=n.props["expires_at"],
                        expired=n.props["expires_at"] is not None and now >= n.props["expires_at"])
                   for n in self.graph.find(type=ANSWER_TYPE)]
        return sorted(out, key=lambda a: a["key"])

    def outcome(self, learn_key, event_id, verdict, source):
        """Report whether the answer learned under ``learn_key`` was right: ``verdict`` ``confirmed`` or ``wrong``,
        from a ``user``, ``staff`` or an ``audit``. ``event_id`` counts once per question, across every answer ever
        learned for it: the same event again is ``replayed``, with another verdict a ``conflict``. Returns the answer's
        evidence; ``not_found`` when no live answer has the key. A wrong may withdraw the answer (see the module's
        docstring)."""
        _short(learn_key, "'learn_key'", limit=4 * MAX_LABEL_CHARS)
        if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > MAX_EVENT_ID_CHARS \
                or not event_id.isprintable():
            raise ConsultError("bad_request", f"'event_id' must be 1 to {MAX_EVENT_ID_CHARS} printable characters")
        if verdict not in VERDICTS:
            raise ConsultError("bad_request", f"'verdict' must be one of {', '.join(VERDICTS)}")
        if source not in SOURCES:
            raise ConsultError("bad_request", f"'source' must be one of {', '.join(SOURCES)}")
        with self.graph.lock:
            aid = self._answer_id(learn_key)
            eid = f"consult:event:{_digest(learn_key + chr(31) + event_id)}"
            event = self.graph.node(eid)
            seen = event.props["verdict"] if event is not None and event.type == EVENT_TYPE else None
            answer = self.graph.node(aid)
            if seen is not None:
                if seen != verdict:
                    raise ConsultError("conflict", "this event was already reported with another verdict")
                if answer is None:
                    raise ConsultError("not_found", "no learned answer has this key")
                return dict(_evidence(answer.props), replayed=True)
            if answer is None or answer.type != ANSWER_TYPE or answer.props.get("state") == "withdrawn":
                raise ConsultError("not_found", "no live learned answer has this key")
            # One small neuron per event: a lookup by id, one log line per outcome, no limit on how many.
            self.graph.add_node(eid, EVENT_TYPE, EPISODIC, key=learn_key, event_id=event_id, verdict=verdict,
                                source=source, at=self.graph.clock())
            props = answer.props
            change = {verdict: props.get(verdict, 0) + 1}
            totals = self._state()
            bump = {"outcomes_" + verdict: totals.get("outcomes_" + verdict, 0) + 1}
            if source == "audit":
                bump["audits"] = totals.get("audits", 0) + 1
                if verdict == "wrong":
                    bump["audit_disagreements"] = totals.get("audit_disagreements", 0) + 1
            if verdict == "wrong":
                change["wrong_at"] = list(props.get("wrong_at", [])) + [self.graph.clock()]
                reason = _withdrawal(dict(props, **change), source)
                if reason is not None:
                    change.update(state="withdrawn", withdrawn_reason=reason)
                    bump["answers_withdrawn"] = totals.get("answers_withdrawn", 0) + 1
            self.graph.set_props(aid, **change)
            self.graph.set_props(STATE, **bump)
            return dict(_evidence(self.graph.node(aid).props), replayed=False)

    def forget(self, learn_key):
        """Drop a learned answer (a correction). True when there was one."""
        if not isinstance(learn_key, str) or not learn_key:
            raise ConsultError("bad_request", "'learn_key' is required")
        with self.graph.lock:
            aid = self._answer_id(learn_key)
            if self.graph.node(aid) is None:
                return False
            self.graph.delete_node(aid, cascade=True)
            return True

    # ------------------------------------------------------------------ rank, feedback, observe

    def rank(self, candidates, context=None, session=None):
        """The host's candidates, best first: score = the host's ``prior`` + the LEARNED weight of every context
        label (the session's labels when the context has none, and always :data:`ANY_LABEL`) toward the candidate.
        Ties keep the host's order, so with nothing learned the host's own order comes back."""
        labels, _, _ = _context(context)
        if not isinstance(candidates, (list, tuple)) or not 1 <= len(candidates) <= MAX_CANDIDATES:
            raise ConsultError("bad_request", f"'candidates' must be a list of 1 to {MAX_CANDIDATES} candidates")
        seen, unique = set(), []
        for c in candidates:
            if isinstance(c, str):
                cid, prior = c, 0.0
            elif isinstance(c, dict) and not set(c) - {"id", "prior"}:
                cid, prior = c.get("id"), c.get("prior", 0.0)
            else:
                raise ConsultError("bad_request", "a candidate must be an id or {id, prior}")
            _short(cid, "a candidate id")
            try:
                ok = not isinstance(prior, bool) and isinstance(prior, (int, float)) and math.isfinite(prior)
            except OverflowError:
                ok = False
            if not ok:
                raise ConsultError("bad_request", "a candidate's 'prior' must be a finite number")
            if cid not in seen:
                seen.add(cid)
                unique.append((cid, prior))
        with self.graph.lock:
            if session is not None:
                labels = labels or list(self._node(session).props["labels"])
            ranked = []
            for cid, prior in unique:
                cand = self._end_id(CANDIDATE_TYPE, cid)
                learned = 0.0
                if self.graph.node(cand) is not None:
                    learned = sum(self.graph.effective_weight(self._end_id(LABEL_TYPE, label), ENGAGES, cand)
                                  for label in labels + [ANY_LABEL])
                learned = round(learned, 6)
                ranked.append({"id": cid, "prior": prior, "learned": learned, "score": round(prior + learned, 6)})
        ranked.sort(key=lambda r: -r["score"])  # stable: ties keep the host's order
        return {"ranked": ranked}

    def feedback(self, session, candidate, outcome, context=None):
        """How a candidate the host offered landed in ``session``: ``engaged``, ``ignored`` or ``rejected``. It is
        learned when the session closes."""
        _short(candidate, "'candidate'")
        if outcome not in OUTCOMES:
            raise ConsultError("bad_request", f"'outcome' must be one of {', '.join(OUTCOMES)}")
        labels, _, _ = _context(context)
        with self.graph.lock:
            p = self._open(session).props
            entry = {"candidate": candidate, "outcome": outcome, "labels": labels or list(p["labels"]),
                     "at": self.graph.clock()}
            feedback = (p["feedback"] + [entry])[-MAX_FEEDBACK:]
            self.graph.set_props(session, feedback=feedback)
            return {"recorded": True, "session": session, "feedback": len(feedback)}

    def observe(self, session, kind, data=None):
        """Keep a turn or an event of ``session`` as evidence (masked; the last few are kept, the count goes on).
        It never becomes an answer."""
        if kind not in ("turn", "event"):
            raise ConsultError("bad_request", "'kind' must be 'turn' or 'event'")
        if data is not None and not isinstance(data, dict):
            raise ConsultError("bad_request", "'data' must be an object")
        masked = _masked(data or {})
        with self.graph.lock:
            p = self._open(session).props
            entry = {"kind": kind, "data": masked, "at": self.graph.clock()}
            observed = p["observed"] + 1
            self.graph.set_props(session, observations=(p["observations"] + [entry])[-MAX_OBSERVATIONS:],
                                 observed=observed)
            return {"recorded": True, "session": session, "observed": observed}

    # ------------------------------------------------------------------ catalogue and rules

    def put_catalogue(self, name, items, links=(), rules=(), version=None, names=None):
        """Declare (or replace) catalogue ``name``: ``items`` ``{id: {"group", "known"}}``, ``links`` ``[[src, rel,
        dst], ...]`` from an item or another node, exclusion ``rules`` ``[{"name", "paths", "unknown"}]`` and the
        ``names`` ``{id: [name, ...]}`` an item or node goes by in text (for the learn policy; a named id that is no
        item and no link end is kept as a node of its own). ``known: false`` means the host has no data for the item.
        Sending the stored ``version`` again changes nothing. Everything is FACT: curated, logged, never learned."""
        _short(name, "the catalogue name", limit=64)
        if ":" in name:
            raise ConsultError("bad_request", "the catalogue name can't contain ':'")
        if version is not None:
            _short(version, "'version'")
        items = _catalogue_items(items)
        links = _catalogue_links(links)
        rules = _catalogue_rules(rules)
        names = _names_spec(names)
        with self.graph.lock:
            meta_id = f"consult:catalogue:{name}"
            meta = self.graph.node(meta_id)
            if meta is not None and version is not None and meta.props.get("version") == version:
                return dict(self._catalogue_summary(name), changed=False)
            prefix = f"consult:cat:{name}:"
            old = [nid for nid in self.graph.nodes if nid.startswith(prefix)]
            for nid in old:
                for e in list(self.graph.out(nid, layer=FACT)):
                    self.graph.delete_edge(e.src, e.rel, e.dst, FACT)
            wanted = {prefix + i: ("item", spec) for i, spec in items.items()}
            for src, _, dst in links:
                for ref in (src, dst):
                    wanted.setdefault(prefix + ref, ("node", None))
            for ref in names:
                wanted.setdefault(prefix + ref, ("node", None))
            for nid in old:
                if nid not in wanted:
                    self.graph.delete_node(nid, cascade=True)
            for nid, (kind, spec) in wanted.items():
                ref = nid[len(prefix):]
                type_ = ITEM_TYPE if kind == "item" else NODE_TYPE
                props = dict(ref=ref, catalogue=name)
                if kind == "item":
                    props.update(group=spec["group"], known=spec["known"])
                if ref in names:
                    props["names"] = names[ref]
                node = self.graph.node(nid)
                if node is None or node.type != type_:
                    if node is not None:
                        self.graph.delete_node(nid, cascade=True)
                    self.graph.add_node(nid, type_, FACT, **props)
                elif node.props != props:
                    if "names" in node.props and "names" not in props:
                        self.graph.unset_props(nid, "names")
                    self.graph.set_props(nid, **props)
            for src, rel, dst in links:
                self.graph.add_edge(prefix + src, rel, prefix + dst, FACT)
            revision = (meta.props.get("revision", 0) if meta is not None else 0) + 1
            summary = dict(version=version, rules=rules, items=len(items), links=len(links), revision=revision,
                           names_token=secrets.token_hex(8))
            if meta is None:
                self.graph.add_node(meta_id, CATALOGUE_TYPE, FACT, name=name, **summary)
            else:
                self.graph.set_props(meta_id, **summary)
            return dict(self._catalogue_summary(name), changed=True)

    def catalogue(self, name):
        """The catalogue's version and size, so the host re-sends it only when it changed."""
        with self.graph.lock:
            return self._catalogue_summary(name)

    def delete_catalogue(self, name):
        """Remove catalogue ``name`` with its items, nodes and rules. True when there was one."""
        _short(name, "the catalogue name", limit=64)
        with self.graph.lock:
            meta_id = f"consult:catalogue:{name}"
            meta = self.graph.node(meta_id)
            if meta is None or meta.type != CATALOGUE_TYPE:
                return False
            prefix = f"consult:cat:{name}:"
            for nid in [n for n in self.graph.nodes if n.startswith(prefix)]:
                self.graph.delete_node(nid, cascade=True)
            self.graph.delete_node(meta_id, cascade=True)
            self._names.pop(name, None)
            return True

    def catalogue_content(self, name):
        """The whole catalogue as :meth:`put_catalogue` takes it: ``{version, items, links, rules}`` (an admin read,
        so a declaration can be compared and exported)."""
        with self.graph.lock:
            rules = self._rules(name)
            meta = self.graph.node(f"consult:catalogue:{name}")
            prefix = f"consult:cat:{name}:"
            items, links, names = {}, [], {}
            for nid in sorted(n for n in self.graph.nodes if n.startswith(prefix)):
                node = self.graph.node(nid)
                if node.type == ITEM_TYPE:
                    items[node.props["ref"]] = {"group": node.props.get("group"), "known": node.props.get("known")}
                if node.props.get("names"):
                    names[node.props["ref"]] = list(node.props["names"])
                for e in self.graph.out(nid, layer=FACT):
                    if e.dst.startswith(prefix):
                        links.append([nid[len(prefix):], e.rel, e.dst[len(prefix):]])
            return {"catalogue": name, "version": meta.props.get("version"), "items": items,
                    "links": sorted(links), "rules": [dict(r) for r in rules], "names": names}

    # ------------------------------------------------------------------ learn policy

    def put_policy(self, policy, owner=None):
        """Declare (or replace) the learn policy (see the module's docstring). ``owner`` names who declared it, such
        as ``pack:<id>``. Returns ``{"policy", "owner"}``."""
        policy = _policy_spec(policy)
        if owner is not None:
            _short(owner, "'owner'")
        with self.graph.lock:
            node = self.graph.node(POLICY)
            if node is not None and node.type != POLICY_TYPE:
                raise ConsultError("bad_request", f"{POLICY!r} is taken by another neuron")
            if node is None:
                self.graph.add_node(POLICY, POLICY_TYPE, FACT, policy=policy, owner=owner)
            else:
                self.graph.set_props(POLICY, policy=policy, owner=owner)
            return {"policy": policy, "owner": owner}

    def policy(self):
        """The learn policy as declared: ``{"policy", "owner"}``; ``not_found`` when none was declared."""
        with self.graph.lock:
            node = self.graph.node(POLICY)
            if node is None or node.type != POLICY_TYPE:
                raise ConsultError("not_found", "no learn policy is declared")
            return {"policy": node.props["policy"], "owner": node.props.get("owner")}

    def delete_policy(self):
        """Remove the learn policy. True when there was one."""
        with self.graph.lock:
            node = self.graph.node(POLICY)
            if node is None or node.type != POLICY_TYPE:
                return False
            self.graph.delete_node(POLICY, cascade=True)
            return True

    def _policy(self):
        node = self.graph.node(POLICY)
        return node.props["policy"] if node is not None and node.type == POLICY_TYPE else {}

    def _catalogue_names(self, catalogue):
        """The catalogue's names indexed by spelling: ``({name token tuple: [(ref, kind)]}, sorted name lengths)``,
        or None when it isn't declared. Cached per declaration: every ``put_catalogue`` stores a new random token, so
        a catalogue deleted and declared again is never read from an old cache."""
        meta = self.graph.node(f"consult:catalogue:{catalogue}")
        if meta is None or meta.type != CATALOGUE_TYPE:
            return None
        token = meta.props.get("names_token")
        cached = self._names.get(catalogue)
        if cached is not None and token is not None and cached[0] == token:
            return cached[1]
        prefix = f"consult:cat:{catalogue}:"
        index = {}
        for nid in sorted(n for n in self.graph.nodes if n.startswith(prefix)):
            props = self.graph.node(nid).props
            for name in props.get("names", []):
                spelling = tuple(tokens(name))
                if spelling:
                    index.setdefault(spelling, []).append((props["ref"], props["ref"].split(":", 1)[0]))
        built = (index, sorted({len(spelling) for spelling in index}))
        self._names[catalogue] = (token, built)
        return built

    def _named(self, catalogue, words, kinds=None):
        """Refs of ``catalogue``'s nodes (of ``kinds`` when given) whose names occur in ``words`` as whole words, in
        the order first found; None when the catalogue isn't declared. One lookup per word and name length."""
        built = self._catalogue_names(catalogue)
        if built is None:
            return None
        index, lengths = built
        found, seen = [], set()
        for i in range(len(words)):
            for length in lengths:
                if i + length > len(words):
                    break
                for ref, kind in index.get(tuple(words[i:i + length]), ()):
                    if (kinds is None or kind in kinds) and ref not in seen:
                        seen.add(ref)
                        found.append(ref)
        return found

    def _refused(self, text, policy):
        """True when ``text`` matches one of the policy's ``refuse_answers_matching`` patterns, names a node its
        ``refuse_answers_mentioning`` forbids, or can't be checked: a refusing catalogue isn't declared, or the text
        holds letters the name matcher can't read."""
        for pattern in policy.get("refuse_answers_matching", ()):
            if re.search(pattern, text, re.IGNORECASE):
                return True
        mentioning = policy.get("refuse_answers_mentioning", {})
        if mentioning and _unreadable(text):
            return True
        words = tokens(text)
        for catalogue, kinds in mentioning.items():
            found = self._named(catalogue, words, set(kinds))
            if found is None or found:
                return True
        return False

    def _screen(self, text, policy, session):
        """Why a learned answer may not be served to ``session`` now, or None: ``policy`` (it names something the
        policy forbids) or ``rule`` (it names a ``check_answers`` item that isn't allowed for what the session
        declared)."""
        if self._refused(text, policy):
            return "policy"
        catalogue = policy.get("check_answers")
        if catalogue:
            excluded = list(self._node(session).props.get("declared", []))
            if excluded:
                named = self._named(catalogue, tokens(text))
                if named is None:
                    return "rule"
                rules = self._rules(catalogue)
                for ref in named:
                    node = self.graph.node(f"consult:cat:{catalogue}:{ref}")
                    if node is not None and node.type == ITEM_TYPE \
                            and self._verdict(catalogue, rules, ref, excluded)["verdict"] != "allowed":
                        return "rule"
        return None

    def declare(self, session, properties):
        """``session`` excludes these properties from now on (added to what it already declared)."""
        props = _properties(properties)
        with self.graph.lock:
            p = self._open(session).props
            declared = list(p.get("declared", []))
            declared += [x for x in props if x not in declared]
            if len(declared) > MAX_DECLARED:
                raise ConsultError("bad_request", f"a session excludes at most {MAX_DECLARED} properties")
            self.graph.set_props(session, declared=declared)
            return {"session": session, "declared": declared}

    def check(self, catalogue, items, session=None, properties=None):
        """A verdict per item for the excluded properties: ``properties`` when given, else what ``session`` declared.

        Each result has ``found`` (every property the item reaches by the catalogue's rules, with its sources: the
        node it came through, or ``itself``), ``matched`` (the excluded ones among them), ``known`` and ``verdict``:
        ``unknown`` when properties are excluded, the item has no data and a rule says missing data is unsafe (an item
        missing from the catalogue is unknown too); ``vetoed`` when one matched; else ``allowed``."""
        if not isinstance(items, (list, tuple)) or not 1 <= len(items) <= MAX_CHECK:
            raise ConsultError("bad_request", f"'items' must be a list of 1 to {MAX_CHECK} item ids")
        for i in items:
            _short(i, "an item id")
        with self.graph.lock:
            excluded = self._excluded(session, properties)
            rules = self._rules(catalogue)
            return {"catalogue": catalogue, "excluded": excluded,
                    "results": [self._verdict(catalogue, rules, i, excluded) for i in items]}

    def alternatives(self, catalogue, group, session=None, properties=None, exclude=(), limit=10):
        """The allowed items of ``group`` for the excluded properties, in id order, without those in ``exclude``."""
        _short(group, "'group'")
        if not isinstance(exclude, (list, tuple)):
            raise ConsultError("bad_request", "'exclude' must be a list of item ids")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_CHECK:
            raise ConsultError("bad_request", f"'limit' must be 1 to {MAX_CHECK}")
        with self.graph.lock:
            excluded = self._excluded(session, properties)
            rules = self._rules(catalogue)
            prefix = f"consult:cat:{catalogue}:"
            refs = sorted(n.props["ref"] for n in self.graph.find(type=ITEM_TYPE, catalogue=catalogue)
                          if n.props.get("group") == group and n.props["ref"] not in set(exclude)
                          and n.id.startswith(prefix))
            allowed = []
            for ref in refs:
                if self._verdict(catalogue, rules, ref, excluded)["verdict"] == "allowed":
                    allowed.append(ref)
                    if len(allowed) == limit:
                        break
            return {"catalogue": catalogue, "group": group, "excluded": excluded, "items": allowed}

    def _catalogue_summary(self, name):
        meta = self.graph.node(f"consult:catalogue:{name}")
        if meta is None or meta.type != CATALOGUE_TYPE:
            raise ConsultError("not_found", "no such catalogue")
        p = meta.props
        return {"catalogue": name, "version": p.get("version"), "items": p.get("items"), "links": p.get("links"),
                "rules": [r["name"] for r in p.get("rules", [])]}

    def _rules(self, catalogue):
        _short(catalogue, "'catalogue'", limit=64)
        meta = self.graph.node(f"consult:catalogue:{catalogue}")
        if meta is None or meta.type != CATALOGUE_TYPE:
            raise ConsultError("not_found", "no such catalogue")
        return meta.props.get("rules", [])

    def _excluded(self, session, properties):
        if properties is not None:
            return _properties(properties)
        if session is None:
            return []
        return list(self._node(session).props.get("declared", []))

    def _verdict(self, catalogue, rules, ref, excluded):
        prefix = f"consult:cat:{catalogue}:"
        node = self.graph.node(prefix + ref)
        if node is None or node.type != ITEM_TYPE:
            return {"item": ref, "verdict": "unknown" if excluded else "allowed", "known": False, "found": {},
                    "matched": {}, "in_catalogue": False}
        found = {}
        for rule in rules:
            for path in rule["paths"]:
                for hops in self.graph.paths(node.id, path):
                    prop = hops[-1][len(prefix):]
                    source = ITSELF if len(hops) == 2 else hops[1][len(prefix):]
                    found.setdefault(prop, set()).add(source)
        found = {k: sorted(v) for k, v in sorted(found.items())}
        known = bool(node.props.get("known"))
        strict = any(r.get("unknown", "unsafe") == "unsafe" for r in rules)
        matched = {x: found[x] for x in excluded if x in found}
        if excluded and not known and strict:
            verdict = "unknown"
        else:
            verdict = "vetoed" if matched else "allowed"
        return {"item": ref, "verdict": verdict, "known": known, "found": found, "matched": matched,
                "in_catalogue": True}

    # ------------------------------------------------------------------ metrics

    def metrics(self):
        """How much the host's model was spared: every MISS is one model call the host paid."""
        with self.graph.lock:
            sessions = self.graph.find(type=SESSION_TYPE)
            turns = sum(s.props["turns"] for s in sessions)
            hits = sum(s.props["hits"] for s in sessions)
            misses = sum(s.props["misses"] for s in sessions)
            return {
                "total_llm_calls": misses,
                "hit_rate": hits / turns if turns else 0.0,
                "avg_llm_calls_per_session": misses / len(sessions) if sessions else 0.0,
                "sessions_seen": len(sessions),
                "answer_hits": self._state(create=False)["answer_hits"],
                "answers_learned": len(self.graph.find(type=ANSWER_TYPE)),
                **self._evidence_metrics(),
                "per_session": {s.id: {"llm_calls": s.props["misses"], "hits": s.props["hits"]}
                                for s in sorted(sessions, key=lambda s: s.id)},
            }

    def _evidence_metrics(self):
        totals = self._state(create=False)
        out = {name: totals.get(name, 0) for name in TOTALS}
        labelled = out["outcomes_confirmed"] + out["outcomes_wrong"]
        out["wrong_rate"] = out["outcomes_wrong"] / labelled if labelled else 0.0
        out["wrong_rate_upper_95"] = clopper_pearson_upper(out["audit_disagreements"], out["audits"])
        limit = self._policy().get("max_wrong_upper")
        out["audit_required"] = limit is not None and out["wrong_rate_upper_95"] > limit
        return out

    def _audit(self, props, policy):
        """Whether a HIT must be (``required``) or may be (``sample``) audited by the host, or None."""
        floor, limit = policy.get("audit_floor"), policy.get("max_wrong_upper")
        if floor is None and limit is None:
            return None
        if limit is not None:
            totals = self._state(create=False)
            if clopper_pearson_upper(totals.get("audit_disagreements", 0), totals.get("audits", 0)) > limit:
                return "required"
        if floor is None:
            return None
        return "sample" if self.rng.random() < max(floor, 1 / (1 + props.get("confirmed", 0))) else None

    # ------------------------------------------------------------------ internals

    def _state(self, create=True):
        """The counters, as props; the neuron is written on the first session, so a brain that never consults has
        none."""
        node = self.graph.node(STATE)
        if node is None:
            if not create:
                return {"sessions": 0, "answer_hits": 0}
            node = self.graph.add_node(STATE, STATE_TYPE, EPISODIC, sessions=0, answer_hits=0)
        return node.props

    def _node(self, sid):
        if not isinstance(sid, str) or not sid:
            raise ConsultError("bad_request", "'session' must be a session id")
        node = self.graph.node(sid)
        if node is None or node.type != SESSION_TYPE:
            raise ConsultError("not_found", "no such session")
        return node

    def _open(self, sid):
        node = self._node(sid)
        if node.props["status"] != "open":
            raise ConsultError("session_closed", "the session is closed")
        return node

    @staticmethod
    def _answer_id(key):
        return f"consult:answer:{_digest(key)}"

    @staticmethod
    def _end_id(type_, value):
        return f"consult:{'label' if type_ == LABEL_TYPE else 'candidate'}:{_digest(value)}"

    def _end(self, type_, value):
        """The neuron a label or candidate is learned on, created the first time."""
        nid = self._end_id(type_, value)
        if self.graph.node(nid) is None:
            self.graph.add_node(nid, type_, LEARNED, value=value)
        return nid


def _properties(value):
    if not isinstance(value, (list, tuple)) or len(value) > MAX_DECLARED:
        raise ConsultError("bad_request", f"'properties' must be a list of at most {MAX_DECLARED} ids")
    out = []
    for x in value:
        _short(x, "a property id")
        if x not in out:
            out.append(x)
    return out


def _ref(value, what):
    _short(value, what)
    if any(c.isspace() for c in value):
        raise ConsultError("bad_request", f"{what} can't contain whitespace")
    return value


def _evidence(props):
    """A learned answer's evidence as the API shows it (answers learned before evidence existed read as fresh)."""
    return {"key": props["key"], "served": props.get("served", 0), "confirmed": props.get("confirmed", 0),
            "wrong": props.get("wrong", 0), "last_served": props.get("last_served"),
            "state": props.get("state", "live"), "withdrawn_reason": props.get("withdrawn_reason")}


def _withdrawal(props, source):
    """Why an answer just marked wrong is withdrawn, or None: a staff correction at once; more wrongs than
    confirmations; or two wrongs closer together than the trust ladder's negative window."""
    if source == "staff":
        return "staff-correction"
    if props.get("wrong", 0) - props.get("confirmed", 0) >= 1:
        return "net-wrong"
    times = sorted(props.get("wrong_at", []))
    if any(later - earlier < NEGATIVE_WINDOW for earlier, later in zip(times, times[1:])):
        return "two-wrong-in-window"
    return None


def _unreadable(text):
    """True when ``text`` holds a letter :func:`tokens` drops (one outside a-z once accents are removed): such text
    can't be checked against names."""
    folded = unicodedata.normalize("NFKD", str(text).lower())
    return any(unicodedata.category(c).startswith("L") and not ("a" <= c <= "z") for c in folded
               if not unicodedata.combining(c))


def _names_spec(names):
    if names is None:
        return {}
    if not isinstance(names, dict) or len(names) > MAX_CATALOGUE_ITEMS:
        raise ConsultError("bad_request", f"'names' must be an object of at most {MAX_CATALOGUE_ITEMS} id: [name, ...]")
    out = {}
    for ref, spellings in names.items():
        _ref(ref, "a named id")
        if not isinstance(spellings, (list, tuple)) or not 1 <= len(spellings) <= MAX_NAMES:
            raise ConsultError("bad_request", f"a node goes by 1 to {MAX_NAMES} names")
        for spelling in spellings:
            _short(spelling, "a name")
            if not tokens(spelling):
                raise ConsultError("bad_request", "a name must hold at least one word")
        out[ref] = list(dict.fromkeys(spellings))
    return out


def _policy_spec(policy):
    if not isinstance(policy, dict):
        raise ConsultError("bad_request", "the learn policy must be an object")
    unknown = sorted(set(policy) - set(POLICY_FIELDS))
    if unknown:
        raise ConsultError("bad_request", f"unknown learn policy field(s): {', '.join(unknown)}")
    out = {}
    if "never_labels" in policy:
        raw = policy["never_labels"]
        if not isinstance(raw, (list, tuple)) or len(raw) > MAX_POLICY_LABELS:
            raise ConsultError("bad_request", f"'never_labels' must be a list of at most {MAX_POLICY_LABELS} labels")
        labels = []
        for label in raw:
            labels.extend(x for x in _labels([label]) if x not in labels)
        out["never_labels"] = labels
    if "refuse_answers_mentioning" in policy:
        refuse = policy["refuse_answers_mentioning"]
        if not isinstance(refuse, dict) or len(refuse) > MAX_RULES:
            raise ConsultError("bad_request", "'refuse_answers_mentioning' must be an object of catalogue: [kind, ...]")
        out["refuse_answers_mentioning"] = {}
        for catalogue, kinds in refuse.items():
            _short(catalogue, "a catalogue name", limit=64)
            if not isinstance(kinds, (list, tuple)) or not 1 <= len(kinds) <= MAX_POLICY_KINDS:
                raise ConsultError("bad_request", f"a catalogue's refused kinds are 1 to {MAX_POLICY_KINDS} kinds")
            for kind in kinds:
                _ref(kind, "a kind")
                if ":" in kind:
                    raise ConsultError("bad_request", "a kind is the part of an id before ':', without it")
            out["refuse_answers_mentioning"][catalogue] = list(dict.fromkeys(kinds))
    if "refuse_answers_matching" in policy:
        patterns = policy["refuse_answers_matching"]
        if not isinstance(patterns, (list, tuple)) or len(patterns) > MAX_PATTERNS:
            raise ConsultError("bad_request", f"'refuse_answers_matching' must be a list of at most {MAX_PATTERNS} "
                                              "patterns")
        for pattern in patterns:
            if not isinstance(pattern, str) or not pattern or len(pattern) > MAX_PATTERN_CHARS:
                raise ConsultError("bad_request", f"a pattern must be 1 to {MAX_PATTERN_CHARS} characters")
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error:
                raise ConsultError("bad_request", "a pattern must be a valid regular expression") from None
        out["refuse_answers_matching"] = list(dict.fromkeys(patterns))
    if policy.get("check_answers") is not None:
        out["check_answers"] = _short(policy["check_answers"], "'check_answers'", limit=64)
    for field in ("max_wrong_upper", "audit_floor"):
        if field in policy:
            value = policy[field]
            ok = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) \
                and 0 < value <= 1
            if not ok:
                raise ConsultError("bad_request", f"'{field}' must be a number above 0 and at most 1")
            out[field] = float(value)
    return out


def _catalogue_items(items):
    if not isinstance(items, dict) or not 1 <= len(items) <= MAX_CATALOGUE_ITEMS:
        raise ConsultError("bad_request", f"'items' must be an object of 1 to {MAX_CATALOGUE_ITEMS} items")
    out = {}
    for ref, spec in items.items():
        _ref(ref, "an item id")
        spec = {} if spec is None else spec
        if not isinstance(spec, dict) or set(spec) - {"group", "known"}:
            raise ConsultError("bad_request", "an item is {group?, known?}")
        group = spec.get("group")
        if group is not None:
            _short(group, "an item's group")
        known = spec.get("known", True)
        if not isinstance(known, bool):
            raise ConsultError("bad_request", "an item's 'known' must be true or false")
        out[ref] = {"group": group, "known": known}
    return out


def _catalogue_links(links):
    if not isinstance(links, (list, tuple)) or len(links) > MAX_CATALOGUE_LINKS:
        raise ConsultError("bad_request", f"'links' must be a list of at most {MAX_CATALOGUE_LINKS} links")
    out = []
    for link in links:
        if not isinstance(link, (list, tuple)) or len(link) != 3:
            raise ConsultError("bad_request", "a link is [source, relation, target]")
        out.append(tuple(_ref(x, "a link end or relation") for x in link))
    return out


def _catalogue_rules(rules):
    if not isinstance(rules, (list, tuple)) or len(rules) > MAX_RULES:
        raise ConsultError("bad_request", f"'rules' must be a list of at most {MAX_RULES} rules")
    out = []
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) - {"name", "paths", "unknown"}:
            raise ConsultError("bad_request", "a rule is {name, paths, unknown?}")
        _short(rule.get("name"), "a rule's name")
        paths = rule.get("paths")
        if not isinstance(paths, (list, tuple)) or not paths:
            raise ConsultError("bad_request", "a rule's 'paths' must be a non-empty list of relation lists")
        for path in paths:
            if not isinstance(path, (list, tuple)) or not 1 <= len(path) <= MAX_PATH:
                raise ConsultError("bad_request", f"a rule path has 1 to {MAX_PATH} relations")
            for rel in path:
                _ref(rel, "a relation")
        unknown = rule.get("unknown", "unsafe")
        if unknown not in UNKNOWN_POLICIES:
            raise ConsultError("bad_request", f"a rule's 'unknown' must be one of {', '.join(UNKNOWN_POLICIES)}")
        out.append({"name": rule["name"], "paths": [list(x) for x in paths], "unknown": unknown})
    return out


def _masked(value):
    """``value`` with every string masked, for evidence kept on disk."""
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, dict):
        return {str(k): _masked(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_masked(v) for v in value]
    return value
