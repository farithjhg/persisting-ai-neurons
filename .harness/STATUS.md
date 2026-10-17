State: IN_PROGRESS
Step: 0/6 — Base: claude/continue-session-7f6a6d@3fb351713db6c2c4ca74a1f4cfbb15415258d0d5 (main after PR #4; tag v0.1.0)
Previous task (the brain as a library, v0.1.0) COMPLETE; its harness files are in git history at 55545d2. The human
  confirmed on 2026-10-17: v0.1.0 tagged and pushed (annotated tag 803facb -> 3fb3517), and "plan the HTTP wrapper
  (T8) next ... a service with a client for TypeScript, which ai-waiter-pro needs because its backend is Node.js".
Task type: feature. T8 from docs/BRAIN_SERVER_DESIGN.md, reduced to what the library 0.1.0 can serve (the ADR's
  library-first amendment: the wrapper "adds no behaviour the library lacks"), plus a TypeScript client.
Already true at Base: the library (EpisodeBrain, Vetoed, EpisodeClosed, AlreadySettled; idempotency keys stored with
  the episode; graph.lock is an RLock; graph.log.count counts events) and the waiter's stdlib HTTP server as the
  pattern (waiter_brain/server.py, admin token checked with secrets.compare_digest). Node v24.12.0 and npm are on this
  machine; tsc is not installed globally (it comes as a pinned devDependency).
Decisions in this plan the human should confirm on approval:
  (1) The server ships inside the `neurons` wheel as `neurons.server` (one install, `python -m neurons.server`), and
      the release is 0.2.0, rather than a separate package.
  (2) Seeding stays in Python: facts, constraints and signals are declared with the library before the server starts.
      The admin API over HTTP (T7) is a non-goal, so ai-waiter-pro needs a small Python seed script until T7 or the
      brain setup format (roadmap item 2). Say if T7 should be folded in instead.
  (3) Routes the library can't back are not served: `advance`, `query` suggestions, `advice`, `depends_on`. A
      `withdraw` route is added (the library has it; the design's table didn't).
  (4) The error table fixes the ValueError split the ADR left open: 400 malformed, 422 a missing neuron or a bad
      prior, 409 `idempotency_conflict` for a key reused for another operation (no row in the design before).
  (5) The client is ESM, compiled to JS + .d.ts, distributed for now as an `npm pack` tarball; how ai-waiter-pro
      installs it (tarball in a release, GitHub Packages, or a git dependency) is decided after review, not here.
Last verify (step 0): `bash .harness/dod.sh` FAILS as expected (1.9 s): "DOD FAIL: neurons/server.py doesn't exist".
  Every embedded probe compiles ("5 blocks compile"). Each later section, dry-run alone against Base, fails on the
  missing work: imports "no tests in tests/http/"; server probe "import: ModuleNotFoundError("No module named
  'neurons.server'")"; CLI "No module named neurons.server"; package "version: dist 0.1.0", "no neurons/server.py",
  the README missing NEURONS_BRAIN_TOKEN, idempotency_conflict, Retry-After, clients/typescript; client
  "clients/typescript/package.json doesn't exist"; suite "the suite didn't grow: 390 tests (base 390)".
Approval (2026-10-17): the human ran approve.sh in this worktree ("Harness armed") and said "Go"; the five decisions
  above are taken as accepted as written.
Blocked (step 1, before any code): GOAL.md and dod.sh put the server tests in tests/http/. The suite runs
  `unittest discover -s tests -t tests`, so tests/http/__init__.py makes `http` a top-level package that shadows the
  standard library's http (http.client, http.server). Reproduced in a scratch copy: a test in tests/http/ doing
  `import http.client` gives "Ran 1 test ... FAILED (errors=1)". dod.sh and GOAL.md can't change after approval.
Proposed fix: rename tests/http/ to tests/server/ in GOAL.md (scope line), PLAN.md (steps 1-3) and dod.sh (section 1:
  the glob "tests/http/test_*.py", its message, and the allowed own-import name "http" -> "server"); nothing else
  changes. Then the human re-runs approve.sh in this worktree.
Rename (2026-10-17, on the human's word: "rename tests/http/ to tests/server/ in GOAL.md, PLAN.md and dod.sh and
  change nothing else"): done in those three files (GOAL scope line, PLAN steps 1-3, dod.sh section 1's glob, message
  and allowed own-import name). State set back to PLANNING so approve.sh can re-arm.
Re-approval check (2026-10-17): the human said "I re-ran approve.sh in the worktree", but .harness/.approved was
  still the 23:16:21 one, `shasum -c` FAILED for dod.sh and GOAL.md, State stayed PLANNING; reported, not started.
Constraint contract (2026-10-17): PR #5 merged docs/CONSTRAINT_CONTRACT.md (`constraint/v1`, proposed, docs only) into
  main as 8e686b6, after this Base. Read from origin/main; to be merged into this branch with the step 1 commit (the
  sync refuses while the harness files are uncommitted). The human's decision: "Keep T8's GOAL and dod.sh as
  approved. Record the contract in PLAN.md and STATUS.md as constraints on two later tasks: T7 (the admin API)
  follows constraint/v1 and its owner rule; a library task (0.3.0) adds structured verdicts and as_of, which the
  wrapper then passes through as extra fields. One condition for T8: every 409 body, vetoed entry and conflict is a
  JSON object (for example {"item", "reason"}), never a bare string". Recorded in PLAN.md ("Constraints on later
  tasks"). The condition already holds: GOAL's error shape is an object for every status including 409; the library
  returns vetoed entries as {"item", "reason"} (neurons/episodes.py:334) and conflicts as {"commitment", "item",
  "reason"} (neurons/episodes.py:297), and the wrapper passes them through.
Next action: the human re-runs approve.sh in this worktree; then step 1.
