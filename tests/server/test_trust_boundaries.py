"""Trust evidence boundaries over HTTP and MCP (finding 1) and signed reports.

The server is built with every credential the contract defines. On a server that does not know a keyword yet, the
keyword is left out, so these tests fail on their assertions (the defect) rather than in setUp.
"""

import contextlib
import hashlib
import hmac
import http.client
import inspect
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import unittest.mock

from neurons import open_brain
from neurons.mcp import HttpBackend, LocalBackend, McpToolError
from neurons import server as server_module
from neurons.server import make_server
from neurons.graph import FACT

TOKEN, ADMIN, CONNECTOR, VERIFIER = "tb-brain-1", "tb-admin-2", "tb-connector-3", "tb-verifier-4"
KEY = b"tb-report-key-0123456789abcdef-0123456789"
OTHER_KEY = b"tb-other-key-0123456789abcdef-0123456789"
NAME, DAY = "cafe", 86400.0
P = f"/v1/brains/{NAME}"
QUOTE = "For x equal to blue the answer is 7."


def _sign(key, method, path, stamp, request_id, raw):
    return "v1=" + hmac.new(key, f"{method}\n{path}\n{stamp}\n{request_id}\n".encode() + raw,
                            hashlib.sha256).hexdigest()


class Served:
    """A disposable brain behind a server with the brain, admin, connector and verifier tokens and a report key."""

    def __init__(self, report_key=KEY, connector=CONNECTOR, verifier=VERIFIER, clock=None):
        self.dir = tempfile.mkdtemp(prefix="neurons-boundaries-")
        self.graph = open_brain(self.dir, durable=False)
        self.now = [1_000_000.0]
        self.graph.clock = lambda: self.now[0]
        known = inspect.signature(make_server).parameters
        extra = {k: v for k, v in (("connector_token", connector), ("verifier_token", verifier),
                                   ("report_key", report_key)) if k in known}
        if clock is not None and "clock" in known:
            extra["clock"] = clock
        self.server = make_server(self.graph, TOKEN, NAME, host="127.0.0.1", port=0, admin_token=ADMIN, **extra)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        host, port = self.server.server_address[:2]
        self.url = f"http://{host}:{port}"
        self.host, self.port = host, port

    def call(self, method, path, body=None, token=TOKEN, signature=None, headers=None, raw=None):
        """``signature`` is (key, stamp, request id) and signs exactly what is sent unless ``headers`` overrides."""
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else b"")
        h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        if signature is not None:
            key, stamp, request_id = signature
            h.update({"X-Neurons-Timestamp": str(stamp), "X-Neurons-Request-Id": request_id,
                      "X-Neurons-Signature": _sign(key, method, path, stamp, request_id, data)})
        h.update(headers or {})
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            conn.request(method, path, body=data or None, headers=h)
            response = conn.getresponse()
            text = response.read().decode()
            return response.status, (json.loads(text) if text else None)
        finally:
            conn.close()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.graph.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)


class _Base(unittest.TestCase):
    def setUp(self):
        self.srv = Served()
        self.addCleanup(self.srv.close)
        self.srv.call("POST", f"{P}/admin/trust/keys", {"key": "k", "fields": ["x"], "risk": "low",
                                                        "connector": "orders"}, token=ADMIN)
        self.srv.call("POST", f"{P}/admin/trust/documents", {"id": "doc", "revision": "1", "text": QUOTE},
                      token=ADMIN)
        status, claim = self.srv.call("POST", f"{P}/trust/capture", {"key": "k", "conditions": {"x": "blue"},
                                                                     "answer": 7, "origin": "model", "subject": "me",
                                                                     "event_id": "c"})
        self.assertEqual(status, 200, claim)
        self.claim = claim["id"]
        self.events = 0

    def body(self, kind, **payload):
        self.events += 1
        base = {"id": self.claim, "kind": kind, "event_id": f"e{self.events}", "subject": "s"}
        payload = {"E0": {"verdict": "pass"},
                   "E1": {"document": "doc", "quote": QUOTE, "conditions": {"x": "blue"}, "answer": 7},
                   "E2": {"connector": "orders", "value": 7},
                   "E3": {"verdict": "pass", "generator": "a", "verifier": "b"},
                   "E4": {"outcome": "accept"}}[kind] | payload
        return base | payload

    def expect(self, status, method, path, body=None, writes=False, **kwargs):
        before = self.srv.graph.seq
        actual, result = self.srv.call(method, path, body, **kwargs)
        self.assertEqual(actual, status, (path, body and body.get("kind"), result))
        if not writes:
            self.assertEqual(self.srv.graph.seq, before, f"a refused request to {path} wrote")
        return result

    def state(self):
        return self.srv.call("POST", f"{P}/trust/claim", {"id": self.claim, "subject": "x"})[1]["state"]


