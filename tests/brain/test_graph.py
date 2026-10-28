import unittest

from neurons.graph import (EPISODIC, FACT, LEARNED, LEARNED_MAX, LEARNED_MIN, Graph, ProtectedError, ReferencedError,
                           edge_key)
from neurons.store import ColdStorage, compact

from brain.fakes import DAY, BrainDir, Clock, memory_graph, open_episode, seed


class LayersTest(unittest.TestCase):
    def test_layers_keep_fact_and_learned_synapses_apart(self):
        g = memory_graph()
        g.add_edge("tool:saw", "goes_with", "tool:drill", FACT, weight=1.0)
        g.reinforce("tool:saw", "goes_with", "tool:drill", -0.5)
        self.assertEqual(g.effective_weight("tool:saw", "goes_with", "tool:drill", FACT), 1.0)
        self.assertEqual(g.effective_weight("tool:saw", "goes_with", "tool:drill", LEARNED), -0.5)

    def test_reinforce_only_ever_writes_the_learned_layer(self):
        g = memory_graph()
        g.reinforce("tool:saw", "goes_with", "material:oak", 0.7)
        layers = {e.layer for e in g.out("tool:saw", "goes_with")}
        self.assertEqual(layers, {LEARNED})
        self.assertEqual(g.stats()[LEARNED], {"nodes": 0, "edges": 1})

    def test_unknown_layer_is_rejected(self):
        with self.assertRaises(ValueError):
            Graph().add_node("a", "thing", "dreams")

    def test_edge_to_missing_node_is_rejected(self):
        g = memory_graph()
        with self.assertRaises(KeyError):
            g.add_edge("tool:saw", "works_on", "material:ghost", FACT)
        with self.assertRaises(KeyError):
            g.reinforce("tool:saw", "goes_with", "material:ghost", 0.1)


class LearningTest(unittest.TestCase):
    def test_learned_weight_halves_every_half_life(self):
        clock = Clock()
        g = memory_graph(clock)
        g.half_life = 30 * DAY
        g.reinforce("tool:saw", "goes_with", "material:oak", 1.0)
        clock.now += 30 * DAY
        self.assertAlmostEqual(g.effective_weight("tool:saw", "goes_with", "material:oak"), 0.5, places=6)
        g.reinforce("tool:saw", "goes_with", "material:oak", 0.5)  # decays to now first, then adds
        self.assertAlmostEqual(g.effective_weight("tool:saw", "goes_with", "material:oak"), 1.0, places=6)

    def test_reinforce_is_clamped_at_both_ends(self):
        g = memory_graph()
        for _ in range(50):
            g.reinforce("tool:saw", "goes_with", "material:oak", 1.0)
        self.assertEqual(g.effective_weight("tool:saw", "goes_with", "material:oak"), LEARNED_MAX)
        for _ in range(50):
            g.reinforce("tool:saw", "goes_with", "material:oak", -1.0)
        self.assertEqual(g.effective_weight("tool:saw", "goes_with", "material:oak"), LEARNED_MIN)

    def test_unknown_synapse_has_zero_weight(self):
        g = memory_graph()
        self.assertEqual(g.effective_weight("tool:saw", "goes_with", "material:oak"), 0.0)

    def test_reinforcing_activates_the_synapse(self):
        clock = Clock()
        g = memory_graph(clock)
        g.reinforce("tool:saw", "goes_with", "material:oak", 0.2)
        self.assertEqual(g.last_used(edge_key("tool:saw", "goes_with", "material:oak", LEARNED)), clock.now)


