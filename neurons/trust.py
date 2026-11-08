"""Automatic trust for condition-scoped claims (docs/BRAIN_AS_A_SERVICE.md, sections 6-7).

A claim earns trust only from evidence independent of the model that proposed it: E1 grounding with fidelity, E2
source-of-record reads, E3 cross-family verification for a configured pair. E0 (same-model verification) and E4
(customer outcomes) never make a claim trusted on their own, and E5 (human review) is an optional override that no
path requires. Trust is a pure function of a claim's evidence rows, its key's policy, the grounded documents and the
clock, so every state can be recomputed after a restart."""

import copy
import hashlib
import json
import math
import re

from .episodes import CONSTRAINT, EPISODE, _rule_record_kinds, constraints as declared_constraints, violations
from .graph import EPISODIC
from .knowledge import KnowledgeError
from .privacy import EMAIL, mask

POLICY_VERSION = "trust/1"
KEY_TYPE, DOCUMENT_TYPE, CLAIM_TYPE = "trust_key", "trust_document", "trust_claim"
DAY = 86400.0
MATURE = 7 * DAY          # an accept counts as E4 only after this long without a negative outcome
PROBATION = 7 * DAY       # a newly trusted claim is withdrawn by one negative outcome during this period
NEGATIVE_WINDOW = 30 * DAY
ACCEPTS_NEEDED = 3.0      # weighted subjects of matured accepts
MAX_TOTAL_UNSIGNED_WEIGHT = 3.0  # total E4 weight across all subjects; equal to the promotion threshold
SUBJECTS_FOR_E0 = 2.0     # weighted capturing subjects that, with an E0 pass, make a low-risk claim provisional
MAX_ROWS, MAX_ACCEPT_ROWS = 512, 400
MAX_DOCUMENT = 48 * 1024   # UTF-8 bytes of a grounded document: fits one 64 KiB HTTP body with its envelope
MAX_DEPTH = 8             # JSON nesting of an answer, so every transport refuses the same values
RISKS = ("low", "medium", "high")
ORIGINS = ("model", "seed", "connector")
NEGATIVE = ("reject", "reopen", "escalate", "correct")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}")
FIELD = re.compile(r"[a-z_][a-z0-9_]{0,63}")
PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]{0,63})\}")
# A number written in a quote: optional sign, optional thousands groups, optional decimals; never part of a word,
# a version ("v1.5") or a longer number ("20" holds no "2").
NUMBER = re.compile(r"(?<![\w.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\w])|(?<![\w.])-?\d+(?:\.\d+)?(?![\w])")
MAX_CONSTRAINTS = 16
KEY_DEFAULTS = {"constraints": [], "item": None}  # key fields that older declarations do not store
EVIDENCE_FIELDS = {
    "E0": ("verdict",), "E1": ("document", "quote", "conditions", "answer"), "E2": ("connector", "value"),
    "E3": ("verdict", "generator", "verifier"), "E4": ("outcome", "weight"), "E5": ("decision",),
}


class TrustError(KnowledgeError):
    """Stable, content-free error for trust operations."""

    MESSAGES = {
        "bad_request": "Invalid trust input",
        "conflict": "Trust state conflicts with this operation",
        "not_found": "Trust record not found",
        "forbidden": "Trust operation is not allowed with this credential",
        "too_large": "Trust operation exceeds its limit",
        "personal_data": "Trust input contains personal data",
    }

    def __init__(self, code="bad_request"):
        self.code = code
        ValueError.__init__(self, self.MESSAGES[code])


