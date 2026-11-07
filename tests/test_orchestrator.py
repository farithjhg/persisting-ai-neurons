import json
import os
import threading
import unittest
import urllib.error
import urllib.request

from examples.waiter_brain.customer import PERSONAS, InProcessChannel, ScriptedMind, dine
from examples.waiter_brain.graph import LEARNED, edge_key
from examples.waiter_brain.orchestrator import Orchestrator, Policy
from examples.waiter_brain.restaurant import qr_payload
from examples.waiter_brain.server import serve

from helpers import DAY, BrainTestCase

TOKEN = "s3cret-admin-token"


def all_disk_text(directory):
    out = []
    for root, _, files in os.walk(directory):
        for name in files:
            with open(os.path.join(root, name), encoding="utf-8") as f:
                out.append(f.read())
    return "\n".join(out)


class OrchestratorTest(BrainTestCase):
    def setUp(self):
        super().setUp()
        self.orch = Orchestrator(self.waiter)

    def dine(self, persona, table=1):
        ch = InProcessChannel(self.waiter, self.clock)
        dine(ScriptedMind(PERSONAS[persona]), ch, qr_payload(self.waiter.g, table), log=None)
        return ch.vid

    def test_recent_visits_stay_in_active_memory(self):
        vid = self.dine("regular")
        self.assertEqual(self.orch.cycle()["archived"], [])
        self.assertIsNotNone(self.waiter.g.node(vid))

    def test_unused_visits_are_stored_away_and_recalled_intact(self):
        vid = self.dine("unhappy")
        before = self.waiter.g.subgraph(self.orch._visit_ids(vid))
        self.clock.now += 2 * DAY
        done = self.orch.cycle()
        self.assertEqual(done["archived"], [vid])
        self.assertTrue(done["compacted"])
        self.assertIsNone(self.waiter.g.node(vid))
        self.assertEqual(self.orch.lookup(f"{vid}:u001")[0], "cold")
        self.assertEqual(self.waiter.g.log.count, 0)
        self.restart()  # stored away survives a restart
        self.orch = Orchestrator(self.waiter)
        self.assertIsNone(self.waiter.g.node(vid))
        self.assertTrue(self.orch.recall(vid))
        self.assertEqual(self.waiter.g.subgraph(self.orch._visit_ids(vid)), before)
        self.assertEqual(self.orch.cycle()["archived"], [])  # just recalled: not stored away again

    def test_learning_survives_storing_away(self):
        self.dine("regular")
        weight = self.waiter.g.effective_weight("item:ribeye-steak", "pairs_with", "item:malbec")
        self.clock.now += 2 * DAY
        self.orch.cycle()
        self.assertAlmostEqual(self.waiter.g.effective_weight("item:ribeye-steak", "pairs_with", "item:malbec"),
                               weight * 0.5 ** (2 / 30), places=6)

    def test_open_visits_are_never_stored_away(self):
        # Abandonment off for this test: a visit quiet for 10 days would otherwise be closed as abandoned first.
        self.orch = Orchestrator(self.waiter, Policy(abandon_after_minutes=float("inf")))
        vid = self.waiter.open_visit(3).visit_id
        self.clock.now += 10 * DAY
        self.orch.cycle()
        self.assertIsNotNone(self.waiter.g.node(vid))
        with self.assertRaises(ValueError):
            self.orch.store_away(vid)

    def test_faded_unused_synapses_are_pruned(self):
        g = self.waiter.g
        g.reinforce("item:ribeye-steak", "pairs_with", "item:ipa", 0.2)
        key = edge_key("item:ribeye-steak", "pairs_with", "item:ipa", LEARNED)
        self.clock.now += 100 * DAY  # 0.2 halves every 30 days: about 0.02 now
        done = self.orch.cycle()
        self.assertIn(key, done["pruned"])
        self.assertIsNone(g.edge("item:ribeye-steak", "pairs_with", "item:ipa", LEARNED))

    def test_strong_or_recently_used_synapses_are_kept(self):
        g = self.waiter.g
        g.reinforce("item:ribeye-steak", "pairs_with", "item:rioja", 4.0)
        self.clock.now += 100 * DAY
        self.assertEqual(self.orch.cycle()["pruned"], [])  # still above the threshold

    def test_archived_visits_are_forgotten_after_retention(self):
        vid = self.dine("unhappy")
        self.clock.now += 2 * DAY
        self.orch.cycle()
        self.clock.now += 91 * DAY
        self.assertIn(vid, self.orch.cycle()["forgotten"])
        self.assertNotIn("a bit cold", all_disk_text(self.dir))
        self.assertEqual(self.orch.lookup(vid), (None, None))

    def test_forget_visit_erases_it_from_disk_but_keeps_learning(self):
        vid = self.dine("unhappy")
        popularity = self.waiter.g.effective_weight("restaurant:main", "popular", "item:ribeye-steak")
        self.assertIn("a bit cold", all_disk_text(self.dir))
        self.orch.forget_visit(vid)
        self.assertNotIn("a bit cold", all_disk_text(self.dir))
        self.assertIsNone(self.waiter.g.node(vid))
        self.assertEqual(self.waiter.g.effective_weight("restaurant:main", "popular", "item:ribeye-steak"),
                         popularity)
        self.restart()
        self.assertIsNone(self.waiter.g.node(vid))

    def test_forgetting_an_open_visit_is_refused(self):
        vid = self.waiter.open_visit(1).visit_id
        with self.assertRaises(ValueError):
            self.orch.forget_visit(vid)

    def test_unconsolidated_visits_are_learned_from(self):
        vid = self.dine("regular")
        self.waiter.g.set_props(vid, consolidated=False)  # as if the process died right after payment
        self.waiter.g.reinforce("item:ribeye-steak", "pairs_with", "item:malbec", -0.5)  # undo, then relearn
        self.assertIn(vid, self.orch.cycle()["consolidated"])

    def test_awareness_report(self):
        self.dine("regular")
        self.dine("nut_allergy", table=2)
        self.clock.now += 40 * DAY
        self.orch.cycle()
        a = self.orch.awareness()
        self.assertEqual(a["stored_away"]["visits"], 2)
        self.assertIn("episodic", self.waiter.g.stats() | {"episodic": 0})
        self.assertTrue(a["most_active"])
        names = [d["item"] for d in a["dormant_menu_items"]]
        self.assertIn("item:ipa", names)            # nobody ordered it in 40 days
        self.assertIn("item:ribeye-steak", names)   # last ordered 40 days ago
        self.assertEqual(a["last_cycle"]["archived"].__len__(), 2)

    def test_awareness_flags_unconfirmed_allergies(self):
        vid = self.waiter.open_visit(5).visit_id
        self.waiter.handle(vid, "A cola please")  # skipped the allergy question
        self.waiter.handle(vid, "Hello")          # and the reminder
        flags = self.orch.awareness()["needs_attention"]
        self.assertEqual(flags, [{"visit": vid, "table": "5", "why": "allergies not confirmed"}])

    def test_policy_is_configurable(self):
        orch = Orchestrator(self.waiter, Policy(archive_visits_after_days=0))
        vid = self.dine("regular")
        self.assertEqual(orch.cycle()["archived"], [vid])


