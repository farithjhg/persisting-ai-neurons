State: COMPLETE
Step: 3/3 — Base: brain-server-task-1@b112d9d413f910c0609f4a197e446bcffe383dba
Previous task (one guess by Claude never has a lasting effect) COMPLETE; its harness files are in git history at
  b112d9d. PR #4 (brain-server-task-1 -> main) is open.
Task type: bug fix (finding 4 of the deterministic-vs-probabilistic review: long-term memory ignores how much
  evidence it has).
Plan correction while planning: the review said two accepted pairings make a synapse long-term. Measured: two visits
  an hour apart reach 0.999 (decay), just under LONG_TERM_AT, so it takes three: three accepts (~1.5) keep 0.375
  forever, three praised orders (1.2) keep 0.3. GOAL and dod.sh use three guests.
Last verify (step 0): `bash .harness/dod.sh` FAILS as expected: "LONG_TERM_EPISODES isn't 5", "a pairing three guests
  accepted is still there after a quiet year: 0.37463925", "popularity from three visits is still there after a quiet
  year: 0.2997115", "AC3 probe crashed: TypeError(\"Graph.reinforce() got an unexpected keyword argument
  'episode'\")". Guards that already pass and must keep passing: five guests' pairing keeps >= 0.5 after a quiet year,
  across compaction + restart, and is offered first. Suite at Base: "Ran 293 tests ... OK".
Approval: the human answered "go ahead without the gate" after being offered it: the gate is NOT armed; the protocol
  is followed manually (one step at a time, reviewer after each step, commit only after APPROVE, COMPLETE only with
  dod.sh green and a final APPROVE).
Last verify (step 1): repro tests (tests/brain/test_graph.py::EvidenceTest, 9 tests, fake domain) before the fix:
  "FAILED (failures=1, errors=8)": "None != 5" (no LONG_TERM_EPISODES), "TypeError: Graph.reinforce() got an
  unexpected keyword argument 'episode'", "AttributeError: 'Graph' object has no attribute 'evidence'". After: full
  suite "Ran 302 tests ... OK". dod.sh: AC2/AC3 lines gone; only the two AC1 lines remain (step 2: the waiter doesn't
  pass the visit yet). Design: Edge.evidence {"+","-"} and Edge.last_episode {"+","-"} (None = never counted);
  reinforce(..., episode) counts an episode once per direction (the last counted episode per direction dedupes) and
  writes both into the "weight" event; _apply / restore / snapshots carry them (absent -> unchanged / None);
  Graph.evidence(); effective_weight applies the floor only if evidence is None or reaches LONG_TERM_EPISODES in the
  peak's direction. Plan addition (logged): grandfathering — when counting starts on a synapse already at or past
  LONG_TERM_AT (an older log, or one reinforced without episodes), its peak's direction starts at
  LONG_TERM_EPISODES, so an existing long-term memory isn't dropped by the first counted visit; test
  test_a_long_term_synapse_from_an_old_log_stays_long_term_once_counting_starts (its expectation was corrected
  before review from == 5 to >= 5: the grandfathered 5 plus the new episode is 6).
Reviewer (step 1): APPROVE — rejections 0/3 — repros red without the fix (failures=1, errors=8), green with it; suite
  302 OK; brain-only 77 OK; isolation OK; no dict aliasing (probed: snapshot, restore, evidence() copy); JSON
  round trip through ColdStorage + restart + compaction keeps the counts; delta 0 counts nothing; old logs keep the
  old rule; nothing reads Edge positionally. Minor, moved into step 2 (plan updated): (1) interleaved episodes
  A,B,A,B,A count 5 (only the last episode per direction dedupes), against GOAL's "distinct"; (2) grandfathering
  reports invented counts ({"+": 6} after one visit) — make it a flag; tighten that test to an exact value; (3) the
  cold-storage leg of the persistence test uses subgraph() in memory, not ColdStorage put/get + restart. For the
  human: the grandfathering keeps any synapse already long-term in an older log (even a three-guest one) long-term.
Step 1 committed.
Plan update (from the step 1 review): step 2 also makes counting exact for interleaved episodes (bounded recent
  window per direction) and turns grandfathering into a flag, in neurons/graph.py.
Last verify (step 2): repro tests before the fix: "FAILED (failures=5)": tests/test_evidence.py
  "None != {'+': 3, '-': 0}" (x2: the waiter passes no episode, so three guests' pairing and three praised visits
  stay uncounted and long-term); tests/brain/test_graph.py "{'+': 5, '-': 0} != {'+': 2, '-': 0}" (interleaved
  A,B,A,B,A) and "{'+': 6, '-': 0} != {'+': 1, '-': 0}" (grandfathering invented counts; this step-1 test was
  tightened from >= 5 to the exact value, as the reviewer asked); one more failure was my own arithmetic in the new
  cold-storage test (a repeated episode isn't counted but still adds weight: floor 0.25 x 3.0, not 2.5), corrected
  before the fix. The five-guest test passed already (guard). After: full suite "Ran 307 tests ... OK"; dod.sh only
  "README.md doesn't document that long-term memory needs 5 distinct visits" (step 3). Fix: consolidation passes
  episode=visit_id to all four reinforce calls; Edge.last_episode replaced by Edge.recent (the last
  LONG_TERM_EPISODES episodes counted per direction: exact distinct counting up to the threshold, bounded memory)
  and Edge.grandfathered ("+"/"-" when counting starts on a synapse already long-term; the floor holds in that
  direction; evidence() reports only episodes seen). New test: counts survive ColdStorage put/get on disk + restart.
Reviewer (step 2): APPROVE — rejections 0/3 — repros red without the fix (failures=4, plus the waiter repros fail on
  the real symptom "0.37463925 is not None" / "0.2997115 is not None" with their evidence asserts removed), green
  with it; suite 307 OK; 20-guest scenarios green; exactness fuzzed (3000 random sequences, 0 mismatches of
  min(count,5) vs min(distinct,5)); grandfathering probed (flip, negative feedback, JSON round trips). Minor, applied
  before commit (mechanical, covered by the final review): subgraph() copies evidence/recent like props (snapshots
  no longer share live dicts/lists); the long consolidation line wrapped. Minor, for the README known limits
  (step 3): the grandfathered flag is never cleared (a flip and a flip back reuses it); episode ids must survive
  JSON (strings; a tuple reloads as a list and wouldn't match).
Step 2 committed.
Last verify (step 3): before: dod.sh "README.md doesn't document that long-term memory needs 5 distinct visits".
  After: README "Long-term memory" paragraph (1.0 and 5 distinct visits in that direction; a visit counts once per
  synapse; directions apart; counts persisted; visit ids from the use case; no ids or an older log keep the earlier
  rule; an already long-term synapse stays so), validated scenarios (new section for tests/test_evidence.py and
  EvidenceTest), known limits ("Evidence limits": ranking still ignores evidence; grandfathered synapses stay
  long-term for good; visit ids must be strings; exact up to 5), test counts 307 / 79. `bash .harness/dod.sh` ->
  "DOD PASS", exit 0.
Reviewer (step 3): APPROVE — rejections 0/3 — README claims checked against the code (20 guests keep 1.25 after a
  year; counting exact up to 5, a visit coming back after five others re-counted); cited tests exist; counts 307 /
  79. Minor, applied: the Long-term memory paragraph reflowed; the stale "47 brain-only" in Quick start is 79; "keeps
  the earlier rule ... until a counted visit reaches it".
Reviewer (final, full diff vs Base b112d9d): "FINAL: APPROVE" — repros red at Base (EvidenceTest failures=1,
  errors=10; test_evidence fails on the real symptom 0.37463925 / 0.2997115 is not None) and at step 1 (interleaved,
  grandfathering), green now; root cause fixed (floor gated on distinct-episode evidence; consolidation passes
  visit_id); no base test removed; protected files untouched; brain standard-library only; post-approval mechanical
  changes correct; AC1-AC4 met; suite 293 -> 307 "OK". For the human (logged): grandfathered synapses (already at
  1.0 in an older log, even three-guest ones) stay long-term for good in that direction.
Final verify: `bash .harness/dod.sh` -> "DOD PASS", exit 0.
Next action: none for this task.
