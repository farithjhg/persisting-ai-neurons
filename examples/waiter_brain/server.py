"""Minimal JSON HTTP API (standard library; only the optional LLM layer needs the Anthropic SDK).

GET  /t/<token>                                  -> QR code scanned: seat the guest (or join the table)
POST /visits                 {"table": "4"}      -> open a visit, waiter greets
POST /visits/<id>/messages   {"text": "..."}     -> customer speaks, waiter replies
GET  /visits/<id>/messages?after=<turn>          -> new messages, including the waiter's proactive ones
GET  /visits                                     -> open visits
GET  /visits/<id>                                -> state, transcript, bill
GET  /brain                                      -> graph stats + learned synapses
GET/POST /staff/...                              -> kitchen tickets and alerts, staff token (see staff.py)

A background service loop lets the waiter act on its own (see proactive.py), and the
memory orchestrator runs periodically (see orchestrator.py). Staff manage the brain
through the token-protected admin API (see admin.py).

Run:  python -m examples.waiter_brain.server --brain ./brain --port 8000            # Claude understands customers
      python -m examples.waiter_brain.server --brain ./brain --port 8000 --nlu rules  # offline keyword matcher
"""

import argparse
import json
import logging
import os
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import admin, consult_api, staff
from .answer_memory import OutcomeConflict
from .consolidation import learned_synapses
from .consult import LearnRefused
from .consult_api import (consult_answers, consult_forget, consult_learn, consult_metrics, consult_outcome,
                          consult_turn)
from .orchestrator import Orchestrator
from .proactive import tick_all
from .restaurant import TABLES, qr_payload
from .store import open_brain
from .waiter import UnknownTable, VisitClosed, Waiter


