"""Model Context Protocol (MCP) server for a trained ``neurons`` brain.

Exposes a brain's deterministic graph query engine, episode lifecycle, hard-constraint checks, and Hebbian outcome
learning as MCP tools and resources over JSON-RPC 2.0 (stdio). Standard library only.

Can run either directly against a brain directory (`--brain ./brain`) or as an HTTP client to a running
`neurons.server` (`--url http://127.0.0.1:8000 --name cafe` with `NEURONS_BRAIN_TOKEN`). With `--brain`, the
server holds the brain's lock for its whole life; add `--shared` to open the brain for each tool call only, so several
sessions (and hooks) can use one brain at once (a call waits up to 5 s for another's). Admin mutation tools are
disabled by default and enabled only when `--enable-admin` is passed; among them `brain_compact` snapshots the brain
and empties its event log, the only way deleted or forgotten data leaves the disk while the server runs.

Trust tools (`brain_trust_capture`, `brain_trust_evidence`, `brain_trust_answer`, `brain_trust_claim`,
`brain_trust_stats`) are always listed; `brain_trust_declare_key`, `brain_trust_ground_document` and
`brain_trust_admin_evidence` are admin tools. Errors match the HTTP API's content-free codes.

`--tools` limits the agent tools offered, by profile (`episodes`, `knowledge`, `trust`) and name, comma separated:
each tool offered is one more choice for the model, so offer only what the use case fires. Every episode tool's
description says when to use it and what it changes. A use case adds its own per-tool notes (``main(notes=...)``).

`--journal PATH` appends one JSON line per tool call (see ``Journal``), so an observer such as the Brain Console can
watch an agent's interactions live, including what the brain stores nowhere: a vetoed commit, a suggestion's full
ranking and the weights a close learned. It is off unless asked for; a journal failure never fails a tool call.
"""

import argparse
import copy
import http.client
import json
import os
import sys
import time
import urllib.parse

from . import __version__
from .episodes import (CONSTRAINT, SIGNAL, AlreadySettled, EpisodeBrain, EpisodeClosed, Vetoed, constraints,
                       declare_constraint, declare_signal, signals)
from .graph import FACT, ProtectedError, ReferencedError
from .knowledge import KnowledgeBrain, KnowledgeError, _dispatch
from .query import query_graph
from .server import ADMIN_ENV, TOKEN_ENV
from .store import BrainLockedError, compact, open_brain

SHARED_WAIT = 5.0           # seconds a shared-brain call waits for another process's call to finish
SHARED_COMPACT_AT = 5000    # events in the log after which a shared brain compacts itself after a call
from .trust import TrustBrain
from .trust import dispatch as trust_dispatch

PROTOCOL_VERSION = "2024-11-05"
RULES = (CONSTRAINT, SIGNAL)
KNOWLEDGE_OPERATIONS = {
    "brain_observe_knowledge": "observe", "brain_resolve_knowledge": "resolve",
    "brain_knowledge_feedback": "feedback", "brain_publish_knowledge": "publish",
    "brain_revoke_knowledge": "revoke",
}
# tool -> (trust operation, admin): admin tools are listed only with --enable-admin and use the admin token over HTTP.
TRUST_OPERATIONS = {
    "brain_trust_capture": ("capture", False), "brain_trust_evidence": ("evidence", False),
    "brain_trust_answer": ("answer", False), "brain_trust_claim": ("claim", False),
    "brain_trust_stats": ("stats", False), "brain_trust_declare_key": ("keys", True),
    "brain_trust_ground_document": ("documents", True), "brain_trust_admin_evidence": ("evidence", True),
}


class McpToolError(Exception):
    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code = code
        self.extra = extra

    def to_dict(self):
        return {"error": str(self), "code": self.code, **self.extra}


