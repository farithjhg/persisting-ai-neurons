"""Curated restaurant knowledge (FACT layer): menu, ingredients, allergens,
sommelier pairings and the service flow. This is entered by the restaurant,
never learned from conversations."""

import secrets

from neurons.episodes import COUNTER, declare_constraint, declare_signal

from .consolidation import ACCEPTED, REJECTED
from .graph import EPISODIC, FACT

RESTAURANT_ID = "restaurant:main"

# Bump when the curated knowledge changes shape, and add an upgrade step below:
# brains already on disk were seeded with an older version.
KNOWLEDGE_VERSION = 5

# The same guard and the same lessons, declared for the episode API (HTTP, MCP, TypeScript), which knows nothing about
# restaurants: an agent that records an "allergy" mentioning allergen neurons gets the same vetoes the waiter applies,
# and a pairing it suggests and gets accepted or rejected teaches what the waiter's own consolidation would.
ALLERGY_RECORD = "allergy"
ALLERGEN_CONSTRAINT = "constraint:allergens"
PAIRING_SIGNALS = {"signal:pairing-accepted": ("accepted", ACCEPTED), "signal:pairing-rejected": ("rejected", REJECTED)}

TABLES = range(1, 13)  # each table has a QR code holding an unguessable token

ALLERGENS = {
    "gluten": ["gluten", "wheat", "celiac", "coeliac"],
    "shellfish": ["shellfish", "crustacean", "crustaceans"],
    "nuts": ["nut", "nuts", "tree nut"],
    "dairy": ["dairy", "milk", "lactose"],
    "fish": ["fish"],
    "egg": ["egg", "eggs"],
    "sulphites": ["sulphite", "sulphites", "sulfite", "sulfites"],
}

# How the allergy is said: "a nut allergy", not "a nuts allergy".
ALLERGY_LABELS = {"nuts": "nut", "sulphites": "sulphite"}

INGREDIENTS = {
    "shrimp": ["shellfish"], "garlic": [], "butter": ["dairy"], "olive oil": [],
    "pear": [], "walnut": ["nuts"], "gorgonzola": ["dairy"], "beef": [], "potato": [],
    "arborio rice": [], "mushroom": [], "parmesan": ["dairy"], "salmon": ["fish"],
    "lemon": [], "asparagus": [], "chocolate": ["dairy"], "flour": ["gluten"],
    "egg": ["egg"], "sugar": [],
}

# id: (name, category, kind, price, description, ingredients, direct allergens, aliases)
ITEMS = {
    "garlic-prawns": ("Garlic Prawns", "starter", None, 9.50,
                      "Sizzling prawns in garlic butter with a touch of chili.",
                      ["shrimp", "garlic", "butter", "olive oil"], [], ["prawns", "garlic prawns"]),
    "pear-walnut-salad": ("Pear & Walnut Salad", "starter", None, 8.00,
                          "Crisp pear, toasted walnuts and creamy gorgonzola.",
                          ["pear", "walnut", "gorgonzola"], [], ["salad", "pear salad", "walnut salad"]),
    "ribeye-steak": ("Ribeye Steak", "main", None, 24.00,
                     "300g grass-fed ribeye with roast potatoes and herb butter.",
                     ["beef", "potato", "butter"], [], ["ribeye", "steak", "ribeye steak"]),
    "mushroom-risotto": ("Mushroom Risotto", "main", None, 16.50,
                         "Creamy arborio rice with wild mushrooms and parmesan.",
                         ["arborio rice", "mushroom", "parmesan", "butter"], [], ["risotto", "mushroom risotto"]),
    "grilled-salmon": ("Grilled Salmon", "main", None, 19.00,
                       "Salmon fillet with lemon and grilled asparagus.",
                       ["salmon", "lemon", "asparagus"], [], ["salmon", "grilled salmon"]),
    "chocolate-brownie": ("Chocolate Brownie", "dessert", None, 7.00,
                          "Warm chocolate brownie with walnuts.",
                          ["chocolate", "flour", "egg", "walnut", "butter"], [], ["brownie", "chocolate brownie"]),
    "lemon-sorbet": ("Lemon Sorbet", "dessert", None, 5.50,
                     "Refreshing house-made lemon sorbet.",
                     ["lemon", "sugar"], [], ["sorbet", "lemon sorbet"]),
    "malbec": ("Malbec (glass)", "drink", "wine", 6.50, "Bold Argentinian red with dark fruit.",
               [], ["sulphites"], ["malbec"]),
    "rioja": ("Rioja Reserva (glass)", "drink", "wine", 6.00, "Spanish red, oak-aged, vanilla and cherry.",
              [], ["sulphites"], ["rioja"]),
    "albarino": ("Albarino (glass)", "drink", "wine", 6.00, "Fresh Galician white with citrus notes.",
                 [], ["sulphites"], ["albarino"]),
    "cava": ("Cava (glass)", "drink", "wine", 5.50, "Dry Spanish sparkling wine.",
             [], ["sulphites"], ["cava"]),
    "estrella": ("Estrella Lager", "drink", "beer", 4.00, "Crisp Mediterranean lager.",
                 [], ["gluten"], ["estrella", "lager"]),
    "ipa": ("House IPA", "drink", "beer", 5.00, "Hoppy, citrusy India Pale Ale.",
            [], ["gluten"], ["ipa"]),
    "sparkling-water": ("Sparkling Water", "drink", "soft", 2.50, "Chilled sparkling mineral water.",
                        [], [], ["sparkling water", "water"]),
    "cola": ("Cola", "drink", "soft", 2.80, "Classic cola.", [], [], ["cola", "coke"]),
}

