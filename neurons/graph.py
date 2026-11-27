"""Knowledge graph: neurons (nodes) and synapses (weighted, typed edges).

Every node and edge lives in one of three layers:

- FACT      curated knowledge of the use case (its catalogue, rules, the steps of its process).
            Authoritative; never changed by learning.
- EPISODIC  what happened in a single episode (one conversation or case: what was said, chosen,
            declared).
- LEARNED   experience distilled across episodes. Weights grow and shrink with
            feedback and decay over time when they are not reinforced. A synapse
            that once reached LONG_TERM_AT is long-term memory: decay never takes it
            below LONG_TERM_SHARE of its peak, in the same direction. When the use case
            says which episode taught it, it must also have been taught by at least
            LONG_TERM_EPISODES distinct episodes in that direction.

All mutations go through ``_emit`` so they can be written to an append-only
event log and replayed to rebuild the exact same brain after a restart. Every
event carries a sequence number, so a snapshot plus the events after it give
the same brain as the full log.

``set_props`` logs only what changed when that is smaller than the new values (a ``patch`` event): items appended to
a list, the list items that changed, or the keys of a dict that changed or went. An episode that grows one commitment
at a time therefore logs one commitment per write, not its whole history again. Logs written before ``patch`` existed
replay as before.

CRUD:
  create  add_node, add_edge
  read    node, find, out, inn, edge, paths, effective_weight
  update  set_props, unset_props, add_edge (upsert), update_edge, reinforce
  delete  delete_node (refuses while referenced unless cascade=True), delete_edge

Neurons also carry *activity*: when they last took part in an episode, and
how often. The orchestrator uses it to decide what to keep in active memory.
"""

import copy
import json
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
LONG_TERM_AT = 1.0      # |weight| a synapse must reach once to become long-term memory
LONG_TERM_SHARE = 0.25  # share of its peak a long-term synapse keeps however long it goes unused
LONG_TERM_EPISODES = 5  # distinct episodes, in the peak's direction, a counted synapse needs to become long-term
DIRECTIONS = ("+", "-")


class ReferencedError(Exception):
    """A node can't be deleted while edges still point at it (pass cascade=True)."""


class ProtectedError(Exception):
    """Curated knowledge that visit history depends on can't be deleted, only retired."""


def _copy(d):
    return None if d is None else dict(d)


def _lists(d):
    return None if d is None else {k: list(v) for k, v in d.items()}


