State: PLANNING
Step: 0/4 — Base: claude/neurons-in-claude-code-9d8b41@6c10d3c
Task: a record that a path constraint reads is refused when it mentions a neuron of a type the constraint's paths never end at, and a refused `open_episode` writes nothing (bug fix in `neurons/episodes.py`).
Previous task: absent-against-fix, COMPLETE, archived in .harness/archive/absent-against-fix/.
Why: found by using the brain from Claude Code. See docs/validation/NEURONS_IN_CLAUDE_CODE.md, findings 1 and 2.
    - Finding 1: an agent wrote down the area it must not touch (`area:apps`) instead of the neuron the rule reads (`scope:apps`). The record was accepted, and `constraint:task-scope` then vetoed nothing.
    - Finding 2: a refused open used up an id on the live `neurons-dev` brain.
Last verify (plan):
    - Repro on Base, in-process, with a repo-like graph:
        - "wrong-type mention ACCEPTED", then `commit(area:apps)` succeeds;
        - "refused open wrote 1 event(s); next id t:0003" (t:0001 was opened before; the refused call took t:0002).
    - The same over MCP stdio: docs/validation/evidence/mcp-run2.txt, G1 and G4.
    - The same over HTTP: a refused `POST /episodes` is 400, and the next open returns `probe:0002`.
    - `bash .harness/dod.sh` on Base -> "DOD FAIL: brain.test_record_reach has 0 tests, needs at least 8" (exit 1). The scope and AST guards passed first.
    - The behavioural probe alone, on Base -> "DOD FAIL: a must_not_change record mentioning area:apps (an area, not a scope) was accepted" (exit 1).
    - Against a sketch of the step-2 fix (a type-based `_expected_mention_types` plus the `context.task` check moved before the counter), in throwaway worktrees since removed:
        - the probe passes (exit 0);
        - dod.sh's scope and AST guards accept the sketch and stop at the missing tests;
        - brain.test_episodes, brain.test_constraint_form, server.test_mcp, server.test_mcp_waiter and server.test_admin_rules -> Ran 148 tests, OK;
        - the full suite under the repo venv with the type check -> Ran 1093 tests in 189 s, OK.
Decisions for the owner before arming (the contract assumes these defaults):
    1. Check by type, not by reachability. A mention is valid when its type is the type of some FACT neuron that ends a path of a constraint reading that kind (the destination of a FACT synapse with the path's last relation). Exact reachability would refuse a guest's real allergy to `allergen:sesame` when no dish on today's menu contains sesame. That record must stay, so it vetoes a sesame dish added later.
    2. No grounds, no refusal. When no such synapse exists yet (an empty brain, or a pack that declares its rules before its facts), mentions are accepted as today.
    3. Path rules with `record` only (`path_hits_record`, 0.2.0 rules, and `path` with `record`). Kinds read only through `episode.records[...]` references in other shapes are compared as values, not path ends, so they are not checked.
    4. Two reaching rules for one kind give the union of their end types. A mention that is valid for either rule is accepted.
    5. Both bugs in one task. They share the rule "a refused write writes nothing, and a record can't silently veto nothing", and both are in `neurons/episodes.py`. Drop finding 2 from GOAL if you want them separate.
    6. This is a behaviour change to 0.3.0 (still unreleased), so it goes in 0.3.0's CHANGELOG next to the typo guard, not in a new version.
    7. Sibling task `claude/session-recovery-071dc2` (the repo brain, State PLANNING) is unaffected. Its `must_not_change` records mention `scope:` neurons, which is the expected type. Its AC3 (an unknown mention is `bad_request`) still holds.
Next action: the owner reviews .harness/ and arms the gate. Step 1 starts after approval.
