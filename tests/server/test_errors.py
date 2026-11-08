"""Every row of the error table, and nothing refused reaching the library: the event log doesn't grow."""

import http.client
import json
import logging
import socket
import unittest
from unittest import mock

from neurons import EpisodeBrain

from server.support import DRINKS, NAME, TOKEN, Running

B = f"/v1/brains/{NAME}"


class ErrorTest(unittest.TestCase):
    def setUp(self):
        self.srv = Running()
        self.lib = EpisodeBrain(self.srv.graph)
        self.ep = self.lib.open_episode("visit", context={"table": "4"})
        self.E = f"{B}/episodes/{self.ep}"

    def tearDown(self):
        self.srv.close()

    def refused(self, status, code, method, path, body=None, **kw):
        """The request gets ``status``/``code`` in the error shape and writes nothing."""
        before = self.srv.graph.log.count
        s, p, h = self.srv.call(method, path, body=body, **kw)
        self.assertEqual(s, status, p)
        self.assertIsInstance(p, dict)
        self.assertEqual(p.get("code"), code, p)
        self.assertIsInstance(p.get("error"), str)
        self.assertEqual(self.srv.graph.log.count, before, f"a refused {method} {path} wrote to the log")
        return p


class BadRequestTest(ErrorTest):
    def test_bodies_that_arent_a_json_object(self):
        for raw in (b"{not json", b"[1, 2]", b'"visit"', b"null", b"\xff\xfe", b'{"kind": NaN}',
                    b'{"kind": "visit", "context": {"n": Infinity}}'):
            with self.subTest(raw=raw):
                self.refused(400, "bad_request", "POST", f"{B}/episodes", raw=raw)

    def test_open(self):
        for body in ({}, {"kind": ""}, {"kind": 3}, {"kind": "a:b"}, {"kind": "visit", "context": [1]},
                     {"kind": "visit", "context": "x"}, {"kind": "visit", "subject": 5},
                     {"kind": "visit", "subject": ""},
                     {"kind": "visit", "zzz": 1}):
            with self.subTest(body=body):
                self.refused(400, "bad_request", "POST", f"{B}/episodes", body)

    def test_record(self):
        for body in ({}, {"kind": 1}, {"kind": "said", "data": "text"}, {"kind": "said", "mentions": "allergen:dairy"},
                     {"kind": "said", "mentions": [1]}, {"kind": "said", "mentions": [""]}, {"kind": "said", "at": 5}):
            with self.subTest(body=body):
                self.refused(400, "bad_request", "POST", f"{self.E}/record", body)

    def test_suggest(self):
        for body in ({"candidates": DRINKS}, {"need": "drink"}, {"need": 2, "candidates": DRINKS},
                     {"need": "drink", "candidates": "drink:espresso"}, {"need": "drink", "candidates": {"a": 1}},
                     {"need": "drink", "candidates": ["drink:espresso"]},
                     {"need": "drink", "candidates": [{"prior": 1}]},
                     {"need": "drink", "candidates": [{"item": "drink:espresso", "score": 1}]},
                     {"need": "drink", "candidates": DRINKS, "for": 3},
                     {"need": "drink", "candidates": DRINKS, "query": "drinks_not_ordered"}):
            with self.subTest(body=body):
                self.refused(400, "bad_request", "POST", f"{self.E}/suggest", body)

    def test_commit(self):
        for body in ({}, {"item": 3}, {"item": "drink:espresso", "qty": 0}, {"item": "drink:espresso", "qty": 1.5},
                     {"item": "drink:espresso", "qty": True}, {"item": "drink:espresso", "qty": "2"},
                     {"item": "drink:espresso", "depends_on": ["drink:espresso"]}):
            with self.subTest(body=body):
                self.refused(400, "bad_request", "POST", f"{self.E}/commit", body)

    def test_settle_close_and_withdraw(self):
        sid = self.lib.suggest(self.ep, "drink", DRINKS)["suggestion"]
        cid = self.lib.commit(self.ep, "drink:oat_latte")["commitment"]["id"]
        for body in ({}, {"outcome": "maybe"}, {"outcome": 1}, {"outcome": "lapsed", "why": "x"}):
            with self.subTest(settle=body):
                self.refused(400, "bad_request", "POST", f"{self.E}/suggestions/{sid}", body)
        for body in ({}, {"outcome": ""}, {"outcome": 7}, {"outcome": "paid", "x": 1}):
            with self.subTest(close=body):
                self.refused(400, "bad_request", "POST", f"{self.E}/close", body)
        self.refused(400, "bad_request", "POST", f"{self.E}/commitments/{cid}/withdraw", {"reason": "x"})

    def test_json_nested_too_deep(self):
        raw = b'{"kind": "visit", "context": ' + b'{"a": ' * 5000 + b'1' + b'}' * 5001
        self.assertLess(len(raw), 64 * 1024)
        self.refused(400, "bad_request", "POST", f"{B}/episodes", raw=raw)

    def test_a_qty_a_javascript_client_cant_hold(self):
        for qty in (2 ** 53, int("9" * 400)):
            with self.subTest(qty=qty):
                self.refused(400, "bad_request", "POST", f"{self.E}/commit", {"item": "drink:espresso", "qty": qty})
        s, p, _ = self.srv.call("POST", f"{self.E}/commit", {"item": "drink:espresso", "qty": 2 ** 53 - 1})
        self.assertEqual(s, 200, p)

    def test_null_is_absent_for_optional_fields_and_missing_for_required_ones(self):
        s, p, _ = self.srv.call("POST", f"{B}/episodes", {"kind": "visit", "context": None, "subject": None})
        self.assertEqual((s, p["props"], p["subject"]), (201, {}, None), p)
        ok = [("record", {"kind": "said", "data": None, "mentions": None}),
              ("suggest", {"need": "drink", "candidates": [{"item": "drink:espresso", "prior": None}], "for": None}),
              ("commit", {"item": "drink:espresso", "qty": None})]
        for path, body in ok:
            with self.subTest(path=path):
                s, p, _ = self.srv.call("POST", f"{self.E}/{path}", body)
                self.assertEqual(s, 200, p)
        for path, body in (("record", {"kind": None}), ("commit", {"item": None}), ("close", {"outcome": None}),
                           ("suggest", {"need": "drink", "candidates": None})):
            with self.subTest(required=path):
                self.refused(400, "bad_request", "POST", f"{self.E}/{path}", body)
        self.refused(400, "bad_request", "POST", f"{B}/episodes", {"kind": None})

    def test_list_filters(self):
        for q in ("?status=bogus", "?status=", "?order=asc", "?kind=", "?props.=4", "?status=open&status=closed"):
            with self.subTest(q=q):
                self.refused(400, "bad_request", "GET", f"{B}/episodes{q}")

    def test_a_body_without_a_valid_length(self):
        for length in ("abc", "-1", "\u00b2", "1.5"):
            with self.subTest(length=length):
                conn = http.client.HTTPConnection(*self.srv.server.server_address[:2], timeout=10)
                try:
                    conn.putrequest("POST", f"{B}/episodes")
                    conn.putheader("Authorization", f"Bearer {TOKEN}")
                    conn.putheader("Content-Length", length)
                    conn.endheaders()
                    r = conn.getresponse()
                    self.assertEqual((r.status, json.loads(r.read())["code"]), (400, "bad_request"))
                finally:
                    conn.close()


