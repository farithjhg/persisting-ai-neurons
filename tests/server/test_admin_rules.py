"""The constraints and signals routes: the constraint/v1 form over HTTP, `enforced`, ownership, and a visit run on
rules declared over HTTP. Every error row they produce, and nothing refused reaching the library."""

import json
import threading
import unittest
import urllib.parse

import neurons
from neurons import EPISODIC, FACT, EpisodeBrain, declare_constraint, declare_signal, open_brain

from server.support import A, ADMIN, NAME, Running

B = f"/v1/brains/{NAME}"
ON_FAIL = {"suggest": "drop", "act": "refuse_with_alternative", "recheck": "cancel"}
ALLERGENS = {"shape": "path", "expect": "absent", "paths": [["contains", "has_allergen"]], "record": "declares_allergy",
             "engine": "constraint/v1", "owner": "usecase:cafe", "on_fail": ON_FAIL}
CATEGORIES = {"shape": "membership", "values": "subject.category", "allowed": ["drink", "cake"], "expect": "in",
              "engine": "constraint/v1", "owner": "tenant:r1", "on_fail": "drop"}
SIGNALS = {"signal:pairs": {"on": "accepted", "relation": "pairs_with", "delta": 0.5},
           "signal:declined": {"on": "rejected", "relation": "pairs_with", "delta": -0.3},
           "signal:ordered": {"on": "committed", "relation": "popular", "delta": 0.1, "src": "cafe:main"}}
DRINKS = [{"item": "drink:flat_white", "prior": 1.0}, {"item": "drink:espresso", "prior": 0.7},
          {"item": "drink:oat_latte", "prior": 0.6}]


def q(s):
    return urllib.parse.quote(s, safe="")


def facts(g):
    """The café's facts only: no rule is declared in Python."""
    for nid, typ in (("cafe:main", "cafe"), ("cake:carrot", "cake"), ("drink:flat_white", "drink"),
                     ("drink:espresso", "drink"), ("drink:oat_latte", "drink"), ("ingredient:milk", "ingredient"),
                     ("allergen:dairy", "allergen")):
        g.add_node(nid, typ, FACT)
    g.add_edge("drink:flat_white", "contains", "ingredient:milk", FACT)
    g.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)


class RulesTest(unittest.TestCase):
    lock_timeout = 2.0

    def setUp(self):
        self.srv = Running(seeded=False, lock_timeout=self.lock_timeout)
        self.g = self.srv.graph
        facts(self.g)

    def tearDown(self):
        self.srv.close()

    def admin(self, method, path, body=None, **kw):
        return self.srv.call(method, path, body=body, token=ADMIN, **kw)

    def ok(self, method, path, body=None, status=200, **kw):
        s, p, _ = self.admin(method, path, body, **kw)
        self.assertEqual(s, status, p)
        return p

    def refused(self, status, code, method, path, body=None, **kw):
        before = self.g.log.count
        s, p, h = self.admin(method, path, body, **kw)
        self.assertEqual(s, status, p)
        self.assertIsInstance(p, dict)
        self.assertEqual(p.get("code"), code, p)
        self.assertIsInstance(p.get("error"), str)
        self.assertEqual(self.g.log.count, before, f"a refused {method} {path} wrote to the log")
        return p


