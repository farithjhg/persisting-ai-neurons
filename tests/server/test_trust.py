"""Trust operations over HTTP and MCP: every route and tool, token separation, validation, idempotent event ids and
transport parity of content-free errors.

Independent evidence goes through its own credentials (E1 and E3 with the verifier token, E2 with the connector token)
and weights above 0.25 are signed reports, as tests/server/test_trust_boundaries.py specifies."""

import hashlib
import hmac
import http.client
import json
import tempfile
import threading
import time
import unittest
from unittest import mock

from neurons import open_brain
from neurons.mcp import HttpBackend, LocalBackend, McpServer, McpToolError
from neurons.server import make_server
from server.support import ADMIN, NAME, TOKEN, Running

PREFIX = f"/v1/brains/{NAME}"
DAY = 86400.0
DOC = "| shipping.days | country=ES | 2 |"
KEY = {"key": "shipping.days", "fields": ["country"], "risk": "low", "patterns": ["how long is shipping"],
       "template": "Delivery to {country} takes {answer} days."}
AGENT_ROUTES = ("capture", "evidence", "answer", "claim")
ADMIN_ROUTES = ("keys", "documents", "evidence")
CONNECTOR, VERIFIER = "trust-connector-token-8", "trust-verifier-token-9"
REPORT_KEY = b"trust-report-key-0123456789abcdef-0123"