def _fail(code="bad_request"):
    raise TrustError(code)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _utf8(value):
    """Refuse text that cannot be stored as UTF-8 (a lone surrogate), with the content-free error, before storage."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        _fail()
    return value


def _name(value, pattern=NAME):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        _fail()
    return value


def _text(value, limit=200):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        _fail()
    return _utf8(value)


def _scalar(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and len(value) <= 200:
        return _utf8(value)
    if isinstance(value, (int, float)) and math.isfinite(value) and abs(value) < 1e15:
        return value
    _fail()


def _depth(value):
    deepest, stack = 0, [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, (dict, list)):
            deepest = max(deepest, depth)
            stack.extend((child, depth + 1) for child in (item.values() if isinstance(item, dict) else item))
    return deepest


def _value(value):
    """An answer: a scalar or bounded JSON (at most 4 KiB encoded and 8 levels deep)."""
    if isinstance(value, (dict, list)):
        if _depth(value) > MAX_DEPTH:
            _fail("too_large")
        try:
            encoded = _canonical(value)
        except (TypeError, ValueError):
            _fail()
        if len(encoded) > 4096:
            _fail("too_large")
        _utf8(json.dumps(value, ensure_ascii=False))
        return copy.deepcopy(value)
    if value is None:
        _fail()
    if isinstance(value, str) and len(value) <= 2000:
        return _utf8(value)
    return _scalar(value)


def _weight(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
        _fail()
    return float(value)


def _norm(value):
    """Comparison form: case- and space-insensitive text, booleans and integral numbers in one spelling."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(int(value)) if float(value).is_integer() else repr(float(value))
    if isinstance(value, str):
        return " ".join(value.lower().split())
    return _canonical(value)


def _private(value):
    """True if any text in the value holds an email address, phone number or card number (``neurons.privacy``)."""
    if isinstance(value, str):
        return mask(value) != value
    if isinstance(value, dict):
        return any(_private(name) or _private(item) for name, item in value.items())
    if isinstance(value, list):
        return any(_private(item) for item in value)
    return False


def _public(*values):
    """Refuse personal data: masking it would store a broken answer, and keeping it would put it on disk."""
    if any(_private(value) for value in values):
        _fail("personal_data")


def _pseudonymous(*identifiers):
    """Subjects, event ids and condition values are identifiers and selectors: only an email address is refused in
    them. The phone and card patterns of content masking would refuse ordinary ids (UUIDs, numeric customer or order
    numbers), so a phone or card number used as a condition value is not detected."""
    values = [value for item in identifiers for value in (item.values() if isinstance(item, dict) else [item])]
    if any(isinstance(value, str) and EMAIL.search(value) for value in values):
        _fail("personal_data")


def _numbers(text):
    return {_norm(float(match.replace(",", ""))) for match in NUMBER.findall(text)}


def _mentions(quote, value):
    """Whether the quote states the value as a whole value: a number as a number token, a boolean as yes/true or
    no/false, text as a whole phrase, and every leaf of structured answers."""
    if isinstance(value, dict):
        return all(_mentions(quote, item) for item in value.values())
    if isinstance(value, list):
        return all(_mentions(quote, item) for item in value)
    if isinstance(value, bool):
        return any(_mentions(quote, word) for word in (("yes", "true") if value else ("no", "false")))
    if isinstance(value, str) and NUMBER.fullmatch(value.strip()):
        value = float(value.strip().replace(",", ""))
    if isinstance(value, (int, float)):
        return _norm(value) in _numbers(quote)
    phrase = _norm(value)
    return bool(phrase) and re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", _norm(quote)) is not None


def _phrase(text):
    return " ".join(text.lower().strip().rstrip("?.!").split())


def _display(value):
    if isinstance(value, bool):
        return "yes" if value else "no"
    return value if isinstance(value, str) else _norm(value)


def render(template, values):
    """Plain placeholder substitution: no attribute access, no format specifications."""
    return PLACEHOLDER.sub(lambda m: _display(values[m.group(1)]) if m.group(1) in values else m.group(0), template)


def _independent(row, spec, documents, t, pairs):
    kind = row["kind"]
    if t - row["at"] >= spec["ttl"]:
        return False  # every independent item expires with the key's ttl and needs re-confirmation
    if kind == "E1":
        document = documents.get(row["document"])
        return document is not None and document["revision"] == row["revision"]
    if kind == "E2":
        return row["match"]
    if kind == "E3":
        return row["verdict"] == "pass" and (row["generator"], row["verifier"]) in pairs
    return kind == "E5" and row["decision"] == "approve"


def _items(spec, rows, documents, t, pairs):
    """Kinds of the currently valid independent items, best first, that the key's policy admits."""
    valid = {row["kind"] for row in rows if _independent(row, spec, documents, t, pairs)}
    sor = any(row["kind"] == "E1" and _independent(row, spec, documents, t, pairs)
              and documents[row["document"]]["source_of_record"] for row in rows)
    if spec["grants"] or spec["risk"] == "high" or spec["scope"] == "subject":
        allowed = ("E2", "E5")
    elif spec["risk"] == "medium":
        allowed = ("E2", "E5", "E1") if sor else ("E2", "E5")
    else:
        allowed = ("E2", "E5", "E1", "E3")
    return [kind for kind in allowed if kind in valid]


