State: PLANNING
Step: 0/7 - Base: feat/live-brain-observability@9f16f6c
Task: Storage integrity: torn log tail and single-writer ownership in neurons/store.py (first production-readiness phase).
Current work: proposed GOAL.md, PLAN.md, dod.sh and STATUS.md written in .harness/proposed-storage-integrity/; no implementation changed. Drafted in worktree claude/gifted-wing-6a3b1e because the session could not write into the main checkout; copy the folder into the main checkout's .harness/ to use it.
Defects re-verified on Base with disposable temp-dir probes (2026-10-25, first at e2d2908; neurons/store.py unchanged at 9f16f6c):
    torn tail: n:2 written after appending '{"seq":' and reopening -> lost on reopen; after n:3, n:4 -> JSONDecodeError: Expecting ',' delimiter: line 2 column 1 (char 117)
    two writers: seqs on disk [1, 2, 2]; reopen nodes ['a:1', 'b:1'] (a:2 lost); same-process double open also allowed
Last verify (plan): CLAUDE_PROJECT_DIR=<main checkout @9f16f6c> bash dod.sh -> exit 1 in 21s:
    DOD FAIL: BrainLockedError is absent from neurons.store or not exported from neurons
    DOD FAIL: CorruptLogError is absent from neurons.store or not exported from neurons
    DOD FAIL: torn tail: acknowledged write n:2 was lost on reopen
    DOD FAIL: torn tail: brain unopenable or write failed: JSONDecodeError: Expecting ',' delimiter: line 2 column 1 (char 117)
    DOD FAIL: mid-file corruption raised JSONDecodeError, not CorruptLogError
    DOD FAIL: lock: a second process opened a brain another process holds
    DOD FAIL: lock: server CLI started serving a brain another process holds
    DOD FAIL: lock: a second open in the same process was allowed
  The format-1 and refused-open probes pass on Base, as they must.
dod reachability: a disposable prototype of the fix in a scratch copy (not kept, not part of this proposal) made every probe pass ("probes: OK"); dod then stopped at the first missing test file, as expected. With that prototype the dod compatibility modules passed, except tests/test_privacy.py while the Windows lock covered byte 0 of the lock file (PermissionError reading it). With the lock beyond the file's content it passed. GOAL and dod now require this.
Baseline: full discovery on Base: 670 tests, 4 failures + 1 error, 5m23s on Windows (the four SIGTERM CLI tests and test_a_taken_port_exits_non_zero). No existing test opens a brain directory twice in one process, so refusing a same-process second open breaks nothing. dod compatibility subset on Base: about 40 s; fault-test target about 60 s (bound 120 s).
Reviewer: not started.
UNVERIFIED: advisory locks on AWS EFS (cross-task exclusion, lease expiry after a task dies without closing, interaction with the deployment circuit breaker); needs the deployed check in GOAL.
Product readiness: NOT ESTABLISHED.
Next action: the human archives the completed trust-core contract in .harness/ (State: COMPLETE at 9f16f6c; check that .harness/active is gone), copies GOAL.md, PLAN.md, dod.sh and STATUS.md from this folder into .harness/, runs .claude/harness/approve.sh, and says go.
