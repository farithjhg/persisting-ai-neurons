"""Constraints in the ``constraint/v1`` form (docs/CONSTRAINT_CONTRACT.md), library 0.3.0.

``declare_constraint`` takes a ``shape`` and the contract's fields; ``constraints`` lists every declared rule with its
fields and whether this engine enforces it. A ``path_hits_record`` rule, or ``path`` with ``expect: absent``, is
evaluated exactly as 0.2.0 evaluates ``path_hits_record``; every other kind is stored, listed and never vetoes.
"""

import unittest

import neurons
from neurons.episodes import (EpisodeBrain, Vetoed, constraint_record_kinds, constraints, declare_constraint,
                              violations)
from neurons.graph import EPISODIC, FACT
from neurons.store import compact

from brain.fakes import BrainDir, memory_graph

ON_FAIL = {"suggest": "drop", "act": "refuse_with_alternative", "recheck": "cancel"}
V1 = {"shape": "path", "expect": "absent", "paths": [["carries"]], "record": "sensitivity",
      "engine": "constraint/v1", "owner": "usecase:workshop", "on_fail": ON_FAIL}
LEGACY = {"shape": "path_hits_record", "paths": [["carries"]], "record": "sensitivity"}
KINDS = {
    "membership": {"values": "subject.category", "allowed": ["tool", "material"], "expect": "in"},
    "compare": {"left": "subject.props.price", "op": "<=", "right": 100},
    "count": {"set": "episode.commitments", "min": 0, "max": 3},
    "required": {"ref": "subject"},
    "scope": {"a": "episode.context.customer", "b": "subject.props.customer", "keys": ["id"]},
}


def sensitive():
    return [{"kind": "sensitivity", "mentions": ["hazard:fumes"]}]


def declare_v1(g, id="safe_air", **changes):
    fields = dict(V1, **changes)
    return declare_constraint(g, id, paths=fields.pop("paths"), record=fields.pop("record"), **fields)