class DeclareConstraintTest(RulesTest):
    def test_a_path_absent_rule_is_declared_with_its_fields_and_enforced(self):
        p = self.ok("PUT", f"{A}/constraints/{q('constraint:allergens')}", ALLERGENS, status=201)
        self.assertEqual(p, dict(ALLERGENS, id="constraint:allergens", enforced=True))
        self.assertEqual(neurons.constraints(self.g), [p])
        self.assertEqual(self.ok("GET", f"{A}/constraints/{q('constraint:allergens')}"), p)
        self.assertEqual(self.ok("GET", f"{A}/constraints"), {"constraints": [p]})

    def test_the_prefix_is_added_when_missing_and_a_colon_may_be_encoded(self):
        p = self.ok("PUT", f"{A}/constraints/allergens", ALLERGENS, status=201)
        self.assertEqual(p["id"], "constraint:allergens")
        self.assertEqual(self.ok("GET", f"{A}/constraints/constraint%3Aallergens")["id"], "constraint:allergens")
        self.assertEqual(self.ok("GET", f"{A}/constraints/allergens")["id"], "constraint:allergens")

    def test_the_other_kinds_are_stored_listed_and_enforced_when_complete(self):
        kinds = {
            "membership": CATEGORIES,
            "compare": {"shape": "compare", "left": "subject.props.price", "op": "<=", "right": 100, "owner": "tenant:r1"},
            "count": {"shape": "count", "set": "episode.commitments", "max": 3, "owner": "tenant:r1"},
            "required": {"shape": "required", "ref": "subject", "owner": "tenant:r1"},
            "scope": {"shape": "scope", "a": "episode.context.customer", "b": "subject.props.customer", "keys": ["id"],
                      "owner": "tenant:r1"},
            "present": {"shape": "path", "expect": "present", "paths": [["contains"]], "engine": "constraint/v1",
                        "owner": "tenant:r1"},
            "all_in": {"shape": "path", "expect": "all_in", "paths": [["contains"]], "against": "subject.known",
                       "owner": "tenant:r1"},
        }
        for name, body in kinds.items():
            with self.subTest(kind=name):
                p = self.ok("PUT", f"{A}/constraints/{q('constraint:' + name)}", body, status=201)
                self.assertEqual(p, dict(body, id=f"constraint:{name}", enforced=True))
        listed = self.ok("GET", f"{A}/constraints")["constraints"]
        self.assertEqual([c["id"] for c in listed], sorted(f"constraint:{k}" for k in kinds))
        self.assertTrue(all(c["enforced"] is True for c in listed))

    def test_a_legacy_shape_declared_over_http_is_enforced(self):
        body = {"shape": "path_hits_record", "paths": [["contains", "has_allergen"]], "record": "declares_allergy",
                "owner": "usecase:cafe"}
        p = self.ok("PUT", f"{A}/constraints/{q('constraint:allergens')}", body, status=201)
        self.assertEqual(p, dict(body, id="constraint:allergens", enforced=True))

    def test_a_rule_declared_in_python_without_v1_fields_lists_as_enforced(self):
        declare_constraint(self.g, "constraint:allergens", paths=[["contains", "has_allergen"]], record="declares_allergy")
        p = self.ok("GET", f"{A}/constraints/{q('constraint:allergens')}")
        self.assertEqual(p, {"id": "constraint:allergens", "shape": "path_hits_record", "paths": [["contains", "has_allergen"]],
                             "record": "declares_allergy", "enforced": True})
        self.assertNotIn("enforced", neurons.constraints(self.g)[0])  # the library keeps 0.2.0's shape for it

    def test_redeclaring_replaces_the_whole_rule_and_answers_200(self):
        self.ok("PUT", f"{A}/constraints/{q('constraint:allergens')}", dict(ALLERGENS, note="first", against="x"), status=201)
        p = self.ok("PUT", f"{A}/constraints/{q('constraint:allergens')}", ALLERGENS)
        self.assertEqual(p, dict(ALLERGENS, id="constraint:allergens", enforced=True))
        self.assertNotIn("note", self.ok("GET", f"{A}/constraints/{q('constraint:allergens')}"))
        p = self.ok("PUT", f"{A}/constraints/{q('constraint:allergens')}", {"shape": "count", "set": "x", "owner": "usecase:cafe"})
        self.assertEqual(p, {"id": "constraint:allergens", "shape": "count", "set": "x", "owner": "usecase:cafe",
                             "enforced": False})

    def test_null_fields_count_as_absent(self):
        p = self.ok("PUT", f"{A}/constraints/{q('constraint:allergens')}", dict(ALLERGENS, on_fail=None, engine=None),
                    status=201)
        self.assertNotIn("on_fail", p)
        self.assertNotIn("engine", p)

    def test_malformed_rules_are_refused_and_write_nothing(self):
        path = f"{A}/constraints/{q('constraint:x')}"
        bad = [dict(ALLERGENS, shape="regex"), dict(ALLERGENS, shape=3), {k: v for k, v in ALLERGENS.items() if k != "shape"},
               dict(ALLERGENS, expect="never"), {k: v for k, v in ALLERGENS.items() if k != "expect"},
               dict(ALLERGENS, paths=[]), dict(ALLERGENS, paths="contains"), dict(ALLERGENS, paths=[["contains", ""]]),
               {k: v for k, v in ALLERGENS.items() if k != "paths"}, {k: v for k, v in ALLERGENS.items() if k != "record"},
               dict(ALLERGENS, record=""), {k: v for k, v in ALLERGENS.items() if k != "owner"},
               dict(ALLERGENS, owner="nobody"), dict(ALLERGENS, owner="usecase:"), dict(ALLERGENS, owner="tenant:a b"),
               dict(ALLERGENS, owner=3), dict(ALLERGENS, owner=None), dict(ALLERGENS, engine=""), dict(ALLERGENS, engine=3),
               dict(ALLERGENS, on_fail="explode"), dict(ALLERGENS, on_fail={"suggest": "explode"}),
               dict(ALLERGENS, on_fail={"reply": "drop"}), dict(ALLERGENS, on_fail={}), dict(ALLERGENS, on_fail=3),
               dict(ALLERGENS, id="constraint:other"), dict(ALLERGENS, enforced=True), dict(ALLERGENS, type="x"),
               dict(ALLERGENS, layer="fact"), dict(ALLERGENS, self=1), dict(ALLERGENS, graph=1), dict(ALLERGENS, **{"": 1}),
               dict(ALLERGENS, note=1e400), dict(CATEGORIES, paths=[["contains"]]),
               dict(CATEGORIES, record="r"), [1], {}]
        for body in bad:
            with self.subTest(body=body):
                self.refused(400, "bad_request", "PUT", path, body)
        self.refused(400, "bad_request", "PUT", path, raw=b"{not json")
        self.refused(400, "bad_request", "PUT", path, ALLERGENS, headers={"Idempotency-Key": "k-1"})
        for bad_id in ("", "a b", "x" * 201, "x" * 190):  # the limit counts the prefix the library adds
            with self.subTest(id=bad_id):
                self.refused(400 if bad_id else 404, "bad_request" if bad_id else "not_found", "PUT",
                             f"{A}/constraints/{q(bad_id)}", ALLERGENS)
        self.assertEqual(self.ok("PUT", f"{A}/constraints/{q('x' * 188)}", ALLERGENS, status=201)["id"], "constraint:" + "x" * 188)
        self.ok("DELETE", f"{A}/constraints/{q('x' * 188)}?owner=usecase:cafe")
        self.assertEqual(self.ok("GET", f"{A}/constraints"), {"constraints": []})

    def test_an_id_held_by_another_kind_of_neuron_is_a_conflict(self):
        self.g.add_node("constraint:taken", "note", FACT)
        self.g.add_node("constraint:episodic", "constraint", EPISODIC)
        self.refused(409, "conflict", "PUT", f"{A}/constraints/{q('constraint:taken')}", ALLERGENS)
        self.refused(409, "conflict", "PUT", f"{A}/constraints/{q('constraint:episodic')}", ALLERGENS)
        self.refused(409, "conflict", "DELETE", f"{A}/constraints/{q('constraint:taken')}?owner=usecase:cafe")
        self.refused(404, "not_found", "GET", f"{A}/constraints/{q('constraint:taken')}")
        self.refused(404, "not_found", "GET", f"{A}/constraints/{q('constraint:none')}")


