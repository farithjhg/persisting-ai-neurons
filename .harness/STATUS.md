State: COMPLETE
Step: 6/6 — Base: claude/continue-session-7f6a6d@3fb351713db6c2c4ca74a1f4cfbb15415258d0d5 (main after PR #4; tag v0.1.0)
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
Re-approval (2026-10-17): approve.sh re-run in this worktree; `shasum -c .harness/.approved` OK for dod.sh and
  GOAL.md, State IN_PROGRESS. Harness files committed (c6c70df); main 8e686b6 merged (d773027, docs only).
Last verify (step 1): tests/server/test_auth.py and test_cli.py first failed on import ("Ran 2 tests ... FAILED
  (errors=2)", no neurons.server). After the code: one failure on my own ordering (a 401's log line had no op, since
  the token was checked before routing; now the route is matched first, its 404 held until after the token check),
  then "Ran 18 tests ... OK"; full suite "Ran 408 tests ... OK (skipped=1)". dod.sh: imports, auth (403/401/200),
  health, unknown brain and route, and the log-line checks pass; it fails only on the episode routes (steps 2-3), e.g.
  "open: 404 {'error': 'no route POST /v1/brains/cafe/episodes', 'code': 'not_found'}".
Reviewer (step 1): REJECT — rejections 1/3 — BLOCKER: the log-line test was flaky because the line was logged after
  the response went out ("AssertionError: 4 != 5", 2/30 runs). MAJOR: the CLI SIGTERM test doesn't hit a request in
  flight or show the server's own writes survive (deferred to step 2, which has write routes). MINORs: readiness
  ignores lock_timeout (step 3), non-ASCII tokens could never match, the brain stayed open when binding failed, POST
  bodies unread (step 2), sleeps in the shutdown test.
Step 1 fixes: the line is logged before the response is sent (_respond computes, _handle logs then sends);
  LogLineTest 0/30 failures after (the reviewer's 2/30 before; my own 30 runs on the old code also gave 0/30, so the
  race was not reproduced here). Tokens must be printable ASCII without surrounding spaces, refused at start
  (make_server ValueError, CLI exits non-zero naming NEURONS_BRAIN_TOKEN); the received header is compared as latin-1
  bytes. The brain's log is closed when binding fails. The shutdown test waits on an Event set when the request
  reaches the brain's lock instead of sleeping. Against the pre-fix server the new token tests fail ("FAILED
  (failures=4, errors=1)"); the taken-port test passes on both (it pins the non-zero exit only). After:
  server tests "Ran 22 tests ... OK" eight runs in a row; full suite "Ran 411 tests ... OK (skipped=1)".
Reviewer (step 1, re-check): APPROVE — rejections 1/3 — "LogLineTest failures: 0/60"; "Ran 411 tests ... OK
  (skipped=1)". One new minor for step 2: log.exception on a 500 writes a second record (a traceback that could carry
  request data) to neurons.server; move it to a child logger or log only the exception type.
Carried obligations: step 2 reads every POST body (Content-Length, the 64 KB cap) before answering, 401 included;
  step 2 adds a CLI test that writes over HTTP and sends SIGTERM while a request is in flight; step 2 moves the 500
  traceback off the neurons.server logger; step 3 puts every lock acquisition, readiness included, behind
  lock_timeout and 503.
Plan adjustment (step 2): the 64 KB body cap and its 413 moved from step 3 to step 2, because reading every body
  before answering (a step 1 obligation) needs the cap; step 3 keeps idempotency, the 200-candidate 413 and 503.
Last verify (step 2): tests/server/test_routes.py and test_errors.py first failed against step 1 ("Ran 27 tests ...
  FAILED (failures=86)", subtests counted). After the code, one failure on my own test (json.dumps(1e400) writes
  Infinity, which is not JSON, so 400 was right; the test now sends 1e400 raw, which parses to inf: 422). The new CLI
  test (a POST half sent, SIGTERM, the rest sent: 201, exit 0, the episode there after a restart) passes 3/3. Full
  suite "Ran 439 tests ... OK (skipped=1)". dod.sh: the server probe times out on the 503 request (step 3: no lock
  budget yet); a scratch dry run without that request fails only on idempotency (step 3: "a repeated key replays",
  "a key reused for another operation", whose close then closes the episode and turns every later check into
  episode_closed).