class CredentialRunning(Running):
    """``Running`` with the connector and verifier tokens and a report key."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-server-")
        self.graph = open_brain(self.dir, durable=False)
        self.server = make_server(self.graph, TOKEN, NAME, host="127.0.0.1", port=0, admin_token=ADMIN,
                                  connector_token=CONNECTOR, verifier_token=VERIFIER, report_key=REPORT_KEY)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.signed = 0

    def signed_call(self, path, body):
        """POST ``body`` as a signed report with the brain token."""
        self.signed += 1
        raw, stamp, request_id = json.dumps(body).encode(), str(int(time.time())), f"report-{self.signed}"
        mac = hmac.new(REPORT_KEY, f"POST\n{path}\n{stamp}\n{request_id}\n".encode() + raw, hashlib.sha256)
        return self.call("POST", path, raw=raw, headers={"X-Neurons-Timestamp": stamp,
                                                         "X-Neurons-Request-Id": request_id,
                                                         "X-Neurons-Signature": "v1=" + mac.hexdigest()})


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


class TrustTransportTest(unittest.TestCase):
    def setUp(self):
        self.srv = CredentialRunning()
        self.clock = Clock()
        self.srv.graph.clock = self.clock
        self.events = 0

    def tearDown(self):
        self.srv.close()

    def post(self, operation, body, *, admin=False, status=200, token=None, **kwargs):
        prefix = "/admin" if admin else ""
        actual, result, _ = self.srv.call("POST", f"{PREFIX}{prefix}/trust/{operation}", body,
                                          token=token or (ADMIN if admin else TOKEN), **kwargs)
        self.assertEqual(actual, status, result)
        return result

    def stats(self, status=200, **kwargs):
        actual, result, _ = self.srv.call("GET", f"{PREFIX}/trust/stats", **kwargs)
        self.assertEqual(actual, status, result)
        return result

    def event(self):
        self.events += 1
        return f"ev{self.events}"

    def declare(self):
        self.post("keys", KEY, admin=True)
        self.post("documents", {"id": "faq", "revision": "r1", "text": DOC}, admin=True)

    def capture(self, answer=2, subject="alice"):
        return self.post("capture", {"key": "shipping.days", "conditions": {"country": "ES"}, "answer": answer,
                                     "origin": "model", "subject": subject, "event_id": self.event()})

    def evidence(self, claim, kind, subject="system", admin=False, status=200, **payload):
        """Through the credential the kind needs: verifier (E1, E3), connector (E2), a signed report (E4 above 0.25)."""
        body = dict(payload, id=claim, kind=kind, event_id=self.event(), subject=subject)
        if not admin and kind in ("E1", "E3"):
            return self.post("verifier/evidence", body, status=status, token=VERIFIER)
        if not admin and kind == "E2":
            return self.post("connector/evidence", body, status=status, token=CONNECTOR)
        if not admin and kind == "E4" and payload.get("weight", 0.25) > 0.25:
            actual, result, _ = self.srv.signed_call(f"{PREFIX}/trust/evidence", body)
            self.assertEqual(actual, status, result)
            return result
        return self.post("evidence", body, admin=admin, status=status)

    def answer(self, subject="zoe"):
        return self.post("answer", {"subject": subject, "question": "How long is shipping?",
                                    "context": {"country": "ES"}})

    def test_no_human_lifecycle_over_http(self):
        self.declare()
        claim = self.capture()["id"]
        self.assertEqual(self.answer()["decision"], "miss")  # one model capture: no E0 gate yet, call the model
        grounded = self.evidence(claim, "E1", document="faq", quote=DOC, conditions={"country": "ES"}, answer=2)
        self.assertTrue(grounded["accepted"])
        for subject in "abc":
            self.evidence(claim, "E4", subject=subject, outcome="accept", weight=1.0)
        self.clock.now += 7 * DAY
        result = self.answer()
        self.assertEqual((result["decision"], result["text"], result["claim"]["id"]),
                         ("trusted", "Delivery to ES takes 2 days.", claim))
        view = self.post("claim", {"id": claim, "subject": "alice"})
        self.assertEqual((view["state"], view["basis"]), ("trusted", "E1+E4"))
        self.assertNotIn("E5", view["evidence"])
        stats = self.stats()
        self.assertEqual((stats["claims"], stats["promotions"]), ({"trusted": 1}, {"E1+E4": 1}))
        self.assertEqual(stats["answers"], {"miss": 1, "trusted": 1})

    def test_idempotent_event_ids_over_http(self):
        self.declare()
        self.assertTrue(self.post("keys", KEY, admin=True)["replayed"])
        self.assertTrue(self.post("documents", {"id": "faq", "revision": "r1", "text": DOC}, admin=True)["replayed"])
        body = {"key": "shipping.days", "conditions": {"country": "ES"}, "answer": 2, "origin": "model",
                "subject": "alice", "event_id": "same"}
        first = self.post("capture", body)
        before = self.srv.graph.seq
        again = self.post("capture", body)
        self.assertEqual((again["id"], again["replayed"], self.srv.graph.seq), (first["id"], True, before))
        self.assertEqual(self.post("capture", dict(body, origin="seed"), status=409)["code"], "conflict")
        accept = {"id": first["id"], "kind": "E4", "event_id": "acc", "subject": "a", "outcome": "accept"}
        self.post("evidence", accept)
        before = self.srv.graph.seq
        self.assertTrue(self.post("evidence", accept)["replayed"])
        self.assertEqual(before, self.srv.graph.seq)

    def test_token_separation_precedes_validation_and_mutation(self):
        self.declare()
        routes = [("POST", f"{PREFIX}/trust/{op}", False) for op in AGENT_ROUTES]
        routes += [("POST", f"{PREFIX}/admin/trust/{op}", True) for op in ADMIN_ROUTES]
        routes.append(("GET", f"{PREFIX}/trust/stats", False))
        for method, path, admin in routes:
            for token in (None, "wrong", TOKEN if admin else ADMIN):
                before = self.srv.graph.seq
                status, result, _ = self.srv.call(method, path, token=token,
                                                  raw=b"not json" if method == "POST" else None)
                self.assertEqual(status, 401, (path, token, result))
                self.assertEqual(before, self.srv.graph.seq)

    def test_review_override_needs_the_admin_token(self):
        self.declare()
        claim = self.capture()["id"]
        before = self.srv.graph.seq
        self.assertEqual(self.evidence(claim, "E5", decision="approve", status=403)["code"], "forbidden")
        self.assertEqual(before, self.srv.graph.seq)
        self.evidence(claim, "E5", decision="reject", admin=True)
        self.assertEqual(self.post("claim", {"id": claim, "subject": "x"})["state"], "withdrawn")

    def test_invalid_input_is_atomic_and_content_free(self):
        self.declare()
        claim = self.capture()["id"]
        cases = (
            ("capture", {"key": "shipping.days", "conditions": {"country": "ES"}, "answer": "private-value@example.test",
                         "origin": "model", "subject": "alice", "event_id": "pd"}, False, 422, "personal_data"),
            ("capture", {"key": "private-value", "conditions": {}, "answer": 1, "origin": "model", "subject": "a",
                         "event_id": "nf"}, False, 404, "not_found"),
            ("capture", {"key": "shipping.days", "private-value": 1}, False, 400, "bad_request"),
            ("connector/evidence", {"id": claim, "kind": "E2", "event_id": "x", "subject": "s",
                                    "connector": "private-value", "value": 2}, False, 409, "conflict"),
            ("evidence", {"id": "trust:claim:private-value", "kind": "E0", "event_id": "y", "subject": "s",
                          "verdict": "pass"}, False, 404, "not_found"),
            ("answer", {"subject": "s"}, False, 400, "bad_request"),
            ("claim", {"id": claim}, False, 400, "bad_request"),
            ("keys", {"key": "k", "fields": ["a"], "risk": "low", "template": "{private_value}"}, True, 400,
             "bad_request"),
            ("keys", {"key": "k", "fields": ["a"], "risk": "grants", "grants": None}, True, 400, "bad_request"),
            ("documents", {"id": "d", "revision": "r", "text": "x" * (48 * 1024 + 1)}, True, 413, "too_large"),
        )
        for operation, body, admin, status, code in cases:
            before = self.srv.graph.seq
            result = self.post(operation, body, admin=admin, status=status,
                               token=CONNECTOR if operation == "connector/evidence" else None)
            self.assertEqual(result["code"], code, operation)
            self.assertNotIn("private", json.dumps(result))
            self.assertEqual(before, self.srv.graph.seq)
        self.assertEqual(self.post("answer", {"subject": "s", "key": "shipping.days"}, status=400,
                                   headers={"Idempotency-Key": "x"})["code"], "bad_request")
        self.assertNotIn("private", json.dumps(self.post("capture", None, status=400, raw=b'{"private": nope}')))
        status, result, _ = self.srv.call("POST", f"{PREFIX}/trust/answer?private=1", {"subject": "s", "key": "k"})
        self.assertEqual((status, result["code"]), (400, "bad_request"))
        self.assertEqual(self.stats(status=400, raw=b"{}")["code"], "bad_request")
        before = self.srv.graph.seq
        status, result, _ = self.srv.call("GET", f"{PREFIX}/trust/stats?private=1")
        self.assertEqual((status, result["code"]), (400, "bad_request"))
        self.assertNotIn("private", json.dumps(result))
        status, result, _ = self.srv.call("POST", f"{PREFIX}/trust/capture", raw=b"[" * 60_000)
        self.assertEqual((status, result["code"]), (413, "too_large"))
        self.assertNotIn("[", result["error"])
        self.assertEqual(before, self.srv.graph.seq)
        nested = 1
        for _ in range(9):
            nested = [nested]
        result = self.post("capture", {"key": "shipping.days", "conditions": {"country": "ES"}, "answer": nested,
                                       "origin": "model", "subject": "a", "event_id": "deep"}, status=413)
        self.assertEqual(result["code"], "too_large")

    def test_trust_records_stay_out_of_queries_and_fact_reads(self):
        self.declare()
        claim = self.capture(answer="private-value")["id"]
        for method, path, body, token in (
            ("POST", f"{PREFIX}/query", {"start": {"ids": [claim, "trust:key:shipping.days"]}}, TOKEN),
            ("POST", f"{PREFIX}/query", {"start": {"type": "trust_claim"}, "select": "count"}, TOKEN),
            ("GET", f"{PREFIX}/admin/facts", None, ADMIN),
            ("GET", f"{PREFIX}/admin/facts/{claim.replace(':', '%3A')}", None, ADMIN),
            ("GET", f"{PREFIX}/episodes", None, TOKEN),
        ):
            status, result, _ = self.srv.call(method, path, body, token=token)
            self.assertIn(status, (200, 404), path)
            self.assertNotIn("private-value", json.dumps(result), path)

    def test_states_survive_a_server_restart(self):
        self.declare()
        claim = self.capture()["id"]
        self.evidence(claim, "E1", document="faq", quote=DOC, conditions={"country": "ES"}, answer=2)
        for subject in "abc":
            self.evidence(claim, "E4", subject=subject, outcome="accept", weight=1.0)
        self.clock.now += 7 * DAY
        before = self.post("claim", {"id": claim, "subject": "x"})
        self.srv.server.shutdown()
        self.srv.server.server_close()
        self.srv.graph.log.close()
        self.srv.graph = open_brain(self.srv.dir, durable=False, clock=self.clock)
        self.srv.server = make_server(self.srv.graph, TOKEN, NAME, host="127.0.0.1", port=0, admin_token=ADMIN)
        self.srv.thread = threading.Thread(target=self.srv.server.serve_forever, daemon=True)
        self.srv.thread.start()
        self.assertEqual(self.post("claim", {"id": claim, "subject": "x"}), before)
        self.assertEqual(self.answer()["decision"], "trusted")


class TrustMcpTest(unittest.TestCase):
    def setUp(self):
        self.srv = Running(seeded=False)
        self.clock = Clock()
        self.srv.graph.clock = self.clock
        host, port = self.srv.server.server_address[:2]
        self.url = f"http://{host}:{port}"

    def tearDown(self):
        self.srv.close()

    def backends(self):
        return (LocalBackend(self.srv.graph), HttpBackend(self.url, NAME, TOKEN, ADMIN))

    def test_tools_listed_and_admin_gated(self):
        agent = {"brain_trust_capture", "brain_trust_evidence", "brain_trust_answer", "brain_trust_claim",
                 "brain_trust_stats"}
        admin = {"brain_trust_declare_key", "brain_trust_ground_document", "brain_trust_admin_evidence"}
        for backend in self.backends():
            restricted = McpServer(backend)
            names = {tool["name"] for tool in
                     restricted.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]}
            self.assertTrue(agent <= names)
            self.assertFalse(admin & names)
            denied = restricted.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                "name": "brain_trust_declare_key", "arguments": KEY}})
            self.assertIn("error", denied)
            full = McpServer(backend, enable_admin=True)
            names = {tool["name"] for tool in
                     full.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})["result"]["tools"]}
            self.assertTrue(agent | admin <= names)
        with self.assertRaises(McpToolError) as caught:
            HttpBackend(self.url, NAME, TOKEN).call("brain_trust_declare_key", KEY)
        self.assertEqual(caught.exception.code, "forbidden")

    def test_local_and_http_backends_agree(self):
        results = []
        for index, backend in enumerate(self.backends()):
            key = dict(KEY, key=f"shipping{index}", patterns=[f"ship {index}"])
            backend.call("brain_trust_declare_key", key)
            backend.call("brain_trust_ground_document", {"id": f"faq{index}", "revision": "r1",
                                                         "text": f"| shipping{index} | country=ES | 2 |"})
            claim = backend.call("brain_trust_capture", {"key": f"shipping{index}", "conditions": {"country": "ES"},
                                                         "answer": 2, "origin": "model", "subject": "alice",
                                                         "event_id": f"c{index}"})["id"]
            # E1 and weight 1.0 are not the agent tools' to give (caller role): the admin tool carries them.
            backend.call("brain_trust_admin_evidence", {"id": claim, "kind": "E1", "event_id": f"g{index}",
                                                        "subject": "s", "document": f"faq{index}",
                                                        "quote": f"| shipping{index} | country=ES | 2 |",
                                                        "conditions": {"country": "ES"}, "answer": 2})
            for subject in "abc":
                backend.call("brain_trust_admin_evidence", {"id": claim, "kind": "E4", "event_id": f"a{subject}{index}",
                                                            "subject": subject, "outcome": "accept", "weight": 1.0})
            results.append(claim)
        self.clock.now += 7 * DAY
        for index, backend in enumerate(self.backends()):
            answer = backend.call("brain_trust_answer", {"subject": "zoe", "question": f"ship {index}",
                                                         "context": {"country": "ES"}})
            self.assertEqual((answer["decision"], answer["claim"]["id"]), ("trusted", results[index]))
            view = backend.call("brain_trust_claim", {"id": results[index], "subject": "zoe"})
            self.assertEqual(view["basis"], "E1+E4")
            review = backend.call("brain_trust_admin_evidence", {"id": results[index], "kind": "E5",
                                                                 "event_id": f"r{index}", "subject": "s",
                                                                 "decision": "approve"})
            self.assertTrue(review["accepted"])
        self.assertEqual(self.backends()[1].call("brain_trust_stats", {})["claims"], {"trusted": 2})

    def test_document_size_limit_is_the_core_limit_on_both_transports(self):
        limit = 48 * 1024
        accepted = []
        for index, backend in enumerate(self.backends()):
            text = "é" * (limit // 2)  # two UTF-8 bytes each: exactly the limit, and still one HTTP body
            accepted.append(backend.call("brain_trust_ground_document", {"id": f"doc{index}", "revision": "1", "text": text}))
        self.assertEqual([result["replayed"] for result in accepted], [False, False])
        errors = []
        for index, backend in enumerate(self.backends()):
            with self.assertRaises(McpToolError) as caught:
                backend.call("brain_trust_ground_document", {"id": f"big{index}", "revision": "1", "text": "x" * (limit + 1)})
            errors.append(caught.exception.to_dict())
        self.assertEqual(errors[0], errors[1])
        self.assertEqual(errors[0], {"error": "Trust operation exceeds its limit", "code": "too_large"})
        self.assertEqual(LocalBackend(self.srv.graph).call("brain_trust_stats", None)["documents"], 2)

    def test_errors_are_identical_across_transports(self):
        LocalBackend(self.srv.graph).call("brain_trust_declare_key", KEY)
        before = self.srv.graph.seq
        nested = 1
        for _ in range(9):
            nested = [nested]
        for tool, body, code in (
            ("brain_trust_capture", {"key": "shipping.days", "conditions": {"country": "ES"},
                                     "answer": "private@example.test", "origin": "model", "subject": "a",
                                     "event_id": "e"}, "personal_data"),
            ("brain_trust_capture", {"key": "shipping.days", "conditions": {"country": "ES"}, "answer": nested,
                                     "origin": "model", "subject": "a", "event_id": "e"}, "too_large"),
            ("brain_trust_capture", {"key": "private", "conditions": {}, "answer": 1, "origin": "model",
                                     "subject": "a", "event_id": "e"}, "not_found"),
            ("brain_trust_evidence", {"id": "trust:claim:private", "kind": "E5", "event_id": "e", "subject": "s",
                                      "decision": "approve"}, "forbidden"),
            ("brain_trust_answer", {"subject": "s", "private": 1}, "bad_request"),
            ("brain_trust_stats", {"private": 1}, "bad_request"),
            ("brain_trust_capture", {"key": "shipping.days", "conditions": {"country": "ES"}, "answer": "private\ud800",
                                     "origin": "model", "subject": "a", "event_id": "e"}, "bad_request"),
            ("brain_trust_capture", {"key": "shipping.days", "conditions": {"country": "private\ud800"}, "answer": 1,
                                     "origin": "model", "subject": "a", "event_id": "e"}, "bad_request"),
            ("brain_trust_capture", {"key": "shipping.days", "conditions": {"country": "ES"},
                                     "answer": {"private": ["x\ud800"]}, "origin": "model", "subject": "a",
                                     "event_id": "e"}, "bad_request"),
            ("brain_trust_answer", {"subject": "private\ud800", "key": "shipping.days"}, "bad_request"),
        ):
            errors = []
            for backend in self.backends():
                with self.assertRaises(McpToolError) as caught:
                    backend.call(tool, body)
                errors.append(caught.exception.to_dict())
            self.assertEqual(errors[0], errors[1], tool)
            self.assertEqual(errors[0]["code"], code, tool)
            self.assertNotIn("private", json.dumps(errors))
        self.assertEqual(self.srv.graph.seq, before)
        errors = []
        for backend in self.backends():
            with self.assertRaises(McpToolError) as caught:
                backend.call("brain_trust_ground_document", {"id": "d", "revision": "1", "text": "private\ud800"})
            errors.append(caught.exception.to_dict())
        self.assertEqual(errors[0], errors[1])
        self.assertEqual(errors[0], {"error": "Invalid trust input", "code": "bad_request"})

    def test_existing_tools_keep_their_http_encoding(self):
        """Only trust tools send UTF-8 bodies: an existing tool given a lone surrogate behaves as it did before."""
        spec = {"start": {"ids": ["secret\ud800"]}}
        local = LocalBackend(self.srv.graph).call("brain_query", spec)
        self.assertEqual(HttpBackend(self.url, NAME, TOKEN, ADMIN).call("brain_query", spec), local)
        reply = McpServer(HttpBackend(self.url, NAME, TOKEN, ADMIN)).handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "brain_query", "arguments": spec}})
        self.assertFalse(reply["result"]["isError"])
        sent, original = [], http.client.HTTPConnection.request

        def recording(connection, method, url, body=None, headers=None, **kwargs):
            sent.append(body)
            return original(connection, method, url, body=body, headers=headers or {}, **kwargs)

        with mock.patch.object(http.client.HTTPConnection, "request", recording):
            backend = HttpBackend(self.url, NAME, TOKEN, ADMIN)
            backend.call("brain_query", {"start": {"ids": ["café"]}})
            LocalBackend(self.srv.graph).call("brain_trust_declare_key", KEY)
            backend.call("brain_trust_answer", {"subject": "café", "key": "shipping.days"})
        self.assertEqual(sent[0], json.dumps({"start": {"ids": ["café"]}}).encode())  # byte-identical to before
        self.assertIn("café".encode("utf-8"), sent[1])  # trust tools send UTF-8


if __name__ == "__main__":
    unittest.main()
