# Plan (T8): HTTP wrapper and TypeScript client

Each step: tests first, seen failing; then the code; then the reviewer; commit after APPROVE.

1. **Server shell: auth, health, readiness, errors, logging, CLI, shutdown** (AC1, AC4).
   Files: `neurons/server.py` (`make_server(graph, token, name, host="127.0.0.1", port=0, lock_timeout=2.0)`
   returning a `ThreadingHTTPServer`; `main()` for `python -m neurons.server`), `tests/server/__init__.py`,
   `tests/server/test_auth.py`, `tests/server/test_cli.py`.
   Verify: `python3 -m unittest discover -s tests -t tests -p 'test_*.py' server` failing before, passing after;
   the CLI test starts the module as a subprocess on port 0, reads the `listening` line, sends SIGTERM mid-way and
   reopens the directory.

2. **Episode routes and the error mapping** (AC2).
   Files: `neurons/server.py`, `tests/server/test_routes.py`, `tests/server/test_errors.py`.
   The wrapper validates field presence, types, unknown fields and neuron existence before calling the library, so a
   refused request never reaches it; the tests assert the event log's length is unchanged after each refusal.
   Verify: the new tests fail against step 1, pass after; full suite OK.

3. **Idempotency, limits, back-pressure** (AC3).
   Files: `neurons/server.py`, `tests/server/test_limits.py`.
   503 is tested by holding `graph.lock` in the test thread with a short `lock_timeout`.
   Verify: as above; `bash .harness/dod.sh` clean through the Python probe.

4. **TypeScript client and its unit tests** (AC5, first half).
   Files: `clients/typescript/{package.json,package-lock.json,tsconfig.json,src/index.ts,test/client.test.ts}`.
   Tests run with `node --test` on the compiled output (no runtime test dependency); fetch is injected.
   Verify: `npm ci && npm run build && npm test` in `clients/typescript`, failing first against a stub.

5. **End-to-end test and packaging of the client** (AC5, second half).
   Files: `clients/typescript/test/e2e.test.ts`, `clients/typescript/test/seed_cafe.py` (seeds the README's café with
   the library, then the test starts `python3 -m neurons.server` with a token in the environment).
   Verify: `npm test` runs the visit end to end; `npm pack` + offline install in a temp dir imports `BrainClient`.

6. **Release 0.2.0 and the docs** (AC6).
   Files: `pyproject.toml`, `neurons/__init__.py`, `neurons/CHANGELOG.md`, `neurons/README.md`,
   `clients/typescript/README.md`, `README.md`, `docs/BRAIN_SERVER_DESIGN.md`, `docs/PLATFORM.md`,
   `docs/adr/0001-episode-api-contract.md` (one line), `tests/brain/test_packaging.py` (the wheel holds
   `neurons/server.py`; the README's server example runs).
   Verify: `bash .harness/dod.sh` → "DOD PASS"; then the final review on the full diff vs Base.

## Constraints on later tasks (from docs/CONSTRAINT_CONTRACT.md, `constraint/v1`, main 8e686b6)

Recorded on the human's word (2026-10-17); T8's GOAL.md and dod.sh stay as approved.
- **T7, the admin API**: declaring and listing constraints carries a `shape` (or `check`) field and passes the other
  fields through (`path` with `expect: absent | present | all_in`, `membership`, `compare`, `count`, `required`,
  `scope`; today's `path_hits_record` is `path` with `expect: absent`); it accepts and returns `engine`, `owner`
  (`usecase:<name>` or `tenant:<id>`) and `on_fail` (one outcome or a map per moment) rather than rejecting them; a
  tenant can't change or delete a constraint owned by a use case. Tenant isolation stays one brain and one token per
  tenant, as T8 does.
- **A library task, 0.3.0**: structured verdicts (constraint id, moment, refs with their resolved values) and an
  explicit `as_of` instead of only `graph.clock()`. The wrapper then passes them through as extra fields; T8 already
  refuses unknown body fields with 400, so `as_of` is additive for every existing client.
- Not T8's job: the v1 check kinds, outcomes, the learning write policy, and `violations()` failing closed on an
  unknown item.

**Condition on T8 (the human's):** every 409 body, every `vetoed` entry and every `conflicts` entry is a JSON object,
never a bare string, so fields can be added later without breaking clients: 409 is `{"error", "code", ...}` (a veto
adds `"reason"`), a vetoed entry `{"item", "reason"}`, a conflict `{"commitment", "item", "reason"}`, all passed
through from the library as objects. Step 2's tests assert each of the three is an object with those keys (dod.sh
checks the 409 body and the vetoed entries; the conflict is pinned by a test).
