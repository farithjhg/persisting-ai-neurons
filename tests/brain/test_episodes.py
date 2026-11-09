"""The episode API on a fake domain: declared constraints and signals first.

A constraint is a FACT neuron: a candidate is vetoed when a path from it, along FACT synapses only, ends at a neuron
that a record of the declared kind mentions. Learned weights never decide a veto. Nothing here imports the waiter.
"""

import unittest

from neurons.episodes import (AlreadySettled, EpisodeBrain, EpisodeClosed, Vetoed, constraint_record_kinds, constraints,
                              declare_constraint, declare_signal, signals, violations)
from neurons.graph import EPISODIC, FACT, LEARNED, Graph
from neurons.store import compact

from brain.fakes import BrainDir, Clock, memory_graph, seed


def workshop():
    """The workshop's facts plus a two-hop path: the drill uses a bit made of cobalt, which the record can mention."""
    g = memory_graph()
    g.add_node("bit:cobalt", "bit", FACT, name="Cobalt bit")
    g.add_node("metal:cobalt", "metal", FACT, name="Cobalt")
    g.add_edge("tool:drill", "uses", "bit:cobalt", FACT)
    g.add_edge("bit:cobalt", "made_of", "metal:cobalt", FACT)
    declare_constraint(g, "safe_air", paths=[["carries"]], record="sensitivity")
    return g


def sensitive_to(*mentions, kind="sensitivity"):
    return [{"kind": kind, "mentions": list(mentions)}]


class DeclareConstraintTest(unittest.TestCase):
    def test_a_constraint_is_a_fact_neuron_holding_its_rule(self):
        g = workshop()
        n = g.node("constraint:safe_air")
        self.assertEqual((n.type, n.layer), ("constraint", FACT))
        self.assertEqual(n.props, {"shape": "path_hits_record", "paths": [["carries"]], "record": "sensitivity"})
        self.assertEqual(constraints(g), [{"id": "constraint:safe_air", "shape": "path_hits_record", "paths": [["carries"]],
                                           "record": "sensitivity"}])
        self.assertEqual(constraint_record_kinds(g), {"sensitivity"})

    def test_the_id_is_the_neuron_id_and_the_prefix_is_added_when_missing(self):
        g = memory_graph()
        self.assertEqual(declare_constraint(g, "constraint:a", paths=[["carries"]], record="r"), "constraint:a")
        self.assertEqual(declare_constraint(g, "b", paths=[["carries"]], record="r"), "constraint:b")
        self.assertEqual(declare_signal(g, "signal:s", on="accepted", relation="goes_with", delta=0.1), "signal:s")
        self.assertEqual(declare_signal(g, "t", on="accepted", relation="goes_with", delta=0.1), "signal:t")
        self.assertEqual([c["id"] for c in constraints(g)], ["constraint:a", "constraint:b"])
        self.assertEqual([s["id"] for s in signals(g)], ["signal:s", "signal:t"])

    def test_a_declaration_never_lands_on_another_kind_of_neuron(self):
        g = memory_graph()
        g.add_node("constraint:c", "constraint", EPISODIC)
        g.add_node("signal:s", "note", FACT)
        seq = g.seq
        with self.assertRaises(ValueError):
            declare_constraint(g, "c", paths=[["carries"]], record="r")
        with self.assertRaises(ValueError):
            declare_signal(g, "s", on="accepted", relation="goes_with", delta=0.1)
        self.assertEqual(g.seq, seq)

    def test_a_domain_neuron_that_merely_looks_declared_is_ignored(self):
        g = workshop()
        g.add_node("constraint:house", "constraint", FACT, title="a domain fact, not a rule")
        g.add_node("signal:house", "signal", FACT, title="a domain fact, not a rule")
        self.assertEqual([c["id"] for c in constraints(g)], ["constraint:safe_air"])
        self.assertEqual(signals(g), [])
        self.assertEqual(len(violations(g, "material:resin", sensitive_to("hazard:fumes"))), 1)

    def test_bad_declarations_are_refused_and_write_nothing(self):
        g = memory_graph()
        seq = g.seq
        for paths, record in (([], "sensitivity"), ([[]], "sensitivity"), ([["carries", ""]], "sensitivity"),
                              ("carries", "sensitivity"), (5, "sensitivity"), ([5], "sensitivity"), ([["carries"]], ""),
                              ([["carries"]], None)):
            with self.subTest(paths=paths, record=record), self.assertRaises(ValueError):
                declare_constraint(g, "bad", paths=paths, record=record)
        for bad_id in ("", "constraint:", None):
            with self.subTest(id=bad_id), self.assertRaises(ValueError):
                declare_constraint(g, bad_id, paths=[["carries"]], record="sensitivity")
        self.assertEqual(g.seq, seq)
        self.assertEqual(constraints(g), [])

    def test_declaring_again_replaces_the_rule(self):
        g = workshop()
        declare_constraint(g, "safe_air", paths=[["uses", "made_of"]], record="sensitivity")
        self.assertEqual(constraints(g)[0]["paths"], [["uses", "made_of"]])
        self.assertEqual(violations(g, "material:resin", sensitive_to("hazard:fumes")), [])


class ViolationsTest(unittest.TestCase):
    def test_a_path_ending_at_a_mentioned_neuron_vetoes_with_a_reason(self):
        g = workshop()
        found = violations(g, "material:resin", sensitive_to("hazard:fumes"))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["constraint"], "constraint:safe_air")
        for part in ("safe_air", "material:resin", "carries", "hazard:fumes", "sensitivity"):
            self.assertIn(part, found[0]["reason"])

    def test_no_path_to_a_mentioned_neuron_no_veto(self):
        g = workshop()
        self.assertEqual(violations(g, "material:oak", sensitive_to("hazard:fumes")), [])
        self.assertEqual(violations(g, "material:resin", sensitive_to("material:oak")), [])
        self.assertEqual(len(violations(g, "material:resin", sensitive_to("hazard:fumes"))), 1)

    def test_without_a_record_of_the_declared_kind_nothing_is_vetoed(self):
        g = workshop()
        self.assertEqual(violations(g, "material:resin", []), [])
        self.assertEqual(violations(g, "material:resin", sensitive_to("hazard:fumes", kind="note")), [])
        self.assertEqual(violations(g, "material:resin", [{"kind": "sensitivity"}]), [])
        self.assertEqual(len(violations(g, "material:resin", sensitive_to("hazard:fumes"))), 1)

    def test_multi_hop_paths_and_any_of_several_paths(self):
        g = workshop()
        declare_constraint(g, "no_cobalt", paths=[["works_on"], ["uses", "made_of"]], record="sensitivity")
        found = violations(g, "tool:drill", sensitive_to("metal:cobalt"))
        self.assertEqual([v["constraint"] for v in found], ["constraint:no_cobalt"])
        self.assertIn("bit:cobalt", found[0]["reason"])
        self.assertEqual(violations(g, "tool:saw", sensitive_to("metal:cobalt")), [])
        self.assertEqual([v["constraint"] for v in violations(g, "tool:saw", sensitive_to("material:oak"))],
                         ["constraint:no_cobalt"])

    def test_every_violated_constraint_is_listed_in_id_order(self):
        g = workshop()
        declare_constraint(g, "a_first", paths=[["carries"]], record="sensitivity")
        found = violations(g, "material:resin", sensitive_to("hazard:fumes"))
        self.assertEqual([v["constraint"] for v in found], ["constraint:a_first", "constraint:safe_air"])

    def test_a_learned_synapse_on_a_fact_relation_is_never_followed(self):
        g = workshop()
        g.reinforce("material:oak", "carries", "hazard:fumes", 5.0)
        self.assertEqual(violations(g, "material:oak", sensitive_to("hazard:fumes")), [])
        self.assertEqual(len(violations(g, "material:resin", sensitive_to("hazard:fumes"))), 1)  # the FACT one still is

    def test_an_episodic_synapse_on_a_fact_relation_is_never_followed(self):
        g = workshop()
        g.add_edge("material:oak", "carries", "hazard:fumes", EPISODIC)
        self.assertEqual(violations(g, "material:oak", sensitive_to("hazard:fumes")), [])
        self.assertEqual(len(violations(g, "material:resin", sensitive_to("hazard:fumes"))), 1)

    def test_learned_weights_do_not_lift_a_veto(self):
        g = workshop()
        g.reinforce("material:resin", "carries", "hazard:fumes", -2.0)
        self.assertEqual(len(violations(g, "material:resin", sensitive_to("hazard:fumes"))), 1)

    def test_an_unknown_item_is_never_vetoed(self):
        g = workshop()
        self.assertEqual(violations(g, "material:ghost", sensitive_to("hazard:fumes")), [])

    def test_evaluating_writes_nothing(self):
        g = workshop()
        seq = g.seq
        violations(g, "material:resin", sensitive_to("hazard:fumes"))
        self.assertEqual(g.seq, seq)


