"""Knowledge transport parity, administrative authorization and isolation."""

import json
import threading
import unittest

from neurons import KnowledgeBrain, open_brain
from neurons.mcp import HttpBackend, LocalBackend, McpServer, McpToolError
from neurons.server import make_server
from server.support import ADMIN, NAME, TOKEN, Running

PREFIX = f"/v1/brains/{NAME}"


class KnowledgeTransportTest(unittest.TestCase):
    def setUp(self):
        self.srv = Running(seeded=False)
        self.srv.graph.clock = lambda: 1000.0
        self.event = {"event_id": "observation", "source": {"id": "source", "revision": "1"},
                      "observed_at": 1000, "claim": {"key": "policy", "kind": "fact", "value": {"secret": "private-value"}}}

    def tearDown(self):
        self.srv.close()

    def post(self, operation, body, *, admin=False, status=200, **kwargs):
        prefix = "/admin" if admin else ""
        actual, result, _ = self.srv.call("POST", f"{PREFIX}{prefix}/knowledge/{operation}", body,
                                          token=ADMIN if admin else TOKEN, **kwargs)
        self.assertEqual(actual, status, result)
        return result

    def observe(self):
        return self.post("observe", {"event": self.event, "subject": "alice"})["id"]

    def resolve(self, subject="alice", **request):
        return self.post("resolve", {"request": dict(key="policy", **request), "subject": subject})

    def test_lifecycle_retries_and_error_statuses(self):
        item = self.observe()
        self.assertEqual(self.resolve()["decision"], "reason")
        self.post("publish", {"id": item, "valid_until": 2000}, admin=True)
        self.assertEqual(self.resolve()["answer"], {"secret": "private-value"})
        before = self.srv.graph.seq
        self.assertTrue(self.post("observe", {"event": self.event, "subject": "alice"})["replayed"])
        self.assertTrue(self.post("publish", {"id": item, "valid_until": 2000}, admin=True)["replayed"])
        self.assertEqual(before, self.srv.graph.seq)
        self.event["claim"]["value"] = {"secret": "changed"}
        self.assertEqual(self.post("observe", {"event": self.event, "subject": "alice"}, status=409)["code"], "conflict")
        feedback = {"event_id": "feedback", "id": item, "subject": "alice", "outcome": "accepted"}
        self.post("feedback", feedback)
        self.assertTrue(self.post("feedback", feedback)["replayed"])
        self.post("revoke", {"id": item}, admin=True)
        self.assertTrue(self.post("revoke", {"id": item}, admin=True)["replayed"])
        self.assertEqual(self.resolve()["decision"], "reason")

    def test_authentication_precedes_body_validation_and_mutation(self):
        for operation, admin in (("observe", False), ("resolve", False), ("feedback", False), ("publish", True), ("revoke", True)):
            path = f"{PREFIX}{'/admin' if admin else ''}/knowledge/{operation}"
            for token in (None, "wrong", TOKEN if admin else ADMIN):
                before = self.srv.graph.seq
                status, result, _ = self.srv.call("POST", path, token=token, raw=b"not json")
                self.assertEqual(status, 401, result)
                self.assertEqual(before, self.srv.graph.seq)

    def test_invalid_bodies_are_atomic_and_content_free(self):
        for operation, body, admin, expected in (
            ("observe", {"event": self.event, "subject": "alice", "private-value": True}, False, 400),
            ("resolve", {"request": {"key": "policy", "candidate_ids": ["x"] * 65}, "subject": "alice"}, False, 413),
            ("publish", {"id": "private-value", "valid_until": 2000, "scope": None}, True, 400),
            ("revoke", {"id": "private-value"}, True, 404),
            ("feedback", {"event_id": "x", "id": "private-value", "subject": "bob", "outcome": "accepted"}, False, 404),
        ):
            before = self.srv.graph.seq
            result = self.post(operation, body, admin=admin, status=expected)
            self.assertNotIn("private-value", json.dumps(result))
            self.assertEqual(before, self.srv.graph.seq)
        self.post("observe", {"event": self.event, "subject": "alice"}, status=400, headers={"Idempotency-Key": "x"})
        result = self.post("observe", None, status=400, raw=b'{"private-value": invalid}')
        self.assertNotIn("private-value", json.dumps(result))

    def test_private_candidates_hidden_on_legacy_paths_and_other_subjects(self):
        item = self.observe()
        self.post("publish", {"id": item, "valid_until": 2000}, admin=True)
        self.assertEqual(self.resolve("bob", candidate_ids=[item]), self.resolve("bob", candidate_ids=["guess"]))
        for method, path, body, token in (
            ("POST", f"{PREFIX}/query", {"start": {"ids": ["knowledge:state", item]}}, TOKEN),
            ("GET", f"{PREFIX}/episodes", None, TOKEN),
            ("GET", f"{PREFIX}/episodes/knowledge%3Astate", None, TOKEN),
            ("GET", f"{PREFIX}/admin/facts", None, ADMIN),
            ("GET", f"{PREFIX}/admin/facts/knowledge%3Astate", None, ADMIN),
        ):
            status, result, _ = self.srv.call(method, path, body, token=token)
            self.assertIn(status, (200, 404))
            self.assertNotIn("private-value", json.dumps(result))

    def test_episode_subject_denial_has_identical_errors(self):
        _, episode, _ = self.srv.call("POST", f"{PREFIX}/episodes", {"kind": "support", "subject": "alice"})
        errors = []
        for episode_id in (episode["id"], "private-value"):
            errors.append(self.post("resolve", {"request": {"key": "policy", "episode": episode_id}, "subject": "bob"}, status=403))
        self.assertEqual(errors[0], errors[1])

    def test_two_brains_and_server_restart(self):
        item = self.observe()
        self.post("publish", {"id": item, "valid_until": 2000}, admin=True)
        other = Running(seeded=False)
        try:
            status, result, _ = other.call("POST", f"{PREFIX}/knowledge/resolve", {"request": {"key": "policy", "candidate_ids": [item]}, "subject": "alice"})
            self.assertEqual(status, 200)
            self.assertEqual(result["decision"], "reason")
        finally:
            other.close()
        self.srv.server.shutdown()
        self.srv.server.server_close()
        self.srv.graph.log.close()
        self.srv.graph = open_brain(self.srv.dir, durable=False)
        self.srv.graph.clock = lambda: 1000.0
        self.srv.server = make_server(self.srv.graph, TOKEN, NAME, host="127.0.0.1", port=0, admin_token=ADMIN)
        self.srv.thread = threading.Thread(target=self.srv.server.serve_forever, daemon=True)
        self.srv.thread.start()
        self.assertEqual(self.resolve()["answer"], {"secret": "private-value"})
        self.post("revoke", {"id": item}, admin=True)
        self.assertEqual(self.resolve()["decision"], "reason")

    def test_mcp_local_http_parity_and_admin_gate(self):
        host, port = self.srv.server.server_address[:2]
        for backend in (LocalBackend(self.srv.graph), HttpBackend(f"http://{host}:{port}", NAME, TOKEN, ADMIN)):
            restricted = McpServer(backend)
            listed = restricted.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
            self.assertIn("brain_resolve_knowledge", [tool["name"] for tool in listed])
            self.assertNotIn("brain_publish_knowledge", [tool["name"] for tool in listed])
            denied = restricted.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "brain_publish_knowledge", "arguments": {"id": "x", "valid_until": 2000}}})
            self.assertIn("error", denied)
            self.event["event_id"] = type(backend).__name__
            item = backend.call("brain_observe_knowledge", {"event": self.event, "subject": "alice"})["id"]
            backend.call("brain_publish_knowledge", {"id": item, "valid_until": 2000})
            result = backend.call("brain_resolve_knowledge", {"request": {"key": "policy"}, "subject": "alice"})
            self.assertEqual(result["answer"], {"secret": "private-value"})
            backend.call("brain_knowledge_feedback", {"event_id": type(backend).__name__, "id": item, "subject": "alice", "outcome": "accepted"})
            backend.call("brain_revoke_knowledge", {"id": item})
            self.assertEqual(backend.call("brain_resolve_knowledge", {"request": {"key": "policy"}, "subject": "alice"})["decision"], "reason")

    def test_mcp_error_parity_and_disabled_http_admin(self):
        host, port = self.srv.server.server_address[:2]
        backends = (LocalBackend(self.srv.graph), HttpBackend(f"http://{host}:{port}", NAME, TOKEN, ADMIN))
        for tool, body, code in (
            ("brain_observe_knowledge", {"event": self.event, "subject": "alice", "private-value": True}, "bad_request"),
            ("brain_publish_knowledge", {"id": "private-value", "valid_until": 2000}, "not_found"),
            ("brain_resolve_knowledge", {"request": {"key": "policy", "episode": "private-value"}, "subject": "alice"}, "forbidden"),
            ("brain_resolve_knowledge", {"request": {"key": "policy", "candidate_ids": ["private-value"] * 65}, "subject": "alice"}, "too_large"),
        ):
            errors = []
            for backend in backends:
                with self.assertRaises(McpToolError) as caught:
                    backend.call(tool, body)
                errors.append(caught.exception.to_dict())
            self.assertEqual(errors[0], errors[1])
            self.assertEqual(errors[0]["code"], code)
            self.assertNotIn("private-value", json.dumps(errors))
        backend = HttpBackend(f"http://{host}:{port}", NAME, TOKEN)
        with self.assertRaises(McpToolError) as caught:
            backend.call("brain_revoke_knowledge", {"id": "private-value"})
        self.assertEqual(caught.exception.code, "forbidden")

    def test_deep_json_limit_has_content_free_transport_parity(self):
        host, port = self.srv.server.server_address[:2]
        backends = (LocalBackend(self.srv.graph), HttpBackend(f"http://{host}:{port}", NAME, TOKEN, ADMIN))
        nested = {"private-value": True}
        for _index in range(40):
            nested = {"nested": nested}
        self.event["claim"]["value"] = nested
        before = self.srv.graph.seq
        for backend in backends:
            with self.assertRaises(McpToolError) as caught:
                backend.call("brain_observe_knowledge", {"event": self.event, "subject": "alice"})
            self.assertEqual(caught.exception.code, "too_large")
            self.assertNotIn("private-value", str(caught.exception))
        self.assertEqual(before, self.srv.graph.seq)

    def test_event_depth_and_byte_limits_exclude_transport_envelope(self):
        host, port = self.srv.server.server_address[:2]
        backends = (LocalBackend(self.srv.graph), HttpBackend(f"http://{host}:{port}", NAME, TOKEN, ADMIN))
        nested = {"sentinel": True}
        for _index in range(13):
            nested = {"nested": nested}
        self.event["claim"]["value"] = nested
        expected = KnowledgeBrain(self.srv.graph).observe(self.event, subject="alice")
        for backend in backends:
            result = backend.call("brain_observe_knowledge", {"event": self.event, "subject": "alice"})
            self.assertEqual(result["id"], expected["id"])
            self.assertTrue(result["replayed"])
        self.event["event_id"] = "byte-boundary"
        self.event["claim"]["value"] = {"text": ""}
        encoded = json.dumps(self.event, sort_keys=True, separators=(",", ":")).encode()
        self.event["claim"]["value"]["text"] = "x" * (32768 - len(encoded))
        expected = KnowledgeBrain(self.srv.graph).observe(self.event, subject="alice")
        for backend in backends:
            self.assertEqual(backend.call("brain_observe_knowledge", {"event": self.event, "subject": "alice"})["id"], expected["id"])
        self.event["claim"]["value"]["text"] += "x"
        for backend in backends:
            with self.assertRaises(McpToolError) as caught:
                backend.call("brain_observe_knowledge", {"event": self.event, "subject": "alice"})
            self.assertEqual(caught.exception.code, "too_large")


if __name__ == "__main__":
    unittest.main()