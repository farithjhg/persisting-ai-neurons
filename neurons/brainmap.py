"""The brain as one picture: every neuron and synapse a person would want to see, as plain data for a graph view.

``brain_map(graph)`` returns ``{"now", "nodes", "edges", "stats"}``:

- FACT and LEARNED neurons (areas, checks, guards, constraints, signals, ...), each ``{"id", "type", "layer",
  "label"}``;
- the latest ``MAX_EPISODES`` episodes, each with its kind, status, outcome and times; an episode's commitments and
  settled suggestions become edges (``committed``, ``suggested`` with the outcome), so the picture shows what each
  session touched and what it taught;
- knowledge lessons (``KnowledgeBrain`` items) as ``lesson`` neurons with their key, state and text;
- every FACT and LEARNED synapse with its stored weight and, for LEARNED ones, the weight it ranks with now (decayed
  by age), its peak and its evidence.

Read-only: nothing is written, and it is meant for a brain opened with ``read_only=True``. Bookkeeping neurons (the
episode counter, the knowledge registry, pack manifests) are left out.
"""

from .episodes import EPISODE
from .graph import EPISODIC, FACT, LEARNED

MAX_EPISODES = 200
HIDDEN_TYPES = {"episode_counter", "knowledge_registry", "neurons_pack", "pack_manifest"}


def _label(node):
    name = node.props.get("name") if isinstance(node.props, dict) else None
    return name if isinstance(name, str) and name else node.id


def brain_map(graph, max_episodes=MAX_EPISODES):
    from .knowledge import REGISTRY, KnowledgeBrain
    with graph.lock:
        nodes, edges = [], []
        for node in graph.nodes.values():
            if node.layer in (FACT, LEARNED) and node.type not in HIDDEN_TYPES:
                nodes.append({"id": node.id, "type": node.type, "layer": node.layer, "label": _label(node)})
        episodes = sorted((n for n in graph.nodes.values() if n.type == EPISODE and n.layer == EPISODIC),
                          key=lambda n: (n.props.get("opened_at") or 0, n.id))[-max_episodes:]
        known = {n["id"] for n in nodes}
        for ep in episodes:
            p = ep.props
            nodes.append({"id": ep.id, "type": "episode", "layer": EPISODIC, "label": ep.id, "kind": p.get("kind"),
                          "status": p.get("status"), "outcome": p.get("outcome"), "opened_at": p.get("opened_at"),
                          "closed_at": p.get("closed_at")})
            for c in p.get("commitments", []):
                if c.get("item") in known:
                    edges.append({"src": ep.id, "rel": "committed", "dst": c["item"], "layer": EPISODIC,
                                  "status": c.get("status"), "at": c.get("at")})
            for s in p.get("suggestions", []):
                if s.get("item") in known:
                    edges.append({"src": ep.id, "rel": "suggested", "dst": s["item"], "layer": EPISODIC,
                                  "outcome": s.get("outcome")})
        if graph.node(REGISTRY) is not None:
            for item in KnowledgeBrain(graph)._state()["items"].values():
                claim = item["event"]["claim"]
                value = claim.get("value") if isinstance(claim.get("value"), dict) else {}
                nodes.append({"id": item["id"], "type": "lesson", "layer": "knowledge", "label": claim["key"],
                              "state": item["state"], "text": value.get("text"),
                              "revision": item["event"]["source"].get("revision"),
                              "valid_until": (item.get("approval") or {}).get("valid_until"),
                              "observed_at": item["event"].get("observed_at")})
        known = {n["id"] for n in nodes}
        for e in graph.edges.values():
            if e.layer not in (FACT, LEARNED) or e.src not in known or e.dst not in known:
                continue
            edge = {"src": e.src, "rel": e.rel, "dst": e.dst, "layer": e.layer, "weight": e.weight}
            if e.layer == LEARNED:
                edge.update(effective=graph.effective_weight(e.src, e.rel, e.dst, LEARNED), peak=e.peak,
                            evidence=graph.evidence(e.src, e.rel, e.dst), updated_at=e.updated_at)
            edges.append(edge)
        stats = {"neurons": len(nodes), "synapses": len(edges),
                 "episodes": sum(1 for n in nodes if n["type"] == "episode"),
                 "lessons": sum(1 for n in nodes if n["type"] == "lesson"),
                 "learned": sum(1 for e in edges if e["layer"] == LEARNED)}
        return {"now": graph.clock(), "nodes": nodes, "edges": edges, "stats": stats}