class OwnershipTest(RulesTest):
    def setUp(self):
        super().setUp()
        self.ok("PUT", f"{A}/constraints/{q('constraint:allergens')}", ALLERGENS, status=201)
        self.ok("PUT", f"{A}/constraints/{q('constraint:categories')}", CATEGORIES, status=201)
        declare_constraint(self.g, "constraint:house", paths=[["contains"]], record="said")  # Python, no owner

    def test_a_tenant_cannot_change_or_delete_a_use_cases_rule(self):
        for rule in ("constraint:allergens", "constraint:house"):
            with self.subTest(rule=rule):
                before = json.dumps(self.ok("GET", f"{A}/constraints/{q(rule)}"), sort_keys=True)
                self.refused(403, "not_owner", "PUT", f"{A}/constraints/{q(rule)}", dict(CATEGORIES, owner="tenant:r1"))
                self.refused(403, "not_owner", "PUT", f"{A}/constraints/{q(rule)}", dict(ALLERGENS, owner="tenant:r1"))
                self.refused(403, "not_owner", "DELETE", f"{A}/constraints/{q(rule)}?owner=tenant:r1")
                self.refused(403, "not_owner", "DELETE", f"{A}/constraints/{q(rule)}?owner=tenant:other")
                self.assertEqual(json.dumps(self.ok("GET", f"{A}/constraints/{q(rule)}"), sort_keys=True), before)

    def test_a_tenant_may_replace_and_delete_its_own_rule(self):
        p = self.ok("PUT", f"{A}/constraints/{q('constraint:categories')}", dict(CATEGORIES, allowed=["drink"]))
        self.assertEqual(p["allowed"], ["drink"])
        self.assertEqual(self.ok("DELETE", f"{A}/constraints/{q('constraint:categories')}?owner=tenant:r1"),
                         {"deleted": "constraint:categories", "existed": True})
        self.assertEqual(self.ok("DELETE", f"{A}/constraints/{q('constraint:categories')}?owner=tenant:r1"),
                         {"deleted": "constraint:categories", "existed": False})
        self.assertEqual([c["id"] for c in self.ok("GET", f"{A}/constraints")["constraints"]],
                         ["constraint:allergens", "constraint:house"])

    def test_a_use_case_may_change_and_delete_any_rule(self):
        self.ok("PUT", f"{A}/constraints/{q('constraint:categories')}", dict(CATEGORIES, owner="usecase:cafe"))
        for rule in ("constraint:allergens", "constraint:categories", "constraint:house"):
            with self.subTest(rule=rule):
                self.assertEqual(self.ok("DELETE", f"{A}/constraints/{q(rule)}?owner=usecase:other")["existed"], True)
        self.assertEqual(self.ok("GET", f"{A}/constraints"), {"constraints": []})
        self.assertEqual(neurons.constraints(self.g), [])

    def test_a_delete_needs_a_well_formed_owner_and_takes_no_other_parameter(self):
        for query in ("", "?owner=", "?owner=nobody", "?owner=tenant:r1&owner=tenant:r2", "?owner=tenant:r1&zzz=1"):
            with self.subTest(query=query):
                self.refused(400, "bad_request", "DELETE", f"{A}/constraints/{q('constraint:categories')}{query}")
        self.refused(400, "bad_request", "DELETE", f"{A}/constraints/{q('constraint:categories')}?owner=tenant:r1",
                     headers={"Idempotency-Key": "k-1"})
        self.assertEqual(self.ok("DELETE", f"{A}/constraints/{q('constraint:gone')}?owner=tenant:r1")["existed"], False)


