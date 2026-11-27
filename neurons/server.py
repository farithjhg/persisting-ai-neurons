"""The HTTP episode API: a thin wrapper over ``EpisodeBrain`` for clients in other processes and languages.

One brain per process, named at start. Every route lives under ``/v1`` and requires ``Authorization: Bearer
<token>``; the token comes from the ``NEURONS_BRAIN_TOKEN`` environment variable only, and
without one every route answers 403. The admin routes under ``/v1/brains/<name>/admin`` (facts and their synapses,
constraints, signals) take their own token, from ``NEURONS_ADMIN_TOKEN``, and only it; the brain token opens no admin
route and the admin token no other. Errors are ``{"error": "...", "code": "..."}``. Each request writes one JSON line
to the ``neurons.server`` logger (brain, episode, op, caller, status, ms, replayed), never a body, data or token.

The wrapper adds no behaviour the library lacks: it authenticates, validates, maps errors to status codes and logs.

Consult (``neurons.consult``), brain token: ``POST /v1/brains/<name>/consult/sessions`` opens a session,
``GET .../consult/sessions/<s>`` reads it, ``POST .../consult/sessions/<s>/close`` closes it and learns from its
feedback; ``POST .../consult/(recall|learn|outcome|rank|feedback|observe|forget)`` and ``GET
.../consult/(answers|metrics)``; a conflicting ``outcome`` is 409 ``conflict``.
A refused ``learn`` is 422 with ``code`` ``empty``, ``too_long``, ``personal_data`` or ``refused_by_policy``; a closed
session is 409. The rule engine: ``PUT /v1/brains/<name>/admin/consult/catalogues/<catalogue>`` (admin token) declares
items, links, exclusion rules and names, ``GET`` and ``DELETE`` on it read and remove it; ``POST
.../consult/(declare|check|alternatives)`` and ``GET .../consult/catalogues/<catalogue>`` use them. The learn policy:
``PUT``, ``GET`` and ``DELETE /v1/brains/<name>/admin/consult/policy`` (admin token).

Trust (``neurons.trust``): ``POST /v1/brains/<name>/trust/(capture|evidence|answer|claim)`` and
``GET /v1/brains/<name>/trust/stats`` take the brain token; ``POST /v1/brains/<name>/admin/trust/(keys|documents|evidence)``
takes the admin token and is the only way to submit E5. Event ids in the body make retries safe (no Idempotency-Key).
Refused personal data is 422 ``personal_data``. Independent evidence has its own credentials:
``POST /v1/brains/<name>/trust/connector/evidence`` takes the connector token (``NEURONS_CONNECTOR_TOKEN``, E2 only) and
``POST /v1/brains/<name>/trust/verifier/evidence`` the verifier token (``NEURONS_VERIFIER_TOKEN``, E1 and E3); the brain
token submits E0 and E4 only, with a weight of at most 0.25 unless the request is a signed report (HMAC-SHA256 with
``NEURONS_REPORT_KEY`` over method, path, timestamp, request id and body; 300 s window; request ids are single use).

Compaction: ``POST /v1/brains/<name>/admin/compact`` (admin token, empty body) snapshots the brain and empties its event
log, so a deleted fact or a forgotten answer no longer exists on disk; it answers ``{"seq", "events_removed",
"snapshot_bytes"}``. Nothing compacts on its own.

Callers: ``NEURONS_CALLERS_FILE`` names a JSON file of named callers, ``{"callers": {"<name>": {"role": "brain" |
"connector" | "verifier", "sha256": "<hex SHA-256 of the caller's token>"}}}``. Each caller has its own token, the
file holds only its hash (``python -m neurons.maintain token-hash`` computes it), each request's log line names the
caller (``"caller"``), and deleting an entry revokes that caller alone: the file is read again when it changes. The
shared tokens above keep working and log as ``brain``, ``admin``, ``connector`` or ``verifier``. The admin role stays a
single token.

Run:  NEURONS_BRAIN_TOKEN=... NEURONS_ADMIN_TOKEN=... python -m neurons.server --brain ./brain [--name cafe]
      [--host 127.0.0.1] [--port 8000]

Plain HTTP, bound to 127.0.0.1 by default: anything beyond one machine puts a TLS terminator in front.
"""

import argparse
import contextlib
import copy
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import signal
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__
from .consult import ConsultBrain, ConsultError
from .episodes import (CONSTRAINT, COUNTER, EPISODE, OUTCOMES, OWNER, SIGNAL, SIGNAL_ON, AlreadySettled,
                       EpisodeBrain, EpisodeClosed, Vetoed, constraints, declare_constraint, declare_signal, signals)
from .graph import EPISODIC, FACT, ProtectedError, ReferencedError, edge_key
from .knowledge import KnowledgeBrain, KnowledgeError, _dispatch
from .store import BrainLockedError, compact, open_brain
from .trust import TrustBrain, TrustError
from .trust import dispatch as trust_dispatch

TOKEN_ENV = "NEURONS_BRAIN_TOKEN"
ADMIN_ENV = "NEURONS_ADMIN_TOKEN"
CONNECTOR_ENV = "NEURONS_CONNECTOR_TOKEN"
VERIFIER_ENV = "NEURONS_VERIFIER_TOKEN"
REPORT_ENV = "NEURONS_REPORT_KEY"
CALLERS_ENV = "NEURONS_CALLERS_FILE"
CALLER_NAME = re.compile(r"[A-Za-z0-9._-]{1,64}")
CALLER_ROLES = ("brain", "connector", "verifier")
ADMIN_PATH = re.compile(r"/v1/brains/[^/]+/admin(?:/.*)?")  # the routes the admin token opens, routed or not
CREDENTIAL_PATHS = {"connector": re.compile(r"/v1/brains/[^/]+/trust/connector/evidence"),
                    "verifier": re.compile(r"/v1/brains/[^/]+/trust/verifier/evidence")}
CREDENTIAL_ENVS = {"brain": TOKEN_ENV, "admin": ADMIN_ENV, "connector": CONNECTOR_ENV, "verifier": VERIFIER_ENV}
SIGNATURE_HEADERS = ("X-Neurons-Timestamp", "X-Neurons-Request-Id", "X-Neurons-Signature")
SIGNATURE_WINDOW = 300      # seconds a signed report's timestamp may be away from the server's wall clock
MIN_REPORT_KEY = 32         # bytes
MAX_ID = 200                # characters in a neuron id or a relation declared over HTTP
LIST_LIMIT = 200            # facts per page by default
MAX_LIMIT = 1000
NODE_RESERVED = ("self", "id", "type", "layer")                    # a fact's props can't be named like the graph
EDGE_RESERVED = ("self", "src", "rel", "dst", "layer", "weight")   # call's own parameters, nor a synapse's
RULES = (CONSTRAINT, SIGNAL)  # neuron types the constraints and signals routes own; the facts routes never write them
MAX_BODY = 64 * 1024        # bytes; larger bodies are read and discarded (up to DRAIN_LIMIT) and refused with 413
DRAIN_LIMIT = 1024 * 1024   # beyond this the connection is closed without reading the rest
STATUSES = ("open", "closed")
MAX_CANDIDATES = 200
MAX_KEY = 128               # characters in an Idempotency-Key
KEYED = ("record", "commit", "settle", "close")  # the operations that take an Idempotency-Key
MAX_DEPTH = 32             # JSON nesting; the library walks values recursively (masking), so the wrapper bounds it
MAX_QTY = 2 ** 53 - 1       # the largest integer a JavaScript client holds exactly

log = logging.getLogger("neurons.server")
# Tracebacks of 500s go to their own logger, not a child of neurons.server, so that one stays one line per request.
errors = logging.getLogger("neurons.errors")


class ApiError(Exception):
    def __init__(self, status, code, message, headers=(), **extra):
        super().__init__(message)
        self.status = status
        self.code = code
        self.headers = headers
        self.extra = extra


def _not_found(what="not found"):
    return ApiError(404, "not_found", what)


def _bad(what):
    return ApiError(400, "bad_request", what)


def _reject_constant(name):
    raise ValueError(f"{name} is not a JSON number")


def _parse(raw):
    """The request body as a dict: empty means {}; anything but a JSON object is a 400."""
    if not raw:
        return {}
    try:
        body = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError) as exc:
        raise _bad(f"the body is not valid JSON: {exc}") from None
    except RecursionError:
        raise _bad("the body's JSON is nested too deeply") from None
    if not isinstance(body, dict):
        raise _bad("the body must be a JSON object")
    if _depth(body) > MAX_DEPTH:
        raise _bad(f"the body's JSON is nested more than {MAX_DEPTH} levels deep")
    return body


