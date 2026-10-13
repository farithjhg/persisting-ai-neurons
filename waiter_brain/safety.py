"""Allergen guard. Answers come ONLY from FACT-layer traversals
(item -contains-> ingredient -has_allergen-> allergen, or item -has_allergen-> allergen).
Learned weights are never consulted here."""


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
    """Allergens from ``allergen_ids`` present in the item, with their sources."""
    present = allergens_of(graph, item_id)
    return {a: present[a] for a in allergen_ids if a in present}


def is_safe(graph, item_id, allergen_ids):
    return not conflicts(graph, item_id, allergen_ids)


def allergen_name(graph, allergen_id):
    return graph.node(allergen_id).props["name"]


def allergy_label(graph, allergen_id):
    return graph.node(allergen_id).props.get("label", allergen_name(graph, allergen_id))