class SignalsTest(RulesTest):
    def test_signals_are_declared_listed_replaced_and_deleted(self):
        for sid, body in SIGNALS.items():
            with self.subTest(signal=sid):
                p = self.ok("PUT", f"{A}/signals/{q(sid)}", body, status=201)
                self.assertEqual(p, {"id": sid, "on": body["on"], "relation": body["relation"], "delta": body["delta"],
                                     "src": body.get("src")})
        listed = self.ok("GET", f"{A}/signals")["signals"]
        self.assertEqual([x["id"] for x in listed], ["signal:declined", "signal:ordered", "signal:pairs"])
        self.assertEqual(listed, neurons.signals(self.g))
        p = self.ok("PUT", f"{A}/signals/{q('signal:pairs')}", {"on": "accepted", "relation": "goes_with", "delta": 1})
        self.assertEqual((p["relation"], p["delta"]), ("goes_with", 1.0))
        self.assertEqual(self.ok("PUT", f"{A}/signals/pairs", {"on": "accepted", "relation": "goes_with", "delta": 1})["id"],
                         "signal:pairs")
        self.assertEqual(self.ok("DELETE", f"{A}/signals/{q('signal:pairs')}"), {"deleted": "signal:pairs", "existed": True})
        self.assertEqual(self.ok("DELETE", f"{A}/signals/{q('signal:pairs')}"), {"deleted": "signal:pairs", "existed": False})
        self.assertEqual([x["id"] for x in neurons.signals(self.g)], ["signal:declined", "signal:ordered"])

    def test_bad_signals_are_refused_and_write_nothing(self):
        path = f"{A}/signals/{q('signal:x')}"
        good = {"on": "accepted", "relation": "pairs_with", "delta": 0.5}
        for body in (dict(good, on="sometimes"), dict(good, on=3), {k: v for k, v in good.items() if k != "on"},
                     dict(good, relation=""), dict(good, relation="a b"), dict(good, delta=0), dict(good, delta="x"),
                     dict(good, delta=True), dict(good, delta=1e400), {k: v for k, v in good.items() if k != "delta"},
                     dict(good, src="cafe:main"), dict(good, src="cafe:gone"), {"on": "committed", "relation": "popular", "delta": 0.1},
                     dict(good, zzz=1), dict(good, id="signal:other"), [1], {}):
            with self.subTest(body=body):
                self.refused(400, "bad_request", "PUT", path, body)
        self.refused(422, "unknown_neuron", "PUT", path, {"on": "committed", "relation": "popular", "delta": 0.1,
                                                          "src": "cafe:gone"})
        self.ok("PUT", f"{A}/constraints/{q('constraint:allergens')}", ALLERGENS, status=201)
        self.refused(422, "unknown_neuron", "PUT", path, {"on": "committed", "relation": "popular", "delta": 0.1,
                                                          "src": "constraint:allergens"})  # a rule learns nothing
        self.refused(400, "bad_request", "PUT", path, good, headers={"Idempotency-Key": "k-1"})
        self.refused(400, "bad_request", "DELETE", path, headers={"Idempotency-Key": "k-1"})
        self.refused(400, "bad_request", "DELETE", f"{path}?zzz=1")
        self.g.add_node("signal:taken", "note", FACT)
        self.refused(409, "conflict", "PUT", f"{A}/signals/{q('signal:taken')}", good)
        self.refused(409, "conflict", "DELETE", f"{A}/signals/{q('signal:taken')}")
        self.assertEqual(self.ok("GET", f"{A}/signals"), {"signals": []})


