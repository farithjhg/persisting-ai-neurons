"""The facts routes: declare, replace, list by type, read with FACT synapses, delete; synapses declared and deleted.
Every error row they produce, and nothing refused reaching the library (the event log doesn't grow)."""

import threading
import unittest
import urllib.parse

from neurons import FACT, LEARNED, EpisodeBrain, open_brain
from neurons.graph import edge_key

from server.support import A, ADMIN, DRINKS, NAME, TOKEN, Running, seed

B = f"/v1/brains/{NAME}"


def q(s):
    return urllib.parse.quote(s, safe="")


class FactsTest(unittest.TestCase):
    seeded = True
    lock_timeout = 2.0

    def setUp(self):
        self.srv = Running(seeded=self.seeded, lock_timeout=self.lock_timeout)
        self.g = self.srv.graph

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


class DeclareFactTest(FactsTest):
    seeded = False

    def test_declare_creates_a_fact_neuron_and_answers_201(self):
        p = self.ok("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink", "props": {"name": "Tea", "price": 2.5}},
                    status=201)
        self.assertEqual(p, {"id": "drink:tea", "type": "drink", "layer": "fact", "props": {"name": "Tea", "price": 2.5}})
        n = self.g.node("drink:tea")
        self.assertEqual((n.type, n.layer, n.props), ("drink", FACT, {"name": "Tea", "price": 2.5}))

    def test_props_are_optional_and_null_counts_as_absent(self):
        self.assertEqual(self.ok("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink"}, status=201)["props"], {})
        self.assertEqual(self.ok("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink", "props": None})["props"], {})

    def test_redeclaring_replaces_the_props_and_answers_200(self):
        self.ok("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink", "props": {"name": "Tea", "old": 1}}, status=201)
        p = self.ok("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink", "props": {"price": 2}})
        self.assertEqual(p["props"], {"price": 2})
        self.assertEqual(self.g.node("drink:tea").props, {"price": 2})
        self.assertEqual(self.ok("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink"})["props"], {})

    def test_an_id_with_a_colon_may_be_sent_as_is_or_encoded(self):
        self.ok("PUT", f"{A}/facts/drink:tea", {"type": "drink"}, status=201)
        self.assertEqual(self.ok("GET", f"{A}/facts/drink%3Atea")["id"], "drink:tea")

    def test_a_fact_declared_over_http_is_a_fact_to_the_library(self):
        for nid, typ in (("cake:carrot", "cake"), ("drink:tea", "drink")):
            self.ok("PUT", f"{A}/facts/{q(nid)}", {"type": typ}, status=201)
        self.ok("PUT", f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:tea')}", {"weight": 0.9}, status=201)
        brain = EpisodeBrain(self.g)
        ep = brain.open_episode("visit")
        s = brain.suggest(ep, "drink", [{"item": "drink:tea", "prior": 0.9}], for_item="cake:carrot")
        self.assertEqual(s["winner"]["item"], "drink:tea")

    def test_bad_declarations(self):
        path = f"{A}/facts/{q('drink:tea')}"
        for body in ({}, {"type": ""}, {"type": 3}, {"type": "a b"}, {"type": "x" * 201}, {"type": "drink", "props": []},
                     {"type": "drink", "props": 1},
                     {"type": "drink", "zzz": 1}, {"type": "drink", "id": "x"}, {"type": "drink", "layer": "fact"},
                     [1], {"type": "drink", "props": {"n": 1e400}}, {"type": "drink", "props": {"self": 1}},
                     {"type": "drink", "props": {"type": "x"}}, {"type": "drink", "props": {"id": "x"}},
                     {"type": "drink", "props": {"layer": "x"}}, {"type": "drink", "props": {"": 1}}):
            with self.subTest(body=body):
                self.refused(400, "bad_request", "PUT", path, body)
        self.refused(400, "bad_request", "PUT", path, raw=b"{not json")
        for bad_id in ("a b", " ", "x" * 201, "a\tb"):
            with self.subTest(id=bad_id):
                self.refused(400, "bad_request", "PUT", f"{A}/facts/{q(bad_id)}", {"type": "drink"})
        self.refused(400, "bad_request", "PUT", path, {"type": "drink"}, headers={"Idempotency-Key": "k-1"})
        self.assertIsNone(self.g.node("drink:tea"))

    def test_an_id_that_exists_with_another_type_or_in_another_layer_is_a_conflict(self):
        self.ok("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink"}, status=201)
        self.refused(409, "conflict", "PUT", f"{A}/facts/{q('drink:tea')}", {"type": "cake"})
        ep = EpisodeBrain(self.g).open_episode("visit")
        self.refused(409, "conflict", "PUT", f"{A}/facts/{q(ep)}", {"type": "episode"})
        self.assertEqual(self.g.node("drink:tea").type, "drink")

    def test_the_episode_counters_id_is_never_a_fact(self):
        """On an empty brain the counter doesn't exist yet; a fact under its id would block every later open."""
        self.refused(409, "conflict", "PUT", f"{A}/facts/{q('episodes:counter')}", {"type": "drink"})
        self.assertEqual(self.srv.call("POST", f"{B}/episodes", body={"kind": "visit"})[0], 201)
        self.refused(409, "conflict", "PUT", f"{A}/facts/{q('episodes:counter')}", {"type": "drink"})

    def test_rules_are_never_written_through_the_facts_routes(self):
        seed(self.g)
        before = self.g.node("constraint:allergens").props
        for nid, typ in (("constraint:allergens", "constraint"), ("constraint:new", "constraint"), ("signal:pairs", "signal"),
                         ("signal:new", "signal"), ("drink:tea", "signal")):
            with self.subTest(id=nid):
                self.refused(409, "conflict", "PUT", f"{A}/facts/{q(nid)}", {"type": typ, "props": {"paths": 5}})
        self.assertEqual(self.g.node("constraint:allergens").props, before)
        self.assertIsNone(self.g.node("constraint:new"))
        for nid in ("constraint:allergens", "signal:pairs"):
            with self.subTest(id=nid):
                self.refused(409, "conflict", "DELETE", f"{A}/facts/{q(nid)}?cascade=true")
        self.assertIsNotNone(self.g.node("constraint:allergens"))
        self.assertIsNotNone(self.g.node("signal:pairs"))
        self.assertEqual(self.ok("GET", f"{A}/facts/{q('constraint:allergens')}")["type"], "constraint")  # reads stay


