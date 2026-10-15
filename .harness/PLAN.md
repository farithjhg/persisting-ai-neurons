# Plan

Task type: **bug fix** (see the protocol's table). Each fix starts with a repro test seen failing against the current
code, then the root-cause fix, then the full suite.

## Step 1: abandoned visits
- What: `Waiter.abandon_visit`, `outcome` on closed visits (`paid` / `abandoned`), `Policy.abandon_after_minutes`,
  `Orchestrator.cycle` abandoning quiet open visits (key `"abandoned"`), and `Waiter.scan` starting a fresh visit after
  the same quiet time.
- Files: `waiter_brain/waiter.py`, `waiter_brain/orchestrator.py`, `tests/test_learning_signals.py` (new)
- Verify: repro tests (visit stays open forever; next guest joins a 10-day-old visit; nothing learned) fail first,
  then pass; full suite green.
- Deviation (logged in STATUS): tests/test_orchestrator.py::test_open_visits_are_never_stored_away keeps its name
  and assertions but builds its orchestrator with abandon_after_minutes=inf, since a visit quiet for 10 days is now
  abandoned before the cycle could store it away.

## Step 2: learn from what guests did
- What: in consolidation, a declined suggestion whose item was ordered (not cancelled) in the same visit counts as
  accepted; genuine declines stay negative.
- Files: `waiter_brain/consolidation.py`, `tests/test_learning_signals.py`
- Verify: the decline-then-order repro (Rioja ends up negative and loses to the House IPA) fails first, then passes;
  the genuine-decline test stays negative.

## Step 3: long-term memory
- What: a per-synapse floor (`LONG_TERM_AT`, `LONG_TERM_SHARE`) in the graph: `reinforce` records the peak, `effective_weight`
  never drops below the floor, the orchestrator's prune respects it; the peak is persisted in the event log and the
  snapshot, and old logs without it replay as today.
- Files: `neurons/graph.py`, `waiter_brain/orchestrator.py` (only if pruning needs it), `tests/test_learning_signals.py`,
  `tests/brain/test_graph.py` (the floor on the fake domain, with no waiter)
- Verify: the quiet-year repro (every learned synapse gone after 220 days) fails first, then passes; single-visit
  synapses still pruned; restart and compaction keep the floor; existing decay tests unchanged and green.

## Step 4: documentation
- What: README main flow (abandoned visits, what learning counts, long-term memory), exceptions, validated scenarios,
  known limits.
- Files: `README.md`
- Verify: `bash .harness/dod.sh` fully green.

## Final
Reviewer on the full diff against Base: each repro failed before its fix, root causes fixed (not symptoms), no test
weakened, allergen guarantees untouched; `bash .harness/dod.sh` green.