class EvidenceBoundaryTest(_Base):
    def test_finding_1_the_brain_token_alone_cannot_make_a_claim_trusted(self):
        """On Base: brain-token E1 plus three weight-1.0 accepts under invented subjects -> trusted after 7 days."""
        self.srv.call("POST", f"{P}/trust/evidence", self.body("E1"))
        for i in range(3):
            self.srv.call("POST", f"{P}/trust/evidence", self.body("E4", subject=f"invented-{i}", weight=1.0))
        self.srv.now[0] += 7 * DAY + 1
        _, answer = self.srv.call("POST", f"{P}/trust/answer", {"subject": "anyone", "key": "k",
                                                                "context": {"x": "blue"}})
        self.assertNotEqual(answer["decision"], "trusted", "the brain token alone made the claim trusted")
        self.assertNotEqual(self.state(), "trusted")

    def test_the_brain_token_submits_only_e0_and_e4(self):
        for kind in ("E1", "E2", "E3"):
            with self.subTest(kind=kind):
                result = self.expect(403, "POST", f"{P}/trust/evidence", self.body(kind))
                self.assertEqual(result["code"], "forbidden")
        for kind in ("E0", "E4"):
            with self.subTest(kind=kind):
                self.expect(200, "POST", f"{P}/trust/evidence", self.body(kind), writes=True)

    def test_unsigned_weight_above_a_quarter_is_refused(self):
        self.expect(403, "POST", f"{P}/trust/evidence", self.body("E4", weight=1.0))
        self.expect(403, "POST", f"{P}/trust/capture", {"key": "k", "conditions": {"x": "blue"}, "answer": 7,
                                                        "origin": "model", "subject": "you", "event_id": "c2",
                                                        "weight": 0.5})
        self.expect(200, "POST", f"{P}/trust/evidence", self.body("E4", weight=0.25), writes=True)

    def test_the_connector_and_verifier_tokens_submit_only_their_kinds(self):
        connector, verifier = f"{P}/trust/connector/evidence", f"{P}/trust/verifier/evidence"
        self.expect(200, "POST", connector, self.body("E2"), token=CONNECTOR, writes=True)
        for kind in ("E0", "E1", "E3", "E4"):
            with self.subTest(route="connector", kind=kind):
                self.expect(403, "POST", connector, self.body(kind), token=CONNECTOR)
        for kind in ("E1", "E3"):
            with self.subTest(route="verifier", kind=kind):
                self.expect(200, "POST", verifier, self.body(kind), token=VERIFIER, writes=True)
        for kind in ("E0", "E2", "E4"):
            with self.subTest(route="verifier", kind=kind):
                self.expect(403, "POST", verifier, self.body(kind), token=VERIFIER)

    def test_every_token_is_refused_on_routes_it_does_not_own(self):
        routes = {("POST", f"{P}/trust/evidence"): TOKEN, ("POST", f"{P}/trust/capture"): TOKEN,
                  ("POST", f"{P}/trust/answer"): TOKEN, ("POST", f"{P}/trust/claim"): TOKEN,
                  ("GET", f"{P}/trust/stats"): TOKEN, ("GET", f"{P}/episodes"): TOKEN,
                  ("POST", f"{P}/trust/connector/evidence"): CONNECTOR, ("POST", f"{P}/trust/verifier/evidence"): VERIFIER,
                  ("POST", f"{P}/admin/trust/evidence"): ADMIN, ("POST", f"{P}/admin/trust/keys"): ADMIN,
                  ("POST", f"{P}/admin/trust/documents"): ADMIN}
        for (method, path), owner in routes.items():
            for token in (TOKEN, ADMIN, CONNECTOR, VERIFIER):
                if token == owner:
                    continue
                with self.subTest(method=method, path=path, token=token):
                    self.expect(401, method, path, self.body("E2") if method == "POST" else None, token=token)

    def test_a_route_whose_token_is_not_configured_answers_403_to_everyone(self):
        bare = Served(connector=None, verifier=None)
        self.addCleanup(bare.close)
        for path in (f"{P}/trust/connector/evidence", f"{P}/trust/verifier/evidence"):
            for token in (TOKEN, ADMIN, CONNECTOR, VERIFIER, ""):
                with self.subTest(path=path, token=token):
                    before = bare.graph.seq
                    status, _ = bare.call("POST", path, self.body("E2"), token=token)
                    self.assertEqual(status, 403)
                    self.assertEqual(bare.graph.seq, before)

    def test_credentials_must_differ_and_the_report_key_must_be_long(self):
        known = inspect.signature(make_server).parameters
        self.assertTrue({"connector_token", "verifier_token", "report_key"} <= set(known), "make_server lacks keywords")
        directory = tempfile.mkdtemp(prefix="neurons-creds-")
        self.addCleanup(shutil.rmtree, directory, True)
        graph = open_brain(directory, durable=False)
        self.addCleanup(graph.log.close)
        long_token = "tb-a-long-token-0123456789abcdefghij"  # long enough to be a report key, so only equality fails
        for extra in ({"connector_token": TOKEN}, {"verifier_token": ADMIN}, {"connector_token": VERIFIER},
                      {"connector_token": "same-token-5", "verifier_token": "same-token-5"},
                      {"connector_token": long_token, "report_key": long_token.encode()},
                      {"report_key": b"short-key"}):
            with self.subTest(extra=sorted(extra)):
                kwargs = {"connector_token": CONNECTOR, "verifier_token": VERIFIER, "report_key": KEY} | extra
                with self.assertRaises(ValueError):
                    make_server(graph, TOKEN, NAME, host="127.0.0.1", port=0, admin_token=ADMIN, **kwargs)

    def test_constraints_refuse_an_answer_end_to_end_over_http(self):
        g = self.srv.graph
        for node, kind in (("drink:flat_white", "drink"), ("ingredient:milk", "ingredient"),
                           ("allergen:dairy", "allergen")):
            g.add_node(node, kind, FACT)
        g.add_edge("drink:flat_white", "contains", "ingredient:milk", FACT)
        g.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)
        rule = {"shape": "path", "expect": "absent", "paths": [["contains", "has_allergen"]],
                "record": "declares_allergy", "engine": "constraint/v1", "owner": "usecase:cafe",
                "on_fail": {"suggest": "drop", "act": "refuse_with_alternative", "recheck": "cancel"}}
        status, _ = self.srv.call("PUT", f"{P}/admin/constraints/constraint%3Aallergens", rule, token=ADMIN)
        self.assertEqual(status, 201)
        status, result = self.srv.call("POST", f"{P}/admin/trust/keys", {
            "key": "drink.suggest", "fields": ["occasion"], "risk": "high", "connector": "menu",
            "constraints": ["constraint:allergens"], "item": "answer"}, token=ADMIN)
        self.assertEqual(status, 200, result)
        status, claim = self.srv.call("POST", f"{P}/trust/capture", {
            "key": "drink.suggest", "conditions": {"occasion": "cake"}, "answer": "drink:flat_white", "origin": "model",
            "subject": "s", "event_id": "dc"})
        self.assertEqual(status, 200, claim)
        status, read = self.srv.call("POST", f"{P}/trust/connector/evidence", {
            "id": claim["id"], "kind": "E2", "event_id": "dr", "subject": "menu", "connector": "menu",
            "value": "drink:flat_white"}, token=CONNECTOR)
        self.assertEqual((status, read["state"]), (200, "trusted"), read)
        status, episode = self.srv.call("POST", f"{P}/episodes", {"kind": "visit", "subject": "s"})
        self.assertEqual(status, 201, episode)
        status, recorded = self.srv.call("POST", f"{P}/episodes/{episode['id']}/record",
                                         {"kind": "declares_allergy", "mentions": ["allergen:dairy"]})
        self.assertEqual(status, 200, recorded)
        ask = {"subject": "s", "key": "drink.suggest", "context": {"occasion": "cake"}}
        status, result = self.srv.call("POST", f"{P}/trust/answer", dict(ask, episode=episode["id"]))
        self.assertEqual(status, 200, result)
        self.assertEqual((result["decision"], result["text"], result["claim"]), ("refused", None, None))
        self.assertEqual([v["constraint"] for v in result["violations"]], ["constraint:allergens"])
        _, result = self.srv.call("POST", f"{P}/trust/answer", ask)
        self.assertEqual((result["decision"], result["missing"]), ("clarify", ["episode"]))

    def test_trusted_only_through_the_independent_credentials(self):
        self.srv.call("POST", f"{P}/trust/verifier/evidence", self.body("E1"), token=VERIFIER)
        stamp = int(time.time())
        for i, subject in enumerate("abc"):
            self.expect(200, "POST", f"{P}/trust/evidence", self.body("E4", subject=subject, weight=1.0), writes=True,
                        signature=(KEY, stamp, f"accept-{i}"))
        self.srv.now[0] += 7 * DAY + 1
        _, answer = self.srv.call("POST", f"{P}/trust/answer", {"subject": "z", "key": "k", "context": {"x": "blue"}})
        self.assertEqual(answer["decision"], "trusted")
        self.assertEqual(answer["claim"]["basis"], "E1+E4")

    def test_mcp_agent_tools_refuse_independent_evidence_on_both_backends(self):
        backends = (LocalBackend(self.srv.graph), HttpBackend(self.srv.url, NAME, TOKEN, ADMIN))
        for kind in ("E1", "E2", "E3"):
            errors = []
            for backend in backends:
                before = self.srv.graph.seq
                with self.assertRaises(McpToolError) as caught:
                    backend.call("brain_trust_evidence", self.body(kind))
                errors.append(caught.exception.to_dict())
                self.assertEqual(self.srv.graph.seq, before)
            with self.subTest(kind=kind):
                self.assertEqual(errors[0], errors[1])
                self.assertEqual(errors[0]["code"], "forbidden")
        self.assertTrue(backends[0].call("brain_trust_admin_evidence", self.body("E1"))["accepted"])
        for backend in backends:  # what the caller role does hold, the agent tool accepts on both backends
            self.assertTrue(backend.call("brain_trust_evidence", self.body("E0"))["accepted"])
            self.assertTrue(backend.call("brain_trust_evidence", self.body("E4", subject=type(backend).__name__,
                                                                          weight=0.25))["accepted"])

    def test_main_refuses_a_bad_set_of_credentials_with_a_parser_error(self):
        directory = tempfile.mkdtemp(prefix="neurons-main-")
        self.addCleanup(shutil.rmtree, directory, True)
        base = {"NEURONS_BRAIN_TOKEN": TOKEN, "NEURONS_ADMIN_TOKEN": ADMIN}
        for extra in ({"NEURONS_REPORT_KEY": "x" * 31}, {"NEURONS_CONNECTOR_TOKEN": TOKEN},
                      {"NEURONS_VERIFIER_TOKEN": "v" * 40, "NEURONS_REPORT_KEY": "v" * 40},
                      {"NEURONS_CONNECTOR_TOKEN": " padded "}):
            with self.subTest(extra=sorted(extra)):
                env = {k: v for k, v in os.environ.items() if not k.startswith("NEURONS_")} | base | extra
                stderr = io.StringIO()
                with unittest.mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(stderr):
                    with self.assertRaises(SystemExit) as caught:
                        server_module.main(["--brain", directory, "--port", "0"])
                self.assertEqual(caught.exception.code, 2, stderr.getvalue())
                self.assertNotIn(TOKEN, stderr.getvalue())


