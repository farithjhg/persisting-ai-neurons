State: PLANNING
Step: 0/4 — Base: fix-learning-from-interactions@15c2a2b169a33ed76ee604d9cd92b682945a7a7c
Previous task (brain-independence review) COMPLETE; its harness files are in git history at 15c2a2b169a33ed76ee604d9cd92b682945a7a7c.
Task type: bug fix (three repros found by running the code: unpaid visits never close; learning follows words not
  actions; a quiet period erases long-term memory).
Last verify (step 0): dod.sh FAILS as expected (12 problems): "Policy.abandon_after_minutes isn't 240", "quiet
  visit not abandoned: open/None", "declined-then-ordered Rioja learned as -0.399, not positive", "the 20-guest
  pairing was pruned after a quiet year", ... Guards that already pass and must keep passing: a genuine decline stays
  negative; a single-visit synapse is pruned; a party scanning after 30 minutes joins.
Next action: the human reviews .harness/ and approves.