def _finite(value, what):
    """400 when ``value`` holds a number JSON can't store (``1e400`` parses to infinity), checked before the library."""
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, float) and not math.isfinite(v):
            raise _bad(f"{what} holds a number too large to store")
        if isinstance(v, (dict, list)):
            stack.extend(v.values() if isinstance(v, dict) else v)
    return value


def _depth(value):
    """How deeply ``value`` nests lists and objects, counted without recursion."""
    deepest, stack = 0, [(value, 1)]
    while stack:
        v, d = stack.pop()
        if isinstance(v, (dict, list)):
            deepest = max(deepest, d)
            stack.extend((x, d + 1) for x in (v.values() if isinstance(v, dict) else v))
    return deepest


def _fields(body, required=(), optional=()):
    unknown = sorted(set(body) - set(required) - set(optional))
    if unknown:
        raise _bad(f"unknown field(s): {', '.join(unknown)}")
    missing = sorted(set(required) - set(body))
    if missing:
        raise _bad(f"missing field(s): {', '.join(missing)}")
    return body


def _text(body, key, required=True):
    value = body.get(key)
    if value is None and not required and key not in body:
        return None
    if not isinstance(value, str) or not value:
        raise _bad(f"{key!r} must be a non-empty string")
    return value


def _id(value, what):
    """A neuron id or relation declared over HTTP: 1 to MAX_ID printable characters, no whitespace."""
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_ID or not value.isprintable() \
            or any(c.isspace() for c in value):
        raise _bad(f"{what} must be 1 to {MAX_ID} printable characters without whitespace")
    return value


def _props(body, reserved):
    """The ``props`` of a declaration: an object (null or absent means empty) whose keys aren't the resource's own."""
    props = body.get("props", {})
    if not isinstance(props, dict):
        raise _bad("'props' must be an object")
    taken = sorted(set(props) & set(reserved))
    if taken:
        raise _bad(f"a prop can't be named {', '.join(taken)}")
    if "" in props:
        raise _bad("a prop's name can't be empty")
    return _finite(props, "'props'")


class Callers:
    """Named callers from a JSON file of token hashes (see the module), read again whenever the file changes. A file
    that can't be read at start raises ``ValueError``; a bad edit later keeps the callers last read, and is logged."""

    def __init__(self, path):
        self.path = path
        self.stamp = None
        self.entries = ()
        self.guard = threading.Lock()
        self._load(strict=True)

    @staticmethod
    def parse(text):
        data = json.loads(text)
        callers = data.get("callers") if isinstance(data, dict) else None
        if not isinstance(callers, dict):
            raise ValueError('the callers file must be {"callers": {"<name>": {"role", "sha256"}}}')
        entries = []
        for name, entry in callers.items():
            if not CALLER_NAME.fullmatch(name):
                raise ValueError(f"caller name {name!r}: use 1 to 64 letters, digits, '.', '_' or '-'")
            if not isinstance(entry, dict) or entry.get("role") not in CALLER_ROLES \
                    or not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("sha256", ""))):
                raise ValueError(f"caller {name!r}: needs a role ({', '.join(CALLER_ROLES)}) and a sha256 of 64 "
                                 f"lowercase hex digits")
            entries.append((name, entry["role"], entry["sha256"].encode()))
        return tuple(entries)

    def _load(self, strict=False):
        try:
            st = os.stat(self.path)
            stamp = (st.st_ino, st.st_size, st.st_mtime_ns)
            if stamp == self.stamp:
                return
            with open(self.path, encoding="utf-8") as f:
                entries = self.parse(f.read())
        except (OSError, ValueError) as error:
            if strict:
                raise ValueError(f"{self.path}: {error}") from None
            errors.error("callers file %s not reloaded: %s", self.path, error)
            return
        self.entries, self.stamp = entries, stamp

    def roles(self):
        return {role for _, role, _ in self.entries}

    def find(self, role, token):
        """The name of the caller with ``role`` whose token is ``token`` (bytes), or None."""
        with self.guard:
            self._load()
            entries = self.entries
        digest = hashlib.sha256(token).hexdigest().encode()
        found = None
        for name, caller_role, expected in entries:  # every entry compared, so the time doesn't say which matched
            if secrets.compare_digest(digest, expected) and caller_role == role:
                found = name
        return found


class Request:
    """What an operation needs from one HTTP request; ``line`` is its log line, filled as the request is understood."""

    def __init__(self, raw, query, headers, line, method=None, path=None):
        self.raw = raw
        self.query = query
        self.headers = headers
        self.line = line
        self.method = method
        self.path = path

    def key(self, op):
        """The Idempotency-Key for ``op``, or None; only record, commit, settle and close take one."""
        key = self.headers.get("Idempotency-Key")
        if key is None:
            return None
        if op not in KEYED:
            raise _bad(f"Idempotency-Key is taken only by {', '.join(KEYED)}")
        if not key or len(key) > MAX_KEY or not (key.isascii() and key.isprintable()):
            raise _bad(f"Idempotency-Key must be 1 to {MAX_KEY} printable ASCII characters")
        return key

    def body(self, required=(), optional=()):
        """The JSON body; an optional field that is null counts as absent, a required one as missing."""
        body = _parse(self.raw)
        return _fields({k: v for k, v in body.items() if v is not None or k not in optional}, required, optional)


class BrainServer(ThreadingHTTPServer):
    """Handler threads are joined on ``server_close``, so a shutdown finishes the requests in flight."""

    daemon_threads = False
    block_on_close = True
    request_queue_size = 128  # socketserver's 5 made a dozen clients connecting at once wait for SYN retransmits