class OddRequestTest(ErrorTest):
    def raw(self, data):
        sock = socket.create_connection(self.srv.server.server_address[:2], timeout=10)
        try:
            sock.sendall(data)
            reply = b""
            while chunk := sock.recv(65536):
                reply += chunk
        finally:
            sock.close()
        head, _, body = reply.partition(b"\r\n\r\n")
        return int(head.split(b" ")[1]), head, body

    def test_head_and_options_answer_json_and_log_one_line(self):
        for method in ("HEAD", "OPTIONS"):
            with self.subTest(method=method), self.assertLogs("neurons.server", "INFO") as logs:
                s, p, h = self.srv.call(method, f"{B}/episodes")
                self.assertEqual(s, 404)
                self.assertTrue(h["content-type"].startswith("application/json"), h)
                if method == "OPTIONS":
                    self.assertEqual(p["code"], "not_found")
            self.assertEqual(len(logs.records), 1)

    def test_requests_the_parser_refuses_answer_json_and_log_one_line(self):
        cases = [(b"GARBAGE\r\n\r\n", 400, "bad_request"),
                 (b"GET /v1/health HTTP/9.9\r\n\r\n", 400, "bad_request"),
                 (b"BREW /v1/health HTTP/1.1\r\nHost: x\r\n\r\n", 404, "not_found"),
                 (b"GET /v1/health HTTP/1.1\r\nHost: x\r\nX-Long: " + b"a" * 70000 + b"\r\n\r\n", 413, "too_large")]
        for data, status, code in cases:
            with self.subTest(data=data[:30]), self.assertLogs("neurons.server", "INFO") as logs:
                got, head, body = self.raw(data)
                self.assertEqual(got, status, head)
                self.assertIn(b"application/json", head)
                self.assertEqual(json.loads(body)["code"], code)
            self.assertEqual([json.loads(r.getMessage())["status"] for r in logs.records], [status])

    def test_a_non_finite_number_in_context_or_data_is_refused_by_the_wrapper(self):
        with mock.patch.object(EpisodeBrain, "open_episode") as opened, \
                mock.patch.object(EpisodeBrain, "record") as recorded:
            self.refused(400, "bad_request", "POST", f"{B}/episodes", raw=b'{"kind": "visit", "context": {"n": 1e400}}')
            self.refused(400, "bad_request", "POST", f"{self.E}/record",
                         raw=b'{"kind": "said", "data": {"list": [1, 2, -1e400]}}')
        opened.assert_not_called()
        recorded.assert_not_called()


