"""Model Context Protocol (MCP) server for the Virtual Waiter's consult capability.

Exposes the model-free consult layer (``examples.waiter_brain.consult.ConsultSession``) as MCP
tools over JSON-RPC 2.0 (stdio), mirroring ``neurons.mcp.McpServer``. Standard library
only; the resolver the layer asks on a MISS is injected by the host, so the core stays
model-free (``consult.py`` / ``waiter.py`` are never imported for a model call here).

Two tools, returning the same JSON shapes as the HTTP ``/consult`` routes (both go
through ``examples.waiter_brain.consult_api``):

- ``waiter_consult`` {visit_id?, message, table?} -> the Consult result (HIT costs 0 LLM;
  a novel question MISSes and costs 1; an allergen turn is always a HIT with 0 LLM).
- ``waiter_consult_metrics`` -> aggregate + per-visit metrics for the falling-LLM trend.
- ``waiter_consult_learn`` {learn_key, answer} -> keep the host's answer to a learnable MISS.
- ``waiter_consult_outcome`` {learn_key, event_id, verdict, source} -> report whether a learned answer was right.

Run:  python -m examples.waiter_brain.mcp [--menu docs/brunchit-waiter-menu.json] [--consult-model claude-haiku-5-5]
      python -m examples.waiter_brain.mcp --url https://<deployed brain>   # the same tools against a running consult server

Both need the consult token (``--consult-token`` or ``WAITER_CONSULT_TOKEN``).
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from .answer_memory import OutcomeConflict
from .consult import LearnRefused
from .consult_api import CONSULT_TOKEN_ENV, consult_learn, consult_metrics, consult_outcome, consult_turn
from .waiter import VisitClosed

PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "waiter_consult",
        "description": ("Run one customer turn through the model-free consult layer. Returns the Consult "
                        "verdict: HIT (answered from FACT/LEARNED behind the allergen guard, 0 LLM) or MISS "
                        "(resolved by the injected host resolver, 1 LLM, with a dish-scoped context slice). "
                        "Allergen and live-state turns never pay an LLM call. Opens a visit when visit_id is omitted."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "visit_id": {"type": "string"},
                "message": {"type": "string"},
                "table": {"type": "string"},
                "language": {"type": "string"},
                "resolve": {"type": "boolean"},
            },
            "required": ["message"],
            "additionalProperties": False,
        },
    },
    {
        "name": "waiter_consult_metrics",
        "description": ("Read the consult metrics: total_llm_calls, hit_rate, avg_llm_calls_per_visit, "
                        "visits_seen, allergen_llm_calls (always 0), and per_visit llm_calls."),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "waiter_consult_learn",
        "description": ("Hand back the host's answer to a learnable MISS (the learn_key the consult turn returned). "
                        "The next guest asking the same question is answered from memory: a HIT, 0 LLM. Refused for "
                        "allergen claims and personal data."),
        "inputSchema": {
            "type": "object",
            "properties": {"learn_key": {"type": "string"}, "answer": {"type": "string"}},
            "required": ["learn_key", "answer"],
            "additionalProperties": False,
        },
    },
    {
        "name": "waiter_consult_outcome",
        "description": ("Report whether a learned answer was right, by the learn_key it was learned under. verdict is "
                        "confirmed or wrong; source is guest, staff or audit; event_id makes the report idempotent. "
                        "A staff correction, more wrongs than confirmations, or two wrongs within 30 days withdraw "
                        "the answer: the next ask is a learnable MISS again."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "learn_key": {"type": "string"},
                "event_id": {"type": "string"},
                "verdict": {"type": "string", "enum": ["confirmed", "wrong"]},
                "source": {"type": "string", "enum": ["guest", "staff", "audit"]},
            },
            "required": ["learn_key", "event_id", "verdict", "source"],
            "additionalProperties": False,
        },
    },
]


class McpToolError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code

    def to_dict(self):
        return {"error": str(self), "code": self.code}


class ConsultBackend:
    """In-process backend over an injected :class:`~examples.waiter_brain.consult.ConsultSession`."""

    def __init__(self, session, name="waiter"):
        self.session = session
        self.name = name

    def call(self, tool, args):
        args = args or {}
        try:
            if tool == "waiter_consult":
                return consult_turn(self.session, args.get("message"), args.get("visit_id"),
                                    args.get("table", "consult"), args.get("language", "en"),
                                    args.get("resolve", True))
            if tool == "waiter_consult_metrics":
                return consult_metrics(self.session)
            if tool == "waiter_consult_learn":
                try:
                    return consult_learn(self.session, args.get("learn_key"), args.get("answer"))
                except KeyError:
                    raise McpToolError("conflict", "unknown or already learned learn_key") from None
                except LearnRefused as exc:
                    raise McpToolError("refused", f"{exc.code}: {exc}") from None
            if tool == "waiter_consult_outcome":
                try:
                    return consult_outcome(self.session, args.get("learn_key"), args.get("event_id"),
                                           args.get("verdict"), args.get("source"))
                except KeyError:
                    raise McpToolError("not_found", "no live learned answer under this learn_key") from None
                except OutcomeConflict as exc:
                    raise McpToolError("conflict", str(exc)) from None
            raise McpToolError("not_found", f"unknown tool {tool!r}")
        except KeyError as exc:
            raise McpToolError("not_found", f"unknown visit {exc.args[0]!r}") from None
        except VisitClosed as exc:
            raise McpToolError("visit_closed", str(exc)) from None
        except ValueError as exc:
            raise McpToolError("bad_request", str(exc)) from None


class HttpConsultBackend:
    """The same tools against a running consult server (``waiter_brain.server`` behind ``--url``), over its HTTP
    ``/consult`` routes with the consult token, so an MCP client can drive a deployed brain. Results are the server's
    JSON unchanged; its error statuses map onto the in-process backend's codes."""

    ROUTES = {"waiter_consult": ("POST", "/consult"), "waiter_consult_metrics": ("GET", "/consult/metrics"),
              "waiter_consult_learn": ("POST", "/consult/learn"),
              "waiter_consult_outcome": ("POST", "/consult/outcome")}
    CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 409: "conflict",
             422: "refused"}

    def __init__(self, url, token, timeout=30.0):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.path not in ("", "/") \
                or parsed.query or parsed.fragment or parsed.username or parsed.password:
            raise ValueError("--url must be an http(s) origin such as https://brain.example.com")
        self.url = f"{parsed.scheme}://{parsed.netloc}"
        self.name = parsed.netloc
        self.token = token
        self.timeout = timeout

    def call(self, tool, args):
        if tool not in self.ROUTES:
            raise McpToolError("not_found", f"unknown tool {tool!r}")
        method, path = self.ROUTES[tool]
        body = json.dumps(args or {}).encode("utf-8") if method == "POST" else None
        request = urllib.request.Request(self.url + path, data=body, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read().decode("utf-8")).get("error")
            except (ValueError, AttributeError):
                detail = None
            # The server answers a closed visit with 409 too: keep the in-process backend's code for it.
            code = "visit_closed" if exc.code == 409 and tool == "waiter_consult" else self.CODES.get(exc.code, "upstream")
            raise McpToolError(code, detail or f"HTTP {exc.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise McpToolError("unreachable", f"consult server unreachable: {getattr(exc, 'reason', exc)}") from None


class WaiterMcpServer:
    """JSON-RPC 2.0 MCP server wrapping a :class:`ConsultBackend`.

    The stdio transport carries no per-request Authorization header, so the consult
    tools are gated at construction behind an explicit scoped credential, mirroring how
    ``neurons.mcp`` gates its admin tools behind ``--enable-admin``. The host must supply
    the dedicated consult token (``WAITER_CONSULT_TOKEN`` / ``--consult-token``); without
    it the consult tools are neither listed nor callable (every ``tools/call`` is
    refused). Reusing the staff or admin credential here is a boundary violation and is
    not accepted.
    """

    def __init__(self, backend, consult_token=None):
        self.backend = backend
        self.enabled = bool(consult_token)
        self._tools = list(TOOLS) if self.enabled else []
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
            return {"jsonrpc": "2.0", "id": msg_id, "result": self._dispatch(method, params)}
        except KeyError as exc:
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32601, "message": f"Method not found: {exc.args[0]}"}}
        except ValueError as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": str(exc)}}

    def _dispatch(self, method, params):
        if method == "initialize":
            return {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": f"waiter-mcp ({self.backend.name})", "version": "1"},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self._tools}
        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                raise ValueError("tools/call requires a tool 'name'")
            name = params["name"]
            if not self.enabled:
                raise ValueError("consult tools are disabled: supply the scoped consult credential")
            if name not in self._tool_names:
                raise ValueError(f"unknown tool {name!r}")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                raise ValueError("tool 'arguments' must be an object")
            try:
                out = self.backend.call(name, arguments)
                return {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                        "structuredContent": out, "isError": False}
            except McpToolError as exc:
                err = exc.to_dict()
                return {"content": [{"type": "text", "text": json.dumps(err, ensure_ascii=False)}],
                        "structuredContent": err, "isError": True}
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


def _default_menu_path():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(os.path.dirname(here)), "docs", "brunchit-waiter-menu.json")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m examples.waiter_brain.mcp",
                                     description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--menu", default=os.environ.get("WAITER_MENU"),
                        help="Brunchit menu JSON (default: docs/brunchit-waiter-menu.json)")
    parser.add_argument("--consult-model", default=os.environ.get("WAITER_CONSULT_MODEL", "claude-haiku-5-5"),
                        help="model id the resolver asks on a MISS (or set WAITER_CONSULT_MODEL)")
    parser.add_argument("--consult-token", default=os.environ.get(CONSULT_TOKEN_ENV),
                        help=f"scoped consult credential that enables the consult tools (or set {CONSULT_TOKEN_ENV}); "
                             "without it the tools are neither listed nor callable")
    parser.add_argument("--url", default=os.environ.get("WAITER_CONSULT_URL"),
                        help="drive a running consult server (its origin, e.g. a deployed brain) instead of an "
                             "in-process session; the consult token is sent to it (or set WAITER_CONSULT_URL)")
    args = parser.parse_args(argv)

    if not args.consult_token:
        parser.error(f"a scoped consult credential is required: pass --consult-token or set {CONSULT_TOKEN_ENV}")

    if args.url:
        try:
            backend = HttpConsultBackend(args.url, args.consult_token)
        except ValueError as exc:
            parser.error(str(exc))
        WaiterMcpServer(backend, consult_token=args.consult_token).serve_stdio()
        return

    from .consult import brunchit_consult
    from .server import make_anthropic_resolver

    session = brunchit_consult(args.menu or _default_menu_path(),
                               resolver=make_anthropic_resolver(args.consult_model))
    WaiterMcpServer(ConsultBackend(session), consult_token=args.consult_token).serve_stdio()


if __name__ == "__main__":
    main()
