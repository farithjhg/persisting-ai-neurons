"""Learned answers: consult -> host answers -> learn -> reuse.

When the Brain cannot ground a question (a MISS), the host's own flow (its LLM, its tools)
answers it. The host may hand that answer back with the ``learn_key`` the consult turn
issued; the Brain keeps it, and the next guest who asks the same question is answered from
memory: a HIT with zero LLM calls.

What "the same question" means is decided by the Brain, not by string equality: the key is
built from the understood question (the dishes it names, its content words, the answer
language), see :func:`question_key`. Each answer about a dish carries a fingerprint of that
dish's menu facts, so a changed description or price makes the answer stale and the question
is learned again.

Safety. An answer is never learned or served for an allergen topic (the allergen guard owns
those, FACT-only), never when the question or answer carries masked personal data, and never
when the answer itself makes an allergen claim (:func:`makes_allergen_claim`). Standard
library only; the memory is an append-only JSONL file (or in-memory when no path is given).
"""

import hashlib
import json
import os
import re
import threading
import time
import unicodedata

from neurons.trust import NEGATIVE_WINDOW

# Words that carry no meaning for "is this the same question" (English and Spanish).
# Negations ("not", "no", "sin", "without") are deliberately NOT here.
STOPWORDS = frozenset("""
a an the is are was be been am i im i'm you we they he she it its it's this that these those my your our their me us
do does did have has had there here can could would will should may might please pls tell about of to for in on at
with from by and or so any some what whats what's which who how when where why time
el la los las lo un una unos unas de del al a que es son hay tiene tienen tienes teneis tenéis tenemos por favor me mi
mis tu tus su sus se te nos os y o en con para como cual cuál cuales qué cómo puedo puede podeis podéis podemos
quiero queria quería saber dime decir cuentame cuéntame sobre este esta esto ese esa eso cuando cuándo donde dónde hora
""".split())

# Phrasings that ask what a dish is: all of them mean the same "describe" question.
DESCRIBE_WORDS = frozenset("""
describe explain explanation detail details tell about whats what what's is it like plate dish
explica explicame explícame describe describeme descríbeme detalle detalles plato cuentame cuéntame como cómo es
que qué lleva hablame háblame habla""".split())

# An answer that claims a dish is free of an allergen or safe for an allergy is a safety
# decision; only the FACT-only allergen guard may make it, so such an answer is never learned.
_CLAIM_PATTERNS = [
    r"\ballergen[- ]?free\b", r"\bfree (?:from|of) (?:the )?(?:major |main |any )?allergens?\b",
    r"\bno (?:contains? )?allergens?\b", r"\bdoes(?:n'?t| not) contain\b", r"\bcontains? no\b",
    r"\bsafe for (?:people with |those with |your |anyone with )?(?:an? )?(?:\w+ )?(?:allerg|intoleran|celiac|coeliac)",
    r"\bsuitable for (?:\w+ )?(?:allerg|intoleran|celiac|coeliac)", r"\b(?:gluten|lactose|dairy|nut|egg)[- ]free\b",
    r"\bsin al[eé]rgenos\b", r"\blibre de\b", r"\bno contiene\b", r"\bno lleva\b",
    r"\bapt[oa] para (?:\w+ )?(?:al[eé]rgic|intoleran|cel[ií]ac)", r"\bseguro para (?:\w+ )?(?:al[eé]rgic|intoleran|cel[ií]ac)",
    r"\bsin (?:gluten|lactosa|huevo|frutos secos|cacahuete)\b",
]
_CLAIM_RE = re.compile("|".join(_CLAIM_PATTERNS), re.IGNORECASE)

# Placeholders privacy.mask leaves where personal data was: such text is never learned.
_MASKED_RE = re.compile(r"\[(?:email|phone|card)\]")

MAX_ANSWER_CHARS = 4000


def normalize_tokens(text):
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9& ]+", " ", text).split()


def _fold(word):
    return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))


_STOP = frozenset(_fold(w) for w in STOPWORDS)
_DESCRIBE = frozenset(_fold(w) for w in DESCRIBE_WORDS)


def makes_allergen_claim(text):
    return bool(_CLAIM_RE.search(text or ""))


def has_masked_data(text):
    return bool(_MASKED_RE.search(text or ""))


