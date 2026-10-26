"""Fault test: 50 writer processes are killed at random points on one brain directory, some with a torn write added
after the kill, and after every run the brain opens with every acknowledged write.

The kill plan (acknowledged writes before each kill, the delay, which runs get a torn write and its bytes) comes from a
fixed seed, printed at the start, so a failing plan can be replayed; where exactly a kill lands in the child's work
still depends on timing (set NEURONS_FAULT_SEED to try another plan). The child is tests/brain/fault_child.py.
"""

import json
import os
import queue
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from neurons import store
from neurons.graph import FACT

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fault_child.py")
SEED = int(os.environ.get("NEURONS_FAULT_SEED", "20261025"))
RUNS = 50
TORN_RUNS = 15  # runs that get a torn write appended after the kill (at least 10)
MAX_ACKS = 25  # a child is killed after 1..MAX_ACKS acknowledged writes, plus a random delay
BOUND = 120  # seconds, for the whole test
REPLY_TIMEOUT = 20


class Child:
    """One writer process; its output is read by a thread, so every wait is bounded."""

    def __init__(self, directory, run):
        self.proc = subprocess.Popen([sys.executable, CHILD, ROOT, directory, str(run)], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.lines = queue.Queue()
        self.acked = []
        self.finished = False
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            self.lines.put(line.strip())
        self.lines.put(None)  # end of output: the child exited

    def take(self, line):
        if line.startswith("ok "):
            self.acked.append(line[3:])
        elif line == "finished":
            self.finished = True

    def wait_for(self, acks):
        """Wait until the child has acknowledged ``acks`` writes. False if it exited first."""
        while len(self.acked) < acks:
            try:
                line = self.lines.get(timeout=REPLY_TIMEOUT)
            except queue.Empty:
                raise AssertionError(f"the child gave no output within {REPLY_TIMEOUT} s") from None
            if line is None:
                return False
            if line != "held":
                self.take(line)
        return True

    def kill(self):
        killed = self.proc.poll() is None
        if killed:
            self.proc.kill()  # TerminateProcess on Windows, SIGKILL on POSIX
        self.proc.wait(10)
        while True:  # whatever the child printed before it died was acknowledged too
            try:
                line = self.lines.get(timeout=REPLY_TIMEOUT)
            except queue.Empty:
                raise AssertionError("the child's output did not end after it exited") from None
            if line is None:
                break
            self.take(line)
        stderr = self.proc.stderr.read()
        for stream in (self.proc.stdout, self.proc.stderr):
            stream.close()
        return killed and not self.finished, stderr


def _torn(rng, seq):
    """A random-length prefix of a valid event line: what a write cut short by a crash leaves behind."""
    line = json.dumps({"id": f"torn:{seq}", "layer": FACT, "op": "node", "props": {}, "seq": seq, "ts": 0.0,
                       "type": "note"}, sort_keys=True)
    return line[:rng.randrange(1, len(line))].encode()


def _open(directory):
    """Open the brain, retrying while Windows has not yet released the lock of a process that was just killed."""
    deadline = time.monotonic() + 5
    while True:
        try:
            return store.open_brain(directory, durable=False)
        except store.BrainLockedError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


class FaultTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-faults-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_killed_writers_never_lose_an_acknowledged_write(self):
        start = time.monotonic()
        print(f"\nfault test seed: {SEED}", file=sys.stderr, flush=True)
        rng = random.Random(SEED)
        torn_runs = set(rng.sample(range(RUNS), TORN_RUNS))
        log = os.path.join(self.dir, store.EVENTS)
        acknowledged, killed, torn = set(), 0, 0
        for run in range(RUNS):
            acks, delay = rng.randint(1, MAX_ACKS), rng.uniform(0, 0.02)
            child = Child(self.dir, run)
            try:
                if child.wait_for(acks):
                    time.sleep(delay)  # so the kill can land in the middle of a write or a compact
            except BaseException:
                child.proc.kill()  # never leave a writer running in a directory tearDown removes
                raise
            died, stderr = child.kill()
            self.assertEqual(child.acked[:1], [f"r{run}:0"], f"run {run}: the child wrote nothing: {stderr[-800:]}")
            killed += died
            acknowledged.update(child.acked)
            if run in torn_runs:
                with open(log, "ab") as f:
                    f.write(_torn(rng, 10 ** 6 + run))
                torn += 1

            g = _open(self.dir)
            try:
                missing = acknowledged - set(g.nodes)
                self.assertFalse(missing, f"run {run} (seed {SEED}): acknowledged writes lost: {sorted(missing)[:5]}")
                self.assertFalse([n for n in g.nodes if n.startswith("torn:")], "a torn write was applied")
                g.add_node(f"check:{run}", "note", FACT)
                acknowledged.add(f"check:{run}")
            finally:
                g.log.close()
            for _ in range(2):
                g = _open(self.dir)
                try:
                    self.assertTrue(f"check:{run}" in g.nodes, f"run {run} (seed {SEED}): a write after the repair "
                                                                f"did not survive a reopen")
                finally:
                    g.log.close()

        with open(log, "rb") as f:
            data = f.read()
        self.assertTrue(data == b"" or data.endswith(b"\n"), "the log must end on a committed line")
        forensic = [name for name in os.listdir(self.dir) if name.startswith(store.TORN)]
        self.assertGreaterEqual(len(forensic), torn, "every injected torn write must be kept for forensics")
        self.assertGreaterEqual(torn, 10)
        self.assertGreaterEqual(killed, 45, f"only {killed} of {RUNS} children died by the kill")
        elapsed = time.monotonic() - start
        print(f"fault test: {RUNS} runs, {killed} killed, {torn} torn, {len(acknowledged)} acknowledged writes, "
              f"{elapsed:.1f} s", file=sys.stderr, flush=True)
        self.assertLess(elapsed, BOUND, f"the fault test took {elapsed:.1f} s; the bound is {BOUND} s")


if __name__ == "__main__":
    unittest.main()
