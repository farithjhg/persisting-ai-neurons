State: PLANNING
Step: 0/4 — Base: ccr-fa303f62-wpt6m2@e2ee376cd6bea796e60c5d20a66f740be42a6fb8
Previous task (brain-independence review) COMPLETE; its harness files are in git history at 15c2a2b.
Task type: refactor (phase 0 of docs/BRAIN_CORE_ROADMAP.md: split the brain core out of the waiter).
Last verify (step 0): `bash .harness/dod.sh` FAILS as expected: "DOD FAIL: neurons/__init__.py does not exist".
  Later checks dry-run on today's code (first block removed) also fail for the right reasons: neurons missing,
  "importing waiter_brain.graph loads waiter_brain.waiter: True", no tests/brain/, no pyproject.toml.
  The existing-tests command used by dod.sh gives "Ran 193 tests ... OK (skipped=1)" today.
Next action: human reviews .harness/ and approves; then step 1.