class VisitOnHttpRulesTest(RulesTest):
    lock_timeout = 0.2

    def declare_cafe(self):
        self.ok("PUT", f"{A}/constraints/{q('constraint:allergens')}", ALLERGENS, status=201)
        for sid, body in SIGNALS.items():
            self.ok("PUT", f"{A}/signals/{q(sid)}", body, status=201)

    def test_a_visit_is_vetoed_and_learns_as_with_rules_declared_in_python(self):
        self.declare_cafe()
        ep = self.srv.call("POST", f"{B}/episodes", body={"kind": "visit", "context": {"table": "4"}})[1]["id"]
        E = f"{B}/episodes/{ep}"
        self.srv.call("POST", f"{E}/record", body={"kind": "declares_allergy", "mentions": ["allergen:dairy"]})
        s = self.srv.call("POST", f"{E}/suggest", body={"need": "drink", "candidates": DRINKS, "for": "cake:carrot"})[1]
        self.assertEqual(s["winner"]["item"], "drink:espresso")
        self.assertEqual([v["item"] for v in s["vetoed"]], ["drink:flat_white"])
        self.assertIn("constraint:allergens", s["vetoed"][0]["reason"])
        st, p, _ = self.srv.call("POST", f"{E}/commit", body={"item": "drink:flat_white"})
        self.assertEqual((st, p["code"], p["item"]), (409, "vetoed", "drink:flat_white"))
        self.srv.call("POST", f"{E}/record", body={"kind": "declined"})
        s2 = self.srv.call("POST", f"{E}/suggest", body={"need": "drink", "candidates": DRINKS, "for": "cake:carrot"})[1]
        self.assertEqual(self.srv.call("POST", f"{E}/commit", body={"item": s2["winner"]["item"]})[0], 200)
        closed = self.srv.call("POST", f"{E}/close", body={"outcome": "paid"})[1]
        taught = {(x["signal"], x["src"], x["relation"], x["dst"], x["delta"]) for x in closed["learned"]}
        self.assertEqual(taught, {("signal:pairs", "cake:carrot", "pairs_with", "drink:oat_latte", 0.5),
                                  ("signal:declined", "cake:carrot", "pairs_with", "drink:espresso", -0.3),
                                  ("signal:ordered", "cafe:main", "popular", "drink:oat_latte", 0.1)})
        # The same visit, in Python, on the same rules declared in Python, learns the same.
        other = open_brain(self.srv.dir + "-py", durable=False)
        try:
            facts(other)
            declare_constraint(other, "constraint:allergens", paths=[["contains", "has_allergen"]], record="declares_allergy")
            for sid, body in SIGNALS.items():
                declare_signal(other, sid, **body)
            brain = EpisodeBrain(other)
            ep2 = brain.open_episode("visit", context={"table": "4"})
            brain.record(ep2, "declares_allergy", mentions=["allergen:dairy"])
            self.assertEqual([v["item"] for v in brain.suggest(ep2, "drink", DRINKS, for_item="cake:carrot")["vetoed"]],
                             ["drink:flat_white"])
            brain.record(ep2, "declined")
            brain.commit(ep2, brain.suggest(ep2, "drink", DRINKS, for_item="cake:carrot")["winner"]["item"])
            same = {(x["signal"], x["src"], x["relation"], x["dst"], x["delta"]) for x in brain.close_episode(ep2, "paid")["learned"]}
            self.assertEqual(same, taught)
        finally:
            other.log.close()

    def test_declarations_survive_a_restart_of_the_server(self):
        self.declare_cafe()
        self.ok("PUT", f"{A}/constraints/{q('constraint:categories')}", CATEGORIES, status=201)
        expected = self.ok("GET", f"{A}/constraints")["constraints"]
        signals = self.ok("GET", f"{A}/signals")["signals"]
        self.srv.server.shutdown(); self.srv.server.server_close(); self.g.log.close()
        self.srv.graph = open_brain(self.srv.dir, durable=False)
        self.srv.server = type("S", (), {"shutdown": lambda s: None, "server_close": lambda s: None})()
        again = Running.__new__(Running)
        again.dir, again.graph = self.srv.dir, self.srv.graph
        from neurons.server import make_server
        again.server = make_server(again.graph, "t", NAME, port=0, admin_token=ADMIN)
        threading.Thread(target=again.server.serve_forever, daemon=True).start()
        try:
            self.assertEqual(again.call("GET", f"{A}/constraints", token=ADMIN)[1]["constraints"], expected)
            self.assertEqual(again.call("GET", f"{A}/signals", token=ADMIN)[1]["signals"], signals)
        finally:
            again.server.shutdown(); again.server.server_close()

    def test_rule_routes_answer_503_when_they_cant_take_the_lock_and_write_nothing(self):
        routes = [("GET", f"{A}/constraints", None), ("GET", f"{A}/constraints/{q('constraint:allergens')}", None),
                  ("PUT", f"{A}/constraints/{q('constraint:allergens')}", ALLERGENS),
                  ("DELETE", f"{A}/constraints/{q('constraint:allergens')}?owner=usecase:cafe", None),
                  ("GET", f"{A}/signals", None), ("PUT", f"{A}/signals/{q('signal:pairs')}", SIGNALS["signal:pairs"]),
                  ("DELETE", f"{A}/signals/{q('signal:pairs')}", None)]
        before = self.g.log.count
        held, release = threading.Event(), threading.Event()

        def hold():
            with self.g.lock:
                held.set()
                release.wait(30)

        holder = threading.Thread(target=hold)
        holder.start()
        try:
            held.wait(5)
            for method, path, body in routes:
                with self.subTest(route=f"{method} {path}"):
                    s, p, h = self.admin(method, path, body)
                    self.assertEqual((s, p.get("code")), (503, "busy"), p)
                    self.assertEqual(h.get("retry-after"), "1")
        finally:
            release.set()
            holder.join(5)
        self.assertEqual(self.g.log.count, before)
        self.assertEqual(neurons.constraints(self.g), [])

    def test_rule_routes_log_their_ops_and_no_rule_content(self):
        with self.assertLogs("neurons.server", level="INFO") as logged:
            self.declare_cafe()
            self.ok("GET", f"{A}/constraints")
            self.ok("DELETE", f"{A}/signals/{q('signal:pairs')}")
        records = [json.loads(r.getMessage()) for r in logged.records]
        self.assertEqual([r["op"] for r in records], ["admin.constraints.declare"] + ["admin.signals.declare"] * 3 +
                         ["admin.constraints.list", "admin.signals.delete"])
        self.assertEqual([r["status"] for r in records], [201, 201, 201, 201, 200, 200])
        for r in logged.records:
            for secret in (ADMIN, "declares_allergy", "usecase:cafe", "pairs_with", "constraint/v1"):
                self.assertNotIn(secret, r.getMessage())


