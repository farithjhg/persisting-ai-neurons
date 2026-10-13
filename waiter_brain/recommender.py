"""Recommendations: candidates come from FACTS, are filtered by the allergen
guard, and are ranked by sommelier prior (FACT) + experience (LEARNED)."""

from dataclasses import dataclass

from .graph import FACT, LEARNED
from .restaurant import RESTAURANT_ID, menu_items
from .safety import is_safe


@dataclass
class Suggestion:
    item: str
    score: float
    prior: float
    learned: float


def rank(graph, target=None, category="drink", kind=None, allergens=(), exclude=()):
    candidates = [n.id for n in menu_items(graph, category=category, kind=kind)
                  if n.id not in exclude and n.id != target and is_safe(graph, n.id, allergens)]
    out = []
    for c in candidates:
        if target:
            prior = graph.effective_weight(target, "pairs_with", c, FACT)
            learned = graph.effective_weight(target, "pairs_with", c, LEARNED)
        else:  # no dish to pair with: how popular it is, and how often it was chosen with other dishes
            prior = 0.0
            learned = graph.effective_weight(RESTAURANT_ID, "popular", c, LEARNED) + sum(
                graph.effective_weight(e.src, "pairs_with", c, LEARNED) for e in graph.inn(c, "pairs_with", LEARNED))
        out.append(Suggestion(c, round(prior + learned, 4), round(prior, 4), round(learned, 4)))
    return sorted(out, key=lambda s: (-s.score, s.item))