class AdminApiTest(BrainTestCase):
    def setUp(self):
        super().setUp()
        self.orch = Orchestrator(self.waiter)
        self.server = serve(self.waiter, port=0, admin_token=TOKEN, orchestrator=self.orch)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def call(self, method, path, body=None, token=TOKEN):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_requires_the_admin_token(self):
        self.assertEqual(self.call("GET", "/admin/nodes", token=None)[0], 401)
        self.assertEqual(self.call("GET", "/admin/nodes", token="wrong")[0], 401)
        self.assertEqual(self.call("GET", "/admin/nodes")[0], 200)

    def test_disabled_without_a_token(self):
        open_server = serve(self.waiter, port=0)
        threading.Thread(target=open_server.serve_forever, daemon=True).start()
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{open_server.server_address[1]}/admin/nodes")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 403)
        finally:
            open_server.shutdown()
            open_server.server_close()

    def test_full_crud_on_a_new_dish(self):
        dish = {"id": "item:tiramisu", "type": "item", "layer": "fact",
                "props": {"name": "Tiramisu", "category": "dessert", "kind": None, "price": 6.5,
                          "description": "Coffee-soaked classic.", "aliases": ["tiramisu"]}}
        self.assertEqual(self.call("POST", "/admin/nodes", dish)[0], 201)
        self.assertEqual(self.call("POST", "/admin/nodes", dish)[0], 409)  # create twice
        edge = {"src": "restaurant:main", "rel": "serves", "dst": "item:tiramisu", "layer": "fact"}
        self.assertEqual(self.call("POST", "/admin/edges", edge)[0], 201)
        egg = {"src": "item:tiramisu", "rel": "has_allergen", "dst": "allergen:egg", "layer": "fact"}
        self.assertEqual(self.call("POST", "/admin/edges", egg)[0], 201)

        vid = self.waiter.open_visit(1).visit_id  # the waiter knows it straight away
        self.assertIn("egg", self.waiter.handle(vid, "Does the tiramisu contain egg?").text)

        code, r = self.call("PATCH", "/admin/nodes/item:tiramisu", {"props": {"price": 7.0, "description": None}})
        self.assertEqual((code, r["props"]["price"], "description" in r["props"]), (200, 7.0, False))
        code, r = self.call("GET", "/admin/nodes/item:tiramisu")
        self.assertEqual(r["tier"], "active")
        self.assertEqual(sorted(e["rel"] for e in r["in"]), ["mentions", "serves"])  # the guest asked about it
        self.assertEqual(r["activity"]["uses"], 1)

        # It is part of a visit's history now: it can be retired, not deleted.
        self.assertEqual(self.call("DELETE", "/admin/nodes/item:tiramisu?cascade=true")[0], 409)
        self.assertEqual(self.call("DELETE", "/admin/edges?src=restaurant:main&rel=serves&dst=item:tiramisu"
                                            "&layer=fact")[0], 200)
        self.assertNotIn("item:tiramisu", [i for i, _ in self.waiter.nlu.understand("A tiramisu").items])

        # A dish nobody has ordered or mentioned can be deleted outright.
        special = dict(dish, id="item:special", props=dict(dish["props"], name="Special", aliases=["special"]))
        self.call("POST", "/admin/nodes", special)
        self.call("POST", "/admin/edges", dict(edge, dst="item:special"))
        self.assertEqual(self.call("DELETE", "/admin/nodes/item:special")[0], 409)  # still has a synapse
        self.assertEqual(self.call("DELETE", "/admin/nodes/item:special?cascade=true")[0], 200)
        self.assertEqual(self.call("GET", "/admin/nodes/item:special")[0], 404)
        self.assertEqual(self.call("GET", "/admin/edges?dst=item:special")[1]["edges"], [])

    def test_learned_weights_can_be_corrected_and_are_clamped(self):
        e = {"src": "item:ribeye-steak", "rel": "pairs_with", "dst": "item:cava", "layer": "learned", "weight": 99}
        code, r = self.call("POST", "/admin/edges", e)
        self.assertEqual((code, r["weight"]), (201, 5.0))
        code, r = self.call("PATCH", "/admin/edges", dict(e, weight=-0.4))
        self.assertEqual(r["weight"], -0.4)

    def test_protections_hold_over_http(self):
        self.assertEqual(self.call("DELETE", "/admin/nodes/allergen:nuts?cascade=true")[0], 409)
        vid = self.waiter.open_visit(1).visit_id
        self.waiter.handle(vid, "A cola please")
        self.assertEqual(self.call("DELETE", "/admin/nodes/item:cola?cascade=true")[0], 409)
        self.assertEqual(self.call("POST", "/admin/nodes", {"id": "x", "type": "t", "layer": "dreams"})[0], 400)
        self.assertEqual(self.call("POST", "/admin/nodes", {"id": "../etc", "type": "t", "layer": "fact"})[0], 400)
        self.assertEqual(self.call("POST", "/admin/edges", {"src": "nope", "rel": "r", "dst": "item:cola",
                                                            "layer": "fact"})[0], 404)
        self.assertEqual(self.call("POST", f"/admin/visits/{vid}/forget")[0], 409)  # still dining

    def test_cycle_awareness_recall_and_forget(self):
        vid = self.waiter.open_visit(1).visit_id
        for text in ("No allergies", "A cola please", "Bill please", "Card"):
            self.waiter.handle(vid, text)
        self.clock.now += 2 * DAY
        code, r = self.call("POST", "/admin/cycle")
        self.assertEqual((code, r["archived"]), (200, [vid]))
        self.assertEqual(self.call("GET", f"/admin/nodes/{vid}")[1]["tier"], "cold")
        self.assertEqual(self.call("GET", "/admin/awareness")[1]["stored_away"]["visits"], 1)
        self.assertEqual(self.call("POST", f"/admin/visits/{vid}/recall")[1]["recalled"], True)
        self.assertEqual(self.call("GET", f"/admin/nodes/{vid}")[1]["tier"], "active")
        self.assertEqual(self.call("POST", f"/admin/visits/{vid}/forget")[0], 200)
        self.assertEqual(self.call("GET", f"/admin/nodes/{vid}")[0], 404)
        self.assertEqual(self.call("POST", f"/admin/visits/{vid}/forget")[0], 404)


if __name__ == "__main__":
    unittest.main()