class LocalBackend:
    """In-process backend over a ``Graph`` instance."""

    def __init__(self, graph, name="brain"):
        self.graph = graph
        self.episodes = EpisodeBrain(graph)
        self.knowledge = KnowledgeBrain(graph)
        self.trust = TrustBrain(graph)
        self.name = name

    def call(self, tool, args):
        try:
            if tool in KNOWLEDGE_OPERATIONS:
                return _dispatch(self.knowledge, KNOWLEDGE_OPERATIONS[tool], args)
            if tool in TRUST_OPERATIONS:
                operation, admin = TRUST_OPERATIONS[tool]  # agent tools are the caller role, as the brain token is
                return trust_dispatch(self.trust, operation, {} if args is None else args,
                                      role="admin" if admin else "caller")
            return getattr(self, f"_tool_{tool}")(args or {})
        except KnowledgeError as exc:
            raise McpToolError(exc.code, str(exc)) from None
        except Vetoed as exc:
            raise McpToolError("vetoed", f"{exc.item} is vetoed", item=exc.item, reason=exc.reason) from None
        except EpisodeClosed as exc:
            raise McpToolError("episode_closed", str(exc)) from None
        except AlreadySettled as exc:
            raise McpToolError("already_settled", str(exc)) from None
        except ProtectedError as exc:
            raise McpToolError("protected", str(exc)) from None
        except ReferencedError as exc:
            raise McpToolError("referenced", str(exc)) from None
        except KeyError as exc:
            msg = str(exc.args[0]) if exc.args else "not found"
            raise McpToolError("not_found", msg) from None
        except ValueError as exc:
            raise McpToolError("bad_request", str(exc)) from None

    def _tool_brain_status(self, _args):
        with self.graph.lock:
            return {
                "brain": self.name,
                "version": __version__,
                "stats": self.graph.stats(),
                "open_episodes": len(self.episodes.episodes(status="open")),
                "constraints": constraints(self.graph),
                "signals": signals(self.graph),
            }

    def _tool_brain_query(self, args):
        spec = {k: args[k] for k in ("start", "traverse", "select", "limit") if k in args and args[k] is not None}
        return query_graph(self.graph, spec)

    def _tool_brain_open_episode(self, args):
        kind = args.get("kind", "episode")
        ep = self.episodes.open_episode(kind, context=args.get("context"), subject=args.get("subject"))
        return self.episodes.episode(ep)

    def _tool_brain_get_episode(self, args):
        if not isinstance(args.get("episode"), str) or not args["episode"]:
            raise ValueError("'episode' must be a non-empty episode id")
        return self.episodes.episode(args["episode"])

    def _tool_brain_advance_episode(self, args):
        if not isinstance(args.get("episode"), str) or not args["episode"]:
            raise ValueError("'episode' must be a non-empty episode id")
        return self.episodes.advance(args["episode"], to_task=args.get("to_task"))

    def _tool_brain_list_episodes(self, args):
        return {
            "episodes": self.episodes.episodes(
                status=args.get("status"),
                kind=args.get("kind"),
                props=args.get("props"),
            )
        }

    def _tool_brain_record(self, args):
        if not isinstance(args.get("episode"), str) or not args["episode"]:
            raise ValueError("'episode' must be a non-empty episode id")
        return self.episodes.record(
            args["episode"],
            args.get("kind", ""),
            data=args.get("data"),
            mentions=args.get("mentions") or (),
            idempotency_key=args.get("idempotency_key"),
        )

    def _tool_brain_suggest(self, args):
        if not isinstance(args.get("episode"), str) or not args["episode"]:
            raise ValueError("'episode' must be a non-empty episode id")
        return self.episodes.suggest(
            args["episode"],
            args.get("need", ""),
            candidates=args.get("candidates"),
            for_item=args.get("for"),
            query=args.get("query"),
        )

    def _tool_brain_commit(self, args):
        if not isinstance(args.get("episode"), str) or not args["episode"]:
            raise ValueError("'episode' must be a non-empty episode id")
        return self.episodes.commit(
            args["episode"],
            args.get("item", ""),
            qty=args.get("qty", 1),
            idempotency_key=args.get("idempotency_key"),
        )

    def _tool_brain_withdraw(self, args):
        if not isinstance(args.get("episode"), str) or not args["episode"]:
            raise ValueError("'episode' must be a non-empty episode id")
        if not isinstance(args.get("commitment"), str) or not args["commitment"]:
            raise ValueError("'commitment' must be a non-empty commitment id")
        self.episodes.withdraw(args["episode"], args["commitment"])
        return self.episodes.episode(args["episode"])

    def _tool_brain_settle(self, args):
        if not isinstance(args.get("episode"), str) or not args["episode"]:
            raise ValueError("'episode' must be a non-empty episode id")
        return self.episodes.settle(
            args["episode"],
            args.get("suggestion", ""),
            args.get("outcome", ""),
            idempotency_key=args.get("idempotency_key"),
        )

    def _tool_brain_close_episode(self, args):
        if not isinstance(args.get("episode"), str) or not args["episode"]:
            raise ValueError("'episode' must be a non-empty episode id")
        return self.episodes.close_episode(
            args["episode"],
            args.get("outcome", ""),
            idempotency_key=args.get("idempotency_key"),
        )

    def _tool_brain_declare_fact(self, args):
        nid = args.get("id")
        kind = args.get("type")
        props = args.get("props") or {}
        if not isinstance(nid, str) or not nid:
            raise ValueError("'id' must be a non-empty string")
        if not isinstance(kind, str) or not kind or kind in RULES:
            raise ValueError("'type' must be a non-rule fact type")
        if not isinstance(props, dict):
            raise ValueError("'props' must be an object")
        with self.graph.lock:
            existing = self.graph.node(nid)
            if existing is not None and (existing.layer != FACT or existing.type != kind):
                raise McpToolError("conflict", f"{nid!r} already exists with a different type or layer")
            stale = sorted(set(existing.props) - set(props)) if existing is not None else []
            n = self.graph.add_node(nid, kind, FACT, **props)
            if stale:
                self.graph.unset_props(nid, *stale)
            return {"id": n.id, "type": n.type, "layer": n.layer, "props": copy.deepcopy(n.props)}

    def _tool_brain_compact(self, args):
        if args:
            raise ValueError("brain_compact takes no arguments")
        if getattr(self.graph, "directory", None) is None:
            raise McpToolError("conflict", "this brain was not opened from a directory: nothing to compact")
        return compact(self.graph)

    def _tool_brain_delete_fact(self, args):
        nid = args.get("id")
        if not isinstance(nid, str) or not nid:
            raise ValueError("'id' must be a non-empty string")
        with self.graph.lock:
            n = self.graph.node(nid)
            if n is None or n.layer != FACT or n.type in RULES:
                return {"deleted": nid, "existed": False}
            self.graph.delete_node(nid, cascade=bool(args.get("cascade", False)))
            return {"deleted": nid, "existed": True}

    def _tool_brain_declare_synapse(self, args):
        src, rel, dst = args.get("src"), args.get("rel"), args.get("dst")
        weight = args.get("weight", 1.0)
        props = args.get("props") or {}
        for name, val in (("src", src), ("rel", rel), ("dst", dst)):
            if not isinstance(val, str) or not val:
                raise ValueError(f"{name!r} must be a non-empty string")
        with self.graph.lock:
            for label, nid in (("source", src), ("destination", dst)):
                node = self.graph.node(nid)
                if node is None or node.layer != FACT or node.type in RULES:
                    raise McpToolError("unknown_neuron", f"{label} {nid!r} is not a fact of this brain")
            existing = self.graph.edge(src, rel, dst, FACT)
            e = self.graph.add_edge(src, rel, dst, FACT, weight=float(weight), **props)
            if existing is not None and set(existing.props) - set(props):
                for k in set(existing.props) - set(props):
                    e.props.pop(k, None)
            return {"src": e.src, "rel": e.rel, "dst": e.dst, "layer": e.layer, "weight": e.weight,
                    "props": copy.deepcopy(e.props)}

    def _tool_brain_declare_constraint(self, args):
        cid = args.get("id")
        rule = {k: v for k, v in args.items() if k != "id" and v is not None}
        nid = declare_constraint(self.graph, cid, paths=rule.pop("paths", None), record=rule.pop("record", None), **rule)
        return next(c for c in constraints(self.graph) if c["id"] == nid)

    def _tool_brain_declare_signal(self, args):
        nid = declare_signal(
            self.graph,
            args.get("id"),
            on=args.get("on"),
            relation=args.get("relation"),
            delta=args.get("delta"),
            src=args.get("src"),
        )
        return next(s for s in signals(self.graph) if s["id"] == nid)