class ListAndReadTest(FactsTest):
    def test_facts_by_type_in_id_order_with_the_total(self):
        p = self.ok("GET", f"{A}/facts?type=drink")
        self.assertEqual([f["id"] for f in p["facts"]], ["drink:espresso", "drink:flat_white", "drink:oat_latte"])
        self.assertEqual(p["total"], 3)
        self.assertEqual(p["facts"][0], {"id": "drink:espresso", "type": "drink", "layer": "fact", "props": {}})

    def test_without_a_type_every_fact_neuron_is_listed_rules_included(self):
        p = self.ok("GET", f"{A}/facts")
        ids = [f["id"] for f in p["facts"]]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(p["total"], len(self.g.find(layer=FACT)))
        self.assertIn("constraint:allergens", ids)
        self.assertIn("signal:pairs", ids)
        self.assertEqual(self.ok("GET", f"{A}/facts?type=nothing"), {"facts": [], "total": 0})

    def test_episodic_and_learned_neurons_are_not_facts(self):
        EpisodeBrain(self.g).open_episode("visit")
        self.g.add_node("note:learned", "note", LEARNED)
        ids = [f["id"] for f in self.ok("GET", f"{A}/facts")["facts"]]
        self.assertNotIn("visit:0001", ids)
        self.assertNotIn("note:learned", ids)
        self.assertNotIn("episodes:counter", ids)

    def test_the_limit_caps_the_page_not_the_total(self):
        p = self.ok("GET", f"{A}/facts?type=drink&limit=2")
        self.assertEqual(([f["id"] for f in p["facts"]], p["total"]), (["drink:espresso", "drink:flat_white"], 3))
        for bad in ("limit=0", "limit=1001", "limit=x", "limit=-1", "limit=1&limit=2", "type=", "zzz=1", "type=a&type=b"):
            with self.subTest(query=bad):
                self.refused(400, "bad_request", "GET", f"{A}/facts?{bad}")

    def test_a_fact_with_its_fact_synapses_in_both_directions(self):
        self.g.add_edge("cake:carrot", "pairs_with", "drink:espresso", FACT, weight=0.7, by="sommelier")
        self.g.add_edge("cake:carrot", "pairs_with", "drink:flat_white", FACT, weight=1.0)
        self.g.reinforce("cake:carrot", "pairs_with", "drink:oat_latte", 2.0)  # learned: not a fact synapse
        p = self.ok("GET", f"{A}/facts/{q('cake:carrot')}")
        self.assertEqual({k: v for k, v in p.items() if k not in ("out", "in")},
                         {"id": "cake:carrot", "type": "cake", "layer": "fact", "props": {}})
        self.assertEqual(p["out"], [{"rel": "pairs_with", "dst": "drink:espresso", "weight": 0.7, "props": {"by": "sommelier"}},
                                    {"rel": "pairs_with", "dst": "drink:flat_white", "weight": 1.0, "props": {}}])
        self.assertEqual(p["in"], [])
        milk = self.ok("GET", f"{A}/facts/{q('ingredient:milk')}")
        self.assertEqual(milk["in"], [{"src": "drink:flat_white", "rel": "contains", "weight": 1.0, "props": {}}])
        self.assertEqual(milk["out"], [{"rel": "has_allergen", "dst": "allergen:dairy", "weight": 1.0, "props": {}}])

    def test_priors_built_from_a_fact_read_rank_as_the_library_does(self):
        for drink, w in (("drink:flat_white", 1.0), ("drink:espresso", 0.7), ("drink:oat_latte", 0.6)):
            self.g.add_edge("cake:carrot", "pairs_with", drink, FACT, weight=w)
        read = self.ok("GET", f"{A}/facts/{q('cake:carrot')}")
        candidates = [{"item": e["dst"], "prior": e["weight"]} for e in read["out"] if e["rel"] == "pairs_with"]
        self.assertEqual(sorted(c["item"] for c in candidates), sorted(c["item"] for c in DRINKS))
        ep = self.srv.call("POST", f"{B}/episodes", body={"kind": "visit"})[1]["id"]
        over_http = self.srv.call("POST", f"{B}/episodes/{ep}/suggest",
                                  body={"need": "drink", "candidates": candidates, "for": "cake:carrot"})[1]
        in_library = EpisodeBrain(self.g).suggest(EpisodeBrain(self.g).open_episode("visit"), "drink", DRINKS,
                                                  for_item="cake:carrot")
        self.assertEqual(over_http["ranked"], in_library["ranked"])
        self.assertEqual(over_http["winner"]["item"], "drink:flat_white")

    def test_reading_a_missing_or_non_fact_neuron_is_404(self):
        self.refused(404, "not_found", "GET", f"{A}/facts/{q('drink:gone')}")
        ep = EpisodeBrain(self.g).open_episode("visit")
        self.refused(404, "not_found", "GET", f"{A}/facts/{q(ep)}")
        self.refused(404, "not_found", "GET", f"{A}/facts/{q('drink:espresso')}/nowhere")