def make_handler(waiter, admin_token=None, orchestrator=None, staff_token=None, consult=None,
                 consult_token=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, payload):
            body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("body must be a JSON object")
            return data

        def _admin(self, method):
            try:
                admin.authorized(self.headers, admin_token)
                body = self._body() if method in ("POST", "PATCH") else {}
                code, payload = admin.handle(method, self.path, body, waiter, orchestrator)
            except admin.ApiError as exc:
                code, payload = exc.code, {"error": str(exc)}
            except ValueError as exc:  # malformed JSON body
                code, payload = 400, {"error": str(exc)}
            return self._send(code, payload)

        def _staff(self, method):
            try:
                staff.authorized(self.headers, staff_token)
                code, payload = staff.handle(method, self.path, waiter)
            except admin.ApiError as exc:
                code, payload = exc.code, {"error": str(exc)}
            return self._send(code, payload)

        def _consult(self, method):
            # Consult is the Brain-as-a-service integration edge: its OWN scoped token,
            # not the staff (kitchen) or admin credential. The resolver is injected.
            try:
                consult_api.authorized(self.headers, consult_token)
                if consult is None:
                    return self._send(404, {"error": "consult disabled: no session configured"})
                if method == "GET":
                    if self.path == "/consult/answers":
                        return self._send(200, consult_answers(consult))
                    return self._send(200, consult_metrics(consult))
                body = self._body()
                if self.path == "/consult/learn":
                    try:
                        code, payload = 201, consult_learn(consult, body.get("learn_key"), body.get("answer"))
                    except KeyError:
                        code, payload = 409, {"error": "unknown or already learned learn_key"}
                    except LearnRefused as exc:
                        code, payload = 422, {"error": str(exc), "refused": exc.code}
                    return self._send(code, payload)
                if self.path == "/consult/outcome":
                    try:
                        payload = consult_outcome(consult, body.get("learn_key"), body.get("event_id"),
                                                  body.get("verdict"), body.get("source"))
                    except KeyError:
                        return self._send(404, {"error": "no live learned answer under this learn_key"})
                    except OutcomeConflict as exc:
                        return self._send(409, {"error": str(exc)})
                    return self._send(200, payload)
                if self.path == "/consult/forget":
                    return self._send(200, consult_forget(consult, body.get("learn_key")))
                code, payload = 200, consult_turn(consult, body.get("message"), body.get("visit_id"),
                                                  body.get("table", "consult"), body.get("language", "en"),
                                                  body.get("resolve", True))
            except admin.ApiError as exc:          # staff auth: 403 disabled, 401 wrong
                code, payload = exc.code, {"error": str(exc)}
            except KeyError:                        # unknown visit id
                code, payload = 404, {"error": "unknown visit"}
            except VisitClosed:
                code, payload = 409, {"error": "visit already closed"}
            except ValueError as exc:               # blank message or malformed JSON body
                code, payload = 400, {"error": str(exc)}
            return self._send(code, payload)

        def do_PATCH(self):
            if self.path.startswith("/admin/"):
                return self._admin("PATCH")
            self._send(404, {"error": "not found"})

        def do_DELETE(self):
            if self.path.startswith("/admin/"):
                return self._admin("DELETE")
            self._send(404, {"error": "not found"})

        def do_GET(self):
            if self.path.startswith("/admin/"):
                return self._admin("GET")
            if self.path.startswith("/staff/"):
                return self._staff("GET")
            if self.path in ("/consult/metrics", "/consult/answers"):
                return self._consult("GET")
            url = urllib.parse.urlparse(self.path)
            m = re.fullmatch(r"/t/([\w-]+)", url.path)
            if m:
                try:
                    r = waiter.scan(m.group(1))
                except UnknownTable:
                    return self._send(404, {"error": "unknown table"})
                return self._send(200, r.__dict__)
            m = re.fullmatch(r"/visits/([\w:]+)/messages", url.path)
            if m:
                if waiter.g.node(m.group(1)) is None:
                    return self._send(404, {"error": "unknown visit"})
                after = urllib.parse.parse_qs(url.query).get("after", ["0"])[0]
                if not after.isdigit():
                    return self._send(400, {"error": "'after' must be a turn number"})
                return self._send(200, {"messages": waiter.messages_after(m.group(1), int(after))})
            if self.path == "/visits":
                return self._send(200, {"open": waiter.open_visits()})
            if self.path == "/brain":
                return self._send(200, {"stats": waiter.g.stats(),
                                        "understanding": waiter.understanding_stats(),
                                        "learned": [list(s) for s in learned_synapses(waiter.g)]})
            m = re.fullmatch(r"/visits/([\w:]+)", self.path)
            if m:
                v = waiter.g.node(m.group(1))
                if v is None or v.type != "visit":
                    return self._send(404, {"error": "unknown visit"})
                return self._send(200, {"visit": v.id, **v.props,
                                        "transcript": waiter.transcript(v.id), "bill": waiter.bill(v.id)})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path.startswith("/admin/"):
                return self._admin("POST")
            if self.path.startswith("/staff/"):
                return self._staff("POST")
            if self.path in ("/consult", "/consult/learn", "/consult/forget", "/consult/outcome"):
                return self._consult("POST")
            try:
                body = self._body()
            except ValueError as exc:  # JSONDecodeError is a ValueError
                return self._send(400, {"error": str(exc)})
            if self.path == "/visits":
                r = waiter.open_visit(body.get("table", "?"))
                return self._send(201, r.__dict__)
            m = re.fullmatch(r"/visits/([\w:]+)/messages", self.path)
            if m:
                text = body.get("text")
                if not isinstance(text, str) or not text.strip():
                    return self._send(400, {"error": "'text' is required"})
                try:
                    return self._send(200, waiter.handle(m.group(1), text).__dict__)
                except KeyError:
                    return self._send(404, {"error": "unknown visit"})
                except VisitClosed:
                    return self._send(409, {"error": "visit already closed"})
            self._send(404, {"error": "not found"})

    return Handler


def serve(waiter, host="127.0.0.1", port=8000, admin_token=None, orchestrator=None, staff_token=None,
          consult=None, consult_token=None):
    return ThreadingHTTPServer((host, port),
                               make_handler(waiter, admin_token, orchestrator, staff_token, consult,
                                            consult_token))


def start_orchestrator_loop(orchestrator, every=600.0):
    """The brain's sleep cycles: memory housekeeping every ``every`` seconds."""
    stop = threading.Event()

    def loop():
        while not stop.wait(every):
            try:
                orchestrator.cycle()
            except Exception:
                logging.exception("orchestrator cycle failed")

    threading.Thread(target=loop, daemon=True, name="orchestrator").start()
    return stop