class SharedBackend:
    """A brain several processes share: opened for each tool call and closed after it, so the directory's lock is held
    for the length of one call rather than the whole session. Another process's call in progress makes this one wait
    up to ``wait`` seconds, then answer ``busy``. ``prepare(graph)``, when given, runs under the first call's lock in
    this process (a use case's idempotent seed). Opening replays the log, so once the log passes ``compact_at`` events
    the brain is compacted after the call."""

    def __init__(self, directory, name, prepare=None, wait=SHARED_WAIT, compact_at=SHARED_COMPACT_AT,
                 sleep=time.sleep, clock=time.monotonic):
        self.directory, self.name, self.prepare = directory, name, prepare
        self.wait, self.compact_at, self.sleep, self.clock = wait, compact_at, sleep, clock

    def open(self):
        """The brain, opened and prepared: the caller closes ``graph.log``. ``McpToolError("busy")`` after ``wait``."""
        deadline = self.clock() + self.wait
        while True:
            try:
                graph = open_brain(self.directory)
                break
            except BrainLockedError:
                if self.clock() >= deadline:
                    raise McpToolError("busy", "the brain is in use by another process; retry shortly") from None
                self.sleep(0.02)
        try:
            if self.prepare is not None:
                self.prepare(graph)
                self.prepare = None
        except BaseException:
            graph.log.close()
            raise
        return graph

    def close(self, graph):
        try:
            with graph.lock:
                graph.flush_activity()
                if graph.log is not None and graph.log.count >= self.compact_at:
                    compact(graph)
        finally:
            graph.log.close()

    def call(self, tool, args):
        graph = self.open()
        try:
            return LocalBackend(graph, name=self.name).call(tool, args)
        finally:
            self.close(graph)


class HttpBackend:
    """Out-of-process backend talking to a running ``neurons.server`` over HTTP."""

    def __init__(self, base_url, name, token, admin_token=None, timeout=10.0):
        parsed = urllib.parse.urlsplit(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError(f"invalid base_url {base_url!r}")
        self.url = parsed
        self.hostname = parsed.hostname
        self.name = name
        self.prefix = f"/v1/brains/{urllib.parse.quote(name, safe='')}"
        self.token = token
        self.admin_token = admin_token
        self.timeout = timeout

    def _request(self, method, path, body=None, admin=False, key=None, utf8=False):
        token = self.admin_token if admin else self.token
        if not token:
            raise McpToolError("forbidden", "missing token for requested operation")
        cls = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        conn = cls(self.hostname, self.url.port, timeout=self.timeout)
        headers = {"Authorization": f"Bearer {token}"}
        if key:
            headers["Idempotency-Key"] = key
        raw = None
        if body is not None:
            raw = None
            if utf8:  # trust tools: UTF-8 rather than 6-byte escapes, so a document the core accepts fits one body
                try:
                    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                except UnicodeEncodeError:  # a lone surrogate: send it escaped, as every other tool does
                    raw = None
            if raw is None:
                raw = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=raw, headers=headers)
            resp = conn.getresponse()
            text = resp.read().decode("utf-8")
            payload = json.loads(text) if text else {}
        finally:
            conn.close()
        if resp.status >= 400:
            code = payload.get("code", "error") if isinstance(payload, dict) else "error"
            msg = payload.get("error", f"HTTP {resp.status}") if isinstance(payload, dict) else f"HTTP {resp.status}"
            extra = {k: v for k, v in (payload.items() if isinstance(payload, dict) else ()) if k not in ("error", "code")}
            raise McpToolError(code, msg, **extra)
        return payload

    def call(self, tool, args):
        args = args or {}
        seg = lambda s: urllib.parse.quote(str(s), safe="")
        if tool in KNOWLEDGE_OPERATIONS:
            operation = KNOWLEDGE_OPERATIONS[tool]
            admin = operation in ("publish", "revoke")
            prefix = "/admin" if admin else ""
            return self._request("POST", f"{self.prefix}{prefix}/knowledge/{operation}", args, admin=admin)
        if tool in TRUST_OPERATIONS:
            operation, admin = TRUST_OPERATIONS[tool]
            if operation == "stats":
                if args:
                    raise McpToolError("bad_request", "Invalid trust input")
                return self._request("GET", f"{self.prefix}/trust/stats")
            prefix = "/admin" if admin else ""
            return self._request("POST", f"{self.prefix}{prefix}/trust/{operation}", args, admin=admin, utf8=True)
        if tool == "brain_status":
            return self._request("GET", self.prefix)
        if tool == "brain_query":
            spec = {k: args[k] for k in ("start", "traverse", "select", "limit") if k in args and args[k] is not None}
            return self._request("POST", f"{self.prefix}/query", spec)
        if tool == "brain_open_episode":
            body = {"kind": args.get("kind", "episode")}
            if args.get("context") is not None:
                body["context"] = args["context"]
            if args.get("subject") is not None:
                body["subject"] = args["subject"]
            return self._request("POST", f"{self.prefix}/episodes", body)
        if tool == "brain_get_episode":
            return self._request("GET", f"{self.prefix}/episodes/{seg(args.get('episode', ''))}")
        if tool == "brain_advance_episode":
            ep = seg(args.get("episode", ""))
            body = {"to_task": args["to_task"]} if args.get("to_task") is not None else {}
            return self._request("POST", f"{self.prefix}/episodes/{ep}/advance", body)
        if tool == "brain_list_episodes":
            q = {}
            if args.get("status"):
                q["status"] = args["status"]
            if args.get("kind"):
                q["kind"] = args["kind"]
            for k, v in (args.get("props") or {}).items():
                q[f"props.{k}"] = str(v)
            qs = f"?{urllib.parse.urlencode(q)}" if q else ""
            return self._request("GET", f"{self.prefix}/episodes{qs}")
        if tool == "brain_record":
            ep = seg(args.get("episode", ""))
            body = {"kind": args.get("kind", "")}
            if args.get("data") is not None:
                body["data"] = args["data"]
            if args.get("mentions") is not None:
                body["mentions"] = args["mentions"]
            return self._request("POST", f"{self.prefix}/episodes/{ep}/record", body, key=args.get("idempotency_key"))
        if tool == "brain_suggest":
            ep = seg(args.get("episode", ""))
            body = {"need": args.get("need", "")}
            if args.get("candidates") is not None:
                body["candidates"] = args["candidates"]
            if args.get("query") is not None:
                body["query"] = args["query"]
            if args.get("for") is not None:
                body["for"] = args["for"]
            return self._request("POST", f"{self.prefix}/episodes/{ep}/suggest", body)
        if tool == "brain_commit":
            ep = seg(args.get("episode", ""))
            body = {"item": args.get("item", "")}
            if args.get("qty") is not None:
                body["qty"] = args["qty"]
            return self._request("POST", f"{self.prefix}/episodes/{ep}/commit", body, key=args.get("idempotency_key"))
        if tool == "brain_withdraw":
            ep = seg(args.get("episode", ""))
            cid = seg(args.get("commitment", ""))
            return self._request("POST", f"{self.prefix}/episodes/{ep}/commitments/{cid}/withdraw", {})
        if tool == "brain_settle":
            ep = seg(args.get("episode", ""))
            sid = seg(args.get("suggestion", ""))
            return self._request("POST", f"{self.prefix}/episodes/{ep}/suggestions/{sid}",
                                 {"outcome": args.get("outcome", "")}, key=args.get("idempotency_key"))
        if tool == "brain_close_episode":
            ep = seg(args.get("episode", ""))
            return self._request("POST", f"{self.prefix}/episodes/{ep}/close",
                                 {"outcome": args.get("outcome", "")}, key=args.get("idempotency_key"))
        if tool == "brain_declare_fact":
            body = {"type": args.get("type", "")}
            if args.get("props") is not None:
                body["props"] = args["props"]
            return self._request("PUT", f"{self.prefix}/admin/facts/{seg(args.get('id', ''))}", body, admin=True)
        if tool == "brain_delete_fact":
            qs = "?cascade=true" if args.get("cascade") else ""
            return self._request("DELETE", f"{self.prefix}/admin/facts/{seg(args.get('id', ''))}{qs}", admin=True)
        if tool == "brain_declare_synapse":
            body = {}
            if args.get("weight") is not None:
                body["weight"] = args["weight"]
            if args.get("props") is not None:
                body["props"] = args["props"]
            path = f"{self.prefix}/admin/facts/{seg(args.get('src', ''))}/synapses/{seg(args.get('rel', ''))}/{seg(args.get('dst', ''))}"
            return self._request("PUT", path, body, admin=True)
        if tool == "brain_declare_constraint":
            cid = seg(args.get("id", ""))
            body = {k: v for k, v in args.items() if k != "id" and v is not None}
            return self._request("PUT", f"{self.prefix}/admin/constraints/{cid}", body, admin=True)
        if tool == "brain_declare_signal":
            sid = seg(args.get("id", ""))
            body = {k: v for k, v in args.items() if k != "id" and v is not None}
            return self._request("PUT", f"{self.prefix}/admin/signals/{sid}", body, admin=True)
        if tool == "brain_compact":
            return self._request("POST", f"{self.prefix}/admin/compact", {}, admin=True)
        raise McpToolError("not_found", f"unknown tool {tool!r}")