class Api:
    """The routes over one brain: ``op_<name>(request, *path_segments)`` returns (status, payload) or raises
    ``ApiError``. Each operation validates its input and calls the library under the brain's lock, so nothing the
    error table refuses ever reaches the library, and a neuron checked to exist still exists when the library runs."""

    def __init__(self, graph, name, lock_timeout, report_key=None, clock=time.time):
        self.report_key = report_key
        self.clock = clock
        self.seen = {}  # accepted signed request ids -> when they may be forgotten
        self.seen_lock = threading.Lock()
        self.graph = graph
        self.episodes = EpisodeBrain(graph)
        self.knowledge = KnowledgeBrain(graph)
        self.trust = TrustBrain(graph)
        self.consult = ConsultBrain(graph)
        self.name = name
        self.lock_timeout = lock_timeout
        E = r"/v1/brains/([^/]+)/episodes/([^/]+)"
        A = r"/v1/brains/([^/]+)/admin"
        S = A + r"/facts/([^/]+)/synapses/([^/]+)/([^/]+)"
        # (method, pattern, op); the first group is the brain's name, the rest are URL-decoded path segments.
        self.routes = [
            ("POST", A + r"/knowledge/(publish|revoke)", "admin.knowledge"),
            ("POST", r"/v1/brains/([^/]+)/knowledge/(observe|resolve|feedback)", "knowledge"),
            ("POST", r"/v1/brains/([^/]+)/consult/sessions", "consult.open"),
            ("GET", r"/v1/brains/([^/]+)/consult/sessions/([^/]+)", "consult.session"),
            ("POST", r"/v1/brains/([^/]+)/consult/sessions/([^/]+)/close", "consult.close"),
            ("POST", r"/v1/brains/([^/]+)/consult/(recall|learn|outcome|rank|feedback|observe|forget|declare|check|"
                                         r"alternatives)",
             "consult"),
            ("GET", r"/v1/brains/([^/]+)/consult/catalogues/([^/]+)", "consult.catalogue"),
            ("PUT", A + r"/consult/catalogues/([^/]+)", "admin.consult.catalogue"),
            ("GET", A + r"/consult/catalogues/([^/]+)", "admin.consult.catalogue.read"),
            ("DELETE", A + r"/consult/catalogues/([^/]+)", "admin.consult.catalogue.delete"),
            ("PUT", A + r"/consult/policy", "admin.consult.policy"),
            ("GET", A + r"/consult/policy", "admin.consult.policy.read"),
            ("DELETE", A + r"/consult/policy", "admin.consult.policy.delete"),
            ("GET", r"/v1/brains/([^/]+)/consult/(answers|metrics)", "consult.read"),
            ("POST", A + r"/trust/(keys|documents|evidence)", "admin.trust"),
            ("POST", r"/v1/brains/([^/]+)/trust/(capture|evidence|answer|claim)", "trust"),
            ("POST", r"/v1/brains/([^/]+)/trust/(connector|verifier)/evidence", "trust.credential"),
            ("GET", r"/v1/brains/([^/]+)/trust/stats", "trust.stats"),
            ("POST", A + r"/compact", "admin.compact"),
            ("GET", A + r"/facts", "admin.facts.list"),
            ("GET", A + r"/facts/([^/]+)", "admin.facts.read"),
            ("PUT", A + r"/facts/([^/]+)", "admin.facts.declare"),
            ("DELETE", A + r"/facts/([^/]+)", "admin.facts.delete"),
            ("PUT", S, "admin.synapses.declare"),
            ("DELETE", S, "admin.synapses.delete"),
            ("GET", A + r"/constraints", "admin.constraints.list"),
            ("GET", A + r"/constraints/([^/]+)", "admin.constraints.read"),
            ("PUT", A + r"/constraints/([^/]+)", "admin.constraints.declare"),
            ("DELETE", A + r"/constraints/([^/]+)", "admin.constraints.delete"),
            ("GET", A + r"/signals", "admin.signals.list"),
            ("PUT", A + r"/signals/([^/]+)", "admin.signals.declare"),
            ("DELETE", A + r"/signals/([^/]+)", "admin.signals.delete"),
            ("GET", r"/v1/health", "health"),
            ("GET", r"/v1/brains/([^/]+)", "brain"),
            ("POST", r"/v1/brains/([^/]+)/query", "query"),
            ("POST", r"/v1/brains/([^/]+)/episodes", "open"),
            ("GET", r"/v1/brains/([^/]+)/episodes", "list"),
            ("GET", E, "read"),
            ("POST", E + r"/advance", "advance"),
            ("POST", E + r"/record", "record"),
            ("POST", E + r"/suggest", "suggest"),
            ("POST", E + r"/commit", "commit"),
            ("POST", E + r"/commitments/([^/]+)/withdraw", "withdraw"),
            ("POST", E + r"/suggestions/([^/]+)", "settle"),
            ("POST", E + r"/close", "close"),
        ]

    def route(self, method, path):
        for m, pattern, op in self.routes:
            match = re.fullmatch(pattern, path)
            if match and m == method:
                args = [urllib.parse.unquote(a) for a in match.groups()]
                if op != "health" and args[0] != self.name:
                    raise _not_found(f"no brain {args[0]!r}")
                return op, args[1:]
        raise _not_found(f"no route {method} {path}")

    # ------------------------------------------------------------------ helpers

    @contextlib.contextmanager
    def _locked(self):
        """The brain's lock within ``lock_timeout`` seconds, or 503 with Retry-After: never queue behind it."""
        if not self.graph.lock.acquire(timeout=self.lock_timeout):
            raise ApiError(503, "busy", "the brain is busy; retry shortly", headers=(("Retry-After", "1"),))
        try:
            yield
        finally:
            self.graph.lock.release()

    def _known_key(self, ep, key, op):
        """True when ``key`` already answered ``op`` on ``ep`` (the library will replay it, so the request's neurons
        need no checking: one deleted since must not turn a retry into a 422); 409 when it answered another operation.
        Reads the keys the library keeps with the episode (inside this package, so the wrapper and the library change
        together); the library itself would only raise a ValueError, which the error table can't tell from bad input."""
        node = self.graph.node(ep) if key is not None else None
        if node is None or node.type != EPISODE or node.layer != EPISODIC:
            return False  # no key, or no such episode: the library answers (404)
        keys = node.props.get("keys")
        found = keys.get(key) if isinstance(keys, dict) else None
        if not isinstance(found, dict):
            return False
        if found.get("op") != op:
            raise ApiError(409, "idempotency_conflict", f"Idempotency-Key {key!r} was used by {found.get('op')}")
        return True

    @staticmethod
    def _library(fn, *args, **kwargs):
        """Call the library, mapping its errors to the error table."""
        try:
            return fn(*args, **kwargs)
        except KnowledgeError as exc:
            status = {"bad_request": 400, "forbidden": 403, "not_found": 404, "conflict": 409, "too_large": 413,
                      "personal_data": 422}[exc.code]
            raise ApiError(status, exc.code, str(exc)) from None
        except Vetoed as exc:
            raise ApiError(409, "vetoed", f"{exc.item} is vetoed", item=exc.item, reason=exc.reason,
                           on_fail=exc.on_fail) from None
        except EpisodeClosed as exc:
            raise ApiError(409, "episode_closed", str(exc)) from None
        except AlreadySettled as exc:
            raise ApiError(409, "already_settled", str(exc)) from None
        except KeyError as exc:
            message = str(exc.args[0]) if exc.args else ""
            if not message.startswith("no "):  # the library's own "no episode/commitment/suggestion ..."; else a bug
                raise
            raise _not_found(message) from None
        except ValueError as exc:  # what the wrapper's own checks left to the library
            raise _bad(str(exc)) from None

    def _neuron(self, value, what):
        if not isinstance(value, str) or not value:
            raise _bad(f"{what} must be a non-empty neuron id")
        if self.graph.node(value) is None:
            raise ApiError(422, "unknown_neuron", f"{what} {value!r} is not a neuron of this brain")
        return value

    def _candidates(self, candidates):
        if not isinstance(candidates, list):
            raise _bad("'candidates' must be a list of {item, prior}")
        out = []
        for cand in candidates:
            if not isinstance(cand, dict):
                raise _bad("each candidate must be an object {item, prior}")
            _fields({k: v for k, v in cand.items() if v is not None or k != "prior"}, required=("item",),
                    optional=("prior",))
            if not isinstance(cand["item"], str) or not cand["item"]:
                raise _bad("a candidate's 'item' must be a non-empty neuron id")
        for cand in candidates:
            item = self._neuron(cand["item"], "candidate")
            prior = cand.get("prior")
            if prior is None:
                prior = 0.0
            try:
                finite = not isinstance(prior, bool) and isinstance(prior, (int, float)) and math.isfinite(float(prior))
            except OverflowError:  # an integer too large for a float
                finite = False
            if not finite:
                raise ApiError(422, "bad_prior", f"the prior of {item!r} must be a finite number")
            out.append({"item": item, "prior": prior})
        return out

    # ------------------------------------------------------------------- routes

    def op_knowledge(self, request, operation):
        request.key("knowledge")
        if request.query:
            raise _bad(str(KnowledgeError()))
        try:
            body = json.loads(request.raw.decode("utf-8"), parse_constant=_reject_constant) if request.raw else {}
        except RecursionError:
            raise ApiError(413, "too_large", str(KnowledgeError("too_large"))) from None
        except (UnicodeDecodeError, ValueError):
            raise _bad(str(KnowledgeError())) from None
        with self._locked():
            return 200, self._library(_dispatch, self.knowledge, operation, body)

    def op_admin_knowledge(self, request, operation):
        return self.op_knowledge(request, operation)

    # ------------------------------------------------------------------ consult

    CONSULT_FIELDS = {
        "recall": (("text", "language"), ("context", "session")),
        "learn": (("learn_key", "answer"), ("ttl_seconds",)),
        "rank": (("candidates",), ("context", "session")),
        "feedback": (("session", "candidate", "outcome"), ("context",)),
        "observe": (("session", "kind"), ("data",)),
        "forget": (("learn_key",), ()),
        "outcome": (("learn_key", "event_id", "verdict", "source"), ()),
        "declare": (("session", "properties"), ()),
        "check": (("catalogue", "items"), ("session", "properties")),
        "alternatives": (("catalogue", "group"), ("session", "properties", "exclude", "limit")),
    }
    CONSULT_STATUS = {"bad_request": 400, "not_found": 404, "session_closed": 409, "empty": 422, "too_long": 422,
                      "personal_data": 422, "refused_by_policy": 422, "conflict": 409}

    def _consult(self, fn, *args, **kwargs):
        """Call the consult library under the brain's lock, mapping its refusals to the error table."""
        with self._locked():
            try:
                return fn(*args, **kwargs)
            except ConsultError as exc:
                raise ApiError(self.CONSULT_STATUS[exc.code], exc.code, str(exc)) from None

    def op_consult_open(self, request):
        self._query(request, ())
        request.key("consult")
        body = request.body(optional=("labels",))
        result = self._consult(self.consult.open_session, body.get("labels"))
        request.line["episode"] = result["session"]
        return 201, result

    def op_consult_session(self, request, session):
        self._query(request, ())
        request.line["episode"] = session
        return 200, self._consult(self.consult.session, session)

    def op_consult_close(self, request, session):
        self._query(request, ())
        request.key("consult")
        request.line["episode"] = session
        body = request.body(optional=("outcome",))
        return 200, self._consult(self.consult.close_session, session, body.get("outcome"))

    def op_consult(self, request, operation):
        """recall, learn, rank, feedback, observe and forget: the host's side of consult -> answer -> learn."""
        self._query(request, ())
        request.key("consult")
        required, optional = self.CONSULT_FIELDS[operation]
        body = _finite(request.body(required=required, optional=optional), "the body")
        if isinstance(body.get("session"), str):
            request.line["episode"] = body["session"]
        if operation == "learn":
            return 201, self._consult(self.consult.learn, body["learn_key"], body["answer"], body.get("ttl_seconds"))
        if operation == "outcome":
            return 200, self._consult(self.consult.outcome, body["learn_key"], body["event_id"], body["verdict"],
                                      body["source"])
        if operation == "forget":
            forgotten = self._consult(self.consult.forget, body["learn_key"])
            return 200, {"forgotten": forgotten, "key": body["learn_key"]}
        if operation == "declare":
            return 200, self._consult(self.consult.declare, body["session"], body["properties"])
        if operation == "check":
            return 200, self._consult(self.consult.check, body["catalogue"], body["items"], body.get("session"),
                                      body.get("properties"))
        if operation == "alternatives":
            return 200, self._consult(self.consult.alternatives, body["catalogue"], body["group"], body.get("session"),
                                      body.get("properties"), body.get("exclude") or (), body.get("limit", 10))
        if operation == "observe":
            return 200, self._consult(self.consult.observe, body["session"], body["kind"], body.get("data"))
        if operation == "feedback":
            return 200, self._consult(self.consult.feedback, body["session"], body["candidate"], body["outcome"],
                                      body.get("context"))
        if operation == "rank":
            return 200, self._consult(self.consult.rank, body["candidates"], body.get("context"), body.get("session"))
        return 200, self._consult(self.consult.recall, body["text"], body["language"], body.get("context"),
                                  body.get("session"))

    def op_consult_catalogue(self, request, name):
        self._query(request, ())
        return 200, self._consult(self.consult.catalogue, name)

    def op_admin_consult_catalogue_delete(self, request, name):
        self._query(request, ())
        request.key("admin.consult.catalogue.delete")
        return 200, {"deleted": name, "existed": self._consult(self.consult.delete_catalogue, name)}

    def op_admin_consult_catalogue_read(self, request, name):
        """The whole catalogue, as it was declared (the admin token): for a pack's plan and export."""
        self._query(request, ())
        return 200, self._consult(self.consult.catalogue_content, name)

    def op_admin_consult_catalogue(self, request, name):
        """Declare or replace a catalogue of items, links and exclusion rules (curated data: the admin token)."""
        self._query(request, ())
        request.key("consult")
        body = _finite(request.body(required=("items",), optional=("links", "rules", "version", "names")), "the body")
        return 200, self._consult(self.consult.put_catalogue, name, body["items"], body.get("links") or (),
                                  body.get("rules") or (), body.get("version"), body.get("names"))

    def op_admin_consult_policy(self, request):
        """Declare or replace the consult learn policy (the admin token): what may be learned and served."""
        self._query(request, ())
        request.key("admin.consult.policy")
        body = _finite(request.body(required=("policy",), optional=("owner",)), "the body")
        return 200, self._consult(self.consult.put_policy, body["policy"], body.get("owner"))

    def op_admin_consult_policy_read(self, request):
        self._query(request, ())
        return 200, self._consult(self.consult.policy)

    def op_admin_consult_policy_delete(self, request):
        self._query(request, ())
        request.key("admin.consult.policy.delete")
        return 200, {"deleted": "learn_policy", "existed": self._consult(self.consult.delete_policy)}

    def op_consult_read(self, request, what):
        self._query(request, ())
        if what == "answers":
            return 200, {"answers": self._consult(self.consult.answers)}
        return 200, self._consult(self.consult.metrics)

    def op_trust(self, request, operation):
        """Trust operations with the brain token: role "caller", or "reporter" for a valid signed report."""
        return self._trust(request, operation, self._signed_role(request))

    def op_trust_credential(self, request, credential):
        """Evidence with the connector token (E2) or the verifier token (E1, E3)."""
        return self._trust(request, "evidence", credential)

    def _signed_role(self, request):
        """"caller" for an unsigned request, "reporter" for a valid signed report; content-free errors otherwise."""
        stamp, request_id, signature = (request.headers.get(name) for name in SIGNATURE_HEADERS)
        if stamp is None and request_id is None and signature is None:
            return "caller"
        if stamp is None or request_id is None or signature is None:
            raise _bad("a signed report needs X-Neurons-Timestamp, X-Neurons-Request-Id and X-Neurons-Signature")
        if not re.fullmatch(r"[0-9]{1,12}", stamp):
            raise _bad("X-Neurons-Timestamp must be whole Unix seconds")
        if not 1 <= len(request_id) <= 128 or not (request_id.isascii() and request_id.isprintable()):
            raise _bad("X-Neurons-Request-Id must be 1 to 128 printable ASCII characters")
        if self.report_key is None:
            raise ApiError(403, "forbidden", f"signed reports are disabled: set {REPORT_ENV} for the server")
        signed = f"{request.method}\n{request.path}\n{stamp}\n{request_id}\n".encode() + request.raw
        expected = ("v1=" + hmac.new(self.report_key, signed, hashlib.sha256).hexdigest()).encode()
        if not hmac.compare_digest(expected, signature.encode("latin-1", "replace")):
            raise ApiError(401, "bad_signature", "the report's signature does not verify")
        now = self.clock()
        if abs(now - int(stamp)) > SIGNATURE_WINDOW:
            raise ApiError(401, "stale_signature", f"the report's timestamp is more than {SIGNATURE_WINDOW} s away")
        with self.seen_lock:
            for old in [rid for rid, until in self.seen.items() if until < now]:
                del self.seen[old]
            if request_id in self.seen:
                raise ApiError(409, "replayed_request", "this signed request id was already accepted")
            self.seen[request_id] = max(now, int(stamp)) + SIGNATURE_WINDOW
        return "reporter"

    def _trust(self, request, operation, role):
        """Trust operations (``neurons.trust``): the body is the operation's arguments; event ids make retries safe, so
        no Idempotency-Key. Errors are the library's content-free messages, identical over MCP."""
        request.key("trust")
        if request.query:
            raise _bad(str(TrustError()))
        try:
            body = json.loads(request.raw.decode("utf-8"), parse_constant=_reject_constant) if request.raw else {}
        except RecursionError:
            raise ApiError(413, "too_large", str(TrustError("too_large"))) from None
        except (UnicodeDecodeError, ValueError):
            raise _bad(str(TrustError())) from None
        with self._locked():
            return 200, self._library(trust_dispatch, self.trust, operation, body, role=role)

    def op_admin_trust(self, request, operation):
        """Catalogue keys, grounded documents, and evidence with the admin token (the only way to submit E5)."""
        return self._trust(request, operation, "admin")

    def op_trust_stats(self, request):
        if request.query or request.raw:
            raise _bad(str(TrustError()))
        with self._locked():
            return 200, self.trust.stats()

    def _query(self, request, allowed):
        """The query parameters, each given once with a value; one outside ``allowed`` is a 400."""
        out = {}
        for key, values in urllib.parse.parse_qs(request.query, keep_blank_values=True).items():
            if key not in allowed:
                raise _bad(f"unknown parameter {key!r}" + (f": use {', '.join(allowed)}" if allowed else ""))
            if len(values) != 1 or not values[0]:
                raise _bad(f"parameter {key!r} must be given once, with a value")
            out[key] = values[0]
        return out

    # ------------------------------------------------------------- admin: facts

    @staticmethod
    def _fact(n):
        return {"id": n.id, "type": n.type, "layer": n.layer, "props": copy.deepcopy(n.props)}

    @staticmethod
    def _synapse(e):
        return {"src": e.src, "rel": e.rel, "dst": e.dst, "layer": e.layer, "weight": e.weight,
                "props": copy.deepcopy(e.props)}

    def _fact_node(self, nid, rules=True):
        """The FACT neuron ``nid``, or None: a neuron of another layer is not a fact, and with ``rules=False``
        neither is a constraint or a signal (a synapse never touches a rule neuron, so the rule routes can delete it)."""
        n = self.graph.node(nid)
        return n if n is not None and n.layer == FACT and (rules or n.type not in RULES) else None

    def op_admin_facts_list(self, request):
        q = self._query(request, ("type", "limit"))
        limit = q.get("limit", str(LIST_LIMIT))
        if not (limit.isascii() and limit.isdigit()) or not 1 <= int(limit) <= MAX_LIMIT:
            raise _bad(f"'limit' must be an integer from 1 to {MAX_LIMIT}")
        request.key("admin.facts.list")
        with self._locked():
            found = sorted(self.graph.find(type=q.get("type"), layer=FACT), key=lambda n: n.id)
            return 200, {"facts": [self._fact(n) for n in found[:int(limit)]], "total": len(found)}

    def op_admin_facts_read(self, request, nid):
        self._query(request, ())
        request.key("admin.facts.read")
        with self._locked():
            n = self._fact_node(nid)
            if n is None:
                raise _not_found(f"no fact {nid!r}")
            out = [{"rel": e.rel, "dst": e.dst, "weight": e.weight, "props": copy.deepcopy(e.props)}
                   for e in self.graph.out(nid, layer=FACT)]
            inn = [{"src": e.src, "rel": e.rel, "weight": e.weight, "props": copy.deepcopy(e.props)}
                   for e in self.graph.inn(nid, layer=FACT)]
            return 200, {**self._fact(n), "out": out, "in": inn}

    def op_admin_facts_declare(self, request, nid):
        """Declare a FACT neuron, or replace its props: 201 when created, 200 when it existed."""
        _id(nid, "the fact's id")
        body = request.body(required=("type",), optional=("props",))
        kind = _id(body.get("type"), "'type'")
        if kind in RULES:
            raise ApiError(409, "conflict", f"a {kind} is declared through the {kind}s routes, not as a fact")
        if kind.startswith("consult_") or nid.startswith("consult:"):
            raise ApiError(409, "conflict", "consult's neurons are declared through the consult routes, not as facts")
        if nid == COUNTER:
            raise ApiError(409, "conflict", f"{nid!r} is the episode counter's id: the library's, not a fact's")
        props = _props(body, NODE_RESERVED)
        request.key("admin.facts.declare")
        with self._locked():
            existing = self.graph.node(nid)
            if existing is not None and (existing.layer != FACT or existing.type != kind):
                raise ApiError(409, "conflict", f"{nid!r} exists as a {existing.layer} {existing.type!r} neuron")
            stale = sorted(set(existing.props) - set(props)) if existing is not None else []
            self.graph.add_node(nid, kind, FACT, **props)  # merges props: the stale ones go next
            if stale:
                self.graph.unset_props(nid, *stale)
            return (200 if existing is not None else 201), self._fact(self.graph.node(nid))

    def op_admin_facts_delete(self, request, nid):
        q = self._query(request, ("cascade",))
        cascade = q.get("cascade", "false")
        if cascade not in ("true", "false"):
            raise _bad("'cascade' must be true or false")
        request.key("admin.facts.delete")
        if nid.startswith("consult:"):
            raise ApiError(409, "conflict", "consult's neurons are removed through the consult routes, not as facts")
        with self._locked():
            n = self.graph.node(nid)
            if n is None:
                return 200, {"deleted": nid, "existed": False}
            if n.layer != FACT:
                raise ApiError(409, "conflict", f"{nid!r} is a {n.layer} neuron, not a fact")
            if n.type in RULES:
                raise ApiError(409, "conflict", f"{nid!r} is a {n.type}: delete it through the {n.type}s routes")
            try:
                self.graph.delete_node(nid, cascade=cascade == "true")
            except ReferencedError as exc:
                raise ApiError(409, "referenced", str(exc)) from None
            except ProtectedError as exc:
                raise ApiError(409, "protected", str(exc)) from None
            return 200, {"deleted": nid, "existed": True}

    def op_admin_synapses_declare(self, request, src, rel, dst):
        """Declare a FACT synapse, or replace its weight and props. The graph has no unset for a synapse's props, so
        a replacement that drops a prop deletes and re-adds the synapse, which resets its ``count`` and
        ``updated_at``; the library reads neither on a FACT synapse."""
        for value, what in ((src, "src"), (rel, "rel"), (dst, "dst")):
            _id(value, what)
        if src.startswith("consult:") or dst.startswith("consult:"):
            raise ApiError(409, "conflict", "consult's links are declared through the consult routes, not as synapses")
        body = request.body(optional=("weight", "props"))
        weight = body.get("weight", 1.0)
        try:
            finite = not isinstance(weight, bool) and isinstance(weight, (int, float)) and math.isfinite(float(weight))
        except OverflowError:
            finite = False
        if not finite:
            raise _bad("'weight' must be a finite number")
        props = _props(body, EDGE_RESERVED)
        request.key("admin.synapses.declare")
        with self._locked():
            for end, what in ((src, "src"), (dst, "dst")):
                if self._fact_node(end, rules=False) is None:
                    raise ApiError(422, "unknown_neuron", f"{what} {end!r} is not a fact of this brain")
            existing = self.graph.edge(src, rel, dst, FACT)
            if existing is None:
                self.graph.add_edge(src, rel, dst, FACT, weight=float(weight), **props)
            elif set(existing.props) - set(props):  # a prop to drop: the graph can only merge a synapse's props
                self.graph.delete_edge(src, rel, dst, FACT)
                self.graph.add_edge(src, rel, dst, FACT, weight=float(weight), **props)
            else:
                self.graph.update_edge(src, rel, dst, FACT, weight=float(weight), **props)
            status = 200 if existing is not None else 201
            return status, self._synapse(self.graph.edge(src, rel, dst, FACT))

    def op_admin_synapses_delete(self, request, src, rel, dst):
        self._query(request, ())
        request.key("admin.synapses.delete")
        if src.startswith("consult:") or dst.startswith("consult:"):
            raise ApiError(409, "conflict", "consult's links are removed through the consult routes, not as synapses")
        with self._locked():
            existed = self.graph.edge(src, rel, dst, FACT) is not None
            if existed:
                self.graph.delete_edge(src, rel, dst, FACT)
            return 200, {"deleted": edge_key(src, rel, dst, FACT), "existed": existed}

    # ------------------------------------------------- admin: constraints and signals

    @staticmethod
    def _rule_id(value, kind):
        """The full neuron id of the rule named ``value``, as the library names it: the prefix is added when missing."""
        full = value if isinstance(value, str) and value.startswith(f"{kind}:") else f"{kind}:{value}"
        _id(full, f"the {kind}'s id")
        return full

    def _rule_node(self, nid, kind):
        """The neuron ``nid`` when it is a FACT neuron of type ``kind``, None when there is none; 409 when another kind
        of neuron holds the id."""
        n = self.graph.node(nid)
        if n is not None and (n.type, n.layer) != (kind, FACT):
            raise ApiError(409, "conflict", f"{nid!r} exists as a {n.layer} {n.type!r} neuron")
        return n

    @staticmethod
    def _listed(rules):
        """Constraints as the API shows them: ``enforced`` on every entry. The library lists a rule declared as 0.2.0
        declared it without the key; such a rule is enforced."""
        return [dict(c, enforced=c.get("enforced", True)) for c in rules]

    def _constraint(self, nid):
        return next((c for c in self._listed(constraints(self.graph)) if c["id"] == nid), None)

    @staticmethod
    def _actor(owner, what="'owner'"):
        """Who acts: ``usecase:<name>`` or ``tenant:<id>``."""
        if not isinstance(owner, str) or not OWNER.fullmatch(owner):
            raise _bad(f"{what} must be usecase:<name> or tenant:<id>")
        return owner

    @staticmethod
    def _owned(n, actor, verb):
        """403 when a tenant would change or delete a rule the use case owns. A rule without an owner (declared with
        the library) is the use case's: not a tenant's to change."""
        owner = n.props.get("owner")
        if actor.startswith("tenant:") and not (isinstance(owner, str) and owner.startswith("tenant:")):
            raise ApiError(403, "not_owner", f"{n.id} is owned by {owner or 'the use case'}: a tenant can't {verb} it")

    def op_admin_constraints_list(self, request):
        self._query(request, ())
        request.key("admin.constraints.list")
        with self._locked():
            return 200, {"constraints": self._listed(constraints(self.graph))}

    def op_admin_constraints_read(self, request, cid):
        self._query(request, ())
        request.key("admin.constraints.read")
        nid = self._rule_id(cid, CONSTRAINT)
        with self._locked():
            found = self._constraint(nid)
            if found is None:
                raise _not_found(f"no constraint {nid!r}")
            return 200, found

    def op_admin_constraints_declare(self, request, cid):
        """Declare a constraint in the constraint/v1 form, or replace it: the body's ``shape`` and ``owner`` are
        required, ``paths`` and ``record`` are the path kinds' operands, every other field is the library's to
        validate (``engine``, ``on_fail``) or store as given."""
        nid = self._rule_id(cid, CONSTRAINT)
        body = _parse(request.raw)
        for key in ("shape", "owner"):
            if body.get(key) is None:
                raise _bad(f"missing field(s): {key}")
        taken = sorted(set(body) & {"id", "graph", "self", ""})  # the declare call's own names, and the empty name
        if taken:
            raise _bad("a constraint's field can't be named " + ", ".join(repr(k) for k in taken))
        actor = self._actor(body["owner"])
        _finite(body, "the constraint")
        fields = {k: v for k, v in body.items() if k not in ("shape", "paths", "record")}
        request.key("admin.constraints.declare")
        with self._locked():
            existing = self._rule_node(nid, CONSTRAINT)
            if existing is not None:
                self._owned(existing, actor, "change")
            self._library(declare_constraint, self.graph, nid, body.get("paths"), body.get("record"),
                          shape=body["shape"], **fields)
            return (200 if existing is not None else 201), self._constraint(nid)

    def op_admin_constraints_delete(self, request, cid):
        q = self._query(request, ("owner",))
        if "owner" not in q:
            raise _bad("'owner' is required: who deletes, usecase:<name> or tenant:<id>")
        actor = self._actor(q["owner"])
        request.key("admin.constraints.delete")
        nid = self._rule_id(cid, CONSTRAINT)
        with self._locked():
            n = self._rule_node(nid, CONSTRAINT)
            if n is None:
                return 200, {"deleted": nid, "existed": False}
            self._owned(n, actor, "delete")
            self._delete_rule(nid)
            return 200, {"deleted": nid, "existed": True}

    def _delete_rule(self, nid):
        try:
            self.graph.delete_node(nid)
        except ReferencedError as exc:
            raise ApiError(409, "referenced", str(exc)) from None
        except ProtectedError as exc:
            raise ApiError(409, "protected", str(exc)) from None

    def op_admin_signals_list(self, request):
        self._query(request, ())
        request.key("admin.signals.list")
        with self._locked():
            return 200, {"signals": signals(self.graph)}

    def op_admin_signals_declare(self, request, sid):
        nid = self._rule_id(sid, SIGNAL)
        body = request.body(required=("on", "relation", "delta"), optional=("src",))
        if body["on"] not in SIGNAL_ON:
            raise _bad(f"'on' must be one of {', '.join(SIGNAL_ON)}")
        _id(body["relation"], "'relation'")
        delta = body["delta"]
        try:
            finite = not isinstance(delta, bool) and isinstance(delta, (int, float)) and math.isfinite(float(delta))
        except OverflowError:
            finite = False
        if not finite or delta == 0:
            raise _bad("'delta' must be a finite non-zero number")
        src = body.get("src")
        if src is not None and (not isinstance(src, str) or not src):
            raise _bad("'src' must be a non-empty neuron id")
        if (body["on"] == "committed") != (src is not None):
            raise _bad("a committed signal needs a 'src'; an accepted or rejected one takes none")
        request.key("admin.signals.declare")
        with self._locked():
            existing = self._rule_node(nid, SIGNAL)
            if src is not None and (self.graph.node(src) is None or self.graph.node(src).type in RULES):
                raise ApiError(422, "unknown_neuron", f"'src' {src!r} is not a neuron of this brain, or is a rule")
            self._library(declare_signal, self.graph, nid, on=body["on"], relation=body["relation"], delta=delta, src=src)
            return (200 if existing is not None else 201), next(s for s in signals(self.graph) if s["id"] == nid)

    def op_admin_signals_delete(self, request, sid):
        self._query(request, ())
        request.key("admin.signals.delete")
        nid = self._rule_id(sid, SIGNAL)
        with self._locked():
            n = self._rule_node(nid, SIGNAL)
            if n is None:
                return 200, {"deleted": nid, "existed": False}
            self._delete_rule(nid)
            return 200, {"deleted": nid, "existed": True}

    def op_admin_compact(self, request):
        """Snapshot the brain and empty its event log, so deleted and forgotten data leaves the disk."""
        self._query(request, ())
        request.key("admin.compact")
        request.body()
        with self._locked():
            if getattr(self.graph, "directory", None) is None:
                raise ApiError(409, "conflict", "this brain was not opened from a directory: nothing to compact")
            return 200, compact(self.graph)

    # ------------------------------------------------------------------- routes

    def op_health(self, request):
        return 200, {"ok": True}

    def op_brain(self, request):
        with self._locked():
            stats = self.graph.stats()
            open_episodes = len(self.episodes.episodes(status="open"))
        return 200, {"brain": self.name, "version": __version__, "stats": stats, "open_episodes": open_episodes}

    def op_query(self, request):
        self._query(request, ())
        request.key("query")
        body = request.body(optional=("start", "traverse", "select", "limit"))
        _finite(body, "query")
        with self._locked():
            return 200, self._library(self.episodes.query, body)

    def op_open(self, request):
        body = request.body(required=("kind",), optional=("context", "subject"))
        kind = _text(body, "kind")
        if ":" in kind:
            raise _bad("'kind' must not contain ':'")
        context = body.get("context")
        if context is not None and not isinstance(context, dict):
            raise _bad("'context' must be an object")
        _finite(context, "'context'")
        subject = _text(body, "subject", required=False)
        request.key("open")
        with self._locked():
            ep = self._library(self.episodes.open_episode, kind, context=context, subject=subject)
            request.line["episode"] = ep
            return 201, self.episodes.episode(ep)

    def op_list(self, request):
        query = urllib.parse.parse_qs(request.query, keep_blank_values=True)
        filters = {"status": None, "kind": None, "props": {}}
        for key, values in query.items():
            if len(values) != 1 or not values[0]:
                raise _bad(f"filter {key!r} must be given once, with a value")
            if key in ("status", "kind"):
                filters[key] = values[0]
            elif key.startswith("props.") and len(key) > len("props."):
                filters["props"][key[len("props."):]] = values[0]
            else:
                raise _bad(f"unknown filter {key!r}: use status, kind or props.<key>")
        if filters["status"] is not None and filters["status"] not in STATUSES:
            raise _bad(f"'status' must be one of {', '.join(STATUSES)}")
        with self._locked():
            found = self.episodes.episodes(status=filters["status"], kind=filters["kind"], props=filters["props"])
        return 200, {"episodes": found}

    def op_read(self, request, ep):
        request.line["episode"] = ep
        with self._locked():
            return 200, self._library(self.episodes.episode, ep)

    def op_advance(self, request, ep):
        request.line["episode"] = ep
        body = request.body(optional=("to_task",))
        to_task = _text(body, "to_task", required=False)
        request.key("advance")
        with self._locked():
            if to_task is not None:
                self._neuron(to_task, "to_task")
            return 200, self._library(self.episodes.advance, ep, to_task=to_task)

    def op_record(self, request, ep):
        request.line["episode"] = ep
        body = request.body(required=("kind",), optional=("data", "mentions"))
        kind = _text(body, "kind")
        data = body.get("data")
        if data is not None and not isinstance(data, dict):
            raise _bad("'data' must be an object")
        _finite(data, "'data'")
        mentions = body.get("mentions", [])
        if not isinstance(mentions, list) or not all(isinstance(m, str) and m for m in mentions):
            raise _bad("'mentions' must be a list of neuron ids")
        key = request.key("record")
        with self._locked():
            if not self._known_key(ep, key, "record"):
                for m in mentions:
                    self._neuron(m, "mention")
            return 200, self._library(self.episodes.record, ep, kind, data=data, mentions=mentions,
                                      idempotency_key=key)

    def op_suggest(self, request, ep):
        request.line["episode"] = ep
        body = request.body(required=("need",), optional=("candidates", "query", "for"))
        need = _text(body, "need")
        if ("candidates" in body) == ("query" in body):
            raise _bad("give 'candidates' or 'query', not both")
        if "for" in body and (not isinstance(body["for"], str) or not body["for"]):
            raise _bad("'for' must be a non-empty neuron id")
        if "query" in body:
            if not isinstance(body["query"], dict):
                raise _bad("'query' must be an object")
            _finite(body["query"], "'query'")
        n = len(body.get("candidates")) if isinstance(body.get("candidates"), list) else 0
        if n > MAX_CANDIDATES:  # before the lock: a big list never makes others wait
            raise ApiError(413, "too_large", f"{n} candidates; at most {MAX_CANDIDATES} are accepted")
        request.key("suggest")
        with self._locked():
            for_item = self._neuron(body["for"], "'for'") if "for" in body else None
            if "query" in body:
                return 200, self._library(self.episodes.suggest, ep, need, for_item=for_item, query=body["query"])
            candidates = self._candidates(body["candidates"])
            return 200, self._library(self.episodes.suggest, ep, need, candidates, for_item=for_item)

    def op_commit(self, request, ep):
        request.line["episode"] = ep
        body = request.body(required=("item",), optional=("qty",))
        item = body["item"]
        if not isinstance(item, str) or not item:
            raise _bad("'item' must be a non-empty neuron id")
        qty = body.get("qty", 1)
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_QTY:
            raise _bad(f"'qty' must be an integer from 1 to {MAX_QTY}")
        key = request.key("commit")
        with self._locked():
            if not self._known_key(ep, key, "commit"):
                self._neuron(item, "item")
            return 200, self._library(self.episodes.commit, ep, item, qty=qty, idempotency_key=key)

    def op_withdraw(self, request, ep, commitment):
        request.line["episode"] = ep
        request.body()
        request.key("withdraw")
        with self._locked():
            self._library(self.episodes.withdraw, ep, commitment)
            return 200, self.episodes.episode(ep)

    def op_settle(self, request, ep, suggestion):
        request.line["episode"] = ep
        body = request.body(required=("outcome",))
        if body["outcome"] not in OUTCOMES:
            raise _bad(f"'outcome' must be one of {', '.join(OUTCOMES)}")
        key = request.key("settle")
        with self._locked():
            self._known_key(ep, key, "settle")
            return 200, self._library(self.episodes.settle, ep, suggestion, body["outcome"], idempotency_key=key)

    def op_close(self, request, ep):
        request.line["episode"] = ep
        outcome = _text(request.body(required=("outcome",)), "outcome")
        key = request.key("close")
        with self._locked():
            self._known_key(ep, key, "close")
            return 200, self._library(self.episodes.close_episode, ep, outcome, idempotency_key=key)


