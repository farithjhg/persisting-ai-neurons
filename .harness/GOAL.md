# Goal

Long-term memory needs enough evidence: a learned synapse becomes long-term (keeps a floor however long it goes unused)
only after enough separate episodes taught it in the same direction, not after three guests. Finding 4 of the review of
deterministic vs probabilistic code in the core.

## Scope

May change:
- `neurons/graph.py` (count distinct episodes per learned synapse and direction; gate the floor on it; persist it),
  `waiter_brain/consolidation.py` (pass the visit as the episode)
- New tests in `tests/` and `tests/brain/` (e.g. `tests/test_evidence.py`, a new class in `tests/brain/test_graph.py`);
  existing tests only to add cases
- `README.md` (learning section, validated scenarios, known limits)

Must not change:
- The allergen guarantees and ranking: `waiter_brain/safety.py`, `waiter_brain/recommender.py`; every existing test
  (none removed, renamed or weakened)
- `waiter_brain/nlu.py`, `waiter_brain/llm.py`, `.claude/`, `requirements.txt` (no new dependencies)
- The waiter shims `waiter_brain/graph.py`, `waiter_brain/store.py`

## Non-goals

- Ranking that ignores evidence (one guest's +0.5 can outrank the sommelier's prior), exploration, logging
  disagreements between Claude and the keyword matcher: later tasks
- Changing `LONG_TERM_AT`, `LONG_TERM_SHARE`, decay, or what `Edge.count` counts

## Interfaces (frozen, so the Definition of Done can test them)

- `LONG_TERM_EPISODES = 5` in `neurons/graph.py`.
- `Graph.reinforce(src, rel, dst, delta, episode=None)`. When `episode` is given, the synapse counts the distinct
  episodes that reinforced it, separately for positive and negative deltas: several reinforcements in the same
  episode and direction count once (`Graph.evidence(src, rel, dst)` returns `{"+": n, "-": m}`).
- A synapse whose episodes are counted is long-term only if `|peak| >= LONG_TERM_AT` **and** at least
  `LONG_TERM_EPISODES` distinct episodes reinforced it in the peak's direction. Otherwise it fades and is pruned as
  any other synapse.
- A synapse never reinforced with an episode (brain-only callers, logs written before this change) keeps today's rule:
  long-term once `|peak| >= LONG_TERM_AT`.
- The episode counts survive restarts (event log), compaction (snapshot) and cold storage; logs without them replay as
  today.
- Consolidation passes the visit id as the episode for every synapse it reinforces.

## Acceptance criteria

1. **Three guests aren't long-term memory.** Three guests accept the ribeye → Malbec pairing an hour apart (weight
   about 1.5, past `LONG_TERM_AT`): after 365 quiet days and an orchestrator cycle the synapse is gone. Three guests
   who order and praise the ribeye (popularity 1.2, each visit counted once though it reinforced twice): after 365
   quiet days its popularity is pruned. (Today both keep a floor: 0.375 and 0.3.)
2. **Enough guests are.** Five guests accept the pairing: after 365 quiet days it still has an effective weight of at
   least 0.5, survives a cycle, a compaction and a restart, and is offered first. The 20-guest scenarios of the
   previous task still pass.
3. **The brain counts episodes, not calls** (fake domain, no waiter): the same episode reinforcing twice counts once;
   four episodes leave no floor, five do; positive and negative episodes are counted separately and the floor reads
   the peak's direction; a synapse reinforced without episodes keeps today's floor; an old log without counts
   replays as today; the counts survive a restart, a compaction and a cold-storage round trip.
4. **Nothing weakened.** Every test that existed at the base commit still exists and passes; the suite grows; no new
   third-party import; protected files unchanged; `simulate.py` and `demo.py` still run; README.md documents that
   long-term memory needs `5` distinct visits.
