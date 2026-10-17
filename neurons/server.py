"""The HTTP episode API: a thin wrapper over ``EpisodeBrain`` for clients in other processes and languages.

One brain per process, named at start. Every route lives under ``/v1`` and requires ``Authorization: Bearer
<token>``, the health route included; the token comes from the ``NEURONS_BRAIN_TOKEN`` environment variable only, and
without one every route answers 403. Errors are ``{"error": "...", "code": "..."}``. Each request writes one JSON line
to the ``neurons.server`` logger (brain, episode, op, status, ms, replayed), never a body, data or token.

The wrapper adds no behaviour the library lacks: it authenticates, validates, maps errors to status codes and logs.

Run:  NEURONS_BRAIN_TOKEN=... python -m neurons.server --brain ./brain [--name cafe] [--host 127.0.0.1] [--port 8000]

Plain HTTP, bound to 127.0.0.1 by default: anything beyond one machine puts a TLS terminator in front.
"""

import argparse
import json
import logging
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
from .episodes import EpisodeBrain
from .store import open_brain

TOKEN_ENV = "NEURONS_BRAIN_TOKEN"

log = logging.getLogger("neurons.server")


class ApiError(Exception):
    def __init__(self, status, code, message, **extra):
        super().__init__(message)
        self.status = status
        self.code = code
        self.extra = extra


def _not_found(what="not found"):
    return ApiError(404, "not_found", what)


class BrainServer(ThreadingHTTPServer):
    """Handler threads are joined on ``server_close``, so a shutdown finishes the requests in flight."""

    daemon_threads = False
    block_on_close = True


class Api:
    """The routes over one brain: ``op_<name>(request, *path_segments)`` returns (status, payload) or raises ``ApiError``."""

    def __init__(self, graph, name, lock_timeout):
        self.graph = graph
        self.episodes = EpisodeBrain(graph)
        self.name = name
        self.lock_timeout = lock_timeout
        # (method, pattern, op); groups after the brain name are URL-decoded path segments.
        self.routes = [
            ("GET", r"/v1/health", "health"),
            ("GET", r"/v1/brains/([^/]+)", "brain"),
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

    def op_health(self, request):
        return 200, {"ok": True}

    def op_brain(self, request):
        with self.graph.lock:
            stats = self.graph.stats()
            open_episodes = len(self.episodes.episodes(status="open"))
        return 200, {"brain": self.name, "version": __version__, "stats": stats, "open_episodes": open_episodes}


def make_handler(api, token):
    expected = f"Bearer {token}".encode() if token else None

    class Handler(BaseHTTPRequestHandler):
        server_version = f"neurons/{__version__}"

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
            self.wfile.write(body)

        def _authorize(self):
            if expected is None:
                raise ApiError(403, "forbidden", f"the episode API is disabled: set {TOKEN_ENV} for the server")
            given = (self.headers.get("Authorization") or "").encode("latin-1")  # http.server decodes as latin-1
            if not secrets.compare_digest(given, expected):
                raise ApiError(401, "unauthorized", "missing or wrong brain token")

        def _respond(self, method, line):
            """(status, payload) for this request; never raises. Fills ``line`` with what the log needs."""
            path = urllib.parse.urlsplit(self.path).path
            try:
                try:
                    op, args = api.route(method, path)
                    unrouted = None
                    line.update(op=op, brain=None if op == "health" else api.name)
                except ApiError as exc:
                    unrouted = exc
                self._authorize()  # before the 404, so a caller without the token learns nothing about routes
                if unrouted is not None:
                    raise unrouted
                return getattr(api, f"op_{op}")(self, *args)
            except ApiError as exc:
                return exc.status, {"error": str(exc), "code": exc.code, **exc.extra}
            except Exception:
                log.exception("internal error in %s", line["op"])
                return 500, {"error": "internal error", "code": "internal"}

        def _handle(self, method):
            started = time.monotonic()
            line = {"brain": None, "episode": None, "op": None, "replayed": False}
            status, payload = self._respond(method, line)
            # Logged before the response goes out, so a client that has its answer can rely on the line existing.
            line.update(status=status, ms=round((time.monotonic() - started) * 1000, 3))
            log.info(json.dumps(line, sort_keys=True))
            self._send(status, payload)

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

    return Handler


def _valid_token(token):
    """None or empty (the API disabled), or printable ASCII without surrounding spaces, so it survives a header."""
    return not token or (token.isascii() and token.isprintable() and token.strip() == token)


def make_server(graph, token, name, host="127.0.0.1", port=0, lock_timeout=2.0):
    """A server for ``graph`` under ``/v1/brains/<name>``, not yet serving: call ``serve_forever``. ``token`` None or
    empty disables every route (403); a token must be printable ASCII. On stopping, call ``shutdown`` then
    ``server_close``, then close the brain."""
    if not _valid_token(token):
        raise ValueError("the brain token must be printable ASCII without surrounding spaces")
    return BrainServer((host, port), make_handler(Api(graph, name, lock_timeout), token))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m neurons.server", description=__doc__.split("\n\n")[0],
                                     epilog=f"The brain token comes from the {TOKEN_ENV} environment variable.")
    parser.add_argument("--brain", required=True, help="the brain directory (snapshot.json, events.jsonl)")
    parser.add_argument("--name", help="the brain's name in the URL (default: the directory's base name)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000, help="0 picks a free port")
    parser.add_argument("--lock-timeout", type=float, default=2.0,
                        help="seconds to wait for the brain before answering 503")
    args = parser.parse_args(argv)
    name = args.name or os.path.basename(os.path.normpath(args.brain))
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        parser.error(f"brain name {name!r}: use letters, digits, '.', '_' or '-' (pass --name)")

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    token = os.environ.get(TOKEN_ENV) or None
    if token is None:
        print(f"{TOKEN_ENV} is not set: every route answers 403", file=sys.stderr, flush=True)

    if not _valid_token(token):
        parser.error(f"{TOKEN_ENV} must be printable ASCII without surrounding spaces")

    graph = open_brain(args.brain)
    try:
        server = make_server(graph, token, name, host=args.host, port=args.port, lock_timeout=args.lock_timeout)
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
