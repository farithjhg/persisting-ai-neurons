"""Scoped knowledge lifecycle and deterministic resolution for trusted backends."""

import copy
import hashlib
import json
import math
import re

from .episodes import EpisodeBrain
from .graph import EPISODIC

REGISTRY = "knowledge:state"
REGISTRY_TYPE = "knowledge_registry"
MAX_ITEMS = 1000
MAX_FEEDBACK = 2000
MAX_BYTES = 32768
MAX_EVIDENCE = 8


class KnowledgeError(ValueError):
    """Stable, content-free error for knowledge operations."""

    def __init__(self, code="bad_request"):
        self.code = code
        super().__init__({
            "bad_request": "Invalid knowledge input",
            "conflict": "Knowledge state conflicts with this operation",
            "not_found": "Knowledge not found",
            "forbidden": "Knowledge context is unavailable",
            "too_large": "Knowledge operation exceeds its limit",
        }[code])


def _fail(code="bad_request"):
    raise KnowledgeError(code)


def _text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        _fail()
    return value


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _json(value):
    def check(current, depth):
        if depth > 16:
            _fail("too_large")
        if isinstance(current, dict):
            for key, child in current.items():
                if not isinstance(key, str):
                    _fail()
                check(child, depth + 1)
        elif isinstance(current, list):
            for child in current:
                check(child, depth + 1)
        elif current is not None and type(current) not in (str, bool, int, float):
            _fail()
    check(value, 0)
    try:
        encoded = _canonical(value)
    except (ValueError, TypeError, OverflowError):
        _fail()
    if len(encoded.encode("utf-8")) > MAX_BYTES:
        _fail("too_large")
    return copy.deepcopy(value)


def _object(value, required=(), optional=()):
    if not isinstance(value, dict) or set(required) - value.keys() or value.keys() - set(required) - set(optional):
        _fail()
    return value


def _dispatch(brain, operation, body):
    fields = {
        "observe": (("event", "subject"), ()),
        "resolve": (("request", "subject"), ()),
        "feedback": (("event_id", "id", "subject", "outcome"), ()),
        "publish": (("id", "valid_until"), ("scope", "supersedes")),
        "revoke": (("id",), ()),
    }
    required, optional = fields[operation]
    arguments = dict(_object(body, required, optional))
    if "id" in arguments:
        arguments["item_id"] = arguments.pop("id")
    return getattr(brain, operation)(**arguments)


def _time(value):
    try:
        valid = type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        valid = False
    if not valid:
        _fail()
    return value


def _names(value, limit=64):
    if not isinstance(value, list):
        _fail()
    if len(value) > limit:
        _fail("too_large")
    for entry in value:
        _text(entry)
    if len(set(value)) != len(value):
        _fail()
    return value


def _context(value):
    if not isinstance(value, dict):
        _fail()
    for key, scalar in value.items():
        _text(key)
        if scalar is not None and type(scalar) not in (str, int, float, bool):
            _fail()
    return value


def _visible(item, subject):
    return item["scope"] == "tenant" or item["subject"] == subject


def _present(context, key):
    return key in context and context[key] is not None and context[key] != ""


def _matches(match, context):
    return all(not _present(context, key) or _canonical(context[key]) == _canonical(value)
               for key, value in match.items())


def _descriptor(item):
    return {"id": item["id"], "revision": item["event"]["source"]["revision"],
            "source": copy.deepcopy(item["event"]["source"]), "valid_until": item["approval"]["valid_until"]}