Reviewer (step 2): REJECT — rejections 1/3 — BLOCKERs: a 400-digit integer prior was a 500 (OverflowError in
  math.isfinite), deeply nested JSON was a 500. MAJOR: an idle connection held up SIGTERM forever (no request timeout;
  server_close joins every handler). MINORs: a non-ASCII digit in Content-Length was a 500; every library KeyError
  was a 404; null treated unevenly across optional fields; the 409 veto body's extra "item" (README, step 6); an
  unauthenticated caller could make the server drain 1 MB; a misleading comment in the CLI test; qty beyond 2**53.
Step 2 fixes, each with a test seen failing first ("FAILED (failures=8, errors=1)" against the rejected code): a prior
  that overflows a float is 422 bad_prior; JSON nested more than 32 levels is 400 (the parser copes in 3.14, but the
  library's _masked recursed: RecursionError); Content-Length must be ASCII digits; only the library's "no ..."
  KeyErrors are 404, anything else a 500; null counts as absent for every optional field (missing for a required
  one); without the token a body is drained only up to 64 KB; qty is 1..2**53-1. Handler.timeout = request_timeout
  (default 30 s, --request-timeout): an idle connection no longer holds up SIGTERM, and a body that stops arriving
  gets 408 {"code": "timeout"} (a transport row the GOAL table lacks; additive, to be documented in step 6). A
  response the client is gone for is dropped without a traceback. The token is still compared once per request (the
  constant-time test caught a second comparison in a first attempt). Server tests "Ran 55 tests ... OK" twice.
Reviewer (step 2, re-check): APPROVE — rejections 1/3 — "server suite failures: 0/5", "Ran 445 tests ... OK
  (skipped=1)"; its edge probes now give 422/400/401 where they gave 500. Minors for later: 408 {"code": "timeout"}
  goes in the README's error table (step 6); an idle client makes SIGTERM wait up to --request-timeout (30 s), longer
  than Docker's 10 s grace: the default drops to 5 s in step 3 and the README says so (step 6).
Last verify (step 3): tests/server/test_limits.py first failed against step 2 ("Ran 8 tests ... FAILED (failures=23,
  errors=2)", subtests counted). Two of its tests passed on that run and were not seen failing: keys belong to one
  episode, and after a close only close replays; both hold when keys are ignored, so they pin behaviour rather than
  test the change. After the code: "Ran 8 tests ... OK"; full suite "Ran 453 tests ... OK (skipped=1)". dod.sh: the
  imports, the in-process server probe (AC1-AC4) and the CLI probe now pass; it fails at the package check (version
  0.2.0, the README), step 6. Design: Idempotency-Key on record/commit/settle/close only (400 elsewhere, ignored on
  GETs), 1-128 printable ASCII; a key another operation of the episode used is 409 idempotency_conflict, found by
  reading the keys the library keeps with the episode under the same lock; every route that touches the brain
  (readiness, list and read included) takes the lock within lock_timeout or answers 503 busy with Retry-After: 1;
  health needs no lock; the 200-candidate 413 is checked before the lock. --request-timeout now defaults to 5 s.
Reviewer (step 3): APPROVE — rejections 0/3 — "server suite failures: 0/5", "Ran 453 tests ... OK (skipped=1)";
  dod.sh fails only at the package check (step 6). Minors: _unused_key checks the type but not the EPISODIC layer
  (a FACT "episode" neuron gave 500 / a spurious 409); a negative --lock-timeout made every route 500; validation
  runs before the replay (a neuron deleted between a commit and its retry gives 422, not the replay); for the README
  (step 6): a key on open/suggest/withdraw is 400, and the 5 s request timeout with its 408. Minors 1-3 go in a
  follow-up inside the step 4 diff.
Step 3 follow-up (in the step 4 diff), each test seen failing first ("FAILED (failures=6, errors=1)"): the key check
  requires an EPISODIC "episode" neuron and tolerates odd keys props (a FACT look-alike is 404, no 500 or 409); a known
  key for the same operation skips the neuron checks, so a retry replays even if its neuron was deleted since;
  make_server and the CLI refuse lock_timeout < 0 and request_timeout <= 0. Server tests "Ran 67 tests ... OK".
Last verify (step 4): clients/typescript (ESM, strict tsc incl. noUncheckedIndexedAccess and
  exactOptionalPropertyTypes; dev dependencies typescript 5.9.3 and @types/node 22.20.4, pinned exactly; no runtime
  dependency). test/client.test.ts first ran against a stub whose methods threw: "# tests 14 / # pass 0 / # fail 14".
  After the client: "# pass 13 / # fail 1", the failure my own arithmetic in the test (random 0.5 times a 100 ms
  ceiling is 50, not 100); corrected: "# tests 14 / # pass 14 / # fail 0". Tests run on the compiled output with
  node --test (TAP); the shell expands dist/test/*.test.js, as Node 18 has no test globs.
Reviewer (step 4): REJECT — rejections 1/3 — BLOCKER: the published Suggestion type required prior and learned,
  which an episode's suggestions never carry (they have at and settled_at; prior/learned are only in suggest's
  ranked). MINORs: the token readable in client.options; an invalid baseUrl retried as "unreachable"; Retry-After
  uncapped; 408 not retried for safe calls; Node 18 unverified (engines); dist/ not cleaned before tests.
Step 4 fixes: Suggestion is {id, item, for, need, score, outcome, at, settled_at}, Commitment gains at, all checked
  against the library's real output. test/fixtures.ts types fixtures copied from that output with the published
  interfaces, so a type requiring a field the server doesn't send fails the build: against the rejected client the
  build fails with "missing the following properties from type 'Suggestion': prior, learned" (and the new
  maxRetryAfterMs option). The token lives in a private #token, out of options, JSON and util.inspect; baseUrl must
  be an absolute http(s) URL (TypeError at construction); Retry-After capped by maxRetryAfterMs (default 5 s); 408 is
  retried for safe calls (not open); engines node >=18.15 (node --test's TAP reporter; only Node 24.12 is installed
  here, so 18 is checked statically, not run); the build removes dist/ first. "# tests 22 / # pass 22 / # fail 0"
  (with the unstaged step 5 end-to-end test, which now also compares a live episode's fields with the fixtures).
Reviewer (step 4, re-check): APPROVE — rejections 1/3 — "# tests 22 / # pass 22 / # fail 0"; a scratch mutation
  (prior back on Suggestion) fails tsc with TS2741. Minors: a baseUrl with a query or fragment would build broken
  URLs (step 5 follow-up); the token-absence test it asked for already exists ("the token stays out of the client's
  public state"); the fixtures guard one direction, the end-to-end SHAPES comparison the other.
Last verify (step 5): clients/typescript/test/e2e.test.ts seeds the café (test/seed_cafe.py, with the library, as
  facts must still be declared in Python) and drives a real `python -m neurons.server` through the client: a veto
  (409 vetoed with item and reason), a declined and a lapsed suggestion, a commit retried with its key (replayed,
  ordered once), a close reporting what it learned, a live episode's fields equal to test/fixtures.ts's SHAPES, a
  stranger refused (401) on every route tried with nothing written, a clean SIGTERM (exit 0). It passed on its first
  run against the step 4 server; with the step 1 server swapped in (no episode routes): "# tests 3 / # pass 1 /
  # fail 2" (the packaging test, independent of the server, passes either way: not seen failing), then the committed
  server restored. A third test runs `npm pack --dry-run`: only dist/src, package.json and the README ship. Step 4
  follow-up: a baseUrl with a query or fragment is refused (test first: "# fail 1"; after: "# tests 22 / # pass 22").
  dod.sh section 5 dry-run alone (without its README check, step 6): "SECTION 5 PASS" (npm ci, strict build, 22
  client tests, the tarball installs offline in an empty directory and imports BrainClient with its 11 methods).
Reviewer (step 5): APPROVE — rejections 0/3 — every AC5 end-to-end item covered against a real server; the tarball
  installs offline and imports ("function function true"). Minors for the step 6 diff: a missing Python reports
  "null !== 0"; the packaging test shares the server's before hook; the server's stderr is piped and never read; no
  timeout on starting or stopping the server; no 'error' listener on spawn.
Last verify (step 6): tests/brain/test_packaging.py now expects 0.2.0 (its test names kept, as dod.sh pins Base test
  names; the version test's docstring says so), neurons/server.py in the wheel, the server, token, Idempotency-Key,
  Retry-After, clients/typescript and every error code in the README, and the README's server example running against
  the installed package ("over HTTP: 201 visit:"). Against the 0.1.0 tree: "Ran 6 tests ... FAILED (failures=4)"
  (test_the_server_runs_from_the_installed_package passed: the server already existed, so it pins rather than tests
  the change). After the bump and the docs: "Ran 6 tests ... OK". Docs: neurons/README.md "HTTP server" (run, options,
  seeding in Python, token, routes, idempotency, the full error table incl. 408 and the veto's item, logs, limits, an
  in-process example) and the HTTP API in the stability policy; CHANGELOG 0.2.0 (0.1.0 marked tagged);
  clients/typescript/README.md (its TypeScript example type-checked with the strict config, then removed); README.md,
  docs/BRAIN_SERVER_DESIGN.md ("Built so far", the T8 row), docs/PLATFORM.md (status rows and roadmap markers), one
  ADR line. Step 5 minors: a missing Python names itself ("can't run /nonexistent/python3 ... ENOENT"); the packaging
  test in its own file; the server's stderr drained (tail kept for failures); 30 s limits on starting and stopping the
  server; an 'error' listener on spawn. `bash .harness/dod.sh` -> "DOD PASS" (75 s).
Reviewer (step 6): APPROVE — rejections 0/3 — "DOD PASS"; "Ran 458 tests ... OK (skipped=1)"; "# tests 22 / # pass
  22". Minors applied before commit: the HTTP idempotency paragraph says only close replays after a close; the 400 row
  names chunked bodies; the in-process example imports FACT and Graph itself (packaging tests "Ran 6 tests ... OK").
  Left as is: the README's shell example is not executed by a test (the CLI is, in tests/server/test_cli.py and
  dod.sh section 3).
Final review (full diff vs Base 3fb3517, a fresh reviewer): REJECT — rejections 1/3 — BLOCKER: the 408 CLI test
  read its reply with one recv, and the server writes headers and body separately, so it failed 2/4 full-suite runs
  ("b'\"timeout\"' not found in b'HTTP/1.0 408 ...Content-Length: 67\r\n\r\n'"). MINORs: HEAD, OPTIONS and
  malformed request lines got http.server's HTML and no log line; a non-finite number in context/data reached the
  library (which refused it); the README should say neurons.errors may carry request data, and that a trickling
  client can outlast the request timeout; the client didn't validate its numeric options.
Final review fixes, each test seen failing first ("FAILED (failures=4, errors=2)"; the client's "# fail 1"): the test
  reads to the close (18/18 OK with six parallel copies, three rounds; the reviewer had 3/18 failures); HEAD and
  OPTIONS go through the router (404 JSON, one line; HEAD without a body); send_error answers JSON with one log line
  (a malformed request line 400, an unknown method 404, a request line or header too long 413); context and data are
  checked for non-finite numbers by the wrapper (the library mocked: never called); the README notes neurons.errors
  and slow clients; the client refuses nonsensical numeric options. And from the use-case run below: the listen
  backlog is 128 (socketserver's 5 gave a client-side p99 of 73-100 ms with 12 parallel tables against the design's
  50 ms; 15 ms with 128; the server's own p99 stayed under 8 ms): a test pins it and 48 clients at once all get 200.
  Full suite three runs "OK (skipped=1)"; client "# tests 23 / # pass 23"; dod.sh "DOD PASS".
Final review (re-check of the full diff vs Base with the fixes): "VERDICT: APPROVE". "Ran 463 tests ... OK
  (skipped=1)" four times; test_cli.py six copies at once x3 "18 OK"; client "# tests 23 / # pass 23"; dod.sh
  "DOD PASS"; shasum -c .harness/.approved OK. Its minors applied before this commit: the README says an unparseable
  request or unknown method is answered before the token is read (the same for every path), and that HEAD/OPTIONS are
  404 (HEAD does not mirror GET). Left for the PR body: _known_key reads the library's internal keys prop, to become
  a library error type in 0.3.0.
Last verify (final): `bash .harness/dod.sh` -> "DOD PASS".
Next action: none in this task. For the human: open and review the PR (claude/continue-session-7f6a6d -> main); tag
  v0.2.0 after it merges. Follow-ups: T7 (the admin API, following constraint/v1 and its owner rule) and the 0.3.0
  library task (structured verdicts, as_of, a key-conflict error type).