class LongTermMemoryTest(unittest.TestCase):
    """Once a synapse reaches LONG_TERM_AT it never decays below LONG_TERM_SHARE of its peak, in the same direction."""

    def setUp(self):
        from neurons import graph
        self.at, self.share = getattr(graph, "LONG_TERM_AT", None), getattr(graph, "LONG_TERM_SHARE", None)
        self.clock = Clock()
        self.g = memory_graph(self.clock)

    def w(self, g=None):
        return (g or self.g).effective_weight("tool:saw", "goes_with", "material:oak")

    def test_the_thresholds(self):
        self.assertEqual((self.at, self.share), (1.0, 0.25))

    def test_a_strong_synapse_keeps_a_floor_after_a_quiet_year(self):
        for _ in range(4):
            self.g.reinforce("tool:saw", "goes_with", "material:oak", 0.5)
        self.clock.now += 365 * DAY
        self.assertAlmostEqual(self.w(), 0.25 * 2.0, places=6)

    def test_the_floor_keeps_the_direction_of_a_negative_peak(self):
        self.g.reinforce("tool:saw", "goes_with", "material:oak", -1.6)
        self.clock.now += 365 * DAY
        self.assertAlmostEqual(self.w(), -0.25 * 1.6, places=6)

    def test_decay_above_the_floor_is_unchanged(self):
        self.g.reinforce("tool:saw", "goes_with", "material:oak", 2.0)
        self.clock.now += 30 * DAY
        self.assertAlmostEqual(self.w(), 1.0, places=6)

    def test_a_synapse_that_never_reached_the_threshold_fades_as_before(self):
        self.g.reinforce("tool:saw", "goes_with", "material:oak", 0.9)
        self.clock.now += 300 * DAY
        self.assertAlmostEqual(self.w(), 0.9 * 0.5 ** 10, places=9)

    def test_feedback_can_still_pull_a_long_term_synapse_below_its_floor(self):
        self.g.reinforce("tool:saw", "goes_with", "material:oak", 2.0)
        self.g.reinforce("tool:saw", "goes_with", "material:oak", -1.8)
        self.assertAlmostEqual(self.w(), 0.2, places=6)  # feedback is free to go below the floor ...
        self.clock.now += 365 * DAY
        self.assertAlmostEqual(self.w(), 0.2, places=6)  # ... but decay never takes away what it left

    def test_feedback_that_flips_the_sign_fades_as_before(self):
        self.g.reinforce("tool:saw", "goes_with", "material:oak", 2.0)
        self.g.reinforce("tool:saw", "goes_with", "material:oak", -2.5)
        self.assertAlmostEqual(self.w(), -0.5, places=6)
        self.clock.now += 300 * DAY
        self.assertAlmostEqual(self.w(), -0.5 * 0.5 ** 10, places=9)

    def test_the_floor_survives_restart_and_compaction(self):
        brain = BrainDir()
        try:
            g = seed(brain.wake())
            g.reinforce("tool:saw", "goes_with", "material:oak", 2.0)
            brain.clock.now += 365 * DAY
            self.assertAlmostEqual(self.w(g), 0.5, places=6)
            self.assertAlmostEqual(self.w(brain.wake()), 0.5, places=6)  # replayed from the log
            compact(brain.g, brain.dir)
            self.assertAlmostEqual(self.w(brain.wake()), 0.5, places=6)  # loaded from the snapshot
        finally:
            brain.close()

    def test_an_old_log_without_a_peak_replays_as_before(self):
        g = memory_graph(self.clock)
        g._apply({"op": "weight", "src": "tool:saw", "rel": "goes_with", "dst": "material:oak", "layer": LEARNED,
                  "weight": 2.0, "ts": self.clock(), "seq": g.seq + 1})
        self.clock.now += 300 * DAY
        self.assertAlmostEqual(self.w(g), 2.0 * 0.5 ** 10, places=9)


