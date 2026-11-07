"""Allergen guard. Answers come ONLY from FACT-layer traversals
(item -contains-> ingredient -has_allergen-> allergen, or item -has_allergen-> allergen).
Learned weights are never consulted here.

Missing data fails closed. A dish with no ingredients, no direct allergens and no
explicit ``allergen_free`` declaration is UNKNOWN: it conflicts with every allergy
asked about (source :data:`UNKNOWN_SOURCE`), so it is never offered, served or called
safe for an allergic table. Only the restaurant's ``allergen_free`` declaration makes an
ingredient-less dish (water, a soft drink) safe."""

UNKNOWN_SOURCE = "no ingredient information"


def has_allergen_data(graph, item_id):
    """True when the menu says something about the dish's allergens: an ingredient, a
    direct allergen, or an explicit ``allergen_free`` declaration."""
    node = graph.node(item_id)
    if node is None:
        return False
    if node.props.get("allergen_free"):
        return True
    return bool(graph.out(item_id, "contains")) or bool(graph.out(item_id, "has_allergen"))


def is_unknown(found):
    """True when a :func:`conflicts` result comes only from missing data."""
    return bool(found) and all(src == [UNKNOWN_SOURCE] for src in found.values())


def allergens_of(graph, item_id):
    """{allergen_id: [source ingredient names, or 'itself']}"""
    found = {}
    for path in graph.paths(item_id, ["contains", "has_allergen"]):
        _, ing, allergen = path
        found.setdefault(allergen, []).append(graph.node(ing).props["name"])
    for path in graph.paths(item_id, ["has_allergen"]):
        found.setdefault(path[1], []).append("itself")
    return found


def conflicts(graph, item_id, allergen_ids):
    """Allergens from ``allergen_ids`` present in the item, with their sources. For a dish
    with no allergen data every allergen in ``allergen_ids`` conflicts, with the source
    :data:`UNKNOWN_SOURCE`: unknown is never safe."""
    if allergen_ids and not has_allergen_data(graph, item_id):
        return {a: [UNKNOWN_SOURCE] for a in allergen_ids}
    present = allergens_of(graph, item_id)
    return {a: present[a] for a in allergen_ids if a in present}


def is_safe(graph, item_id, allergen_ids):
    return not conflicts(graph, item_id, allergen_ids)


def allergen_name(graph, allergen_id):
    return graph.node(allergen_id).props["name"]


def allergy_label(graph, allergen_id):
    return graph.node(allergen_id).props.get("label", allergen_name(graph, allergen_id))
