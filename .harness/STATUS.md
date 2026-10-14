State: COMPLETE
Step: 4/4 — Base: claude/amazing-pasteur-96iu4t@6437079b2643516243393cd1363303c37a70e4dc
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
Last verify (step 3): Target architecture (neurons/ brain package + usecases/waiter/, purpose as data: goal,
  role, task, signal neurons; generic episodes; UseCase contract; constraints beat learning at brain level;
  generic understanding) and A second use case (study tutor mapped row by row; the one addition it forces: an
  optional episode subject). No placeholders; in a scratch copy with "## Changes needed" stubbed, dod.sh reports
  only the 18 "no entry under 'Changes needed'" rows (step 4). 3,730 words.
Reviewer (step 3, round 1): REJECT — rejections 1/3 — blocking: (1) constraints only at suggestion time; unsafe
  orders (waiter.py:519) and late-allergy cancellation (waiter.py:310) unmapped, "every guarantee carries over"
  unsupported; (2) the tutor needs more than a subject: a reply check, and constraints reading the subject's past
  episodes (contradicted rule 3); (3) recommender.py unplaced and no candidate/score hook. Minor: "five new
  modules" (four); AgendaRule needs an output channel and generic pending suggestions; awareness hook; id
  migration; protect() must be data; name masking is new work; B06/B18/B19 not in the architecture.
  Fixed: constraints at four moments (suggest, act/commit, recheck on change, optional reply) reading facts and the
  episode's/subject's record, never learned weights; a guarantee-by-guarantee table (six); suggest.py + candidates/
  score hooks, ranking.py; say() output channel; pending suggestions and commitments in episodes.py; awareness hook;
  ids keep <kind>:<n>; protections as fact neurons; tests/brain + neurons/README + admin over a brain; "four new
  modules"; the tutor's two brain needs (subjects, reply check) stated, name masking as use-case work.
Last verify (step 3, round 2): dod.sh on a scratch copy with "## Changes needed" stubbed reports only the 18 "no
  entry under 'Changes needed'" rows; new citations verified with sed -n; 4,474 words; no placeholders.
Reviewer (step 3, round 2): APPROVE — rejections 1/3 — six guarantees mapped and checked against the code; tutor
  needs all mapped. Minor, carried into step 4 (same file): say how a subject's history survives storing away
  (per-subject summary vs keep vs recall); say how the brain knows constraint inputs changed (declared record
  kinds); "recording a suggestion any other way is refused" is an API convention unless a type guard is added;
  episodes.py labelled NEW and "(from waiter.py helpers)"; also cite tests/test_safety.py:25, :36, :77.
Step 3 committed.
Last verify (step 4): before: dod.sh "missing section: ## Changes needed". After: "DOD PASS" (exit 0). Changes
  needed: 13 prioritised changes, every non-IMPLEMENTED B named with files, effort and risk; total 17-25 days
  (sum of the per-step estimates, 17.5-24.5). Summary final (tally 1/7/8/3). README links the review. Carried
  minors applied: B01 module list, B08 why COUPLED, B18 corrected with citations, B19 cites DESIGN_AUDIT.md:259,
  subject summary survives store-away, constraints declare record kinds they read, reserved-type guard for
  suggestions, episodes.py label, test_safety :25 :36 :77 cited. 5,800 words.
Reviewer (step 4 + final, round 1): STEP 4 REJECT — rejections 1/3 — FINAL REJECT (depends on step 4). Blocking:
  B18 claimed only the graph core has waiter-free tests (MaskTest, tests/test_privacy.py:15, has too); "steps 4-9
  in any order" contradicted their dependencies. Minor: step 2 vs 11 on moving the waiter; missing use-case files in
  steps 3/8/9; reserved suggestion type owner (episodes vs suggest); Summary module list lacked store; subject
  history read from "past episodes" in two places vs the summary; summary written via outcomes (learned) clashes
  with constraints-never-read-learned; step 1 "against today's code"; one long line.
  Fixed: B18 cites both; explicit dependency list (4<5<6<7, 5<8, 9/10 after 2, 11 after 3-10, 12 after 11, 13
  last); step 2 = neurons/ with re-export shims, waiter stays until step 11; files added; suggest.py owns the type
  (architecture updated); Summary lists all eight modules; subject summary written by a new optional summarize
  hook as plain facts; subjects moved to step 12; step 1 says what runs now vs later; paragraph rewrapped; steps
  7/10 move orchestrator/admin into neurons/.
Last verify (step 4, round 2): dod.sh "DOD PASS"; 6,041 words (wc -w; earlier written as 6,035).
Reviewer (step 4, round 2): APPROVE — rejections 1/3.
Reviewer (final, full diff vs Base 6437079): "FINAL: APPROVE" — AC1-AC5 met; ~80 citations checked; only
  .harness/, README.md and docs/BRAIN_INDEPENDENCE.md differ from Base; suite "Ran 193 tests ... OK".
Final verify: `bash .harness/dod.sh` -> "DOD PASS", exit 0.
Follow-ups (minor, not changed after approval):
  - "What the tutor writes" should list the summarize function.
  - Change 2's risk line still says import paths change everywhere (the shims keep them working).
  - Change 7 should say the orchestrator's CLI Waiter import and waiter argument move out of neurons/.
  - Change 3 runs on the waiter's order lines as commitments until change 5 makes them the brain's.
  - Changes 6 and 7 use outcomes/awareness as plain callbacks until the contract (change 11), like say in 8.
  - Lines 224, 317 and 434 exceed the ~120-column wrap; trailing space on 392.
  - Method's import check runs from the repository root; the subject summary should name its layer.
Next action: none for this task.