KNOWLEDGE_EVENT_SCHEMA = {
    "type": "object", "required": ["event_id", "source", "observed_at", "claim"], "additionalProperties": False,
    "properties": {
        "event_id": {"type": "string", "minLength": 1, "maxLength": 200},
        "source": {"type": "object", "properties": {"id": {"type": "string"}, "revision": {"type": "string"}},
                   "required": ["id", "revision"], "additionalProperties": False},
        "observed_at": {"type": "number", "description": "UTC Unix seconds, not in the future."},
        "claim": {
            "type": "object", "required": ["key", "kind", "value"], "additionalProperties": False,
            "properties": {
                "key": {"type": "string"}, "kind": {"type": "string", "enum": ["fact", "procedure"]},
                "value": {"type": ["object", "null"], "description": "Object for a fact; null for a procedure."},
                "requires": {"type": "array", "items": {"type": "string"}, "maxItems": 64, "uniqueItems": True},
                "match": {"type": "object", "additionalProperties": {"type": ["string", "number", "boolean", "null"]}},
                "dependencies": {"type": "array", "maxItems": 16, "items": {
                    "type": "object", "properties": {"id": {"type": "string"}, "revision": {"type": "string"}},
                    "required": ["id", "revision"], "additionalProperties": False}},
                "refresh": {"type": ["object", "null"], "properties": {
                    "connector": {"type": "string"}, "fields": {"type": "array", "items": {"type": "string"}}},
                    "required": ["connector", "fields"], "additionalProperties": False,
                    "description": "Required for a procedure, null for a fact. Symbolic read-only connector, never executable code."},
            },
        },
    },
}
KNOWLEDGE_REQUEST_SCHEMA = {
    "type": "object", "required": ["key"], "additionalProperties": False,
    "properties": {
        "key": {"type": "string"}, "episode": {"type": "string"},
        "context": {"type": "object", "additionalProperties": {"type": ["string", "number", "boolean", "null"]}},
        "candidate_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 64},
    },
}