class DeleteFactTest(FactsTest):
    def test_deleting_a_fact_is_idempotent(self):
        self.assertEqual(self.ok("DELETE", f"{A}/facts/{q('cake:carrot')}"), {"deleted": "cake:carrot", "existed": True})
        self.assertIsNone(self.g.node("cake:carrot"))
        self.assertEqual(self.ok("DELETE", f"{A}/facts/{q('cake:carrot')}"), {"deleted": "cake:carrot", "existed": False})
        self.assertEqual(self.ok("DELETE", f"{A}/facts/{q('drink:never')}"), {"deleted": "drink:never", "existed": False})

    def test_a_fact_with_synapses_needs_cascade(self):
        self.refused(409, "referenced", "DELETE", f"{A}/facts/{q('ingredient:milk')}")
        self.refused(409, "referenced", "DELETE", f"{A}/facts/{q('ingredient:milk')}?cascade=false")
        self.assertEqual(self.ok("DELETE", f"{A}/facts/{q('ingredient:milk')}?cascade=true")["existed"], True)
        self.assertEqual(self.g.out("drink:flat_white"), [])
        self.refused(400, "bad_request", "DELETE", f"{A}/facts/{q('drink:espresso')}?cascade=yes")
        self.refused(400, "bad_request", "DELETE", f"{A}/facts/{q('drink:espresso')}?zzz=1")

    def test_what_the_library_protects_is_protected(self):
        self.refused(409, "protected", "DELETE", f"{A}/facts/{q('allergen:dairy')}?cascade=true")
        self.assertIsNotNone(self.g.node("allergen:dairy"))

    def test_a_learned_synapse_counts_as_a_reference(self):
        self.g.reinforce("cake:carrot", "pairs_with", "drink:espresso", 0.5)
        self.refused(409, "referenced", "DELETE", f"{A}/facts/{q('drink:espresso')}")

    def test_deleting_a_non_fact_neuron_through_the_facts_route_is_a_conflict(self):
        ep = EpisodeBrain(self.g).open_episode("visit")
        self.refused(409, "conflict", "DELETE", f"{A}/facts/{q(ep)}")
        self.assertIsNotNone(self.g.node(ep))


