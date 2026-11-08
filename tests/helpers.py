import os
import shutil
import tempfile
import unittest

from examples.waiter_brain import Graph, Waiter, open_brain

DAY = 86400.0


class Clock:
    def __init__(self, now=1_760_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


class BrainTestCase(unittest.TestCase):
    """Gives each test a fresh on-disk brain and a controllable clock."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="brain-test-")
        self.clock = Clock()
        self.waiter = self.wake()

    def tearDown(self):
        if self.waiter.g.log:
            self.waiter.g.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def wake(self):
        return Waiter(open_brain(self.dir, clock=self.clock, durable=False))

    def restart(self):
        self.waiter.g.log.close()
        self.waiter = self.wake()
        return self.waiter

    def events_path(self):
        return os.path.join(self.dir, "events.jsonl")

    def run_visit(self, lines, table=1):
        r = self.waiter.open_visit(table)
        replies = []
        for text in lines:
            if callable(text):
                text = text(r.text)
            r = self.waiter.handle(r.visit_id, text)
            replies.append(r)
        return r.visit_id, replies


def memory_waiter(clock=None):
    return Waiter(Graph(clock=clock or Clock()))
