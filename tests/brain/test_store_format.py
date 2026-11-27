"""Keeping the knowledge intact and small: ``patch`` events (a growing episode logs only what changed), checksums on
every log line and on the snapshot, ``verify``, and the compressed export that restores a brain exactly."""

import gzip
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from neurons import EpisodeBrain, compact, open_brain, store
from neurons.graph import FACT, LEARNED, _diff, _patched

ROOT = Path(__file__).resolve().parents[2]


def state(g):
    return ({k: (n.type, n.layer, n.props) for k, n in g.nodes.items()},
            {k: (e.weight, e.props, e.evidence) for k, e in g.edges.items()}, g.seq)


class Dir(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="store-format-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.dir = os.path.join(self.root, "brain")

    def open(self, directory=None, **kw):
        g = open_brain(directory or self.dir, durable=False, **kw)
        self.addCleanup(g.log.close)
        return g

    def lines(self):
        return Path(self.dir, store.EVENTS).read_bytes().splitlines()


class PatchTest(Dir):
    def test_diff_and_patch_agree_on_random_values(self):
        rng = random.Random(7)

        def value(depth=0):
            kind = rng.choice(["int", "str", "list", "dict"] if depth < 3 else ["int", "str"])
            if kind == "int":
                return rng.randint(0, 5)
            if kind == "str":
                return rng.choice("abc") * rng.randint(1, 40)
            if kind == "list":
                return [value(depth + 1) for _ in range(rng.randint(0, 6))]
            return {rng.choice("pqrstu"): value(depth + 1) for _ in range(rng.randint(0, 5))}

        def mutate(v):
            if isinstance(v, list):
                v = list(v)
                if v and rng.random() < 0.4:
                    v[rng.randrange(len(v))] = value(2)
                return v + [value(2) for _ in range(rng.randint(0, 2))]
            if isinstance(v, dict):
                v = dict(v)
                for k in rng.sample(sorted(v), min(len(v), rng.randint(0, 2))):
                    del v[k]
                v[rng.choice("pqrstuvw")] = value(2)
                return v
            return value()

        for _ in range(2000):
            old = value()
            new = mutate(old)
            change = _diff(old, new)
            if change is not None:
                self.assertEqual(_patched(old, change), new, (old, new, change))
                self.assertLess(len(json.dumps(change)), len(json.dumps(new)))

    def test_a_growing_episode_logs_what_changed_and_replays_exactly(self):
        g = self.open()
        for i in range(40):
            g.add_node(f"item:{i}", "item", FACT)
        brain = EpisodeBrain(g)
        ep = brain.open_episode("session")
        for i in range(40):
            brain.commit(ep, f"item:{i}")
        before = state(g)
        commits = [json.loads(line) for line in self.lines()[-40:]]
        self.assertTrue(all(e["op"] == "patch" for e in commits[1:]), "the episode is patched, not rewritten")
        self.assertLess(max(len(line) for line in self.lines()[-40:]), 1500,
                        "the 40th commitment costs about what the first did")
        g.log.close()
        self.assertEqual(state(self.open()), before)

    def test_an_episode_log_no_longer_grows_quadratically(self):
        def size(patched):
            directory = os.path.join(self.root, f"b{patched}")
            g = open_brain(directory, durable=False)
            for i in range(60):
                g.add_node(f"item:{i}", "item", FACT)
            if not patched:  # what the store wrote before patch events: every write repeats the whole value
                g.set_props = lambda id, **props: g._emit({"op": "props", "id": id, "props": props})
            brain = EpisodeBrain(g)
            ep = brain.open_episode("session")
            for i in range(60):
                brain.commit(ep, f"item:{i}")
            g.log.close()
            return os.path.getsize(os.path.join(directory, store.EVENTS))
        self.assertLess(size(True) * 4, size(False))


class ChecksumTest(Dir):
    def brain(self):
        g = self.open()
        g.add_node("dish:1", "dish", FACT, name="Tomato soup", allergens=["celery"])
        g.add_node("dish:2", "dish", FACT, name="Bread")
        g.log.close()

    def flip(self, path, old, new):
        data = Path(path).read_bytes()
        self.assertIn(old, data)
        Path(path).write_bytes(data.replace(old, new, 1))

    def test_a_changed_value_in_valid_json_is_caught(self):
        self.brain()
        self.flip(os.path.join(self.dir, store.EVENTS), b'"celery"', b'"celerx"')
        with self.assertRaises(store.CorruptLogError) as refused:
            open_brain(self.dir)
        self.assertIn("checksum", str(refused.exception))
        report = store.verify(self.dir)
        self.assertFalse(report["ok"])
        self.assertIn("checksum", report["problems"][0])
        self.assertEqual(store.repair(self.dir)["first_bad"]["line"], 1)

    def test_lines_written_before_checksums_still_load(self):
        self.brain()
        legacy = [json.dumps({k: v for k, v in json.loads(line).items() if k != "crc"}).encode()
                  for line in self.lines()]
        Path(self.dir, store.EVENTS).write_bytes(b"\n".join(legacy) + b"\n")
        self.assertEqual(self.open().node("dish:1").props["name"], "Tomato soup")
        report = store.verify(self.dir)
        self.assertEqual((report["ok"], report["checked_lines"], report["unchecked_lines"]), (True, 0, 2))

    def test_the_snapshot_is_sealed_and_checked(self):
        self.brain()
        g = self.open()
        compact(g)
        g.log.close()
        snap = json.loads(Path(self.dir, store.SNAPSHOT).read_text())
        self.assertEqual(len(snap["checksum"]), 64)
        self.flip(os.path.join(self.dir, store.SNAPSHOT), b"Tomato soup", b"Tomato soap")
        with self.assertRaises(store.CorruptSnapshotError):
            open_brain(self.dir)
        with self.assertRaises(store.CorruptSnapshotError):
            open_brain(self.dir, read_only=True)
        self.assertIn("snapshot", store.verify(self.dir)["problems"][0])

    def test_verify_a_sound_brain_without_its_lock(self):
        self.brain()
        g = self.open()  # held
        g.add_node("dish:3", "dish", FACT)
        report = store.verify(self.dir)
        self.assertEqual((report["ok"], report["events"], report["checked_lines"], report["snapshot"]),
                         (True, 3, 3, "absent"))


class ExportTest(Dir):
    def brain(self):
        g = self.open()
        g.add_node("area:a", "area", FACT, paths=["a/"])
        g.add_node("check:x", "check", FACT)
        brain = EpisodeBrain(g)
        ep = brain.open_episode("session")
        brain.commit(ep, "area:a")
        g.reinforce("area:a", "verified_by", "check:x", 0.5, episode=ep)
        return g, ep

    def test_an_export_restores_the_brain_exactly(self):
        g, ep = self.brain()
        out = os.path.join(self.root, "brain.neurons.gz")
        described = store.export_brain(g, out)
        self.assertEqual(described["format"], "neurons.export/1")
        self.assertEqual(os.stat(out).st_mode & 0o077, 0)
        restored = os.path.join(self.root, "restored")
        report = store.import_brain(out, restored)
        self.assertEqual(report["learned"][0]["dst"], "check:x")
        self.assertEqual(state(self.open(restored)), state(g))
        self.assertTrue(store.verify(restored)["ok"])

    def test_knowledge_only_keeps_facts_rules_and_learning_not_episodes(self):
        g, ep = self.brain()
        out = os.path.join(self.root, "knowledge.neurons.gz")
        store.export_brain(g, out, knowledge_only=True)
        archive = store.read_export(out)
        self.assertNotIn(ep, {n["id"] for n in archive["brain"]["nodes"]})
        store.import_brain(out, os.path.join(self.root, "k"))
        restored = self.open(os.path.join(self.root, "k"))
        self.assertIsNone(restored.node(ep))
        self.assertIsNotNone(restored.node("area:a"))
        self.assertAlmostEqual(restored.edge("area:a", "verified_by", "check:x", LEARNED).weight, 0.5)

    def test_a_damaged_export_and_a_used_directory_are_refused(self):
        g, _ = self.brain()
        out = os.path.join(self.root, "brain.neurons.gz")
        store.export_brain(g, out)
        with self.assertRaises(store.BrainLockedError):
            store.import_brain(out, self.dir)
        g.log.close()
        with self.assertRaises(FileExistsError):
            store.import_brain(out, self.dir)
        archive = json.loads(gzip.decompress(Path(out).read_bytes()))
        archive["brain"]["nodes"][0]["props"]["paths"] = ["b/"]
        Path(out).write_bytes(gzip.compress(json.dumps(archive).encode()))
        with self.assertRaises(store.CorruptSnapshotError):
            store.import_brain(out, os.path.join(self.root, "x"))
        self.assertFalse(os.path.exists(os.path.join(self.root, "x", store.SNAPSHOT)))

    def test_the_cli_round_trip_while_the_brain_is_held(self):
        self.brain()  # still held by this process: export reads without the lock
        out = os.path.join(self.root, "cli.neurons.gz")
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))

        def run(*args):
            return subprocess.run([sys.executable, "-m", "neurons.maintain", *args], capture_output=True, text=True,
                                  timeout=60, cwd=ROOT, env=env)
        exported = run("export", "--brain", self.dir, "--out", out)
        self.assertEqual(exported.returncode, 0, exported.stderr)
        self.assertEqual(run("verify", "--brain", self.dir).returncode, 0)
        restored = os.path.join(self.root, "cli-restored")
        imported = run("import", "--brain", restored, "--from", out)
        self.assertEqual(imported.returncode, 0, imported.stderr)
        self.assertEqual(run("import", "--brain", restored, "--from", out).returncode, 1, "not over a brain")


if __name__ == "__main__":
    unittest.main()