# Dishes the restaurant declares free of the major allergens although they list no
# ingredients. Any other ingredient-less dish is UNKNOWN to the allergen guard, never safe.
ALLERGEN_FREE = frozenset({"sparkling-water", "cola"})

# Sommelier priors: dish -> {drink: strength}. Learning adjusts on top of these.
PAIRINGS = {
    "ribeye-steak": {"malbec": 1.0, "rioja": 0.8, "ipa": 0.6},
    "mushroom-risotto": {"albarino": 0.7, "rioja": 0.6, "estrella": 0.4},
    "grilled-salmon": {"albarino": 1.0, "cava": 0.7, "estrella": 0.5},
    "garlic-prawns": {"albarino": 0.9, "cava": 0.8, "estrella": 0.6},
    "pear-walnut-salad": {"cava": 0.6, "albarino": 0.5},
}

# Service flow (procedural knowledge): stage -> (category served, prompt)
STAGES = [
    ("GREETING", None, "Good evening and welcome!"),
    ("ALLERGIES", None, "Before we start, does anyone at the table have any food allergies or intolerances?"),
    ("DRINKS", "drink", "What can I get you to drink?"),
    ("STARTERS", "starter", "Would you like a starter to begin with?"),
    ("MAINS", "main", "What would you like for your main course?"),
    ("DESSERT", "dessert", "Can I tempt you with a dessert?"),
    ("BILL", None, "Can I get you anything else, or shall I bring the bill?"),
    ("PAID", None, "Thank you for dining with us. Have a lovely evening!"),
]


def item_id(key):
    return f"item:{key}"


def seed(graph):
    """Load the curated knowledge once, or upgrade an older brain. Idempotent."""
    restaurant = graph.node(RESTAURANT_ID)
    if restaurant:
        upgraded = _upgrade(graph, restaurant.props.get("version", 1))
        reserve_visit_ids(graph, restaurant.props.get("visits_opened", 0))
        return upgraded
    with graph.lock:
        graph.add_node(RESTAURANT_ID, "restaurant", FACT, name="La Neurona", version=KNOWLEDGE_VERSION)
        for key, aliases in ALLERGENS.items():
            graph.add_node(f"allergen:{key}", "allergen", FACT, name=key, aliases=aliases,
                           label=ALLERGY_LABELS.get(key, key))
        for name, allergens in INGREDIENTS.items():
            ing = f"ingredient:{name}"
            graph.add_node(ing, "ingredient", FACT, name=name)
            for a in allergens:
                graph.add_edge(ing, "has_allergen", f"allergen:{a}", FACT)
        for key, (name, cat, kind, price, desc, ings, direct, aliases) in ITEMS.items():
            iid = item_id(key)
            graph.add_node(iid, "item", FACT, name=name, category=cat, kind=kind,
                           price=price, description=desc, aliases=aliases,
                           **({"allergen_free": True} if key in ALLERGEN_FREE else {}))
            graph.add_edge(RESTAURANT_ID, "serves", iid, FACT)
            for ing in ings:
                graph.add_edge(iid, "contains", f"ingredient:{ing}", FACT)
            for a in direct:
                graph.add_edge(iid, "has_allergen", f"allergen:{a}", FACT)
        for dish, drinks in PAIRINGS.items():
            for drink, w in drinks.items():
                graph.add_edge(item_id(dish), "pairs_with", item_id(drink), FACT, weight=w)
        for i, (stage, cat, prompt) in enumerate(STAGES):
            graph.add_node(f"stage:{stage}", "stage", FACT, name=stage, category=cat,
                           prompt=prompt, order=i)
            if i:
                graph.add_edge(f"stage:{STAGES[i - 1][0]}", "next", f"stage:{stage}", FACT)
        _seed_tables(graph)
        _declare_episode_rules(graph)
    return True


