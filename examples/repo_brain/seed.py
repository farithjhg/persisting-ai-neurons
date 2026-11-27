"""Seed a local brain with this repository's pack (``pack.json``): its areas, checks and harness invariants.

``seed(graph)`` validates the pack with ``neurons.pack.validate`` and then declares it in process: facts and their
synapses first, then the constraints through ``declare_constraint`` and the signals through ``declare_signal``, so
every rule passes the same checks as one declared through the admin API. ``neurons.pack.load`` is not used because it
needs a running HTTP server.

The brain keeps the FACT neuron ``pack:repo`` as the pack's manifest, in ``neurons.pack``'s format (``pack``,
``version``, ``hash``, ``owns``; no ``pending``, because seeding happens under one lock and writes the manifest last):

- a brain whose manifest holds the same version and content hash writes nothing, so opening it again appends no
  event;
- otherwise (a lower version, or an edit to ``pack.json`` with or without a version bump) the pack is declared
  again. Whatever the previous version declared and this one doesn't (a fact, a FACT
  synapse, a constraint, a signal) is removed, so deleting a rule from ``pack.json`` removes it from the brain. An
  edit made without a version bump is applied too;
- what the brain learned (LEARNED and EPISODIC layers) is kept, except a learned synapse of a fact the pack drops;
- a brain seeded with a higher version than this file is left alone, with a warning on stderr, so an older checkout
  can't downgrade it;
- the version must be dotted numbers (``1``, ``2``, ``1.3``); a pack neuron that already exists as another type or
  layer refuses the whole seed before anything is written.
"""

import json
import sys
from pathlib import Path

from neurons.episodes import declare_constraint, declare_signal
from neurons.graph import FACT, ProtectedError
from neurons.pack import MANIFEST_TYPE, content_hash, validate

PACK_FILE = Path(__file__).with_name("pack.json")
KINDS = ("fact", "synapse", "constraint", "signal")


def load_pack(path=PACK_FILE):
    """The pack, validated and normalised (full rule ids, default owners)."""
    return validate(json.loads(Path(path).read_text(encoding="utf-8")))


def _version(value):
    """A pack version as a tuple of numbers (trailing zeros dropped, so ``1`` is ``1.0``), or None if it isn't one."""
    parts = value.split(".") if isinstance(value, str) else []
    if not parts or not all(p.isdigit() for p in parts):
        return None
    numbers = [int(p) for p in parts]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def _owns(pack):
    return {"fact": sorted(f["id"] for f in pack["facts"]),
            "synapse": sorted(f"{s['src']}|{s['rel']}|{s['dst']}" for s in pack["synapses"]),
            "constraint": sorted(c["id"] for c in pack["constraints"]),
            "signal": sorted(s["id"] for s in pack["signals"])}


def _warn(message):
    print(f"repo_brain.seed: {message}", file=sys.stderr, flush=True)


def seed(graph, pack=None):
    """Declare the pack in ``graph`` unless it already holds this content; returns whether anything was written."""
    pack = load_pack() if pack is None else validate(pack)
    version = _version(pack["version"])
    if version is None:
        raise ValueError(f"pack version must be dotted numbers such as '1' or '1.2', got {pack['version']!r}")
    manifest, digest = f"pack:{pack['id']}", content_hash(pack)
    with graph.lock:
        existing = graph.node(manifest)
        previous = {}
        if existing is not None:
            if (existing.type, existing.layer) != (MANIFEST_TYPE, FACT):
                raise ValueError(f"{manifest!r} exists as a {existing.layer} {existing.type!r} neuron, not a manifest")
            previous = existing.props
            if previous.get("hash") == digest and previous.get("version") == pack["version"]:
                return False
            stored = _version(previous.get("version"))
            if stored is not None and stored > version:
                _warn(f"the brain was seeded with pack version {previous['version']}, newer than this file's "
                      f"{pack['version']}; left as it is")
                return False
        for f in pack["facts"]:
            node = graph.node(f["id"])
            if node is not None and (node.type, node.layer) != (f["type"], FACT):
                raise ValueError(f"{f['id']!r} exists as a {node.layer} {node.type!r} neuron; the pack declares a "
                                 f"FACT {f['type']!r}. A fact's type can't change: give it a new id in pack.json")

        owns = _owns(pack)
        for f in pack["facts"]:
            node = graph.node(f["id"])
            stale = sorted(set(node.props) - set(f["props"])) if node is not None else []
            graph.add_node(f["id"], f["type"], FACT, **f["props"])
            if stale:
                graph.unset_props(f["id"], *stale)
        for s in pack["synapses"]:
            graph.add_edge(s["src"], s["rel"], s["dst"], FACT, s["weight"], **s["props"])
        for c in pack["constraints"]:
            fields = {k: v for k, v in c.items() if k not in ("id", "shape", "paths", "record")}
            declare_constraint(graph, c["id"], c.get("paths"), c.get("record"), shape=c["shape"], **fields)
        for s in pack["signals"]:
            declare_signal(graph, s["id"], s["on"], s["relation"], s["delta"], s.get("src"))

        before = previous.get("owns") or {}
        leaving = {kind: sorted(set(before.get(kind) or []) - set(owns[kind])) for kind in KINDS}
        for key in leaving["synapse"]:
            src, rel, dst = key.split("|")
            if graph.edge(src, rel, dst, FACT) is not None:
                graph.delete_edge(src, rel, dst, FACT)
        for nid in leaving["signal"] + leaving["constraint"]:
            if graph.node(nid) is not None:
                graph.delete_node(nid)
        for nid in leaving["fact"]:
            if graph.node(nid) is None:
                continue
            try:
                graph.delete_node(nid, cascade=True)
            except ProtectedError as error:
                _warn(f"kept {nid}, which the pack no longer declares: {error}")
                owns["fact"] = sorted(owns["fact"] + [nid])

        graph.add_node(manifest, MANIFEST_TYPE, FACT, pack=pack["id"], version=pack["version"], hash=digest, owns=owns)
    return True
