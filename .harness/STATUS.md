State: IN_PROGRESS
Step: 2/6 — Base: claude/amazing-pasteur-96iu4t@47c8856fc58e511fd9f89787a5ece8b4eeb550a1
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
Next action: step 2 (mask before understanding and storing) — on hold until the human answers whether to finish,
  pause or drop this task in favour of the brain-independence review
