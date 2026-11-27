import json
import threading
import time
import unittest
from unittest import mock

import neurons
from neurons import EpisodeBrain

from server.support import NAME, TOKEN, Running

ROUTES = [("GET", "/v1/health"), ("GET", f"/v1/brains/{NAME}"), ("GET", f"/v1/brains/{NAME}/episodes"),
          ("POST", f"/v1/brains/{NAME}/episodes"), ("GET", "/v1/nowhere")]

NON_HEALTH_ROUTES = [("GET", f"/v1/brains/{NAME}"), ("GET", f"/v1/brains/{NAME}/episodes"),
                     ("POST", f"/v1/brains/{NAME}/episodes"), ("GET", "/v1/nowhere")]


class ServerTest(unittest.TestCase):
    token = TOKEN

    def setUp(self):
        self.srv = Running(token=self.token)

    def tearDown(self):
        self.srv.close()

    def assertError(self, result, status, code):
        s, p, h = result
        self.assertEqual(s, status, p)
        self.assertIsInstance(p, dict)
        self.assertEqual(p.get("code"), code, p)
        self.assertIsInstance(p.get("error"), str)
        self.assertTrue(h["content-type"].startswith("application/json"), h)


class NoTokenConfiguredTest(ServerTest):
    token = None

    def test_every_non_health_route_is_forbidden(self):
        for method, path in NON_HEALTH_ROUTES:
            with self.subTest(route=f"{method} {path}"):
                self.assertError(self.srv.call(method, path, body={} if method == "POST" else None), 403, "forbidden")

    def test_health_is_open_even_without_a_configured_token(self):
        self.assertEqual(self.srv.call("GET", "/v1/health")[:2], (200, {"ok": True}))
        self.assertEqual(self.srv.call("GET", "/v1/health", token="anything")[:2], (200, {"ok": True}))

    def test_no_bearer_token_opens_it(self):
        # Health is now token-optional: even with no token configured, any token (or none) gets 200.
        self.assertEqual(self.srv.call("GET", "/v1/health", token="anything")[:2], (200, {"ok": True}))
        self.assertEqual(self.srv.call("GET", "/v1/health", token="")[:2], (200, {"ok": True}))

    def test_an_empty_token_counts_as_none(self):
        empty = Running(token="")
        try:
            # Health is token-optional; an empty configured token still opens health.
            self.assertEqual(empty.call("GET", "/v1/health", token="")[:2], (200, {"ok": True}))
        finally:
            empty.close()


class AuthenticationTest(ServerTest):
    def test_missing_or_wrong_token_is_401_on_every_route(self):
        for method, path in NON_HEALTH_ROUTES:
            for token in (None, "wrong", TOKEN + "x", TOKEN[:-1]):
                with self.subTest(route=f"{method} {path}", token=token):
                    body = {} if method == "POST" else None
                    self.assertError(self.srv.call(method, path, body=body, token=token), 401, "unauthorized")

    def test_only_the_exact_bearer_header_is_accepted(self):
        # Health bypasses auth; test the brain route instead.
        brain_path = f"/v1/brains/{NAME}"
        for header in (TOKEN, f"bearer {TOKEN}", f"Basic {TOKEN}", f"Bearer  {TOKEN}", f"Bearer {TOKEN} "):
            with self.subTest(header=header):
                result = self.srv.call("GET", brain_path, token=None, headers={"Authorization": header})
                self.assertError(result, 401, "unauthorized")

    def test_the_right_token_opens_health(self):
        self.assertEqual(self.srv.call("GET", "/v1/health")[:2], (200, {"ok": True}))

    def test_health_returns_200_without_token(self):
        s, p, _ = self.srv.call("GET", "/v1/health", token=None)
        self.assertEqual((s, p), (200, {"ok": True}))

    def test_health_ignores_wrong_token(self):
        s, p, _ = self.srv.call("GET", "/v1/health", token="wrong-token")
        self.assertEqual((s, p), (200, {"ok": True}))

    def test_the_token_is_compared_in_constant_time(self):
        with mock.patch("neurons.server.secrets.compare_digest", wraps=__import__("secrets").compare_digest) as cd:
            self.assertEqual(self.srv.call("GET", f"/v1/brains/{NAME}")[0], 200)
            self.assertEqual(self.srv.call("GET", f"/v1/brains/{NAME}", token="wrong")[0], 401)
        self.assertEqual(cd.call_count, 2)