class DeclareSignalTest(unittest.TestCase):
    def test_a_signal_is_a_fact_neuron_holding_its_rule(self):
        g = memory_graph()
        declare_signal(g, "pairs", on="accepted", relation="goes_with", delta=0.3)
        declare_signal(g, "shop_uses", on="committed", relation="uses", delta=0.1, src="shop:main")
        n = g.node("signal:pairs")
        self.assertEqual((n.type, n.layer), ("signal", FACT))
        self.assertEqual(signals(g), [
            {"id": "signal:pairs", "on": "accepted", "relation": "goes_with", "delta": 0.3, "src": None},
            {"id": "signal:shop_uses", "on": "committed", "relation": "uses", "delta": 0.1, "src": "shop:main"},
        ])
        self.assertEqual([s["id"] for s in signals(g, on="committed")], ["signal:shop_uses"])

    def test_bad_signals_are_refused_and_write_nothing(self):
        g = memory_graph()
        seq = g.seq
        bad = [
            dict(on="liked", relation="goes_with", delta=0.3),
            dict(on="accepted", relation="", delta=0.3),
            dict(on="accepted", relation="goes_with", delta=0),
            dict(on="accepted", relation="goes_with", delta="0.3"),
            dict(on="accepted", relation="goes_with", delta=True),
            dict(on="accepted", relation="goes_with", delta=float("nan")),
            dict(on="accepted", relation="goes_with", delta=float("inf")),
            dict(on="rejected", relation="goes_with", delta=float("-inf")),
            dict(on="accepted", relation="goes_with", delta=0.3, src="shop:main"),  # src is the suggestion's `for`
            dict(on="committed", relation="uses", delta=0.1),                       # committed needs a src
            dict(on="committed", relation="uses", delta=0.1, src="shop:ghost"),     # src must exist
        ]
        for kw in bad:
            with self.subTest(**{k: repr(v) for k, v in kw.items()}), self.assertRaises(ValueError):
                declare_signal(g, "bad", **kw)
        for bad_id in ("", "signal:", None):
            with self.subTest(id=bad_id), self.assertRaises(ValueError):
                declare_signal(g, bad_id, on="accepted", relation="goes_with", delta=0.3)
        self.assertEqual(g.seq, seq)
        self.assertEqual(signals(g), [])


class DeclarationsPersistTest(unittest.TestCase):
    def test_constraints_and_signals_survive_a_restart(self):
        b = BrainDir()
        self.addCleanup(b.close)
        g = b.wake()
        g.add_node("material:resin", "material", FACT)
        g.add_node("hazard:fumes", "hazard", FACT)
        g.add_node("shop:main", "shop", FACT)
        g.add_edge("material:resin", "carries", "hazard:fumes", FACT)
        declare_constraint(g, "safe_air", paths=[["carries"]], record="sensitivity")
        declare_signal(g, "shop_uses", on="committed", relation="uses", delta=0.1, src="shop:main")
        g = b.wake()
        self.assertEqual([c["id"] for c in constraints(g)], ["constraint:safe_air"])
        self.assertEqual([s["id"] for s in signals(g)], ["signal:shop_uses"])
        self.assertEqual(len(violations(g, "material:resin", sensitive_to("hazard:fumes"))), 1)



# ------------------------------------------------------------------ episodes

MATERIALS = [{"item": "material:resin", "prior": 1.0}, {"item": "material:oak", "prior": 0.8},
             {"item": "material:pine", "prior": 0.5}]


def shop_on(g):
    """The workshop use case seeded into a brain on disk (``shop`` builds one in memory)."""
    seed(g)
    g.add_node("material:pine", "material", FACT, name="Pine")
    declare_constraint(g, "safe_air", paths=[["carries"]], record="sensitivity")
    declare_signal(g, "fits", on="accepted", relation="goes_with", delta=0.5)
    declare_signal(g, "misfits", on="rejected", relation="goes_with", delta=-0.3)
    declare_signal(g, "stocked", on="committed", relation="popular", delta=0.1, src="shop:main")
    return g


def shop(clock=None):
    """The workshop as a use case: resin is off limits to anyone sensitive to fumes; what a job accepts for a tool
    teaches `goes_with`, what it turns down teaches against it, and what it uses makes a material `popular`."""
    return shop_on(Graph(clock=clock or Clock()))


def brain(clock=None):
    g = shop(clock)
    return g, EpisodeBrain(g)


def winner(s):
    return (s["winner"] or {}).get("item")


class OpenEpisodeTest(unittest.TestCase):
    def test_ids_count_per_kind_and_start_open(self):
        g, b = brain()
        self.assertEqual([b.open_episode("job"), b.open_episode("job"), b.open_episode("visit")],
                         ["job:0001", "job:0002", "visit:0001"])
        e = b.episode("job:0001")
        self.assertEqual((e["id"], e["kind"], e["status"], e["outcome"], e["closed_at"], e["pending_suggestion"]),
                         ("job:0001", "job", "open", None, None, None))
        self.assertEqual((e["suggestions"], e["commitments"], e["records"]), ([], [], []))
        self.assertEqual(e["opened_at"], g.clock())

    def test_an_id_never_lands_on_an_existing_neuron(self):
        g, b = brain()
        g.add_node("job:0001", "job", FACT)
        self.assertEqual(b.open_episode("job"), "job:0002")
        self.assertEqual(g.node("job:0001").layer, FACT)

    def test_the_counter_never_lands_on_a_domain_neuron(self):
        g, b = brain()
        g.add_node("episodes:counter", "note", FACT)
        seq = g.seq
        with self.assertRaises(ValueError):
            b.open_episode("job")
        self.assertEqual(g.seq, seq)

    def test_context_strings_are_masked_and_the_subject_kept(self):
        g, b = brain()
        ep = b.open_episode("job", context={"bench": "4", "note": "call +34 612 345 678",
                                            "who": {"mail": ["ana@example.com"]}}, subject="customer:ana")
        e = b.episode(ep)
        self.assertEqual(e["props"], {"bench": "4", "note": "call [phone]", "who": {"mail": ["[email]"]}})
        self.assertEqual(e["subject"], "customer:ana")
        self.assertNotIn("612", repr(g.to_snapshot()))

    def test_bad_kinds_and_contexts_are_refused_and_write_nothing(self):
        g, b = brain()
        seq = g.seq
        for kind, context in (("", None), ("a:b", None), (None, None), ("job", ["not", "a", "dict"]), ("job", "x"),
                              ("job", {"s": {1, 2}}), ("job", {"n": float("nan")}), ("job", {"o": object()})):
            with self.subTest(kind=kind, context=context), self.assertRaises(ValueError):
                b.open_episode(kind, context=context)
        self.assertEqual(g.seq, seq)

    def test_an_unknown_episode_is_a_key_error(self):
        g, b = brain()
        for call in (lambda: b.episode("job:0009"), lambda: b.record("job:0009", "said"),
                     lambda: b.suggest("job:0009", "material", MATERIALS), lambda: b.commit("job:0009", "material:oak"),
                     lambda: b.episode("material:oak")):
            with self.assertRaises(KeyError):
                call()

    def test_the_episode_read_is_a_copy(self):
        g, b = brain()
        ep = b.open_episode("job", context={"bench": "4"})
        b.record(ep, "said", data={"text": "hello"})
        e = b.episode(ep)
        e["props"]["bench"] = "9"
        e["records"][0]["data"]["text"] = "changed"
        self.assertEqual(b.episode(ep)["props"], {"bench": "4"})
        self.assertEqual(b.episode(ep)["records"][0]["data"], {"text": "hello"})