def _size(value):
    return len(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def _diff(old, new):
    """A change that turns ``old`` into ``new`` and is smaller to log than ``new``, or None (log ``new`` whole).
    Lists: {"append": [...]} when ``new`` extends ``old``, or {"items": {"<index>": value}} when the length is the
    same. Dicts: {"merge": {...}, "drop": [...]}. Only plain JSON lists and dicts; anything else is logged whole."""
    if type(old) is list and type(new) is list:
        if len(new) > len(old) and new[:len(old)] == old:
            change = {"append": new[len(old):]}
        elif len(new) == len(old) and new != old:
            change = {"items": {str(i): b for i, (a, b) in enumerate(zip(old, new)) if a != b}}
        else:
            return None
    elif type(old) is dict and type(new) is dict and new != old:
        change = {"merge": {k: v for k, v in new.items() if k not in old or old[k] != v},
                  "drop": sorted(k for k in old if k not in new)}
        if not change["drop"]:
            del change["drop"]
    else:
        return None
    return copy.deepcopy(change) if _size(change) < _size(new) else None


def _patched(old, change):
    """``old`` with ``change`` (from ``_diff``) applied, as a new value; ``old`` is not modified."""
    if "append" in change:
        return copy.deepcopy(old) + copy.deepcopy(change["append"])
    if "items" in change:
        out = copy.deepcopy(old)
        for index, value in change["items"].items():
            out[int(index)] = copy.deepcopy(value)
        return out
    out = {k: copy.deepcopy(v) for k, v in old.items() if k not in change.get("drop", ())}
    out.update(copy.deepcopy(change.get("merge", {})))
    return out


def edge_key(src, rel, dst, layer):
    return f"{src} -{rel}-> {dst} [{layer}]"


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
    peak: float = 0.0  # LEARNED: the weight furthest from zero it ever had (sign kept)
    evidence: dict = None   # LEARNED: distinct episodes that taught it, {"+": n, "-": m}; None = never counted
    recent: dict = None     # LEARNED: the last LONG_TERM_EPISODES episodes counted per direction, so one counts once
    grandfathered: str = None  # LEARNED: "+"/"-" if it was long-term before its episodes were counted


class Graph:
    def __init__(self, log=None, clock=time.time, half_life_days=30.0,
                 protected_types=frozenset(), protected_relations=frozenset()):
        self.nodes = {}
        self.edges = {}  # (src, rel, dst, layer) -> Edge
        self._out = defaultdict(set)
        self._in = defaultdict(set)
        self.log = log
        self.clock = clock
        self.half_life = half_life_days * 86400.0
        self.lock = threading.RLock()
        self.directory = None  # set by open_brain for a brain on disk
        self.seq = 0          # sequence number of the last applied event
        self.activity = {}    # neuron key -> [last_used, uses]
        self._dirty = set()   # activity not yet persisted
        self.protected_types = frozenset(protected_types)
        self.protected_relations = frozenset(protected_relations)

    # ------------------------------------------------------------------ writes

    def add_node(self, id, type, layer, **props):
        self._emit({"op": "node", "id": id, "type": type, "layer": layer, "props": props})
        return self.nodes[id]

    def set_props(self, id, **props):
        with self.lock:
            if id not in self.nodes:
                raise KeyError(id)
            current = self.nodes[id].props
            patch, full = {}, {}
            for key, value in props.items():
                change = _diff(current[key], value) if key in current else None
                if change is not None:
                    patch[key] = change
                else:
                    full[key] = value
            if patch:
                self._emit({"op": "patch", "id": id, "props": full, "patch": patch})
            else:
                self._emit({"op": "props", "id": id, "props": props})

    def unset_props(self, id, *keys):
        if id not in self.nodes:
            raise KeyError(id)
        self._emit({"op": "unset", "id": id, "keys": list(keys)})

    def update_edge(self, src, rel, dst, layer, weight=None, **props):
        e = self.edge(src, rel, dst, layer)
        if e is None:
            raise KeyError(edge_key(src, rel, dst, layer))
        self._emit({"op": "edge", "src": src, "rel": rel, "dst": dst, "layer": layer,
                    "weight": e.weight if weight is None else weight, "props": props})

    def delete_edge(self, src, rel, dst, layer):
        if self.edge(src, rel, dst, layer) is None:
            raise KeyError(edge_key(src, rel, dst, layer))
        self._emit({"op": "delete_edge", "src": src, "rel": rel, "dst": dst, "layer": layer})

    def delete_node(self, id, cascade=False):
        """Delete a node. Its edges go with it only when ``cascade`` is set."""
        with self.lock:
            node = self.nodes.get(id)
            if node is None:
                raise KeyError(id)
            incident = self.out(id) + self.inn(id)
            if node.layer == FACT and any(e.layer == EPISODIC for e in incident):
                raise ProtectedError(f"{id} is referenced by episodic memory; retire it instead of deleting")
            if (self.protected_types and node.type in self.protected_types
                    and self.protected_relations and any(e.rel in self.protected_relations for e in incident)):
                raise ProtectedError(f"{id} (type {node.type!r}) is still linked by a protected relation; remove those links first")
            if incident and not cascade:
                raise ReferencedError(f"{id} has {len(incident)} edges; delete them first or cascade")
            self._emit({"op": "delete_node", "id": id})

    def archive(self, ids):
        """Take nodes (and every edge touching them) out of active memory.
        The caller must have stored them in cold storage first."""
        self._emit({"op": "archive", "ids": sorted(ids)})

    def restore(self, nodes, edges):
        """Bring archived nodes and edges back into active memory."""
        self._emit({"op": "restore", "nodes": nodes, "edges": edges})

    def activate(self, *keys):
        """Neurons firing: they took part in an episode. In memory only;
        the orchestrator persists activity in batches (``flush_activity``)."""
        now = self.clock()
        with self.lock:
            for k in keys:
                if k is None:
                    continue
                last, uses = self.activity.get(k, (0.0, 0))
                self.activity[k] = [now, uses + 1]
                self._dirty.add(k)

    def flush_activity(self):
        with self.lock:
            if not self._dirty:
                return 0
            batch = {k: self.activity[k] for k in sorted(self._dirty) if k in self.activity}
            self._dirty.clear()
            if batch:
                self._emit({"op": "activity", "activity": batch})
            return len(batch)

    def last_used(self, key):
        return self.activity.get(key, (None, 0))[0]

    def add_edge(self, src, rel, dst, layer, weight=1.0, **props):
        self._emit({"op": "edge", "src": src, "rel": rel, "dst": dst, "layer": layer,
                    "weight": weight, "props": props})
        return self.edges[(src, rel, dst, layer)]

    def reinforce(self, src, rel, dst, delta, episode=None):
        """Hebbian update of a LEARNED synapse: decay to now, then add ``delta``. ``episode`` names what taught it,
        so the synapse can count distinct episodes per direction (an episode counts once however often it
        reinforces)."""
        with self.lock:
            current = self.effective_weight(src, rel, dst)
            new = round(max(LEARNED_MIN, min(LEARNED_MAX, current + delta)), 6)
            e = self.edge(src, rel, dst, LEARNED)
            peak = e.peak if e is not None and abs(e.peak) >= abs(new) else new
            event = {"op": "weight", "src": src, "rel": rel, "dst": dst, "layer": LEARNED, "weight": new, "peak": peak}
            if episode is not None:
                if e is not None and e.evidence is not None:
                    evidence, recent, grandfathered = dict(e.evidence), _lists(e.recent), e.grandfathered
                else:  # counting starts now; a synapse already long-term (an older log) keeps its standing
                    evidence, recent = {d: 0 for d in DIRECTIONS}, {d: [] for d in DIRECTIONS}
                    long_term = e is not None and abs(e.peak) >= LONG_TERM_AT
                    grandfathered = ("+" if e.peak > 0 else "-") if long_term else None
                way = "+" if delta > 0 else "-" if delta < 0 else None
                if way and episode not in recent[way]:
                    evidence[way] += 1
                    recent[way] = (recent[way] + [episode])[-LONG_TERM_EPISODES:]  # exact up to the threshold
                event.update(evidence=evidence, recent=recent, grandfathered=grandfathered)
            self._emit(event)
            self.activate(edge_key(src, rel, dst, LEARNED))
            return new

    def _emit(self, event):
        with self.lock:
            event = dict(event, ts=self.clock(), seq=self.seq + 1)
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

    def _remove_edge(self, key):
        self.edges.pop(key, None)
        self._out[key[0]].discard(key)
        self._in[key[2]].discard(key)
        self.activity.pop(edge_key(*key), None)

    def _remove_node(self, id):
        for key in list(self._out.get(id, ())) + list(self._in.get(id, ())):
            self._remove_edge(key)
        self.nodes.pop(id, None)
        self._out.pop(id, None)
        self._in.pop(id, None)
        self.activity.pop(id, None)

    def _apply(self, ev):
        op, ts = ev["op"], ev["ts"]
        self.seq = ev.get("seq", self.seq + 1)
        if op == "node":
            node = self.nodes.get(ev["id"])
            if node is None:
                self.nodes[ev["id"]] = Node(ev["id"], ev["type"], ev["layer"], dict(ev["props"]), ts)
            else:
                node.props.update(ev["props"])
        elif op == "props":
            self.nodes[ev["id"]].props.update(ev["props"])
        elif op == "patch":
            props = self.nodes[ev["id"]].props
            props.update(ev["props"])
            for key, change in ev["patch"].items():
                props[key] = _patched(props[key], change)
        elif op == "unset":
            for k in ev["keys"]:
                self.nodes[ev["id"]].props.pop(k, None)
        elif op == "delete_edge":
            self._remove_edge((ev["src"], ev["rel"], ev["dst"], ev["layer"]))
        elif op == "delete_node":
            self._remove_node(ev["id"])
        elif op == "archive":
            for id in ev["ids"]:
                self._remove_node(id)
        elif op == "restore":
            for n in ev["nodes"]:
                self.nodes[n["id"]] = Node(n["id"], n["type"], n["layer"], dict(n["props"]), n["created_at"])
            for e in ev["edges"]:
                if e["src"] in self.nodes and e["dst"] in self.nodes:  # an endpoint may have been deleted since
                    key = (e["src"], e["rel"], e["dst"], e["layer"])
                    self.edges[key] = Edge(e["src"], e["rel"], e["dst"], e["layer"], e["weight"],
                                           dict(e["props"]), e["updated_at"], e["count"], e.get("peak", 0.0),
                                           _copy(e.get("evidence")), _lists(e.get("recent")),
                                           e.get("grandfathered"))
                    self._out[key[0]].add(key)
                    self._in[key[2]].add(key)
        elif op == "activity":
            for k, v in ev["activity"].items():
                self.activity[k] = list(v)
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
            edge.peak = ev.get("peak", edge.peak)  # logs written before long-term memory carry no peak
            if "evidence" in ev:  # older logs, and reinforcements without an episode, carry no counts
                edge.evidence, edge.recent = dict(ev["evidence"]), _lists(ev["recent"])
                edge.grandfathered = ev.get("grandfathered")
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
        """Weight as of now. LEARNED synapses halve every ``half_life_days`` unused; a long-term
        one (peak at or beyond LONG_TERM_AT) stops decaying at LONG_TERM_SHARE of its peak.
        Feedback may take it lower, and decay then stops at what feedback left; feedback that
        flipped its sign fades as usual."""
        e = self.edge(src, rel, dst, layer)
        if e is None:
            return 0.0
        if layer != LEARNED:
            return e.weight
        age = max(0.0, self.clock() - e.updated_at)
        decayed = e.weight * 0.5 ** (age / self.half_life)
        if abs(e.peak) < LONG_TERM_AT:
            return decayed
        sign = 1.0 if e.peak > 0 else -1.0
        way = "+" if sign > 0 else "-"
        if e.evidence is not None and e.grandfathered != way and e.evidence[way] < LONG_TERM_EPISODES:
            return decayed  # strong, but taught by too few episodes to be long-term
        if sign * e.weight <= 0:
            return decayed
        floor = min(sign * e.weight, LONG_TERM_SHARE * abs(e.peak))
        return sign * max(sign * decayed, floor)

    def evidence(self, src, rel, dst):
        """Distinct episodes that taught a LEARNED synapse, {"+": n, "-": m}; None if they were never counted."""
        e = self.edge(src, rel, dst, LEARNED)
        return None if e is None or e.evidence is None else dict(e.evidence)

    def paths(self, start, rels):
        """All node-id paths from ``start`` that follow the relation sequence ``rels``."""
        frontier = [[start]]
        for rel in rels:
            frontier = [p + [e.dst] for p in frontier for e in self.out(p[-1], rel)]
        return frontier

    def subgraph(self, ids):
        """Plain-data copy of these nodes and every edge touching them."""
        ids = set(ids)
        nodes = [vars(self.nodes[i]) | {"props": dict(self.nodes[i].props)} for i in sorted(ids)]
        keys = {k for i in ids for k in self._out.get(i, set()) | self._in.get(i, set())}
        edges = [vars(e) | {"props": dict(e.props), "evidence": _copy(e.evidence), "recent": _lists(e.recent)}
                 for e in (self.edges[k] for k in sorted(keys))]
        return {"nodes": nodes, "edges": edges}

    def to_snapshot(self):
        with self.lock:
            return {"seq": self.seq, **self.subgraph(self.nodes), "activity": dict(self.activity)}

    def load_snapshot(self, snap):
        with self.lock:
            self._apply({"op": "restore", "nodes": snap["nodes"], "edges": snap["edges"], "ts": 0,
                         "seq": snap["seq"]})
            self.activity = {k: list(v) for k, v in snap.get("activity", {}).items()}
            self.seq = snap["seq"]

    def stats(self):
        by_layer = defaultdict(lambda: {"nodes": 0, "edges": 0})
        for n in self.nodes.values():
            by_layer[n.layer]["nodes"] += 1
        for e in self.edges.values():
            by_layer[e.layer]["edges"] += 1
        return dict(by_layer)
