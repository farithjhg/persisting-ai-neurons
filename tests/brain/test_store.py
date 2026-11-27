import json
import os
import unittest
from unittest import mock

from neurons.graph import EPISODIC, FACT, Graph
from neurons.store import SNAPSHOT, ColdStorage, EventLog, compact, open_brain

from brain.fakes import BrainDir, open_episode, seed, state


class PersistenceTest(unittest.TestCase):
    def setUp(self):
        self.brain = BrainDir()
        self.g = seed(self.brain.wake())

    def tearDown(self):
        self.brain.close()

    def restart(self):
        self.g = self.brain.wake()
        return self.g

    def test_a_new_directory_wakes_up_empty(self):
        other = BrainDir()
        try:
            g = other.wake()
            self.assertEqual((g.nodes, g.edges, g.seq, g.directory), ({}, {}, 0, other.dir))
            self.assertTrue(os.path.exists(other.events_path()))
        finally:
            other.close()

    def test_every_event_is_written_before_it_is_applied(self):
        log = self.g.log

        class Boom(Exception):
            pass

        original = log.append

        def failing_append(event):
            original(event)
            raise Boom()

        log.append = failing_append
        with self.assertRaises(Boom):
            self.g.add_node("tool:lathe", "tool", FACT)
        log.append = original
        self.assertIsNone(self.g.node("tool:lathe"))  # not applied: the write came first and failed afterwards
        with open(self.brain.events_path(), encoding="utf-8") as f:
            self.assertIn("tool:lathe", f.read())  # but the event is on disk

    def test_replay_rebuilds_identical_brain(self):
        open_episode(self.g)
        self.g.reinforce("tool:saw", "goes_with", "material:oak", 0.4)
        self.g.set_props("job:0001", status="closed")
        self.g.activate("tool:saw")
        self.g.flush_activity()
        before = state(self.g)
        self.restart()
        self.assertEqual(state(self.g), before)

    def test_restart_does_not_duplicate_events(self):
        with open(self.brain.events_path(), encoding="utf-8") as f:
            seeded = sum(1 for _ in f)
        self.restart()
        self.restart()
        with open(self.brain.events_path(), encoding="utf-8") as f:
            self.assertEqual(sum(1 for _ in f), seeded)

    def test_torn_final_line_is_ignored(self):
        open_episode(self.g)
        before = state(self.g)
        self.g.log.close()
        with open(self.brain.events_path(), "a", encoding="utf-8") as f:
            f.write('{"op": "node", "id": "half-writ')
        self.restart()
        self.assertEqual(state(self.g), before)

    def test_corruption_in_the_middle_is_an_error(self):
        self.g.log.close()
        with open(self.brain.events_path(), encoding="utf-8") as f:
            lines = f.readlines()
        lines.insert(3, "not json\n")
        with open(self.brain.events_path(), "w", encoding="utf-8") as f:
            f.writelines(lines)
        with self.assertRaises(json.JSONDecodeError):
            open_brain(self.brain.dir, clock=self.brain.clock, durable=False)

    def test_deletes_survive_restart(self):
        self.g.add_node("tmp", "note", EPISODIC, text="hello")
        self.g.add_edge("tmp", "about", "tool:saw", EPISODIC)
        self.g.delete_node("tmp", cascade=True)
        self.g.unset_props("tool:saw", "name")
        before = state(self.g)
        self.restart()
        self.assertEqual(state(self.g), before)
        self.assertIsNone(self.g.node("tmp"))

    def test_compaction_removes_deleted_data_from_disk(self):
        self.g.add_node("secret", "note", EPISODIC, text="the code is 4421")
        self.g.delete_node("secret")
        with open(self.brain.events_path(), encoding="utf-8") as f:
            self.assertIn("4421", f.read())  # still in the append-only log...
        compact(self.g, self.brain.dir)
        with open(self.brain.events_path(), encoding="utf-8") as f, \
                open(os.path.join(self.brain.dir, SNAPSHOT), encoding="utf-8") as s:
            self.assertNotIn("4421", f.read() + s.read())  # ...gone after compaction
        before = state(self.g)
        self.restart()
        self.assertEqual(state(self.g), before)

    def test_events_after_a_snapshot_are_replayed(self):
        compact(self.g, self.brain.dir)
        self.g.add_node("later", "note", EPISODIC)
        self.restart()
        self.assertIsNotNone(self.g.node("later"))
        self.assertEqual(self.g.node("later").layer, EPISODIC)

    def test_crash_between_snapshot_and_truncate_does_not_double_apply(self):
        self.g.reinforce("tool:saw", "goes_with", "material:oak", 0.5)
        with open(self.brain.events_path(), encoding="utf-8") as f:
            log_before = f.read()
        compact(self.g, self.brain.dir)
        with open(self.brain.events_path(), "w", encoding="utf-8") as f:  # snapshot written, truncate never happened
            f.write(log_before)
        before = state(self.g)
        counts = {k: e.count for k, e in self.g.edges.items()}  # applying an event twice bumps its count
        self.restart()
        self.assertEqual(state(self.g), before)
        self.assertEqual({k: e.count for k, e in self.g.edges.items()}, counts)
        self.assertEqual(self.g.effective_weight("tool:saw", "goes_with", "material:oak"), 0.5)

    def test_activity_is_persisted_in_batches(self):
        self.g.activate("tool:saw", "tool:saw")
        self.assertEqual(self.g.flush_activity(), 1)
        self.assertEqual(self.g.flush_activity(), 0)  # nothing new
        self.restart()
        self.assertEqual(self.g.activity["tool:saw"][1], 2)

    def test_snapshot_round_trips_through_plain_data(self):
        open_episode(self.g)
        self.g.activate("tool:saw")
        snap = json.loads(json.dumps(self.g.to_snapshot()))
        other = Graph(clock=self.brain.clock)
        other.load_snapshot(snap)
        self.assertEqual(state(other), state(self.g))


