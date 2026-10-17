"""Idempotency keys, the candidate limit, and the brain's lock budget (503 with Retry-After)."""

import json
import threading
import unittest

from neurons import EpisodeBrain

from server.support import DRINKS, NAME, Running

B = f"/v1/brains/{NAME}"


class LimitTest(unittest.TestCase):
    lock_timeout = 2.0

    def setUp(self):
        self.srv = Running(lock_timeout=self.lock_timeout)
        self.lib = EpisodeBrain(self.srv.graph)
        self.ep = self.lib.open_episode("visit")
        self.E = f"{B}/episodes/{self.ep}"

    def tearDown(self):
        self.srv.close()

    def call(self, method, path, body=None, key=None):
        return self.srv.call(method, path, body=body, headers={"Idempotency-Key": key} if key is not None else None)

    def assertCode(self, result, status, code):
        s, p, _ = result
        self.assertEqual((s, p.get("code")), (status, code), p)


class IdempotencyTest(LimitTest):
    def replays(self, path, body, key):
        s, first, _ = self.call("POST", f"{self.E}/{path}", body, key)
        self.assertEqual(s, 200, first)
        self.assertNotIn("replayed", first)
        before = self.srv.graph.log.count
        with self.assertLogs("neurons.server", "INFO") as logs:
            s, again, _ = self.call("POST", f"{self.E}/{path}", body, key)
        self.assertEqual(s, 200, again)
        self.assertEqual(again, dict(first, replayed=True))
        self.assertEqual(self.srv.graph.log.count, before, f"a replayed {path} wrote to the log")
        self.assertIs(json.loads(logs.records[0].getMessage())["replayed"], True)
        return first

    def test_record_commit_settle_and_close_replay_the_first_result(self):
        self.replays("record", {"kind": "said", "data": {"text": "hi"}}, "rec-1")
        sid = self.lib.suggest(self.ep, "drink", DRINKS)["suggestion"]
        self.replays(f"suggestions/{sid}", {"outcome": "lapsed"}, "set-1")
        self.replays("commit", {"item": "drink:espresso"}, "com-1")
        self.replays("close", {"outcome": "paid"}, "clo-1")

    def test_a_retried_commit_doesnt_order_twice(self):
        for _ in range(3):
            self.call("POST", f"{self.E}/commit", {"item": "drink:espresso"}, "order-espresso")
        self.assertEqual(len(self.lib.episode(self.ep)["commitments"]), 1)

    def test_a_key_reused_for_another_operation_is_a_conflict(self):
        self.call("POST", f"{self.E}/commit", {"item": "drink:espresso"}, "k-1")
        before = self.srv.graph.log.count
        for path, body in (("record", {"kind": "said"}), ("close", {"outcome": "paid"})):
            with self.subTest(path=path):
                self.assertCode(self.call("POST", f"{self.E}/{path}", body, "k-1"), 409, "idempotency_conflict")
        self.assertEqual(self.srv.graph.log.count, before)
        self.assertEqual(self.lib.episode(self.ep)["status"], "open")

    def test_keys_belong_to_one_episode(self):
        other = self.lib.open_episode("visit")
        self.call("POST", f"{self.E}/commit", {"item": "drink:espresso"}, "shared")
        s, p, _ = self.call("POST", f"{B}/episodes/{other}/commit", {"item": "drink:espresso"}, "shared")
        self.assertEqual(s, 200, p)
        self.assertNotIn("replayed", p)

    def test_after_the_close_only_close_replays(self):
        self.call("POST", f"{self.E}/record", {"kind": "said"}, "rec-1")
        self.call("POST", f"{self.E}/close", {"outcome": "paid"}, "clo-1")
        self.assertCode(self.call("POST", f"{self.E}/record", {"kind": "said"}, "rec-1"), 409, "episode_closed")
        self.assertIs(self.call("POST", f"{self.E}/close", {"outcome": "paid"}, "clo-1")[1]["replayed"], True)

    def test_bad_keys_and_keys_where_they_mean_nothing(self):
        before = self.srv.graph.log.count
        for key in ("", "k" * 129, "café", "tab\tkey"):
            with self.subTest(key=key):
                self.assertCode(self.call("POST", f"{self.E}/commit", {"item": "drink:espresso"}, key),
                                400, "bad_request")
        sid = self.lib.suggest(self.ep, "drink", DRINKS)["suggestion"]
        before = self.srv.graph.log.count
        for method, path, body in (("POST", f"{B}/episodes", {"kind": "visit"}),
                                   ("POST", f"{self.E}/suggest", {"need": "drink", "candidates": DRINKS}),
                                   ("POST", f"{self.E}/commitments/{self.ep}:c001/withdraw", {})):
            with self.subTest(path=path):
                self.assertCode(self.call(method, path, body, "k-x"), 400, "bad_request")
        self.assertEqual(self.srv.graph.log.count, before)
        self.assertEqual(self.call("GET", self.E, key="ignored-on-reads")[0], 200)
        self.assertEqual(self.call("POST", f"{self.E}/commit", {"item": "drink:espresso"}, "k" * 128)[0], 200)
        del sid


