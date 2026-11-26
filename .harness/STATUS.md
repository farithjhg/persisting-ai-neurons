State: IN_PROGRESS
Step: 1/4 — Base: claude/absent-against-fix@eaf438e
Task: a `path` rule with `expect: "absent"` can be declared with `against` instead of `record` (bug fix in `neurons/episodes.py` `_rule`).
Previous task: Outcome evidence on learned answers, COMPLETE, archived in .harness/archive/outcome-evidence/.
Why: unblocks `claude/session-recovery-071dc2` (repo brain), whose GOAL fixes `constraint:human-only` as an against-only absent rule and may not change `neurons/`.
Last verify (plan):
    - Repro on Base: declare_constraint(g, "constraint:human-only", paths=[["guarded_as"]], shape="path", expect="absent", against="guard:human-only", owner="usecase:repo", on_fail="refuse") -> "ValueError: record kind must be a non-empty string, got None".
    - bash .harness/dod.sh on Base -> "DOD FAIL: brain.test_constraint_form.AbsentAgainstTest has 0 tests, needs at least 5" (exit 1). The scope guard passed first.
    - The probe section alone on Base -> "DOD FAIL: the against-only absent rule is refused: record kind must be a non-empty string, got None".
    - The probe against a sketch of the step-2 fix, in a throwaway worktree (since removed) -> "DOD PASS"; brain.test_constraint_form + server.test_admin_rules stay OK there.
    - The dod's test modules on Base: Ran 150 tests in ~30 s, OK.
Decisions for the owner before arming (the contract assumes these defaults):
    1. (Owner accepted in chat, 2026-11-26.) "Exactly one of record or against" is relaxed to "at least one". Existing tests already declare absent rules with both (tests/brain/test_constraint_form.py `against="episode.records"`, tests/server/test_admin_rules.py `against="x"`), and existing tests may only gain lines. With both, `record` keeps winning in evaluation, as today. present/all_in accept both too.
    2. With no record, `against` must be a non-empty string or a non-empty list of non-empty strings. That is stricter than `_enforced_by` (any str or list), so an empty reference can't declare a rule that never vetoes.
    3. No check that `against` names an existing neuron or record kind (no rule kind does that today).
    4. `neurons/README.md` is added to the doc scope: its declare_constraint paragraph says "for `absent` the `record` kind".
    5. A new branch `claude/absent-against-fix` from eaf438e (main's tip) holds this task; the worktree's original branch is left alone.
Last verify (step 1): brain.test_constraint_form + server.test_admin_rules on Base -> Ran 45 tests, FAILED (failures=14, errors=4). All 18 are the new tests: the 4 brain declaration/veto/replay tests error with "record kind must be a non-empty string, got None"; the HTTP declare and veto tests get 400; both refusal tests (brain and HTTP) fail on Base on the message only (Base refuses, but its error does not name `against`). Passing on Base, as designed: test_path_hits_record_still_needs_a_record and test_a_rule_with_both_record_and_against_is_stored_as_before_and_record_decides (they pin existing behaviour). Every existing test passes. Test files only gained lines (+95, +45).
Plan note (step 1): the refusal tests also assert the error names both `record` and `against`, so they are red on Base too (PLAN said they would pass there); this matches GOAL's refusal rule.
Reviewer (step 1): APPROVE - rejections 0/3 - "Each test-covered part of AC1 to AC5 has a test. The tests that should fail on Base fail for the right reason, the two that pin existing behaviour pass, and every assertion can be met by the step-2 fix in PLAN.md." Minor applied: the HTTP refusal loop also covers [3] and {"a": 1}. Minors left as they are: `True` in the brain loop (consistent with GOAL), g.seq checked once after the subtests.
Next action: reviewer on step 1, then step 2 (the fix in _rule).
