State: COMPLETE
Step: 4/4 — Base: brain-server-task-1@69dc24dbdce453606915b11f9620ed77920f32b7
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
Last verify (step 2): repro tests (tests/test_corroboration.py::NoAllergiesNeedsAgreementTest, 8 tests) before the
  fix: "FAILED (failures=5)": "'no_allergies' != 'confirm_allergies'", "'none' != 'pending'" (Claude's flag on an
  order; Claude's reject and skip while the question is open), "0 != 1" (asking again later in the meal); 4 of the
  8 tests passed already (failures=5 counts 2 subtests): the guards "None of us, thanks" records none, an allergy
  beats a contradictory "no", a settled check isn't asked again, and test_the_answer_to_asking_again_is_recorded
  (strengthened after review to assert "pending" before the answer, so it now fails without the fix). One test was
  re-specified before the fix (logged): "asking again happens once per message" assumed a
  re-ask after the check was settled to none; it became "a settled check isn't asked again" (guard) plus "asking
  again later in the meal asks once and keeps the question open" (repro). After: "Ran 11 tests ... OK"; full suite
  OK; dod.sh only the 3 AC3 lines. Fix: _merge_safety(intent, heard, context): without the keyword matcher's
  no_allergies (and with nothing declared), Claude's no_allergies intent, or skip / reject-with-nothing-suggested
  while the allergy question is open, becomes confirm_allergies; Claude's flag on another intent is dropped.
  Waiter._on_confirm_allergies asks again ("Just to be sure ...") and opens the question, or behaves as
  _on_no_allergies when the check is already settled; handle() skips _remind_allergies for that answer so the
  question isn't asked twice or closed by the "asked twice" rule.
Reviewer (step 2): APPROVE — rejections 0/3 — repros red without the fix (failures=5), green with it; suite 290 OK;
  tests/test_llm.py unchanged; safety hunt: a declared allergy is never lost, "none" never recorded without the
  keyword matcher, fallback path unchanged; the re-specified test accepted. Minor, applied: the answer-to-asking-again
  test asserts "pending" first; STATUS guard count corrected. Minor, for the README known limits (step 4): later in
  the meal each "no allergies" only Claude hears reopens the question and asks again (the "asked twice" rule doesn't
  apply to this path); a guest who keeps answering in words the keyword matcher doesn't know ("we don't have any")
  is asked again each time; on Claude's path a plain decline/skip the keyword matcher hears while the question is open
  is still re-asked (stricter than the keyword-only path). Not changed: a settled check's reply is tagged
  confirm_allergies (cosmetic); no [card]/staff test with confirm_allergies (probed by the reviewer).
Step 2 committed.
Last verify (step 3): repro tests (tests/test_corroboration.py::FeedbackWithoutSentimentIsNeutralTest, 3 tests) before
  the fix: "FAILED (failures=2)": "['positive'] != ['neutral']" and "0.3999999999938538 != 0.1" (sentiment-less
  feedback learned as praise); the guard (praise +0.3, a complaint -0.5 with a staff alert) passed. After: "Ran 14
  tests ... OK"; full suite OK; dod.sh only "README.md doesn't document the agreement rule" (step 4). Fix:
  _on_feedback defaults to "neutral" (no staff alert, a reply that doesn't claim enjoyment); consolidation changes
  popularity only for positive or negative feedback.
Reviewer (step 3): APPROVE — rejections 0/3 — repro red without the fix (failures=2), green with it; suite 293 OK;
  the keyword matcher never yields sentiment-less feedback (nlu.py:190), so the keyword-only path is unchanged; only
  consolidation learns from sentiment. Minor, applied: blank lines. Minor, for the README known limits (step 4): when
  Claude says feedback with no sentiment but the keyword matcher heard one (e.g. "a bit cold" -> negative), the
  keyword matcher's sentiment isn't used, so an under-classified complaint is neutral with no staff alert (before
  this task it was positive: not a regression). Not changed: "letting me know about everything" wording with no dish;
  the simulated customer doesn't recognise the neutral reply (reachable only on Claude's path).
Step 3 committed.
Last verify (step 4): before: dod.sh "DOD FAIL: README.md doesn't document the agreement rule". After: README main
  flow ("One guess never has a lasting effect" under "Each customer message": payment, no allergies, neutral feedback;
  keyword-only path unchanged), learning table (neutral row), understanding failures (three rows), validated
  scenarios (new section for tests/test_corroboration.py, every test named), known limits (the bill shown again
  for payment words the keyword matcher doesn't know; asked again for allergy answers it doesn't know and later in
  the meal; a skip or decline the keyword matcher hears only as such ("skip", "that's all") re-asked on Claude's
  path; an under-classified complaint is neutral; the keyword matcher's
  own "can I pay by card?"). `bash .harness/dod.sh` -> "DOD PASS", exit 0.
Reviewer (step 4 + final, round 1): STEP 4 REJECT — rejections 1/3 — FINAL REJECT (rests only on step 4). Blocking:
  the known-limits sentence said a plain "no" is re-asked on Claude's path; it isn't (the keyword matcher hears
  no/none/nope as "no allergies" while the question is open: nlu.py:147-149); what is re-asked is "skip", "that's
  all", "rather not". Minor: the "240 tests" count was stale (293 now). Final otherwise verified: repros red at
  69dc24d (failures=9, errors=1), 497ecdc (8), 8b1eb10 (2), green at 265b372; keyword-only path unchanged; nothing
  protected touched. Fixed: the sentence (and its STATUS echo); the test counts updated.
Reviewer (step 4 + final, round 2): APPROVE — rejections 1/3 — the new sentence verified by probe ("No"/"No
  thanks"/"Nope" count on both paths; "Skip"/"Rather not"/"That's all" re-asked on Claude's path); counts 293 / 68
  correct; nothing else changed since round 1. Minor, applied: long lines re-wrapped.
Reviewer (final, full diff vs Base 69dc24d): "FINAL: APPROVE" — repros red at 69dc24d (failures=9, errors=1), 497ecdc
  (8), 8b1eb10 (2), green at 265b372; root causes fixed in _merge_safety and _on_feedback; keyword-only path
  unchanged; safety.py, recommender.py, nlu.py, neurons/, requirements.txt, .claude untouched; no base test
  weakened; no new deps; AC1-AC4 met; suite 279 -> 293 "OK".
Final verify: `bash .harness/dod.sh` -> "DOD PASS", exit 0.
Next action: none for this task.