def _accepts(rows, t):
    negatives = [row["at"] for row in rows if row["kind"] == "E4" and row["outcome"] in NEGATIVE]
    weights = {}
    for row in rows:
        if row["kind"] != "E4" or row["outcome"] != "accept" or row["at"] + MATURE > t:
            continue
        if any(row["at"] <= at <= row["at"] + MATURE for at in negatives):
            continue
        weights[row["subject"]] = max(weights.get(row["subject"], 0.0), row["weight"])
    return min(sum(weights.values()), MAX_TOTAL_UNSIGNED_WEIGHT)


def _step(spec, rows, documents, t, pairs, previous, since, basis):
    """The state at time ``t`` given the state before it: (state, basis, reason)."""
    seen = [row for row in rows if row["at"] <= t]
    if previous == "withdrawn":
        return previous, basis, None
    if any(row["kind"] == "E2" and not row["match"] for row in seen):
        return "withdrawn", None, "source of record contradicts the claim"
    if any(row["kind"] == "E5" and row["decision"] == "reject" for row in seen):
        return "withdrawn", None, "review rejected the claim"
    negatives = [row["at"] for row in seen if row["kind"] == "E4" and row["outcome"] in NEGATIVE]
    strict = spec["grants"] or spec["risk"] == "high" or spec["scope"] == "subject"
    if strict and negatives:
        return "withdrawn", None, "negative outcome on a strict key"
    if previous == "trusted" and any(since <= at < since + PROBATION for at in negatives):
        return "withdrawn", None, "negative outcome during probation"
    if sum(1 for at in negatives if t - at < NEGATIVE_WINDOW) >= 2:
        return "withdrawn", None, "two negative outcomes within 30 days"
    items = _items(spec, seen, documents, t, pairs)
    if previous == "trusted" and items:
        return "trusted", basis, None
    if items:
        if strict:
            return "trusted", items[0], "independent source"
        if not negatives and _accepts(seen, t) >= ACCEPTS_NEEDED:
            return "trusted", items[0] + "+E4", "independent item and customer outcomes"
    if previous in ("trusted", "stale"):
        if not strict and spec["risk"] == "low":
            return "provisional", None, "trust expired without re-confirmation"
        return "stale", None, "trust expired without re-confirmation"
    if spec["risk"] == "high":
        return "review", None, None
    if spec["scope"] == "subject":
        return "observed", None, None
    ever = any(row["kind"] in ("E1", "E2", "E5") and _independent(row, spec, documents, row["at"], pairs) or
               row["kind"] == "E3" and row["verdict"] == "pass" and (row["generator"], row["verifier"]) in pairs
               for row in seen)
    if ever:
        return "provisional", None, None
    if spec["risk"] == "low" and _verified(seen) and _subjects(seen) >= SUBJECTS_FOR_E0:
        return "provisional", None, None
    return "observed", None, None


def _verified(rows):
    return any(row["kind"] in ("E0", "E3") and row["verdict"] == "pass" for row in rows)


def _subjects(rows):
    weights = {}
    for row in rows:
        if row["kind"] == "capture" and row["origin"] == "model":
            weights[row["subject"]] = max(weights.get(row["subject"], 0.0), row["weight"])
    return sum(weights.values())


def evaluate(spec, rows, documents, now, pairs=frozenset()):
    """Replay a claim's evidence in time order up to ``now``: its state, basis, transition history and the evidence
    that would advance it. Pure: the same inputs always give the same result."""
    times = {row["at"] for row in rows}
    for row in rows:
        if row["kind"] == "E4":
            times.add(row["at"] + MATURE)
        if row["kind"] in ("E1", "E2", "E3", "E5"):
            times.add(row["at"] + spec["ttl"])
    state, basis, since, history = "observed", None, None, []
    for t in sorted(at for at in times | {now} if at <= now):
        new, new_basis, reason = _step(spec, rows, documents, t, pairs, state, since, basis)
        if new != state:
            history.append({"at": t, "from": state, "to": new, "basis": new_basis, "reason": reason})
            if new == "trusted":
                since = t
            state = new
        basis = new_basis if new == "trusted" else None
    wanted = []
    if state != "withdrawn":
        reads = [row["at"] for row in rows if row["kind"] == "E2" and row["match"]]
        if spec["connector"] and (not reads or now - max(reads) >= 0.8 * spec["ttl"]):
            wanted.append("E2")
        grounded = [row["at"] for row in rows if row["kind"] == "E1"]
        if not spec["connector"] and grounded and now - max(grounded) >= 0.8 * spec["ttl"]:
            wanted.append("E1")
        if state == "provisional" or (state == "observed" and spec["risk"] == "low" and spec["scope"] == "tenant"
                                      and not _verified(rows) and _subjects(rows) >= SUBJECTS_FOR_E0):
            wanted.append("E0")
    return {"state": state, "basis": basis, "trusted_since": since, "history": history, "next": wanted}