class RecordTest(unittest.TestCase):
    def test_a_record_is_kept_masked_with_its_mentions(self):
        g, b = brain()
        ep = b.open_episode("job")
        out = b.record(ep, "said", data={"text": "mail me at ana@example.com", "n": 3}, mentions=["tool:saw"])
        self.assertEqual(out, {"record": f"{ep}:r001", "conflicts": []})
        r = b.episode(ep)["records"][0]
        self.assertEqual((r["id"], r["kind"], r["data"], r["mentions"]),
                         (f"{ep}:r001", "said", {"text": "mail me at [email]", "n": 3}, ["tool:saw"]))
        self.assertEqual(b.record(ep, "said")["record"], f"{ep}:r002")

    def test_a_record_a_constraint_reads_rechecks_the_commitments(self):
        g, b = brain()
        ep = b.open_episode("job")
        resin = b.commit(ep, "material:resin")["commitment"]
        oak = b.commit(ep, "material:oak")["commitment"]
        out = b.record(ep, "sensitivity", mentions=["hazard:fumes"])
        self.assertEqual(len(out["conflicts"]), 1)
        c = out["conflicts"][0]
        self.assertEqual((c["commitment"], c["item"]), (resin["id"], "material:resin"))
        self.assertIn("hazard:fumes", c["reason"])
        self.assertNotEqual(oak["id"], c["commitment"])
        self.assertEqual([x["status"] for x in b.episode(ep)["commitments"]], ["committed", "committed"])

    def test_a_withdrawn_commitment_is_not_a_conflict(self):
        g, b = brain()
        ep = b.open_episode("job")
        b.withdraw(ep, b.commit(ep, "material:resin")["commitment"]["id"])
        self.assertEqual(b.record(ep, "sensitivity", mentions=["hazard:fumes"])["conflicts"], [])

    def test_a_record_no_constraint_reads_checks_nothing(self):
        g, b = brain()
        ep = b.open_episode("job")
        b.commit(ep, "material:resin")
        self.assertEqual(b.record(ep, "note", mentions=["hazard:fumes"])["conflicts"], [])

    def test_declined_rejects_the_pending_suggestion(self):
        g, b = brain()
        ep = b.open_episode("job")
        s = b.suggest(ep, "material", MATERIALS)
        b.record(ep, "declined")
        e = b.episode(ep)
        self.assertIsNone(e["pending_suggestion"])
        self.assertEqual([(x["id"], x["outcome"]) for x in e["suggestions"]], [(s["suggestion"], "rejected")])
        b.record(ep, "declined")  # nothing pending: only the record
        self.assertEqual(len(b.episode(ep)["records"]), 2)

    def test_a_repeated_key_replays_and_writes_nothing(self):
        g, b = brain()
        ep = b.open_episode("job")
        first = b.record(ep, "said", data={"text": "hi"}, idempotency_key="r-1")
        seq = g.seq
        again = b.record(ep, "said", data={"text": "something else"}, idempotency_key="r-1")
        self.assertEqual(again, dict(first, replayed=True))
        self.assertNotIn("replayed", first)
        self.assertEqual(g.seq, seq)
        self.assertEqual(len(b.episode(ep)["records"]), 1)

    def test_bad_records_are_refused_and_write_nothing(self):
        g, b = brain()
        ep = b.open_episode("job")
        seq = g.seq
        for kw in (dict(kind=""), dict(kind="said", data="text"), dict(kind="said", mentions="tool:saw"),
                   dict(kind="said", mentions=[3]), dict(kind="said", data={"s": {1}}),
                   dict(kind="said", data={"n": float("inf")})):
            with self.subTest(**{k: repr(v) for k, v in kw.items()}), self.assertRaises(ValueError):
                b.record(ep, **kw)
        self.assertEqual(g.seq, seq)


class SuggestTest(unittest.TestCase):
    def test_vetoed_candidates_are_listed_with_a_reason_and_never_win(self):
        g, b = brain()
        ep = b.open_episode("job")
        b.record(ep, "sensitivity", mentions=["hazard:fumes"])
        s = b.suggest(ep, "material", MATERIALS)
        self.assertEqual(winner(s), "material:oak")
        self.assertEqual([v["item"] for v in s["vetoed"]], ["material:resin"])
        self.assertIn("safe_air", s["vetoed"][0]["reason"])
        self.assertEqual([r["item"] for r in s["ranked"]], ["material:oak", "material:pine"])

    def test_without_learning_the_prior_decides(self):
        g, b = brain()
        s = b.suggest(b.open_episode("job"), "material", MATERIALS, for_item="tool:saw")
        self.assertEqual([(r["item"], r["prior"], r["learned"], r["score"]) for r in s["ranked"]],
                         [("material:resin", 1.0, 0.0, 1.0), ("material:oak", 0.8, 0.0, 0.8),
                          ("material:pine", 0.5, 0.0, 0.5)])
        self.assertEqual(s["vetoed"], [])

    def test_learned_weights_from_for_item_add_to_the_prior(self):
        g, b = brain()
        g.reinforce("tool:saw", "goes_with", "material:pine", 0.9)
        s = b.suggest(b.open_episode("job"), "material", MATERIALS, for_item="tool:saw")
        self.assertEqual(winner(s), "material:pine")
        self.assertAlmostEqual(s["ranked"][0]["score"], 1.4)
        other = b.suggest(b.open_episode("job"), "material", MATERIALS, for_item="tool:drill")
        self.assertEqual(winner(other), "material:resin")

    def test_without_for_item_only_committed_signals_count(self):
        g, b = brain()
        g.reinforce("tool:saw", "goes_with", "material:pine", 0.9)
        g.reinforce("shop:main", "popular", "material:oak", 0.3)
        s = b.suggest(b.open_episode("job"), "material", MATERIALS)
        self.assertEqual(winner(s), "material:oak")
        self.assertAlmostEqual(s["ranked"][0]["learned"], 0.3)

    def test_a_relation_two_signals_share_counts_once(self):
        g, b = brain()  # `fits` and `misfits` both read tool -goes_with-> material
        g.reinforce("tool:saw", "goes_with", "material:oak", 0.4)
        s = b.suggest(b.open_episode("job"), "material", MATERIALS, for_item="tool:saw")
        oak = next(r for r in s["ranked"] if r["item"] == "material:oak")
        self.assertAlmostEqual(oak["learned"], 0.4)

    def test_committed_and_rejected_items_are_dropped_withdrawn_ones_come_back(self):
        g, b = brain()
        ep = b.open_episode("job")
        s = b.suggest(ep, "material", MATERIALS)
        b.record(ep, "declined")                        # resin rejected
        c = b.commit(ep, "material:oak")["commitment"]  # oak committed
        self.assertEqual([r["item"] for r in b.suggest(ep, "material", MATERIALS)["ranked"]], ["material:pine"])
        b.withdraw(ep, c["id"])
        self.assertEqual([r["item"] for r in b.suggest(ep, "material", MATERIALS)["ranked"]],
                         ["material:oak", "material:pine"])
        self.assertEqual(winner(s), "material:resin")

    def test_duplicate_candidates_count_once(self):
        g, b = brain()
        s = b.suggest(b.open_episode("job"), "material", MATERIALS + [{"item": "material:oak", "prior": 9.0}])
        self.assertEqual([r["item"] for r in s["ranked"]], ["material:resin", "material:oak", "material:pine"])

    def test_ties_keep_the_candidates_order(self):
        g, b = brain()
        s = b.suggest(b.open_episode("job"), "material", [{"item": "material:pine", "prior": 0.5},
                                                          {"item": "material:oak", "prior": 0.5}])
        self.assertEqual(winner(s), "material:pine")

    def test_the_winner_becomes_pending_and_the_previous_pending_lapses(self):
        g, b = brain()
        ep = b.open_episode("job")
        first = b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
        second = b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
        e = b.episode(ep)
        self.assertEqual(e["pending_suggestion"], second["suggestion"])
        self.assertEqual([(x["id"], x["item"], x["for"], x["need"], x["outcome"]) for x in e["suggestions"]],
                         [(first["suggestion"], "material:resin", "tool:saw", "material", "lapsed"),
                          (second["suggestion"], "material:resin", "tool:saw", "material", None)])
        self.assertEqual(first["suggestion"], f"{ep}:s001")

    def test_with_no_candidate_left_nothing_is_suggested_and_the_pending_one_lapses(self):
        g, b = brain()
        ep = b.open_episode("job")
        first = b.suggest(ep, "material", MATERIALS)
        b.record(ep, "sensitivity", mentions=["hazard:fumes"])
        s = b.suggest(ep, "material", [{"item": "material:resin", "prior": 1.0}])
        self.assertEqual((s["winner"], s["suggestion"], s["ranked"]), (None, None, []))
        self.assertEqual([v["item"] for v in s["vetoed"]], ["material:resin"])
        e = b.episode(ep)
        self.assertIsNone(e["pending_suggestion"])
        self.assertEqual([x["outcome"] for x in e["suggestions"]], ["lapsed"])
        self.assertEqual(first["suggestion"], e["suggestions"][0]["id"])

    def test_bad_suggestions_are_refused_and_write_nothing(self):
        g, b = brain()
        ep = b.open_episode("job")
        seq = g.seq
        for kw in (dict(need="", candidates=MATERIALS), dict(need="material", candidates="material:oak"),
                   dict(need="material", candidates=[{"prior": 1.0}]),
                   dict(need="material", candidates=[{"item": "material:ghost", "prior": 1.0}]),
                   dict(need="material", candidates=[{"item": "material:oak", "prior": "high"}]),
                   dict(need="material", candidates=[{"item": "material:oak", "prior": float("nan")}]),
                   dict(need="material", candidates=MATERIALS, for_item="tool:ghost")):
            with self.subTest(**{k: repr(v) for k, v in kw.items()}), self.assertRaises(ValueError):
                b.suggest(ep, **kw)
        self.assertEqual(g.seq, seq)

    def test_a_missing_prior_is_zero(self):
        g, b = brain()
        s = b.suggest(b.open_episode("job"), "material", [{"item": "material:oak"}])
        self.assertEqual(s["ranked"][0]["prior"], 0.0)