_TRUST_SCALAR = {"type": ["string", "number", "boolean"]}
_TRUST_VALUE = {"type": ["string", "number", "boolean", "object", "array"]}
_TRUST_EVIDENCE = {
    "id": {"type": "string"}, "kind": {"type": "string", "enum": ["E0", "E1", "E2", "E3", "E4", "E5"]},
    "event_id": {"type": "string"}, "subject": {"type": "string"},
    "verdict": {"type": "string", "enum": ["pass", "fail", "unsure"]}, "document": {"type": "string"},
    "quote": {"type": "string"}, "conditions": {"type": "object", "additionalProperties": _TRUST_SCALAR},
    "answer": _TRUST_VALUE, "connector": {"type": "string"}, "value": _TRUST_VALUE, "generator": {"type": "string"},
    "verifier": {"type": "string"},
    "outcome": {"type": "string", "enum": ["accept", "reject", "reopen", "escalate", "correct"]},
    "weight": {"type": "number", "exclusiveMinimum": 0, "maximum": 1},
    "decision": {"type": "string", "enum": ["approve", "reject"]},
}
TRUST_AGENT_TOOLS = [
    {
        "name": "brain_trust_capture",
        "description": "Capture a model, seed or connector answer for a declared key and conditions as a claim. Never makes it trusted. Subject must be a pseudonymous id from a trusted backend; personal data is refused.",
        "inputSchema": {"type": "object", "properties": {
            "key": {"type": "string"}, "conditions": {"type": "object", "additionalProperties": _TRUST_SCALAR},
            "answer": _TRUST_VALUE, "origin": {"type": "string", "enum": ["model", "seed", "connector"]},
            "subject": {"type": "string"}, "event_id": {"type": "string"},
            "weight": {"type": "number", "exclusiveMinimum": 0, "maximum": 1}},
            "required": ["key", "conditions", "answer", "origin", "subject", "event_id"], "additionalProperties": False},
    },
    {
        "name": "brain_trust_evidence",
        "description": "Add machine evidence (E0-E4) to a claim with an idempotent event id. E5 human review needs the admin tool.",
        "inputSchema": {"type": "object", "properties": _TRUST_EVIDENCE,
                        "required": ["id", "kind", "event_id", "subject"], "additionalProperties": False},
    },
    {
        "name": "brain_trust_answer",
        "description": "Resolve a question or key with context before calling a model: trusted, provisional (pass an E0 gate before serving), clarify, miss or unknown.",
        "inputSchema": {"type": "object", "properties": {
            "subject": {"type": "string"}, "question": {"type": "string"}, "key": {"type": "string"},
            "context": {"type": "object", "additionalProperties": _TRUST_SCALAR}},
            "required": ["subject"], "additionalProperties": False},
    },
    {
        "name": "brain_trust_claim",
        "description": "Read a claim's state, basis, history and evidence counts.",
        "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}, "subject": {"type": "string"}},
                        "required": ["id", "subject"], "additionalProperties": False},
    },
    {
        "name": "brain_trust_stats",
        "description": "Claims by state, promotions by evidence basis and answers by decision.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]
TRUST_ADMIN_TOOLS = [
    {
        "name": "brain_trust_declare_key",
        "description": "Declare or revise a catalogue key: fields, risk, grants flag, connector, scope, phrasings, answer template and ttl.",
        "inputSchema": {"type": "object", "properties": {
            "key": {"type": "string"}, "fields": {"type": "array", "items": {"type": "string"}},
            "risk": {"type": "string", "enum": ["low", "medium", "grants", "high"]}, "grants": {"type": "boolean"},
            "connector": {"type": ["string", "null"]}, "scope": {"type": "string", "enum": ["tenant", "subject"]},
            "patterns": {"type": "array", "items": {"type": "string"}}, "template": {"type": "string"},
            "ttl_days": {"type": "number", "exclusiveMinimum": 0, "maximum": 365}},
            "required": ["key", "fields", "risk"], "additionalProperties": False},
    },
    {
        "name": "brain_trust_ground_document",
        "description": "Store a source document by id and revision for E1 grounding checks.",
        "inputSchema": {"type": "object", "properties": {
            "id": {"type": "string"}, "revision": {"type": "string"}, "text": {"type": "string"},
            "source_of_record": {"type": "boolean"}},
            "required": ["id", "revision", "text"], "additionalProperties": False},
    },
    {
        "name": "brain_trust_admin_evidence",
        "description": "Add evidence with the admin credential, including the optional E5 review override that no path requires.",
        "inputSchema": {"type": "object", "properties": _TRUST_EVIDENCE,
                        "required": ["id", "kind", "event_id", "subject"], "additionalProperties": False},
    },
]

AGENT_TOOLS = [
    {
        "name": "brain_observe_knowledge",
        "description": "Propose private candidate evidence. Does not publish. Subject must come from a trusted authenticated backend.",
        "inputSchema": {"type": "object", "properties": {"event": KNOWLEDGE_EVENT_SCHEMA, "subject": {"type": "string"}},
                        "required": ["event", "subject"], "additionalProperties": False},
    },
    {
        "name": "brain_resolve_knowledge",
        "description": "Resolve a canonical intent to answer, refresh, clarify or reason using current authorized evidence; does not execute tools.",
        "inputSchema": {"type": "object", "properties": {"request": KNOWLEDGE_REQUEST_SCHEMA, "subject": {"type": "string"}},
                        "required": ["request", "subject"], "additionalProperties": False},
    },
    {
        "name": "brain_knowledge_feedback",
        "description": "Record idempotent private feedback without changing authority, scope or validity.",
        "inputSchema": {"type": "object", "properties": {
            "event_id": {"type": "string"}, "id": {"type": "string"}, "subject": {"type": "string"},
            "outcome": {"type": "string", "enum": ["accepted", "rejected", "lapsed"]}},
            "required": ["event_id", "id", "subject", "outcome"], "additionalProperties": False},
    },
    {
        "name": "brain_status",
        "description": "Read the brain's counts, open episodes, constraints and signals. Use when: you need to know which rules and signals exist before you plan. Don't use to read one episode (brain_get_episode). Reads only.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "brain_query",
        "description": "Query FACT and LEARNED neurons deterministically: nodes, counts, multi-hop paths, or a candidate's priors. Use when: you need facts to choose candidates for brain_suggest or to explain a veto. Don't use to rank (brain_suggest ranks). Reads only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "start": {
                    "type": "object",
                    "properties": {
                        "ids": {"type": "array", "items": {"type": "string"}},
                        "type": {"type": "string"},
                        "where": {"type": "object"},
                        "text": {"type": "string"},
                        "include_rules": {"type": "boolean"},
                    },
                    "additionalProperties": False,
                },
                "traverse": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "rel": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
                            "direction": {"type": "string", "enum": ["out", "in"]},
                            "layer": {"type": "string", "enum": ["fact", "learned", "both"]},
                            "type": {"type": "string"},
                            "where": {"type": "object"},
                        },
                        "additionalProperties": False,
                    },
                },
                "select": {"type": "string", "enum": ["nodes", "count", "paths", "candidates"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_open_episode",
        "description": "Open an episode: one task or conversation, the unit the brain enforces rules in and learns from. Use when: a new task starts and no episode is open for it. Don't open a second one for the same task. Context is masked.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string"},
                "context": {"type": "object"},
                "subject": {"type": "string"},
            },
            "required": ["kind"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_get_episode",
        "description": "Read one episode: status, records, commitments, suggestions and the pending one. Use when: you need its id's state, e.g. which suggestion is pending. Reads only.",
        "inputSchema": {
            "type": "object",
            "properties": {"episode": {"type": "string"}},
            "required": ["episode"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_advance_episode",
        "description": "Move an episode to the next task of the FACT task graph. Use when: the use case declares a task graph and the current task is done. Side effect: lapses the pending suggestion (it teaches nothing).",
        "inputSchema": {
            "type": "object",
            "properties": {"episode": {"type": "string"}, "to_task": {"type": "string"}},
            "required": ["episode"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_list_episodes",
        "description": "List episodes by status, kind or context properties. Use when: you need to find an episode whose id you don't have. Reads only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["open", "closed"]},
                "kind": {"type": "string"},
                "props": {"type": "object"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_record",
        "description": "Record what happened or what must hold in an episode (a kind plus the neurons it mentions). Use when: the task states a constraint the brain should enforce, or an event the rules depend on. Side effect: open commitments are re-checked and conflicts returned.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "episode": {"type": "string"},
                "kind": {"type": "string"},
                "data": {"type": "object"},
                "mentions": {"type": "array", "items": {"type": "string"}},
                "idempotency_key": {"type": "string"},
            },
            "required": ["episode", "kind"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_suggest",
        "description": "Rank candidates by prior + learned weight, with vetoed ones listed apart. Use when: you must choose among options and want the brain's ranking, e.g. which check to run. Side effect: the winner becomes the episode's pending suggestion and the previous pending one lapses, so settle that first.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "episode": {"type": "string"},
                "need": {"type": "string"},
                "candidates": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"item": {"type": "string"}, "prior": {"type": "number"}},
                        "required": ["item"],
                        "additionalProperties": False,
                    },
                },
                "query": {"type": "object"},
                "for": {"type": "string"},
            },
            "required": ["episode", "need"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_commit",
        "description": "Commit to an item in an episode, after every enforced constraint is checked. Use when: you are about to act on the item (change it, order it). If it returns vetoed, don't act: the reason says which rule refused it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "episode": {"type": "string"},
                "item": {"type": "string"},
                "qty": {"type": "integer", "minimum": 1},
                "idempotency_key": {"type": "string"},
            },
            "required": ["episode", "item"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_withdraw",
        "description": "Withdraw a commitment made in an open episode. Use when: you decided not to act on a committed item after all.",
        "inputSchema": {
            "type": "object",
            "properties": {"episode": {"type": "string"}, "commitment": {"type": "string"}},
            "required": ["episode", "commitment"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_settle",
        "description": "Record the outcome of the pending suggestion; settled outcomes are what the brain learns from. Use when: the outcome is observed. accepted: the suggestion was used and it worked (a check caught a real problem). rejected: it was used and failed (a check stayed green while a defect got through). lapsed: unused or unknown. Never settle from your own opinion of the suggestion: an unobserved outcome is lapsed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "episode": {"type": "string"},
                "suggestion": {"type": "string"},
                "outcome": {"type": "string", "enum": ["accepted", "rejected", "lapsed"]},
                "idempotency_key": {"type": "string"},
            },
            "required": ["episode", "suggestion", "outcome"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_close_episode",
        "description": "Close an episode with an outcome label; its settled suggestions then become learned weights, once. Use when: the task is finished or abandoned. A pending suggestion lapses; a closed episode takes no more writes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "episode": {"type": "string"},
                "outcome": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "required": ["episode", "outcome"],
            "additionalProperties": False,
        },
    },
]

ADMIN_TOOLS = [
    {
        "name": "brain_publish_knowledge",
        "description": "Administratively approve verified evidence with explicit expiry and visibility; never approve solely on model assertions.",
        "inputSchema": {"type": "object", "properties": {
            "id": {"type": "string"}, "valid_until": {"type": "number"},
            "scope": {"type": "string", "enum": ["subject", "tenant"]},
            "supersedes": {"type": "array", "items": {"type": "string"}}},
            "required": ["id", "valid_until"], "additionalProperties": False},
    },
    {
        "name": "brain_revoke_knowledge",
        "description": "Administratively revoke knowledge and prevent dependent reuse. Does not physically erase stored evidence.",
        "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}},
                        "required": ["id"], "additionalProperties": False},
    },
    {
        "name": "brain_declare_fact",
        "description": "Declare or replace a curated FACT neuron.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "type": {"type": "string"}, "props": {"type": "object"}},
            "required": ["id", "type"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_compact",
        "description": "Snapshot the brain and empty its event log, so deleted and forgotten data no longer exists on disk.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "brain_delete_fact",
        "description": "Delete a FACT neuron (with optional cascade).",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "cascade": {"type": "boolean"}},
            "required": ["id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_declare_synapse",
        "description": "Declare or replace a curated FACT synapse between two FACT neurons.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "src": {"type": "string"},
                "rel": {"type": "string"},
                "dst": {"type": "string"},
                "weight": {"type": "number"},
                "props": {"type": "object"},
            },
            "required": ["src", "rel", "dst"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_declare_constraint",
        "description": "Declare or replace a hard constraint in constraint/v1 form.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "shape": {"type": "string"},
                "owner": {"type": "string"},
                "engine": {"type": "string"},
                "expect": {"type": "string"},
                "paths": {"type": "array"},
                "record": {"type": "string"},
                "on_fail": {},
            },
            "required": ["id", "shape", "owner"],
            "additionalProperties": True,
        },
    },
    {
        "name": "brain_declare_signal",
        "description": "Declare or replace an outcome learning signal.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "on": {"type": "string", "enum": ["accepted", "rejected", "committed"]},
                "relation": {"type": "string"},
                "delta": {"type": "number"},
                "src": {"type": "string"},
            },
            "required": ["id", "on", "relation", "delta"],
            "additionalProperties": False,
        },
    },
]


