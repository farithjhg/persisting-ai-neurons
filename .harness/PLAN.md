# Plan

Task type: **feature** (protocol table: dod.sh runs syntax check and tests; the reviewer checks that each acceptance
criterion has a test seen failing first and that nothing was weakened). Six steps. Verify-first throughout: every
step's tests are written and run red before the change.

## Step 1: brain tests on a fake domain
- What: `tests/brain/` as a package with its own helper (a fake domain: `thing:*` facts, `episode:*` episodes, a
  `Clock`, a temp brain directory, no `Waiter`), and tests for the graph (CRUD, layers, reinforce and decay,
  protections read from the graph), persistence (replay, torn final line, corruption, snapshot plus events) and
  masking, all importing from `neurons`. One test asserts that importing `neurons` loads no `waiter_brain` module.
- Files: `tests/brain/__init__.py`, `tests/brain/helpers.py`, `tests/brain/test_graph.py`,
  `tests/brain/test_store.py`, `tests/brain/test_privacy.py`
- Verify: `python3 -m unittest discover -s tests/brain -t tests` fails now with `ModuleNotFoundError: neurons`.
  Reviewer: the tests are real (not stubs) and mention nothing from the restaurant.

## Step 2: the `neurons` package
- What: move `graph.py`, `store.py`, `privacy.py` to `neurons/` unchanged apart from their package imports; leave
  one-line re-exports in `waiter_brain/`; `waiter_brain/__init__.py` stops importing the waiter (keeps exporting
  `Graph`, `open_brain`, `FACT`, `EPISODIC`, `LEARNED`; `Waiter`, `Reply`, `VisitClosed` become lazy attributes so
  `from waiter_brain import Waiter` still works); `neurons/__init__.py` exports the brain only; `pyproject.toml`
  packages `neurons`. The protections-as-data change is step 3, so step 1's protection test stays red here.
- Files: `neurons/__init__.py`, `neurons/graph.py`, `neurons/store.py`, `neurons/privacy.py`, `waiter_brain/__init__.py`,
  `waiter_brain/graph.py`, `waiter_brain/store.py`, `waiter_brain/privacy.py`, `pyproject.toml`
- Verify: dod.sh checks 1 (imports alone), 2 (AST) and 3 (pyproject) pass; step 1's graph, store and privacy tests
  pass except the protection test; the full suite is green with 193 + new tests.

## Step 3: constraints and protections at brain level
- What: `neurons/constraints.py` (the `Constraint` contract), `neurons/brain.py` (`Brain` with `allows` and
  `recheck`), protections read from `protection` FACT neurons in `neurons/graph.py` (the allergen rule leaves the
  graph), knowledge version 4 in `restaurant.py` seeding `protection:allergen`, and `usecases/waiter/allergens.py`
  with the guard moved from `safety.py` plus `AllergenGuard(Constraint)` (`reads = ("declares_allergy",)`).
  `waiter_brain/safety.py` becomes a re-export. Tests first: `tests/brain/test_constraints.py` with a fake
  constraint ("no `thing` whose `size` is odd") covering veto despite maximum learned weight, a refused action and a
  recheck; the upgrade test in `tests/test_crud.py` (a Base-shaped brain directory wakes up with the protection
  seeded once).
- Files: `neurons/constraints.py`, `neurons/brain.py`, `neurons/graph.py`, `waiter_brain/restaurant.py`,
  `usecases/__init__.py`, `usecases/waiter/__init__.py`, `usecases/waiter/allergens.py`, `waiter_brain/safety.py`,
  `tests/brain/test_constraints.py`, `tests/test_crud.py`
- Verify: the new tests fail before and pass after; `grep -c allergen neurons/graph.py` is 0;
  `test_allergen_linked_to_food_cannot_be_deleted` (tests/test_crud.py) still passes, now through the data rule;
  full suite green.

## Step 4: suggesting through the brain
- What: `neurons/suggest.py` (`suggest(brain, episode, candidates, score, **why)`: constraints, then ranking, then
  the recorded `recommendation` node) and `graph.reserve("recommendation")` so nothing else can create one.
  `recommender.rank` becomes candidates plus score with no guard inside; the waiter's `_recommend`/`_suggest_item`
  and `proactive._suggest` call `brain.suggest`. `Waiter(graph, understander=None, constraints=None)` builds its
  `Brain`. Test first: `tests/brain/test_suggest.py` (reserved type refused from `add_node`; a vetoed candidate is
  never recorded; ranking order), and the dod "constraint unregistered" probe for suggesting.
- Files: `neurons/suggest.py`, `neurons/graph.py`, `neurons/brain.py`, `waiter_brain/recommender.py`,
  `waiter_brain/waiter.py`, `waiter_brain/proactive.py`, `tests/brain/test_suggest.py`
- Verify: `tests/test_safety.py` and `tests/test_proactive.py` green unchanged; the dod probe shows the brownie
  ranked for a nut table only when the constraint is unregistered; full suite green.

## Step 5: acting and re-checking through the brain
- What: `_place` asks `brain.allows` before placing a line (the refusal reason comes back to the guest as today);
  `_declare` asks `brain.recheck` over the open order lines and cancels what it reports (tickets as today). The guard
  is no longer called by name at these two moments. Then the three break runs for AC6: disable each moment in a
  scratch copy and record which pinned test fails.
- Files: `waiter_brain/waiter.py`, `neurons/brain.py`
- Verify: the dod probe shows ordering the brownie and the late-allergy cancellation go through the brain;
  `tests/test_allergy_greeting.py` and `tests/test_kitchen.py` green unchanged; the three break runs each fail a
  named test; full suite green; `demo.py` matches `.harness/expected_demo_learned.txt`.

## Step 6: layout, docs and the full Definition of Done
- What: README project layout shows `neurons/`, `usecases/waiter/` and `waiter_brain/`; `docs/MVP_PLAN.md` marks
  task A done; `neurons/__init__.py` docstring says how another project uses the brain (one paragraph, the
  fake-domain test as the example).
- Files: `README.md`, `docs/MVP_PLAN.md`, `neurons/__init__.py`
- Verify: `bash .harness/dod.sh` prints `DOD PASS`.

## Final
Reviewer on the full diff against Base: every acceptance criterion, pinned files byte-identical, nothing weakened,
the three break runs reproduced; `bash .harness/dod.sh` green.
