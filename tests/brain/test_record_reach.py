"""A record a path constraint reads can't name a neuron its paths never end at, and a refused open writes nothing.

A path rule with a ``record`` kind vetoes a candidate when one of its paths ends at a neuron such a record mentions.
A mention of a type no path of the rule ends at would veto nothing, so it is refused. The check is by type, not by
reachability: an allergy no dish reaches today is still a real declaration. Nothing here imports the waiter.
"""

import unittest

from neurons.episodes import EpisodeBrain, Vetoed, declare_constraint
from neurons.graph import FACT, Graph


def repo():
    """Areas a task may be told not to change: the rule reads ``scope:`` neurons, one per area."""
    g = Graph()
    for a in ("apps", "docs"):
        g.add_node(f"area:{a}", "area", FACT)
        g.add_node(f"scope:{a}", "scope", FACT)
        g.add_edge(f"area:{a}", "in_scope", f"scope:{a}", FACT)
    declare_constraint(g, "constraint:task-scope", paths=[["in_scope"]], record="must_not_change")
    return g, EpisodeBrain(g)


def cafe():
    """A latte reaches dairy through milk; sesame is an allergen no dish has today."""
    g = Graph()
    for id, type in (("dish:latte", "dish"), ("ingredient:milk", "ingredient"), ("allergen:dairy", "allergen"),
                     ("allergen:sesame", "allergen"), ("diet:vegan", "diet")):
        g.add_node(id, type, FACT)
    g.add_edge("dish:latte", "contains", "ingredient:milk", FACT)
    g.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)
    declare_constraint(g, "allergens", paths=[["contains", "has_allergen"], ["has_allergen"]], record="allergy")
    return g, EpisodeBrain(g)


