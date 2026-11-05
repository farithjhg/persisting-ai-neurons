import os
import unittest

from examples.waiter_brain import Waiter
from examples.waiter_brain.graph import EPISODIC, FACT, Graph, ProtectedError, ReferencedError
from examples.waiter_brain.safety import allergens_of
from examples.waiter_brain.store import SNAPSHOT, compact

from helpers import BrainTestCase, Clock


def state(g):
    return ({k: (n.type, n.layer, n.props) for k, n in g.nodes.items()},
            {k: (e.weight, e.props) for k, e in g.edges.items()})


class CrudTest(unittest.TestCase):
    def setUp(self):
        self.g = Graph(clock=Clock())
        for n in ("a", "b", "c"):
            self.g.add_node(n, "thing", FACT, name=n)
        self.g.add_edge("a", "likes", "b", FACT, weight=0.5)

    def test_update_and_unset_props(self):
        self.g.set_props("a", colour="red", size=3)
        self.g.unset_props("a", "size")
        self.assertEqual(self.g.node("a").props, {"name": "a", "colour": "red"})

    def test_update_edge_keeps_weight_unless_given(self):
        self.g.update_edge("a", "likes", "b", FACT, note="x")
        self.assertEqual(self.g.edge("a", "likes", "b", FACT).weight, 0.5)
        self.g.update_edge("a", "likes", "b", FACT, weight=0.9)
        self.assertEqual(self.g.edge("a", "likes", "b", FACT).weight, 0.9)

    def test_delete_edge(self):
        self.g.delete_edge("a", "likes", "b", FACT)
        self.assertIsNone(self.g.edge("a", "likes", "b", FACT))
        self.assertEqual(self.g.out("a"), [])
        self.assertEqual(self.g.inn("b"), [])
        with self.assertRaises(KeyError):
            self.g.delete_edge("a", "likes", "b", FACT)

    def test_delete_node_refuses_while_referenced(self):
        with self.assertRaises(ReferencedError):
            self.g.delete_node("a")
        self.g.delete_node("a", cascade=True)
        self.assertIsNone(self.g.node("a"))
        self.assertEqual(self.g.inn("b"), [])  # the edge went with it

    def test_delete_unreferenced_node(self):
        self.g.delete_node("c")
        self.assertIsNone(self.g.node("c"))
        with self.assertRaises(KeyError):
            self.g.delete_node("c")

    def test_menu_item_with_history_can_only_be_retired(self):
        w = Waiter(Graph(clock=Clock()))
        vid = w.open_visit(1).visit_id
        w.handle(vid, "A cola please")
        with self.assertRaises(ProtectedError):
            w.g.delete_node("item:cola", cascade=True)
        w.g.delete_edge("restaurant:main", "serves", "item:cola", FACT)  # retire: off the menu
        self.assertNotIn("item:cola", [i for i, _ in w.nlu.understand("A cola please").items])
        self.assertEqual(w.bill(vid)["lines"][0]["name"], "Cola")  # history intact

    def test_allergen_linked_to_food_cannot_be_deleted(self):
        w = Waiter(Graph(clock=Clock()))
        with self.assertRaises(ProtectedError):
            w.g.delete_node("allergen:nuts", cascade=True)
        self.assertIn("allergen:nuts", allergens_of(w.g, "item:chocolate-brownie"))  # still known


class PersistedCrudTest(BrainTestCase):
    def test_deletes_survive_restart(self):
        g = self.waiter.g
        g.add_node("tmp", "note", EPISODIC, text="hello")
        g.add_edge("tmp", "about", "item:cola", EPISODIC)
        g.delete_node("tmp", cascade=True)
        g.unset_props("item:cola", "description")
        before = state(g)
        self.restart()
        self.assertEqual(state(self.waiter.g), before)
        self.assertIsNone(self.waiter.g.node("tmp"))

    def test_compaction_removes_deleted_data_from_disk(self):
        g = self.waiter.g
        g.add_node("secret", "note", EPISODIC, text="my phone is 555-0100")
        g.delete_node("secret")
        with open(self.events_path()) as f:
            self.assertIn("555-0100", f.read())  # still in the append-only log...
        compact(g, self.dir)
        with open(self.events_path()) as f, open(os.path.join(self.dir, SNAPSHOT)) as s:
            self.assertNotIn("555-0100", f.read() + s.read())  # ...gone after compaction
        before = state(g)
        self.restart()
        self.assertEqual(state(self.waiter.g), before)

    def test_events_after_a_snapshot_are_replayed(self):
        compact(self.waiter.g, self.dir)
        self.waiter.g.add_node("later", "note", EPISODIC)
        self.restart()
        self.assertIsNotNone(self.waiter.g.node("later"))

    def test_crash_between_snapshot_and_truncate_does_not_double_apply(self):
        g = self.waiter.g
        g.reinforce("item:ribeye-steak", "pairs_with", "item:rioja", 0.5)
        with open(self.events_path()) as f:
            log_before = f.read()
        compact(g, self.dir)
        with open(self.events_path(), "w") as f:  # simulate: snapshot written, truncate never happened
            f.write(log_before)
        before = state(g)
        counts = {k: e.count for k, e in g.edges.items()}  # applying an event twice bumps its count
        self.restart()
        self.assertEqual(state(self.waiter.g), before)
        self.assertEqual({k: e.count for k, e in self.waiter.g.edges.items()}, counts)
        self.assertEqual(self.waiter.g.effective_weight("item:ribeye-steak", "pairs_with", "item:rioja"), 0.5)

    def test_activity_is_persisted_in_batches(self):
        g = self.waiter.g
        g.activate("item:cola", "item:cola")
        self.assertEqual(g.flush_activity(), 1)
        self.assertEqual(g.flush_activity(), 0)  # nothing new
        self.restart()
        self.assertEqual(self.waiter.g.activity["item:cola"][1], 2)

    def test_visit_numbers_stay_unique_after_deletions(self):
        w = self.waiter
        first = w.open_visit(1).visit_id
        w.handle(first, "No allergies")
        w.handle(first, "Bill please")
        w.handle(first, "Card")
        for nid in sorted((n for n in w.g.nodes if n.startswith(first)), reverse=True):
            w.g.delete_node(nid, cascade=True)
        self.assertNotEqual(w.open_visit(2).visit_id, first)


if __name__ == "__main__":
    unittest.main()
