State: PLANNING
Step: 0/3 — Base: brain-server-task-1@b112d9d413f910c0609f4a197e446bcffe383dba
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
Next action: human approval of .harness/ (GOAL, PLAN, dod.sh), then step 1 — the brain counts episodes (repro first).
