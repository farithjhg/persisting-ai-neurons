"""Model Context Protocol (MCP) server for a trained ``neurons`` brain.

Exposes a brain's deterministic graph query engine, episode lifecycle, hard-constraint checks, and Hebbian outcome
learning as MCP tools and resources over JSON-RPC 2.0 (stdio). Standard library only.

Can run either directly against a brain directory (`--brain ./brain`) or as an HTTP client to a running
`neurons.server` (`--url http://127.0.0.1:8000 --name cafe` with `NEURONS_BRAIN_TOKEN`). Admin mutation tools are
disabled by default and enabled only when `--enable-admin` is passed.

Trust tools (`brain_trust_capture`, `brain_trust_evidence`, `brain_trust_answer`, `brain_trust_claim`,
`brain_trust_stats`) are always listed; `brain_trust_declare_key`, `brain_trust_ground_document` and
`brain_trust_admin_evidence` are admin tools. Errors match the HTTP API's content-free codes.
"""

import argparse
import copy
import http.client
import json
import os
import sys
import urllib.parse

from . import __version__
from .episodes import (CONSTRAINT, SIGNAL, AlreadySettled, EpisodeBrain, EpisodeClosed, Vetoed, constraints,
                       declare_constraint, declare_signal, signals)
from .graph import FACT, ProtectedError, ReferencedError
from .knowledge import KnowledgeBrain, KnowledgeError, _dispatch
from .query import query_graph
from .server import ADMIN_ENV, TOKEN_ENV
from .store import BrainLockedError, open_brain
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
            src_where=args.get("src_where"),
            dst_where=args.get("dst_where"),
            record=args.get("record"),
            where=args.get("where"),
        )
        return next(s for s in signals(self.graph) if s["id"] == nid)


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
        "description": "Read the Brain's status, layer node/edge counts, and open episode count.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "brain_query",
        "description": "Deterministically query FACT and LEARNED neurons (nodes, counts, multi-hop paths, or candidate priors) without an LLM.",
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
        "description": "Open a new episode (a conversation, a support case) with masked context.",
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
        "description": "Read an episode's status, records, pending suggestion, and commitments.",
        "inputSchema": {
            "type": "object",
            "properties": {"episode": {"type": "string"}},
            "required": ["episode"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_advance_episode",
        "description": "Advance an episode to the next task in the FACT task graph, lapsing any pending suggestion.",
        "inputSchema": {
            "type": "object",
            "properties": {"episode": {"type": "string"}, "to_task": {"type": "string"}},
            "required": ["episode"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_list_episodes",
        "description": "List episodes filtered by status, kind, or context properties.",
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
        "description": "Record an event or context mention in an episode and re-check open commitments against constraints.",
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
        "description": "Rank candidates (supplied inline or discovered via a deterministic graph query) using prior + learned weights while enforcing hard constraints.",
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
        "description": "Commit to an item in an episode after verifying all enforced constraints.",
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
        "description": "Withdraw a commitment in an open episode.",
        "inputSchema": {
            "type": "object",
            "properties": {"episode": {"type": "string"}, "commitment": {"type": "string"}},
            "required": ["episode", "commitment"],
            "additionalProperties": False,
        },
    },
    {
        "name": "brain_settle",
        "description": "Settle a suggestion as accepted, rejected, or lapsed.",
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
        "description": "Close an episode with an outcome and apply Hebbian learning signals once.",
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
                "on": {"type": "string", "enum": ["accepted", "rejected", "committed", "co_committed", "recorded"]},
                "relation": {"type": "string"},
                "delta": {"type": "number"},
                "src": {"type": "string", "description": "Required by committed and recorded; refused otherwise."},
                "src_where": {"type": "object", "description": "co_committed: prop -> allowed values for a."},
                "dst_where": {"type": "object", "description": "co_committed: prop -> allowed values for b."},
                "record": {"type": "string", "description": "recorded: the record kind (required)."},
                "where": {"type": "object", "description": "recorded: data field -> allowed values."},
            },
            "required": ["id", "on", "relation", "delta"],
            "additionalProperties": False,
        },
    },
]


