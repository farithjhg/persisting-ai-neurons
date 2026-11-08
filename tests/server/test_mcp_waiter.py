"""The waiter's brain through MCP with no admin tools: seeded on open, the allergen guard vetoes, pairings learn what
the waiter's consolidation learns, replays change nothing, an episode survives a restart, and waiter visits and API
episodes share one brain without overwriting each other."""

import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from neurons import open_brain
from neurons.episodes import EpisodeBrain
from neurons.graph import FACT, LEARNED
from neurons.mcp import LocalBackend, McpServer
from examples.waiter_brain import Waiter
from examples.waiter_brain.consolidation import ACCEPTED, REJECTED
from examples.waiter_brain.orchestrator import Orchestrator
from examples.waiter_brain.restaurant import (ALLERGEN_CONSTRAINT, KNOWLEDGE_VERSION, PAIRING_SIGNALS, RESTAURANT_ID,
                                     seed)

ROOT = Path(__file__).resolve().parents[2]
RIBEYE, MALBEC, RIOJA, IPA = "item:ribeye-steak", "item:malbec", "item:rioja", "item:ipa"
BROWNIE, SORBET = "item:chocolate-brownie", "item:lemon-sorbet"
WINES = [{"item": MALBEC, "prior": 1.0}, {"item": RIOJA, "prior": 0.8}, {"item": IPA, "prior": 0.6}]


class WaiterMcpTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="waiter-mcp-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.g = open_brain(self.dir, durable=False)
        self.addCleanup(lambda: self.g.log.close())
        seed(self.g)
        self.mcp = McpServer(LocalBackend(self.g, name="waiter"), enable_admin=False)

    def call(self, name, arguments=None, error=None):
        resp = self.mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": name, "arguments": arguments or {}}})
        self.assertNotIn("error", resp, resp)
        result = resp["result"]
        self.assertEqual(result["isError"], error is not None, result)
        if error is not None:
            self.assertEqual(result["structuredContent"]["code"], error, result)
        return result["structuredContent"]

    def episode(self, *, allergy=None):
        ep = self.call("brain_open_episode", {"kind": "visit", "context": {"table": "3"}})["id"]
        if allergy:
            self.call("brain_record", {"episode": ep, "kind": "allergy", "mentions": allergy})
        return ep

    def replay(self, name, arguments):
        """Call twice with the same key: the second is the first's answer, marked as a replay."""
        first = self.call(name, arguments)
        again = self.call(name, arguments)
        self.assertIs(again.pop("replayed"), True)
        self.assertEqual(again, first)
        return first

    def learned(self, dst):
        return round(self.g.effective_weight(RIBEYE, "pairs_with", dst, LEARNED), 6)

    # ------------------------------------------------------------------ gap 2: usable without admin tools

    def test_seeded_brain_is_usable_without_admin_tools(self):
        tools = {t["name"] for t in self.mcp.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]}
        self.assertNotIn("brain_declare_constraint", tools)
        self.assertNotIn("brain_declare_signal", tools)
        status = self.call("brain_status")
        guard = {c["id"]: c for c in status["constraints"]}[ALLERGEN_CONSTRAINT]
        self.assertTrue(guard["enforced"])
        self.assertEqual(guard["record"], "allergy")
        self.assertEqual({s["id"]: (s["on"], s["relation"], s["delta"]) for s in status["signals"]},
                         {"signal:pairing-accepted": ("accepted", "pairs_with", ACCEPTED),
                          "signal:pairing-rejected": ("rejected", "pairs_with", REJECTED)})
        ep = self.episode()
        self.assertEqual(self.call("brain_suggest", {"episode": ep, "need": "drink", "for": RIBEYE,
                                                     "candidates": WINES})["winner"]["item"], MALBEC)

    def test_seed_is_idempotent_and_upgrades_a_brain_from_before_the_rules(self):
        before = self.g.stats()
        self.assertFalse(seed(self.g))
        self.assertEqual(self.g.stats(), before)
        for nid in [ALLERGEN_CONSTRAINT, *PAIRING_SIGNALS]:
            self.g.delete_node(nid)
        self.g.set_props(RESTAURANT_ID, version=3)
        self.assertTrue(seed(self.g))
        self.assertEqual(self.g.node(RESTAURANT_ID).props["version"], KNOWLEDGE_VERSION)
        self.assertEqual(self.g.stats(), before)
        self.assertEqual(self.g.node(ALLERGEN_CONSTRAINT).layer, FACT)

    # ------------------------------------------------------------------ gap 1: the allergen guard over MCP

    def test_allergy_vetoes_through_an_ingredient_and_learning_cannot_lift_it(self):
        self.g.reinforce(RIBEYE, "pairs_with", BROWNIE, 5.0)  # as strong as learning can ever make it
        ep = self.episode(allergy=["allergen:nuts"])
        got = self.call("brain_suggest", {"episode": ep, "need": "dessert", "for": RIBEYE,
                                          "candidates": [{"item": BROWNIE, "prior": 1.0}, {"item": SORBET}]})
        self.assertEqual(got["winner"]["item"], SORBET)
        self.assertEqual([v["item"] for v in got["vetoed"]], [BROWNIE])
        self.assertIn(ALLERGEN_CONSTRAINT, json.dumps(got["vetoed"]))
        refused = self.call("brain_commit", {"episode": ep, "item": BROWNIE}, error="vetoed")
        self.assertEqual(refused["item"], BROWNIE)
        self.assertEqual(self.call("brain_get_episode", {"episode": ep})["commitments"], [])

    def test_allergy_vetoes_a_direct_allergen(self):
        ep = self.episode(allergy=["allergen:gluten"])
        got = self.call("brain_suggest", {"episode": ep, "need": "drink", "for": RIBEYE, "candidates": WINES})
        self.assertEqual([v["item"] for v in got["vetoed"]], [IPA])
        self.assertEqual([r["item"] for r in got["ranked"]], [MALBEC, RIOJA])
        self.call("brain_commit", {"episode": ep, "item": IPA}, error="vetoed")

    def test_allergy_declared_after_an_order_flags_it(self):
        ep = self.episode()
        self.call("brain_commit", {"episode": ep, "item": BROWNIE})
        rec = self.call("brain_record", {"episode": ep, "kind": "allergy", "mentions": ["allergen:nuts"]})
        self.assertEqual([c["item"] for c in rec["conflicts"]], [BROWNIE])

    def test_other_record_kinds_do_not_veto(self):
        ep = self.episode()
        self.call("brain_record", {"episode": ep, "kind": "said", "mentions": ["allergen:nuts"]})
        self.call("brain_commit", {"episode": ep, "item": BROWNIE})

    # ------------------------------------------------------------------ learning, as the waiter learns

    def test_pairing_lessons_match_the_waiters_consolidation(self):
        priors = {d: self.g.effective_weight(RIBEYE, "pairs_with", d, FACT) for d in (MALBEC, RIOJA)}
        ep = self.episode()
        self.call("brain_commit", {"episode": ep, "item": RIBEYE})
        s1 = self.call("brain_suggest", {"episode": ep, "need": "drink", "for": RIBEYE, "candidates": WINES})
        self.call("brain_settle", {"episode": ep, "suggestion": s1["suggestion"], "outcome": "rejected"})
        s2 = self.call("brain_suggest", {"episode": ep, "need": "drink", "for": RIBEYE, "candidates": WINES})
        self.assertEqual(s2["winner"]["item"], RIOJA)  # a rejected item is not offered again in the visit
        self.call("brain_settle", {"episode": ep, "suggestion": s2["suggestion"], "outcome": "accepted"})
        closed = self.call("brain_close_episode", {"episode": ep, "outcome": "paid"})
        self.assertEqual({(x["dst"], x["delta"]) for x in closed["learned"]}, {(MALBEC, REJECTED), (RIOJA, ACCEPTED)})
        self.assertEqual((self.learned(MALBEC), self.learned(RIOJA)), (REJECTED, ACCEPTED))
        self.assertEqual({d: self.g.effective_weight(RIBEYE, "pairs_with", d, FACT) for d in priors}, priors)
        nxt = self.call("brain_suggest", {"episode": self.episode(), "need": "drink", "for": RIBEYE,
                                          "candidates": WINES})
        self.assertEqual(nxt["winner"]["item"], RIOJA)

    def test_a_lapsed_suggestion_teaches_nothing(self):
        ep = self.episode()
        self.call("brain_suggest", {"episode": ep, "need": "drink", "for": RIBEYE, "candidates": WINES})
        self.assertEqual(self.call("brain_close_episode", {"episode": ep, "outcome": "paid"})["learned"], [])
        self.assertEqual(self.learned(MALBEC), 0.0)

    # ------------------------------------------------------------------ replays

    def test_replayed_calls_with_the_same_key_change_nothing(self):
        ep = self.episode()
        rec = {"episode": ep, "kind": "allergy", "mentions": ["allergen:gluten"], "idempotency_key": "r1"}
        self.replay("brain_record", rec)
        commit = {"episode": ep, "item": RIBEYE, "idempotency_key": "c1"}
        self.replay("brain_commit", commit)
        s = self.call("brain_suggest", {"episode": ep, "need": "drink", "for": RIBEYE, "candidates": WINES})
        settle = {"episode": ep, "suggestion": s["suggestion"], "outcome": "rejected", "idempotency_key": "s1"}
        self.replay("brain_settle", settle)
        close = {"episode": ep, "outcome": "paid", "idempotency_key": "x1"}
        self.replay("brain_close_episode", close)
        got = self.call("brain_get_episode", {"episode": ep})
        self.assertEqual(len(got["records"]), 1)
        self.assertEqual(len(got["commitments"]), 1)
        self.assertEqual(self.learned(MALBEC), REJECTED)  # learned once, not twice
        self.assertEqual(self.g.evidence(RIBEYE, "pairs_with", MALBEC), {"+": 0, "-": 1})

    # ------------------------------------------------------------------ waiter visits and API episodes

    def test_waiter_visits_and_api_episodes_never_overwrite_each_other(self):
        api = EpisodeBrain(self.g)
        first = api.open_episode("visit")
        waiter = Waiter(self.g)
        vid = waiter.open_visit(5).visit_id
        self.assertNotEqual(vid, first)
        self.assertEqual(self.g.node(first).type, "episode")
        self.assertEqual(self.g.node(vid).type, "visit")
        third = api.open_episode("visit")
        self.assertNotIn(third, (first, vid))
        waiter.handle(vid, "No allergies, thanks")  # the waiter's own visit still works
        self.assertEqual(api.episode(first)["status"], "open")

    def test_an_archived_visit_keeps_its_id_and_its_erase_never_touches_an_api_episode(self):
        waiter = Waiter(self.g)
        orch = Orchestrator(waiter)
        vid = waiter.open_visit(5).visit_id
        waiter.abandon_visit(vid)
        orch.store_away(vid)
        self.assertIsNone(self.g.node(vid))
        ep = self.call("brain_open_episode", {"kind": "visit"})["id"]
        self.assertNotEqual(ep, vid)  # the stored-away visit's id is not issued again
        self.assertTrue(orch.recall(vid))
        self.assertEqual(self.g.node(vid).type, "visit")
        self.call("brain_close_episode", {"episode": ep, "outcome": "paid"})
        with self.assertRaises(KeyError):
            orch.forget_visit(ep)  # an API episode is not the waiter's to erase
        self.assertEqual(self.g.node(ep).type, "episode")

    def test_the_waiter_never_reissues_an_api_episode_id_even_once_the_episode_is_erased(self):
        ep = self.call("brain_open_episode", {"kind": "visit"})["id"]
        self.g.delete_node(ep, cascade=True)  # erased, e.g. by an admin
        self.assertNotEqual(Waiter(self.g).open_visit(1).visit_id, ep)

    def test_seed_reserves_the_ids_a_waiter_already_issued(self):
        self.g.set_props(RESTAURANT_ID, visits_opened=7)  # a brain whose visits were issued before the shared counter
        seed(self.g)
        self.assertEqual(self.call("brain_open_episode", {"kind": "visit"})["id"], "visit:0008")
        self.assertEqual(Waiter(self.g).open_visit(1).visit_id, "visit:0009")

    # ------------------------------------------------------------------ the guard fails closed on slips

    def test_an_allergy_mention_that_is_not_a_neuron_is_refused(self):
        ep = self.episode()
        for slip in (["allergen:milk"], ["nuts"], ["allergen:nuts", "allergen:peanut"]):
            self.call("brain_record", {"episode": ep, "kind": "allergy", "mentions": slip}, error="bad_request")
        self.assertEqual(self.call("brain_get_episode", {"episode": ep})["records"], [])
        self.call("brain_commit", {"episode": ep, "item": "item:garlic-prawns"})  # nothing recorded, nothing vetoed

    def test_a_constrained_kind_in_another_case_is_refused(self):
        ep = self.episode()
        self.call("brain_record", {"episode": ep, "kind": "Allergy", "mentions": ["allergen:dairy"]},
                  error="bad_request")
        self.call("brain_record", {"episode": ep, "kind": "said", "mentions": ["anything:at-all"]})  # unconstrained

    def test_mcp_json_serves_the_seeded_waiter_brain(self):
        server = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["neurons"]
        self.assertEqual(server["args"][:2], ["-m", "examples.waiter_brain.brain_mcp"])
        self.assertIn("--brain", server["args"])


