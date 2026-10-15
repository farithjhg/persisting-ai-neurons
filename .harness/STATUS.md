State: PLANNING
Step: 0/4 — Base: brain-server-task-1@411b0d23ec5634e211bc50d9632fb4682282931b
Previous task (brain-server task 1: neurons package, brain-only tests, episode API and resolution memory design)
  COMPLETE; its harness files are in git history at 7b758b0. This plan came in through PR #3 (planned against
  15c2a2b) and was merged onto brain-server-task-1, where graph.py and store.py live in neurons/ (waiter_brain
  keeps shims); the file lists, the base and dod.sh's import check were adapted accordingly.
Task type: bug fix (three repros found by running the code: unpaid visits never close; learning follows words not
  actions; a quiet period erases long-term memory).
Last verify (step 0): dod.sh FAILS as expected (12 problems): "Policy.abandon_after_minutes isn't 240", "quiet
  visit not abandoned: open/None", "declined-then-ordered Rioja learned as -0.399, not positive", "the 20-guest
  pairing was pruned after a quiet year", ... Guards that already pass and must keep passing: a genuine decline stays
  negative; a single-visit synapse is pruned; a party scanning after 30 minutes joins.
Next action: the human reviews .harness/ and approves.