def _spec(props):
    return {"risk": props["risk"], "grants": props["grants"], "scope": props["scope"],
            "connector": props["connector"], "ttl": props["ttl_days"] * DAY}


class TrustBrain:
    """Catalogue keys, grounded documents and claims as EPISODIC nodes of the brain's graph, so they persist through
    its write-ahead log and stay out of fact reads and queries."""

    def __init__(self, graph, verifier_pairs=()):
        self.graph = graph
        self.pairs = frozenset((generator, verifier) for generator, verifier in verifier_pairs if generator != verifier)
        self.answers = {}

    # ------------------------------------------------------------------ reads

    def _node(self, prefix, name, kind):
        node = self.graph.node(prefix + name)
        if node is None:
            _fail("not_found")
        if (node.type, node.layer) != (kind, EPISODIC):
            _fail("conflict")
        return node.props

    def _key(self, key):
        return self._node("trust:key:", _name(key), KEY_TYPE)

    def _documents(self):
        return {node.props["document"]: node.props for node in self.graph.nodes.values()
                if node.type == DOCUMENT_TYPE and node.layer == EPISODIC}

    def _claims(self, key=None):
        return [dict(node.props, id=node.id) for node in self.graph.nodes.values()
                if node.type == CLAIM_TYPE and node.layer == EPISODIC and (key is None or node.props["key"] == key)]

    def _claim(self, claim_id, subject):
        _text(subject)
        if not isinstance(claim_id, str) or not claim_id.startswith("trust:claim:"):
            _fail("not_found")
        claim = dict(self._node("", claim_id, CLAIM_TYPE), id=claim_id)
        if claim["subject"] is not None and claim["subject"] != subject:
            _fail("not_found")
        return claim

    def _evaluate(self, claim, documents=None):
        spec = _spec(self._key(claim["key"]))
        return evaluate(spec, claim["rows"], self._documents() if documents is None else documents,
                        self.graph.clock(), self.pairs)

    def _view(self, claim, result, **extra):
        return dict({"id": claim["id"], "key": claim["key"], "conditions": copy.deepcopy(claim["conditions"]),
                     "answer": copy.deepcopy(claim["answer"]), "origin": claim["origin"], "state": result["state"],
                     "basis": result["basis"], "next": result["next"]}, **extra)

    # ------------------------------------------------------------------ admin

    def declare_key(self, key, *, fields, risk, grants=None, connector=None, scope="tenant", patterns=(),
                    template="{answer}", ttl_days=30, constraints=None, item=None):
        """``constraints`` (declared constraint ids) and ``item`` (``"answer"`` or a field) come together: ``answer``
        refuses a candidate whose item value a listed constraint forbids for the episode."""
        _name(key)
        if risk == "grants":  # the contract's risk level "grants" is the grants flag on a medium-risk key
            if grants is not None and grants is not True:
                _fail()
            risk, grants = "medium", True
        grants = False if grants is None else grants
        if not isinstance(fields, list) or len(fields) > 16 or len(set(fields)) != len(fields):
            _fail()
        for field in fields:
            _name(field, FIELD)
        if "answer" in fields or risk not in RISKS or not isinstance(grants, bool) or scope not in ("tenant", "subject"):
            _fail()
        if connector is not None:
            _name(connector)
        patterns = list(patterns) if isinstance(patterns, tuple) else patterns
        if not isinstance(patterns, list) or len(patterns) > 64:
            _fail()
        patterns = sorted({_phrase(_text(pattern)) for pattern in patterns})
        _text(template, 2000)
        if any(name not in fields and name != "answer" for name in PLACEHOLDER.findall(template)):
            _fail()
        if isinstance(ttl_days, bool) or not isinstance(ttl_days, (int, float)) or not 0 < ttl_days <= 365:
            _fail()
        if (constraints is None) != (item is None):
            _fail()
        if constraints is not None:
            if not isinstance(constraints, list) or not 0 < len(constraints) <= MAX_CONSTRAINTS:
                _fail()
            constraints = [_name(constraint) for constraint in constraints]
            if len(set(constraints)) != len(constraints) or (item != "answer" and item not in fields):
                _fail()
        spec = {"key": key, "fields": list(fields), "risk": risk, "grants": grants, "connector": connector,
                "scope": scope, "patterns": patterns, "template": template, "ttl_days": ttl_days,
                "constraints": sorted(constraints or []), "item": item}
        with self.graph.lock:
            for constraint in spec["constraints"]:
                node = self.graph.node(constraint)
                if node is None or node.type != CONSTRAINT:
                    _fail("conflict")  # constraints are declared first, through the constraints API
            old = self.graph.node("trust:key:" + key)
            if old is not None:
                current = {name: old.props.get(name, KEY_DEFAULTS.get(name)) for name in spec}
                if current == spec:
                    return {"key": key, "revision": old.props["revision"], "replayed": True}
                if (current["fields"], current["scope"]) != (spec["fields"], spec["scope"]) and self._claims(key):
                    _fail("conflict")
            revision = old.props["revision"] + 1 if old is not None else 1
            stored = {name: value for name, value in spec.items() if KEY_DEFAULTS.get(name, spec) != value}
            self.graph.add_node("trust:key:" + key, KEY_TYPE, EPISODIC, format=1, revision=revision, **stored)
            stale = [name for name in KEY_DEFAULTS if name not in stored and old is not None and name in old.props]
            if stale:  # add_node merges props: a redeclaration without constraints must drop the old ones
                self.graph.unset_props("trust:key:" + key, *stale)
            return {"key": key, "revision": revision, "replayed": False}

    def ground_document(self, document_id, *, revision, text, source_of_record=False):
        _name(document_id)
        _name(revision)
        if not isinstance(text, str) or not text.strip():
            _fail()
        if len(_utf8(text).encode("utf-8")) > MAX_DOCUMENT:
            _fail("too_large")
        if not isinstance(source_of_record, bool):
            _fail()
        props = {"document": document_id, "revision": revision, "text": text, "source_of_record": source_of_record}
        with self.graph.lock:
            old = self.graph.node("trust:document:" + document_id)
            if old is not None and old.props["revision"] == revision:
                if {name: old.props[name] for name in props} != props:
                    _fail("conflict")
                return {"id": document_id, "revision": revision, "replayed": True}
            self.graph.add_node("trust:document:" + document_id, DOCUMENT_TYPE, EPISODIC, format=1, **props)
            return {"id": document_id, "revision": revision, "replayed": False}

    # ------------------------------------------------------------------ capture and evidence

    def capture(self, key, *, conditions, answer, origin, subject, event_id, weight=0.25):
        _text(subject)
        _text(event_id)
        if origin not in ORIGINS:
            _fail()
        weight = _weight(weight)
        answer = _value(answer)
        _public(answer)
        _pseudonymous(subject, event_id, conditions if isinstance(conditions, dict) else {})
        with self.graph.lock:
            spec = self._key(key)
            if not isinstance(conditions, dict) or set(conditions) != set(spec["fields"]):
                _fail()
            conditions = {field: _scalar(conditions[field]) for field in sorted(conditions)}
            owner = subject if spec["scope"] == "subject" else None
            identity = [key, {field: _norm(value) for field, value in conditions.items()}, _norm(answer), owner]
            claim_id = "trust:claim:" + hashlib.sha256(_canonical(identity).encode()).hexdigest()[:40]
            row = {"kind": "capture", "event_id": event_id, "origin": origin, "subject": subject, "weight": weight}
            node = self.graph.node(claim_id)
            if node is None:
                claim = {"id": claim_id, "key": key, "conditions": conditions, "answer": answer, "origin": origin,
                         "subject": owner, "created_at": self.graph.clock(), "rows": []}
            else:
                claim = dict(copy.deepcopy(node.props), id=claim_id)
            return self._append(claim, row, node is None)

    @staticmethod
    def _redundant(rows, row):
        """Rows that cannot change any evaluation are not stored, so per-use gates do not grow a claim."""
        if row["kind"] in ("E0", "E3"):
            fields = ("kind", "verdict", "generator", "verifier")
        elif row["kind"] == "capture" or row["kind"] == "E4" and row["outcome"] == "accept":
            fields = ("kind", "subject", "weight", "origin", "outcome")
        else:
            return False
        return any(all(old.get(name) == row.get(name) for name in fields) for old in rows)

    def _append(self, claim, row, new):
        for old in claim["rows"]:
            if old["event_id"] == row["event_id"]:
                if {name: old.get(name) for name in row} != row:
                    _fail("conflict")
                return self._view(claim, self._evaluate(claim), accepted=True, replayed=True)
        if not new and self._redundant(claim["rows"], row):
            return self._view(claim, self._evaluate(claim), accepted=True, reason="duplicate", replayed=False)
        if len(claim["rows"]) >= MAX_ROWS:
            _fail("too_large")
        if row["kind"] == "E4" and row["outcome"] == "accept" and len(claim["rows"]) >= MAX_ACCEPT_ROWS:
            return self._view(claim, self._evaluate(claim), accepted=False, reason="saturated", replayed=False)
        claim["rows"].append(dict(row, at=self.graph.clock()))
        if new:
            self.graph.add_node(claim["id"], CLAIM_TYPE, EPISODIC, format=1,
                                **{name: value for name, value in claim.items() if name != "id"})
        else:
            self.graph.set_props(claim["id"], rows=claim["rows"])
        return self._view(claim, self._evaluate(claim), accepted=True, replayed=False)

    def evidence(self, claim_id, *, kind, event_id, subject, admin=False, **payload):
        _text(event_id)
        _pseudonymous(subject, event_id)
        if kind not in EVIDENCE_FIELDS:
            _fail()
        if kind == "E5" and not admin:
            _fail("forbidden")
        required = EVIDENCE_FIELDS[kind]
        if set(payload) != set(required) and not (kind == "E4" and set(payload) == {"outcome"}):
            _fail()
        with self.graph.lock:
            claim = copy.deepcopy(self._claim(claim_id, subject))
            spec = self._key(claim["key"])
            row = {"kind": kind, "event_id": event_id, "subject": subject}
            if kind in ("E0", "E3"):
                if payload["verdict"] not in ("pass", "fail", "unsure"):
                    _fail()
                row["verdict"] = payload["verdict"]
                if kind == "E3":
                    row.update(generator=_name(payload["generator"]), verifier=_name(payload["verifier"]))
            elif kind == "E1":
                document = self._documents().get(_name(payload["document"]))
                if document is None:
                    _fail("not_found")
                document = dict(document, id=document["document"])
                quote = _text(payload["quote"], 2000)
                second = payload["conditions"]
                if not isinstance(second, dict):
                    _fail()
                _public(quote, payload["answer"])  # the second extraction is only compared, never stored
                grounded = len(quote.strip()) >= 8 and quote in document["text"]
                mentioned = all(_mentions(quote, value)
                                for value in list(claim["conditions"].values()) + [claim["answer"]])
                faithful = mentioned and (
                    {field: _norm(_scalar(value)) for field, value in second.items()} ==
                    {field: _norm(value) for field, value in claim["conditions"].items()}
                    and _norm(_value(payload["answer"])) == _norm(claim["answer"]))
                if not (grounded and faithful):
                    return self._view(claim, self._evaluate(claim), accepted=False,
                                      reason="not_grounded" if not grounded else "fidelity", replayed=False)
                row.update(document=document["id"], revision=document["revision"], quote=quote)
            elif kind == "E2":
                if spec["connector"] is None or payload["connector"] != spec["connector"]:
                    _fail("conflict")
                value = _value(payload["value"])
                _public(value)
                row.update(connector=spec["connector"], match=_norm(value) == _norm(claim["answer"]))
            elif kind == "E4":
                if payload["outcome"] not in ("accept",) + NEGATIVE:
                    _fail()
                row.update(outcome=payload["outcome"], weight=_weight(payload.get("weight", 0.25)))
            else:
                if payload["decision"] not in ("approve", "reject"):
                    _fail()
                row["decision"] = payload["decision"]
            return self._append(claim, row, False)

    # ------------------------------------------------------------------ serving

    def answer(self, *, subject, question=None, key=None, context=None, episode=None):
        """Resolve before the caller's model is called: trusted, provisional, clarify, miss, unknown, or refused when
        a constraint the key declares forbids the candidate's item for ``episode`` (an episode of ``subject``)."""
        _text(subject)
        context = {} if context is None else context
        if not isinstance(context, dict) or len(context) > 64:
            _fail()
        for name, value in context.items():
            _text(name)
            if value is not None:
                _scalar(value)
        if (question is None) == (key is None):
            _fail()
        if episode is not None:
            _text(episode)
        with self.graph.lock:
            episode_props = None
            if episode is not None:
                node = self.graph.node(episode)
                if (node is None or node.type != EPISODE or node.layer != EPISODIC
                        or node.props.get("subject") not in (None, subject)):
                    _fail("forbidden")  # the same error whether the episode is missing or another subject's
                episode_props = node.props
            if key is None:
                phrase = _phrase(_text(question, 2000))
                keys = [node.props["key"] for node in self.graph.nodes.values()
                        if node.type == KEY_TYPE and node.layer == EPISODIC and phrase in node.props["patterns"]]
                if len(keys) != 1:
                    return self._result("unknown", None, reason="no single key matches the question")
                key = keys[0]
            spec = self._key(key)
            missing = [field for field in spec["fields"] if context.get(field) in (None, "")]
            if missing:
                return self._result("clarify", key, missing=missing)
            rules = self._rules(spec)
            if episode_props is None and any(_rule_record_kinds(rule) for rule in rules):
                return self._result("clarify", key, missing=["episode"])
            wanted = {field: _norm(context[field]) for field in spec["fields"]}
            documents, served, held = self._documents(), [], []
            for claim in self._claims(key):
                if claim["subject"] not in (None, subject):
                    continue
                if {field: _norm(value) for field, value in claim["conditions"].items()} != wanted:
                    continue
                result = self._evaluate(claim, documents)
                if result["state"] == "trusted":
                    served.append((claim, result))
                elif not spec["grants"] and (result["state"] == "provisional" or "E0" in result["next"]):
                    held.append((claim, result))
            if served:
                if len({_norm(claim["answer"]) for claim, _ in served}) > 1:
                    return self._result("miss", key, reason="conflicting trusted claims")
                claim, result = min(served, key=lambda pair: pair[0]["id"])
                found = self._violations(spec, rules, claim, context, episode_props)
                if found:
                    return self._result("refused", key, violations=found, policy=POLICY_VERSION)
                values = dict(context, answer=claim["answer"])
                return self._result("trusted", key, claim=self._view(claim, result),
                                    text=render(spec["template"], values), policy=POLICY_VERSION)
            if held:
                claim, result = min(held, key=lambda pair: (pair[1]["state"] != "provisional",
                                                            -_subjects(pair[0]["rows"]), pair[0]["created_at"],
                                                            pair[0]["id"]))
                found = self._violations(spec, rules, claim, context, episode_props)
                if found:
                    return self._result("refused", key, violations=found, policy=POLICY_VERSION)
                return self._result("provisional", key, claim=self._view(claim, result), policy=POLICY_VERSION)
            return self._result("miss", key)

    def _rules(self, spec):
        """The enforced constraints the key declares (a constraint declared as stored-only takes no part)."""
        wanted = set(spec.get("constraints") or ())
        return [rule for rule in declared_constraints(self.graph)
                if rule["id"] in wanted and rule.get("enforced", True)]

    def _violations(self, spec, rules, claim, context, episode_props):
        """Read-only: the declared constraints the candidate's item breaks, as {"constraint", "reason"}."""
        if not rules:
            return []
        value = claim["answer"] if spec.get("item") == "answer" else context.get(spec.get("item"))
        item = value if isinstance(value, str) else ""
        records = episode_props["records"] if episode_props is not None else []
        wanted = {rule["id"] for rule in rules}
        return [found for found in violations(self.graph, item, records, episode=episode_props)
                if found["constraint"] in wanted]

    def _result(self, decision, key, **extra):
        self.answers[decision] = self.answers.get(decision, 0) + 1
        result = {"decision": decision, "key": key, "claim": None, "text": None, "missing": [], "reason": None}
        result.update(extra)
        return result

    def claim(self, claim_id, *, subject):
        with self.graph.lock:
            claim = self._claim(claim_id, subject)
            result = self._evaluate(claim)
            kinds = {}
            for row in claim["rows"]:
                kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
            return self._view(claim, result, history=result["history"], evidence=kinds,
                              trusted_since=result["trusted_since"], policy=POLICY_VERSION)

    def stats(self):
        with self.graph.lock:
            documents, states, promotions, keys = self._documents(), {}, {}, 0
            for node in self.graph.nodes.values():
                keys += node.type == KEY_TYPE and node.layer == EPISODIC
            for claim in self._claims():
                result = self._evaluate(claim, documents)
                states[result["state"]] = states.get(result["state"], 0) + 1
                for change in result["history"]:
                    if change["to"] == "trusted":
                        promotions[change["basis"]] = promotions.get(change["basis"], 0) + 1
            return {"policy": POLICY_VERSION, "keys": keys, "documents": len(documents),
                    "claims": dict(sorted(states.items())), "promotions": dict(sorted(promotions.items())),
                    "answers": dict(sorted(self.answers.items()))}


