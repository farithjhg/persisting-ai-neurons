"""Episodes: a use case's declared constraints and learning signals, and the episode API over them.

A constraint and a signal are FACT neurons, so they are curated data, logged, snapshotted and never learned.

- A constraint (shape ``path_hits_record``) vetoes an item when a path from it, along any of its declared relation
  sequences, ends at a neuron that a record of the declared kind in the same episode mentions. The evaluator follows
  FACT synapses only: learned or episodic weights can never decide, add or lift a veto.
- Both are named by their neuron id: ``"constraint:<name>"`` / ``"signal:<name>"``; the prefix is added when the id
  given lacks it. Declaring again under the same id replaces the rule.
- A signal says what an outcome teaches. ``accepted`` and ``rejected`` reinforce ``suggestion.for -relation->
  suggestion.item``; ``committed`` reinforces ``src -relation-> item`` for every commitment kept.

Standard library only; the brain knows nothing about the use case.
"""

import math
from numbers import Real

from .graph import FACT

CONSTRAINT = "constraint"
SIGNAL = "signal"
PATH_HITS_RECORD = "path_hits_record"
SIGNAL_ON = ("accepted", "rejected", "committed")


def _name(value, what):
    if not isinstance(value, str) or not value:
        raise ValueError(f"{what} must be a non-empty string, got {value!r}")
    return value


def _neuron(graph, id, type):
    """The neuron id for a declaration, refusing one that would land on a neuron of another kind."""
    _name(id, f"{type} id")
    nid = id if id.startswith(f"{type}:") else f"{type}:{id}"
    if nid == f"{type}:":
        raise ValueError(f"{type} id must name something after the prefix, got {id!r}")
    existing = graph.node(nid)
    if existing is not None and (existing.type, existing.layer) != (type, FACT):
        raise ValueError(f"{nid!r} already exists as a {existing.layer} {existing.type!r} neuron")
    return nid


def _relations(paths):
    if isinstance(paths, (str, bytes)) or not isinstance(paths, (list, tuple)) or not paths:
        raise ValueError(f"paths must be a non-empty list of relation lists, got {paths!r}")
    rels = []
    for path in paths:
        if isinstance(path, (str, bytes)) or not isinstance(path, (list, tuple)) or not path:
            raise ValueError(f"each path must be a non-empty list of relations, got {path!r}")
        rels.append([_name(r, "relation") for r in path])
    return rels


def declare_constraint(graph, id, paths, record):
    """Declare (or redeclare) a ``path_hits_record`` constraint; returns its neuron id."""
    nid = _neuron(graph, id, CONSTRAINT)
    _name(record, "record kind")
    rels = _relations(paths)
    graph.add_node(nid, CONSTRAINT, FACT, shape=PATH_HITS_RECORD, paths=rels, record=record)
    return nid


def declare_signal(graph, id, on, relation, delta, src=None):
    """Declare (or redeclare) a learning signal; returns its neuron id."""
    nid = _neuron(graph, id, SIGNAL)
    _name(relation, "relation")
    if on not in SIGNAL_ON:
        raise ValueError(f"on must be one of {SIGNAL_ON}, got {on!r}")
    if isinstance(delta, bool) or not isinstance(delta, Real) or not math.isfinite(delta) or delta == 0:
        raise ValueError(f"delta must be a non-zero number, got {delta!r}")
    if on == "committed":
        if src is None or graph.node(src) is None:
            raise ValueError(f"a committed signal needs a src neuron that exists, got {src!r}")
    elif src is not None:
        raise ValueError(f"an {on} signal learns from the suggestion's `for`; it takes no src")
    graph.add_node(nid, SIGNAL, FACT, on=on, relation=relation, delta=float(delta), src=src)
    return nid


def _declared(graph, type, *keys):
    prefix = f"{type}:"
    return sorted((n for n in graph.find(type=type, layer=FACT)
                   if n.id.startswith(prefix) and all(k in n.props for k in keys)), key=lambda n: n.id)


def constraints(graph):
    """The declared constraints, in id order."""
    return [{"id": n.id, "shape": n.props["shape"], "paths": [list(p) for p in n.props["paths"]],
             "record": n.props["record"]} for n in _declared(graph, CONSTRAINT, "shape", "paths", "record")
            if n.props["shape"] == PATH_HITS_RECORD]


def signals(graph, on=None):
    """The declared signals, in id order; only those for outcome ``on`` when given."""
    return [{"id": n.id, "on": n.props["on"], "relation": n.props["relation"],
             "delta": n.props["delta"], "src": n.props.get("src")}
            for n in _declared(graph, SIGNAL, "on", "relation", "delta") if on is None or n.props["on"] == on]


def constraint_record_kinds(graph):
    """The record kinds some constraint reads: recording one of them re-checks the open commitments."""
    return {c["record"] for c in constraints(graph)}


def _fact_paths(graph, start, rels):
    frontier = [[start]]
    for rel in rels:
        frontier = [p + [e.dst] for p in frontier for e in graph.out(p[-1], rel, FACT)]
    return frontier


def violations(graph, item, records):
    """Every constraint ``item`` breaks given an episode's ``records`` (dicts with ``kind`` and ``mentions``), in
    constraint id order, as ``{"constraint", "reason"}``. Reads facts and records only; writes nothing."""
    found = []
    if graph.node(item) is None:
        return found
    for c in constraints(graph):
        mentioned = {m for r in records if r.get("kind") == c["record"] for m in r.get("mentions") or ()}
        if not mentioned:
            continue
        for rels in c["paths"]:
            hit = next((p for p in _fact_paths(graph, item, rels) if p[-1] in mentioned), None)
            if hit is not None:
                route = "".join(f" -{rel}-> {node}" for rel, node in zip(rels, hit[1:]))
                found.append({"constraint": c["id"],
                              "reason": f"{c['id']}: {item}{route}, mentioned by a {c['record']!r} record"})
                break
    return found