class CommitTest(unittest.TestCase):
    def test_a_vetoed_commit_raises_with_a_reason_and_writes_nothing(self):
        g, b = brain()
        ep = b.open_episode("job")
        b.record(ep, "sensitivity", mentions=["hazard:fumes"])
        seq = g.seq
        with self.assertRaises(Vetoed) as caught:
            b.commit(ep, "material:resin", idempotency_key="c-1")
        self.assertIn("hazard:fumes", caught.exception.reason)
        self.assertEqual(g.seq, seq)
        self.assertEqual(b.episode(ep)["commitments"], [])
        with self.assertRaises(Vetoed):  # a vetoed call stored no key, so it is vetoed again
            b.commit(ep, "material:resin", idempotency_key="c-1")

    def test_a_commitment_is_kept(self):
        g, b = brain()
        ep = b.open_episode("job")
        c = b.commit(ep, "material:oak", qty=2)
        self.assertEqual(set(c), {"commitment"})
        self.assertEqual({k: c["commitment"][k] for k in ("id", "item", "qty", "status", "suggestion")},
                         {"id": f"{ep}:c001", "item": "material:oak", "qty": 2, "status": "committed",
                          "suggestion": None})
        self.assertEqual(b.episode(ep)["commitments"], [c["commitment"]])

    def test_committing_the_pending_item_accepts_it_another_item_leaves_it_pending(self):
        g, b = brain()
        ep = b.open_episode("job")
        s = b.suggest(ep, "material", MATERIALS)
        b.commit(ep, "material:oak")
        self.assertEqual(b.episode(ep)["pending_suggestion"], s["suggestion"])
        c = b.commit(ep, "material:resin")["commitment"]
        e = b.episode(ep)
        self.assertEqual((e["pending_suggestion"], e["suggestions"][0]["outcome"]), (None, "accepted"))
        self.assertEqual(c["suggestion"], s["suggestion"])

    def test_a_repeated_key_replays_and_writes_nothing(self):
        g, b = brain()
        ep = b.open_episode("job")
        first = b.commit(ep, "material:oak", idempotency_key="c-1")
        seq = g.seq
        again = b.commit(ep, "material:pine", idempotency_key="c-1")
        self.assertEqual(again, dict(first, replayed=True))
        self.assertEqual(g.seq, seq)
        self.assertEqual([c["item"] for c in b.episode(ep)["commitments"]], ["material:oak"])

    def test_a_key_belongs_to_one_operation(self):
        g, b = brain()
        ep = b.open_episode("job")
        b.record(ep, "said", idempotency_key="k")
        s = b.suggest(ep, "material", MATERIALS)
        seq = g.seq
        for call in (lambda: b.commit(ep, "material:oak", idempotency_key="k"),
                     lambda: b.settle(ep, s["suggestion"], "accepted", idempotency_key="k")):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(g.seq, seq)

    def test_keys_belong_to_their_episode(self):
        g, b = brain()
        one, two = b.open_episode("job"), b.open_episode("job")
        b.commit(one, "material:oak", idempotency_key="k")
        self.assertNotIn("replayed", b.commit(two, "material:oak", idempotency_key="k"))

    def test_bad_commits_are_refused_and_write_nothing(self):
        g, b = brain()
        ep = b.open_episode("job")
        seq = g.seq
        for item, qty in (("material:ghost", 1), ("", 1), ("material:oak", 0), ("material:oak", 1.5),
                          ("material:oak", True), ("material:oak", "2")):
            with self.subTest(item=item, qty=qty), self.assertRaises(ValueError):
                b.commit(ep, item, qty=qty)
        self.assertEqual(g.seq, seq)


class WithdrawAndSettleTest(unittest.TestCase):
    def test_withdraw_marks_the_commitment_once(self):
        g, b = brain()
        ep = b.open_episode("job")
        c = b.commit(ep, "material:oak")["commitment"]
        b.withdraw(ep, c["id"])
        seq = g.seq
        b.withdraw(ep, c["id"])
        self.assertEqual(g.seq, seq)
        self.assertEqual([x["status"] for x in b.episode(ep)["commitments"]], ["withdrawn"])
        with self.assertRaises(KeyError):
            b.withdraw(ep, f"{ep}:c009")

    def test_settle_each_outcome_and_never_twice(self):
        for outcome in ("accepted", "rejected", "lapsed"):
            with self.subTest(outcome=outcome):
                g, b = brain()
                ep = b.open_episode("job")
                s = b.suggest(ep, "material", MATERIALS)
                b.settle(ep, s["suggestion"], outcome)
                e = b.episode(ep)
                self.assertEqual((e["pending_suggestion"], e["suggestions"][0]["outcome"]), (None, outcome))
                seq = g.seq
                for again in ("accepted", "rejected", "lapsed"):
                    with self.assertRaises(AlreadySettled):
                        b.settle(ep, s["suggestion"], again)
                self.assertEqual(g.seq, seq)

    def test_settle_replays_a_key_and_refuses_bad_input(self):
        g, b = brain()
        ep = b.open_episode("job")
        s = b.suggest(ep, "material", MATERIALS)
        first = b.settle(ep, s["suggestion"], "accepted", idempotency_key="s-1")
        self.assertEqual(b.settle(ep, s["suggestion"], "accepted", idempotency_key="s-1"),
                         dict(first, replayed=True))
        with self.assertRaises(KeyError):
            b.settle(ep, f"{ep}:s009", "accepted")
        t = b.suggest(ep, "material", MATERIALS)
        with self.assertRaises(ValueError):
            b.settle(ep, t["suggestion"], "loved")