OPERATIONS = {
    "capture": ("capture", ("key", "conditions", "answer", "origin", "subject", "event_id"), ("weight",)),
    "evidence": ("evidence", ("id", "kind", "event_id", "subject"),
                 ("verdict", "document", "quote", "conditions", "answer", "connector", "value", "generator",
                  "verifier", "outcome", "weight", "decision")),
    "answer": ("answer", ("subject",), ("question", "key", "context", "episode")),
    "claim": ("claim", ("id", "subject"), ()),
    "stats": ("stats", (), ()),
    "keys": ("declare_key", ("key", "fields", "risk"), ("grants", "connector", "scope", "patterns", "template",
                                                         "ttl_days", "constraints", "item")),
    "documents": ("ground_document", ("id", "revision", "text"), ("source_of_record",)),
}
ADMIN_OPERATIONS = ("keys", "documents", "evidence")
# role -> (operations, evidence kinds, highest weight on capture and E4). One role per transport credential: the brain
# token is "caller" ("reporter" when the request is a valid signed report), the connector token "connector", the
# verifier token "verifier", the admin token "admin". Independent evidence (E1, E2, E3) never comes from the caller.
ROLES = {
    "caller": (("capture", "evidence", "answer", "claim", "stats"), ("E0", "E4"), 0.25),
    "reporter": (("capture", "evidence", "answer", "claim", "stats"), ("E0", "E4"), 1.0),
    "connector": (("evidence",), ("E2",), 0.0),
    "verifier": (("evidence",), ("E1", "E3"), 0.0),
    "admin": (("keys", "documents", "evidence"), tuple(EVIDENCE_FIELDS), 1.0),
}