class DeclareV1Test(unittest.TestCase):
    def test_the_public_names(self):
        for name in ("constraints", "signals"):
            self.assertIn(name, neurons.__all__)
            self.assertTrue(callable(getattr(neurons, name)))

    def test_a_path_absent_rule_is_stored_with_its_fields_and_enforced(self):
        g = memory_graph()
        self.assertEqual(declare_v1(g), "constraint:safe_air")
        n = g.node("constraint:safe_air")
        self.assertEqual((n.type, n.layer), ("constraint", FACT))
        self.assertEqual(n.props, V1)
        self.assertEqual(constraints(g), [dict(V1, id="constraint:safe_air", enforced=True)])
        self.assertEqual(constraint_record_kinds(g), {"sensitivity"})

    def test_a_path_absent_rule_vetoes_exactly_as_the_legacy_shape(self):
        legacy, v1 = memory_graph(), memory_graph()
        declare_constraint(legacy, "safe_air", paths=[["carries"]], record="sensitivity")
        declare_v1(v1)
        # The veto logic is identical; on_fail differs (v1 has a moment-map, legacy defaults to 'refuse')
        v1_viols = violations(v1, "material:resin", sensitive())
        legacy_viols = violations(legacy, "material:resin", sensitive())
        self.assertEqual([{k: v for k, v in viol.items() if k != "on_fail"} for viol in v1_viols],
                         [{k: v for k, v in viol.items() if k != "on_fail"} for viol in legacy_viols])
        self.assertEqual(len(v1_viols), 1)
        self.assertEqual(violations(v1, "material:oak", sensitive()), [])
        self.assertEqual(violations(v1, "material:resin", []), [])

    def test_a_legacy_call_stores_and_lists_exactly_as_0_2_0(self):
        g = memory_graph()
        declare_constraint(g, "safe_air", paths=[["carries"]], record="sensitivity")
        self.assertEqual(g.node("constraint:safe_air").props, LEGACY)
        self.assertEqual(constraints(g), [dict(LEGACY, id="constraint:safe_air")])  # no `enforced`: 0.2.0's shape
        declare_constraint(g, "safe_air", paths=[["carries"]], record="sensitivity", shape="path_hits_record")
        self.assertEqual(g.node("constraint:safe_air").props, LEGACY)

    def test_a_legacy_shape_with_a_v1_field_lists_in_the_v1_form(self):
        g = memory_graph()
        declare_constraint(g, "safe_air", paths=[["carries"]], record="sensitivity", owner="tenant:r1")
        self.assertEqual(constraints(g), [dict(LEGACY, id="constraint:safe_air", owner="tenant:r1", enforced=True)])
        self.assertEqual(len(violations(g, "material:resin", sensitive())), 1)

    def test_the_other_kinds_are_stored_listed_and_enforced_when_complete(self):
        for kind, fields in KINDS.items():
            with self.subTest(kind=kind):
                g = memory_graph()
                body = dict(fields, shape=kind, engine="constraint/v1", owner="tenant:r1", on_fail="drop")
                declare_constraint(g, kind, **body)
                self.assertEqual(g.node(f"constraint:{kind}").props, body)
                self.assertEqual(constraints(g), [dict(body, id=f"constraint:{kind}", enforced=True)])
                self.assertEqual(constraint_record_kinds(g), set())

    def test_path_present_and_all_in_are_enforced_when_complete(self):
        for expect in ("present", "all_in"):
            with self.subTest(expect=expect):
                g = memory_graph()
                declare_v1(g, expect=expect, against="subject.mastered")
                listed = constraints(g)[0]
                self.assertEqual((listed["expect"], listed["against"], listed["enforced"]), (expect, "subject.mastered", True))
                self.assertEqual(constraint_record_kinds(g), {"sensitivity"})

    def test_unknown_fields_pass_through_in_their_json_form(self):
        g = memory_graph()
        declare_v1(g, against="episode.records[sensitivity].mentions", note={"by": "ops", 1: ("a", "b")})
        listed = constraints(g)[0]
        self.assertEqual(listed["against"], "episode.records[sensitivity].mentions")
        self.assertEqual(listed["note"], {"by": "ops", "1": ["a", "b"]})  # as a replay gives it back
        self.assertTrue(listed["enforced"])

    def test_on_fail_is_one_outcome_or_a_map_per_moment(self):
        g = memory_graph()
        declare_v1(g, on_fail="refuse")
        self.assertEqual(constraints(g)[0]["on_fail"], "refuse")
        declare_v1(g, on_fail={"act": "handover"})
        self.assertEqual(constraints(g)[0]["on_fail"], {"act": "handover"})
        declare_v1(g, on_fail=None)
        self.assertNotIn("on_fail", constraints(g)[0])

    def test_malformed_rules_are_refused_and_write_nothing(self):
        g = memory_graph()
        seq = g.seq
        bad = [
            dict(V1, shape="regex"), dict(V1, shape=""), dict(V1, shape=None, expect="absent"),
            dict(V1, expect="never"), {k: v for k, v in V1.items() if k != "expect"},
            dict(V1, paths=None), dict(V1, paths=[]), dict(V1, paths="carries"), dict(V1, paths=[["carries", ""]]),
            dict(V1, record=None), dict(V1, record=""),
            dict(V1, engine=""), dict(V1, engine=3),
            dict(V1, owner="nobody"), dict(V1, owner="usecase:"), dict(V1, owner="tenant:a b"), dict(V1, owner=""),
            dict(V1, owner=["usecase:x"]), dict(V1, owner="customer:1"),
            dict(V1, on_fail="explode"), dict(V1, on_fail={"suggest": "explode"}), dict(V1, on_fail={"reply": "drop"}),
            dict(V1, on_fail={}), dict(V1, on_fail=3), dict(V1, on_fail=["drop"]),
            dict(V1, enforced=True), dict(V1, type="rule"), dict(V1, layer="fact"), dict(V1, self=1), dict(V1, **{"": 1}),
            dict(V1, note={1, 2}), dict(V1, note=float("nan")), dict(V1, note=object()),
            {"shape": "membership", "values": "x", "paths": [["carries"]], "record": "sensitivity"},
        ]
        for fields in bad:
            fields = dict(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                declare_constraint(g, "bad", paths=fields.pop("paths", None), record=fields.pop("record", None),
                                   **fields)
        with self.assertRaises(TypeError):  # `id` is the neuron id, a positional parameter, never a field
            declare_constraint(g, "bad", [["carries"]], "sensitivity", id="constraint:other")
        self.assertEqual(g.seq, seq)
        self.assertEqual(constraints(g), [])
        self.assertIsNone(g.node("constraint:bad"))

    def test_a_kind_without_paths_refuses_paths_and_record(self):
        g = memory_graph()
        seq = g.seq
        with self.assertRaises(ValueError):
            declare_constraint(g, "m", paths=[["carries"]], shape="membership", values="x", allowed=[], expect="in")
        with self.assertRaises(ValueError):
            declare_constraint(g, "m", record="sensitivity", shape="membership", values="x", allowed=[], expect="in")
        self.assertEqual(g.seq, seq)

    def test_redeclaring_replaces_the_whole_rule(self):
        g = memory_graph()
        declare_v1(g, against="episode.records", note="first")
        declare_constraint(g, "safe_air", paths=[["carries"]], record="sensitivity")
        n = g.node("constraint:safe_air")
        self.assertEqual(n.props, LEGACY)  # engine, owner, on_fail, expect, against and note are gone
        self.assertEqual((n.type, n.layer), ("constraint", FACT))
        declare_constraint(g, "safe_air", shape="count", set="episode.commitments", max=2, owner="tenant:r1")
        self.assertEqual(g.node("constraint:safe_air").props,
                         {"shape": "count", "set": "episode.commitments", "max": 2, "owner": "tenant:r1"})
        self.assertEqual(violations(g, "material:resin", sensitive()), [])
        self.assertEqual(constraint_record_kinds(g), set())

    def test_a_declaration_never_lands_on_another_kind_of_neuron(self):
        g = memory_graph()
        g.add_node("constraint:c", "constraint", EPISODIC)
        seq = g.seq
        with self.assertRaises(ValueError):
            declare_v1(g, "c")
        self.assertEqual(g.seq, seq)

    def test_rules_survive_a_restart_a_compaction_and_a_replay(self):
        b = BrainDir()
        self.addCleanup(b.close)
        g = b.wake()
        g.add_node("material:resin", "material", FACT)
        g.add_node("hazard:fumes", "hazard", FACT)
        g.add_edge("material:resin", "carries", "hazard:fumes", FACT)
        declare_v1(g, against="episode.records", note="first")
        declare_constraint(g, "members", shape="membership", **KINDS["membership"], owner="tenant:r1")
        declare_v1(g, on_fail="refuse")  # a replacement that drops `against` and `note` is replayed too
        expected = constraints(g)
        self.assertNotIn("note", expected[1])
        self.assertNotIn("against", expected[1])
        g = b.wake()  # a replay of the log
        self.assertEqual(constraints(g), expected)
        self.assertEqual([c["enforced"] for c in expected], [True, True])
        self.assertEqual(expected[1]["on_fail"], "refuse")
        self.assertEqual(len(violations(g, "material:resin", sensitive())), 2)
        compact(g, b.dir)
        g = b.wake()  # from the snapshot
        self.assertEqual(constraints(g), expected)


class EpisodesOnV1RulesTest(unittest.TestCase):
    def test_a_v1_absent_rule_vetoes_in_suggest_commit_and_recheck(self):
        g = memory_graph()
        declare_v1(g)
        brain = EpisodeBrain(g)
        ep = brain.open_episode("job")
        brain.record(ep, "sensitivity", mentions=["hazard:fumes"])
        s = brain.suggest(ep, "material", [{"item": "material:resin", "prior": 1.0}, {"item": "material:oak", "prior": 0.5}])
        self.assertEqual(s["winner"]["item"], "material:oak")
        self.assertEqual([v["item"] for v in s["vetoed"]], ["material:resin"])
        self.assertIn("constraint:safe_air", s["vetoed"][0]["reason"])
        with self.assertRaises(Vetoed):
            brain.commit(ep, "material:resin")
        ep2 = brain.open_episode("job")
        brain.commit(ep2, "material:resin")
        conflicts = brain.record(ep2, "sensitivity", mentions=["hazard:fumes"])["conflicts"]
        self.assertEqual([c["item"] for c in conflicts], ["material:resin"])

    def test_an_incomplete_rule_remains_unenforced_and_takes_part_in_no_veto(self):
        g = memory_graph()
        declare_constraint(g, "incomplete", shape="count", set="episode.commitments", owner="usecase:workshop")
        self.assertFalse(constraints(g)[0]["enforced"])
        brain = EpisodeBrain(g)
        ep = brain.open_episode("job")
        s = brain.suggest(ep, "material", [{"item": "material:resin", "prior": 1.0}])
        self.assertEqual(s["winner"]["item"], "material:resin")
        self.assertEqual(s["vetoed"], [])
        brain.commit(ep, "material:resin")


GUARD = {"shape": "path", "expect": "absent", "paths": [["guarded_as"]], "against": "guard:human-only",
         "owner": "usecase:repo", "on_fail": "refuse"}


def guarded(g):
    """A file guarded as human-only, and one that is not."""
    g.add_node("guard:human-only", "guard", FACT)
    g.add_node("file:approved", "file", FACT)
    g.add_node("file:readme", "file", FACT)
    g.add_edge("file:approved", "guarded_as", "guard:human-only", FACT)
    return g


def declare_guard(g, id="constraint:human-only", **changes):
    fields = {k: v for k, v in dict(GUARD, **changes).items() if v is not None}
    return declare_constraint(g, id, paths=fields.pop("paths"), record=fields.pop("record", None), **fields)


class AbsentAgainstTest(unittest.TestCase):
    """A ``path`` rule with ``expect: absent`` names its targets with ``record`` or ``against``; with neither it is
    refused."""

    def test_an_absent_rule_declared_with_against_and_no_record_is_stored_and_enforced(self):
        g = guarded(memory_graph())
        self.assertEqual(declare_guard(g), "constraint:human-only")
        n = g.node("constraint:human-only")
        self.assertEqual((n.type, n.layer), ("constraint", FACT))
        self.assertEqual(n.props, GUARD)
        self.assertNotIn("record", n.props)
        self.assertEqual(constraints(g), [dict(GUARD, id="constraint:human-only", enforced=True)])

    def test_against_may_be_a_list_of_neuron_ids(self):
        g = guarded(memory_graph())
        declare_guard(g, against=["guard:human-only", "guard:other"])
        self.assertEqual(g.node("constraint:human-only").props["against"], ["guard:human-only", "guard:other"])
        self.assertIs(constraints(g)[0]["enforced"], True)
        self.assertEqual(len(violations(g, "file:approved", [])), 1)
        self.assertEqual(violations(g, "file:readme", []), [])
        declare_guard(g, against=("guard:human-only",))  # a tuple is stored in its JSON form, as `paths` is
        self.assertEqual(g.node("constraint:human-only").props["against"], ["guard:human-only"])

    def test_the_veto_holds_in_an_episode_with_no_records(self):
        g = guarded(memory_graph())
        declare_guard(g)
        brain = EpisodeBrain(g)
        ep = brain.open_episode("session")
        s = brain.suggest(ep, "file", [{"item": "file:approved", "prior": 1.0}, {"item": "file:readme", "prior": 0.5}])
        self.assertEqual(s["winner"]["item"], "file:readme")
        self.assertEqual([v["item"] for v in s["vetoed"]], ["file:approved"])
        self.assertIn("constraint:human-only", s["vetoed"][0]["reason"])
        self.assertIn("guard:human-only", s["vetoed"][0]["reason"])
        with self.assertRaises(Vetoed):
            brain.commit(ep, "file:approved")
        brain.commit(ep, "file:readme")

    def test_an_against_rule_survives_a_replay(self):
        b = BrainDir()
        self.addCleanup(b.close)
        g = guarded(b.wake())
        declare_guard(g)
        expected = constraints(g)
        g = b.wake()
        self.assertEqual(constraints(g), expected)
        self.assertEqual(len(violations(g, "file:approved", [])), 1)

    def test_an_absent_rule_with_neither_record_nor_a_usable_against_is_refused_and_writes_nothing(self):
        g = guarded(memory_graph())
        seq = g.seq
        for against in (None, "", [], [""], [3], ["guard:human-only", ""], 3, {"a": 1}, True):
            with self.subTest(against=against):
                with self.assertRaises(ValueError) as caught:
                    declare_guard(g, against=against)
                self.assertIn("record", str(caught.exception))
                self.assertIn("against", str(caught.exception))
        with self.assertRaises(ValueError):  # a record given empty is refused, against or not
            declare_guard(g, record="")
        self.assertEqual(g.seq, seq)
        self.assertEqual(constraints(g), [])
        self.assertIsNone(g.node("constraint:human-only"))

    def test_path_hits_record_still_needs_a_record(self):
        g = guarded(memory_graph())
        seq = g.seq
        for shape in ("path_hits_record", None):
            with self.subTest(shape=shape), self.assertRaises(ValueError):
                declare_constraint(g, "legacy", paths=[["guarded_as"]], shape=shape, against="guard:human-only")
        self.assertEqual(g.seq, seq)

    def test_a_rule_with_both_record_and_against_is_stored_as_before_and_record_decides(self):
        g = guarded(memory_graph())
        declare_guard(g, record="sensitivity")
        self.assertEqual(g.node("constraint:human-only").props, dict(GUARD, record="sensitivity"))
        self.assertEqual(violations(g, "file:approved", []), [])  # no `sensitivity` record mentions the guard
        self.assertEqual(len(violations(g, "file:approved", [{"kind": "sensitivity",
                                                               "mentions": ["guard:human-only"]}])), 1)


if __name__ == "__main__":
    unittest.main()
