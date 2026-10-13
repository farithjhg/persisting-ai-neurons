"""Knowledge graph: neurons (nodes) and synapses (weighted, typed edges).

Every node and edge lives in one of three layers:

- FACT      curated restaurant knowledge (menu, ingredients, allergens, service flow).
            Authoritative; never changed by learning.
- EPISODIC  what happened in a single visit (utterances, orders, declared allergies).
- LEARNED   experience distilled across visits. Weights grow and shrink with
            feedback and decay over time when they are not reinforced.

All mutations go through ``_emit`` so they can be written to an append-only
event log and replayed to rebuild the exact same brain after a restart.
"""

import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field

FACT = "fact"
EPISODIC = "episodic"
LEARNED = "learned"
LAYERS = (FACT, EPISODIC, LEARNED)

LEARNED_MIN = -2.0
LEARNED_MAX = 5.0


@dataclass
class Node:
    id: str
    type: str
    layer: str
    props: dict = field(default_factory=dict)
    created_at: float = 0.0


@dataclass
class Edge:
    src: str
    rel: str
    dst: str
    layer: str
    weight: float = 1.0
    props: dict = field(default_factory=dict)
    updated_at: float = 0.0
    count: int = 0  # how many times this synapse was written / reinforced


class Graph:
    def __init__(self, log=None, clock=time.time, half_life_days=30.0):
        self.nodes = {}
        self.edges = {}  # (src, rel, dst, layer) -> Edge
        self._out = defaultdict(set)
        self._in = defaultdict(set)
        self.log = log
        self.clock = clock
        self.half_life = half_life_days * 86400.0
        self.lock = threading.RLock()

    # ------------------------------------------------------------------ writes

    def add_node(self, id, type, layer, **props):
        self._emit({"op": "node", "id": id, "type": type, "layer": layer, "props": props})
        return self.nodes[id]

    def set_props(self, id, **props):
        if id not in self.nodes:
            raise KeyError(id)
        self._emit({"op": "props", "id": id, "props": props})

    def add_edge(self, src, rel, dst, layer, weight=1.0, **props):
        self._emit({"op": "edge", "src": src, "rel": rel, "dst": dst, "layer": layer,
                    "weight": weight, "props": props})
        return self.edges[(src, rel, dst, layer)]

    def reinforce(self, src, rel, dst, delta):
        """Hebbian update of a LEARNED synapse: decay to now, then add ``delta``."""
        with self.lock:
            current = self.effective_weight(src, rel, dst)
            new = max(LEARNED_MIN, min(LEARNED_MAX, current + delta))
            self._emit({"op": "weight", "src": src, "rel": rel, "dst": dst,
                        "layer": LEARNED, "weight": round(new, 6)})
            return new

    def _emit(self, event):
        with self.lock:
            event = dict(event, ts=self.clock())
            self._check(event)
            if self.log is not None:
                self.log.append(event)  # write-ahead: persist before applying
            self._apply(event)

    def _check(self, ev):
        if ev.get("layer") is not None and ev["layer"] not in LAYERS:
            raise ValueError(f"unknown layer {ev['layer']!r}")
        if ev["op"] in ("edge", "weight"):
            for end in (ev["src"], ev["dst"]):
                if end not in self.nodes:
                    raise KeyError(f"edge endpoint {end!r} does not exist")

    def _apply(self, ev):
        op, ts = ev["op"], ev["ts"]
        if op == "node":
            node = self.nodes.get(ev["id"])
            if node is None:
                self.nodes[ev["id"]] = Node(ev["id"], ev["type"], ev["layer"], dict(ev["props"]), ts)
            else:
                node.props.update(ev["props"])
        elif op == "props":
            self.nodes[ev["id"]].props.update(ev["props"])
        elif op in ("edge", "weight"):
            key = (ev["src"], ev["rel"], ev["dst"], ev["layer"])
            edge = self.edges.get(key)
            if edge is None:
                edge = Edge(ev["src"], ev["rel"], ev["dst"], ev["layer"])
                self.edges[key] = edge
                self._out[ev["src"]].add(key)
                self._in[ev["dst"]].add(key)
            edge.weight = ev["weight"]
            edge.props.update(ev.get("props", {}))
            edge.updated_at = ts
            edge.count += 1
        else:
            raise ValueError(f"unknown event op {op!r}")

    # ------------------------------------------------------------------- reads

    def node(self, id):
        return self.nodes.get(id)

    def find(self, type=None, layer=None, **match):
        return [n for n in self.nodes.values()
                if (type is None or n.type == type)
                and (layer is None or n.layer == layer)
                and all(n.props.get(k) == v for k, v in match.items())]

    def out(self, src, rel=None, layer=None):
        return sorted((self.edges[k] for k in self._out.get(src, ())
                       if (rel is None or k[1] == rel) and (layer is None or k[3] == layer)),
                      key=lambda e: (e.rel, e.dst))

    def inn(self, dst, rel=None, layer=None):
        return sorted((self.edges[k] for k in self._in.get(dst, ())
                       if (rel is None or k[1] == rel) and (layer is None or k[3] == layer)),
                      key=lambda e: (e.rel, e.src))

    def edge(self, src, rel, dst, layer):
        return self.edges.get((src, rel, dst, layer))

    def effective_weight(self, src, rel, dst, layer=LEARNED):
        """Weight as of now. LEARNED synapses halve every ``half_life_days`` unused."""
        e = self.edge(src, rel, dst, layer)
        if e is None:
            return 0.0
        if layer != LEARNED:
            return e.weight
        age = max(0.0, self.clock() - e.updated_at)
        return e.weight * 0.5 ** (age / self.half_life)

    def paths(self, start, rels):
        """All node-id paths from ``start`` that follow the relation sequence ``rels``."""
        frontier = [[start]]
        for rel in rels:
            frontier = [p + [e.dst] for p in frontier for e in self.out(p[-1], rel)]
        return frontier

    def stats(self):
        by_layer = defaultdict(lambda: {"nodes": 0, "edges": 0})
        for n in self.nodes.values():
            by_layer[n.layer]["nodes"] += 1
        for e in self.edges.values():
            by_layer[e.layer]["edges"] += 1
        return dict(by_layer)