class McpServer:
    """JSON-RPC 2.0 MCP server wrapping a ``LocalBackend`` or ``HttpBackend``."""

    def __init__(self, backend, enable_admin=False):
        self.backend = backend
        self.enable_admin = bool(enable_admin)
        self._tools = list(AGENT_TOOLS) + TRUST_AGENT_TOOLS + (
            list(ADMIN_TOOLS) + TRUST_ADMIN_TOOLS if self.enable_admin else [])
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

    def _dispatch(self, method, params):
        if method == "initialize":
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
            try:
                out = self.backend.call(name, arguments)
                return {
                    "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                    "structuredContent": out,
                    "isError": False,
                }
            except McpToolError as exc:
                err = exc.to_dict()
                return {
                    "content": [{"type": "text", "text": json.dumps(err, ensure_ascii=False)}],
                    "structuredContent": err,
                    "isError": True,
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


def main(argv=None, prepare=None, prog="python -m neurons.mcp", description=None):
    """Run the stdio server. ``--pack FILE`` (repeatable, with ``--brain`` only) loads packs into the brain after it
    is opened, through the admin routes' validation (see ``neurons.pack.apply``), before ``prepare`` and before the
    first message; a refusal prints one JSON line to stderr and exits 1 (refused) or 2. ``prepare(graph)``, when
    given, runs on a ``--brain`` directory after it is opened and before the first message is read: a use case seeds
    its curated knowledge, constraints and signals there, so an agent without admin tools still gets a brain it can
    suggest from and learn in. It never runs with ``--url``, whose brain lives in the server."""
    parser = argparse.ArgumentParser(prog=prog, description=description or (__doc__ or "").split("\n\n")[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--brain", help="local brain directory to open directly")
    group.add_argument("--url", help="base URL of a running neurons.server (e.g. http://127.0.0.1:8000)")
    parser.add_argument("--name", help="brain name (default: directory basename, or required with --url)")
    parser.add_argument("--enable-admin", action="store_true", help="expose admin declaration/deletion tools")
    parser.add_argument("--pack", action="append", metavar="FILE",
                        help="with --brain: a pack to load before serving (repeatable, loaded in the order given)")
    parser.add_argument("--adopt", action="store_true", help="let --pack take over declarations no pack owns")
    parser.add_argument("--allow-rule-changes", action="store_true",
                        help="let --pack change or remove enforced constraints, catalogues or the learn policy")
    args = parser.parse_args(argv)
    if args.pack and args.url:
        parser.error("--pack needs --brain: a server's packs are loaded into the server")
    if (args.adopt or args.allow_rule_changes) and not args.pack:
        parser.error("--adopt and --allow-rule-changes apply to --pack")

    if args.brain:
        name = args.name or os.path.basename(os.path.normpath(args.brain))
        try:
            graph = open_brain(args.brain)
        except BrainLockedError as error:
            print(error, file=sys.stderr, flush=True)
            raise SystemExit(2) from None
        try:
            if args.pack:
                from .pack import PackError, apply_files, report

                try:
                    for result in apply_files(graph, args.pack, name, adopt=args.adopt,
                                              allow_rule_changes=args.allow_rule_changes):
                        print(json.dumps({"pack": result["pack"], "version": result["version"],
                                          "steps": len(result["steps"]),
                                          **({"warnings": result["warnings"]} if result.get("warnings") else {})},
                                         ensure_ascii=False), file=sys.stderr, flush=True)
                except PackError as exc:
                    raise SystemExit(report(exc)) from None
            if prepare is not None:
                prepare(graph)
            server = McpServer(LocalBackend(graph, name=name), enable_admin=args.enable_admin)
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
        server = McpServer(backend, enable_admin=args.enable_admin)
        server.serve_stdio()


if __name__ == "__main__":
    main()