# Tools whose arguments and results are written to a journal in full: the episode lifecycle and the brain's own
# structure. Trust and knowledge tools can carry a person's data, so the journal keeps only their name and outcome.
JOURNAL_DETAIL = {"brain_status", "brain_query", "brain_open_episode", "brain_get_episode", "brain_advance_episode",
                  "brain_list_episodes", "brain_record", "brain_suggest", "brain_commit", "brain_withdraw",
                  "brain_settle", "brain_close_episode", "brain_declare_fact", "brain_delete_fact",
                  "brain_declare_synapse", "brain_declare_constraint", "brain_declare_signal", "brain_compact",
                  "initialize"}
JOURNAL_KNOWLEDGE = {"brain_observe_knowledge", "brain_publish_knowledge", "brain_revoke_knowledge"}
JOURNAL_LINE_LIMIT = 64 * 1024  # a larger result is replaced by {"truncated": <bytes>}; the arguments are kept


def _knowledge_summary(args):
    """What a journal keeps of a knowledge call's arguments: names and ids, never a claim's value or evidence."""
    out = {k: args[k] for k in ("id", "subject", "valid_until", "scope", "supersedes") if k in args}
    claim = (args.get("event") or {}).get("claim") if isinstance(args.get("event"), dict) else None
    if isinstance(claim, dict):
        out.update({k: claim[k] for k in ("key", "kind") if isinstance(claim.get(k), str)})
    return out