class KnowledgeBrain:
    """Atomic, bounded registry over the existing graph's write-ahead mutations."""

    def __init__(self, graph):
        self.graph = graph

    def _state(self):
        node = self.graph.node(REGISTRY)
        if node is None:
            return {"format": 1, "items": {}, "feedback": {}}
        if (node.type, node.layer) != (REGISTRY_TYPE, EPISODIC) or node.props.get("format") != 1:
            _fail("conflict")
        return copy.deepcopy(node.props)

    def _write(self, state):
        self.graph.add_node(REGISTRY, REGISTRY_TYPE, EPISODIC, **state)

    @staticmethod
    def _item(state, item_id):
        _text(item_id)
        item = state["items"].get(item_id)
        if item is None:
            _fail("not_found")
        return item

    def observe(self, event, *, subject):
        _text(subject)
        event = _json(event)
        _object(event, ("event_id", "source", "observed_at", "claim"))
        _text(event["event_id"])
        _object(event["source"], ("id", "revision"))
        _text(event["source"]["id"])
        _text(event["source"]["revision"])
        _time(event["observed_at"])
        claim = _object(event["claim"], ("key", "kind", "value"), ("requires", "match", "dependencies", "refresh"))
        _text(claim["key"])
        if claim["kind"] not in ("fact", "procedure"):
            _fail()
        _names(claim.get("requires", []))
        _context(claim.get("match", {}))
        dependencies = claim.get("dependencies", [])
        if not isinstance(dependencies, list):
            _fail()
        if len(dependencies) > 16:
            _fail("too_large")
        for dependency in dependencies:
            _object(dependency, ("id", "revision"))
            _text(dependency["id"])
            _text(dependency["revision"])
        if len({_canonical(dependency) for dependency in dependencies}) != len(dependencies):
            _fail()
        refresh = claim.get("refresh")
        if claim["kind"] == "fact":
            if not isinstance(claim["value"], dict) or refresh is not None:
                _fail()
        else:
            if claim["value"] is not None:
                _fail()
            _object(refresh, ("connector", "fields"))
            _text(refresh["connector"])
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", refresh["connector"]):
                _fail()
            _names(refresh["fields"])
        identity = [subject, event["source"], event["event_id"]]
        item_id = "knowledge:" + hashlib.sha256(_canonical(identity).encode()).hexdigest()
        with self.graph.lock:
            state = self._state()
            old = state["items"].get(item_id)
            if old is not None:
                if _canonical(old["event"]) != _canonical(event):
                    _fail("conflict")
                return {"id": item_id, "state": "candidate", "replayed": True}
            if event["observed_at"] > self.graph.clock():
                _fail()
            if len(state["items"]) >= MAX_ITEMS:
                _fail("too_large")
            state["items"][item_id] = {"id": item_id, "subject": subject, "scope": "subject",
                                        "state": "candidate", "event": event, "approval": None}
            self._write(state)
            return {"id": item_id, "state": "candidate", "replayed": False}

    @staticmethod
    def _proof(items, item_id, subject, now, context=None):
        found = {}
        pending = [(item_id, None, (), False)]
        while pending:
            current_id, revision, ancestors, check_peers = pending.pop()
            item = items.get(current_id)
            if item is None or current_id in ancestors or not _visible(item, subject) or item["state"] != "published":
                return None
            if revision is not None and item["event"]["source"]["revision"] != revision:
                return None
            if not item["event"]["observed_at"] <= now < item["approval"]["valid_until"]:
                return None
            claim = item["event"]["claim"]
            match = claim.get("match", {})
            if revision is not None and context is not None:
                required = set(match) | set(claim.get("requires", []))
                if any(not _present(context, key) for key in required) or not _matches(match, context):
                    return None
            if current_id in found:
                continue
            found[current_id] = item
            pending.extend((dependency["id"], dependency["revision"], ancestors + (current_id,), True)
                           for dependency in claim.get("dependencies", []))
            if check_peers and claim["kind"] == "fact":
                for peer in items.values():
                    peer_claim = peer["event"]["claim"]
                    if peer["id"] == current_id or peer["state"] != "published" or not _visible(peer, subject):
                        continue
                    if peer_claim["kind"] != "fact" or peer_claim["key"] != claim["key"]:
                        continue
                    peer_match = peer_claim.get("match", {})
                    if not _matches(peer_match, match) or not _matches(peer_match, context or match):
                        continue
                    if _canonical(peer_claim["value"]) != _canonical(claim["value"]):
                        return None
                    pending.append((peer["id"], peer["event"]["source"]["revision"], (), False))
        return found

    def publish(self, item_id, *, valid_until, scope="subject", supersedes=()):
        _time(valid_until)
        if scope not in ("subject", "tenant"):
            _fail()
        supersedes = list(supersedes) if isinstance(supersedes, tuple) else supersedes
        _names(supersedes)
        approval = {"valid_until": valid_until, "scope": scope, "supersedes": sorted(supersedes)}
        with self.graph.lock:
            state = self._state()
            item = self._item(state, item_id)
            if item["state"] == "published" and item["approval"] == approval:
                return {"id": item_id, "state": "published", "replayed": True}
            if item["state"] != "candidate":
                _fail("conflict")
            now = self.graph.clock()
            if valid_until <= max(now, item["event"]["observed_at"]):
                _fail()
            claim = item["event"]["claim"]
            for old_id in supersedes:
                old = state["items"].get(old_id)
                if old is None or old["state"] != "published" or old["scope"] != scope:
                    _fail("conflict")
                old_claim = old["event"]["claim"]
                if (scope == "subject" and old["subject"] != item["subject"]) or old_claim["key"] != claim["key"]:
                    _fail("conflict")
                if _canonical(old_claim.get("match", {})) != _canonical(claim.get("match", {})):
                    _fail("conflict")
                old["state"] = "superseded"
            item.update(state="published", scope=scope, approval=approval)
            subject = item["subject"] if scope == "subject" else None
            if self._proof(state["items"], item_id, subject, now) is None:
                _fail("conflict")
            self._write(state)
            return {"id": item_id, "state": "published", "replayed": False}

    def revoke(self, item_id):
        with self.graph.lock:
            state = self._state()
            item = self._item(state, item_id)
            replayed = item["state"] == "revoked"
            if not replayed:
                item["state"] = "revoked"
                self._write(state)
            return {"id": item_id, "state": "revoked", "replayed": replayed}

    def feedback(self, event_id, item_id, *, subject, outcome):
        _text(event_id)
        _text(subject)
        if outcome not in ("accepted", "rejected", "lapsed"):
            _fail()
        payload = {"id": item_id, "outcome": outcome}
        key = hashlib.sha256(_canonical([subject, event_id]).encode()).hexdigest()
        with self.graph.lock:
            state = self._state()
            item = self._item(state, item_id)
            if not _visible(item, subject):
                _fail("not_found")
            old = state["feedback"].get(key)
            if old is not None:
                if old != payload:
                    _fail("conflict")
                return dict(payload, replayed=True)
            if len(state["feedback"]) >= MAX_FEEDBACK:
                _fail("too_large")
            state["feedback"][key] = payload
            self._write(state)
            return dict(payload, replayed=False)

    def resolve(self, request, *, subject):
        _text(subject)
        request = _json(request)
        _object(request, ("key",), ("context", "episode", "candidate_ids"))
        _text(request["key"])
        _names(request.get("candidate_ids", []))
        _context(request.get("context", {}))
        result = {"decision": "reason", "answer": None, "evidence": [], "missing": [], "refresh": None,
                  "usage": {"core_resolutions": 1, "llm_calls": 0}}
        with self.graph.lock:
            context = {}
            if "episode" in request:
                _text(request["episode"])
                try:
                    episode = EpisodeBrain(self.graph).episode(request["episode"])
                except KeyError:
                    _fail("forbidden")
                if episode["subject"] != subject or episode["status"] != "open":
                    _fail("forbidden")
                for record in episode["records"]:
                    if record["kind"] == "knowledge_context":
                        context.update(_context(record["data"].get("fields", {})))
            context.update(request.get("context", {}))
            _json(context)
            items = self._state()["items"]
            now = self.graph.clock()
            facts, procedures, missing = [], [], set()
            incomplete_fact = False
            for item in items.values():
                claim = item["event"]["claim"]
                eligible = _visible(item, subject) and item["state"] == "published"
                eligible = eligible and claim["key"] == request["key"]
                if not eligible or not _matches(claim.get("match", {}), context):
                    continue
                required = set(claim.get("requires", [])) | set(claim.get("match", {}))
                if claim["kind"] == "procedure":
                    required.update(claim["refresh"]["fields"])
                absent = {key for key in required if not _present(context, key)}
                proof = self._proof(items, item["id"], subject, now, context)
                if absent:
                    if item["event"]["observed_at"] <= now < item["approval"]["valid_until"]:
                        missing.update(absent)
                    if claim["kind"] == "fact":
                        incomplete_fact = True
                    continue
                if claim["kind"] == "fact":
                    facts.append((item, proof))
                elif proof is not None:
                    procedures.append(item)
            if missing:
                return dict(result, decision="clarify", missing=sorted(missing))
            if facts and not incomplete_fact and all(proof is not None for _, proof in facts):
                values = {_canonical(item["event"]["claim"]["value"]) for item, _ in facts}
                if len(values) != 1:
                    return result
                evidence = {key: support for _, proof in facts for key, support in proof.items()}
                if len(evidence) <= MAX_EVIDENCE:
                    return dict(result, decision="answer", answer=copy.deepcopy(facts[0][0]["event"]["claim"]["value"]),
                                evidence=[_descriptor(evidence[key]) for key in sorted(evidence)])
                return result
            plans = {_canonical(item["event"]["claim"]["refresh"]) for item in procedures}
            if len(plans) == 1:
                return dict(result, decision="refresh", refresh=json.loads(next(iter(plans))))
            return result