class EvidenceTest(unittest.TestCase):
    """Long-term memory needs LONG_TERM_EPISODES distinct episodes in the peak's direction, when episodes are known."""

    def setUp(self):
        from neurons import graph
        self.episodes = getattr(graph, "LONG_TERM_EPISODES", None)
        self.clock = Clock()
        self.g = memory_graph(self.clock)

    def teach(self, delta, *episodes, g=None):
        for ep in episodes:
            (g or self.g).reinforce("tool:saw", "goes_with", "material:oak", delta, episode=ep)

    def w(self, g=None):
        return (g or self.g).effective_weight("tool:saw", "goes_with", "material:oak")

    def evidence(self, g=None):
        return (g or self.g).evidence("tool:saw", "goes_with", "material:oak")

    def test_five_episodes_are_needed(self):
        self.assertEqual(self.episodes, 5)

    def test_the_same_episode_counts_once(self):
        self.teach(0.5, "job:1", "job:1", "job:2")
        self.assertEqual(self.evidence(), {"+": 2, "-": 0})

    def test_four_episodes_leave_no_floor(self):
        self.teach(0.5, "job:1", "job:2", "job:3", "job:4")  # peak 2.0, past LONG_TERM_AT
        self.clock.now += 365 * DAY
        self.assertLess(self.w(), 0.01)

    def test_five_episodes_keep_the_floor(self):
        self.teach(0.5, "job:1", "job:2", "job:3", "job:4", "job:5")
        self.clock.now += 365 * DAY
        self.assertAlmostEqual(self.w(), 0.25 * 2.5, places=6)

    def test_directions_are_counted_apart_and_the_floor_reads_the_peaks(self):
        self.teach(-0.4, "job:1", "job:2", "job:3", "job:4", "job:5")  # peak -2.0, five negative episodes
        self.teach(0.1, "job:6")
        self.assertEqual(self.evidence(), {"+": 1, "-": 5})
        self.clock.now += 365 * DAY
        self.assertAlmostEqual(self.w(), -0.25 * 2.0, places=6)

    def test_a_negative_peak_needs_negative_episodes(self):
        self.teach(0.1, "job:1", "job:2", "job:3", "job:4", "job:5")
        self.teach(-1.5, "job:6")  # peak -1.0 from one negative episode
        self.clock.now += 365 * DAY
        self.assertLess(abs(self.w()), 0.01)

    def test_without_episodes_the_old_rule_holds(self):
        self.g.reinforce("tool:saw", "goes_with", "material:oak", 2.0)
        self.assertIsNone(self.evidence())
        self.clock.now += 365 * DAY
        self.assertAlmostEqual(self.w(), 0.5, places=6)

    def test_a_long_term_synapse_from_an_old_log_stays_long_term_once_counting_starts(self):
        self.g._apply({"op": "weight", "src": "tool:saw", "rel": "goes_with", "dst": "material:oak", "layer": LEARNED,
                       "weight": 2.0, "peak": 2.0, "ts": self.clock(), "seq": self.g.seq + 1})  # no counts
        self.teach(0.1, "job:1")
        self.assertEqual(self.evidence(), {"+": 1, "-": 0})  # only what was seen is counted ...
        self.clock.now += 365 * DAY
        self.assertAlmostEqual(self.w(), 0.25 * 2.1, places=6)  # ... and it stays long-term: it was already

    def test_interleaved_episodes_count_once_each(self):
        self.teach(0.5, "job:1", "job:2", "job:1", "job:2", "job:1")
        self.assertEqual(self.evidence(), {"+": 2, "-": 0})
        self.clock.now += 365 * DAY
        self.assertLess(self.w(), 0.01)

    def test_counts_survive_cold_storage_on_disk_and_a_restart(self):
        brain = BrainDir()
        try:
            g = seed(brain.wake())
            self.teach(0.5, "job:1", "job:2", "job:3", "job:4", "job:5", g=g)
            cold = ColdStorage(brain.dir)
            cold.put("oak", g.subgraph(["material:oak"]))
            g.archive(["material:oak"])
            back = cold.get("oak")
            g.restore(back["nodes"], back["edges"])
            g = brain.wake()
            self.assertEqual(self.evidence(g), {"+": 5, "-": 0})
            self.teach(0.5, "job:5", g=g)  # still remembered: not counted again (the weight still grows, to 3.0)
            self.assertEqual(self.evidence(g), {"+": 5, "-": 0})
            brain.clock.now += 365 * DAY
            self.assertAlmostEqual(self.w(g), 0.25 * 3.0, places=4)
        finally:
            brain.close()

    def test_counts_survive_restart_compaction_and_cold_storage(self):
        brain = BrainDir()
        try:
            g = seed(brain.wake())
            self.teach(0.5, "job:1", "job:2", "job:3", g=g)
            self.assertEqual(self.evidence(brain.wake()), {"+": 3, "-": 0})  # replayed from the log
            compact(brain.g, brain.dir)
            g = brain.wake()
            self.assertEqual(self.evidence(g), {"+": 3, "-": 0})  # loaded from the snapshot
            snap = g.subgraph(["material:oak"])
            g.archive(["material:oak"])
            g.restore(snap["nodes"], snap["edges"])
            self.assertEqual(self.evidence(g), {"+": 3, "-": 0})  # back from cold storage
            self.teach(0.5, "job:3", "job:4", g=g)  # the last episode is remembered too: job:3 isn't counted again
            self.assertEqual(self.evidence(g), {"+": 4, "-": 0})
        finally:
            brain.close()


