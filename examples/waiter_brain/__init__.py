"""Virtual waiter: an EXAMPLE use case of the ``neurons`` brain, with its own simulator. It is not the brain.

The restaurant's rules (menu, allergen guard, service stages, intents) live here, outside the core: the brain
service hosts talk to is ``neurons.server`` with the generic consult API, and it never imports this package. A real
host (ai-waiter-pro) keeps these rules in its own code.

Importing this package loads the brain only. ``Waiter``, ``Reply`` and ``VisitClosed`` stay importable from here for
compatibility, but they are loaded on first use, so that neither the brain nor its shims ever pull the use case in.
"""

from importlib import import_module as _import_module

from neurons.graph import EPISODIC, FACT, LEARNED, Graph
from neurons.store import open_brain

__all__ = ["Graph", "open_brain", "Waiter", "Reply", "VisitClosed", "FACT", "EPISODIC", "LEARNED"]

_LAZY = {"Waiter": "waiter", "Reply": "waiter", "VisitClosed": "waiter"}


def __getattr__(name):
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(_import_module(f".{module}", __name__), name)


def __dir__():
    return sorted(set(globals()) | set(__all__))
