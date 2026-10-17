import json
import os
import unittest

from neurons.graph import EPISODIC, FACT, Graph
from neurons.store import SNAPSHOT, ColdStorage, compact, open_brain

from .helpers import Clock, DiskBrainTest, open_episode, seed, state


class PersistenceTest(DiskBrainTest):
    def test_replay_rebuilds_identical_brain(self):
        eid = open_episode(self.g)
        self.g.reinforce("thing:kite", "goes_with", "thing:rope", 0.5)
        self.g.set_props(eid, status="closed")
        before = state(self.g)
        self.restart()
        self.assertEqual(state(self.g), before)

    def test_restart_does_not_reseed_or_duplicate(self):
        with open(self.events_path()) as f:
            seeded = sum(1 for _ in f)
        self.restart()
        self.restart()
        with open(self.events_path()) as f:
            self.assertEqual(sum(1 for _ in f), seeded)
        self.assertEqual(len(self.g.find(type="thing")), 4)

    def test_torn_final_line_is_ignored(self):
        open_episode(self.g)
        before = state(self.g)
        self.g.log.close()
        with open(self.events_path(), "a") as f:
            f.write('{"op": "node", "id": "half-writ')
        self.g = self.wake()
        self.assertEqual(state(self.g), before)

    def test_corruption_in_the_middle_is_an_error(self):
        self.g.log.close()
        with open(self.events_path()) as f:
            lines = f.readlines()
        lines.insert(3, "not json\n")
        with open(self.events_path(), "w") as f:
            f.writelines(lines)
        with self.assertRaises(json.JSONDecodeError):
            open_brain(self.dir, clock=self.clock, durable=False)

    def test_every_event_is_persisted_before_being_applied(self):
        eid = open_episode(self.g)
        with open(self.events_path()) as f:
            ids = {json.loads(l).get("id") for l in f}
        self.assertIn(eid, ids)
        self.assertEqual(self.g.node(eid).layer, EPISODIC)

    def test_deletes_survive_restart(self):
        g = self.g
        g.add_node("tmp", "note", EPISODIC, text="hello")
        g.add_edge("tmp", "about", "thing:kite", EPISODIC)
        g.delete_node("tmp", cascade=True)
        g.unset_props("thing:kite", "size")
        before = state(g)
        self.restart()
        self.assertEqual(state(self.g), before)
        self.assertIsNone(self.g.node("tmp"))

    def test_brain_works_without_disk(self):
        g = Graph(clock=Clock())
        seed(g)
        open_episode(g)
        self.assertIsNone(g.log)
        self.assertEqual(g.node("episode:0001").props["status"], "open")


class SnapshotTest(DiskBrainTest):
    def test_events_after_a_snapshot_are_replayed(self):
        compact(self.g, self.dir)
        self.g.add_node("later", "note", EPISODIC)
        self.restart()
        self.assertIsNotNone(self.g.node("later"))

    def test_compaction_removes_deleted_data_from_disk(self):
        g = self.g
        g.add_node("secret", "note", EPISODIC, text="my code word is zebra-quartz")
        g.delete_node("secret")
        with open(self.events_path()) as f:
            self.assertIn("zebra-quartz", f.read())  # still in the append-only log...
        compact(g, self.dir)
        with open(self.events_path()) as f, open(os.path.join(self.dir, SNAPSHOT)) as s:
            self.assertNotIn("zebra-quartz", f.read() + s.read())  # ...gone after compaction
        before = state(g)
        self.restart()
        self.assertEqual(state(self.g), before)

    def test_crash_between_snapshot_and_truncate_does_not_double_apply(self):
        g = self.g
        g.reinforce("thing:kite", "goes_with", "thing:rope", 0.5)
        with open(self.events_path()) as f:
            log_before = f.read()
        compact(g, self.dir)
        with open(self.events_path(), "w") as f:  # simulate: snapshot written, truncate never happened
            f.write(log_before)
        before = state(g)
        counts = {k: e.count for k, e in g.edges.items()}  # applying an event twice bumps its count
        self.restart()
        self.assertEqual(state(self.g), before)
        self.assertEqual({k: e.count for k, e in self.g.edges.items()}, counts)
        self.assertEqual(self.g.effective_weight("thing:kite", "goes_with", "thing:rope"), 0.5)

    def test_activity_is_persisted_in_batches(self):
        g = self.g
        g.activate("thing:kite", "thing:kite")
        self.assertEqual(g.flush_activity(), 1)
        self.assertEqual(g.flush_activity(), 0)  # nothing new
        self.restart()
        self.assertEqual(self.g.activity["thing:kite"][1], 2)


class ColdStorageTest(DiskBrainTest):
    def test_archive_and_restore_an_episode_intact(self):
        eid = open_episode(self.g)
        self.g.set_props(eid, status="closed")
        ids = [eid] + sorted(n for n in self.g.nodes if n.startswith(eid + ":"))
        payload = self.g.subgraph(ids)
        cold = ColdStorage(self.dir)
        cold.put(eid, dict(payload, archived_at=self.clock()))
        self.g.archive(ids)
        self.assertIsNone(self.g.node(eid))
        self.assertIsNone(self.g.node(f"{eid}:s001"))
        self.assertEqual(self.g.inn("thing:kite", "mentions"), [])
        self.assertEqual(cold.keys(), [eid])
        self.assertEqual(cold.find(f"{eid}:s001"), eid)
        self.restart()  # the archive survives a restart...
        stored = cold.get(eid)
        self.g.restore(stored["nodes"], stored["edges"])  # ...and comes back whole
        self.assertEqual(self.g.node(eid).props["status"], "closed")
        self.assertEqual([e.dst for e in self.g.out(f"{eid}:s001", "mentions")], ["thing:kite"])

    def test_deleting_from_cold_storage_is_final(self):
        cold = ColdStorage(self.dir)
        cold.put("episode:0009", {"nodes": [], "edges": [], "archived_at": 0})
        self.assertTrue(cold.delete("episode:0009"))
        self.assertFalse(cold.delete("episode:0009"))
        self.assertIsNone(cold.get("episode:0009"))
        self.assertIsNone(cold.find("episode:0009"))


if __name__ == "__main__":
    unittest.main()
