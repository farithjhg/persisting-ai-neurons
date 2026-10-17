import unittest

from neurons.graph import EPISODIC, FACT, LEARNED, LEARNED_MAX, Graph, ProtectedError, ReferencedError

from .helpers import DAY, Clock, memory_brain, open_episode


class LayersTest(unittest.TestCase):
    def test_layers_keep_fact_and_learned_synapses_apart(self):
        g = memory_brain()
        g.add_edge("thing:kite", "goes_with", "thing:rope", FACT, weight=1.0)
        g.reinforce("thing:kite", "goes_with", "thing:rope", -0.5)
        self.assertEqual(g.effective_weight("thing:kite", "goes_with", "thing:rope", FACT), 1.0)
        self.assertEqual(g.effective_weight("thing:kite", "goes_with", "thing:rope", LEARNED), -0.5)

    def test_reinforce_only_ever_writes_the_learned_layer(self):
        g = memory_brain()
        g.add_edge("thing:kite", "goes_with", "thing:rope", FACT, weight=1.0)
        for _ in range(5):
            g.reinforce("thing:kite", "goes_with", "thing:rope", 1.0)
        self.assertEqual(g.edge("thing:kite", "goes_with", "thing:rope", FACT).weight, 1.0)
        self.assertEqual({e.layer for e in g.out("thing:kite", "goes_with")}, {FACT, LEARNED})

    def test_edge_to_missing_node_is_rejected(self):
        g = memory_brain()
        with self.assertRaises(KeyError):
            g.add_edge("thing:kite", "goes_with", "thing:ghost", FACT)

    def test_unknown_layer_is_rejected(self):
        with self.assertRaises(ValueError):
            Graph().add_node("a", "thing", "dreams")

    def test_learned_weight_halves_every_half_life(self):
        clock = Clock()
        g = Graph(clock=clock, half_life_days=30)
        g.add_node("a", "thing", FACT)
        g.add_node("b", "thing", FACT)
        g.reinforce("a", "goes_with", "b", 1.0)
        clock.now += 30 * DAY
        self.assertAlmostEqual(g.effective_weight("a", "goes_with", "b"), 0.5, places=6)
        g.reinforce("a", "goes_with", "b", 0.5)  # decays to now first, then adds
        self.assertAlmostEqual(g.effective_weight("a", "goes_with", "b"), 1.0, places=6)

    def test_reinforce_is_clamped(self):
        g = memory_brain()
        for _ in range(50):
            g.reinforce("thing:kite", "goes_with", "thing:rope", 1.0)
        self.assertEqual(g.effective_weight("thing:kite", "goes_with", "thing:rope"), LEARNED_MAX)

    def test_paths_follow_relation_sequence(self):
        g = memory_brain()
        self.assertEqual(g.paths("thing:lamp", ["made_of"]),
                         [["thing:lamp", "material:glass"], ["thing:lamp", "material:iron"]])
        self.assertEqual(g.paths("root:shop", ["offers", "tagged"]),
                         [["root:shop", "thing:anvil", "tag:heavy"], ["root:shop", "thing:lamp", "tag:fragile"]])

    def test_find_by_type_layer_and_props(self):
        g = memory_brain()
        self.assertEqual(sorted(n.id for n in g.find(type="thing", size=3)), ["thing:lamp"])
        self.assertEqual(g.find(layer=EPISODIC), [])
        self.assertEqual(len(g.find(type="material", layer=FACT)), 5)


