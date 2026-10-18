# Plan (T7): the admin API with fact reads

Each step: tests first, seen failing; then the code; then the reviewer; commit after APPROVE.

1. **Library 0.3.0: `declare_constraint` in the `constraint/v1` form, public `constraints` and `signals`** (AC4).
   Files: `neurons/episodes.py`, `neurons/__init__.py`, `tests/brain/test_constraint_form.py` (new).
   `declare_constraint(graph, id, paths=None, record=None, *, shape=None, **fields)`: validation of `shape`,
   `expect`, `engine`, `owner`, `on_fail`; `path_hits_record` and `path`/`absent` validated and evaluated as today
   (one code path, so the veto reason and `constraint_record_kinds` don't change); other kinds stored as given,
   `enforced` false. Redeclaring unsets the previous declaration's stale props (`graph.unset_props`), since
   `add_node` on an existing id merges props. `constraints(graph)` returns every constraint neuron with its fields and
   `enforced`; `violations` and the recheck iterate the enforced ones only. Tests: each shape; `enforced`; pass-through
   of `engine`/`owner`/`on_fail` and a shape's fields; each malformed field refused with `ValueError` and nothing
   written (`graph.log.count` unchanged); replacement removes stale fields; a 0.2.0-style call stores exactly what
   0.2.0 stored (compare the neuron's props with a literal); a declared rule survives `compact` + `open_brain` and a
   replay; an unenforced rule never vetoes.
   Verify: `PYTHONPATH=tests python3 -m unittest brain.test_constraint_form` failing before, passing after; the full
   suite OK.
   Refinement (step 1, 2026-10-18): the Base test `test_a_constraint_is_a_fact_neuron_holding_its_rule` pins the
   exact 0.2.0 listing `{id, shape, paths, record}` for a bare `path_hits_record` rule, so `constraints()` keeps
   that shape for a rule declared with no `constraint/v1` field and adds `enforced` (with every stored field) to
   every rule that carries one or has another shape. Every rule declared over HTTP carries `owner`, so it lists
   in the v1 form; the wrapper presents `enforced: true` for bare Python-declared rules (step 3).

2. **Server: the admin token and the facts routes** (AC1, AC2).
   Files: `neurons/server.py`, `tests/server/support.py` (gains an admin token and `Running(admin_token=...)`),
   `tests/server/test_admin_auth.py`, `tests/server/test_admin_facts.py` (new).
   `make_server(..., admin_token=None)`; `_authorize` picks the expected token by route family (anything under
   `/v1/brains/{b}/admin` is admin); the 403 message names `NEURONS_ADMIN_TOKEN`; the CLI reads it from the
   environment only and refuses `--admin-token`. Routes: facts list/read/declare/delete and synapse declare/delete,
   under the brain's lock with the same 503 budget; `op` logged as `admin.facts.<verb>`; `Idempotency-Key` refused
   with 400. The declare of a fact replaces props (`add_node` for new keys, `unset_props` for the ones gone) and
   answers 201 or 200 by whether the neuron existed; `ReferencedError` → 409 `referenced`, `ProtectedError` → 409
   `protected`. Tests assert the event log's length is unchanged after each refusal, and that a candidate list built
   from `GET A/facts/cake:carrot` gives the same ranking as the library given the same priors.
   Verify: the new tests fail against step 1, pass after; `tests/server` and the full suite OK.

3. **Server: constraints and signals routes, ownership** (AC3).
   Files: `neurons/server.py`, `tests/server/test_admin_rules.py` (new).
   `PUT`/`GET`/`DELETE` on constraints and signals over the library's `declare_constraint`, `declare_signal`,
   `constraints`, `signals` and `graph.delete_node`; the wrapper checks neuron existence for a `committed` signal's
   `src` (422) before the library, maps the library's `ValueError` for a malformed rule to 400, and checks ownership
   before any write (403 `not_owner`, nothing logged to the brain). Tests: a visit over HTTP with the allergen rule
   declared over HTTP (veto in `suggest`, 409 `vetoed` on commit, a close that learns from HTTP-declared signals);
   every kind stored and listed with `enforced`; the ownership matrix (tenant on usecase: 403; tenant on its own:
   200; usecase on anything: 200; a Python-declared rule without owner: 403 for a tenant); a restart of the server on
   the same directory lists the same rules.
   Verify: as above; `bash .harness/dod.sh` clean through the Python probes (sections 2 and 3).

4. **TypeScript client: admin methods and unit tests** (AC5, first half).
   Files: `clients/typescript/src/index.ts`, `clients/typescript/test/client.test.ts` (gains tests),
   `clients/typescript/test/fixtures.ts` (typed fixtures for `Fact`, `Synapse`, `Constraint`, `Signal`),
   `clients/typescript/package.json` (version 0.3.0 only).
   `adminToken?` option; `Call` gains which token to send; the thirteen methods with `retry: "safe"` and no key;
   `TypeError` without `adminToken`. Unit tests: each method's method, path (ids encoded), body, `Authorization`
   header carrying the admin token and never the brain token, retry on 503/timeout/unreachable/408, no
   `Idempotency-Key`, the `TypeError`.
   Verify: `npm ci && npm test` in `clients/typescript`, the new tests failing first against the unchanged client.

5. **End-to-end test seeding over HTTP** (AC5, second half).
   Files: `clients/typescript/test/e2e.test.ts`, `clients/typescript/test/seed_cafe.py` (removed),
   `clients/typescript/README.md`.
   The server starts on an empty directory with both tokens in the environment; the test declares the café through
   the admin methods, reads `fact("cake:carrot")` to build `DRINKS` from the `pairs_with` weights, then runs the T8
   visit unchanged on top; a stranger with the brain token gets 401 on an admin route; `SHAPES` gains the admin
   objects' fields. README: the admin methods, the two tokens, the seeding example.
   Verify: `npm test` runs the visit end to end from an empty brain; `npm pack` + offline install imports the
   client (dod section 5).

6. **Release 0.3.0 and the docs** (AC4, AC6).
   Files: `pyproject.toml`, `neurons/__init__.py`, `neurons/CHANGELOG.md`, `neurons/README.md`, `README.md`,
   `docs/BRAIN_SERVER_DESIGN.md`, `docs/PLATFORM.md`, `docs/CONSTRAINT_CONTRACT.md` (status line),
   `tests/brain/test_packaging.py` (VERSION 0.3.0; the README's install line at `v0.3.0`; `constraints` and `signals`
   importable from the installed package).
   Verify: `bash .harness/dod.sh` → "DOD PASS"; then the final review on the full diff vs Base.

## Assumptions to confirm on approval

- `add_node` on an existing id merges props and keeps the type and layer (`neurons/graph.py`, `_apply`): a `PUT` of a
  fact with another type is therefore a 409 `conflict`, and "replace" is done with `add_node` plus `unset_props`.
- The Python suite takes about 60 s on this machine (`Ran 463 tests in 59.566s`) and the client's `npm ci && npm test`
  about 5 s, so dod.sh fits the 2-minute budget with the probes; the suite's packaging test already covers the wheel,
  so dod.sh does not build a second virtual environment as T8's did.
- Node v22.22.0 and npm 10.9.4 are on this machine; `clients/typescript/node_modules` is installed by dod.sh.
