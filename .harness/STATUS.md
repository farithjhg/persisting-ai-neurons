State: COMPLETE
Step: 4/4 — Base: brain-server-task-1@411b0d23ec5634e211bc50d9632fb4682282931b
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
Last verify (step 3): repro tests (tests/test_learning_signals.py::LongTermMemoryTest, 3 tests;
  tests/brain/test_graph.py::LongTermMemoryTest, 8 tests on the fake domain) before the fix: "FAILED (failures=6)":
  "unexpectedly None : pruned" (20-guest pairing, twice), "0.00043500913971696275 != 0.5" (floor after a quiet year,
  and after restart/compaction), "-0.00034800731177357023 != -0.4" (negative peak), "(None, None) != (1.0, 0.25)";
  the guards passed already (single-visit synapse pruned, sub-threshold synapse fades as before, decay above the
  floor unchanged, feedback can pull below the floor, an old log without a peak replays as before). After: full
  suite "Ran 265 tests ... OK". dod.sh: every AC1-AC3 line gone; only "README.md doesn't document abandoned visits"
  remains (step 4). Design: Edge.peak (signed weight furthest from zero) written by reinforce into the "weight"
  event, applied on replay (absent in old logs -> unchanged), carried by snapshots/cold storage via subgraph and
  restore (e.get("peak", 0.0)); effective_weight floors decay only; the orchestrator's prune (|w| < 0.05) needs no
  change since the floor is >= 0.25.
Reviewer (step 3, round 1): REJECT — rejections 1/3 — blocking: once feedback took a long-term synapse below its
  floor, effective_weight dropped the floor entirely, so 20 guests -> quiet year -> one decline -> quiet year left the
  pairing pruned (decay below 0.25 x peak, against GOAL), locked in by test_feedback_can_still_pull_..._floor. Minor
  (README known limits, step 4): opposite-sign feedback past LONG_TERM_AT gets no floor (peak keeps the larger
  magnitude); admin's _edge doesn't show peak, and an admin update_edge keeps the old peak (only deleting the edge
  resets it); reinforce rounds before computing the peak (no behaviour change).
  Fixed: decay stops at min(what feedback left, LONG_TERM_SHARE x |peak|) in the peak's direction; only a weight at
  zero or of the opposite sign fades freely. Test changed (new in this step, not a base test): it now asserts the 0.2
  feedback left is kept after a year; new tests test_feedback_that_flips_the_sign_fades_as_before (brain) and
  test_one_decline_after_a_quiet_year_doesnt_erase_it (waiter).
Last verify (step 3, round 2): before the fix: "FAILED (failures=2)": "4.350091397169628e-05 != 0.2" and
  "unexpectedly None : pruned" (one decline after a quiet year); after: full suite "Ran 267 tests ... OK"; dod.sh only
  "README.md doesn't document abandoned visits" (step 4).
Reviewer (step 3, round 2): APPROVE — rejections 1/3 — round-2 repros red on the round-1 code (failures=2) and
  green now; suite 267 OK; dod.sh README-only; probe "after one decline 0.95 / after another year 0.95". Minor, for
  the README known limits (step 4): a long-term synapse that feedback leaves at a small same-sign weight (>= 0.05) is
  kept at that weight and never pruned; plus the round-1 minors above.
Step 3 committed.
Last verify (step 4): before: dod.sh "DOD FAIL: README.md doesn't document abandoned visits". After: README main
  flow (seating: abandoned visits; learning table: declined-and-ordered row, actions over words, long-term memory;
  orchestrator: Abandon row, Consolidate covers any closed visit, prune note), exceptions (four rows), validated
  scenarios (new section for tests/test_learning_signals.py and tests/brain LongTermMemoryTest), known limits
  (abandonment: nudges count as activity, defaults by convention; learning from actions doesn't check dish kept or
  order after it, labelled accepted; long-term: opposite-sign past 1.0 gets no floor, small same-sign remainder kept
  for good, admin doesn't show/reset the peak), learning from questions etc. as open. `bash .harness/dod.sh` ->
  "DOD PASS", exit 0.
Reviewer (step 4): APPROVE — rejections 0/3 — all 18 cited test names exist; claims checked against the code
  (outcome paid/abandoned, cycle order, scan, VisitClosed, +0.5 once, 1.25 after a year, peak persistence, nudges set
  last_activity_at). Minor, applied before the commit: the floor after a decline is the lower of what it left and a
  quarter of the peak (README wording); "decay never takes long-term ones that low" in the Prune row. Not added: "a
  pair recorded twice would be credited twice" (can't happen today, waiter.py:386-388).
Reviewer (final, full diff vs Base 411b0d2): "FINAL: APPROVE" — each repro red before its fix (Base: AC1-AC3 fail;
  dce8449: AC2+AC3 only, failures=10; 772b070: AC3 only, failures=8); root causes fixed; nothing protected touched;
  the test_orchestrator deviation acceptable (name and assertions unchanged); no new deps; AC1-AC4 met; suite 240 ->
  267 "OK".
Final verify: `bash .harness/dod.sh` -> "DOD PASS", exit 0.
Next action: none for this task.
