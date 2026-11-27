"""neurons: a persistent knowledge-graph brain.

Neurons (nodes) and synapses (typed, weighted edges) in three layers: FACT (curated, never learned), EPISODIC
(what happened in one episode) and LEARNED (experience across episodes, reinforced and decaying). Every change is
written to an append-only event log before it is applied; a snapshot plus the later events rebuild the same brain
after a restart; cold storage keeps episodes out of active memory. Masking removes card numbers, phone numbers and
email addresses before anything is understood or stored.

A use case declares its constraints and learning signals as data and works through episodes (``EpisodeBrain``):
open, record, suggest, commit, close; the brain vetoes what a constraint forbids and learns once from each outcome.
The same API, and an admin API to declare facts, constraints and signals, are served over HTTP by ``neurons.server``.

A host with its own model consults the brain before each model call and teaches it the answers (``ConsultBrain``:
recall, learn, rank, feedback, observe, sessions), so the same question costs no model call the next time.

Standard library only. The brain knows nothing about any use case: those live with the host, or under ``examples/``.
See ``neurons/README.md`` for installing, the API and the stability policy.
"""

__version__ = "0.3.0"

from .episodes import (AlreadySettled, EpisodeBrain, EpisodeClosed, Vetoed, constraints, declare_constraint,
                       declare_signal, signals)
from .graph import EPISODIC, FACT, LAYERS, LEARNED, LEARNED_MAX, LEARNED_MIN, Graph, ProtectedError, ReferencedError, edge_key
from .privacy import mask
from .query import query_graph
from .knowledge import KnowledgeBrain, KnowledgeError
from .consult import ConsultBrain, ConsultError
from .trust import TrustBrain, TrustError
from . import hygiene
from .store import (BrainLockedError, ColdStorage, CorruptLogError, CorruptSnapshotError, LogBrokenError, ReadOnlyError,
                    compact, export_brain, import_brain, inspect, open_brain, read_export, repair, verify)

__all__ = ["Graph", "open_brain", "compact", "ColdStorage", "mask", "edge_key", "ProtectedError", "ReferencedError",
           "FACT", "EPISODIC", "LEARNED", "LAYERS", "LEARNED_MIN", "LEARNED_MAX",
           "EpisodeBrain", "Vetoed", "EpisodeClosed", "AlreadySettled", "declare_constraint", "declare_signal",
           "constraints", "signals", "query_graph", "KnowledgeBrain", "KnowledgeError", "ConsultBrain", "ConsultError", "TrustBrain", "TrustError",
           "CorruptLogError", "BrainLockedError", "LogBrokenError", "ReadOnlyError", "CorruptSnapshotError", "inspect", "repair", "verify",
           "export_brain", "import_brain", "read_export", "hygiene", "__version__"]