class SynapseTest(FactsTest):
    def test_declare_creates_a_fact_synapse_and_answers_201(self):
        path = f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:espresso')}"
        p = self.ok("PUT", path, {"weight": 0.7, "props": {"by": "sommelier"}}, status=201)
        self.assertEqual(p, {"src": "cake:carrot", "rel": "pairs_with", "dst": "drink:espresso", "layer": "fact",
                             "weight": 0.7, "props": {"by": "sommelier"}})
        e = self.g.edge("cake:carrot", "pairs_with", "drink:espresso", FACT)
        self.assertEqual((e.weight, e.props), (0.7, {"by": "sommelier"}))
        self.assertIsNone(self.g.edge("cake:carrot", "pairs_with", "drink:espresso", LEARNED))

    def test_the_weight_defaults_to_1_and_the_body_may_be_empty(self):
        path = f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:espresso')}"
        self.assertEqual(self.ok("PUT", path, {}, status=201)["weight"], 1.0)
        self.assertEqual(self.ok("PUT", path, None)["weight"], 1.0)

    def test_redeclaring_replaces_the_weight_and_the_props_and_answers_200(self):
        path = f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:espresso')}"
        self.ok("PUT", path, {"weight": 0.7, "props": {"by": "sommelier", "old": 1}}, status=201)
        p = self.ok("PUT", path, {"weight": 0.9, "props": {"since": 2026}})
        self.assertEqual((p["weight"], p["props"]), (0.9, {"since": 2026}))
        e = self.g.edge("cake:carrot", "pairs_with", "drink:espresso", FACT)
        self.assertEqual((e.weight, e.props), (0.9, {"since": 2026}))
        self.assertEqual(self.ok("PUT", path, {})["props"], {})  # no props means none; the weight goes back to 1
        self.assertEqual(self.g.edge("cake:carrot", "pairs_with", "drink:espresso", FACT).weight, 1.0)
        self.assertEqual(self.ok("PUT", path, {"weight": 0.5, "props": {"a": 1}})["props"], {"a": 1})
        self.assertEqual(self.ok("PUT", path, {"weight": 0.6, "props": {"a": 2}})["props"], {"a": 2})  # updated in place
        self.assertEqual(len(self.g.out("cake:carrot", layer=FACT)), 1)

    def test_both_ends_must_be_facts(self):
        self.refused(422, "unknown_neuron", "PUT", f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:gone')}", {})
        self.refused(422, "unknown_neuron", "PUT", f"{A}/facts/{q('cake:gone')}/synapses/pairs_with/{q('drink:espresso')}", {})
        ep = EpisodeBrain(self.g).open_episode("visit")
        self.refused(422, "unknown_neuron", "PUT", f"{A}/facts/{q(ep)}/synapses/pairs_with/{q('drink:espresso')}", {})
        for rule in ("constraint:allergens", "signal:pairs"):  # a rule neuron takes no synapse: its route can delete it
            self.refused(422, "unknown_neuron", "PUT", f"{A}/facts/{q(rule)}/synapses/about/{q('drink:espresso')}", {})
            self.refused(422, "unknown_neuron", "PUT", f"{A}/facts/{q('drink:espresso')}/synapses/about/{q(rule)}", {})

    def test_bad_synapses(self):
        path = f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:espresso')}"
        for body in ({"weight": "x"}, {"weight": True}, {"weight": 1e400}, {"props": []}, {"zzz": 1}, {"src": "a"},
                     {"props": {"self": 1}}, {"props": {"weight": 2}}, {"props": {"src": "x"}}, {"props": {"": 1}}):
            with self.subTest(body=body):
                self.refused(400, "bad_request", "PUT", path, body)
        self.refused(400, "bad_request", "PUT", path, {}, headers={"Idempotency-Key": "k-1"})
        self.refused(400, "bad_request", "PUT", f"{A}/facts/{q('cake:carrot')}/synapses/{q(' ')}/{q('drink:espresso')}", {})
        self.assertIsNone(self.g.edge("cake:carrot", "pairs_with", "drink:espresso", FACT))

    def test_deleting_a_synapse_is_idempotent_and_leaves_the_neurons(self):
        path = f"{A}/facts/{q('drink:flat_white')}/synapses/contains/{q('ingredient:milk')}"
        key = edge_key("drink:flat_white", "contains", "ingredient:milk", FACT)
        self.assertEqual(self.ok("DELETE", path), {"deleted": key, "existed": True})
        self.assertIsNone(self.g.edge("drink:flat_white", "contains", "ingredient:milk", FACT))
        self.assertIsNotNone(self.g.node("ingredient:milk"))
        self.assertEqual(self.ok("DELETE", path), {"deleted": key, "existed": False})
        self.g.reinforce("cake:carrot", "pairs_with", "drink:espresso", 0.5)
        learned = f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:espresso')}"
        self.assertEqual(self.ok("DELETE", learned)["existed"], False)  # only FACT synapses are the admin API's
        self.assertIsNotNone(self.g.edge("cake:carrot", "pairs_with", "drink:espresso", LEARNED))
        self.refused(400, "bad_request", "DELETE", path, headers={"Idempotency-Key": "k-1"})


class PersistenceAndBusyTest(FactsTest):
    seeded = False
    lock_timeout = 0.2

    def test_declarations_survive_a_restart(self):
        self.ok("PUT", f"{A}/facts/{q('cake:carrot')}", {"type": "cake", "props": {"name": "Carrot cake"}}, status=201)
        self.ok("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink"}, status=201)
        self.ok("PUT", f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:tea')}", {"weight": 0.8}, status=201)
        self.ok("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink", "props": {"hot": True}})
        self.srv.server.shutdown(); self.srv.server.server_close(); self.g.log.close()
        g = open_brain(self.srv.dir, durable=False)
        try:
            self.assertEqual(g.node("cake:carrot").props, {"name": "Carrot cake"})
            self.assertEqual(g.node("drink:tea").props, {"hot": True})
            self.assertEqual(g.edge("cake:carrot", "pairs_with", "drink:tea", FACT).weight, 0.8)
        finally:
            g.log.close()
        self.srv.graph = open_brain(self.srv.dir, durable=False)  # for tearDown
        self.srv.server = type("S", (), {"shutdown": lambda s: None, "server_close": lambda s: None})()

    def test_admin_routes_answer_503_when_they_cant_take_the_lock_and_write_nothing(self):
        seed(self.g)
        routes = [("GET", f"{A}/facts", None), ("GET", f"{A}/facts/{q('cake:carrot')}", None),
                  ("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink"}),
                  ("DELETE", f"{A}/facts/{q('cake:carrot')}", None),
                  ("PUT", f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:espresso')}", {}),
                  ("DELETE", f"{A}/facts/{q('drink:flat_white')}/synapses/contains/{q('ingredient:milk')}", None)]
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
        self.assertIsNone(self.g.node("drink:tea"))
        self.assertEqual(self.ok("PUT", f"{A}/facts/{q('drink:tea')}", {"type": "drink"}, status=201)["id"], "drink:tea")


if __name__ == "__main__":
    unittest.main()