class Journal:
    """Append-only JSON Lines record of every MCP tool call, for observers; never read back by the brain.

    One line per call: ``{"ts", "tool", "episode", "ok", "ms", "args", "result"}`` on success, ``"error"`` (the
    tool's error dict, e.g. a veto with its ``item`` and ``reason``) instead of ``"result"`` on failure. The knowledge
    lifecycle tools (``JOURNAL_KNOWLEDGE``) keep a summary only: the claim's ``key`` and ``subject``, the item ``id``
    and the resulting ``state``, never the claim's value or evidence. ``episode`` is
    the call's episode id (from the arguments, or the id an open returns) or null. Tools outside ``JOURNAL_DETAIL``
    keep ``tool``, ``ok``, ``ms`` and an error's ``code`` only. No token or header is ever written. Each line is one
    ``write`` to a file opened with ``O_APPEND``, so several processes (``--url`` sessions) can share a journal.
    With ``source`` (e.g. ``"hook"``), every line also carries ``"source"``, so calls a program makes on the agent's
    behalf can be told from the agent's own."""

    def __init__(self, path, clock=time.time, source=None):
        self.path = path
        self.clock = clock
        self.source = source
        self._broken = False
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)

    def write(self, tool, args, ok, payload, ms):
        if self._broken:
            return
        detail = tool in JOURNAL_DETAIL
        episode = args.get("episode") if isinstance(args.get("episode"), str) else None
        if tool == "brain_open_episode" and ok and isinstance(payload, dict):
            episode = payload.get("id")
        entry = {"ts": self.clock(), "tool": tool, "episode": episode, "ok": ok, "ms": round(ms, 3)}
        if self.source is not None:
            entry["source"] = self.source
        if detail:
            entry["args"] = args
            entry["result" if ok else "error"] = payload
        elif tool in JOURNAL_KNOWLEDGE:
            entry["args"] = _knowledge_summary(args)
            if ok and isinstance(payload, dict):
                entry["result"] = {k: payload[k] for k in ("id", "state", "replayed") if k in payload}
            elif not ok:
                entry["error"] = {"code": payload.get("code", "error") if isinstance(payload, dict) else "error"}
        elif not ok:
            entry["error"] = {"code": payload.get("code", "error") if isinstance(payload, dict) else "error"}
        line = json.dumps(entry, ensure_ascii=False, default=str)
        if len(line.encode("utf-8")) > JOURNAL_LINE_LIMIT:
            key = "result" if ok else "error"
            entry[key] = {"truncated": len(json.dumps(entry.get(key), default=str))}
            line = json.dumps(entry, ensure_ascii=False, default=str)
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, (line + "\n").encode("utf-8"))
            finally:
                os.close(fd)
        except OSError as error:  # observability must never break the agent's tool call
            self._broken = True
            print(f"journal {self.path!r} disabled: {error}", file=sys.stderr, flush=True)


PROFILES = {  # named groups of agent tools for ``--tools``; admin tools follow ``--enable-admin`` alone
    "episodes": ["brain_status", "brain_query", "brain_open_episode", "brain_get_episode", "brain_list_episodes",
                 "brain_advance_episode", "brain_record", "brain_suggest", "brain_commit", "brain_withdraw",
                 "brain_settle", "brain_close_episode"],
    "knowledge": ["brain_observe_knowledge", "brain_resolve_knowledge", "brain_knowledge_feedback"],
    "trust": ["brain_trust_capture", "brain_trust_evidence", "brain_trust_answer", "brain_trust_claim",
              "brain_trust_stats"],
}


def tool_names(spec):
    """The agent tools a ``--tools`` spec names: profile names and tool names, comma separated; None or "all" for
    every agent tool. An unknown name raises ValueError."""
    every = [t["name"] for t in AGENT_TOOLS + TRUST_AGENT_TOOLS]
    if spec is None or spec == "all":
        return every
    names = []
    for part in (spec.split(",") if isinstance(spec, str) else spec):
        part = part.strip()
        if part in PROFILES:
            names += PROFILES[part]
        elif part in every:
            names.append(part)
        else:
            raise ValueError(f"unknown tool or profile {part!r} (profiles: {', '.join(PROFILES)})")
    return [n for n in every if n in set(names)]


