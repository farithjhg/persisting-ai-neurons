"""Deterministic seed loader for a single-restaurant virtual-waiter JSON menu.

Loads ``docs/brunchit-waiter-menu.json`` (Brunchit Chueca) into a ``neurons.Graph``,
emitting the SAME FACT node/edge shapes as ``waiter_brain.restaurant.seed`` so that
``safety.py``, ``recommender.py``, ``consolidation.py`` and the stage helpers all work
against it unchanged. Standard library only; no model is ever called.
"""

import json

from .graph import FACT
from .restaurant import _seed_tables

# Bump when this loader's emitted shape changes; a brain already seeded at this
# version is left untouched (idempotent).
SEED_VERSION = 1


def _load(path_or_dict):
    if isinstance(path_or_dict, dict):
        return path_or_dict
    with open(path_or_dict, encoding="utf-8") as fh:
        return json.load(fh)


def item_id(key):
    return f"item:{key}"


def seed_from_json(graph, path_or_dict, *, restaurant_id="restaurant:main"):
    """Load a Brunchit-style menu JSON into ``graph`` as FACT knowledge. Idempotent.

    ``path_or_dict`` is either the parsed dict or a filesystem path to the JSON.
    Returns True when the graph was seeded, False if it already held the restaurant
    node at the same seed version (no-op).
    """
    existing = graph.node(restaurant_id)
    if existing and existing.props.get("version") == SEED_VERSION:
        return False

    data = _load(path_or_dict)
    restaurant = data["restaurant"]
    allergens = data.get("allergens", {})
    allergy_labels = data.get("allergy_labels", {})
    ingredients = data.get("ingredients", {})
    items = data.get("items", {})
    pairings = data.get("pairings", {})
    service_flow = data.get("service_flow", [])

    with graph.lock:
        graph.add_node(restaurant_id, "restaurant", FACT,
                       name=restaurant["name"], version=SEED_VERSION)

        for key, aliases in allergens.items():
            graph.add_node(f"allergen:{key}", "allergen", FACT, name=key,
                           aliases=list(aliases), label=allergy_labels.get(key, key))

        for name, allergen_keys in ingredients.items():
            ing = f"ingredient:{name}"
            graph.add_node(ing, "ingredient", FACT, name=name)
            for a in allergen_keys:
                graph.add_edge(ing, "has_allergen", f"allergen:{a}", FACT)

        for key, spec in items.items():
            iid = item_id(key)
            graph.add_node(iid, "item", FACT, name=spec["name"],
                           category=spec["category"], kind=spec.get("kind"),
                           price=spec["price_eur"], description=spec.get("description", ""),
                           aliases=list(spec.get("aliases", [])))
            graph.add_edge(restaurant_id, "serves", iid, FACT)
            for ing in spec.get("ingredients", []):
                graph.add_edge(iid, "contains", f"ingredient:{ing}", FACT)
            for a in spec.get("direct_allergens", []):
                graph.add_edge(iid, "has_allergen", f"allergen:{a}", FACT)

        for dish, drinks in pairings.items():
            if dish.startswith("_"):
                continue
            for drink, weight in drinks.items():
                graph.add_edge(item_id(dish), "pairs_with", item_id(drink), FACT, weight=weight)

        for order, (stage, category, prompt) in enumerate(service_flow):
            sid = f"stage:{stage}"
            graph.add_node(sid, "stage", FACT, name=stage, category=category,
                           prompt=prompt, order=order)
            if order:
                prev = service_flow[order - 1][0]
                graph.add_edge(f"stage:{prev}", "next", sid, FACT)

        _seed_tables(graph)

    return True