def start_service_loop(waiter, every=1.0):
    """The waiter walks the floor: every ``every`` seconds it looks at each open table."""
    stop = threading.Event()

    def loop():
        while not stop.wait(every):
            try:
                tick_all(waiter)
            except Exception:  # one bad table must not stop service for the others
                logging.exception("proactive tick failed")

    threading.Thread(target=loop, daemon=True, name="service-loop").start()
    return stop


class ScaledClock:
    """Simulations only: ``speed`` minutes of restaurant time pass per real minute."""

    def __init__(self, speed):
        self.speed, self.t0 = speed, time.time()

    def __call__(self):
        return self.t0 + (time.time() - self.t0) * self.speed


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Virtual waiter API")
    ap.add_argument("--brain", default="brain", help="directory holding the brain's event log")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--speed", type=float, default=1.0,
                    help="simulations only: compress time (60 = one restaurant minute per real second)")
    ap.add_argument("--print-qr", action="store_true", help="print each table's QR payload (staff console)")
    ap.add_argument("--admin-token", default=os.environ.get("WAITER_ADMIN_TOKEN"),
                    help="enables the admin API (or set WAITER_ADMIN_TOKEN)")
    ap.add_argument("--staff-token", default=os.environ.get("WAITER_STAFF_TOKEN"),
                    help="enables the staff API: kitchen tickets and alerts (or set WAITER_STAFF_TOKEN)")
    ap.add_argument("--consult-token", default=os.environ.get(consult_api.CONSULT_TOKEN_ENV),
                    help="enables the consult edge (POST /consult, GET /consult/metrics) with its own scoped "
                         f"token, separate from the staff and admin tokens (or set {consult_api.CONSULT_TOKEN_ENV})")
    ap.add_argument("--cycle-every", type=float, default=600.0, help="seconds between orchestrator cycles")
    ap.add_argument("--nlu", choices=["llm", "rules"], default="llm",
                    help="llm: Claude understands customers (falls back to rules on errors); rules: offline only")
    ap.add_argument("--consult-model", default=os.environ.get("WAITER_CONSULT_MODEL", "claude-haiku-5-5"),
                    help="model id the consult resolver asks on a MISS (or set WAITER_CONSULT_MODEL)")
    ap.add_argument("--consult-answers", default=os.environ.get("WAITER_CONSULT_ANSWERS"),
                    help="JSONL file that keeps answers learned from the host across restarts "
                         "(or set WAITER_CONSULT_ANSWERS; in memory when omitted)")
    ap.add_argument("--menu", default=os.environ.get("WAITER_MENU"),
                    help="Brunchit menu JSON for the consult session (default: docs/brunchit-waiter-menu.json)")
    return ap.parse_args(argv)


def _default_menu_path():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(os.path.dirname(here)), "docs", "brunchit-waiter-menu.json")


def make_anthropic_resolver(model):
    """Wrap an Anthropic Messages call as the host resolver the consult layer asks on a MISS.

    Receives ``{"question", "context_slice"}`` and returns the answer text. The client
    sends the ANTHROPIC_WORKSPACE_ID header via ``llm.make_client`` as the rest of the
    LLM layer does. Importing the SDK here keeps the model-free core untouched. The
    client is built lazily on the first MISS so missing credentials surface as a
    resolver-call failure (which the counting fallback catches) rather than a crash at
    startup.
    """
    import json as _json

    from .llm import make_client

    system = ("You are a restaurant's virtual waiter answering one guest question from the "
              "compact menu context you are given. Answer briefly and only from that context; "
              "never guess an allergen. When a dish's allergen_data is \"unknown\", its allergens "
              "are not known: never say it has no allergens, and tell the guest to ask the staff. "
              "Reply with the answer text only.")
    client = {}

    def resolver(request):
        if "c" not in client:
            client["c"] = make_client()
        content = (f"Question: {request['question']}\n\n"
                   f"Menu context (JSON):\n{_json.dumps(request['context_slice'], ensure_ascii=False)}")
        response = client["c"].messages.create(
            model=model, max_tokens=512,
            system=system, messages=[{"role": "user", "content": content}])
        return next((b.text for b in response.content if getattr(b, "type", None) == "text"), "")

    return resolver


