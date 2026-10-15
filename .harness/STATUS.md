State: PLANNING
Step: 0/4 — Base: brain-server-task-1@69dc24dbdce453606915b11f9620ed77920f32b7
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
Next action: human approval of .harness/ (GOAL, PLAN, dod.sh), then step 1 — payment needs agreement (repro first).