class _TimedOut(Exception):
    """The client stopped sending before its request was complete."""


def make_handler(api, token, request_timeout, admin_token=None, connector_token=None, verifier_token=None,
                 callers=None):
    expected = {name: f"Bearer {value}".encode() if value else None
                for name, value in (("brain", token), ("admin", admin_token), ("connector", connector_token),
                                    ("verifier", verifier_token))}

    class Handler(BaseHTTPRequestHandler):
        server_version = f"neurons/{__version__}"
        timeout = request_timeout  # seconds a connection may stay silent; an idle client can't hold up a shutdown

        def log_message(self, *args):
            pass  # one structured line per request instead (below)

        def _send(self, status, payload, headers=()):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def send_error(self, code, message=None, explain=None):
            """What http.server refuses before a route is chosen (a malformed request line, an unknown method, headers
            too long) gets the API's JSON error shape and its one log line too."""
            status, code_name = {501: (404, "not_found"), 414: (413, "too_large"), 431: (413, "too_large")}.get(
                code, (400, "bad_request"))
            self.close_connection = True
            if self.request_version == "HTTP/0.9":  # an unreadable request line: answer with a status line anyway
                self.request_version = "HTTP/1.0"
            line = {"brain": None, "episode": None, "op": None, "caller": None, "replayed": False, "status": status,
                    "ms": 0.0}
            log.info(json.dumps(line, sort_keys=True))
            try:
                self._send(status, {"error": message or "the request could not be read", "code": code_name})
            except OSError:
                pass

        def _authorize(self, credential):
            """The admin token on an admin path, the connector or verifier token on its evidence route, the brain token
            anywhere else; never another one. A named caller's token opens its role's routes. A route with no token
            and no caller configured answers 403 to everyone. Returns who the caller is, for the log."""
            wanted = expected[credential]
            named = callers is not None and credential in CALLER_ROLES and credential in callers.roles()
            if wanted is None and not named:
                api_name = {"brain": "episode", "admin": "admin"}.get(credential, credential)
                raise ApiError(403, "forbidden", f"the {api_name} API is disabled: set {CREDENTIAL_ENVS[credential]} "
                                                 f"for the server")
            given = (self.headers.get("Authorization") or "").encode("latin-1")  # http.server decodes as latin-1
            if wanted is not None and secrets.compare_digest(given, wanted):
                return credential
            if callers is not None and credential in CALLER_ROLES and given.startswith(b"Bearer "):
                name = callers.find(credential, given[len(b"Bearer "):])
                if name is not None:
                    return f"caller:{name}"
            raise ApiError(401, "unauthorized", f"missing or wrong {credential} token")


        def _read_body(self, drain_limit):
            """The body's bytes, read before any answer (so the client never sees a reset); 400 or 413 otherwise. A
            body over MAX_BODY is read and discarded up to ``drain_limit`` bytes, then the connection is closed."""
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                self.close_connection = True
                raise _bad("send the body with a Content-Length, not chunked")
            text = self.headers.get("Content-Length")
            if text is None:
                return b""
            if not (text.isascii() and text.isdigit()):
                self.close_connection = True
                raise _bad(f"Content-Length must be a non-negative integer, got {text!r}")
            length = int(text)
            try:
                if length <= MAX_BODY:
                    return self.rfile.read(length)
                left = min(length, drain_limit)
                while left > 0:
                    chunk = self.rfile.read(min(left, 65536))
                    if not chunk:
                        break
                    left -= len(chunk)
            except TimeoutError:
                self.close_connection = True
                raise _TimedOut() from None
            self.close_connection = True
            raise ApiError(413, "too_large", f"the body is {length} bytes; at most {MAX_BODY} are accepted")

        def _respond(self, method, line):
            """(status, payload, headers) for this request; never raises. Fills ``line`` with what the log needs."""
            url = urllib.parse.urlsplit(self.path)
            try:
                try:
                    op, args = api.route(method, url.path)
                    unrouted = None
                    line.update(op=op, brain=None if op == "health" else api.name)
                except ApiError as exc:
                    unrouted = exc
                try:
                    if unrouted is None and op == "health":
                        denied = None
                    else:
                        credential = "admin" if ADMIN_PATH.fullmatch(url.path) else next(
                            (name for name, path in CREDENTIAL_PATHS.items() if path.fullmatch(url.path)), "brain")
                        line["caller"] = self._authorize(credential)
                        denied = None
                except ApiError as exc:
                    denied = exc
                try:
                    # Without the token, a body is read only up to the cap: no stranger makes the server read 1 MB.
                    raw, unread = self._read_body(MAX_BODY if denied else DRAIN_LIMIT), None
                except ApiError as exc:
                    raw, unread = b"", exc
                # The token's verdict comes before the 404, so a caller without it learns nothing about routes.
                for refused in (denied, unrouted, unread):
                    if refused is not None:
                        raise refused
                handler = getattr(api, "op_" + op.replace(".", "_"))
                status, payload = handler(Request(raw, url.query, self.headers, line, method, url.path), *args)
                return status, payload, ()
            except ApiError as exc:
                return exc.status, {"error": str(exc), "code": exc.code, **exc.extra}, exc.headers
            except _TimedOut:
                return 408, {"error": f"the body didn't arrive within {request_timeout} s", "code": "timeout"}, ()
            except Exception:
                errors.exception("internal error in %s", line["op"])
                return 500, {"error": "internal error", "code": "internal"}, ()

        def _handle(self, method):
            started = time.monotonic()
            line = {"brain": None, "episode": None, "op": None, "caller": None, "replayed": False}
            status, payload, headers = self._respond(method, line)
            line["replayed"] = isinstance(payload, dict) and payload.get("replayed") is True
            # Logged before the response goes out, so a client that has its answer can rely on the line existing.
            line.update(status=status, ms=round((time.monotonic() - started) * 1000, 3))
            log.info(json.dumps(line, sort_keys=True))
            try:
                self._send(status, payload, headers)
            except OSError:  # the client is gone; its line is logged and nothing was half-written to the brain
                self.close_connection = True

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PUT(self):
            self._handle("PUT")

        def do_PATCH(self):
            self._handle("PATCH")

        def do_DELETE(self):
            self._handle("DELETE")

        def do_HEAD(self):
            self._handle("HEAD")

        def do_OPTIONS(self):
            self._handle("OPTIONS")

    return Handler