class EpisodesListTest(unittest.TestCase):
    def test_filters_by_status_kind_and_props_oldest_first(self):
        clock = Clock()
        g, b = brain(clock)
        ids = []
        for kind, bench in (("job", "4"), ("visit", "4"), ("job", "5"), ("job", "4")):
            ids.append(b.open_episode(kind, context={"bench": bench, "shift": "am"}))
            clock.now += 60
        self.assertEqual([e["id"] for e in b.episodes()], ids)
        self.assertEqual([e["id"] for e in b.episodes(kind="job")], [ids[0], ids[2], ids[3]])
        self.assertEqual([e["id"] for e in b.episodes(kind="job", props={"bench": "4"})], [ids[0], ids[3]])
        self.assertEqual([e["id"] for e in b.episodes(status="open", props={"bench": "4", "shift": "am"})],
                         [ids[0], ids[1], ids[3]])
        self.assertEqual(b.episodes(status="closed"), [])
        self.assertEqual(b.episodes()[0], b.episode(ids[0]))

    def test_at_most_two_hundred(self):
        g, b = brain()
        ids = [b.open_episode("job") for _ in range(205)]
        self.assertEqual([e["id"] for e in b.episodes()], ids[:200])



def job(b, clock, take="material:pine"):
    """A job for the saw that turns down whatever isn't `take`, then commits it when it is suggested."""
    ep = b.open_episode("job")
    s = b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
    while winner(s) != take:
        b.record(ep, "declined")
        s = b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
    b.commit(ep, take)
    out = b.close_episode(ep, "done")
    clock.now += 3600
    return ep, out


class CloseAndLearnTest(unittest.TestCase):
    def test_three_jobs_teach_the_next_winner_and_count_three_episodes(self):
        clock = Clock()
        g, b = brain(clock)
        self.assertEqual(winner(b.suggest(b.open_episode("job"), "material", MATERIALS, for_item="tool:saw")),
                         "material:resin")
        for _ in range(3):
            job(b, clock)
        self.assertEqual(winner(b.suggest(b.open_episode("job"), "material", MATERIALS, for_item="tool:saw")),
                         "material:pine")
        self.assertEqual(g.evidence("tool:saw", "goes_with", "material:pine"), {"+": 3, "-": 0})
        # job 1 turns down resin and oak; from job 2 on, pine (0.5 + 0.5 + 0.1) is suggested first and taken at once
        self.assertEqual(g.evidence("tool:saw", "goes_with", "material:resin"), {"+": 0, "-": 1})
        self.assertEqual(g.evidence("tool:saw", "goes_with", "material:oak"), {"+": 0, "-": 1})
        self.assertEqual(g.evidence("shop:main", "popular", "material:pine"), {"+": 3, "-": 0})

    def test_the_result_lists_what_was_learned_and_the_episode_is_closed(self):
        clock = Clock()
        g, b = brain(clock)
        ep, out = job(b, clock, take="material:oak")
        self.assertEqual(out["episode"], ep)
        self.assertEqual(sorted((x["signal"], x["src"], x["relation"], x["dst"], x["delta"]) for x in out["learned"]), [
            ("signal:fits", "tool:saw", "goes_with", "material:oak", 0.5),
            ("signal:misfits", "tool:saw", "goes_with", "material:resin", -0.3),
            ("signal:stocked", "shop:main", "popular", "material:oak", 0.1),
        ])
        e = b.episode(ep)
        self.assertEqual((e["status"], e["outcome"], e["closed_at"]), ("closed", "done", clock.now - 3600))
        self.assertEqual([x["id"] for x in b.episodes(status="closed")], [ep])

    def test_declined_then_committed_learns_as_accepted(self):
        g, b = brain()
        ep = b.open_episode("job")
        b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
        b.record(ep, "declined")
        b.commit(ep, "material:resin")
        b.close_episode(ep, "done")
        self.assertGreater(g.effective_weight("tool:saw", "goes_with", "material:resin"), 0)
        self.assertEqual(g.evidence("tool:saw", "goes_with", "material:resin"), {"+": 1, "-": 0})

    def test_declined_then_committed_and_withdrawn_stays_rejected(self):
        g, b = brain()
        ep = b.open_episode("job")
        b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
        b.record(ep, "declined")
        b.withdraw(ep, b.commit(ep, "material:resin")["commitment"]["id"])
        b.close_episode(ep, "done")
        self.assertLess(g.effective_weight("tool:saw", "goes_with", "material:resin"), 0)
        self.assertIsNone(g.edge("shop:main", "popular", "material:resin", LEARNED))

    def test_a_lapsed_suggestion_teaches_nothing(self):
        g, b = brain()
        ep = b.open_episode("job")
        s = b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
        b.settle(ep, s["suggestion"], "lapsed")
        self.assertEqual(b.close_episode(ep, "done")["learned"], [])
        self.assertIsNone(g.edge("tool:saw", "goes_with", "material:resin", LEARNED))

    def test_a_suggestion_pending_at_close_lapses_and_teaches_nothing(self):
        g, b = brain()
        ep = b.open_episode("job")
        b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
        self.assertEqual(b.close_episode(ep, "walked_out")["learned"], [])
        e = b.episode(ep)
        self.assertEqual((e["pending_suggestion"], e["suggestions"][0]["outcome"]), (None, "lapsed"))
        self.assertEqual(g.stats().get(LEARNED, {"edges": 0})["edges"], 0)

    def test_a_suggestion_without_for_teaches_only_through_commitments(self):
        g, b = brain()
        ep = b.open_episode("job")
        b.suggest(ep, "material", MATERIALS)
        b.commit(ep, "material:resin")
        learned = b.close_episode(ep, "done")["learned"]
        self.assertEqual([(x["src"], x["relation"], x["dst"]) for x in learned],
                         [("shop:main", "popular", "material:resin")])

    def test_one_signal_teaches_one_synapse_once_per_episode(self):
        g, b = brain()
        ep = b.open_episode("job")
        for _ in range(2):
            s = b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
            b.settle(ep, s["suggestion"], "accepted")
        b.commit(ep, "material:oak")
        b.commit(ep, "material:oak")
        b.close_episode(ep, "done")
        self.assertAlmostEqual(g.effective_weight("tool:saw", "goes_with", "material:resin"), 0.5)
        self.assertAlmostEqual(g.effective_weight("shop:main", "popular", "material:oak"), 0.1)

    def test_the_last_settled_suggestion_for_a_pair_decides_its_direction(self):
        g, b = brain()
        ep = b.open_episode("job")
        s = b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
        b.settle(ep, s["suggestion"], "accepted")      # accepted but not committed: resin is still a candidate
        self.assertEqual(winner(b.suggest(ep, "material", MATERIALS, for_item="tool:saw")), "material:resin")
        b.record(ep, "declined")                         # then turned down: the episode's last word
        learned = b.close_episode(ep, "done")["learned"]
        self.assertEqual([(x["signal"], x["dst"]) for x in learned], [("signal:misfits", "material:resin")])
        self.assertEqual(g.evidence("tool:saw", "goes_with", "material:resin"), {"+": 0, "-": 1})

    def test_a_neuron_deleted_before_the_close_teaches_nothing(self):
        g, b = brain()
        g.add_node("material:ash", "material", FACT)
        ep = b.open_episode("job")
        b.commit(ep, "material:ash")
        b.commit(ep, "material:oak")
        g.delete_node("material:ash")
        out = b.close_episode(ep, "done")
        self.assertEqual([(x["src"], x["dst"]) for x in out["learned"]], [("shop:main", "material:oak")])
        self.assertAlmostEqual(g.effective_weight("shop:main", "popular", "material:oak"), 0.1)
        self.assertEqual(b.close_episode(ep, "done"), dict(out, replayed=True))

    def test_closing_again_with_the_same_outcome_replays_without_learning(self):
        clock = Clock()
        g, b = brain(clock)
        ep, first = job(b, clock)
        seq = g.seq
        again = b.close_episode(ep, "done")
        self.assertEqual(again, dict(first, replayed=True))
        self.assertEqual(g.seq, seq)
        with self.assertRaises(EpisodeClosed):
            b.close_episode(ep, "abandoned")
        self.assertEqual(g.seq, seq)

    def test_a_close_key_replays_after_the_close_and_belongs_to_close(self):
        g, b = brain()
        ep = b.open_episode("job")
        b.record(ep, "said", idempotency_key="r")
        first = b.close_episode(ep, "done", idempotency_key="c")
        self.assertEqual(b.close_episode(ep, "done", idempotency_key="c"), dict(first, replayed=True))
        with self.assertRaises(ValueError):
            b.close_episode(b.open_episode("job"), "done", idempotency_key=3)

    def test_every_write_to_a_closed_episode_is_refused(self):
        g, b = brain()
        ep = b.open_episode("job")
        s = b.suggest(ep, "material", MATERIALS)
        c = b.commit(ep, "material:oak", idempotency_key="k")["commitment"]
        b.close_episode(ep, "done")
        seq = g.seq
        for call in (lambda: b.record(ep, "said"), lambda: b.suggest(ep, "material", MATERIALS),
                     lambda: b.commit(ep, "material:pine"), lambda: b.commit(ep, "material:oak", idempotency_key="k"),
                     lambda: b.withdraw(ep, c["id"]), lambda: b.settle(ep, s["suggestion"], "rejected")):
            with self.assertRaises(EpisodeClosed):
                call()
        self.assertEqual(g.seq, seq)

    def test_bad_outcomes_are_refused_and_write_nothing(self):
        g, b = brain()
        ep = b.open_episode("job")
        seq = g.seq
        for outcome in ("", None, 3):
            with self.subTest(outcome=outcome), self.assertRaises(ValueError):
                b.close_episode(ep, outcome)
        self.assertEqual(g.seq, seq)
        with self.assertRaises(KeyError):
            b.close_episode("job:0009", "done")


