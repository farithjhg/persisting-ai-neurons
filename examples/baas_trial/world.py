"""Ground truth for the Brain-as-a-Service trial: an e-commerce returns catalogue, the tenant's full handbook (what
its model already knows), a seed FAQ (what is uploaded to the Brain) and customer phrasings."""

import itertools

FIELDS = {"country": ["ES", "FR", "DE"], "category": ["standard", "electronics", "sale"], "condition": ["unused", "opened"]}

# key: (fields it depends on, risk class, grants, source-of-record connector, phrasings, rule)
CATALOGUE = {
    "returns.window_days": (("country", "category"), "medium", False, True,
                            ["how many days do i have to return this", "what is the return window"],
                            lambda c: 15 if c["category"] == "electronics" else 14 if c["category"] == "sale" else
                            (14 if c["country"] == "DE" else 30)),
    "returns.free_label": (("country",), "low", False, False,
                           ["is the return label free", "do i pay for return shipping"],
                           lambda c: c["country"] != "DE"),
    "returns.refund_method": (("category",), "medium", True, True,
                              ["how will i be refunded", "do i get my money back or store credit"],
                              lambda c: "store_credit" if c["category"] == "sale" else "original_payment"),
    "returns.opened_accepted": (("category",), "medium", True, True,
                                ["can i return an opened item", "do you accept opened returns"],
                                lambda c: c["category"] == "standard"),
    "returns.restocking_fee_pct": (("category", "condition"), "medium", True, True,
                                   ["is there a restocking fee", "what fee do you charge on returns"],
                                   lambda c: 15 if c["category"] == "electronics" and c["condition"] == "opened" else 0),
    "shipping.delivery_days": (("country",), "low", False, False,
                               ["how long does delivery take", "when will my order arrive"],
                               lambda c: {"ES": 2, "FR": 3, "DE": 4}[c["country"]]),
    "shipping.express_available": (("country",), "low", False, False,
                                   ["do you offer express shipping", "can i get next day delivery"],
                                   lambda c: c["country"] != "DE"),
    "exchange.allowed": (("category",), "low", False, False,
                         ["can i exchange instead of returning", "can i swap it for another size"],
                         lambda c: c["category"] != "sale"),
    "warranty.years": (("category",), "medium", False, False,
                       ["how long is the warranty", "what warranty do i get"],
                       lambda c: 3 if c["category"] == "electronics" else 2),
    "refund.processing_days": (("country",), "low", False, False,
                               ["how long until i get my refund", "when is the refund processed"],
                               lambda c: {"ES": 5, "FR": 7, "DE": 10}[c["country"]]),
    "gift.receipt_accepted": (("category",), "low", False, False,
                              ["can i return a gift with a gift receipt", "do you accept gift receipts"],
                              lambda c: c["category"] != "sale"),
    "support.phone_hours": (("country",), "low", False, False,
                            ["what are your phone support hours", "when can i call support"],
                            lambda c: {"ES": "09:00-18:00", "FR": "09:00-17:00", "DE": "08:00-16:00"}[c["country"]]),
}

UNRECOGNISED = ["hi, quick question before i decide, {q}?", "my friend said something odd... {q}??"]

HANDBOOK = """Acme Store customer-service handbook (complete, authoritative).
- Return window in days: standard items 30 days in ES and FR, 14 days in DE; electronics 15 days everywhere; sale items 14 days everywhere.
- Return label: free in ES and FR; customers in DE pay return shipping (free_label false).
- Refund method: sale items are refunded as store_credit; all other categories to original_payment.
- Opened items: accepted only for standard items; electronics and sale items must be unused.
- Restocking fee percent: 15 for opened electronics; 0 otherwise.
- Delivery days: ES 2, FR 3, DE 4.
- Express shipping: available in ES and FR, not in DE.
- Exchanges: allowed for standard and electronics, not for sale items.
- Warranty years: electronics 3, all other categories 2.
- Refund processing days after the return arrives: ES 5, FR 7, DE 10.
- Gift receipts: accepted for standard and electronics, not for sale items.
- Phone support hours: ES 09:00-18:00, FR 09:00-17:00, DE 08:00-16:00."""

SEED_ROWS = [
    ("returns.window_days", {"country": "ES", "category": "standard"}, 30),
    ("returns.window_days", {"country": "FR", "category": "standard"}, 30),
    ("shipping.delivery_days", {"country": "ES"}, 2),
    ("shipping.delivery_days", {"country": "FR"}, 3),
    ("returns.free_label", {"country": "ES"}, True),
    ("returns.refund_method", {"category": "sale"}, "store_credit"),
]


def _cell(value):
    return "true" if value is True else "false" if value is False else str(value)


SEED_DOCUMENT = "# Acme Store FAQ\n\n| Key | Applies when | Answer |\n|---|---|---|\n" + "".join(
    f"| {key} | {'; '.join(f'{field}={value}' for field, value in when.items())} | {_cell(answer)} |\n"
    for key, when, answer in SEED_ROWS)


def truth(key, context):
    return CATALOGUE[key][5](context)


def claims():
    """Every condition-scoped claim of the catalogue: (key, frozen conditions)."""
    out = []
    for key, (fields, *_rest) in CATALOGUE.items():
        for values in itertools.product(*(FIELDS[field] for field in fields)):
            out.append((key, tuple(zip(fields, values))))
    return out


def resolve_key(text):
    """Deterministic pattern resolution, as option R+ (no embeddings)."""
    normalised = " ".join(text.lower().strip().rstrip("?.!").split())
    for key, entry in CATALOGUE.items():
        if normalised in entry[4]:
            return key
    return None


def parse_seed(document):
    """Rule-based second extractor used by the E1 fidelity check."""
    rows = []
    for line in document.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[0] not in CATALOGUE:
            continue
        when = dict(part.split("=", 1) for part in cells[1].split("; ") if "=" in part)
        rows.append((cells[0], when, cells[2], line.strip()))
    return rows
