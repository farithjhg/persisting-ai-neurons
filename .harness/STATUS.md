State: PLANNING
Step: 0/4 — Base: claude/absent-against-fix@eaf438e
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
Reviewer: none yet.
Next action: the owner reviews .harness/ and arms the gate. Then step 1 (tests first).
