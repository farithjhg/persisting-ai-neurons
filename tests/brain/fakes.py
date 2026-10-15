"""A tiny fake domain for the brain-only tests: a workshop, not a restaurant.

The brain must not care what the neurons mean. These functions build a few FACT neurons (tools and materials, with a
hazard a material carries), two tasks in order, an episode with its own neurons, and give each test a fresh brain
directory and a clock it controls. Nothing here imports the waiter, the restaurant or the waiter's shared test fixtures.
"""

import os
import shutil
import tempfile

from neurons.graph import EPISODIC, FACT, Graph
from neurons.store import open_brain

DAY = 86400.0


class Clock:
    def __init__(self, now=1_760_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def seed(g):
    """Facts of the workshop: two tools, two materials, one hazard, two tasks in order."""
    g.add_node("shop:main", "shop", FACT, name="The Workshop")
    g.add_node("tool:saw", "tool", FACT, name="Saw")
    g.add_node("tool:drill", "tool", FACT, name="Drill")
    g.add_node("material:oak", "material", FACT, name="Oak")
    g.add_node("material:resin", "material", FACT, name="Resin")
    g.add_node("hazard:fumes", "hazard", FACT, name="Fumes")
    g.add_node("task:cut", "task", FACT, order=1)
    g.add_node("task:finish", "task", FACT, order=2)
    for t in ("tool:saw", "tool:drill"):
        g.add_edge("shop:main", "offers", t, FACT)
    g.add_edge("tool:saw", "works_on", "material:oak", FACT)
    g.add_edge("material:resin", "carries", "hazard:fumes", FACT)
    g.add_edge("task:cut", "next", "task:finish", FACT)
    return g


def open_episode(g, n=1):
    """An episode of the fake domain: a job that used the saw on oak."""
    eid = f"job:{n:04d}"
    g.add_node(eid, "job", EPISODIC, status="open", task="task:cut")
    g.add_node(f"{eid}:u001", "used", EPISODIC, tool="tool:saw", turn=1)
    g.add_edge(eid, "used", f"{eid}:u001", EPISODIC)
    g.add_edge(f"{eid}:u001", "of", "tool:saw", EPISODIC)
    return eid


def state(g):
    """Everything a brain holds, as plain data, to compare two brains."""
    nodes = {k: (n.type, n.layer, dict(n.props)) for k, n in g.nodes.items()}
    edges = {k: (e.weight, dict(e.props), e.count) for k, e in g.edges.items()}
    return nodes, edges, {k: list(v) for k, v in g.activity.items()}, g.seq


class BrainDir:
    """A fresh brain directory and a controllable clock for one test."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-test-")
        self.clock = Clock()
        self.g = None

    def wake(self):
        if self.g is not None and self.g.log is not None:
            self.g.log.close()
        self.g = open_brain(self.dir, clock=self.clock, durable=False)
        return self.g

    def events_path(self):
        return os.path.join(self.dir, "events.jsonl")

    def close(self):
        if self.g is not None and self.g.log is not None:
            self.g.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)


def memory_graph(clock=None):
    return seed(Graph(clock=clock or Clock()))