def reserve_visit_ids(graph, upto):
    """Keep the episode API from issuing ``visit:`` ids up to ``upto``: the waiter has issued them, and an archived
    visit is no longer in the graph to block its id. Both number visits from this one counter (``EpisodeBrain`` reads
    ``next``; the waiter reads it back in ``open_visit``), so neither reuses an id the other ever issued."""
    with graph.lock:
        counter = graph.node(COUNTER)
        if counter is None:
            if upto:
                graph.add_node(COUNTER, "episode_counter", EPISODIC, next={"visit": upto + 1}, opened=0)
        elif (counter.type, counter.layer) == ("episode_counter", EPISODIC):
            if counter.props["next"].get("visit", 1) <= upto:
                graph.set_props(COUNTER, next=dict(counter.props["next"], visit=upto + 1))


def api_visit_ids(graph):
    """How many ``visit:`` ids the episode API has issued (or reserved)."""
    counter = graph.node(COUNTER)
    if counter is None or (counter.type, counter.layer) != ("episode_counter", EPISODIC):
        return 0
    return counter.props["next"].get("visit", 1) - 1


def _declare_episode_rules(graph):
    """FACT-layer rules for the episode API: the allergen guard of ``safety.allergens_of`` and the pairing lessons
    of ``consolidation``. Redeclaring replaces them, so this is idempotent."""
    declare_constraint(graph, ALLERGEN_CONSTRAINT, paths=[["contains", "has_allergen"], ["has_allergen"]],
                       record=ALLERGY_RECORD, owner="usecase:waiter", on_fail="refuse")
    for sid, (on, delta) in PAIRING_SIGNALS.items():
        declare_signal(graph, sid, on, "pairs_with", delta)


def _seed_tables(graph):
    for n in TABLES:
        tid = f"table:{n}"
        if not graph.node(tid):
            graph.add_node(tid, "table", FACT, number=str(n), token=secrets.token_urlsafe(9))
            graph.add_edge(RESTAURANT_ID, "has_table", tid, FACT)


def table_by_token(graph, token):
    for t in graph.find(type="table"):
        if secrets.compare_digest(t.props["token"], token):
            return t
    return None


def table_by_number(graph, number):
    return graph.node(f"table:{number}")


def qr_payload(graph, number, base_url="http://127.0.0.1:8000"):
    """What the QR code printed on the table encodes: a link that seats you at that table."""
    return f"{base_url.rstrip('/')}/t/{table_by_number(graph, number).props['token']}"


def stage_order(graph):
    """Service flow read back from the graph (not from the constants above)."""
    stages = sorted(graph.find(type="stage"), key=lambda n: n.props["order"])
    return [s.props["name"] for s in stages]


def stage_for_category(graph, category):
    for s in graph.find(type="stage"):
        if s.props["category"] == category:
            return s.props["name"]
    return None


def stage_prompt(graph, stage):
    return graph.node(f"stage:{stage}").props["prompt"]


def menu_items(graph, category=None, kind=None):
    items = [e.dst for e in graph.out(RESTAURANT_ID, "serves")]
    nodes = [graph.node(i) for i in items]
    return [n for n in nodes
            if (category is None or n.props["category"] == category)
            and (kind is None or n.props["kind"] == kind)]


def _upgrade(graph, version):
    if version >= KNOWLEDGE_VERSION:
        return False
    with graph.lock:
        if version < 2:  # v2: the waiter asks about allergies right after greeting
            for i, (stage, cat, prompt) in enumerate(STAGES):
                sid = f"stage:{stage}"
                if graph.node(sid):
                    graph.set_props(sid, order=i, prompt=prompt)
                else:
                    graph.add_node(sid, "stage", FACT, name=stage, category=cat, prompt=prompt, order=i)
            graph.add_edge("stage:GREETING", "next", "stage:DRINKS", FACT, active=False)
            graph.add_edge("stage:GREETING", "next", "stage:ALLERGIES", FACT)
            graph.add_edge("stage:ALLERGIES", "next", "stage:DRINKS", FACT)
        if version < 3:  # v3: tables with QR codes
            _seed_tables(graph)
        if version < 4:  # v4: an ingredient-less dish is UNKNOWN unless declared allergen-free
            for key in ALLERGEN_FREE:
                if graph.node(item_id(key)):
                    graph.set_props(item_id(key), allergen_free=True)
        if version < 5:  # v5: the allergen guard and pairing lessons, declared for the episode API
            _declare_episode_rules(graph)
        graph.set_props(RESTAURANT_ID, version=KNOWLEDGE_VERSION)
    return True