def _counting_fallback(request):
    """A deterministic, model-free answer for a MISS when the live model is unavailable.

    This mirrors the counting-fake resolver the consult tests use: it never calls a
    network or a model, so the HIT/MISS/metrics story still renders (the turn still
    counts as a MISS, +1 LLM, from the consult layer's point of view). It answers only
    from the compressed context slice the consult layer already built, naming the dish
    and its known allergens so the reply stays grounded.
    """
    items = (request.get("context_slice") or {}).get("items") or []
    if items:
        it = items[0]
        allergens = it.get("allergens") or []
        if allergens:
            allergen_note = f" Contiene: {', '.join(allergens)}."
        elif it.get("allergen_data") == "unknown":  # missing data is never "no allergens"
            allergen_note = (" No tengo información de sus ingredientes; "
                             "consulta los alérgenos con el personal, por favor.")
        else:
            allergen_note = " No consta ningún alérgeno registrado."
        desc = it.get("description") or ""
        return (f"{it.get('name', 'Ese plato')}: {desc}{allergen_note}").strip()
    return "No tengo ese dato ahora mismo; pregunta al personal, por favor."


def make_consult_resolver(model):
    """The consult MISS resolver with a logged counting fallback.

    Prefer the real Anthropic model; on ANY failure (missing key, quota, network, SDK
    import) log one clear line and resolve the MISS with the deterministic counting
    fallback, so the demo's HIT/MISS/metrics story keeps rendering even without live
    credentials. The badge still shows MISS: only the resolution source changes.
    """
    real = make_anthropic_resolver(model)
    state = {"degraded": False}

    def resolver(request):
        if state["degraded"]:
            return _counting_fallback(request)
        try:
            return real(request)
        except Exception as exc:  # missing key / quota / network / SDK import
            state["degraded"] = True
            logging.warning("[consult] live model unavailable, using counting fallback: %s", exc)
            return _counting_fallback(request)

    return resolver


def main():
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))  # before parse_args: .env may also hold WAITER_ADMIN_TOKEN / WAITER_STAFF_TOKEN
    args = parse_args()
    logging.basicConfig(level=logging.INFO)
    clock = ScaledClock(args.speed) if args.speed != 1.0 else time.time
    waiter = Waiter(open_brain(args.brain, clock=clock))
    if args.nlu == "llm":
        try:
            from .llm import LLMUnderstander
            waiter.nlu = LLMUnderstander(waiter.g)
        except ImportError:
            raise SystemExit("The LLM layer needs the Anthropic SDK: pip install -r requirements.txt "
                             "(or run with --nlu rules)")
    orchestrator = Orchestrator(waiter)
    # The consult edge is the Brain-as-a-service surface: build it whenever its scoped
    # token is set, independent of the floor waiter's --nlu mode. Its own session uses
    # the offline rule-based understander (no LLM per turn) and only pays the resolver
    # on a MISS answer, where make_consult_resolver prefers the real model and logs a
    # counting fallback when live credentials are unavailable.
    consult = None
    if args.consult_token:
        from .answer_memory import AnswerMemory
        from .consult import brunchit_consult
        consult = brunchit_consult(args.menu or _default_menu_path(),
                                   resolver=make_consult_resolver(args.consult_model),
                                   answers=AnswerMemory(args.consult_answers))
    server = serve(waiter, args.host, args.port, admin_token=args.admin_token, orchestrator=orchestrator,
                   staff_token=args.staff_token, consult=consult, consult_token=args.consult_token)
    start_service_loop(waiter)
    start_orchestrator_loop(orchestrator, args.cycle_every)
    if args.print_qr:
        base = f"http://{args.host}:{server.server_address[1]}"
        for n in TABLES:
            print(f"table {n:>2}: {qr_payload(waiter.g, n, base)}")
    print(f"Virtual waiter listening on http://{args.host}:{server.server_address[1]} "
          f"(brain: {args.brain}, understanding: {args.nlu})")
    server.serve_forever()


if __name__ == "__main__":
    main()
