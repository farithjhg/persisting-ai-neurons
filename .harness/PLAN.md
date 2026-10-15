# Plan

Task type: refactor (steps 1–2) plus document (steps 3–5). Reviewer: for steps 1–2, no behaviour change and a
structural-only diff; for steps 3–5, accuracy against the code, audience fit (an engineer building a second use case
in another process) and every AC addressed.

Guardrails (nxl-ea) that shape the design steps, to be shown as notices in the design document and the ADR:
ARCH-DEC-01 (BLOCK, public API shape and event schema are one-way doors: the ADR is written here, `Status: proposed`,
and the API is not implemented until it is accepted); ARCH-SEC-01 (BLOCK, every brain endpoint authenticated);
ARCH-SEC-04 (BLOCK, the resolution memory is a new store of data derived from user messages: purpose, retention and
deletion stated); ARCH-BND-05 (WARN, versioning before any consumer exists); ARCH-RES-01/02 (WARN, timeouts and
idempotent retries on the use-case callbacks); ARCH-OPS-01/03 (ADVISE, SLO and health endpoint). This is a personal
prototype on the standard library, so the Nextlane stack conventions (ARCH-CONV-*) are recorded as a divergence in
the ADR, not applied.

## Step 1 — Brain-only tests on a fake domain (red)
What: `tests/brain/` as a package (`__init__.py`, `fakes.py` with a tiny non-restaurant domain: a few `thing`
neurons, two tasks, one protected relation), test files importing from `neurons`: `test_graph.py` (layers, CRUD,
reinforce clamp, decay, protection of referenced facts), `test_store.py` (write-ahead log, snapshot + replay
identical, crash between snapshot and truncate, cold storage round trip, wake-up with no files),
`test_privacy.py` (card, phone, email, a Luhn-invalid number left alone), `test_isolation.py` (importing
`neurons.graph`, `neurons.store`, `neurons.privacy` leaves no `waiter_brain*` or `anthropic` in `sys.modules`; AST
walk of `neurons/*.py` finds only stdlib and `neurons` imports). None of them imports `tests/helpers.py`.
Files: `tests/brain/__init__.py`, `tests/brain/fakes.py`, `tests/brain/test_graph.py`, `tests/brain/test_store.py`,
`tests/brain/test_privacy.py`, `tests/brain/test_isolation.py`, `.gitignore` (the bare `brain/` pattern also ignored
`tests/brain/`; it becomes `/brain/`, root only).
Verify: `python3 -m unittest discover -s tests/brain -t tests` is red with `ModuleNotFoundError: neurons` on every
file (verify-first); the existing suite is still `Ran 193 tests ... OK`; `grep -c "def test_" tests/brain/*.py`
sums to ≥ 20. Reviewer checks the tests exercise real behaviour (they mirror the assertions of `tests/test_graph.py`
and `tests/test_crud.py` on a fake domain, not trivial smoke tests).

## Step 2 — Split the package (green)
What: `git mv`-style copy of `waiter_brain/graph.py`, `store.py`, `privacy.py` to `neurons/` (restaurant words in
docstrings and error messages replaced by generic ones only where no test asserts on the message; otherwise left);
`neurons/__init__.py` exporting `Graph`, `FACT`, `EPISODIC`, `LEARNED`, `open_brain`, `mask`; `pyproject.toml`
(name `neurons`, no dependencies, `[tool.setuptools] packages = ["neurons"]`); the three `waiter_brain` files become
shims that re-export every public name from the `neurons` module (`from neurons.graph import *` plus the module
constants the repo imports: `LEARNED_MAX`, `LEARNED_MIN`, `LAYERS`, `edge_key`, `ProtectedError`,
`ReferencedError`, `SNAPSHOT`, `compact`, `ColdStorage`); `waiter_brain/__init__.py` exports only `Graph`,
`open_brain` and the layer constants; `tests/helpers.py` and any test importing `Waiter`, `Reply`, `VisitClosed` or
`server` from `waiter_brain` import them from `waiter_brain.waiter` / `waiter_brain.server` instead (import lines
only).
Files: `neurons/__init__.py`, `neurons/graph.py`, `neurons/store.py`, `neurons/privacy.py`, `pyproject.toml`,
`waiter_brain/__init__.py`, `waiter_brain/graph.py`, `waiter_brain/store.py`, `waiter_brain/privacy.py`,
`tests/helpers.py`, test files' import lines.
Verify: full suite `OK`, `Ran` ≥ 213; the isolation run
`python3 -c "import sys; sys.modules.update({'waiter_brain.waiter': None, 'waiter_brain.restaurant': None,
'anthropic': None}); import unittest; ..."` over `tests/brain` is `OK`; identity check from AC3;
`git diff --name-only <base> -- waiter_brain` lists only the four allowed files; `diff <(git show <base>:waiter_brain/graph.py) neurons/graph.py`
shows wording changes only (reviewer reads it). `python3 simulate.py` and `python3 demo.py` still run to the end.