class KeyEdgeTest(LimitTest):
    def test_a_retry_replays_even_when_its_neuron_is_gone_since(self):
        first = self.call("POST", f"{self.E}/commit", {"item": "drink:espresso"}, "c-1")[1]
        self.srv.graph.add_node("allergen:soy", "allergen", "fact")
        self.call("POST", f"{self.E}/record", {"kind": "said", "mentions": ["allergen:soy"]}, "r-1")
        self.srv.graph.delete_node("allergen:soy", cascade=True)
        s, p, _ = self.call("POST", f"{self.E}/record", {"kind": "said", "mentions": ["allergen:soy"]}, "r-1")
        self.assertEqual((s, p.get("replayed")), (200, True), p)
        self.assertEqual(self.call("POST", f"{self.E}/commit", {"item": "drink:espresso"}, "c-1")[1],
                         dict(first, replayed=True))

    def test_a_fact_neuron_named_like_an_episode_is_not_an_episode(self):
        for keys in ({"k-1": {"op": "record", "result": {}}}, "not a dict"):
            with self.subTest(keys=keys):
                self.srv.graph.add_node("visit:0042", "episode", "fact", keys=keys)
                self.assertCode(self.call("POST", f"{B}/episodes/visit:0042/commit", {"item": "drink:espresso"},
                                          "k-1"), 404, "not_found")


class BacklogTest(unittest.TestCase):
    def test_the_listen_backlog_takes_a_busy_evening(self):
        """socketserver's default backlog is 5: a dozen clients connecting at once waited for SYN retransmits (a
        client-side p99 of 73-100 ms at 12 parallel tables, against the design's 50 ms; 15 ms with 128)."""
        from neurons.server import BrainServer
        self.assertGreaterEqual(BrainServer.request_queue_size, 128)

    def test_many_clients_at_once_are_all_answered(self):
        srv = Running()
        try:
            results = []
            threads = [threading.Thread(target=lambda: results.append(srv.call("GET", "/v1/health")[0]))
                       for _ in range(48)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
            self.assertEqual(results, [200] * 48)
        finally:
            srv.close()


class CandidateLimitTest(LimitTest):
    def test_more_than_200_candidates_is_413_and_200_is_fine(self):
        many = [{"item": "drink:espresso", "prior": 0.1}] * 201
        before = self.srv.graph.log.count
        self.assertCode(self.call("POST", f"{self.E}/suggest", {"need": "drink", "candidates": many}), 413,
                        "too_large")
        self.assertEqual(self.srv.graph.log.count, before)
        s, p, _ = self.call("POST", f"{self.E}/suggest", {"need": "drink", "candidates": many[:200]})
        self.assertEqual(s, 200, p)


class BusyTest(LimitTest):
    lock_timeout = 0.2

    def test_every_route_that_needs_the_brain_answers_503_when_it_cant_take_the_lock(self):
        sid = self.lib.suggest(self.ep, "drink", DRINKS)["suggestion"]
        cid = self.lib.commit(self.ep, "drink:oat_latte")["commitment"]["id"]
        routes = [("GET", B, None), ("GET", f"{B}/episodes", None), ("GET", self.E, None),
                  ("POST", f"{B}/episodes", {"kind": "visit"}),
                  ("POST", f"{self.E}/record", {"kind": "said"}),
                  ("POST", f"{self.E}/suggest", {"need": "drink", "candidates": DRINKS}),
                  ("POST", f"{self.E}/commit", {"item": "drink:espresso"}),
                  ("POST", f"{self.E}/commitments/{cid}/withdraw", {}),
                  ("POST", f"{self.E}/suggestions/{sid}", {"outcome": "lapsed"}),
                  ("POST", f"{self.E}/close", {"outcome": "paid"})]
        before = self.srv.graph.log.count
        held = threading.Event()
        release = threading.Event()

        def hold():
            with self.srv.graph.lock:
                held.set()
                release.wait(30)

        holder = threading.Thread(target=hold)
        holder.start()
        try:
            held.wait(5)
            for method, path, body in routes:
                with self.subTest(route=f"{method} {path}"):
                    s, p, h = self.call(method, path, body)
                    self.assertEqual((s, p.get("code")), (503, "busy"), p)
                    self.assertEqual(h.get("retry-after"), "1")
            self.assertEqual(self.call("GET", "/v1/health")[0], 200)  # liveness needs no lock
        finally:
            release.set()
            holder.join(5)
        self.assertEqual(self.srv.graph.log.count, before)
        self.assertEqual(self.call("POST", f"{self.E}/record", {"kind": "said"})[0], 200)


if __name__ == "__main__":
    unittest.main()