class SnapshotFormatTest(unittest.TestCase):
    def setUp(self):
        self.brain = BrainDir()
        self.g = seed(self.brain.wake())
        self.path = os.path.join(self.brain.dir, SNAPSHOT)

    def tearDown(self):
        self.brain.close()

    def rewrite(self, **change):
        """Edit the snapshot by hand as a snapshot from before checksums (an edited sealed one is refused)."""
        with open(self.path, encoding="utf-8") as f:
            snap = json.load(f)
        snap.pop("checksum", None)
        snap.update(change)
        for k, v in change.items():
            if v is None:
                del snap[k]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(snap, f)

    def test_the_snapshot_says_format_1(self):
        compact(self.g, self.brain.dir)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["format"], 1)

    def test_a_snapshot_without_a_format_is_format_1(self):
        compact(self.g, self.brain.dir)
        before = state(self.g)
        self.rewrite(format=None)
        self.assertEqual(state(self.brain.wake()), before)

    def test_an_unknown_format_is_refused(self):
        compact(self.g, self.brain.dir)
        self.brain.g.log.close()
        self.brain.g = None
        for bad in (2, 0, "1", 1.5, True):
            with self.subTest(format=bad):
                self.rewrite(format=bad)
                with mock.patch.object(EventLog, "close", autospec=True, side_effect=EventLog.close) as close:
                    with self.assertRaises(ValueError):
                        open_brain(self.brain.dir, clock=self.brain.clock, durable=False)
                self.assertEqual(close.call_count, 1)  # the refused brain's log is not left open


class ColdStorageTest(unittest.TestCase):
    def setUp(self):
        self.brain = BrainDir()
        self.g = seed(self.brain.wake())
        self.cold = ColdStorage(self.brain.dir)

    def tearDown(self):
        self.brain.close()

    def test_put_get_delete_and_keys(self):
        self.assertEqual(self.cold.keys(), [])
        self.cold.put("job:0001", {"nodes": [], "edges": []})
        self.assertEqual(self.cold.get("job:0001"), {"nodes": [], "edges": [], "key": "job:0001"})
        self.assertEqual(self.cold.keys(), ["job:0001"])
        self.assertTrue(self.cold.delete("job:0001"))
        self.assertFalse(self.cold.delete("job:0001"))
        self.assertIsNone(self.cold.get("job:0001"))

    def test_find_locates_a_node_by_its_group_prefix(self):
        self.cold.put("job:0001", {"nodes": [], "edges": []})
        self.assertEqual(self.cold.find("job:0001"), "job:0001")
        self.assertEqual(self.cold.find("job:0001:u001"), "job:0001")
        self.assertIsNone(self.cold.find("job:0002"))
        self.assertIsNone(self.cold.find("job:00010"))  # a prefix, not a group

    def test_archive_and_restore_round_trip(self):
        eid = open_episode(self.g)
        ids = [eid, f"{eid}:u001"]
        payload = self.g.subgraph(ids)
        self.cold.put(eid, payload)
        self.g.archive(ids)
        self.assertIsNone(self.g.node(eid))
        self.assertEqual(self.g.inn("tool:saw", "of"), [])  # the episode's edges went with it
        self.assertIsNotNone(self.g.node("tool:saw"))      # the fact stayed
        before = state(self.g)
        self.g = self.brain.wake()
        self.assertEqual(state(self.g), before)            # the archive survives a restart
        stored = self.cold.get(eid)
        self.g.restore(stored["nodes"], stored["edges"])
        self.assertEqual(self.g.node(eid).props["status"], "open")
        self.assertEqual([e.src for e in self.g.inn("tool:saw", "of")], [f"{eid}:u001"])

    def test_restore_skips_an_edge_whose_endpoint_is_gone(self):
        eid = open_episode(self.g)
        payload = self.g.subgraph([eid, f"{eid}:u001"])
        self.g.archive([eid, f"{eid}:u001"])
        self.g.delete_edge("shop:main", "offers", "tool:saw", FACT)
        self.g.delete_node("tool:saw", cascade=True)
        self.g.restore(payload["nodes"], payload["edges"])
        self.assertIsNotNone(self.g.node(eid))
        self.assertEqual(self.g.out(f"{eid}:u001", "of"), [])


if __name__ == "__main__":
    unittest.main()
