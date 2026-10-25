State: IN_PROGRESS
Step: 2/7 - Base: feat/live-brain-observability@9f16f6c
Task: Storage integrity: torn log tail and single-writer ownership in neurons/store.py (first production-readiness phase).
Current work: step 1 - regression tests written first: tests/brain/test_store_integrity.py (torn tail: defect 1 reproduction, repeated torn cycles, parsable tail without newline, CRLF torn between CR and LF; CorruptLogError with path and line 4, byte-identical files; public errors; Base format-1 directories with CRLF and LF lines; node-event keys; SNAPSHOT_FORMAT 1) and tests/brain/test_store_lock.py (defect 2 across two processes, same-process second open, files readable while held, release on close and idempotent close, refused open releases, killed holder, server and MCP CLIs on a held brain). Gate armed by the human (sha256 -c .harness/.approved OK; .harness/active present).
Last verify (step 1, after review-1 fixes): both modules on the unchanged code -> Ran 15 tests in 23.867s / FAILED (failures=10, errors=1):
    torn tail: "'n:2' not found ... the acknowledged write n:2 was lost on reopen"; repeated cycles: ERROR json.decoder.JSONDecodeError (brain no longer opens); parsable tail without newline and CRLF torn tail: "'ghost' unexpectedly found"
    corruption and public errors: "neurons.store.CorruptLogError is missing" / "neurons.store.BrainLockedError is missing"
    lock: "a second process opened a held brain; acknowledged writes lost on reopen: ['a:2']"; same-process: "Exception not raised"; CLIs: "neurons.server started serving a brain another process holds", "neurons.mcp must exit non-zero"
    passing on Base, as guards: format-1 directories, SNAPSHOT_FORMAT, files readable while held, release on close, refused open releases, killed holder
Defects re-verified on Base with disposable temp-dir probes (2026-10-25, first at e2d2908; neurons/store.py unchanged at 9f16f6c):
    torn tail: n:2 written after appending '{"seq":' and reopening -> lost on reopen; after n:3, n:4 -> JSONDecodeError: Expecting ',' delimiter: line 2 column 1 (char 117)
    two writers: seqs on disk [1, 2, 2]; reopen nodes ['a:1', 'b:1'] (a:2 lost); same-process double open also allowed
dod reachability: a disposable prototype of the fix in a scratch copy (not kept, not part of this proposal) made every probe pass ("probes: OK"); dod then stopped at the first missing test file, as expected. With that prototype the dod compatibility modules passed, except tests/test_privacy.py while the Windows lock covered byte 0 of the lock file (PermissionError reading it). With the lock beyond the file's content it passed. GOAL and dod now require this.
Baseline: full discovery on Base: 670 tests, 4 failures + 1 error, 5m23s on Windows (the four SIGTERM CLI tests and test_a_taken_port_exits_non_zero). No existing test opens a brain directory twice in one process, so refusing a same-process second open breaks nothing. dod compatibility subset on Base: about 40 s; fault-test target about 60 s (bound 120 s).
Reviewer (step 1): APPROVE - rejections 1/3 - "Both blocking items from my first review are fixed. The red baseline reproduces on the unchanged code"
UNVERIFIED: advisory locks on AWS EFS (cross-task exclusion, lease expiry after a task dies without closing, interaction with the deployment circuit breaker); needs the deployed check in GOAL.
Product readiness: NOT ESTABLISHED.
Next action: step 2 (torn-tail repair and CorruptLogError in neurons/store.py, exported from neurons/__init__.py).