def _authorize(operation, body, role):
    """Refuse, before anything is written, an operation, evidence kind or weight the role does not hold."""
    if not isinstance(role, str) or role not in ROLES:
        _fail()
    operations, kinds, limit = ROLES[role]
    if operation not in operations:
        _fail("forbidden")
    kind = body.get("kind")
    if operation == "evidence" and not isinstance(kind, str):
        _fail()
    if operation == "evidence" and kind in EVIDENCE_FIELDS and kind not in kinds:
        _fail("forbidden")
    weight = body.get("weight")
    if (operation == "capture" or kind == "E4") and isinstance(weight, (int, float)) and not isinstance(weight, bool) \
            and weight > limit:
        _fail("forbidden")


def dispatch(brain, operation, body, *, admin=False, role=None):
    """Validate a transport body against the operation's fields and the caller's ``role``, then call the facade.
    Without a role (in-process callers) the facade decides as it always has, with E5 only when ``admin``."""
    method, required, optional = OPERATIONS[operation]
    if not isinstance(body, dict) or set(required) - body.keys() or body.keys() - set(required) - set(optional):
        _fail()
    if role is not None:
        _authorize(operation, body, role)
        admin = role == "admin"
    arguments = dict(body)
    if "id" in arguments:
        arguments["claim_id" if operation in ("evidence", "claim") else "document_id"] = arguments.pop("id")
    if operation == "evidence":
        arguments["admin"] = admin
    if operation == "keys":
        if "grants" in arguments and arguments["grants"] is None:
            _fail()  # null is not a grants flag; leave the field out to take the default
        arguments.setdefault("patterns", [])
    return getattr(brain, method)(**arguments)
