State: IN_PROGRESS
Step: 3/7 - Base: feat/live-brain-observability@9f16f6c
Task: Storage integrity: torn log tail and single-writer ownership in neurons/store.py (first production-readiness phase).
Current work: step 2 - neurons/store.py: the log is scanned as bytes; a committed line ends with a newline and bytes after the last newline are a torn tail, never applied; open_brain scans first (a corrupt committed line raises CorruptLogError, a json.JSONDecodeError naming the log path and line, before any file is touched), then copies a non-empty tail to a new events.jsonl.torn.<n> (O_EXCL, fsync), truncates the log to its last newline (fsync; directory fsync on POSIX), and only then opens the log for appending; appends stay in text mode, so line endings are as Base writes them. EventLog.close is idempotent. CorruptLogError exported from neurons.
Last verify (step 2):
    brain.test_store_integrity + brain.test_store + test_graph: Ran 38 tests in 1.101s / FAILED (failures=1) - only test_errors_are_public[BrainLockedError], which step 3 adds
    tests/brain discover: Ran 292 tests in 75.691s / FAILED (failures=5) - only the step-3 lock tests (same-process, defect 2, server and MCP CLIs) and the BrainLockedError subtest
    test_privacy, test_graph, server.test_knowledge, server.test_admin_facts, server.test_trust, server.test_mcp: Ran 87 tests in 35.865s / OK
Defects re-verified on Base with disposable temp-dir probes (2026-10-25, first at e2d2908; neurons/store.py unchanged at 9f16f6c):
    torn tail: n:2 written after appending '{"seq":' and reopening -> lost on reopen; after n:3, n:4 -> JSONDecodeError: Expecting ',' delimiter: line 2 column 1 (char 117)
    two writers: seqs on disk [1, 2, 2]; reopen nodes ['a:1', 'b:1'] (a:2 lost); same-process double open also allowed
dod reachability: a disposable prototype of the fix in a scratch copy (not kept, not part of this proposal) made every probe pass ("probes: OK"); dod then stopped at the first missing test file, as expected. With that prototype the dod compatibility modules passed, except tests/test_privacy.py while the Windows lock covered byte 0 of the lock file (PermissionError reading it). With the lock beyond the file's content it passed. GOAL and dod now require this.
Baseline: full discovery on Base: 670 tests, 4 failures + 1 error, 5m23s on Windows (the four SIGTERM CLI tests and test_a_taken_port_exits_non_zero). No existing test opens a brain directory twice in one process, so refusing a same-process second open breaks nothing. dod compatibility subset on Base: about 40 s; fault-test target about 60 s (bound 120 s).
Reviewer (step 2): APPROVE - rejections 0/3 - "All the verify runs give the results STATUS claims. My edge-case probes all behaved correctly". Recommended, carried into step 3: a test for mid-file corruption plus a torn tail (scan before repair), use the TORN constant, set CorruptLogError.lineno to the file line.
Reviewer (step 1): APPROVE - rejections 1/3 - "Both blocking items from my first review are fixed. The red baseline reproduces on the unchanged code"
UNVERIFIED: advisory locks on AWS EFS (cross-task exclusion, lease expiry after a task dies without closing, interaction with the deployment circuit breaker); needs the deployed check in GOAL.
Product readiness: NOT ESTABLISHED.
Next action: step 3 (exclusive lock, BrainLockedError, CLI one-liners) plus the step-2 recommendations.