class WaiterMcpProcessTest(unittest.TestCase):
    """The real entry point, over stdio, on an empty directory, across a restart."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="waiter-mcp-proc-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def session(self, *calls):
        msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}}]
        msgs += [{"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": n, "arguments": a}}
                 for i, (n, a) in enumerate(calls, 1)]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))
        proc = subprocess.run([sys.executable, "-m", "examples.waiter_brain.brain_mcp", "--brain", self.dir],
                              input="".join(json.dumps(m) + "\n" for m in msgs), capture_output=True, text=True,
                              timeout=60, cwd=ROOT, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        replies = {r["id"]: r["result"] for r in map(json.loads, proc.stdout.splitlines())}
        for i in range(1, len(calls) + 1):
            self.assertFalse(replies[i]["isError"], replies[i])
        return [replies[i]["structuredContent"] for i in range(1, len(calls) + 1)]

    def test_empty_directory_is_seeded_and_an_episode_survives_a_restart(self):
        status, opened = self.session(("brain_status", {}), ("brain_open_episode", {"kind": "visit"}))
        self.assertIn(ALLERGEN_CONSTRAINT, [c["id"] for c in status["constraints"]])
        ep = opened["id"]
        _, _, s = self.session(
            ("brain_record", {"episode": ep, "kind": "allergy", "mentions": ["allergen:gluten"]}),
            ("brain_commit", {"episode": ep, "item": RIBEYE}),
            ("brain_suggest", {"episode": ep, "need": "drink", "for": RIBEYE, "candidates": WINES}))
        self.assertEqual(s["winner"]["item"], MALBEC)

        got, again, _, closed = self.session(  # a new process: the brain woke up from disk
            ("brain_get_episode", {"episode": ep}),
            ("brain_suggest", {"episode": ep, "need": "drink", "for": RIBEYE, "candidates": WINES}),
            ("brain_settle", {"episode": ep, "suggestion": "%s:s002" % ep, "outcome": "rejected"}),
            ("brain_close_episode", {"episode": ep, "outcome": "paid"}))
        self.assertEqual(got["status"], "open")
        self.assertEqual([r["kind"] for r in got["records"]], ["allergy"])
        self.assertEqual([c["item"] for c in got["commitments"]], [RIBEYE])
        self.assertEqual(got["pending_suggestion"], s["suggestion"])
        self.assertEqual([v["item"] for v in again["vetoed"]], [IPA])  # the guard still holds after the restart
        self.assertEqual(again["suggestion"], "%s:s002" % ep)
        self.assertEqual([(x["dst"], x["delta"]) for x in closed["learned"]], [(MALBEC, REJECTED)])

        g = open_brain(self.dir, durable=False)
        try:
            self.assertEqual(round(g.effective_weight(RIBEYE, "pairs_with", MALBEC, LEARNED), 6), REJECTED)
        finally:
            g.log.close()


class DemoClockTest(unittest.TestCase):
    def test_demo_nights_end_before_now_and_recently(self):
        clock = runpy.run_path(str(ROOT / "demo.py"))["Clock"]()
        week = 7 * 86400.0
        self.assertAlmostEqual(clock(), time.time() - week, delta=60)
        self.assertLess(clock() + 5 * 86400.0, time.time())  # all five nights happen before the real now


if __name__ == "__main__":
    unittest.main()