class McpServer:
    """JSON-RPC 2.0 MCP server wrapping a ``LocalBackend`` or ``HttpBackend``.

    ``tools`` (a ``--tools`` spec, see ``tool_names``) limits the agent tools offered: fewer, sharper tools are easier
    for a model to choose between. ``notes`` maps a tool name to a sentence the use case appends to its description
    (when the tool should fire in that use case). With a journal, each ``initialize`` writes one line naming the tools
    offered, so a hygiene report can tell a tool offered in many sessions and never used."""

    def __init__(self, backend, enable_admin=False, journal=None, tools=None, notes=None):
        self.backend = backend
        self.enable_admin = bool(enable_admin)
        self.journal = journal  # a ``Journal`` or None
        offered = set(tool_names(tools))
        notes = notes or {}
        agent = [t for t in AGENT_TOOLS + TRUST_AGENT_TOOLS if t["name"] in offered]
        self._tools = [dict(t, description=f"{t['description']} {notes[t['name']]}") if t["name"] in notes else t
                       for t in agent + (list(ADMIN_TOOLS) + TRUST_ADMIN_TOOLS if self.enable_admin else [])]
        self._tool_names = {t["name"] for t in self._tools}

    def handle_message(self, message):
        """Process one JSON-RPC message dict and return a response dict, or None for notifications."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": message.get("id") if isinstance(message, dict) else None,
                    "error": {"code": -32600, "message": "Invalid Request"}}
        method = message.get("method")
        msg_id = message.get("id")
        params = message.get("params") or {}
        if msg_id is None:
            return None
        try:
            result = self._dispatch(method, params)
            return {"jsonrpc": "2.0", "id": msg_id, "result": result}
        except KeyError as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {exc.args[0]}"}}
        except ValueError as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": str(exc)}}

    def _journal(self, tool, args, ok, payload, started):
        if self.journal is not None:
            self.journal.write(tool, args, ok, payload, (time.perf_counter() - started) * 1000)

    def _dispatch(self, method, params):
        if method == "initialize":
            if self.journal is not None:
                self.journal.write("initialize", {}, True, {"tools": [t["name"] for t in self._tools]}, 0.0)
            return {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": f"neurons-mcp ({self.backend.name})", "version": __version__},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self._tools}
        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                raise ValueError("tools/call requires a tool 'name'")
            name = params["name"]
            if name not in self._tool_names:
                raise ValueError(f"unknown or disabled tool {name!r}")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                raise ValueError("tool 'arguments' must be an object")
            started = time.perf_counter()
            try:
                out = self.backend.call(name, arguments)
            except McpToolError as exc:
                err = exc.to_dict()
                self._journal(name, arguments, False, err, started)
                return {
                    "content": [{"type": "text", "text": json.dumps(err, ensure_ascii=False)}],
                    "structuredContent": err,
                    "isError": True,
                }
            except Exception:
                self._journal(name, arguments, False, {"code": "internal"}, started)
                raise
            self._journal(name, arguments, True, out, started)
            return {
                "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                "structuredContent": out,
                "isError": False,
            }
        if method == "resources/list":
            uri = f"neurons://{self.backend.name}/status"
            return {
                "resources": [
                    {"uri": uri, "name": f"{self.backend.name} status", "mimeType": "application/json"},
                ]
            }
        if method == "resources/read":
            uri = params.get("uri") if isinstance(params, dict) else None
            expected = f"neurons://{self.backend.name}/status"
            if uri != expected:
                raise ValueError(f"unknown resource {uri!r}")
            status = self.backend.call("brain_status", {})
            return {
                "contents": [
                    {"uri": expected, "mimeType": "application/json", "text": json.dumps(status, ensure_ascii=False)}
                ]
            }
        raise KeyError(method)

    def serve_stdio(self, instream=None, outstream=None):
        """Serve newline-delimited JSON-RPC 2.0 messages until EOF."""
        inp = instream or sys.stdin
        out = outstream or sys.stdout
        for line in inp:
            text = line.strip()
            if not text:
                continue
            try:
                msg = json.loads(text)
            except ValueError:
                resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            else:
                resp = self.handle_message(msg)
            if resp is not None:
                out.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out.flush()


def main(argv=None, prepare=None, prog="python -m neurons.mcp", description=None, journal_name=None, tools=None,
         notes=None):
    """Run the stdio server. ``prepare(graph)``, when given, runs on a ``--brain`` directory after it is opened and
    before the first message is read: a use case seeds its curated knowledge, constraints and signals there, so an
    agent without admin tools still gets a brain it can suggest from and learn in. It never runs with ``--url``,
    whose brain lives in the server. ``journal_name``, when given, turns the journal on by default for ``--brain``:
    ``<brain>/<journal_name>`` unless ``--journal`` or ``--no-journal`` says otherwise. ``tools`` is the use case's
    default ``--tools`` spec and ``notes`` its per-tool firing notes (see ``McpServer``)."""
    parser = argparse.ArgumentParser(prog=prog, description=description or (__doc__ or "").split("\n\n")[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--brain", help="local brain directory to open directly")
    group.add_argument("--url", help="base URL of a running neurons.server (e.g. http://127.0.0.1:8000)")
    parser.add_argument("--name", help="brain name (default: directory basename, or required with --url)")
    parser.add_argument("--enable-admin", action="store_true", help="expose admin declaration/deletion tools")
    parser.add_argument("--journal", help="append one JSON line per tool call to this file (for observers)")
    parser.add_argument("--no-journal", action="store_true", help="write no journal, even a use case's default")
    parser.add_argument("--tools", default=tools,
                        help=f"agent tools to offer: profiles ({', '.join(PROFILES)}) and tool names, comma separated "
                             f"(default: {tools or 'all'})")
    parser.add_argument("--shared", action="store_true",
                        help="with --brain: open the brain for each call only, so other processes can use it too")
    args = parser.parse_args(argv)
    if args.shared and not args.brain:
        parser.error("--shared needs --brain")
    try:
        tool_names(args.tools)
    except ValueError as error:
        parser.error(str(error))
    serve = dict(enable_admin=args.enable_admin, journal=None, tools=args.tools, notes=notes)
    journal_path = None if args.no_journal else args.journal
    if journal_path is None and not args.no_journal and journal_name and args.brain:
        journal_path = os.path.join(args.brain, journal_name)
    journal = Journal(journal_path) if journal_path else None

    if args.brain and args.shared:
        name = args.name or os.path.basename(os.path.normpath(args.brain))
        backend = SharedBackend(args.brain, name, prepare=prepare)
        try:
            backend.close(backend.open())  # seed now, and fail early on a brain that can't be opened
        except McpToolError as error:
            print(f"{args.brain}: {error}", file=sys.stderr, flush=True)
            raise SystemExit(2) from None
        McpServer(backend, **dict(serve, journal=journal)).serve_stdio()
    elif args.brain:
        name = args.name or os.path.basename(os.path.normpath(args.brain))
        try:
            graph = open_brain(args.brain)
        except BrainLockedError as error:
            print(error, file=sys.stderr, flush=True)
            raise SystemExit(2) from None
        try:
            if prepare is not None:
                prepare(graph)
            server = McpServer(LocalBackend(graph, name=name), **dict(serve, journal=journal))
            server.serve_stdio()
        finally:
            with graph.lock:
                graph.flush_activity()
                if graph.log is not None:
                    graph.log.close()
    else:
        if not args.name:
            parser.error("--name is required when using --url")
        token = os.environ.get(TOKEN_ENV)
        admin_token = os.environ.get(ADMIN_ENV)
        backend = HttpBackend(args.url, args.name, token=token, admin_token=admin_token)
        server = McpServer(backend, **dict(serve, journal=journal))
        server.serve_stdio()


if __name__ == "__main__":
    main()
