State: IN_PROGRESS
Step: 3/4 — Base: claude/amazing-pasteur-96iu4t@6437079b2643516243393cd1363303c37a70e4dc
Previous task (masking + staff channel) COMPLETE; its harness files are in git history at 39caf52e51755ce686686046d27886780edf81b3.
Task type: document (review of brain independence; no code change).
Before approval (human: "go"): test-only fix closing the files tests/test_privacy.py reads (ResourceWarning
  seen on the human's machine); Base moved to that commit (6437079), so dod.sh's "no code or test changed"
  check starts after it.
Last verify (step 0): dod.sh FAILS as expected: "DOD FAIL: docs/BRAIN_INDEPENDENCE.md does not exist".
Approval: the human answered "go" in chat after being offered "tell me to go ahead without the gate": proceed
  with the gate NOT armed; the protocol is followed manually (reviewer after each step, commit only after APPROVE,
  COMPLETE only with dod.sh green and a final APPROVE).
Last verify (step 1): before: dod.sh "DOD FAIL: docs/BRAIN_INDEPENDENCE.md does not exist". After writing Summary
  (interim), Method and Module inventory: in a scratch copy with the remaining headings stubbed, dod.sh reports
  only the B01-B19 rows (step 2): every inventory row has one class, its imports match the code (AST), and every
  citation exists. Hand check: importing waiter_brain.graph loads waiter_brain.restaurant, .nlu, .waiter and others
  (the package __init__ imports the waiter).
Reviewer (step 1): APPROVE — rejections 0/3 — all 16 rows' imports match an AST walk (incl. function-level),
  27 citations verified, classes accepted (2 BRAIN / 7 MIXED / 7 USE-CASE). Minor, carried into step 2 (same
  file): proactive tick calls Waiter privates (_pending, _expire_pending, say_proactively) and reads visit props;
  RULES is a fixed global; orchestrator's needs_attention reads waiter props, dormant_menu_items, consolidate
  hard-wired, Waiter import is CLI-only; graph wording (visit history, serving a guest); Intent fields are
  restaurant-shaped, [card] case in nlu, intent catalogue and kind/category enums in llm; anthropic SDK imported in
  llm.py/customer.py (B09); consolidation course categories hard-coded; Summary should list what loads, not
  "the whole waiter".
Step 1 committed.
Last verify (step 2): before: dod.sh "missing section: ## Requirement-by-requirement". After: in a scratch copy
  with the step-3/4 headings stubbed, dod.sh reports only "no entry under 'Changes needed'" for the 18 non-
  IMPLEMENTED rows (step 4): every B row has exactly one verdict and every citation exists; inventory still
  matches the code. Tally: IMPLEMENTED 1, PARTIAL 7, COUPLED 8, MISSING 3. Carried-over step-1 minors applied
  to the inventory and Summary. "next links are never read": grep '"next"' finds only writes (seed and upgrade in restaurant.py), no reads.
Reviewer (step 2): APPROVE — rejections 0/3 — ~45 citations checked, tally matches, verdicts defensible (B03,
  B10, B11, B17 challenged and upheld). Minor, carried into step 4 (same file): B18 overstates direct tests
  (PersistenceTest uses BrainTestCase/Waiter; cite tests/test_crud.py:57, tests/helpers.py:25); B01's module list
  should match the Summary (+consolidation, privacy, store); B19 should cite docs/DESIGN_AUDIT.md:259; B08 should
  say why COUPLED not PARTIAL. Not applied (verified wrong): "citations ~1 line off" — sed -n shows graph.py:125,
  waiter.py:68, waiter.py:657 and graph.py:181 are exactly the lines described.
Step 2 committed.
Next action: step 3 (target architecture and a second use case)