class NotFoundTest(ErrorTest):
    def test_unknown_episode_commitment_and_suggestion(self):
        for method, path, body in (("GET", f"{B}/episodes/visit:9999", None),
                                   ("GET", f"{B}/episodes/order:0001", None),
                                   ("GET", f"{B}/episodes/cafe:main", None),
                                   ("POST", f"{B}/episodes/visit:9999/record", {"kind": "said"}),
                                   ("POST", f"{B}/episodes/visit:9999/close", {"outcome": "paid"}),
                                   ("POST", f"{self.E}/commitments/{self.ep}:c009/withdraw", {}),
                                   ("POST", f"{self.E}/suggestions/{self.ep}:s009", {"outcome": "lapsed"})):
            with self.subTest(route=f"{method} {path}"):
                self.refused(404, "not_found", method, path, body)


class ConflictTest(ErrorTest):
    def test_a_vetoed_commit_carries_the_item_and_the_reason(self):
        self.lib.record(self.ep, "declares_allergy", mentions=["allergen:dairy"])
        p = self.refused(409, "vetoed", "POST", f"{self.E}/commit", {"item": "drink:flat_white"})
        self.assertEqual(p["item"], "drink:flat_white")
        self.assertIn("constraint:allergens", p["reason"])

    def test_a_vetoed_commit_carries_on_fail_from_constraint_props(self):
        from neurons.episodes import declare_constraint
        from neurons.graph import FACT
        declare_constraint(self.srv.graph, "constraint:allergens", paths=[["contains", "has_allergen"]],
                           record="declares_allergy", on_fail="refuse_with_alternative")
        self.lib.record(self.ep, "declares_allergy", mentions=["allergen:dairy"])
        p = self.refused(409, "vetoed", "POST", f"{self.E}/commit", {"item": "drink:flat_white"})
        self.assertEqual(p["on_fail"], "refuse_with_alternative")

    def test_writes_to_a_closed_episode(self):
        sid = self.lib.suggest(self.ep, "drink", DRINKS)["suggestion"]
        self.lib.close_episode(self.ep, "paid")
        for path, body in (("record", {"kind": "said"}), ("suggest", {"need": "drink", "candidates": DRINKS}),
                           ("commit", {"item": "drink:espresso"}), (f"suggestions/{sid}", {"outcome": "lapsed"}),
                           ("close", {"outcome": "left"})):
            with self.subTest(path=path):
                self.refused(409, "episode_closed", "POST", f"{self.E}/{path}", body)

    def test_settling_twice(self):
        sid = self.lib.suggest(self.ep, "drink", DRINKS)["suggestion"]
        self.lib.settle(self.ep, sid, "lapsed")
        self.refused(409, "already_settled", "POST", f"{self.E}/suggestions/{sid}", {"outcome": "accepted"})


