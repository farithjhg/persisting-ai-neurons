State: IN_PROGRESS
Step: 1/4 — Base: brain-server-task-1@69dc24dbdce453606915b11f9620ed77920f32b7
Previous task (abandoned visits, learning from actions, long-term memory) COMPLETE; its harness files are in git
  history at e60caae. PR #4 (brain-server-task-1 -> main) is open.
Task type: bug fix (three places where one classification by Claude has a lasting effect with no deterministic
  check, from the deterministic-vs-probabilistic review: a payment, "no allergies", sentiment-less feedback).
Last verify (step 0): `bash .harness/dod.sh` FAILS as expected (12 problems): "Claude alone heard a payment and the
  visit closed", "AC1 probe crashed: VisitClosed('visit:0001')", "Claude alone recorded allergy_check=none", "the
  waiter didn't ask again", "Claude's no_allergies flag alone recorded none", "Claude's reject while the allergy
  question is open recorded none", "the reply claims the guest is enjoying it", "feedback recorded as ['positive'],
  not ['neutral']", "ribeye popularity 0.400, not 0.1 (an order alone)", ... Guards that already pass and must keep
  passing: "None of us, thanks" (both hear it) records none; positive feedback learns +0.3 and negative -0.5. The
  "Here you go" guard runs once the AC1 crash is fixed. Suite at Base: "Ran 279 tests ... OK".
Approval: the human answered "go ahead without the gate" after being offered it: the gate is NOT armed; the protocol
  is followed manually (one step at a time, reviewer after each step, commit only after APPROVE, COMPLETE only with
  dod.sh green and a final APPROVE).
Last verify (step 1): repro tests (tests/test_corroboration.py::PaymentNeedsAgreementTest, 3 tests) before the
  fix: "FAILED (failures=1, errors=1)": "'closed' != 'open'" (Claude alone closed the visit) and VisitClosed on the
  follow-up "Card"; the "Here you go" guard (both hear it) passed. After: "Ran 3 tests ... OK"; full suite OK
  (282 tests). dod.sh: every AC1 line gone; remaining failures are AC2/AC3 (steps 2-3). Fix: in
  LLMUnderstander._merge_safety, Claude's pay without the keyword matcher's pay becomes ask_bill.
Reviewer (step 1): APPROVE — rejections 0/3 — repro red on HEAD's llm.py (failures=1, errors=1), green with the
  fix; suite 282 OK; fallback path unchanged ([card] and staff overrides traced, same result); dod.sh AC2/AC3 only.
  Minor, applied: _merge_safety docstring mentions the payment rule. Minor, for the README known limits (step 4): a
  guest who keeps paying in words the keyword matcher doesn't know ("settle up", "apple pay") gets the bill again
  each time until they say cash, card or "here you go". Not added (optional): a [card]/staff case for Claude's pay.
Step 1 committed.
Next action: step 2 — "no allergies" needs agreement (repro first).
