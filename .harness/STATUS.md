State: PLANNING
Step: 0/4 — Base: claude/amazing-pasteur-96iu4t@6437079b2643516243393cd1363303c37a70e4dc
Previous task (masking + staff channel) COMPLETE; its harness files are in git history at 39caf52e51755ce686686046d27886780edf81b3.
Task type: document (review of brain independence; no code change).
Before approval (human: "go"): test-only fix closing the files tests/test_privacy.py reads (ResourceWarning
  seen on the human's machine); Base moved to that commit (6437079), so dod.sh's "no code or test changed"
  check starts after it.
Last verify (step 0): dod.sh FAILS as expected: "DOD FAIL: docs/BRAIN_INDEPENDENCE.md does not exist".
Next action: the human reviews .harness/ and approves.