class ReadinessAndRoutingTest(ServerTest):
    def test_get_brain_reports_readiness(self):
        brain = EpisodeBrain(self.srv.graph)
        brain.open_episode("visit")
        closed = brain.open_episode("visit")
        brain.close_episode(closed, "paid")
        s, p, _ = self.srv.call("GET", f"/v1/brains/{NAME}")
        self.assertEqual(s, 200, p)
        self.assertEqual(p["brain"], NAME)
        self.assertEqual(p["version"], neurons.__version__)
        self.assertEqual(p["open_episodes"], 1)
        self.assertEqual(p["stats"], json.loads(json.dumps(self.srv.graph.stats())))

    def test_an_unknown_brain_is_404(self):
        self.assertError(self.srv.call("GET", "/v1/brains/other"), 404, "not_found")
        self.assertError(self.srv.call("GET", "/v1/brains/other/episodes"), 404, "not_found")

    def test_an_unknown_route_or_method_is_404_json(self):
        for method, path in (("GET", "/"), ("GET", "/v2/health"), ("POST", "/v1/health"), ("PUT", f"/v1/brains/{NAME}"),
                             ("DELETE", f"/v1/brains/{NAME}"), ("PATCH", "/v1/health"),
                             ("POST", f"/v1/brains/{NAME}/episodes/visit:0001/unknown")):
            with self.subTest(route=f"{method} {path}"):
                self.assertError(self.srv.call(method, path, body={} if method != "GET" else None), 404, "not_found")


class LogLineTest(ServerTest):
    def test_one_json_line_per_request_without_token_or_body(self):
        calls = [("GET", "/v1/health", None, TOKEN), ("GET", "/v1/health", None, "wrong"),
                 ("GET", f"/v1/brains/{NAME}", None, TOKEN), ("GET", "/v1/nowhere", None, TOKEN),
                 ("POST", f"/v1/brains/{NAME}/episodes/visit:0001/unknown", {"note": "secret body text"}, TOKEN)]
        with self.assertLogs("neurons.server", "INFO") as logs:
            for method, path, body, token in calls:
                self.srv.call(method, path, body=body, token=token)
        self.assertEqual(len(logs.output), len(calls), logs.output)
        lines = [json.loads(r.getMessage()) for r in logs.records]
        for line in lines:
            self.assertEqual(set(line), {"brain", "episode", "op", "caller", "status", "ms", "replayed"}, line)
            self.assertIsInstance(line["ms"], (int, float))
            self.assertIs(line["replayed"], False)
        # Health is token-optional: both calls return 200, the brain call returns 200, then two 404s.
        self.assertEqual([l["status"] for l in lines], [200, 200, 200, 404, 404])
        self.assertEqual([l["op"] for l in lines][:3], ["health", "health", "brain"])
        self.assertEqual(lines[2]["brain"], NAME)
        self.assertEqual([l["caller"] for l in lines], [None, None, "brain", "brain", "brain"])  # health has none
        for record in logs.records:
            for secret in (TOKEN, "wrong", "secret body text"):
                self.assertNotIn(secret, record.getMessage())


class WaitingLock:
    """The brain's lock, reporting when another thread starts waiting for it."""

    def __init__(self, lock):
        self.lock = lock
        self.waiting = threading.Event()

    def acquire(self, *args, **kwargs):
        self.waiting.set()
        return self.lock.acquire(*args, **kwargs)

    def release(self):
        self.lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


class ShutdownTest(unittest.TestCase):
    def test_an_in_flight_request_finishes_before_server_close_returns(self):
        srv = Running()
        real = srv.graph.lock
        result = {}
        real.acquire()
        try:
            srv.graph.lock = WaitingLock(real)
            client = threading.Thread(target=lambda: result.update(r=srv.call("GET", f"/v1/brains/{NAME}")))
            client.start()
            self.assertTrue(srv.graph.lock.waiting.wait(5), "the request never reached the brain's lock")
            srv.server.shutdown()
            closing = threading.Thread(target=srv.server.server_close)
            closing.start()
            closing.join(0.3)
            self.assertTrue(closing.is_alive(), "server_close returned while a request was in flight")
        finally:
            real.release()
        closing.join(5)
        client.join(5)
        self.assertFalse(closing.is_alive())
        self.assertEqual(result["r"][0], 200, result)
        srv.graph.lock = real
        srv.graph.log.close()


class TokenFormTest(unittest.TestCase):
    def test_a_token_that_cannot_travel_in_a_header_is_refused_at_start(self):
        from neurons.server import make_server
        from server.support import seed
        g = seed(neurons.Graph())
        for token in ("caf\u00e9-token", "two words\n", " padded", "tab\tinside"):
            with self.subTest(token=token):
                with self.assertRaises(ValueError):
                    make_server(g, token, NAME)

    def test_negative_timeouts_are_refused_at_start(self):
        from neurons.server import make_server
        from server.support import seed
        g = seed(neurons.Graph())
        for kwargs in ({"lock_timeout": -1}, {"request_timeout": -5}, {"request_timeout": 0}):
            with self.subTest(**kwargs):
                with self.assertRaises(ValueError):
                    make_server(g, TOKEN, NAME, **kwargs)


if __name__ == "__main__":
    unittest.main()
