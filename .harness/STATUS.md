State: PLANNING
Step: 0/6 — Base: brain-server-task-1@8de3d596eb44c9da05e983a30e78abed4237b621
Previous task (long-term memory needs 5 distinct visits) COMPLETE; its harness files are in git history at 8de3d59.
  PR #4 (brain-server-task-1 -> main) is open.
Task type: feature (the first usable slice of the episode API from docs/BRAIN_SERVER_DESIGN.md: T1/T3/T8 subset,
  in-process contract + HTTP, transport-independent so a later task can run it on AWS Lambda).
Needs the human's word on approval: ADR-0001 is "Status: proposed"; the design says the HTTP API (T8) waits for its
  acceptance, and dod.sh requires "Status: accepted". Approving this plan should state that ADR-0001 is accepted (with
  the deployment amendment step 6 adds); otherwise step 4 is BLOCKED.
Last verify (step 0): `bash .harness/dod.sh` FAILS as expected: "DOD FAIL: import: ModuleNotFoundError("No module
  named 'neurons.episodes'")". Both embedded probe blocks compile (15 and 218 lines). Suite at Base: "Ran 307 tests
  ... OK".
Next action: human approval of .harness/ (GOAL, PLAN, dod.sh) and of ADR-0001; then step 1 — declared constraints and
  signals (tests first).