class CrudTest(unittest.TestCase):
    def test_set_and_unset_props(self):
        g = memory_graph()
        g.set_props("tool:saw", name="Table saw", blade="10in")
        self.assertEqual(g.node("tool:saw").props, {"name": "Table saw", "blade": "10in"})
        g.unset_props("tool:saw", "blade", "never-there")
        self.assertEqual(g.node("tool:saw").props, {"name": "Table saw"})
        with self.assertRaises(KeyError):
            g.set_props("tool:ghost", name="x")

    def test_add_edge_upserts_and_update_edge_keeps_weight_unless_given(self):
        g = memory_graph()
        g.add_edge("tool:saw", "works_on", "material:oak", FACT, weight=0.8, note="fine")
        e = g.edge("tool:saw", "works_on", "material:oak", FACT)
        self.assertEqual((e.weight, e.props["note"], e.count), (0.8, "fine", 2))  # seeded once, upserted once
        g.update_edge("tool:saw", "works_on", "material:oak", FACT, note="coarse")
        self.assertEqual((e.weight, e.props["note"]), (0.8, "coarse"))
        g.update_edge("tool:saw", "works_on", "material:oak", FACT, weight=0.3)
        self.assertEqual(e.weight, 0.3)
        with self.assertRaises(KeyError):
            g.update_edge("tool:saw", "works_on", "material:resin", FACT, weight=1.0)

    def test_delete_edge(self):
        g = memory_graph()
        g.delete_edge("tool:saw", "works_on", "material:oak", FACT)
        self.assertIsNone(g.edge("tool:saw", "works_on", "material:oak", FACT))
        self.assertEqual(g.out("tool:saw", "works_on"), [])
        self.assertEqual(g.inn("material:oak", "works_on"), [])
        with self.assertRaises(KeyError):
            g.delete_edge("tool:saw", "works_on", "material:oak", FACT)

    def test_delete_node_refuses_while_referenced_unless_cascade(self):
        g = memory_graph()
        with self.assertRaises(ReferencedError):
            g.delete_node("tool:drill")
        g.delete_node("tool:drill", cascade=True)
        self.assertIsNone(g.node("tool:drill"))
        self.assertEqual([e.dst for e in g.out("shop:main", "offers")], ["tool:saw"])
        with self.assertRaises(KeyError):
            g.delete_node("tool:drill")

    def test_delete_unreferenced_node(self):
        g = memory_graph()
        g.add_node("tool:lathe", "tool", FACT)
        g.delete_node("tool:lathe")
        self.assertIsNone(g.node("tool:lathe"))

    def test_a_fact_referenced_by_an_episode_can_only_be_retired(self):
        g = memory_graph()
        open_episode(g)
        with self.assertRaises(ProtectedError):
            g.delete_node("tool:saw", cascade=True)
        g.delete_edge("shop:main", "offers", "tool:saw", FACT)  # retire: no longer offered
        self.assertIsNotNone(g.node("tool:saw"))  # history intact
        self.assertEqual([e.dst for e in g.out("job:0001:u001", "of")], ["tool:saw"])


class ReadsTest(unittest.TestCase):
    def test_find_by_type_layer_and_props(self):
        g = memory_graph()
        open_episode(g)
        self.assertEqual(sorted(n.id for n in g.find(type="tool")), ["tool:drill", "tool:saw"])
        self.assertEqual([n.id for n in g.find(layer=EPISODIC, type="job")], ["job:0001"])
        self.assertEqual([n.id for n in g.find(type="task", order=2)], ["task:finish"])
        self.assertEqual(g.find(type="job", status="closed"), [])

    def test_out_and_inn_are_sorted_and_filtered(self):
        g = memory_graph()
        self.assertEqual([e.dst for e in g.out("shop:main")], ["tool:drill", "tool:saw"])
        self.assertEqual([e.src for e in g.inn("material:oak", "works_on")], ["tool:saw"])
        g.reinforce("tool:saw", "works_on", "material:oak", 0.1)
        # Ties on (rel, dst) have no defined order between layers, so compare as a set.
        self.assertEqual({e.layer for e in g.out("tool:saw", "works_on")}, {FACT, LEARNED})
        self.assertEqual([e.layer for e in g.out("tool:saw", "works_on", layer=LEARNED)], [LEARNED])

    def test_paths_follow_relation_sequence(self):
        g = memory_graph()
        g.add_edge("tool:saw", "works_on", "material:resin", FACT)
        self.assertEqual(g.paths("tool:saw", ["works_on", "carries"]), [["tool:saw", "material:resin", "hazard:fumes"]])
        self.assertEqual(g.paths("tool:drill", ["works_on", "carries"]), [])

    def test_subgraph_is_plain_data_with_every_touching_edge(self):
        g = memory_graph()
        sub = g.subgraph(["material:resin"])
        self.assertEqual([n["id"] for n in sub["nodes"]], ["material:resin"])
        self.assertEqual([(e["src"], e["rel"], e["dst"]) for e in sub["edges"]],
                         [("material:resin", "carries", "hazard:fumes")])
        sub["nodes"][0]["props"]["name"] = "changed"
        self.assertEqual(g.node("material:resin").props["name"], "Resin")  # a copy, not the live node

    def test_stats_count_nodes_and_edges_per_layer(self):
        g = memory_graph()
        open_episode(g)
        g.reinforce("tool:saw", "goes_with", "tool:drill", 0.3)
        self.assertEqual(g.stats(), {FACT: {"nodes": 8, "edges": 5}, EPISODIC: {"nodes": 2, "edges": 2},
                                     LEARNED: {"nodes": 0, "edges": 1}})