class EpisodesSurviveRestartsTest(unittest.TestCase):
    def setUp(self):
        self.b = BrainDir()
        self.addCleanup(self.b.close)
        shop_on(self.b.wake())

    def brain(self):
        return EpisodeBrain(self.b.wake())

    def test_an_episode_continues_after_a_restart(self):
        b = self.brain()
        ep = b.open_episode("job", context={"bench": "2"}, subject="customer:ana")
        s = b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
        c = b.commit(ep, "material:resin", idempotency_key="c-1")["commitment"]
        before = b.episode(ep)
        b = self.brain()
        self.assertEqual(b.episode(ep), before)
        self.assertEqual(before["pending_suggestion"], None)
        self.assertEqual(before["suggestions"][0]["id"], s["suggestion"])
        out = b.record(ep, "sensitivity", mentions=["hazard:fumes"])
        self.assertEqual([x["commitment"] for x in out["conflicts"]], [c["id"]])

    def test_idempotency_keys_still_replay_after_a_restart_and_a_compaction(self):
        b = self.brain()
        ep = b.open_episode("job")
        first = b.commit(ep, "material:oak", idempotency_key="c-1")
        b = self.brain()
        self.assertEqual(b.commit(ep, "material:oak", idempotency_key="c-1"), dict(first, replayed=True))
        compact(b.graph, self.b.dir)
        b = self.brain()
        self.assertEqual(b.commit(ep, "material:oak", idempotency_key="c-1"), dict(first, replayed=True))
        self.assertEqual(len(b.episode(ep)["commitments"]), 1)

    def test_ids_are_never_reused_after_restarts_compaction_or_archiving(self):
        b = self.brain()
        first = b.open_episode("job")
        b = self.brain()
        second = b.open_episode("job")
        compact(b.graph, self.b.dir)
        b = self.brain()
        b.graph.archive([first, second])
        b = self.brain()
        third = b.open_episode("job")
        self.assertEqual([first, second, third], ["job:0001", "job:0002", "job:0003"])

    def test_a_closed_episode_and_what_it_taught_survive(self):
        b = self.brain()
        ep = b.open_episode("job")
        b.suggest(ep, "material", MATERIALS, for_item="tool:saw")
        b.commit(ep, "material:resin")
        out = b.close_episode(ep, "done")
        weight = b.graph.effective_weight("tool:saw", "goes_with", "material:resin")
        compact(b.graph, self.b.dir)
        b = self.brain()
        e = b.episode(ep)
        self.assertEqual((e["status"], e["outcome"]), ("closed", "done"))
        self.assertEqual(b.close_episode(ep, "done"), dict(out, replayed=True))
        self.assertAlmostEqual(b.graph.effective_weight("tool:saw", "goes_with", "material:resin"), weight)
        self.assertEqual(b.graph.evidence("tool:saw", "goes_with", "material:resin"), {"+": 1, "-": 0})
        with self.assertRaises(EpisodeClosed):
            b.record(ep, "said")


class OnFailPropagationTest(unittest.TestCase):
    """on_fail from constraint props flows through violations(), suggest vetoes, Vetoed, and record conflicts."""

    def setUp(self):
        self.g, self.b = brain()

    def _declare_with_on_fail(self, on_fail):
        """Declare a constraint with the given on_fail value and record a hazard sensitivity."""
        declare_constraint(self.g, "safe_air", paths=[["carries"]], record="sensitivity", on_fail=on_fail)
        self.ep = self.b.open_episode("job")

    def test_suggest_veto_carries_on_fail_string(self):
        self._declare_with_on_fail("cancel")
        self.b.record(self.ep, "sensitivity", mentions=["hazard:fumes"])
        s = self.b.suggest(self.ep, "material", MATERIALS)
        self.assertEqual(len(s["vetoed"]), 1)
        self.assertEqual(s["vetoed"][0]["on_fail"], "cancel")

    def test_suggest_veto_resolves_moment_map_for_suggest(self):
        self._declare_with_on_fail({"suggest": "handover", "act": "refuse", "recheck": "flag"})
        self.b.record(self.ep, "sensitivity", mentions=["hazard:fumes"])
        s = self.b.suggest(self.ep, "material", MATERIALS)
        self.assertEqual(s["vetoed"][0]["on_fail"], "handover")

    def test_commit_raises_vetoed_with_correct_on_fail_string(self):
        self._declare_with_on_fail("drop")
        self.b.record(self.ep, "sensitivity", mentions=["hazard:fumes"])
        with self.assertRaises(Vetoed) as ctx:
            self.b.commit(self.ep, "material:resin")
        self.assertEqual(ctx.exception.on_fail, "drop")

    def test_commit_raises_vetoed_with_on_fail_from_moment_map_act(self):
        self._declare_with_on_fail({"suggest": "handover", "act": "confirm", "recheck": "flag"})
        self.b.record(self.ep, "sensitivity", mentions=["hazard:fumes"])
        with self.assertRaises(Vetoed) as ctx:
            self.b.commit(self.ep, "material:resin")
        self.assertEqual(ctx.exception.on_fail, "confirm")

    def test_record_conflict_carries_on_fail_for_recheck(self):
        self._declare_with_on_fail({"suggest": "handover", "act": "refuse", "recheck": "flag"})
        self.b.commit(self.ep, "material:resin")
        out = self.b.record(self.ep, "sensitivity", mentions=["hazard:fumes"])
        self.assertEqual(len(out["conflicts"]), 1)
        self.assertEqual(out["conflicts"][0]["on_fail"], "flag")

    def test_constraint_without_on_fail_defaults_to_refuse_in_all_paths(self):
        # declare without on_fail — the default
        declare_constraint(self.g, "safe_air", paths=[["carries"]], record="sensitivity")
        ep = self.b.open_episode("job")
        self.b.record(ep, "sensitivity", mentions=["hazard:fumes"])
        # suggest
        s = self.b.suggest(ep, "material", MATERIALS)
        self.assertEqual(s["vetoed"][0]["on_fail"], "refuse")
        # commit
        ep2 = self.b.open_episode("job")
        self.b.record(ep2, "sensitivity", mentions=["hazard:fumes"])
        with self.assertRaises(Vetoed) as ctx:
            self.b.commit(ep2, "material:resin")
        self.assertEqual(ctx.exception.on_fail, "refuse")
        # record conflict
        ep3 = self.b.open_episode("job")
        self.b.commit(ep3, "material:resin")
        out = self.b.record(ep3, "sensitivity", mentions=["hazard:fumes"])
        self.assertEqual(out["conflicts"][0]["on_fail"], "refuse")

    def test_all_seven_on_fail_values_propagate_correctly(self):
        from neurons.episodes import ON_FAIL
        for value in ON_FAIL:
            with self.subTest(on_fail=value):
                g, b = brain()
                declare_constraint(g, "safe_air", paths=[["carries"]], record="sensitivity", on_fail=value)
                ep = b.open_episode("job")
                b.record(ep, "sensitivity", mentions=["hazard:fumes"])
                # suggest
                s = b.suggest(ep, "material", MATERIALS)
                self.assertEqual(s["vetoed"][0]["on_fail"], value)
                # commit
                ep2 = b.open_episode("job")
                b.record(ep2, "sensitivity", mentions=["hazard:fumes"])
                with self.assertRaises(Vetoed) as ctx:
                    b.commit(ep2, "material:resin")
                self.assertEqual(ctx.exception.on_fail, value)
                # record conflict
                ep3 = b.open_episode("job")
                b.commit(ep3, "material:resin")
                out = b.record(ep3, "sensitivity", mentions=["hazard:fumes"])
                self.assertEqual(out["conflicts"][0]["on_fail"], value)


