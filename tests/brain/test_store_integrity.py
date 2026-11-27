"""Storage integrity: a torn final log line is repaired, never applied and kept for forensics; a corrupt committed line
is refused with a named error; old format-1 directories open unchanged.

The errors are looked up on ``neurons.store`` inside each test, so a missing name fails that test's assertion instead of
breaking the whole module at import time.
"""

import json
import os
import shutil
import tempfile
import unittest

import neurons
from neurons import store
from neurons.graph import FACT

TORN = '{"seq":'
NODE_KEYS = {"id", "layer", "op", "props", "seq", "ts", "type"}  # what Base's store writes for a node event


def _close(g):
    if g is not None and g.log is not None:
        g.log.close()


def _files(directory):
    out = {}
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                out[name] = f.read()
    return out


class _Dir(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-integrity-")
        self.g = None

    def tearDown(self):
        _close(self.g)
        shutil.rmtree(self.dir, ignore_errors=True)

    @property
    def log(self):
        return os.path.join(self.dir, store.EVENTS)

    def open(self):
        _close(self.g)
        self.g = None
        self.g = store.open_brain(self.dir, durable=False)
        return self.g

    def close(self):
        _close(self.g)
        self.g = None

    def append_raw(self, data):
        with open(self.log, "ab") as f:
            f.write(data)

    def torn_files(self):
        return sorted(name for name in os.listdir(self.dir) if name.startswith(store.EVENTS + ".torn."))

    def assert_log_committed(self):
        with open(self.log, "rb") as f:
            raw = f.read()
        self.assertTrue(not raw or raw.endswith(b"\n"), "events.jsonl must end with a committed line after repair")
        for number, line in enumerate(raw.splitlines(), 1):
            try:
                json.loads(line)
            except ValueError:
                self.fail(f"events.jsonl line {number} does not parse after repair: {line[:80]!r}")


class TornTailTest(_Dir):
    def test_defect_1_reproduction_no_acknowledged_write_is_lost(self):
        """GOAL defect 1: on Base n:2 is lost, then the brain stops opening after two more writes."""
        self.open().add_node("n:1", "note", FACT)
        self.close()
        self.append_raw(TORN.encode())
        self.open().add_node("n:2", "note", FACT)  # returns: acknowledged
        self.close()
        self.assertIn("n:2", self.open().nodes, "the acknowledged write n:2 was lost on reopen")
        self.g.add_node("n:3", "note", FACT)
        self.g.add_node("n:4", "note", FACT)
        self.close()
        try:
            g = self.open()
        except ValueError as error:
            self.fail(f"the brain no longer opens: {type(error).__name__}: {error}")
        self.assertLessEqual({"n:1", "n:2", "n:3", "n:4"}, set(g.nodes))
        self.close()
        self.assert_log_committed()
        kept = self.torn_files()
        self.assertTrue(kept, "the torn bytes were not kept in an events.jsonl.torn.<n> file")
        with open(os.path.join(self.dir, kept[0]), "rb") as f:
            self.assertEqual(f.read(), TORN.encode(), "the forensic copy must hold the torn bytes exactly")

    def test_every_acknowledged_write_survives_repeated_torn_cycles(self):
        acknowledged = []
        for cycle in range(5):
            g = self.open()
            g.add_node(f"c:{cycle}", "note", FACT, cycle=cycle)
            acknowledged.append(f"c:{cycle}")
            self.close()
            self.append_raw(('{"op": "node", "id": "half-' + "x" * cycle).encode())
        g = self.open()
        self.assertLessEqual(set(acknowledged), set(g.nodes))
        self.assertFalse(any(node.startswith("half") for node in g.nodes))
        self.close()
        self.assert_log_committed()
        self.assertEqual(len(self.torn_files()), 5, "each torn tail gets its own forensic file, none overwritten")

    def test_a_tail_without_a_newline_is_never_applied_even_if_it_parses(self):
        g = self.open()
        g.add_node("real", "note", FACT)
        seq = g.seq
        self.close()
        ghost = {"id": "ghost", "layer": "fact", "op": "node", "props": {}, "seq": seq + 1, "ts": 1.0, "type": "note"}
        self.append_raw(json.dumps(ghost, sort_keys=True).encode())  # a whole event, but no newline: not committed
        g = self.open()
        self.assertNotIn("ghost", g.nodes)
        g.add_node("after", "note", FACT)
        self.close()
        g = self.open()
        self.assertEqual({"real", "after"} & set(g.nodes), {"real", "after"})
        self.assertNotIn("ghost", g.nodes)

    def test_a_crlf_line_torn_between_cr_and_lf_is_torn(self):
        g = self.open()
        g.add_node("real", "note", FACT)
        seq = g.seq
        self.close()
        ghost = {"id": "ghost", "layer": "fact", "op": "node", "props": {}, "seq": seq + 1, "ts": 1.0, "type": "note"}
        self.append_raw(json.dumps(ghost, sort_keys=True).encode() + b"\r")  # Windows line cut before its "\n"
        g = self.open()
        self.assertNotIn("ghost", g.nodes)
        self.close()
        self.assert_log_committed()
        kept = self.torn_files()
        self.assertTrue(kept)
        with open(os.path.join(self.dir, kept[-1]), "rb") as f:
            self.assertEqual(f.read(), json.dumps(ghost, sort_keys=True).encode() + b"\r")


class CorruptionTest(_Dir):
    def test_a_corrupt_committed_line_raises_corrupt_log_error_and_rewrites_nothing(self):
        g = self.open()
        for i in range(6):
            g.add_node(f"m:{i}", "note", FACT)
        self.close()
        with open(self.log, "rb") as f:
            lines = f.read().splitlines(keepends=True)
        lines.insert(3, b"not json\n")
        with open(self.log, "wb") as f:
            f.writelines(lines)
        before = {k: v for k, v in _files(self.dir).items() if k.startswith((store.EVENTS, store.SNAPSHOT))}
        corrupt = getattr(store, "CorruptLogError", None)
        with self.assertRaises(json.JSONDecodeError) as caught:
            self.open()
        self.assertIsNotNone(corrupt, "neurons.store.CorruptLogError is missing")
        self.assertIsInstance(caught.exception, corrupt)
        self.assertIn(store.EVENTS, str(caught.exception))
        self.assertIn(os.path.basename(self.dir), str(caught.exception), "the message must name the log's path")
        self.assertIn("line 4", str(caught.exception))
        after = {k: v for k, v in _files(self.dir).items() if k.startswith((store.EVENTS, store.SNAPSHOT))}
        self.assertEqual(after, before, "a refused log must not be rewritten, and no forensic file is created")

    def test_corruption_with_a_torn_tail_still_rewrites_nothing(self):
        """The whole log is checked before a torn tail is repaired, so a refused log is left exactly as it was."""
        g = self.open()
        for i in range(4):
            g.add_node(f"m:{i}", "note", FACT)
        self.close()
        with open(self.log, "rb") as f:
            lines = f.read().splitlines(keepends=True)
        lines.insert(2, b"not json\n")
        with open(self.log, "wb") as f:
            f.writelines(lines + [TORN.encode()])
        before = _files(self.dir)
        with self.assertRaises(json.JSONDecodeError) as caught:
            self.open()
        self.assertIn("line 3", str(caught.exception))
        self.assertEqual(getattr(caught.exception, "lineno", None), 3, "lineno is the line of the log")
        self.assertEqual(_files(self.dir), before, "nothing may be repaired or created when the log is refused")
        self.assertEqual(self.torn_files(), [])

    def test_errors_are_public(self):
        for name, base in (("CorruptLogError", json.JSONDecodeError), ("BrainLockedError", RuntimeError)):
            with self.subTest(name=name):
                cls = getattr(store, name, None)
                self.assertIsNotNone(cls, f"neurons.store.{name} is missing")
                self.assertTrue(issubclass(cls, base))
                self.assertIs(getattr(neurons, name, None), cls)
                self.assertIn(name, neurons.__all__)


# Format-1 files exactly as Base's store wrote them (captured with the Base store): a snapshot without a "format" key,
# and event lines with CRLF endings (Windows text mode) or LF endings (POSIX).
SNAPSHOT = (b'{"activity": {}, "edges": [{"count": 1, "dst": "material:oak", "evidence": null, "grandfathered": null, '
            b'"layer": "fact", "peak": 0.0, "props": {}, "recent": null, "rel": "works_on", "src": "tool:saw", '
            b'"updated_at": 1760000000.0, "weight": 1.0}], "nodes": [{"created_at": 1760000000.0, "id": "material:oak", '
            b'"layer": "fact", "props": {}, "type": "material"}, {"created_at": 1760000000.0, "id": "tool:saw", '
            b'"layer": "fact", "props": {"name": "Saw"}, "type": "tool"}], "seq": 3}')
EVENTS = [b'{"id": "job:1", "layer": "episodic", "op": "node", "props": {"status": "open"}, "seq": 4, '
          b'"ts": 1760000000.0, "type": "job"}',
          b'{"id": "tool:saw", "op": "props", "props": {"name": "Big saw"}, "seq": 5, "ts": 1760000000.0}']


class FormatCompatibilityTest(_Dir):
    def test_base_format_1_directories_open_unchanged(self):
        for ending in (b"\r\n", b"\n"):
            with self.subTest(ending=ending):
                shutil.rmtree(self.dir, ignore_errors=True)
                os.makedirs(self.dir)
                with open(os.path.join(self.dir, store.SNAPSHOT), "wb") as f:
                    f.write(SNAPSHOT)
                with open(self.log, "wb") as f:
                    f.write(b"".join(line + ending for line in EVENTS))
                before = _files(self.dir)
                g = self.open()
                self.assertEqual((sorted(g.nodes), g.seq, g.node("tool:saw").props),
                                 (["job:1", "material:oak", "tool:saw"], 5, {"name": "Big saw"}))
                self.close()
                after = {k: v for k, v in _files(self.dir).items() if k in before}
                self.assertEqual(after, before, "opening and closing must not rewrite snapshot.json or events.jsonl")
                self.assertEqual(self.torn_files(), [])
                self.open().add_node("new:1", "note", FACT)
                self.close()
                with open(self.log, "rb") as f:
                    self.assertEqual(set(json.loads(f.read().splitlines()[-1])), NODE_KEYS | {"crc"},
                                     "a new line adds only its checksum")

    def test_the_snapshot_format_is_still_1(self):
        self.assertEqual(store.SNAPSHOT_FORMAT, 1)


if __name__ == "__main__":
    unittest.main()
