# Goal

Make the brain importable and testable without the waiter (a `neurons` package with brain-only tests), and design
the two pieces that turn it into a brain server, the episode API and the resolution memory, without changing any
waiter behaviour.

This is the first task of the brain-server work. It carries out changes 1 and 2 of `docs/BRAIN_INDEPENDENCE.md`
(brain tests on a fake domain; split the package) and adds the design that review left unplanned: how another
system talks to the brain (episode API) and how the brain learns from the way requests were solved (resolution
memory). The design is a document plus an ADR; its implementation is a later task.

Jira: no ACTO ticket

## Scope

May change:
- `neurons/` (new): `__init__.py`, `graph.py`, `store.py`, `privacy.py`, moved from `waiter_brain/` as they are
  (wording in docstrings and messages may lose restaurant terms; behaviour may not change).
- `pyproject.toml` (new): the `neurons` package installable on its own, standard library only.
- `waiter_brain/__init__.py` (stops importing the waiter), `waiter_brain/graph.py`, `waiter_brain/store.py`,
  `waiter_brain/privacy.py` (become re-export shims).
- `tests/brain/` (new) and `tests/helpers.py` (import lines only).
- `docs/BRAIN_SERVER_DESIGN.md` (new), `docs/adr/0001-episode-api-contract.md` (new), `README.md` (links and the
  project layout), `.harness/`.

Must not change:
- Every other module in `waiter_brain/`, `simulate.py`, `demo.py`, `requirements.txt`.
- Any existing test's assertions; every pre-existing test keeps its name and passes.
- On-disk formats: `events.jsonl`, `snapshot.json`, `archive/`, neuron and synapse ids.
- The names importable from `waiter_brain`, `waiter_brain.graph`, `waiter_brain.store` and `waiter_brain.privacy`.

## Non-goals

- Changes 3–13 of the review: the constraint hook, purpose as data, generic episodes, learning from use-case
  signals, the orchestrator, agenda, understanding and admin moves, the use-case contract, the tutor, the brain README.
- Implementing the episode API over HTTP or the resolution memory in code. This task designs them.
- Moving `consolidation.py`, `orchestrator.py` or `admin.py` into `neurons/` (they still import the restaurant).
- Fixing the SDK pin or any LLM behaviour.

## Acceptance criteria

- **AC1. The brain imports alone.** `python3 -I -c "import neurons.graph, neurons.store, neurons.privacy"` loads no
  `waiter_brain` module and no third-party package; every module in `neurons/` imports only the standard library
  and `neurons` itself (checked by AST and by `sys.modules`).
- **AC2. Brain-only tests.** `tests/brain/` (at least 20 tests in at least 3 files) passes in a process where
  `waiter_brain.waiter`, `waiter_brain.restaurant` and `anthropic` cannot be imported. It covers, on a fake
  non-restaurant domain: layers and CRUD, reinforce and decay, the write-ahead log, snapshot plus replay, crash
  safety between snapshot and truncate, cold storage, and masking.
- **AC3. Nothing else moves.** The full suite is green with every pre-existing test present by name (the 193 of the
  base) plus the new ones; `waiter_brain.graph.Graph is neurons.graph.Graph`, `waiter_brain.store.open_brain is
  neurons.store.open_brain`, `waiter_brain.privacy.mask is neurons.privacy.mask`; the diff against the base under
  `waiter_brain/` touches only `__init__.py` and the three shims; `simulate.py` and `demo.py` are unchanged.
- **AC4. The episode API is designed.** `docs/BRAIN_SERVER_DESIGN.md` specifies the operations `open`, `advance`,
  `record`, `suggest`, `commit` and `close`, as a Python contract and as an HTTP mapping, with resource shapes,
  authentication on every call, a versioning rule, error codes and idempotency, and how a use case running in
  another process plugs its constraints, candidates and outcomes in. Every claim about today's code cites
  `path:line`.
- **AC5. The resolution memory is designed.** The same document states what the brain learns from how a request
  was solved (request pattern → resolution path → outcome, as learned synapses), how it is consulted before the
  use case decides, why a constraint always beats it, how it decays and is forgotten, and that it only ever holds
  masked text and no personal data; with one worked example for the waiter and one for a second use case.
- **AC6. The one-way door is recorded.** `docs/adr/0001-episode-api-contract.md` follows the nxl-ea ADR template
  (`Status: proposed`, deciders, door classification, alternatives, accepted risk, revisit trigger) and records the
  guardrail notices (ARCH-DEC-01 and the others that apply); `README.md` links the design and the ADR.