# ------------------------------------------------------- co_committed and recorded signals

def graded(clock=None):
    """The workshop with graded materials and no signals yet: oak is hard, resin and pine are soft."""
    clock = clock or Clock()
    g = seed(Graph(clock=clock))
    g.add_node("material:pine", "material", FACT, name="Pine")
    g.set_props("material:oak", grade="hard")
    g.set_props("material:resin", grade="soft")
    g.set_props("material:pine", grade="soft")
    return g, EpisodeBrain(g), clock


def taught(out):
    return [(x["signal"], x["src"], x["relation"], x["dst"]) for x in out["learned"]]


class DeclareCoCommittedAndRecordedTest(unittest.TestCase):
    def test_they_are_listed_with_their_filters_and_old_signals_keep_their_shape(self):
        g, _, _ = graded()
        declare_signal(g, "pairs", on="accepted", relation="goes_with", delta=0.3)
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.2,
                       src_where={"grade": ["hard"]}, dst_where={"grade": ["soft", None]})
        declare_signal(g, "asked", on="recorded", relation="asked_about", delta=0.1, src="shop:main",
                       record="inquiry", where={"channel": ["phone"]})
        self.assertEqual(signals(g), [
            {"id": "signal:asked", "on": "recorded", "relation": "asked_about", "delta": 0.1, "src": "shop:main",
             "record": "inquiry", "where": {"channel": ["phone"]}},
            {"id": "signal:pairs", "on": "accepted", "relation": "goes_with", "delta": 0.3, "src": None},
            {"id": "signal:then", "on": "co_committed", "relation": "then", "delta": 0.2, "src": None,
             "src_where": {"grade": ["hard"]}, "dst_where": {"grade": ["soft", None]}},
        ])
        self.assertEqual([s["id"] for s in signals(g, on="co_committed")], ["signal:then"])

    def test_redeclaring_without_filters_drops_them(self):
        g, _, _ = graded()
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.2, src_where={"grade": ["hard"]})
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.2)
        self.assertEqual(signals(g), [{"id": "signal:then", "on": "co_committed", "relation": "then", "delta": 0.2,
                                       "src": None}])
        declare_signal(g, "asked", on="recorded", relation="asked_about", delta=0.1, src="shop:main",
                       record="inquiry", where={"channel": ["phone"]})
        declare_signal(g, "asked", on="committed", relation="asked_about", delta=0.1, src="shop:main")
        self.assertNotIn("record", g.node("signal:asked").props)
        self.assertNotIn("where", g.node("signal:asked").props)

    def test_bad_declarations_are_refused_and_write_nothing(self):
        g, _, _ = graded()
        seq = g.seq
        co = dict(on="co_committed", relation="then", delta=0.2)
        rec = dict(on="recorded", relation="asked_about", delta=0.1, src="shop:main", record="inquiry")
        bad = [
            dict(co, src="shop:main"),                          # learns from the suggestion's `for`
            dict(co, record="inquiry"), dict(co, where={"a": [1]}),
            dict(co, src_where={}), dict(co, src_where=[]), dict(co, src_where={"grade": "hard"}),
            dict(co, src_where={"grade": []}), dict(co, dst_where={"grade": [["hard"]]}),
            dict(co, dst_where={"grade": [{"x": 1}]}), dict(co, dst_where={"grade": [float("nan")]}),
            dict(co, dst_where={"": ["hard"]}),
            dict(rec, src=None), dict(rec, src="shop:ghost"), dict(rec, record=None), dict(rec, record=""),
            dict(rec, src_where={"grade": ["hard"]}), dict(rec, where={"channel": "phone"}),
            dict(on="accepted", relation="goes_with", delta=0.3, src_where={"grade": ["hard"]}),
            dict(on="committed", relation="uses", delta=0.1, src="shop:main", record="inquiry"),
            dict(on="committed", relation="uses", delta=0.1, src="shop:main", where={"a": [1]}),
        ]
        for kw in bad:
            with self.subTest(**{k: repr(v) for k, v in kw.items()}), self.assertRaises(ValueError):
                declare_signal(g, "bad", **kw)
        self.assertEqual(g.seq, seq)
        self.assertEqual(signals(g), [])

    def test_they_survive_a_restart(self):
        b = BrainDir()
        self.addCleanup(b.close)
        g = b.wake()
        g.add_node("shop:main", "shop", FACT)
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.2, dst_where={"grade": ["soft"]})
        declare_signal(g, "asked", on="recorded", relation="asked_about", delta=0.1, src="shop:main",
                       record="inquiry", where={"channel": ["phone"]})
        before = signals(g)
        self.assertEqual(signals(b.wake()), before)


