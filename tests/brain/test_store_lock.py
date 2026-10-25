"""Single-writer ownership of a brain directory: a second opener, in another process or in the same one, is refused with
a named error and touches nothing; the lock goes away on close, on a refused open and when the holder dies.

A holder child process opens the brain and obeys one command per line on stdin ("write <id>", "close"), printing
"ok <id>" only after a write has returned, so the parent knows which writes were acknowledged.
"""

import os
import queue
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
HOLDER = r"""
import sys
sys.path.insert(0, sys.argv[1])
from neurons import open_brain
from neurons.graph import FACT
g = open_brain(sys.argv[2], durable=True)
print("held", flush=True)
for line in sys.stdin:
    command, _, arg = line.strip().partition(" ")
    if command == "write":
        g.add_node(arg, "note", FACT)
        print("ok " + arg, flush=True)
    elif command == "close":
        g.log.close()
        print("closed", flush=True)
        break
"""


REPLY_TIMEOUT = 20  # seconds; a holder that does not answer is killed, so a lock bug fails the test, never hangs it


class Holder:
    """A child process that holds a brain directory open. Its replies are read by a thread, so every wait is bounded."""

    def __init__(self, directory):
        self.proc = subprocess.Popen([sys.executable, "-c", HOLDER, ROOT, directory], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.replies = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.expect("held", "start")

    def _read(self):
        for line in self.proc.stdout:
            self.replies.put(line.strip())
        self.replies.put(None)  # end of output: the child exited

    def expect(self, wanted, after):
        try:
            reply = self.replies.get(timeout=REPLY_TIMEOUT)
        except queue.Empty:
            reply = "<no reply within %d s>" % REPLY_TIMEOUT
        if reply != wanted:
            self.kill()  # before reading stderr, which would otherwise block until the child exits
            raise AssertionError(f"holder answered {reply!r} after {after!r}: {self.proc.stderr.read()[-800:]}")

    def send(self, line, expect):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        self.expect(expect, line)

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(10)

    def stop(self):
        self.kill()
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                stream.close()
            except OSError:
                pass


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


class LockTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-lock-")
        self.holders, self.graphs = [], []

    def tearDown(self):
        for g in self.graphs:
            _close(g)
        for holder in self.holders:
            holder.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def hold(self):
        holder = Holder(self.dir)
        self.holders.append(holder)
        return holder

    def open(self, directory=None):
        g = store.open_brain(directory or self.dir, durable=False)
        self.graphs.append(g)
        return g

    def assert_locked(self, error):
        locked = getattr(store, "BrainLockedError", None)
        self.assertIsNotNone(locked, "neurons.store.BrainLockedError is missing")
        self.assertIsInstance(error, locked)
        self.assertIn(os.path.basename(self.dir), str(error), "BrainLockedError must name the directory")

    def test_defect_2_reproduction_a_second_process_cannot_write(self):
        """GOAL defect 2: on Base both processes write, seqs collide and one acknowledged write is lost."""
        holder = self.hold()
        holder.send("write a:1", "ok a:1")
        before = _files(self.dir)
        try:
            g = self.open()
        except Exception as error:  # the fixed store refuses the second writer and touches nothing
            self.assert_locked(error)
            self.assertEqual(_files(self.dir), before, "a refused second opener must not touch any file")
            holder.send("write a:2", "ok a:2")
            holder.send("close", "closed")
            holder.kill()
            self.assertLessEqual({"a:1", "a:2"}, set(self.open().nodes))
            return
        g.add_node("b:1", "note", FACT)  # Base: the second writer is let in
        holder.send("write a:2", "ok a:2")
        holder.send("close", "closed")
        _close(g)
        missing = {"a:1", "a:2", "b:1"} - set(self.open().nodes)
        self.fail(f"a second process opened a held brain; acknowledged writes lost on reopen: {sorted(missing)}")

    def test_a_second_open_in_the_same_process_is_refused(self):
        self.open().add_node("x:1", "note", FACT)
        with self.assertRaises(Exception) as caught:
            self.open()
        self.assert_locked(caught.exception)

    def test_every_file_stays_readable_while_the_brain_is_held(self):
        holder = self.hold()
        holder.send("write r:1", "ok r:1")
        for name in os.listdir(self.dir):
            path = os.path.join(self.dir, name)
            if os.path.isfile(path):
                with self.subTest(file=name):
                    with open(path, encoding="utf-8") as f:
                        f.read()  # tests/test_privacy.py reads every file of a brain directory this way

    def test_the_lock_is_released_on_close_and_close_is_idempotent(self):
        g = self.open()
        g.add_node("x:1", "note", FACT)
        g.log.close()
        g.log.close()
        self.assertIn("x:1", self.open().nodes)

    def test_a_refused_open_leaves_the_directory_unlocked(self):
        g = self.open()
        g.add_node("r:1", "note", FACT)
        store.compact(g, self.dir)
        _close(g)
        snap = os.path.join(self.dir, store.SNAPSHOT)
        with open(snap, encoding="utf-8") as f:
            good = f.read()
        with open(snap, "w", encoding="utf-8") as f:
            f.write(good.replace('"format": 1', '"format": 2'))
        with self.assertRaises(ValueError):
            self.open()
        with open(snap, "w", encoding="utf-8") as f:
            f.write(good)
        g = self.open()  # a lock left behind by the refused open would raise here
        g.add_node("r:2", "note", FACT)
        g.add_node("r:3", "note", FACT)
        _close(g)
        log = os.path.join(self.dir, store.EVENTS)
        with open(log, "rb") as f:
            lines = f.read().splitlines(keepends=True)
        with open(log, "wb") as f:
            f.writelines([b"not json\n"] + lines)
        with self.assertRaises(ValueError):
            self.open()
        with open(log, "wb") as f:
            f.writelines(lines)
        self.assertIn("r:3", self.open().nodes)

    def test_a_killed_holder_leaves_no_stale_lock_and_keeps_its_acknowledged_writes(self):
        holder = self.hold()
        for i in range(3):
            holder.send(f"write k:{i}", f"ok k:{i}")
        holder.kill()
        # Windows releases a killed process's msvcrt lock asynchronously, shortly after TerminateProcess returns, so
        # a refusal right after the kill is retried for a bounded time; a lock that is never released still fails.
        locked = getattr(store, "BrainLockedError", None)
        deadline = time.monotonic() + 5
        while True:
            try:
                g = self.open()
                break
            except Exception as error:
                if locked is None or not isinstance(error, locked) or time.monotonic() > deadline:
                    raise
                time.sleep(0.1)
        self.assertLessEqual({"k:0", "k:1", "k:2"}, set(g.nodes))

    def run_cli(self, module, *extra):
        env = dict(os.environ, PYTHONPATH=ROOT, NEURONS_BRAIN_TOKEN="lock-brain-token-1",
                   NEURONS_ADMIN_TOKEN="lock-admin-token-2")
        try:
            return subprocess.run([sys.executable, "-m", module, "--brain", self.dir, *extra], cwd=ROOT, env=env,
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            self.fail(f"{module} started serving a brain another process holds")

    def test_the_server_and_mcp_clis_refuse_a_held_brain_with_one_line(self):
        self.hold()
        for module, extra in (("neurons.server", ("--port", "0")), ("neurons.mcp", ())):
            with self.subTest(module=module):
                result = self.run_cli(module, *extra)
                self.assertNotEqual(result.returncode, 0, f"{module} must exit non-zero on a held brain")
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(len(result.stderr.strip().splitlines()), 1, f"one line on stderr: {result.stderr!r}")
                self.assertIn(os.path.basename(self.dir), result.stderr)


if __name__ == "__main__":
    unittest.main()