def topic(tokens):
    """The content of a question once dish names are removed: ``describe`` when it only asks
    what the dish is, otherwise its content words, sorted (word order does not change the question)."""
    content = [t for t in tokens if t not in _STOP]
    if not content or all(t in _DESCRIBE for t in content):
        return "describe"
    return " ".join(sorted(set(content)))


def question_key(item_ids, residual_tokens, language):
    """``<items or *>|<topic>|<language>``: the same question about the same dishes in the same language."""
    items = ",".join(sorted(set(item_ids))) or "*"
    lang = (language or "en").strip().lower()[:8] or "en"
    return f"{items}|{topic(residual_tokens)}|{lang}"


def parse_key(key):
    """(item ids, topic, language) or raise ValueError."""
    if not isinstance(key, str) or key.count("|") != 2:
        raise ValueError("malformed learn_key")
    items, topic_, lang = key.split("|")
    if not topic_ or not lang:
        raise ValueError("malformed learn_key")
    return ([] if items == "*" else items.split(",")), topic_, lang


def fingerprint(graph, item_ids):
    """Hash of the menu facts an answer about these dishes depends on (name, description, price)."""
    parts = []
    for iid in sorted(set(item_ids)):
        node = graph.node(iid)
        p = node.props if node is not None else {}
        parts.append(f"{iid}\x1f{p.get('name')}\x1f{p.get('description')}\x1f{p.get('price')}")
    return hashlib.sha256("\x1e".join(parts).encode("utf-8")).hexdigest()[:16]


VERDICTS = ("confirmed", "wrong")
SOURCES = ("guest", "staff", "audit")
MAX_EVENT_ID_CHARS = 200

# A learned-answer HIT is audited with probability max(AUDIT_FLOOR, 1 / (1 + confirmed)): every new answer is
# checked the first time it is served, and a well-confirmed one still one time in twenty.
AUDIT_FLOOR = 0.05


class OutcomeConflict(Exception):
    """The same outcome event was reported again with another verdict."""


def withdrawal_reason(entry, source):
    """Why a learned answer that was just marked wrong is withdrawn, or ``None`` to keep serving it.

    A staff correction withdraws at once; otherwise more wrongs than confirmations (Hippo's net-wrong rule), or two
    wrongs closer together than the trust ladder's negative window."""
    if source == "staff":
        return "staff-correction"
    if entry["wrong"] - entry["confirmed"] >= 1:
        return "net-wrong"
    times = sorted(entry["wrong_at"])
    if any(later - earlier < NEGATIVE_WINDOW for earlier, later in zip(times, times[1:])):
        return "two-wrong-in-window"
    return None


