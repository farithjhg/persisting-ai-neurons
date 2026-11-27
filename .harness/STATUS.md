State: COMPLETE
Step: 4/4 — Base: claude/neurons-in-claude-code-9d8b41@6c10d3c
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
Approved: the owner armed the gate (approve.sh) on 2026-11-27.
Last verify (step 1): `PYTHONPATH=.:tests .venv/bin/python -m unittest brain.test_record_reach server.test_record_reach_api` on Base's neurons/ -> Ran 18 tests, FAILED (failures=14, errors=0).
    - The 12 failing tests are all new behaviour: 6 brain wrong-type tests (8 failures: 3 subtests in one of them), 2 brain refused-open tests, and over HTTP and MCP one wrong-type and one refused-open test each.
    - Failure reasons: "ValueError not raised" (wrong type accepted), "9 != 7" / "11 != 10" (graph.seq after a refused open), "'visit:0002' != 'visit:0001'" (the id was used up), and an HTTP record answered 200 instead of 400.
    - Passing on Base, as designed (they pin today's behaviour): a valid task opens; the right type vetoes; an expected type nothing reaches yet is accepted; kinds with no path rule are unchanged; the existence and case checks; with no synapse to judge by, mentions are accepted.
Reviewer (step 1): APPROVE - rejections 0/3 - "The tests cover every test-covered part of AC1 to AC4. On Base they fail for the reasons STATUS.md gives. A minimal fix that matches GOAL's Definitions makes all 18 pass." Minor applied: the failing-test breakdown (6 brain wrong-type tests, not 7). Minor kept for step 2: the message test needs the types printed with repr (['scope'], 'area').
Last verify (step 2):
    - brain.test_record_reach + server.test_record_reach_api -> Ran 18 tests, OK.
    - brain.test_episodes, brain.test_constraint_form, server.test_mcp, server.test_mcp_waiter, server.test_admin_rules -> Ran 148 tests, OK.
    - Full suite under the repo venv -> "Ran 1111 tests in 192.791s / OK".
    - bash .harness/dod.sh -> the scope and AST guards, the test counts, the unit tests and the behavioural probe pass. It stops at "DOD FAIL: neurons/README.md gains no line about the mention type rule" (step 3).
    - The fix:
        - a new `_expected_mention_types(graph, kind)` (rules whose record is the kind and that have paths, the last relation of each path, the types of that relation's FACT destinations);
        - `record` refuses a mention of another type when that set is non-empty, printing the types with repr;
        - `open_episode` checks `context.task` before it reads or writes the counter (the check also used to run after creating the counter neuron on a first open).
Reviewer (step 2): APPROVE - rejections 0/3 - "The fix sits in the engine's `record` guard, the same place as the 0.3.0 existence check. ... Moving the task check cannot change any accepted call's result."
    - Minors applied: destinations count only when they are FACT-layer neurons (as GOAL's Definitions say); the message names every wrong mention, not only the first. After them: dod.sh's 166 unit tests OK, and it stops at the README check as before.
    - Minor left: the helper scans graph.edges once per constrained record with mentions (the same order of cost as `record`'s existing `constraint_record_kinds`). A per-relation index is a later optimisation.
Last verify (step 3): bash .harness/dod.sh -> "DOD PASS" (exit 0).
    - README: the `record` row states the type rule, and the `open_episode` row says a bad `context["task"]` is refused, writes nothing and uses up no id.
    - CHANGELOG 0.3.0: two Fixed entries, and the typo-guard Changed entry gains the wrong-type case.
Reviewer (step 3): APPROVE - rejections 0/3 - "The step 3 doc lines match the code in `neurons/episodes.py`, AC5's docs part is met, and nothing outside GOAL's scope changed."
    - Minors applied: the README `record` row no longer repeats "When a constraint reads" and says "some such rule" (the union); the CHANGELOG says a *string* `context.task`, and that the destinations must be FACT neurons.
    - After them, bash .harness/dod.sh -> DOD PASS.
Last verify (step 4):
    - Full suite under the repo venv -> "Ran 1111 tests in 193.572s / OK".
    - bash .harness/dod.sh -> DOD PASS (exit 0).
Reviewer (final): APPROVE - rejections 0/3 - "I re-ran everything myself: dod.sh ends in DOD PASS with exit 0, the full suite passes (1111 tests), and the 18 new tests give 14 failures against Base's code."
    - Evidence quoted: Base repro from `git archive 6c10d3c` plus the new tests -> "Ran 18 tests in 2.042s / FAILED (failures=14)"; the worktree full suite -> "Ran 1111 tests in 194.077s / OK".
    - Minors applied after the verdict:
        - the refusal says a wrong-type mention "can never be a path end" instead of "would veto nothing" (also true for present/all_in rules);
        - the validation report no longer says the task awaits approval.
      After them: the two new test modules OK, and dod.sh -> DOD PASS.
    - Minors left:
        - the helper counts only FACT-layer destinations, while `_fact_paths` follows FACT synapses to any layer (as GOAL defines; it differs only for a FACT synapse to a non-FACT neuron);
        - the O(E) scan per constrained record (a per-relation index later).
Next action: none for this task. Branch claude/neurons-in-claude-code-9d8b41 is not pushed. Open a PR when the owner wants it.
Follow-ups (from docs/validation/NEURONS_IN_CLAUDE_CODE.md, not in this task):
    - a local `pack load --brain DIR`;
    - consult tools over MCP;
    - inline candidates ignore FACT priors;
    - no lookup from a file path to a neuron;
    - document the reserved `context.task` key more prominently;
    - a PreToolUse hook;
    - a path rule whose `against` is an `episode.records[K]` reference is not covered by the type check.