## Step 3 — Design, part 1: the episode API
What: `docs/BRAIN_SERVER_DESIGN.md` with `Jira: no ACTO ticket` under the title, `## Summary`, `## Context` (what
the brain is today, with citations: `neurons/graph.py`, `neurons/store.py`, the waiter's `open_visit`, `handle`,
`_on_pay`, `consolidate`), `## Episode API`: the Python contract (`Brain.open_episode / advance / record / suggest /
commit / close_episode`, the `UseCase` callbacks `constraints`, `candidates`, `score`, `outcomes`), the HTTP mapping
(`POST /v1/brains/{brain}/episodes`, `POST .../episodes/{id}/advance|record|suggest|commit|close`,
`GET .../episodes/{id}`), resource shapes as JSON, `Authorization: Bearer` on every route with a brain token
distinct from admin and staff tokens, `/v1/` path versioning plus an `Accept-Version`-free rule (additive changes
only within v1), error codes (400/401/403/404/409/422), idempotency keys on `record`, `commit` and `close`, timeouts
and retry rules for the brain → use-case callbacks, health endpoint and an SLO line. Each guardrail notice in its
format where the decision it covers is made.
Files: `docs/BRAIN_SERVER_DESIGN.md`.
Verify: `bash .harness/dod.sh` reports only the step 4/5 items missing (`## Resolution memory`, `## Worked examples`,
the ADR, README links); every `path:line` cited exists (dod checks); no placeholders. Reviewer checks the API
against `waiter_brain/waiter.py` (every visit moment maps to an operation) and the guardrails above.

## Step 4 — Design, part 2: the resolution memory
What: `## Resolution memory` (what is learned: a `request` pattern neuron keyed by intent and entity types, a
`resolution` neuron holding the ordered actions that closed it, learned synapses `request -solved_by-> resolution`
reinforced by the episode's outcome signal and decayed like every learned weight; how `suggest` consults it before
the use case's `score`; why constraints run after it and never read it; retention and forgetting through the
orchestrator; privacy: built from masked text and entity ids only, never raw text), `## Constraints and privacy`,
`## Worked examples` (the waiter: "the usual pairing question" solved by a recommendation accepted; a tutor: a
misconception solved by an explanation), `## Guardrail notices` (the full list), `## Next tasks` (the
implementation tasks that follow, mapped to review changes 3–13).
Files: `docs/BRAIN_SERVER_DESIGN.md`.
Verify: dod.sh reports only the ADR and README items missing; word count within 2500–8000; reviewer checks the
memory never bypasses a constraint and that the examples are consistent with `consolidation.py`'s signals.

## Step 5 — ADR, README links, final review
What: `docs/adr/0001-episode-api-contract.md` from the nxl-ea template (`Status: proposed`, `Deciders:` the project
owner as tech lead plus EA, `Guardrail rule: ARCH-DEC-01 (BLOCK)`, context, decision, door classification
(one-way: external consumers and the event log), alternatives (library-only, gRPC, message-driven), accepted risk,
revisit trigger); `README.md` gains the `neurons/` package in the layout, the brain-only test command, and links to
the design and the ADR.
Files: `docs/adr/0001-episode-api-contract.md`, `README.md`.
Verify: `bash .harness/dod.sh` → `DOD PASS`. Final: reviewer on the full diff against the base.
