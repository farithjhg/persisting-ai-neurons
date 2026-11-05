"""Consult: a host asks the brain before it spends a model call, and teaches it what it answered.

The host (any application with its own model) runs every conversation as a *session* and, for each question it
cannot answer by its own rules:

1. ``recall``: the brain answers from what it learned before (a HIT, no model call), or says it does not know (a
   MISS) and hands out a ``learn_key`` when the question can be learned;
2. the host answers the MISS with its own model, once;
3. ``learn``: the host hands that answer back with the key, so the next session asking the same question gets it
   from the brain.

For choices the host makes on its own initiative (which topic to bring up, which article to show), ``rank`` orders
the host's candidates by what worked before and ``feedback`` says how each one landed; closing the session turns
that feedback into LEARNED synapses (``context label -engages-> candidate``) that fade when unused.

The brain knows nothing about the host's business. Context labels, candidates and ``version`` are opaque strings the
host chooses; the brain only compares them. What counts as "the same question" is generic: the context labels, the
content words of the masked text (without the words the host lists in ``mentions``) and the answer language. Its
only screening is generic too: personal data is masked in every text and an answer carrying any is never learned.
Any business rule about what may be learned (a claim only the host's own rules may make, say) is the host's, checked
before it calls ``learn``.

State lives in the graph, so it is written ahead to the event log and survives a restart: sessions are EPISODIC
neurons, learned answers LEARNED neurons, labels and candidates the ends of LEARNED synapses. Learn keys handed out
and not yet used are kept in memory only (bounded): after a restart the host simply asks again. Standard library only.
"""

import hashlib
import math
import re
import threading
import unicodedata
from collections import OrderedDict

from .graph import EPISODIC, LEARNED
from .privacy import mask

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

    def __init__(self, graph):
        self.graph = graph
        self._issued = OrderedDict()   # learn_key -> version of the context it was issued for
        self._issued_lock = threading.Lock()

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
                                misses=0, feedback=[], observations=[], observed=0, learned=None)
            return self.session(sid)

    def session(self, sid):
        with self.graph.lock:
            p = self._node(sid).props
            return {"session": sid, "labels": list(p["labels"]), "status": p["status"],
                    "opened_at": p["opened_at"], "closed_at": p["closed_at"], "outcome": p["outcome"],
                    "turns": p["turns"], "hits": p["hits"], "llm_calls": p["misses"], "feedback": len(p["feedback"]),
                    "observed": p["observed"], "learned": p["learned"]}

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
        for another ``version``), ``expired`` (past its ``ttl_seconds``) or ``not_learnable`` (``learn_key`` is
        null). Without ``session`` a new one is opened; the result always names it."""
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
            raise ConsultError("bad_request", f"'text' must be 1 to {MAX_TEXT_CHARS} characters")
        _short(language, "'language'", limit=8)
        labels, version, mentions = _context(context)
        with self.graph.lock:
            sid = session if session is not None else self.open_session()["session"]
            p = self._open(sid).props
            key = answer_key(labels, mask(text), language, mentions)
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
            else:
                self.graph.set_props(sid, turns=p["turns"] + 1, hits=p["hits"] + 1)
                hits = self._state()["answer_hits"] + 1
                self.graph.set_props(STATE, answer_hits=hits)
                self.graph.activate(found.id)
                return {"outcome": "HIT", "answer": found.props["text"], "source": found.props["source"],
                        "key": key, "session": sid}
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
            now = self.graph.clock()
            expires_at = now + ttl_seconds if ttl_seconds is not None else None
            self.graph.add_node(self._answer_id(learn_key), ANSWER_TYPE, LEARNED, key=learn_key, text=text,
                                version=version, source=source, learned_at=now, expires_at=expires_at)
        with self._issued_lock:
            self._issued.pop(learn_key, None)
        return {"learned": True, "key": learn_key, "learned_at": now, "expires_at": expires_at}

    def answers(self):
        """Every learned answer, for review: key, text, version, source, when learned, when it expires."""
        with self.graph.lock:
            now = self.graph.clock()
            out = [{"key": n.props["key"], "text": n.props["text"], "version": n.props["version"],
                    "source": n.props["source"], "learned_at": n.props["learned_at"],
                    "expires_at": n.props["expires_at"],
                    "expired": n.props["expires_at"] is not None and now >= n.props["expires_at"]}
                   for n in self.graph.find(type=ANSWER_TYPE)]
        return sorted(out, key=lambda a: a["key"])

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
                "per_session": {s.id: {"llm_calls": s.props["misses"], "hits": s.props["hits"]}
                                for s in sorted(sessions, key=lambda s: s.id)},
            }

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


def _masked(value):
    """``value`` with every string masked, for evidence kept on disk."""
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, dict):
        return {str(k): _masked(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_masked(v) for v in value]
    return value