class UnprocessableTest(ErrorTest):
    def test_neurons_that_dont_exist(self):
        for path, body in (("record", {"kind": "said", "mentions": ["allergen:nope"]}),
                           ("suggest", {"need": "drink", "candidates": [{"item": "drink:gone", "prior": 1}]}),
                           ("suggest", {"need": "drink", "candidates": DRINKS, "for": "cake:gone"}),
                           ("commit", {"item": "drink:gone"})):
            with self.subTest(path=path, body=body):
                self.refused(422, "unknown_neuron", "POST", f"{self.E}/{path}", body)

    def test_priors_that_arent_finite_numbers(self):
        for prior in ("x", True, [1], {"v": 1}):
            with self.subTest(prior=prior):
                body = {"need": "drink", "candidates": [{"item": "drink:espresso", "prior": prior}]}
                self.refused(422, "bad_prior", "POST", f"{self.E}/suggest", body)
        overflow = b'{"need": "drink", "candidates": [{"item": "drink:espresso", "prior": 1e400}]}'  # parses to inf
        self.refused(422, "bad_prior", "POST", f"{self.E}/suggest", raw=overflow)
        huge = b'{"need": "drink", "candidates": [{"item": "drink:espresso", "prior": ' + b"9" * 400 + b"}]}"
        self.refused(422, "bad_prior", "POST", f"{self.E}/suggest", raw=huge)


class TooLargeTest(ErrorTest):
    def test_a_body_over_64_kb_is_read_and_refused(self):
        body = json.dumps({"kind": "said", "data": {"t": "x" * 70_000}}).encode()
        self.refused(413, "too_large", "POST", f"{self.E}/record", raw=body)

    def test_exactly_64_kb_is_accepted(self):
        pad = 64 * 1024 - len(json.dumps({"kind": "said", "data": {"t": ""}}))
        body = json.dumps({"kind": "said", "data": {"t": "x" * pad}}).encode()
        self.assertEqual(len(body), 64 * 1024)
        self.assertEqual(self.srv.call("POST", f"{self.E}/record", raw=body)[0], 200)

    def test_a_refused_token_still_reads_the_body(self):
        body = json.dumps({"kind": "said", "data": {"t": "x" * 50_000}}).encode()
        s, p, _ = self.srv.call("POST", f"{self.E}/record", raw=body, token="wrong")
        self.assertEqual((s, p["code"]), (401, "unauthorized"))


class InternalErrorTest(ErrorTest):
    def test_an_unexpected_exception_is_500_with_one_line_and_the_traceback_elsewhere(self):
        with mock.patch.object(EpisodeBrain, "episode", side_effect=RuntimeError("boom with guest data")), \
                self.assertLogs("neurons.server", "INFO") as lines, self.assertLogs("neurons.errors", "ERROR") as errs:
            s, p, _ = self.srv.call("GET", self.E)
        self.assertEqual((s, p), (500, {"error": "internal error", "code": "internal"}))
        self.assertEqual(len(lines.records), 1, lines.output)
        self.assertEqual(json.loads(lines.records[0].getMessage())["status"], 500)
        self.assertNotIn("boom with guest data", lines.output[0])
        self.assertEqual(len(errs.records), 1)
        self.assertFalse(logging.getLogger("neurons.errors").name.startswith("neurons.server"))

    def test_a_key_error_that_isnt_a_missing_episode_is_a_bug_not_a_404(self):
        with mock.patch.object(EpisodeBrain, "episode", side_effect=KeyError("pending_suggestion")), \
                self.assertLogs("neurons.errors", "ERROR"):
            s, p, _ = self.srv.call("GET", self.E)
        self.assertEqual((s, p["code"]), (500, "internal"))


if __name__ == "__main__":
    unittest.main()
