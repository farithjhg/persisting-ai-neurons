"""The event log after a failed append, owner-only brain files, a synced snapshot rename, and compaction as the way a
deleted value leaves the disk (library, and ``python -m neurons.maintain compact``)."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from neurons import compact, open_brain, store
from neurons.graph import FACT

ROOT = Path(__file__).resolve().parents[2]


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class BrainDirTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="store-hardening-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.dir = os.path.join(self.root, "brain")

    def open(self, **kw):
        g = open_brain(self.dir, **kw)
        self.addCleanup(g.log.close)
        return g

    def log_text(self):
        return Path(self.dir, store.EVENTS).read_bytes().decode()


class FailedAppendTest(BrainDirTest):
    """Disk full mid-line used to leave half a line that the next append continued: the brain then refused to open."""

    def half_write(self, g):
        real = g.log._file.write

        def write(text):
            real(text[: len(text) // 2])
            g.log._file.flush()
            raise OSError(28, "No space left on device")
        return mock.patch.object(g.log._file, "write", side_effect=write)

    def test_a_half_written_line_is_cut_back_and_the_brain_reopens(self):
        g = self.open()
        g.add_node("a", "thing", FACT)
        with self.half_write(g), self.assertRaises(OSError):
            g.add_node("b", "thing", FACT)
        self.assertIsNone(g.node("b"), "a write that failed is not applied")
        self.assertTrue(self.log_text().endswith("\n"), "no partial line is left behind")
        g.add_node("c", "thing", FACT)
        g.log.close()
        again = self.open()
        self.assertEqual((again.node("a") is not None, again.node("b"), again.node("c") is not None), (True, None, True))
        self.assertEqual([n for n in os.listdir(self.dir) if n.startswith(store.TORN)], [], "nothing was torn")

    def test_a_failed_sync_is_cut_back_too(self):
        g = self.open(durable=True)
        g.add_node("a", "thing", FACT)
        real_fsync, failures = store._fsync, [OSError(5, "I/O error")]  # the line's sync fails once; the cut's succeeds

        def fsync(fd):
            if failures:
                raise failures.pop()
            return real_fsync(fd)
        with mock.patch.object(store, "_fsync", side_effect=fsync), self.assertRaises(OSError):
            g.add_node("b", "thing", FACT)
        self.assertNotIn('"b"', self.log_text())
        g.add_node("c", "thing", FACT)
        g.log.close()
        self.assertIsNotNone(self.open().node("c"))

    def test_when_the_cut_fails_too_the_log_refuses_writes_until_reopened(self):
        g = self.open()
        g.add_node("a", "thing", FACT)
        with self.half_write(g), mock.patch.object(store, "open", side_effect=OSError(5, "I/O error"), create=True), \
                self.assertRaises(OSError):
            g.add_node("b", "thing", FACT)
        with self.assertRaises(store.LogBrokenError):
            g.add_node("c", "thing", FACT)
        self.assertIsNone(g.node("c"))
        g.log.close()
        again = self.open()  # the half line is a torn tail now: kept aside and cut, as after a crash
        self.assertIsNotNone(again.node("a"))
        self.assertIsNone(again.node("b"))
        again.add_node("d", "thing", FACT)
        self.assertTrue(self.log_text().endswith("\n"))


@unittest.skipIf(os.name == "nt", "POSIX file modes")
class OwnerOnlyTest(BrainDirTest):
    def test_a_new_brain_is_owner_only(self):
        g = self.open()
        g.add_node("guest:1", "guest", FACT, name="Ana")
        compact(g)
        self.assertEqual(mode(self.dir) & 0o077, 0)
        for name in (store.EVENTS, store.SNAPSHOT, store.LOCK):
            self.assertEqual(mode(os.path.join(self.dir, name)), 0o600, name)

    def test_opening_takes_group_and_other_access_off_existing_files(self):
        os.makedirs(self.dir)
        for name in (store.EVENTS, store.SNAPSHOT, store.LOCK, store.TORN + "1"):
            path = os.path.join(self.dir, name)
            Path(path).write_text('{"seq": 0, "nodes": [], "edges": []}' if name == store.SNAPSHOT else "")
            os.chmod(path, 0o644)
        self.open()
        for name in (store.EVENTS, store.SNAPSHOT, store.LOCK, store.TORN + "1"):
            self.assertEqual(mode(os.path.join(self.dir, name)), 0o600, name)

    def test_archived_groups_are_owner_only(self):
        cold = store.ColdStorage(self.dir)
        cold.put("guest:1", {"nodes": [], "edges": []})
        self.assertEqual(mode(cold._path("guest:1")), 0o600)


class CompactTest(BrainDirTest):
    def test_the_snapshot_rename_is_synced_before_the_log_is_emptied(self):
        g = self.open()
        g.add_node("a", "thing", FACT)
        calls = []
        real_replace, real_sync, real_truncate = os.replace, store._fsync_directory, g.log.truncate
        with mock.patch.object(store.os, "replace", side_effect=lambda *a: (calls.append("replace"), real_replace(*a))), \
                mock.patch.object(store, "_fsync_directory", side_effect=lambda d: (calls.append("sync dir"), real_sync(d))), \
                mock.patch.object(g.log, "truncate", side_effect=lambda: (calls.append("truncate"), real_truncate())):
            compact(g)
        self.assertEqual(calls, ["replace", "sync dir", "truncate"])

    def test_compaction_removes_a_deleted_value_from_disk_and_keeps_the_rest(self):
        g = self.open()
        g.add_node("guest:1", "guest", FACT, name="Ana Secret")
        g.add_node("dish:1", "dish", FACT, name="Soup")
        g.delete_node("guest:1")
        self.assertIn("Ana Secret", self.log_text(), "before compaction the log still has it")
        done = compact(g)
        self.assertEqual(done["events_removed"], 3)
        self.assertEqual(done["seq"], g.seq)
        self.assertGreater(done["snapshot_bytes"], 0)
        on_disk = self.log_text() + Path(self.dir, store.SNAPSHOT).read_text()
        self.assertNotIn("Ana Secret", on_disk)
        g.add_node("dish:2", "dish", FACT)  # the log keeps working after it is emptied
        g.log.close()
        again = self.open()
        self.assertEqual((again.node("guest:1"), again.node("dish:1").props["name"], again.node("dish:2") is not None),
                         (None, "Soup", True))

    def test_a_brain_without_a_directory_cannot_be_compacted(self):
        from neurons.graph import Graph
        with self.assertRaises(ValueError):
            compact(Graph())


class CompactCliTest(BrainDirTest):
    def run_cli(self, *args):
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))
        return subprocess.run([sys.executable, "-m", "neurons.maintain", *args], capture_output=True, text=True,
                              timeout=60, cwd=ROOT, env=env)

    def test_compacts_a_stopped_brain(self):
        g = open_brain(self.dir)
        g.add_node("guest:1", "guest", FACT, name="Ana Secret")
        g.delete_node("guest:1")
        g.log.close()
        proc = self.run_cli("compact", "--brain", self.dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["events_removed"], 2)
        self.assertNotIn("Ana Secret", self.log_text())

    def test_refuses_a_brain_that_is_held_and_a_missing_directory(self):
        self.open()
        held = self.run_cli("compact", "--brain", self.dir)
        self.assertEqual(held.returncode, 2)
        self.assertIn("brain_compact", held.stderr)
        missing = self.run_cli("compact", "--brain", os.path.join(self.root, "nope"))
        self.assertNotEqual(missing.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.root, "nope")), "a typo does not create a brain")


class ReadOnlyTest(BrainDirTest):
    """Reading a brain another process holds: no lock, no file changed, every write refused."""

    def held(self):
        g = self.open()
        g.add_node("area:a", "area", FACT)
        g.add_node("check:x", "check", FACT)
        g.reinforce("area:a", "verified_by", "check:x", 0.5, episode="ep:1")
        return g

    def files(self):
        return {name: Path(self.dir, name).read_bytes() for name in sorted(os.listdir(self.dir))}

    def test_reads_a_held_brain_without_changing_a_file(self):
        writer = self.held()
        with Path(self.dir, store.EVENTS).open("ab") as f:
            f.write(b'{"half": ')  # a line being written
        before = self.files()
        reader = open_brain(self.dir, read_only=True)
        self.assertTrue(reader.read_only)
        self.assertEqual(reader.seq, writer.seq)
        self.assertEqual(reader.evidence("area:a", "verified_by", "check:x"), {"+": 1, "-": 0})
        self.assertEqual(self.files(), before, "no lock taken, no tail repaired, nothing written")
        writer.add_node("area:b", "area", FACT)  # the writer is not blocked by the reader
        with self.assertRaises(store.ReadOnlyError):
            reader.add_node("area:c", "area", FACT)
        self.assertIsNone(reader.node("area:c"), "a refused write is not applied")
        with self.assertRaises(store.ReadOnlyError):
            compact(reader)
        reader.log.close()

    def test_sees_a_compaction_and_a_missing_directory(self):
        writer = self.held()
        compact(writer)
        writer.add_node("area:b", "area", FACT)
        reader = open_brain(self.dir, read_only=True)
        self.assertIsNotNone(reader.node("area:b"))
        self.assertEqual(reader.seq, writer.seq)
        with self.assertRaises(FileNotFoundError):
            open_brain(os.path.join(self.root, "nope"), read_only=True)
        self.assertFalse(os.path.exists(os.path.join(self.root, "nope")))

    def test_a_compaction_between_the_two_reads_is_read_again(self):
        writer = self.held()
        real_scan, calls = store._scan, []

        def scan(path):  # the first time, a compaction lands after the snapshot was read and before the log is
            if not calls:
                compact(writer)
                writer.add_node("area:b", "area", FACT)
            calls.append(path)
            return real_scan(path)
        with mock.patch.object(store, "_scan", side_effect=scan):
            reader = open_brain(self.dir, read_only=True)
        self.assertGreaterEqual(len(calls), 2)
        self.assertIsNotNone(reader.node("check:x"), "nothing from before the compaction is lost")
        self.assertIsNotNone(reader.node("area:b"))

    def test_inspect_reports_learned_weights_with_their_decay(self):
        clock = [1000.0]
        g = open_brain(self.dir, clock=lambda: clock[0], half_life_days=1)
        g.add_node("area:a", "area", FACT)
        g.add_node("check:x", "check", FACT)
        g.reinforce("area:a", "verified_by", "check:x", 0.5, episode="ep:1")
        g.log.close()
        clock[0] += 86400  # one half-life later
        report = store.inspect(open_brain(self.dir, read_only=True, clock=lambda: clock[0], half_life_days=1))
        [edge] = report["learned"]
        self.assertEqual((edge["src"], edge["dst"], edge["weight"], edge["evidence"]),
                         ("area:a", "check:x", 0.5, {"+": 1, "-": 0}))
        self.assertAlmostEqual(edge["effective"], 0.25)
        self.assertEqual(report["events_in_log"], 3)


class RepairTest(BrainDirTest):
    def damaged(self, bad=b'{"op": "node", "id": "x", "ty\n'):
        g = open_brain(self.dir)
        g.add_node("a", "thing", FACT)
        g.add_node("b", "thing", FACT)
        g.log.close()
        with open(os.path.join(self.dir, store.EVENTS), "ab") as f:
            f.write(bad)
            f.write(b'{"op": "node", "id": "after", "type": "thing", "layer": "fact", "props": {}, "seq": 9, "ts": 1}\n')
        return Path(self.dir, store.EVENTS).read_bytes()

    def test_a_dry_run_reports_and_changes_nothing(self):
        before = self.damaged()
        with self.assertRaises(store.CorruptLogError) as refused:
            open_brain(self.dir)
        self.assertIn("neurons.maintain repair", str(refused.exception))
        report = store.repair(self.dir)
        self.assertEqual((report["damaged"], report["first_bad"]["line"], report["lines_kept"], report["applied"]),
                         (True, 3, 2, False))
        self.assertEqual(Path(self.dir, store.EVENTS).read_bytes(), before)

    def test_apply_moves_the_damage_aside_and_the_brain_opens(self):
        before = self.damaged()
        report = store.repair(self.dir, apply=True)
        self.assertEqual(report["moved_to"], store.CORRUPT + "1")
        kept = Path(self.dir, store.EVENTS).read_bytes()
        self.assertEqual(kept + Path(self.dir, report["moved_to"]).read_bytes(), before, "every byte is kept somewhere")
        g = open_brain(self.dir)
        self.assertEqual((g.node("a") is not None, g.node("b") is not None, g.node("after")), (True, True, None))
        g.log.close()
        self.assertFalse(store.repair(self.dir)["damaged"])

    def test_a_line_that_parses_but_cannot_be_applied_is_damage_too(self):
        self.damaged(bad=b'{"op": "edge", "src": "a", "rel": "r", "dst": "missing", "layer": "fact", "weight": 1, '
                         b'"seq": 3, "ts": 1}\n')
        report = store.repair(self.dir, apply=True)
        self.assertEqual(report["first_bad"]["line"], 3)
        self.assertIn("missing", report["first_bad"]["reason"])
        self.assertIsNotNone(self.open().node("b"))

    def test_a_held_brain_is_refused(self):
        self.damaged()
        Path(self.dir, store.EVENTS).write_bytes(b"")
        self.open()
        with self.assertRaises(store.BrainLockedError):
            store.repair(self.dir, apply=True)

    def test_the_cli(self):
        self.damaged()
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))
        run = lambda *a: subprocess.run([sys.executable, "-m", "neurons.maintain", *a, "--brain", self.dir],
                                        capture_output=True, text=True, timeout=60, cwd=ROOT, env=env)
        dry = run("repair")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertFalse(json.loads(dry.stdout)["applied"])
        self.assertTrue(json.loads(run("repair", "--apply").stdout)["applied"])
        inspected = run("inspect")
        self.assertEqual(inspected.returncode, 0, inspected.stderr)
        self.assertEqual(json.loads(inspected.stdout)["stats"]["fact"]["nodes"], 2)


class FullSyncTest(unittest.TestCase):
    def test_macos_syncs_to_the_disk_and_falls_back_where_it_cannot(self):
        calls = []
        with mock.patch.object(store, "_FULLFSYNC", 51), \
                mock.patch.object(store, "fcntl", create=True) as fcntl, \
                mock.patch.object(store.os, "fsync", side_effect=lambda fd: calls.append(("fsync", fd))):
            fcntl.fcntl.side_effect = lambda fd, op: calls.append(("fcntl", fd, op))
            store._fsync(7)
            fcntl.fcntl.side_effect = OSError(45, "Operation not supported")
            store._fsync(8)
        self.assertEqual(calls, [("fcntl", 7, 51), ("fsync", 8)])
        with mock.patch.object(store, "_FULLFSYNC", None), \
                mock.patch.object(store.os, "fsync", side_effect=lambda fd: calls.append(("plain", fd))):
            store._fsync(9)
        self.assertEqual(calls[-1], ("plain", 9))

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_macos_has_full_fsync(self):
        self.assertIsNotNone(store._FULLFSYNC)


if __name__ == "__main__":
    unittest.main()
