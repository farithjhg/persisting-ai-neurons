# Goal

Make the brain an independent package, `neurons/`, importable without the waiter, with hard constraints enforced at
brain level, so that the waiter's allergen guard becomes one registered constraint and every existing safety test
passes unchanged. This is MVP task A (items 1 and 2) of `docs/MVP_PLAN.md`.

## Scope

May change:
- `neurons/` (new): `__init__.py`, `graph.py`, `store.py`, `privacy.py` (moved from `waiter_brain/`), `brain.py`,
  `constraints.py`, `suggest.py` (new)
- `usecases/__init__.py`, `usecases/waiter/__init__.py`, `usecases/waiter/allergens.py` (new: the guard, moved from
  `waiter_brain/safety.py`, plus its `Constraint`)
- `waiter_brain/`: `__init__.py` (stops importing the waiter), `graph.py`, `store.py`, `privacy.py`, `safety.py`
  (become one-line re-exports), `waiter.py`, `recommender.py`, `proactive.py`, `restaurant.py` (knowledge version 4
  seeds the protection), `orchestrator.py` and `admin.py` only if an import must move
- `tests/brain/` (new), `tests/helpers.py`, `tests/test_crud.py`, `tests/test_graph.py` (only to add tests)
- `pyproject.toml` (new, packages `neurons` only), `README.md` (project layout), `docs/MVP_PLAN.md` (status line)

Must not change:
- `tests/test_safety.py`, `tests/test_allergy_greeting.py`, `tests/test_kitchen.py`: they are the acceptance test
  for the move. Not one line.
- `simulate.py`, `demo.py`, `requirements.txt`, `.claude/`
- The event log format, snapshot format, node ids (`visit:0003:r001` stays) and the `recommendation` node type name,
  so brains on disk keep working.

## Non-goals

- Purpose as data, generic episodes, use-case outcomes, the agenda engine, generic understanding, subjects, the
  admin API over a brain, observability, the e-commerce use case: tasks B to E in `docs/MVP_PLAN.md`.
- Moving the rest of the waiter out of `waiter_brain/` (task B).
- Any change to what the waiter says or learns.

## Frozen design (the parts later steps and dod.sh depend on)

- `neurons.brain.Brain(graph, constraints=())`: holds the graph and the registered constraints. `brain.allows(episode,
  candidate)` returns `None` or the reason a constraint vetoes it. `brain.recheck(episode, commitments)` returns
  `[(commitment_id, reason)]` for commitments a constraint now vetoes. `brain.suggest(...)` is in `neurons/suggest.py`.
- `neurons.constraints.Constraint`: `name`, `reads` (the episodic record kinds it depends on, e.g. `declares_allergy`),
  `allows(graph, episode, candidate) -> None | str`, used at both the suggesting and the acting moment, and
  `recheck(graph, episode, commitments) -> [(id, reason)]` for the something-changed moment. It reads facts and the
  episode's own record only, never learned weights.
- `neurons.suggest.suggest(brain, episode, candidates, score, **why)`: drops vetoed candidates, ranks the rest with
  `score`, records the winner as a node of the reserved type `recommendation` and returns it (or `None`). The graph
  refuses `add_node` with a reserved type from anywhere else (`graph.reserve(type)`; replay and restore are exempt).
- Protections as data: the graph's `delete_node` reads `protection` FACT neurons (`props`: `node_type`, `relation`,
  `message`) instead of the hard-coded allergen rule. The waiter seeds `protection:allergen` (knowledge version 4).
  The generic rule "a fact referenced by episodes can only be retired" stays in the graph.
- `Waiter(graph, understander=None, constraints=None)`: `None` registers the waiter's default constraints (the
  allergen guard); an explicit `[]` registers none. Tests that build `Waiter(graph)` keep working unchanged.

## Acceptance criteria

1. **`neurons` imports alone.** `python3 -I -c "import neurons, neurons.graph, neurons.store, neurons.privacy,
   neurons.brain, neurons.constraints, neurons.suggest"` loads no module named `waiter_brain*`, `usecases*` or
   `anthropic*`; no file under `neurons/` imports them (AST); `pyproject.toml` packages `neurons` and nothing else.
2. **Brain tests without the waiter.** `tests/brain/` runs green without loading `waiter_brain`, on a fake domain
   (no test under `tests/brain/` mentions restaurant, menu, dish, allergen or waiter), and covers: graph CRUD and
   layers, persistence (replay, torn line, snapshot plus events), masking, a constraint vetoing a candidate whose
   learned weight is at the maximum, a constraint refusing an action, a recheck reporting a commitment that a new
   record makes forbidden, a protection read from the graph, and the reserved suggestion type.
3. **Constraints are the brain's.** `neurons/graph.py` contains no allergen rule (the word `allergen` does not appear
   in it); `usecases/waiter/allergens.py` holds the guard and registers it as a `Constraint`;
   `waiter_brain/recommender.py` no longer imports the guard; and with the constraint unregistered
   (`Waiter(graph, constraints=[])`) a nut-allergy table *is* offered the brownie, *can* order it, and a late allergy
   does *not* cancel it, which proves that suggesting, acting and re-checking go through the brain and nowhere else.
4. **Behaviour unchanged.** The three pinned test files are byte-identical to Base and green; the whole suite is green
   with at least 193 tests; `demo.py` prints exactly the learned synapses in `.harness/expected_demo_learned.txt`;
   `simulate.py` exits 0.
5. **Brains on disk keep working.** A brain written by Base code wakes up with `protection:allergen` seeded exactly
   once (version 4), and its visits and learned weights intact (test in `tests/test_crud.py`).
6. **Each moment is load-bearing** (reviewer): disabling the suggest, act or recheck moment in turn makes a named test
   in `tests/test_safety.py` or `tests/test_allergy_greeting.py` fail. The three runs are recorded in STATUS.md.
