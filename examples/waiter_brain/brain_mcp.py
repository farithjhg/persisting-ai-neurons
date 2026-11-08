"""MCP server for the waiter's brain: ``neurons.mcp`` over a brain seeded with the restaurant's curated knowledge.

    python -m examples.waiter_brain.brain_mcp --brain ./brain [--enable-admin]

Before serving, ``--brain`` gets ``restaurant.seed``: the menu, ingredients, allergens and sommelier pairings, the
allergen guard as ``constraint:allergens`` and the pairing lessons as ``signal:pairing-accepted`` / ``-rejected``.
Seeding is idempotent and upgrades an older brain, so an empty directory and a brain the waiter already trained both
work, and an agent needs no admin tools to suggest, be vetoed and learn. Record the table's allergies as an episode
record of kind ``allergy`` whose ``mentions`` are allergen ids (``allergen:nuts``). ``--url`` serves a remote brain
unchanged: it is seeded by whoever runs that server.
"""

from neurons.mcp import main as _main

from .restaurant import seed


def main(argv=None):
    _main(argv, prepare=seed, prog="python -m examples.waiter_brain.brain_mcp", description=(__doc__ or "").split("\n\n")[0])


if __name__ == "__main__":
    main()
