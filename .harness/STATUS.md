State: IN_PROGRESS
Step: 3/6 — Base: claude/amazing-pasteur-96iu4t@47c8856fc58e511fd9f89787a5ece8b4eeb550a1
Previous task (design audit) COMPLETE; its harness files are in git history at 47c8856.
Last verify (step 0): dod.sh run before any work — FAILS as expected:
  "DOD FAIL: waiter_brain.privacy.mask is not importable: No module named 'waiter_brain.privacy'"
Reviewer (step 0): n/a
Approval: the human chose option 3 in chat ("go with option 3"): proceed with the gate NOT armed; the protocol is
  followed manually (reviewer after each step, commit only after APPROVE, COMPLETE only with dod.sh green and a
  final APPROVE).
Last verify (step 1): test_privacy.py first FAILED (errors=1: module missing), then "Ran 8 tests ... OK";
  full suite OK.
Reviewer (step 1, round 1): REJECT — rejections 1/3 — blocking: a card followed by more digits (CVV, expiry)
  wasn't masked at all. Fixed: cards are found as any whole-group span of 13–19 Luhn-valid digits inside a digit
  run; also double spaces and dots as separators, a linear email regex, dates/year ranges no longer phones, exact
  assertions, boundary tests (13/19/12/20 digits, card+CVV/expiry, two cards), timing tests (4,000-char budget and
  a linear-scaling check; a 40k-char/0.5s test was flaky under load and replaced).
Last verify (step 1, round 2): the new tests FAIL against the rejected version (see below), and pass now:
  test_privacy 14 tests OK (corrected: earlier written as 15); full suite "Ran 127 tests ... OK" six runs in a row.
Reviewer (step 1, round 2): REJECT — rejections 2/3 — blocking: a number typed before a card could leave the
  card's last group(s) visible (~10% of cases): the scan took the leftmost valid span and never looked back.
  Fixed: every Luhn-valid whole-group span is a candidate; overlapping candidates form a cluster and the whole
  cluster is masked; when a cluster has a standard card layout (one block, 4-4-4-4, 4-6-5, 4-6-4, 4-4-4-4-3),
  short 1-3-digit groups outside it are kept (quantities, table numbers). Separators: dash/dot and up to 3
  spaces/tabs/newlines. Known limits documented in privacy.py (glued digits; long grouped numbers may be masked).
Last verify (step 1, round 3): new tests FAIL against the round-2 version (9 failures), pass now: test_privacy
  18 tests OK; full suite "Ran 131 tests ... OK" 3 runs. Own fuzz: 20,000 random cards (6 layouts, 8 separators,
  11 prefixes, 9 suffixes) → 0 leaks; 17 of ~2,200 "2 cokes" suffixes lost their "2" (accepted: privacy first);
  no ordinary message changed; 40k adversarial chars ≤ 0.35 s.
Reviewer (step 1, round 3): APPROVE — rejections 2/3 — 0 leaks in 140,000 fuzzed standard-layout/block cards
  (round 2 leaked ~50% of the same fuzz). Accepted minor issues, for a follow-up (not changed after approval):
  (a) a card typed in a non-standard layout (4-4-4-3, 4-4-4-2-2) right after a 4-digit number can show its last
      2–4 digits (~1% of such fuzz, well under 0.1% of realistic card messages); it is ambiguous with
      "quantity + 4-4-4-4 card", which the refinement deliberately keeps;
  (b) the phone pattern over-masks some ordinary text ("2026-10-13 20:30", "Order 12 13 14 15"): errs to privacy;
  (c) the random-context test covers 4-4-4-4 only.
Step 1 committed.
Human decision: "Finish the current task" — the brain-independence review starts after this task is COMPLETE.
Last verify (step 2): 3 new WaiterMasksTest tests FAILED first (LLM request, log+snapshot, transcript), then
  test_privacy "Ran 22 tests ... OK"; full suite "Ran 135 tests ... OK" twice. Waiter.handle is the only path for
  guest text into the brain (server POST /visits/<id>/messages calls it; grep shows no other caller of
  nlu.understand or of _say for the customer).
Reviewer (step 2): APPROVE — rejections 0/3 — real server driven over HTTP: no card/phone/email in brain/, logs,
  archive or admin reads; understanding unchanged across 470 literals. Minor issues carried into step 3 (same
  files): (a) POST /visits stores the "table" value unmasked (a card number there reached events.jsonl);
  (b) "my card is [card]" is understood as payment and closes the visit at €0.00 (pre-existing, but masking now
  puts "card" in every card mention). Simulator stdout prints raw simulated text (not the brain's files; no fix).
Step 2 committed.
Plan update (step 3): also fix (a) and (b), with tests seen failing first.
Next action: step 3 (call_staff, plus the two carried-over fixes)
