"""The episode API on a fake domain: declared constraints and signals first.

A constraint is a FACT neuron: a candidate is vetoed when a path from it, along FACT synapses only, ends at a neuron
that a record of the declared kind mentions. Learned weights never decide a veto. Nothing here imports the waiter.
"""

import unittest

from neurons.episodes import constraint_record_kinds, constraints, declare_constraint, declare_signal, signals, violations
from neurons.graph import EPISODIC, FACT

from brain.fakes import BrainDir, memory_graph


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


if __name__ == "__main__":
    unittest.main()
