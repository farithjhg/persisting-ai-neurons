# Plan

Task type: **bug fix** (see the protocol's table). Each step starts with a repro test seen failing against the
current code, then the root-cause fix, then the full suite.

## Step 1: the brain counts episodes
- What: `LONG_TERM_EPISODES`; `reinforce(..., episode=None)` keeps per-synapse, per-direction counts of distinct
  episodes (the last episode per direction dedupes repeated reinforcements in one episode) and writes them in the
  "weight" event; `_apply`, snapshots and cold-storage restore carry them (absent → unknown, today's rule);
  `Graph.evidence`; `effective_weight` applies the floor only when the counts are unknown or reach
  `LONG_TERM_EPISODES` in the peak's direction.
- Files: `neurons/graph.py`, `tests/brain/test_graph.py` (new class on the fake domain)
- Verify: brain repros (four episodes keep a floor today; the same episode twice isn't counted once; counts lost on
  restart) fail first, then pass; the previous task's floor tests unchanged and green.

## Step 2: the waiter passes the visit as the episode
- What: consolidation passes `visit_id` to every `reinforce`. Also (from the step 1 review): interleaved episodes
  (A, B, A) are counted once each: each direction keeps its most recent `LONG_TERM_EPISODES` distinct episodes
  (bounded), so the count is exact up to the threshold; grandfathering becomes a flag on the synapse instead of
  invented counts, so `evidence()` reports only episodes that were seen.
- Files: `waiter_brain/consolidation.py`, `neurons/graph.py`, `tests/test_evidence.py` (new),
  `tests/brain/test_graph.py`
- Verify: the two-guest and three-guest repros (still long-term after a quiet year) fail first, then pass; the
  five-guest and 20-guest scenarios pass.

## Step 3: documentation
- What: README learning section (long-term memory needs 5 distinct visits in the same direction; brain-only callers
  and old logs keep the old rule), validated scenarios, known limits (ranking still ignores evidence).
- Files: `README.md`
- Verify: `bash .harness/dod.sh` fully green.

## Final
Reviewer on the full diff against Base: each repro failed before its fix, root cause fixed, no test weakened,
protected files untouched, persistence of the counts checked; `bash .harness/dod.sh` green.
