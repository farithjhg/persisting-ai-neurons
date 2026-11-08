"""Build ``examples/packs/restaurant.json``, the restaurant domain pack, from the Brunchit menu
(``docs/brunchit-waiter-menu.json``).

Everything restaurant-specific the virtual waiter used to hold in code is data here:
- the menu, its ingredients and allergens as facts and synapses;
- the sommelier's pairings as declared ``pairs_with`` weights;
- the allergen rule twice:
  - as an episode constraint (a dish reaching a declared allergy by ``has_allergen`` or ``contains -> has_allergen``
    is vetoed);
  - as a consult catalogue rule, where a dish with no allergen data is ``unknown``, never allowed;
- the consult learn policy: allergen-topic turns are never learned, no learned answer may name an allergen, and none
  may make an allergen claim (the waiter's claim patterns, as data).

Run ``python -m examples.packs.build_restaurant`` after the menu changes, then check the pack with
``python -m neurons.pack check examples/packs/restaurant.json``.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
MENU = os.path.join(ROOT, "docs", "brunchit-waiter-menu.json")
OUT = os.path.join(HERE, "restaurant.json")
VERSION = "brunchit-2026-11-08"

# Spellings the menu's allergen aliases miss (plurals, "celiac" forms), and the words for allergens in general: a
# learned answer naming any of them is refused, so "free from the major allergens" is never learned either.
EXTRA_NAMES = {"allergen:gluten": ["celiac", "celiacs", "coeliacs", "celiacos", "celiacas"],
               "allergen:nuts": ["peanut", "peanuts", "cacahuete", "cacahuetes", "mani", "almendra", "almendras"],
               "allergen:dairy": ["milks", "lacteo", "lacteos", "queso", "nata", "mantequilla"],
               "allergen:shellfish": ["crustacean", "mariscos", "gamba", "gambas"],
               "allergen:soy": ["soya"],
               "allergen:any": ["allergen", "allergens", "allergic", "allergy", "allergies", "alergeno", "alergenos",
                                "alergico", "alergicos", "alergica", "alergicas", "alergia", "alergias", "intolerance",
                                "intolerances", "intolerant", "intolerancia", "intolerancias", "traces", "trazas"]}

# Claims that name no allergen ("it doesn't contain anything to worry about"), ported from the waiter's own filter
# (examples/waiter_brain/answer_memory.py): a learned answer matching one is refused.
CLAIM_PATTERNS = [
    r"\ballergen[- ]?free\b", r"\bfree (?:from|of) (?:the )?(?:major |main |any )?allergens?\b",
    r"\bno (?:contains? )?allergens?\b", r"\bdoes(?:n'?t| not) contain\b", r"\bcontains? no\b",
    r"\bsafe for (?:people with |those with |your |anyone with )?(?:an? )?(?:\w+ )?(?:allerg|intoleran|celiac|coeliac)",
    r"\bsuitable for (?:\w+ )?(?:allerg|intoleran|celiac|coeliac)", r"\b(?:gluten|lactose|dairy|nut|egg)[- ]free\b",
    r"\bsin al[eé]rgenos\b", r"\blibre de\b", r"\bno contiene\b", r"\bno lleva\b",
    r"\bapt[oa] para (?:\w+ )?(?:al[eé]rgic|intoleran|cel[ií]ac)",
    r"\bseguro para (?:\w+ )?(?:al[eé]rgic|intoleran|cel[ií]ac)",
    r"\bsin (?:gluten|lactosa|huevo|frutos secos|cacahuete)\b",
]


def known(spec):
    """The menu says something about the dish's allergens: an ingredient, a direct allergen, or allergen-free."""
    return bool(spec.get("ingredients") or spec.get("direct_allergens") or spec.get("allergen_free"))


def build(menu):
    facts, synapses, items, links, names = [], [], {}, [], {}
    for aid, aliases in menu["allergens"].items():
        ref = f"allergen:{aid}"
        label = menu.get("allergy_labels", {}).get(aid, aid)
        facts.append({"id": ref, "type": "allergen", "props": {"name": aid, "label": label, "aliases": aliases}})
        names[ref] = [aid] + [a for a in aliases if a != aid]
    for ing, allergens in menu["ingredients"].items():
        ref = f"ingredient:{ing}"
        facts.append({"id": ref, "type": "ingredient", "props": {"name": ing.replace("-", " ")}})
        for a in allergens:
            synapses.append({"src": ref, "rel": "has_allergen", "dst": f"allergen:{a}"})
            links.append([ref, "has_allergen", f"allergen:{a}"])
    for key, spec in menu["items"].items():
        ref = f"item:{key}"
        kind = "drink" if spec.get("category") == "drink" else "dish"
        props = {"name": spec["name"], "aliases": spec.get("aliases", []), "category": spec.get("category"),
                 "price": spec.get("price_eur"), "description": spec.get("description"),
                 "allergen_free": bool(spec.get("allergen_free"))}
        facts.append({"id": ref, "type": kind, "props": {k: v for k, v in props.items() if v is not None}})
        items[ref] = {"group": spec.get("category") or kind, "known": known(spec)}
        names[ref] = [spec["name"]] + [a for a in spec.get("aliases", []) if a != spec["name"]]
        for ing in spec.get("ingredients", []):
            synapses.append({"src": ref, "rel": "contains", "dst": f"ingredient:{ing}"})
            links.append([ref, "contains", f"ingredient:{ing}"])
        for a in spec.get("direct_allergens", []):
            synapses.append({"src": ref, "rel": "has_allergen", "dst": f"allergen:{a}"})
            links.append([ref, "has_allergen", f"allergen:{a}"])
    for dish, drinks in menu.get("pairings", {}).items():
        if dish.startswith("_"):
            continue
        for drink, weight in drinks.items():
            synapses.append({"src": f"item:{dish}", "rel": "pairs_with", "dst": f"item:{drink}", "weight": weight})
    for ref, extra in EXTRA_NAMES.items():
        names[ref] = names.get(ref, []) + [n for n in extra if n not in names.get(ref, [])]
    paths = [["has_allergen"], ["contains", "has_allergen"]]
    return {
        "schema": "neurons.pack/1",
        "id": "restaurant",
        "version": VERSION,
        "description": "Brunchit Chueca: menu, allergens, sommelier pairings and the allergen rule. Allergen data "
                       "is safety-critical and must be reviewed by the restaurant before production.",
        "facts": facts,
        "synapses": synapses,
        "constraints": [{"id": "constraint:allergens", "shape": "path", "expect": "absent", "paths": paths,
                         "record": "declares_allergy", "engine": "constraint/v1"}],
        "signals": [{"id": "signal:accepted", "on": "accepted", "relation": "pairs_with", "delta": 0.2},
                    {"id": "signal:rejected", "on": "rejected", "relation": "pairs_with", "delta": -0.1}],
        "catalogues": {"menu": {"items": items, "links": links, "names": names,
                                "rules": [{"name": "allergens", "paths": paths, "unknown": "unsafe"}]}},
        "learn_policy": {"never_labels": ["topic:allergen"], "refuse_answers_mentioning": {"menu": ["allergen"]},
                         "refuse_answers_matching": CLAIM_PATTERNS,
                         "check_answers": "menu", "max_wrong_upper": 0.02, "audit_floor": 0.05},
    }


def main():
    with open(MENU, encoding="utf-8") as fh:
        pack = build(json.load(fh))
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(pack, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print(f"wrote {OUT}: {len(pack['facts'])} facts, {len(pack['synapses'])} synapses")
    return 0


if __name__ == "__main__":
    sys.exit(main())