def _valid_token(token):
    """None or empty (the API disabled), or printable ASCII without surrounding spaces, so it survives a header."""
    return not token or (token.isascii() and token.isprintable() and token.strip() == token)


def _credential_problem(token, admin_token, connector_token=None, verifier_token=None, report_key=None):
    """Why this set of credentials cannot be used together, or None: every one distinct, the report key long enough."""
    if report_key is not None and len(report_key) < MIN_REPORT_KEY:
        return f"the report key must be at least {MIN_REPORT_KEY} bytes"
    given = [(name, value if isinstance(value, bytes) else value.encode())
             for name, value in (("brain token", token), ("admin token", admin_token),
                                 ("connector token", connector_token), ("verifier token", verifier_token),
                                 ("report key", report_key)) if value]
    for index, (name, value) in enumerate(given):
        for other, other_value in given[index + 1:]:
            if secrets.compare_digest(value, other_value):
                return f"the {other} must differ from the {name}: no credential opens another's routes"
    return None


def make_server(graph, token, name, host="127.0.0.1", port=0, lock_timeout=2.0, request_timeout=5.0,
                admin_token=None, connector_token=None, verifier_token=None, report_key=None, clock=time.time,
                callers=None):
    """A server for ``graph`` under ``/v1/brains/<name>``, not yet serving: call ``serve_forever``. ``token`` None or
    empty disables every episode route (403) and ``admin_token`` None or empty every admin route; a token must be
    printable ASCII. ``connector_token`` and ``verifier_token`` open the connector (E2) and verifier (E1, E3) evidence
    routes, which answer 403 to everyone when unset. ``report_key`` (bytes or text, at least 32 bytes) verifies signed
    reports within 300 s of ``clock()`` (wall-clock seconds by default, not the brain's clock); without it a signed
    request is 403. Every credential must differ from the others (``ValueError``). On stopping, call ``shutdown`` then
    ``server_close``, then close the brain."""
    if not lock_timeout >= 0:
        raise ValueError(f"lock_timeout must be 0 or more seconds, got {lock_timeout!r}")
    if not request_timeout > 0:
        raise ValueError(f"request_timeout must be more than 0 seconds, got {request_timeout!r}")
    if not _valid_token(token):
        raise ValueError("the brain token must be printable ASCII without surrounding spaces")
    if not _valid_token(admin_token):
        raise ValueError("the admin token must be printable ASCII without surrounding spaces")
    if token and admin_token and secrets.compare_digest(token.encode(), admin_token.encode()):
        raise ValueError("the admin token must differ from the brain token: neither opens the other's routes")
    for label, value in (("connector", connector_token), ("verifier", verifier_token)):
        if not _valid_token(value):
            raise ValueError(f"the {label} token must be printable ASCII without surrounding spaces")
    if isinstance(report_key, str):
        report_key = report_key.encode()
    if report_key is not None and not isinstance(report_key, bytes):
        raise ValueError("the report key must be bytes or text")
    problem = _credential_problem(token, admin_token, connector_token or None, verifier_token or None,
                                  report_key or None)
    if problem:
        raise ValueError(problem)
    if isinstance(callers, (str, os.PathLike)):
        callers = Callers(callers)
    if callers is not None:
        shared = {hashlib.sha256(v.encode()).hexdigest().encode() for v in (token, admin_token, connector_token,
                                                                           verifier_token) if v}
        if any(digest in shared for _, _, digest in callers.entries):
            raise ValueError("a caller's token is one of the shared tokens: give each caller its own")
    api = Api(graph, name, lock_timeout, report_key=report_key or None, clock=clock)
    return BrainServer((host, port), make_handler(api, token, request_timeout, admin_token=admin_token,
                                                  connector_token=connector_token or None,
                                                  verifier_token=verifier_token or None, callers=callers))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m neurons.server", description=__doc__.split("\n\n")[0],
                                     epilog=f"The brain token comes from the {TOKEN_ENV} environment variable and the "
                                            f"admin token from {ADMIN_ENV}; neither is taken on the command line.")
    parser.add_argument("--brain", required=True, help="the brain directory (snapshot.json, events.jsonl)")
    parser.add_argument("--name", help="the brain's name in the URL (default: the directory's base name)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000, help="0 picks a free port")
    parser.add_argument("--lock-timeout", type=float, default=2.0,
                        help="seconds to wait for the brain before answering 503")
    parser.add_argument("--request-timeout", type=float, default=5.0,
                        help="seconds a connection may stay silent before it is closed (408 mid-body)")
    args = parser.parse_args(argv)
    name = args.name or os.path.basename(os.path.normpath(args.brain))
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        parser.error(f"brain name {name!r}: use letters, digits, '.', '_' or '-' (pass --name)")

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    token = os.environ.get(TOKEN_ENV) or None
    if token is None:
        print(f"{TOKEN_ENV} is not set: every route answers 403", file=sys.stderr, flush=True)
    admin_token = os.environ.get(ADMIN_ENV) or None
    if admin_token is None:
        print(f"{ADMIN_ENV} is not set: every admin route answers 403", file=sys.stderr, flush=True)

    if not args.lock_timeout >= 0:
        parser.error("--lock-timeout must be 0 or more seconds")
    if not args.request_timeout > 0:
        parser.error("--request-timeout must be more than 0 seconds")
    if not _valid_token(token):
        parser.error(f"{TOKEN_ENV} must be printable ASCII without surrounding spaces")
    if not _valid_token(admin_token):
        parser.error(f"{ADMIN_ENV} must be printable ASCII without surrounding spaces")
    if token and admin_token and secrets.compare_digest(token.encode(), admin_token.encode()):
        parser.error(f"{ADMIN_ENV} must differ from {TOKEN_ENV}: neither token opens the other's routes")
    connector_token = os.environ.get(CONNECTOR_ENV) or None  # optional: unset disables that evidence route (403)
    verifier_token = os.environ.get(VERIFIER_ENV) or None
    report_key = (os.environ.get(REPORT_ENV) or "").encode() or None
    for env, value in ((CONNECTOR_ENV, connector_token), (VERIFIER_ENV, verifier_token)):
        if not _valid_token(value):
            parser.error(f"{env} must be printable ASCII without surrounding spaces")
    problem = _credential_problem(token, admin_token, connector_token, verifier_token, report_key)
    if problem:
        parser.error(f"{problem} (check {TOKEN_ENV}, {ADMIN_ENV}, {CONNECTOR_ENV}, {VERIFIER_ENV}, {REPORT_ENV})")

    callers_file = os.environ.get(CALLERS_ENV) or None
    callers = None
    if callers_file:
        try:
            callers = Callers(callers_file)
        except ValueError as error:
            parser.error(str(error))
    if args.port:  # a taken port is reported as before, ahead of the brain's lock (a held brain is often the reason)
        BrainServer((args.host, args.port), BaseHTTPRequestHandler).server_close()
    try:
        graph = open_brain(args.brain)
    except BrainLockedError as error:
        print(error, file=sys.stderr, flush=True)
        return 2
    try:
        server = make_server(graph, token, name, host=args.host, port=args.port, lock_timeout=args.lock_timeout,
                             request_timeout=args.request_timeout, admin_token=admin_token,
                             connector_token=connector_token, verifier_token=verifier_token, report_key=report_key,
                             callers=callers)
    except BaseException:
        graph.log.close()  # the port is taken, or the like: leave the brain directory closed
        raise

    def stop(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()  # shutdown waits for serve_forever to return

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    host, port = server.server_address[:2]
    print(json.dumps({"listening": f"http://{host}:{port}"}), flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()  # joins the handler threads: the requests in flight finish
        with graph.lock:
            graph.flush_activity()
            graph.log.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
