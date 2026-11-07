"""Deterministic seed loader for a single-restaurant virtual-waiter JSON menu.

Loads ``docs/brunchit-waiter-menu.json`` (Brunchit Chueca) into a ``neurons.Graph``,
emitting the SAME FACT node/edge shapes as ``examples.waiter_brain.restaurant.seed`` so that
``safety.py``, ``recommender.py``, ``consolidation.py`` and the stage helpers all work
against it unchanged. Standard library only; no model is ever called.
"""

import json
import logging

from .graph import EPISODIC, FACT
from .restaurant import _seed_tables

log = logging.getLogger(__name__)

# Bump when this loader's emitted shape changes; a brain already seeded at this
# version is left untouched (idempotent).
SEED_VERSION = 1


def _load(path_or_dict):
    if isinstance(path_or_dict, dict):
        return path_or_dict
    with open(path_or_dict, encoding="utf-8") as fh:
        return json.load(fh)


def items_without_allergen_data(path_or_dict):
    """Keys of menu items with no ``ingredients``, no ``direct_allergens`` and no
    ``allergen_free: true`` declaration, in menu order. The allergen guard treats these
    dishes as UNKNOWN: never safe for an allergic table."""
    data = _load(path_or_dict)
    return [key for key, spec in data.get("items", {}).items()
            if not spec.get("ingredients") and not spec.get("direct_allergens")
            and not spec.get("allergen_free")]


def _warn_unknown(data):
    missing = items_without_allergen_data(data)
    if missing:
        log.warning("%d menu item(s) have no ingredient or allergen data; the allergen guard treats them "
                    "as unknown and will not offer them to an allergic table: %s", len(missing), ", ".join(missing))
    return missing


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
    _warn_unknown(data)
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
                           aliases=list(spec.get("aliases", [])),
                           allergen_free=bool(spec.get("allergen_free")))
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


def reseed_from_json(graph, path_or_dict, *, restaurant_id="restaurant:main"):
    """Apply an updated menu to a brain that is already seeded, in place.

    The restaurant can change its menu between shifts. Re-seeding:

    * updates changed FACT props on dishes that still exist (price, description, ...),
      via :meth:`Graph.set_props`, so a price question reflects the new figure at once;
    * leaves the LEARNED layer alone, so pairings guests taught the Brain for surviving
      dishes are preserved (only the FACT priors are touched);
    * retires dishes that are no longer on the menu: a dish with no visit history is
      deleted outright, one referenced by past visits is retired (unlinked from the menu
      and flagged ``retired``) so it no longer produces answers but episodic memory stays
      intact.

    Protected allergen relations are never undone. Returns the set of retired item ids.
    """
    data = _load(path_or_dict)
    _warn_unknown(data)
    items = data.get("items", {})
    pairings = data.get("pairings", {})
    new_ids = {item_id(key) for key in items}
    retired = set()

    with graph.lock:
        # Update / add items (FACT props and FACT pairing priors only).
        for key, spec in items.items():
            iid = item_id(key)
            props = dict(name=spec["name"], category=spec["category"], kind=spec.get("kind"),
                         price=spec["price_eur"], description=spec.get("description", ""),
                         aliases=list(spec.get("aliases", [])),
                         allergen_free=bool(spec.get("allergen_free")))
            if graph.node(iid) is None:
                graph.add_node(iid, "item", FACT, **props)
                graph.add_edge(restaurant_id, "serves", iid, FACT)
                for ing in spec.get("ingredients", []):
                    graph.add_edge(iid, "contains", f"ingredient:{ing}", FACT)
                for a in spec.get("direct_allergens", []):
                    graph.add_edge(iid, "has_allergen", f"allergen:{a}", FACT)
            else:
                graph.set_props(iid, **props)  # changed facts (e.g. a new price) land now

        # Refresh FACT pairing priors for surviving dishes (LEARNED edges are untouched).
        for dish, drinks in pairings.items():
            if dish.startswith("_"):
                continue
            for drink, weight in drinks.items():
                src, dst = item_id(dish), item_id(drink)
                if graph.node(src) is not None and graph.node(dst) is not None:
                    graph.add_edge(src, "pairs_with", dst, FACT, weight=weight)

        # Retire dishes that left the menu.
        for node in list(graph.find(type="item", layer=FACT)):
            if node.id in new_ids:
                continue
            _retire_item(graph, node.id, restaurant_id)
            retired.add(node.id)

    return retired


def _retire_item(graph, iid, restaurant_id):
    """Remove a dish from the menu. Delete it when nothing episodic depends on it;
    otherwise unlink it from the menu and flag it ``retired`` (its history is kept)."""
    incident = graph.out(iid) + graph.inn(iid)
    has_history = any(e.layer == EPISODIC for e in incident)
    if has_history:
        graph.set_props(iid, retired=True)
        if graph.edge(restaurant_id, "serves", iid, FACT) is not None:
            graph.delete_edge(restaurant_id, "serves", iid, FACT)
    else:
        graph.delete_node(iid, cascade=True)
