# Goal

Review the codebase against one requirement: the AI-neurons brain is an independent module, reusable in other
projects, with its own goal; the virtual waiter is one use case of it (a goal kept active around a role and a group
of tasks). Write down in `docs/BRAIN_INDEPENDENCE.md` what already meets it, what is coupled to the restaurant,
what is missing, and the code changes needed.

## Scope

May change:
- `docs/BRAIN_INDEPENDENCE.md` (new)
- `README.md`: only to add a link to the review

Must not change:
- Any code or test: `waiter_brain/`, `tests/`, `simulate.py`, `demo.py`, `requirements.txt`, `.claude/`

## Non-goals

- Doing the split. The review proposes the changes with files, effort and risk; a follow-up task implements the ones
  you choose.
- Re-auditing the waiter's behaviour (that is `docs/DESIGN_AUDIT.md`), except where it shows coupling.

## The requirement, broken down (frozen reference)

Source: the human's request in this session ("AI neurons brain should be an independent module so we can use it in
other projects; the brain should have its own goal; the virtual waiter is just a use case that matches keeping a goal
active around a role and a group of tasks"). Each item is reviewed as **B01–B19**.

An independent module
- B01 The brain is its own package, importable without any use-case module
- B02 The graph core (neurons, synapses, layers, CRUD, activity) holds no domain rules
- B03 Persistence (event log, snapshot, compaction, cold storage, wake-up) is domain-free
- B04 Learning primitives (reinforce, decay, clamp) are generic, and what to learn from an episode is supplied by the use case
- B05 Memory orchestration (consolidate, store away, recall, prune, forget, compact, awareness) works for any kind of episode
- B06 The management API (CRUD over neurons and synapses) is generic
- B07 The understanding seam (keywords or an LLM) takes its vocabulary and intents from the use case
- B08 Hard constraints are a brain-level hook ("facts are never learned; a constraint always beats learning"); the allergen guard is the waiter's constraint
- B09 The brain has no third-party dependency and no import from a use case; it can be packaged and used elsewhere

Its own goal
- B10 The brain holds an explicit goal, as data (a neuron), not implied by code
- B11 The role the brain plays is declared, as data
- B12 The group of tasks (and their order) is declared per use case, as data the brain reads
- B13 The episode (a visit) is a generic unit: opened, moved through the tasks, closed with an outcome, consolidated
- B14 The outcome signals that drive learning are defined by the use case in terms of its goal
- B15 Keeping the goal active (acting when idle, moving towards the next task) is a generic engine with use-case rules

The waiter as a use case
- B16 The virtual waiter is expressed as a use case (configuration and handlers) on top of the brain
- B17 A second use case can be built without changing the brain
- B18 The brain has its own tests, separate from the waiter's
- B19 The documentation presents the brain as a reusable module, and the waiter as one use case

## Acceptance criteria

1. **Complete.** `docs/BRAIN_INDEPENDENCE.md` has the sections Summary, Method, Module inventory,
   Requirement-by-requirement, Target architecture, A second use case and Changes needed; no placeholder text;
   2,000–7,000 words.
2. **Every requirement judged.** Exactly one table row per B01–B19 with exactly one verdict: IMPLEMENTED, PARTIAL,
   COUPLED (exists but tied to the restaurant) or MISSING. Every IMPLEMENTED, PARTIAL or COUPLED verdict cites
   evidence as `path:line`, and every cited file and line exists.
3. **Every module classified, accurately.** One inventory row per `waiter_brain/*.py` module (except `__init__.py`)
   with exactly one class: BRAIN, USE-CASE or MIXED, and the package modules it imports, which must match the real
   imports in the code.
4. **Every gap has a change.** Every PARTIAL, COUPLED or MISSING requirement has an entry under "Changes needed"
   naming it, with the files it touches, an effort and a risk estimate.
5. **Nothing else changed.** No code or test changed since Base; the suite is green (193 tests); README.md links
   the review.
