import unittest

from neurons.graph import (EPISODIC, FACT, LEARNED, LEARNED_MAX, LEARNED_MIN, Graph, ProtectedError, ReferencedError,
                           edge_key)

from brain.fakes import DAY, Clock, memory_graph, open_episode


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