class ProtectedTypesTest(unittest.TestCase):
    def _graph_with_allergen(self, **graph_kwargs):
        g = Graph(**graph_kwargs)
        g.add_node("allergen:peanut", "allergen", FACT)
        g.add_node("dish:cake", "dish", FACT)
        g.add_edge("dish:cake", "has_allergen", "allergen:peanut", FACT)
        return g

    def test_constructor_protection_blocks_delete(self):
        g = self._graph_with_allergen(
            protected_types=frozenset({"allergen"}),
            protected_relations=frozenset({"has_allergen"}),
        )
        with self.assertRaises(ProtectedError) as ctx:
            g.delete_node("allergen:peanut", cascade=True)
        self.assertIn("allergen", str(ctx.exception))

    def test_no_protection_by_default_raises_referenced_not_protected(self):
        g = self._graph_with_allergen()
        with self.assertRaises(ReferencedError):
            g.delete_node("allergen:peanut", cascade=False)
        # With cascade, no ProtectedError — the node is deleted
        g.delete_node("allergen:peanut", cascade=True)
        self.assertIsNone(g.node("allergen:peanut"))

    def test_protection_requires_both_type_and_relation(self):
        g = Graph(protected_types=frozenset({"allergen"}), protected_relations=frozenset({"has_allergen"}))
        g.add_node("allergen:peanut", "allergen", FACT)
        g.add_node("dish:cake", "dish", FACT)
        # Edge uses a different relation — not in protected_relations
        g.add_edge("dish:cake", "ingredient_of", "allergen:peanut", FACT)
        with self.assertRaises(ReferencedError):
            g.delete_node("allergen:peanut", cascade=False)
        # cascade=True should succeed since no ProtectedError applies
        g.delete_node("allergen:peanut", cascade=True)
        self.assertIsNone(g.node("allergen:peanut"))

    def test_empty_protected_sets_do_nothing(self):
        g = self._graph_with_allergen(protected_types=frozenset(), protected_relations=frozenset())
        with self.assertRaises(ReferencedError):
            g.delete_node("allergen:peanut", cascade=False)
        g.delete_node("allergen:peanut", cascade=True)
        self.assertIsNone(g.node("allergen:peanut"))


class ActivityTest(unittest.TestCase):
    def test_activate_counts_uses_and_remembers_the_last_time(self):
        clock = Clock()
        g = memory_graph(clock)
        g.activate("tool:saw", None, "tool:saw")
        clock.now += DAY
        g.activate("tool:saw")
        self.assertEqual(g.activity["tool:saw"], [clock.now, 3])
        self.assertEqual(g.last_used("tool:saw"), clock.now)
        self.assertIsNone(g.last_used("tool:drill"))

    def test_activity_goes_with_a_deleted_node(self):
        g = memory_graph()
        g.add_node("tool:lathe", "tool", FACT)
        g.activate("tool:lathe")
        g.delete_node("tool:lathe")
        self.assertNotIn("tool:lathe", g.activity)

    def test_every_change_bumps_the_sequence_number(self):
        g = Graph()
        self.assertEqual(g.seq, 0)
        g.add_node("a", "thing", FACT)
        g.add_node("b", "thing", FACT)
        g.add_edge("a", "near", "b", FACT)
        self.assertEqual(g.seq, 3)


if __name__ == "__main__":
    unittest.main()