class CoCommittedTest(unittest.TestCase):
    def test_it_teaches_each_pair_in_commit_order(self):
        g, b, clock = graded()
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.2)
        ep = b.open_episode("job")
        b.commit(ep, "material:oak")
        clock.now += 10
        b.commit(ep, "material:pine")
        clock.now += 10
        b.commit(ep, "material:resin")
        self.assertEqual(sorted(taught(b.close_episode(ep, "done"))), [
            ("signal:then", "material:oak", "then", "material:pine"),
            ("signal:then", "material:oak", "then", "material:resin"),
            ("signal:then", "material:pine", "then", "material:resin"),
        ])
        self.assertAlmostEqual(g.effective_weight("material:oak", "then", "material:pine"), 0.2)
        self.assertIsNone(g.edge("material:pine", "then", "material:oak", LEARNED))

    def test_commitments_at_the_same_moment_teach_both_ways_and_an_item_never_itself(self):
        g, b, _ = graded()
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.2)
        ep = b.open_episode("job")
        b.commit(ep, "material:oak")
        b.commit(ep, "material:oak")
        b.commit(ep, "material:pine")
        self.assertEqual(sorted(taught(b.close_episode(ep, "done"))), [
            ("signal:then", "material:oak", "then", "material:pine"),
            ("signal:then", "material:pine", "then", "material:oak"),
        ])
        self.assertIsNone(g.edge("material:oak", "then", "material:oak", LEARNED))

    def test_withdrawn_and_deleted_commitments_teach_nothing(self):
        g, b, clock = graded()
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.2)
        g.add_node("material:ash", "material", FACT)
        ep = b.open_episode("job")
        b.commit(ep, "material:oak")
        clock.now += 1
        b.withdraw(ep, b.commit(ep, "material:resin")["commitment"]["id"])
        b.commit(ep, "material:ash")
        b.commit(ep, "material:pine")
        g.delete_node("material:ash")
        self.assertEqual(taught(b.close_episode(ep, "done")),
                         [("signal:then", "material:oak", "then", "material:pine")])

    def test_src_where_and_dst_where_filter_on_the_fact_props(self):
        g, b, clock = graded()
        declare_signal(g, "hard_then_soft", on="co_committed", relation="then", delta=0.2,
                       src_where={"grade": ["hard"]}, dst_where={"grade": ["soft"]})
        declare_signal(g, "unnamed", on="co_committed", relation="after", delta=0.1, dst_where={"label": [None]})
        ep = b.open_episode("job")
        b.commit(ep, "material:pine")
        clock.now += 1
        b.commit(ep, "material:oak")
        clock.now += 1
        b.commit(ep, "material:resin")
        out = taught(b.close_episode(ep, "done"))
        self.assertEqual([x for x in out if x[0] == "signal:hard_then_soft"],
                         [("signal:hard_then_soft", "material:oak", "then", "material:resin")])
        # a prop the neuron lacks counts as null: every material lacks `label`
        self.assertEqual(sorted(x for x in out if x[0] == "signal:unnamed"), [
            ("signal:unnamed", "material:oak", "after", "material:resin"),
            ("signal:unnamed", "material:pine", "after", "material:oak"),
            ("signal:unnamed", "material:pine", "after", "material:resin"),
        ])

    def test_a_boolean_never_matches_a_number(self):
        g, b, _ = graded()
        g.set_props("material:oak", stock=1)
        g.set_props("material:pine", stock=True)
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.2, dst_where={"stock": [True]})
        ep = b.open_episode("job")
        b.commit(ep, "material:oak")
        b.commit(ep, "material:pine")
        self.assertEqual(taught(b.close_episode(ep, "done")), [("signal:then", "material:oak", "then", "material:pine")])

    def test_a_pair_a_verdict_taught_on_the_same_relation_is_skipped(self):
        g, b, clock = graded()
        declare_signal(g, "fits", on="accepted", relation="goes_with", delta=0.5)
        declare_signal(g, "pairs", on="co_committed", relation="goes_with", delta=0.2)
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.1)
        ep = b.open_episode("job")
        b.commit(ep, "material:oak")
        clock.now += 1
        s = b.suggest(ep, "material", MATERIALS, for_item="material:oak")
        self.assertEqual(winner(s), "material:resin")
        b.commit(ep, "material:resin")  # accepts the suggestion: the verdict teaches oak -goes_with-> resin
        out = taught(b.close_episode(ep, "done"))
        self.assertEqual(sorted(out), [
            ("signal:fits", "material:oak", "goes_with", "material:resin"),
            ("signal:then", "material:oak", "then", "material:resin"),
        ])
        self.assertAlmostEqual(g.effective_weight("material:oak", "goes_with", "material:resin"), 0.5)

    def test_it_ranks_from_the_suggestions_for(self):
        g, b, _ = graded()
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.2)
        g.reinforce("material:oak", "then", "material:pine", 0.9)
        s = b.suggest(b.open_episode("job"), "material", MATERIALS, for_item="material:oak")
        self.assertEqual(winner(s), "material:pine")
        pine = next(r for r in s["ranked"] if r["item"] == "material:pine")
        self.assertAlmostEqual(pine["learned"], 0.9)
        self.assertEqual(winner(b.suggest(b.open_episode("job"), "material", MATERIALS)), "material:resin")


class RecordedTest(unittest.TestCase):
    def setUp(self):
        self.g, self.b, _ = graded()
        declare_signal(self.g, "asked", on="recorded", relation="asked_about", delta=0.1, src="shop:main",
                       record="inquiry", where={"channel": ["phone"]})

    def test_records_whose_data_matches_teach_src_to_their_mentions(self):
        ep = self.b.open_episode("job")
        self.b.record(ep, "inquiry", {"channel": "phone"}, mentions=["material:oak", "material:pine"])
        self.b.record(ep, "inquiry", {"channel": "web"}, mentions=["material:resin"])
        self.b.record(ep, "inquiry", mentions=["material:resin"])          # no channel: null is not allowed
        self.b.record(ep, "note", {"channel": "phone"}, mentions=["material:resin"])  # another kind
        self.assertEqual(taught(self.b.close_episode(ep, "done")), [
            ("signal:asked", "shop:main", "asked_about", "material:oak"),
            ("signal:asked", "shop:main", "asked_about", "material:pine"),
        ])
        self.assertIsNone(self.g.edge("shop:main", "asked_about", "material:resin", LEARNED))

    def test_without_where_every_record_of_the_kind_teaches(self):
        declare_signal(self.g, "asked", on="recorded", relation="asked_about", delta=0.1, src="shop:main",
                       record="inquiry")
        ep = self.b.open_episode("job")
        self.b.record(ep, "inquiry", mentions=["material:resin"])
        self.assertEqual(taught(self.b.close_episode(ep, "done")),
                         [("signal:asked", "shop:main", "asked_about", "material:resin")])

    def test_mentions_that_are_not_neurons_teach_nothing(self):
        self.g.add_node("material:ash", "material", FACT)
        ep = self.b.open_episode("job")
        self.b.record(ep, "inquiry", {"channel": "phone"}, mentions=["walnut", "material:ash", "material:oak"])
        self.g.delete_node("material:ash")
        self.assertEqual(taught(self.b.close_episode(ep, "done")),
                         [("signal:asked", "shop:main", "asked_about", "material:oak")])
        self.assertIsNone(self.g.node("walnut"))

    def test_it_teaches_once_per_episode_and_a_replayed_close_learns_nothing(self):
        ep = self.b.open_episode("job")
        for _ in range(3):
            self.b.record(ep, "inquiry", {"channel": "phone"}, mentions=["material:oak", "material:oak"])
        first = self.b.close_episode(ep, "done", idempotency_key="c")
        self.assertEqual(len(first["learned"]), 1)
        seq = self.g.seq
        self.assertEqual(self.b.close_episode(ep, "done"), dict(first, replayed=True))
        self.assertEqual(self.b.close_episode(ep, "done", idempotency_key="c"), dict(first, replayed=True))
        self.assertEqual(self.g.seq, seq)
        self.assertEqual(self.g.evidence("shop:main", "asked_about", "material:oak"), {"+": 1, "-": 0})
        self.assertAlmostEqual(self.g.effective_weight("shop:main", "asked_about", "material:oak"), 0.1)

    def test_it_ranks_from_its_src_with_or_without_for(self):
        self.g.reinforce("shop:main", "asked_about", "material:pine", 0.9)
        for for_item in (None, "tool:saw"):
            with self.subTest(for_item=for_item):
                s = self.b.suggest(self.b.open_episode("job"), "material", MATERIALS, for_item=for_item)
                self.assertEqual(winner(s), "material:pine")
                self.assertAlmostEqual(s["ranked"][0]["learned"], 0.9)


class CoCommittedEpisodesTest(unittest.TestCase):
    def test_a_replayed_close_teaches_pairs_exactly_once(self):
        g, b, clock = graded()
        declare_signal(g, "then", on="co_committed", relation="then", delta=0.2)
        ep = b.open_episode("job")
        b.commit(ep, "material:oak")
        clock.now += 1
        b.commit(ep, "material:pine")
        first = b.close_episode(ep, "done")
        seq = g.seq
        self.assertEqual(b.close_episode(ep, "done"), dict(first, replayed=True))
        self.assertEqual(g.seq, seq)
        self.assertEqual(g.evidence("material:oak", "then", "material:pine"), {"+": 1, "-": 0})


if __name__ == "__main__":
    unittest.main()