class RecordReachTest(unittest.TestCase):
    def test_a_mention_of_a_type_no_path_ends_at_is_refused_and_writes_nothing(self):
        g, b = repo()
        ep = b.open_episode("task")
        seq = g.seq
        with self.assertRaises(ValueError) as cm:
            b.record(ep, "must_not_change", mentions=["area:apps"])
        msg = str(cm.exception)
        for part in ("'must_not_change'", "'area:apps'", "'area'", "'scope'"):
            self.assertIn(part, msg)
        self.assertEqual(g.seq, seq)
        self.assertEqual(b.episode(ep)["records"], [])

    def test_one_wrong_mention_refuses_the_whole_record(self):
        g, b = repo()
        ep = b.open_episode("task")
        with self.assertRaises(ValueError):
            b.record(ep, "must_not_change", mentions=["scope:apps", "area:docs"])
        self.assertEqual(b.episode(ep)["records"], [])
        b.commit(ep, "area:apps")  # nothing was recorded, so nothing vetoes it

    def test_a_mention_of_the_type_the_paths_end_at_vetoes_as_before(self):
        g, b = repo()
        ep = b.open_episode("task")
        self.assertEqual(b.record(ep, "must_not_change", mentions=["scope:apps"])["conflicts"], [])
        with self.assertRaises(Vetoed):
            b.commit(ep, "area:apps")
        b.commit(ep, "area:docs")

    def test_an_expected_type_that_nothing_reaches_yet_is_accepted(self):
        g, b = cafe()
        ep = b.open_episode("visit")
        b.record(ep, "allergy", mentions=["allergen:sesame"])
        g.add_node("dish:halva", "dish", FACT)  # a dish with sesame arrives later: the declaration holds
        g.add_edge("dish:halva", "has_allergen", "allergen:sesame", FACT)
        with self.assertRaises(Vetoed):
            b.commit(ep, "dish:halva")
        b.commit(ep, "dish:latte")

    def test_each_path_ending_counts_and_other_types_are_refused(self):
        g, b = cafe()
        ep = b.open_episode("visit")
        for wrong in ("dish:latte", "ingredient:milk", "diet:vegan"):
            with self.subTest(mention=wrong), self.assertRaises(ValueError):
                b.record(ep, "allergy", mentions=[wrong])
        b.record(ep, "allergy", mentions=["allergen:dairy"])
        with self.assertRaises(Vetoed):
            b.commit(ep, "dish:latte")

    def test_two_rules_reading_one_kind_accept_either_rules_end_types(self):
        g, b = cafe()
        g.add_edge("ingredient:milk", "excluded_by", "diet:vegan", FACT)
        declare_constraint(g, "diets", paths=[["contains", "excluded_by"]], record="allergy")
        ep = b.open_episode("visit")
        b.record(ep, "allergy", mentions=["diet:vegan", "allergen:sesame"])
        with self.assertRaises(ValueError):
            b.record(ep, "allergy", mentions=["dish:latte"])
        with self.assertRaises(Vetoed):
            b.commit(ep, "dish:latte")

    def test_a_path_rule_in_the_v1_form_with_a_record_is_checked_too(self):
        g = Graph()
        for id, type in (("area:gate", "area"), ("guard:human", "guard"), ("area:docs", "area")):
            g.add_node(id, type, FACT)
        g.add_edge("area:gate", "guarded_as", "guard:human", FACT)
        declare_constraint(g, "guarded", paths=[["guarded_as"]], shape="path", expect="absent", record="forbids")
        b = EpisodeBrain(g)
        ep = b.open_episode("task")
        with self.assertRaises(ValueError):
            b.record(ep, "forbids", mentions=["area:gate"])
        b.record(ep, "forbids", mentions=["guard:human"])
        with self.assertRaises(Vetoed):
            b.commit(ep, "area:gate")

    def test_with_no_synapse_to_judge_by_mentions_are_accepted_as_today(self):
        g = Graph()
        g.add_node("area:x", "area", FACT)
        declare_constraint(g, "constraint:task-scope", paths=[["in_scope"]], record="must_not_change")
        b = EpisodeBrain(g)
        b.record(b.open_episode("task"), "must_not_change", mentions=["area:x"])

    def test_learned_synapses_give_no_end_types(self):
        g, b = repo()
        g.reinforce("area:apps", "in_scope", "area:docs", 0.5)  # a learned link never makes `area` expected
        with self.assertRaises(ValueError):
            b.record(b.open_episode("task"), "must_not_change", mentions=["area:docs"])

    def test_kinds_without_a_path_rule_reading_them_are_unchanged(self):
        g, b = repo()
        declare_constraint(g, "picks", shape="membership", values="episode.records[picks].mentions",
                           allowed=["scope:apps"], expect="in")
        ep = b.open_episode("task")
        b.record(ep, "note", mentions=["area:apps"])   # no constraint reads it
        b.record(ep, "picks", mentions=["area:apps"])  # read as values by a membership rule, not as a path end
        self.assertEqual([r["kind"] for r in b.episode(ep)["records"]], ["note", "picks"])

    def test_the_existence_and_case_checks_still_refuse(self):
        g, b = repo()
        ep = b.open_episode("task")
        seq = g.seq
        with self.assertRaises(ValueError) as cm:
            b.record(ep, "must_not_change", mentions=["scope:nope"])
        self.assertIn("unknown", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            b.record(ep, "Must_Not_Change", mentions=["area:apps"])
        self.assertIn("case-sensitive", str(cm.exception))
        self.assertEqual(g.seq, seq)


class OpenRefusalTest(unittest.TestCase):
    def test_a_refused_open_writes_nothing_and_uses_up_no_id(self):
        g, b = repo()
        seq = g.seq
        with self.assertRaises(ValueError) as cm:
            b.open_episode("task", context={"task": "not-a-neuron"})
        self.assertIn("'not-a-neuron'", str(cm.exception))
        self.assertEqual(g.seq, seq)
        self.assertEqual(b.open_episode("task"), "task:0001")

    def test_a_task_that_is_not_a_fact_is_refused_after_other_episodes_too(self):
        g, b = repo()
        self.assertEqual(b.open_episode("task"), "task:0001")
        seq = g.seq
        with self.assertRaises(ValueError):
            b.open_episode("task", context={"task": "task:0001"})  # an episode, not a FACT neuron
        self.assertEqual(g.seq, seq)
        self.assertEqual(b.open_episode("task"), "task:0002")

    def test_a_valid_task_still_opens(self):
        g, b = repo()
        g.add_node("step:review", "task", FACT)
        ep = b.open_episode("task", context={"task": "step:review"})
        self.assertEqual(ep, "task:0001")
        self.assertEqual(g.node(ep).props["task"], "step:review")
        self.assertEqual(b.episode(ep)["props"], {"task": "step:review"})


if __name__ == "__main__":
    unittest.main()