class SignedReportTest(_Base):
    def accept(self, **extra):
        return self.body("E4", **({"subject": "verified", "weight": 1.0} | extra))

    def test_a_valid_signature_allows_verified_weight(self):
        result = self.expect(200, "POST", f"{P}/trust/evidence", self.accept(), writes=True,
                             signature=(KEY, int(time.time()), "ok-1"))
        self.assertTrue(result["accepted"])
        result = self.expect(200, "POST", f"{P}/trust/capture", {"key": "k", "conditions": {"x": "blue"}, "answer": 7,
                                                                 "origin": "model", "subject": "verified-capture",
                                                                 "event_id": "c-signed", "weight": 1.0},
                             writes=True, signature=(KEY, int(time.time()), "ok-2"))
        self.assertFalse(result["replayed"])

    def test_tampering_gives_bad_signature_and_writes_nothing(self):
        stamp, path = int(time.time()), f"{P}/trust/evidence"
        body = self.accept()
        raw = json.dumps(body).encode()
        good = _sign(KEY, "POST", path, stamp, "t-1", raw)
        cases = {
            "wrong key": dict(signature=(OTHER_KEY, stamp, "t-2")),
            "changed body": dict(raw=json.dumps(dict(body, weight=0.9)).encode(),
                                 headers={"X-Neurons-Timestamp": str(stamp), "X-Neurons-Request-Id": "t-1",
                                          "X-Neurons-Signature": good}),
            "changed path": dict(headers={"X-Neurons-Timestamp": str(stamp), "X-Neurons-Request-Id": "t-3",
                                          "X-Neurons-Signature": _sign(KEY, "POST", f"{P}/trust/capture", stamp,
                                                                       "t-3", raw)}),
            "changed method": dict(headers={"X-Neurons-Timestamp": str(stamp), "X-Neurons-Request-Id": "t-4",
                                            "X-Neurons-Signature": _sign(KEY, "PUT", path, stamp, "t-4", raw)}),
            "changed timestamp": dict(headers={"X-Neurons-Timestamp": str(stamp + 1), "X-Neurons-Request-Id": "t-1",
                                               "X-Neurons-Signature": good}),
            "changed request id": dict(headers={"X-Neurons-Timestamp": str(stamp), "X-Neurons-Request-Id": "t-5",
                                                "X-Neurons-Signature": good}),
        }
        for name, kwargs in cases.items():
            with self.subTest(case=name):
                send = kwargs.pop("raw", raw)
                result = self.expect(401, "POST", path, raw=send, **kwargs)
                self.assertEqual(result["code"], "bad_signature")
                text = json.dumps(result)
                self.assertNotIn(good[3:], text)
                self.assertNotIn("verified", text)  # the body's subject
                self.assertNotIn("t-1", text)

    def test_the_window_is_300_seconds_of_the_server_clock_each_way(self):
        fixed = 2_000_000_000.0
        other = Served(clock=lambda: fixed)
        self.addCleanup(other.close)
        other.call("POST", f"{P}/admin/trust/keys", {"key": "k", "fields": ["x"], "risk": "low"}, token=ADMIN)
        _, claim = other.call("POST", f"{P}/trust/capture", {"key": "k", "conditions": {"x": "blue"}, "answer": 7,
                                                             "origin": "model", "subject": "me", "event_id": "c"})
        for offset, status in ((-300, 200), (300, 200), (-301, 401), (301, 401)):
            with self.subTest(offset=offset):
                body = {"id": claim["id"], "kind": "E4", "event_id": f"w{offset}", "subject": f"v{offset}",
                        "outcome": "accept", "weight": 1.0}
                actual, result = other.call("POST", f"{P}/trust/evidence", body,
                                            signature=(KEY, int(fixed) + offset, f"edge{offset}"))
                self.assertEqual(actual, status, result)

    def test_a_stale_timestamp_is_refused(self):
        for offset in (-301, 301):
            with self.subTest(offset=offset):
                result = self.expect(401, "POST", f"{P}/trust/evidence", self.accept(),
                                     signature=(KEY, int(time.time()) + offset, f"stale{offset}"))
                self.assertEqual(result["code"], "stale_signature")

    def test_a_reused_request_id_is_a_replay(self):
        stamp = int(time.time())
        self.expect(200, "POST", f"{P}/trust/evidence", self.accept(), writes=True, signature=(KEY, stamp, "once"))
        result = self.expect(409, "POST", f"{P}/trust/evidence", self.accept(subject="other"),
                             signature=(KEY, stamp, "once"))
        self.assertEqual(result["code"], "replayed_request")

    def test_partial_signature_headers_are_a_bad_request(self):
        stamp = str(int(time.time()))
        for headers in ({"X-Neurons-Timestamp": stamp}, {"X-Neurons-Request-Id": "p"},
                        {"X-Neurons-Signature": "v1=00"}, {"X-Neurons-Timestamp": stamp, "X-Neurons-Request-Id": "p"},
                        {"X-Neurons-Timestamp": "soon", "X-Neurons-Request-Id": "p", "X-Neurons-Signature": "v1=00"},
                        {"X-Neurons-Timestamp": stamp, "X-Neurons-Request-Id": "r" * 129, "X-Neurons-Signature": "v1=00"},
                        {"X-Neurons-Timestamp": stamp, "X-Neurons-Request-Id": "", "X-Neurons-Signature": "v1=00"}):
            with self.subTest(headers=sorted(headers)):
                self.expect(400, "POST", f"{P}/trust/evidence", self.accept(), headers=headers)

    def test_a_signed_request_without_a_report_key_is_forbidden(self):
        other = Served(report_key=None)
        self.addCleanup(other.close)
        other.call("POST", f"{P}/admin/trust/keys", {"key": "k", "fields": ["x"], "risk": "low"}, token=ADMIN)
        _, claim = other.call("POST", f"{P}/trust/capture", {"key": "k", "conditions": {"x": "blue"}, "answer": 7,
                                                             "origin": "model", "subject": "me", "event_id": "c"})
        before = other.graph.seq
        status, result = other.call("POST", f"{P}/trust/evidence", {"id": claim["id"], "kind": "E4", "event_id": "a",
                                                                    "subject": "v", "outcome": "accept",
                                                                    "weight": 1.0},
                                    signature=(KEY, int(time.time()), "nokey"))
        self.assertEqual((status, (result or {}).get("code")), (403, "forbidden"))
        self.assertEqual(other.graph.seq, before)


if __name__ == "__main__":
    unittest.main()