class AnswerMemory:
    """Learned answers by question key, optionally persisted to an append-only JSONL file.

    Each answer counts how often it was served and how often it was confirmed or marked wrong; a wrong answer is
    withdrawn by :func:`withdrawal_reason`. The log holds four kinds of line: a learned answer (``key`` and
    ``text``, which starts a new entry with zero counters), ``forget``, ``op: served`` and ``op: outcome`` (which
    carries ``withdraw`` when the outcome withdrew the answer). The counters are rebuilt by replaying it."""

    def __init__(self, path=None, clock=time.time):
        self.path = path
        self.clock = clock
        self._lock = threading.Lock()
        self._answers = {}      # key -> the live entry
        self._withdrawn = {}    # key -> withdrawn entries, oldest first
        self._events = {}       # key -> {event_id: (verdict, entry)}, across every entry learned under the key
        self.totals = {"confirmed": 0, "wrong": 0, "audits": 0, "audit_disagreements": 0, "withdrawn": 0}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue  # a torn last line from a crash: skip it, the rest is intact
                    if isinstance(rec, dict):
                        self._apply(rec)

    def __len__(self):
        return len(self._answers)

    def get(self, key):
        return self._answers.get(key)

    def all(self):
        return dict(self._answers)

    def withdrawn(self):
        return {key: list(entries) for key, entries in self._withdrawn.items()}

    def put(self, key, text, fp, source="host"):
        rec = {"key": key, "text": text, "fingerprint": fp, "source": source, "learned_at": self.clock()}
        with self._lock:
            self._append(rec)
            self._apply(rec)
            return dict(public(self._answers[key]), text=text, source=source, learned_at=rec["learned_at"])

    def forget(self, key):
        with self._lock:
            if key not in self._answers:
                return False
            rec = {"key": key, "forget": True, "at": self.clock()}
            self._append(rec)
            self._apply(rec)
            return True

    def served(self, key):
        """Count one serve of the live answer under ``key``. Flushed, not fsynced: a crash may lose a count. Nothing
        is counted when the answer was forgotten or withdrawn since it was read (a concurrent turn)."""
        with self._lock:
            if key not in self._answers:
                return
            rec = {"op": "served", "key": key, "at": self.clock()}
            self._append(rec, sync=False)
            self._apply(rec)

    def outcome(self, key, event_id, verdict, source):
        """Record whether the live answer under ``key`` was right; idempotent on ``(key, event_id)``.

        Returns the entry's counters and state with ``replayed``. An ``event_id`` already reported under this key is
        a replay of the entry it was reported for, even when that entry was withdrawn or replaced since. Raises
        ``ValueError`` for bad input, ``KeyError`` when no live answer has this key (never learned, forgotten or
        withdrawn) and :class:`OutcomeConflict` when ``event_id`` was already reported with another verdict."""
        if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > MAX_EVENT_ID_CHARS:
            raise ValueError(f"'event_id' must be a non-blank string of at most {MAX_EVENT_ID_CHARS} characters")
        if verdict not in VERDICTS:
            raise ValueError(f"'verdict' must be one of {', '.join(VERDICTS)}")
        if source not in SOURCES:
            raise ValueError(f"'source' must be one of {', '.join(SOURCES)}")
        if not isinstance(key, str):
            raise KeyError(key)
        with self._lock:
            seen = self._events.get(key, {}).get(event_id)
            if seen is not None:
                if seen[0] != verdict:
                    raise OutcomeConflict(f"event {event_id!r} was already reported as {seen[0]!r}")
                return dict(public(seen[1]), replayed=True)
            entry = self._answers.get(key)
            if entry is None:
                raise KeyError(key)
            rec = {"op": "outcome", "key": key, "event_id": event_id, "verdict": verdict, "source": source,
                   "at": self.clock()}
            if verdict == "wrong":
                trial = dict(entry, wrong=entry["wrong"] + 1, wrong_at=entry["wrong_at"] + [rec["at"]])
                reason = withdrawal_reason(trial, source)
                if reason:
                    rec["withdraw"] = reason
            self._append(rec)
            self._apply(rec)
            return dict(public(entry), replayed=False)

    def _apply(self, rec):
        key = rec.get("key")
        if rec.get("forget"):
            self._answers.pop(key, None)
            return
        op = rec.get("op")
        if op is None:
            if key and rec.get("text"):
                self._answers[key] = {**rec, "served": 0, "confirmed": 0, "wrong": 0, "last_served": None,
                                      "state": "live", "withdrawn_reason": None, "wrong_at": []}
            return
        entry = self._answers.get(key)
        # A hand-edited or foreign line without a usable time or event id is skipped, never fatal.
        if entry is None or isinstance(rec.get("at"), bool) or not isinstance(rec.get("at"), (int, float)):
            return
        if op == "served":
            entry["served"] += 1
            entry["last_served"] = rec["at"]
        elif (op == "outcome" and rec.get("verdict") in VERDICTS and isinstance(rec.get("event_id"), str)
              and rec["event_id"] not in self._events.get(key, {})):
            verdict, audit = rec["verdict"], rec.get("source") == "audit"
            self._events.setdefault(key, {})[rec["event_id"]] = (verdict, entry)
            entry[verdict] += 1
            self.totals[verdict] += 1
            if audit:
                self.totals["audits"] += 1
            if verdict == "wrong":
                entry["wrong_at"].append(rec["at"])
                if audit:
                    self.totals["audit_disagreements"] += 1
            if rec.get("withdraw"):
                entry["state"], entry["withdrawn_reason"] = "withdrawn", rec["withdraw"]
                self._withdrawn.setdefault(key, []).append(self._answers.pop(key))
                self.totals["withdrawn"] += 1

    def _append(self, rec, sync=True):
        if not self.path:
            return
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            if sync:
                os.fsync(fh.fileno())


def public(entry):
    """An entry's counters and state, without its bookkeeping (event ids, wrong times)."""
    return {"key": entry["key"], "served": entry["served"], "confirmed": entry["confirmed"], "wrong": entry["wrong"],
            "last_served": entry["last_served"], "state": entry["state"],
            "withdrawn_reason": entry["withdrawn_reason"]}
