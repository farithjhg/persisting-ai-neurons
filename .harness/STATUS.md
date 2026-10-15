State: IN_PROGRESS
Step: 2/4 — Base: brain-server-task-1@411b0d23ec5634e211bc50d9632fb4682282931b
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
Approval: the human merged this plan through PR #3 and said "Run the PR 3 bug-fix task first on brain-server-task-1;
  T1 waits and re-bases on it afterwards." The gate is NOT armed (approve.sh does not run from this app), so the
  protocol is followed manually: one step at a time, reviewer after each step, commit only after APPROVE, COMPLETE
  only when dod.sh is green and the final review approves. Work happens in a git worktree on brain-server-task-1
  because the main checkout is in use by the T1 session on brain-server-task-2.
Last verify (step 0, on this base): `bash .harness/dod.sh` → DOD FAIL with the plan's 12 behaviour problems (same
  list as planned, plus "probe crashed: 'Waiter' object has no attribute 'abandon_visit'"); suite "Ran 240 tests
  ... OK".
Next action: step 1 — abandoned visits (repro tests first).
Plan deviation (step 1): tests/test_orchestrator.py::test_open_visits_are_never_stored_away opened a visit, let 10
  days pass and expected store_away to refuse it as "still in service". With abandonment, a visit quiet for 10 days
  is closed first, so the test's premise no longer holds. Its name and both assertions are unchanged; only its set-up
  now builds the orchestrator with abandon_after_minutes=inf, so it still tests exactly what it tested. Logged here
  for the reviewer; GOAL's "none removed, renamed or weakened" is respected.
Last verify (step 1): repro tests (tests/test_learning_signals.py, 10 tests) before the fix: "FAILED (failures=5,
  errors=4)" (only the 30-minute "joins the party" guard passed); after: "Ran 10 tests ... OK". Full suite
  "Ran 250 tests ... OK". dod.sh: every AC1 line gone; remaining failures are AC2/AC3 (steps 2-3).
Reviewer (step 1): APPROVE — rejections 0/3 — repro confirmed red on the base (failures=5, errors=4), abandon_visit
  mirrors _on_pay, quiet time matches proactive._quiet_for, store-away/forget flow unchanged, frozen interfaces
  honoured, nothing weakened. Minor, applied: PLAN.md step 1 notes the orchestrator-test deviation. Minor, noted
  for the README (step 4): the waiter's own proactive nudges count as activity, so a silent table is abandoned
  240 minutes after the last nudge; Waiter and Policy carry the same default by convention.
Step 1 committed.
Step 2 in progress (hand-off to a cloud session, 2026-10-15): the repro tests are written and RED, the fix is NOT
  applied. tests/test_learning_signals.py::LearningFromActionsTest (4 tests) before the fix: "FAILED (failures=2)":
  "declined-then-ordered Rioja learned as -0.3987, not greater than 0" and "credited once: -0.2997 != 0.5"; the
  genuine-decline and the cancelled-order guards pass already. Committed as a WIP so the work moves to GitHub.
  Next: in waiter_brain/consolidation.py, a recommendation with outcome "rejected" whose item appears among the
  visit's non-cancelled order lines (visit_order_lines) counts as accepted (ACCEPTED, and the (target, item) pair
  goes into `covered` so the co-order rule does not credit it again); genuine declines stay REJECTED. Then full
  suite, reviewer, commit "step 2: ...". Environment: pip install -r requirements.txt (anthropic >= 1.13) before
  running the suite; the gate is not armed, the protocol is followed manually.
Last verify (step 2): before the fix: LearningFromActionsTest "FAILED (failures=2)": "-0.3987499368343633 not
  greater than 0" and "-0.29971132765013503 != 0.5 within 3 places"; after: tests/test_learning_signals.py "Ran 14
  tests ... OK"; full suite "Ran 254 tests ... OK". dod.sh: every AC1/AC2 line gone; remaining failures are AC3 only
  ("the 20-guest pairing was pruned after a quiet year", "... is None after a quiet year, below 0.5", "long-term
  weight changed across compaction + restart: None -> None") (step 3).
Reviewer (step 2): APPROVE — rejections 0/3 — repro reproduced red at HEAD (same two messages) and green with the
  fix; suite 254 OK; dod.sh AC3-only; protected files untouched. Minor, noted for the README known limits (step 4):
  an action-credited accept (like a spoken accept today) doesn't check the dish was kept or that the drink came after
  it; a pair recorded twice in a visit would be credited twice (the waiter never re-offers, waiter.py:386-388); the
  changes list labels it "accepted", same as a spoken yes.
Step 2 committed.
Next action: step 3 — long-term memory (repro tests first).