class CrudTest(unittest.TestCase):
    def setUp(self):
        self.g = memory_brain()

    def test_update_and_unset_props(self):
        self.g.set_props("thing:kite", colour="red", size=9)
        self.g.unset_props("thing:kite", "size")
        self.assertEqual(self.g.node("thing:kite").props, {"name": "kite", "colour": "red"})

    def test_update_edge_keeps_weight_unless_given(self):
        self.g.add_edge("thing:kite", "goes_with", "thing:rope", FACT, weight=0.5)
        self.g.update_edge("thing:kite", "goes_with", "thing:rope", FACT, note="x")
        self.assertEqual(self.g.edge("thing:kite", "goes_with", "thing:rope", FACT).weight, 0.5)
        self.g.update_edge("thing:kite", "goes_with", "thing:rope", FACT, weight=0.9)
        self.assertEqual(self.g.edge("thing:kite", "goes_with", "thing:rope", FACT).weight, 0.9)

    def test_delete_edge(self):
        self.g.delete_edge("thing:rope", "made_of", "material:hemp", FACT)
        self.assertIsNone(self.g.edge("thing:rope", "made_of", "material:hemp", FACT))
        self.assertEqual(self.g.inn("material:hemp"), [])
        with self.assertRaises(KeyError):
            self.g.delete_edge("thing:rope", "made_of", "material:hemp", FACT)

    def test_delete_node_refuses_while_referenced(self):
        with self.assertRaises(ReferencedError):
            self.g.delete_node("thing:rope")
        self.g.delete_node("thing:rope", cascade=True)
        self.assertIsNone(self.g.node("thing:rope"))
        self.assertEqual(self.g.inn("material:hemp"), [])  # the edge went with it

    def test_delete_unreferenced_node(self):
        self.g.add_node("thing:spare", "thing", FACT)
        self.g.delete_node("thing:spare")
        self.assertIsNone(self.g.node("thing:spare"))
        with self.assertRaises(KeyError):
            self.g.delete_node("thing:spare")

    def test_fact_referenced_by_an_episode_can_only_be_retired(self):
        open_episode(self.g)
        with self.assertRaises(ProtectedError):
            self.g.delete_node("thing:kite", cascade=True)
        self.g.delete_edge("root:shop", "offers", "thing:kite", FACT)  # retire it instead
        self.assertIsNotNone(self.g.node("thing:kite"))
        self.assertEqual([e.dst for e in self.g.out("episode:0001:s001", "mentions")], ["thing:kite"])

    def test_protection_is_read_from_the_graph(self):
        """A use case declares what the graph must protect, as a FACT neuron: here, a tag can't be deleted
        while things still carry it. The graph knows nothing about tags; it reads the protection."""
        self.g.add_node("protection:tag", "protection", FACT, node_type="tag", relation="tagged",
                        message="still carried by things; remove those tagged links first")
        with self.assertRaises(ProtectedError) as caught:
            self.g.delete_node("tag:heavy", cascade=True)
        self.assertIn("tagged", str(caught.exception))
        self.g.delete_edge("thing:anvil", "tagged", "tag:heavy", FACT)
        self.g.delete_node("tag:heavy", cascade=True)  # no longer carried: allowed
        self.assertIsNone(self.g.node("tag:heavy"))
        # Without a protection, a tag goes like any other unreferenced-by-episode fact.
        self.g.delete_node("protection:tag")
        self.g.delete_node("tag:fragile", cascade=True)
        self.assertIsNone(self.g.node("tag:fragile"))


class ActivityTest(unittest.TestCase):
    def test_activity_counts_uses_and_remembers_the_last_one(self):
        clock = Clock()
        g = memory_brain(clock)
        g.activate("thing:kite", None, "thing:kite")
        clock.now += 10
        g.activate("thing:rope")
        self.assertEqual(g.activity["thing:kite"][1], 2)
        self.assertEqual(g.last_used("thing:rope"), clock.now)
        self.assertIsNone(g.last_used("thing:anvil"))

    def test_subgraph_copies_nodes_and_every_touching_edge(self):
        g = memory_brain()
        sub = g.subgraph(["thing:lamp"])
        self.assertEqual([n["id"] for n in sub["nodes"]], ["thing:lamp"])
        self.assertEqual(sorted((e["src"], e["rel"], e["dst"]) for e in sub["edges"]),
                         [("root:shop", "offers", "thing:lamp"), ("thing:lamp", "made_of", "material:glass"),
                          ("thing:lamp", "made_of", "material:iron"), ("thing:lamp", "tagged", "tag:fragile")])
        sub["nodes"][0]["props"]["size"] = 99  # a copy, not the live node
        self.assertEqual(g.node("thing:lamp").props["size"], 3)


if __name__ == "__main__":
    unittest.main()
