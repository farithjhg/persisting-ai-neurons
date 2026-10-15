State: PLANNING
Step: 0/5 — Base: brain-server-task-2@7b758b054a9a7d9ee0dc239459e1f96235590991
Task: brain-server task 2 — T1 of docs/BRAIN_SERVER_DESIGN.md "Next tasks": constraints as data (review change 3).
  neurons/constraints.py (three rule shapes, four moments, FACT walk and EPISODIC records only), neurons/suggest.py
  (the only way to record a suggestion; reserved type guarded in the graph), protections as fact neurons, the
  waiter's allergen rule seeded with both paths, _place/_declare/_suggest_item deciding through the brain.
Previous task (brain-server task 1: neurons package + brain-only tests + the design) COMPLETE on branch
  brain-server-task-1; its harness files are in git history at 7b758b0. This branch is cut from it.
Environment (before planning): `python3 -m unittest discover -s tests -t tests` → "Ran 240 tests ... OK" (Python 3.13.14);
  `python3 demo.py` runs to the end in 3 s.
Guardrails (nxl-ea): no rule fires (in-process library code, no endpoint/store/PII copy); ADVISE ARCH-DEC-02 recorded
  in PLAN.md (the rule-shape vocabulary is the design's "Constraints as data", implemented as written).
Last verify (step 0): `bash .harness/dod.sh` → "DOD FAIL: neurons/constraints.py does not exist" (exit 1), as expected.
  Dry runs of the later sections against today's code: the must-not-change diff is empty, the four safety test files
  are intact, every base test is present by name, `git archive` of the base extracts; the probe script (two visits:
  allergy before and after ordering, a refused brownie, a declined and an accepted suggestion, the bill) is
  deterministic across two runs, writes 215 non-FACT events and contains "recommendation", "declares_allergy",
  "cancelled": true and "ordered"; the mutation runner loads test_safety and a tests/brain module by name (31 tests OK);
  the fakes.py seed() AST comparison finds the function. The mutation and seeded-rule checks can only run once the
  modules exist (steps 2–4).
Approval: the gate (approve.sh) does not arm from this app; as in the previous tasks the human approves the plan in
  chat and the protocol is followed manually (one step at a time, reviewer after each step, commit only after APPROVE,
  COMPLETE only when dod.sh is green and the final review approves).
Waiting (owner's decision, relayed by the starting session on 2026-10-15): the PR 3 bug-fix task (abandoned visits,
  learning from actions, long-term memory) runs first on brain-server-task-1 in a separate worktree; it changes
  neurons/graph.py (LONG_TERM_AT/LONG_TERM_SHARE floor on learned weights, peak in events and snapshot),
  waiter_brain/waiter.py (abandon_visit, outcome on visits), orchestrator.py and consolidation.py. T1 starts Phase 2
  only after that task is done and this branch is re-based on its tip: then Base (here and in dod.sh), the base test
  count (240) and the probe comparison are re-checked. The T1 regions of graph.py and waiter.py do not overlap it.
Approval: the human approved the plan in chat ("I approve the plan. Start Phase 2 once brain-server-task-1 is done and
  the branch is re-based, following the protocol manually."); the gate is NOT armed, the protocol is followed manually.
Next action: wait for the starting session's message that brain-server-task-1 is done; re-base brain-server-task-2 on
  its tip, update Base here and in dod.sh, re-run the baseline (suite count, dod.sh fails only at the first check),
  then Phase 2 step 1.
