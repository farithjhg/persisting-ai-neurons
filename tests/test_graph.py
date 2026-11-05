import json
import unittest

from examples.waiter_brain.graph import EPISODIC, FACT, LEARNED, LEARNED_MAX, Graph
from examples.waiter_brain.store import open_brain

from helpers import DAY, BrainTestCase, Clock


def snapshot(g):
    nodes = {k: (n.type, n.layer, n.props) for k, n in g.nodes.items()}
    edges = {k: (e.weight, e.props, e.count) for k, e in g.edges.items()}
    return nodes, edges


class GraphTest(unittest.TestCase):
    def test_layers_keep_fact_and_learned_synapses_apart(self):
        g = Graph(clock=Clock())
        g.add_node("a", "item", FACT)
        g.add_node("b", "item", FACT)
        g.add_edge("a", "pairs_with", "b", FACT, weight=1.0)
        g.reinforce("a", "pairs_with", "b", -0.5)
        self.assertEqual(g.effective_weight("a", "pairs_with", "b", FACT), 1.0)
        self.assertEqual(g.effective_weight("a", "pairs_with", "b", LEARNED), -0.5)

    def test_edge_to_missing_node_is_rejected(self):
        g = Graph()
        g.add_node("a", "item", FACT)
        with self.assertRaises(KeyError):
            g.add_edge("a", "pairs_with", "ghost", FACT)

    def test_unknown_layer_is_rejected(self):
        with self.assertRaises(ValueError):
            Graph().add_node("a", "item", "dreams")

    def test_learned_weight_halves_every_half_life(self):
        clock = Clock()
        g = Graph(clock=clock, half_life_days=30)
        g.add_node("a", "item", FACT)
        g.add_node("b", "item", FACT)
        g.reinforce("a", "pairs_with", "b", 1.0)
        clock.now += 30 * DAY
        self.assertAlmostEqual(g.effective_weight("a", "pairs_with", "b"), 0.5, places=6)
        g.reinforce("a", "pairs_with", "b", 0.5)  # decays to now first, then adds
        self.assertAlmostEqual(g.effective_weight("a", "pairs_with", "b"), 1.0, places=6)

    def test_reinforce_is_clamped(self):
        g = Graph(clock=Clock())
        g.add_node("a", "item", FACT)
        g.add_node("b", "item", FACT)
        for _ in range(50):
            g.reinforce("a", "pairs_with", "b", 1.0)
        self.assertEqual(g.effective_weight("a", "pairs_with", "b"), LEARNED_MAX)

    def test_paths_follow_relation_sequence(self):
        g = Graph()
        for n in ("dish", "ing", "allergen", "other"):
            g.add_node(n, "x", FACT)
        g.add_edge("dish", "contains", "ing", FACT)
        g.add_edge("ing", "has_allergen", "allergen", FACT)
        g.add_edge("dish", "pairs_with", "other", FACT)
        self.assertEqual(g.paths("dish", ["contains", "has_allergen"]), [["dish", "ing", "allergen"]])


class PersistenceTest(BrainTestCase):
    def test_replay_rebuilds_identical_brain(self):
        self.run_visit(["Two Estrellas please", "The ribeye please", "Yes please", "Bill please", "Card"])
        before = snapshot(self.waiter.g)
        self.restart()
        self.assertEqual(snapshot(self.waiter.g), before)

    def test_restart_does_not_reseed_or_duplicate(self):
        with open(self.events_path()) as f:
            seeded = sum(1 for _ in f)
        self.restart()
        self.restart()
        with open(self.events_path()) as f:
            self.assertEqual(sum(1 for _ in f), seeded)

    def test_torn_final_line_is_ignored(self):
        self.waiter.open_visit(3)
        before = snapshot(self.waiter.g)
        self.waiter.g.log.close()
        with open(self.events_path(), "a") as f:
            f.write('{"op": "node", "id": "half-writ')
        self.waiter = self.wake()
        self.assertEqual(snapshot(self.waiter.g), before)

    def test_corruption_in_the_middle_is_an_error(self):
        self.waiter.g.log.close()
        with open(self.events_path()) as f:
            lines = f.readlines()
        lines.insert(3, "not json\n")
        with open(self.events_path(), "w") as f:
            f.writelines(lines)
        with self.assertRaises(json.JSONDecodeError):
            open_brain(self.dir, clock=self.clock, durable=False)

    def test_every_event_is_persisted_before_being_applied(self):
        g = self.waiter.g
        vid = self.waiter.open_visit(5).visit_id
        with open(self.events_path()) as f:
            ids = {json.loads(l).get("id") for l in f}
        self.assertIn(vid, ids)
        self.assertEqual(g.node(vid).layer, EPISODIC)


if __name__ == "__main__":
    unittest.main()
