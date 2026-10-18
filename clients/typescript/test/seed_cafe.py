"""Seed the café of neurons/README.md into a brain directory, for the client's end-to-end test.

Facts, constraints and signals are declared in Python before the server starts: the HTTP API has no admin routes yet.

Usage: python3 seed_cafe.py <brain directory>
"""

import sys

from neurons import FACT, declare_constraint, declare_signal, open_brain


def main(directory):
    g = open_brain(directory)
    try:
        for id, type in (("cafe:main", "cafe"), ("cake:carrot", "cake"), ("drink:flat_white", "drink"),
                         ("drink:espresso", "drink"), ("drink:oat_latte", "drink"),
                         ("ingredient:milk", "ingredient"), ("allergen:dairy", "allergen")):
            g.add_node(id, type, FACT)
        g.add_edge("drink:flat_white", "contains", "ingredient:milk", FACT)
        g.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)
        declare_constraint(g, "constraint:allergens", paths=[["contains", "has_allergen"]], record="declares_allergy")
        declare_signal(g, "signal:pairs", on="accepted", relation="pairs_with", delta=0.5)
        declare_signal(g, "signal:declined", on="rejected", relation="pairs_with", delta=-0.3)
        declare_signal(g, "signal:ordered", on="committed", relation="popular", delta=0.1, src="cafe:main")
    finally:
        g.log.close()


if __name__ == "__main__":
    main(sys.argv[1])
