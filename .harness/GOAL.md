# Goal

Split the brain core out of the waiter: a `neurons/` package (graph, store, privacy, moved unchanged) that imports
nothing from the waiter, with brain tests on a fake domain, while the waiter, its scripts and its 193 tests behave
exactly as before. Phase 0 of `docs/BRAIN_CORE_ROADMAP.md` (changes 1 and 2 of `docs/BRAIN_INDEPENDENCE.md`).

Task type: **refactor** (no behaviour change; public API unchanged).

## Scope

May change:
- `neurons/` (new): `__init__.py`, and `graph.py`, `store.py`, `privacy.py` moved from `waiter_brain/` byte for byte
- `waiter_brain/graph.py`, `waiter_brain/store.py`, `waiter_brain/privacy.py`: become aliases of the `neurons`
  modules (the same module objects, so old imports and patches keep working)
- `waiter_brain/__init__.py`: imports the brain from `neurons`; `Waiter`, `Reply` and `VisitClosed` load only when
  asked for, so importing `waiter_brain.graph` no longer loads the waiter. `__all__` unchanged
- `pyproject.toml` (new): packages `neurons` only, no dependencies
- `tests/brain/` (new): brain tests on a fake domain, and an import check
- `.gitignore`: `brain/` becomes `/brain/`, so it ignores only the local brain directory and not `tests/brain/`
- `README.md`: test counts and the project layout

Must not change:
- Any other module in `waiter_brain/`, `simulate.py`, `demo.py`, `requirements.txt`
- Any existing test: `tests/test_*.py`, `tests/helpers.py` (none edited, removed or skipped)
- `.claude/`, `docs/`

## Non-goals

- Moving the allergen rule out of the graph core (`waiter_brain/graph.py:125`, phase 1).
- Generic episodes, learning, the orchestrator or the admin API (phase 2 and later).
- Renaming the graph's restaurant wording in docstrings; the modules move unchanged.

## Acceptance criteria

- AC1 `neurons/graph.py`, `neurons/store.py` and `neurons/privacy.py` are byte-identical to `waiter_brain/*.py` at
  Base; `neurons/` imports only the standard library and itself.
- AC2 Importing `neurons` loads no `waiter_brain` module; importing `waiter_brain.graph` does not load
  `waiter_brain.waiter`; `waiter_brain.graph`, `.store` and `.privacy` are the very `neurons` modules.
- AC3 `waiter_brain`'s public API is unchanged: same `__all__`, every name resolves to the same object as before.
- AC4 `tests/brain/` has at least 12 tests on a non-restaurant domain covering the graph, persistence and masking,
  imports nothing from `waiter_brain`, and includes an import check that fails if `neurons/` imports a use case
  (seen failing on purpose before the step is approved).
- AC5 `pyproject.toml` packages `neurons` only, with no dependencies.
- AC6 The 193 existing tests pass unchanged, and the full suite (existing plus brain tests) passes.
