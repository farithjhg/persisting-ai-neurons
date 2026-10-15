"""Consolidation ("sleep"): when a visit closes, its episodic memory is distilled
into LEARNED synapses. Neurons that fire together wire together."""

from .graph import LEARNED

ACCEPTED = 0.5    # customer took the waiter's suggestion
REJECTED = -0.3   # customer declined it
CO_ORDERED = 0.2  # customer chose the combination on their own
ORDERED = 0.1     # popularity: someone ordered the item
LIKED = 0.3       # popularity: positive feedback on the dish
DISLIKED = -0.5   # popularity: negative feedback on the dish
RESTAURANT = "restaurant:main"


def visit_recommendations(graph, visit_id):
    return [graph.node(e.dst) for e in graph.out(visit_id, "recommended")]


def visit_order_lines(graph, visit_id):
    """[(item_id, turn)] for the visit's non-cancelled order lines, in order."""
    lines = [graph.node(e.dst) for e in graph.out(visit_id, "ordered")]
    return [(line.props["item"], line.props["turn"]) for line in lines if not line.props.get("cancelled")]


def consolidate(graph, visit_id):
    """Idempotent: a visit is only ever learned from once."""
    with graph.lock:
        visit = graph.node(visit_id)
        if visit.props.get("consolidated"):
            return []
        changes = []
        covered = set()
        lines = visit_order_lines(graph, visit_id)
        ordered = {i for i, _ in lines}
        for rec in visit_recommendations(graph, visit_id):
            outcome = rec.props["outcome"]
            target, suggested = rec.props["for_item"], rec.props["item"]
            if not target or outcome not in ("accepted", "rejected"):
                continue
            # Actions over words: a "no thanks" followed by ordering the item anyway is a yes.
            if outcome == "rejected" and suggested in ordered:
                outcome = "accepted"
            delta = ACCEPTED if outcome == "accepted" else REJECTED
            new = graph.reinforce(target, "pairs_with", suggested, delta, episode=visit_id)
            changes.append((target, suggested, outcome, new))
            covered.add((target, suggested))

        # Only what was ordered at or after a dish counts as going "with" it:
        # an aperitif ordered before the steak says nothing about the steak.
        cat = lambda i: graph.node(i).props["category"]
        pairs = {(f, d) for f, ft in lines if cat(f) in ("starter", "main")
                 for d, dt in lines if cat(d) in ("drink", "dessert") and dt >= ft}
        for f, d in sorted(pairs - covered):
            new = graph.reinforce(f, "pairs_with", d, CO_ORDERED, episode=visit_id)
            changes.append((f, d, "co-ordered", new))
        for item in sorted({i for i, _ in lines}):
            changes.append((RESTAURANT, item, "ordered",
                            graph.reinforce(RESTAURANT, "popular", item, ORDERED, episode=visit_id)))
        for e in graph.out(visit_id, "gave_feedback"):
            fb = graph.node(e.dst).props
            if fb.get("item") and fb["sentiment"] in ("positive", "negative"):  # neutral feedback teaches nothing
                delta = LIKED if fb["sentiment"] == "positive" else DISLIKED
                changes.append((RESTAURANT, fb["item"], fb["sentiment"],
                                graph.reinforce(RESTAURANT, "popular", fb["item"], delta, episode=visit_id)))
        graph.set_props(visit_id, consolidated=True)
        return changes


def learned_synapses(graph):
    return sorted(((e.src, e.dst, round(graph.effective_weight(e.src, e.rel, e.dst, LEARNED), 3))
                   for e in graph.edges.values() if e.layer == LEARNED), key=lambda x: (x[0], -x[2]))