GUARD = {"shape": "path", "expect": "absent", "paths": [["guarded_as"]], "against": "guard:human-only",
         "owner": "usecase:repo", "on_fail": "refuse"}
FILES = [{"item": "file:approved", "prior": 1.0}, {"item": "file:readme", "prior": 0.5}]


class AbsentAgainstOverHttpTest(RulesTest):
    """An expect-absent ``path`` rule declared over HTTP with ``against`` and no ``record``."""

    def setUp(self):
        super().setUp()
        self.g.add_node("guard:human-only", "guard", FACT)
        self.g.add_node("file:approved", "file", FACT)
        self.g.add_node("file:readme", "file", FACT)
        self.g.add_edge("file:approved", "guarded_as", "guard:human-only", FACT)

    def test_an_against_only_absent_rule_is_declared_and_enforced(self):
        p = self.ok("PUT", f"{A}/constraints/{q('constraint:human-only')}", GUARD, status=201)
        self.assertEqual(p, dict(GUARD, id="constraint:human-only", enforced=True))
        self.assertEqual(self.ok("GET", f"{A}/constraints/{q('constraint:human-only')}"), p)
        self.assertEqual(neurons.constraints(self.g), [p])

    def test_the_veto_holds_in_an_episode_with_no_records(self):
        self.ok("PUT", f"{A}/constraints/{q('constraint:human-only')}", GUARD, status=201)
        ep = self.srv.call("POST", f"{B}/episodes", body={"kind": "session"})[1]["id"]
        E = f"{B}/episodes/{ep}"
        s = self.srv.call("POST", f"{E}/suggest", body={"need": "file", "candidates": FILES})[1]
        self.assertEqual(s["winner"]["item"], "file:readme")
        self.assertEqual([v["item"] for v in s["vetoed"]], ["file:approved"])
        self.assertIn("constraint:human-only", s["vetoed"][0]["reason"])
        st, p, _ = self.srv.call("POST", f"{E}/commit", body={"item": "file:approved"})
        self.assertEqual((st, p["code"], p["item"]), (409, "vetoed", "file:approved"))
        self.assertEqual(self.srv.call("POST", f"{E}/commit", body={"item": "file:readme"})[0], 200)

    def test_an_absent_rule_with_neither_record_nor_against_is_refused(self):
        path = f"{A}/constraints/{q('constraint:human-only')}"
        for against in (None, "", [], [3], {"a": 1}):
            body = {k: v for k, v in GUARD.items() if k != "against"}
            if against is not None:
                body["against"] = against
            with self.subTest(against=against):
                p = self.refused(400, "bad_request", "PUT", path, body)
                self.assertIn("against", p["error"])
        self.assertEqual(self.ok("GET", f"{A}/constraints"), {"constraints": []})


if __name__ == "__main__":
    unittest.main()
