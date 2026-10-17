"""A fake domain for testing the brain without any use case.

Facts: things made of materials, some carrying a tag. Episodes: numbered, with records under them.
Nothing here belongs to a real product; the names are chosen so that a brain test can never pass by
leaning on a use case's knowledge.
"""

import os
import shutil
import tempfile
import unittest

from neurons.graph import EPISODIC, FACT, Graph
from neurons.store import open_brain

DAY = 86400.0

THINGS = {  # id: (size, materials, tags)
    "thing:anvil": (7, ["material:iron"], ["tag:heavy"]),
    "thing:kite": (2, ["material:silk", "material:wood"], []),
    "thing:lamp": (3, ["material:glass", "material:iron"], ["tag:fragile"]),
    "thing:rope": (4, ["material:hemp"], []),
}
MATERIALS = ["material:iron", "material:silk", "material:wood", "material:glass", "material:hemp"]
TAGS = ["tag:heavy", "tag:fragile"]


class Clock:
    def __init__(self, now=1_760_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def seed(g):
    """Curated facts of the fake domain. Idempotent."""
    if g.node("root:shop"):
        return
    g.add_node("root:shop", "root", FACT, name="The Shop")
    for m in MATERIALS:
        g.add_node(m, "material", FACT, name=m.split(":")[1])
    for t in TAGS:
        g.add_node(t, "tag", FACT, name=t.split(":")[1])
    for tid, (size, materials, tags) in THINGS.items():
        g.add_node(tid, "thing", FACT, name=tid.split(":")[1], size=size)
        g.add_edge("root:shop", "offers", tid, FACT)
        for m in materials:
            g.add_edge(tid, "made_of", m, FACT)
        for t in tags:
            g.add_edge(tid, "tagged", t, FACT)


def open_episode(g, n=1):
    """An episode with one record that mentions a thing."""
    eid = f"episode:{n:04d}"
    g.add_node(eid, "episode", EPISODIC, status="open", opened_at=g.clock())
    g.add_node(f"{eid}:s001", "said", EPISODIC, text="the kite please", turn=1)
    g.add_edge(eid, "said", f"{eid}:s001", EPISODIC)
    g.add_edge(f"{eid}:s001", "mentions", "thing:kite", EPISODIC)
    return eid


def state(g):
    nodes = {k: (n.type, n.layer, n.props) for k, n in g.nodes.items()}
    edges = {k: (e.weight, e.props, e.count) for k, e in g.edges.items()}
    return nodes, edges


def memory_brain(clock=None):
    g = Graph(clock=clock or Clock())
    seed(g)
    return g


class DiskBrainTest(unittest.TestCase):
    """A fresh on-disk brain of the fake domain, with a controllable clock."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-test-")
        self.clock = Clock()
        self.g = self.wake()

    def tearDown(self):
        if self.g.log:
            self.g.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def wake(self):
        g = open_brain(self.dir, clock=self.clock, durable=False)
        seed(g)
        return g

    def restart(self):
        self.g.log.close()
        self.g = self.wake()
        return self.g

    def events_path(self):
        return os.path.join(self.dir, "events.jsonl")
