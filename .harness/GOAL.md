# Goal (T7): the admin API with fact reads, per brain, over HTTP

Serve a per-brain admin API under `/v1/brains/{brain}/admin/...`, behind its own token, through which a client
declares facts, synapses, constraints (in the `constraint/v1` form) and signals, and reads facts, so a Node.js backend
(ai-waiter-pro first) needs neither a Python seed script nor its own copy of the menu and the sommelier priors to call
`suggest`.

Task type: feature. Base: main after PR #6 (f8b67d9, `neurons` 0.2.0, the T8 harness COMPLETE). Design sources:
`docs/BRAIN_SERVER_DESIGN.md` (T7 in "Next tasks"; "What the use case supplies, and how": the admin API per brain
with its own token; "Authentication": the brain token does not open the admin API and the admin token does not open
the episode API; "Versioning": additive only within `/v1`), `docs/CONSTRAINT_CONTRACT.md` (`constraint/v1`: the
check kinds, `engine`, `owner`, `on_fail`, ownership) as recorded in the T8 harness's PLAN.md ("Constraints on later
tasks", 2026-10-17), and `waiter_brain/admin.py` as the pattern (one token, constant-time compare, 403 when none is
configured, `{"error", "code"}`).

## Scope

May change:
- `neurons/server.py`: the admin routes, the admin token, their log lines and the CLI's `NEURONS_ADMIN_TOKEN`.
  Standard library only. Everything the episode API does today keeps doing it, byte for byte on the wire.
- `neurons/episodes.py` and `neurons/__init__.py`, additively, as the 0.3.0 library release: `declare_constraint`
  takes the `constraint/v1` fields, `constraints` and `signals` become public, nothing existing changes meaning.
- `pyproject.toml`, `neurons/__init__.py`: version 0.3.0 (a minor release: additive, nothing removed).
- `neurons/README.md`, `neurons/CHANGELOG.md`, `README.md`, `clients/typescript/README.md`,
  `docs/BRAIN_SERVER_DESIGN.md` ("Built so far" and the T7 row), `docs/PLATFORM.md` (status rows only),
  `docs/CONSTRAINT_CONTRACT.md` (its status line only: what of it is built).
- `tests/brain/` (new tests; `test_packaging.py` moves its expected version to 0.3.0 and may gain checks) and
  `tests/server/` (new files; existing files may only gain tests). Python, standard library only.
- `clients/typescript/`: `src/index.ts`, `test/`, `README.md`, `package.json` (version 0.3.0; no new dependencies).
  `test/seed_cafe.py` goes: the end-to-end test seeds the café over HTTP, which is what T7 is for.

Must not change:
- `neurons/graph.py`, `neurons/store.py`, `neurons/privacy.py`: byte-identical to Base. The admin API uses `Graph`'s
  public methods (`add_node`, `add_edge`, `delete_node`, `delete_edge`, `set_props`, `unset_props`, `node`, `find`,
  `out`, `inn`) and the public `neurons` names only; if it needs something else, that is a scope change (BLOCKED).
- The library's existing behaviour: every Base test keeps passing, none is removed, renamed or weakened. A
  `path_hits_record` constraint declared with 0.2.0 is evaluated exactly as before, and a brain directory written by
  0.2.0 opens unchanged (the snapshot format stays 1).
- `waiter_brain/`, `simulate.py`, `demo.py`, `requirements.txt`, `.claude/`, `.harness/dod.sh` and this file once
  approved.

## The contract this task fixes

**Tokens.** The admin token comes from `NEURONS_ADMIN_TOKEN` (never a command-line argument; `make_server` takes
it as the keyword `admin_token`), is printable ASCII, compared with `secrets.compare_digest`, never logged. Every
route under `/v1/brains/{brain}/admin` takes the admin token and only it; every other route takes the brain token and
only it (the wrong token of the two is a 401, exactly as a missing one). With no admin token configured, every admin
route answers 403 `forbidden` while the episode routes serve as before; the health route stays a brain-token route.
One brain, one process, one admin token: the admin token is the tenant's, since tenant isolation stays one brain and
one token per tenant.

**Routes**, all under `A = /v1/brains/{brain}/admin`. Declaring is `PUT` by id and replaces what was there (the
library's "declaring again replaces the rule"): the answer is `201` when the thing was created and `200` when it was
replaced. Deleting is idempotent: `200 {"deleted": <id>, "existed": true|false}`. No admin route takes an
`Idempotency-Key` (400 if sent), and reads take the brain's lock like the episode routes, with the same 503 budget.

| Route | Body | Answer |
|---|---|---|
| `GET A/facts?type=&limit=` | | `200 {"facts": [fact...], "total": n}`: FACT-layer neurons, id order, at most `limit` (default 200, at most 1000); an unknown query parameter is a 400, as on the episode list |
| `GET A/facts/{id}` | | `200` the fact with its FACT synapses: `{"id", "type", "layer", "props", "out": [{"rel", "dst", "weight", "props"}], "in": [{"src", "rel", "weight", "props"}]}`; 404 unless `id` is a FACT-layer neuron |
| `PUT A/facts/{id}` | `{"type", "props"?}` | `201`/`200` the fact (`{"id", "type", "layer": "fact", "props"}`); `props` replaces the old ones; 409 `conflict` if `id` exists with another type or in another layer |
| `DELETE A/facts/{id}?cascade=true` | | `200 {"deleted", "existed"}`; 409 `referenced` (synapses remain, no cascade) or `protected` (the library refuses: episode history, or an allergen still linked) |
| `PUT A/facts/{src}/synapses/{rel}/{dst}` | `{"weight"?, "props"?}` | `201`/`200` the FACT synapse (`{"src", "rel", "dst", "layer": "fact", "weight", "props"}`); 422 `unknown_neuron` when an end is missing |
| `DELETE A/facts/{src}/synapses/{rel}/{dst}` | | `200 {"deleted", "existed"}` |
| `GET A/constraints` | | `200 {"constraints": [constraint...]}`, id order |
| `GET A/constraints/{id}` | | `200` the constraint |
| `PUT A/constraints/{id}` | `{"shape", "owner", "engine"?, "on_fail"?, ...the shape's fields}` | `201`/`200` the constraint as the list shows it; 403 `not_owner` (below) |
| `DELETE A/constraints/{id}?owner=` | | `200 {"deleted", "existed"}`; 403 `not_owner`; 400 without `owner` |
| `GET A/signals` | | `200 {"signals": [signal...]}`, id order |
| `PUT A/signals/{id}` | `{"on", "relation", "delta", "src"?}` | `201`/`200` the signal (`{"id", "on", "relation", "delta", "src"}`); 422 `unknown_neuron` when a `committed` signal's `src` is missing |
| `DELETE A/signals/{id}` | | `200 {"deleted", "existed"}` |

Ids are the library's (`constraint:` and `signal:` are prefixed when missing; the answer carries the full id; `:`
may be sent as `%3A`). `props` and synapse `weight` follow the library's rules (JSON-storable; a finite number).

**Constraints, in the `constraint/v1` form.** A constraint is `{"id", "shape", "enforced", "owner", "engine",
"on_fail", ...the shape's fields}`, every stored field passed through as given:
- `shape` is one of `path`, `membership`, `compare`, `count`, `required`, `scope`, or 0.2.0's `path_hits_record`
  (which is `path` with `expect: absent`). Any other value is a 400.
- `path` carries `expect` (`absent`, `present` or `all_in`) and `paths`; `absent` also carries `record` (the record
  kind whose mentions are the `against` set, as 0.2.0's `path_hits_record` does). The library validates these as it
  validates `path_hits_record` today.
- `engine` (a string, `constraint/v1` expected), `owner` (`usecase:<name>` or `tenant:<id>`; required when declaring
  over HTTP) and `on_fail` (one outcome, or a map from moment `suggest`, `act`, `recheck` to an outcome; the outcomes
  are the contract's: `handover`, `refuse`, `refuse_with_alternative`, `cancel`, `confirm`, `drop`, `flag`) are
  accepted, stored and returned; a malformed one is a 400, never silently dropped. The other fields of a shape
  (`against`, `values`, `allowed`, `left`, `op`, `right`, `set`, `min`, `max`, `ref`, `a`, `b`, `keys`, ...) pass
  through unvalidated.
- `enforced` says whether this brain's engine evaluates the rule: true for `path_hits_record` and `path` with
  `expect: absent`, which the engine evaluates exactly as 0.2.0 evaluates `path_hits_record`; false for every other
  kind, which is stored and listed but takes part in no veto until a later release evaluates it. The declare answer
  and the list say so, so a client can never mistake a stored rule for an enforced one.
- Ownership: a constraint whose stored `owner` is `usecase:<name>` is not changed or deleted by a `tenant:<id>`
  actor: the `PUT`'s body `owner` and the `DELETE`'s `owner` query say who acts, and the answer is 403 `not_owner`,
  with nothing written. A constraint declared with the 0.2.0 library has no owner; it counts as the use case's (not
  the tenant's to remove). The brain enforces this on the owner the caller declares; with one admin token per brain,
  the product's backend is what keeps a tenant from claiming to be the use case.

**Errors.** The 0.2.0 shape and table, with these rows added (codes never change meaning):

| Status | `code` | When |
|---|---|---|
| 403 | `forbidden` | (existing) also: an admin route when `NEURONS_ADMIN_TOKEN` is unset |
| 403 | `not_owner` | A `tenant:` actor changing or deleting a use case's constraint |
| 409 | `conflict` | A fact declared under an id that exists with another type or in another layer, or a constraint/signal id that exists as another kind of neuron |
| 409 | `referenced` | Deleting a fact that still has synapses, without `cascade=true` |
| 409 | `protected` | The library refuses the delete (`ProtectedError`) |
| 422 | `unknown_neuron` | (existing) also: a synapse end, or a `committed` signal's `src`, that is not a neuron |

**Logs.** One JSON line per admin request too, on the same logger, `op` being `admin.<resource>.<verb>` (for
example `admin.facts.declare`), `episode` null, and never a body, a prop value or either token.

**Library 0.3.0** (public API, `neurons.__all__`), additive:
- `declare_constraint(graph, id, paths=None, record=None, *, shape=None, **fields)`: with no `shape`, or
  `path_hits_record`, exactly 0.2.0's call and storage; `shape="path"` takes `expect` and the fields above; the other
  kinds take their fields. `engine`, `owner` and `on_fail` are validated for form and stored. Every stored field is
  JSON-storable. Redeclaring replaces the whole rule (stale fields of the previous declaration are removed).
- `constraints(graph)` returns every declared constraint, in id order, with all its stored fields plus `enforced`;
  `signals(graph, on=None)` as today. Both exported from `neurons`.
- `violations` and the recheck of commitments consider enforced constraints only; for a `path_hits_record` or
  `path`/`absent` rule they behave as 0.2.0.

**TypeScript client 0.3.0.** `BrainClient` takes an optional `adminToken`; the admin methods (`facts`, `fact`,
`declareFact`, `deleteFact`, `declareSynapse`, `deleteSynapse`, `constraints`, `constraint`, `declareConstraint`,
`deleteConstraint`, `signals`, `declareSignal`, `deleteSignal`) send it instead of the brain token and throw a
`TypeError` when the client has none. They follow the existing retry rules: every admin call is safe to repeat
(reads, `PUT` upserts, idempotent deletes), so each retries on 503, timeouts, connection errors and 408 like `suggest`
does, with no `Idempotency-Key`. Types `Fact`, `Synapse`, `Constraint` and `Signal` are open objects like the rest.

## Acceptance criteria

- **AC1 Admin authentication.** With `NEURONS_ADMIN_TOKEN` unset every admin route answers 403 while the episode
  routes keep serving; with it set, an admin route refuses the brain token and no token (401), an episode route and
  health refuse the admin token (401), and only the right token of the two serves. The CLI refuses `--admin-token`
  and the token never appears in a log line. Each is pinned by a Python test.
- **AC2 Facts over HTTP.** A client declares neurons and FACT synapses, lists neurons by type (id order, `total`,
  `limit`), reads one neuron with its FACT synapses in both directions, replaces a neuron's props, and deletes a
  neuron or a synapse, through the routes above; each error row above is produced by at least one Python test, and a
  refused request writes nothing to the event log. A `suggest` whose candidates and priors were built from
  `GET A/facts/{id}` (the `pairs_with` synapses' weights) ranks as the library does.
- **AC3 Constraints and signals over HTTP.** A `path`/`absent` constraint declared over HTTP vetoes a commit and a
  candidate in an episode run over HTTP, exactly as the same rule declared in Python; `engine`, `owner` and `on_fail`
  come back as sent; every other kind is stored, listed with `enforced: false` and takes part in no veto; shapes and
  fields the contract doesn't name are 400; a tenant's change or delete of a use case's constraint is 403 `not_owner`
  and writes nothing, while its own constraints it may replace and delete; signals of the three kinds are declared,
  listed and deleted, and a close learns from the ones declared over HTTP. Declarations survive a restart of the
  server on the same directory.
- **AC4 Library 0.3.0.** `declare_constraint` with the new fields and `constraints` are tested in `tests/brain/`
  (shapes, `enforced`, pass-through, validation, replacement removing stale fields, persistence through a snapshot and
  a replay); every 0.2.0 test passes unchanged; `neurons/graph.py`, `store.py` and `privacy.py` are byte-identical to
  Base; `constraints` and `signals` are in `neurons.__all__`; the version is 0.3.0 in `pyproject.toml` and
  `neurons.__version__`; the CHANGELOG has a 0.3.0 section listing the admin API, the library additions and the client.
- **AC5 TypeScript client.** The admin methods exist with the types above, unit tests with an injected fetch pin each
  method's route, body, token and retry rule (including the `TypeError` without `adminToken` and that no
  `Idempotency-Key` is sent); the end-to-end test starts `python -m neurons.server` on an empty directory, seeds the
  café through the admin methods, builds the drinks' priors from `fact("cake:carrot")`, and runs the T8 visit on top
  of that; `npm pack` still installs offline and imports; the client's README documents the admin methods.
- **AC6 Docs.** `neurons/README.md` documents the admin token, the routes, the constraint form (`enforced`,
  ownership), the new error rows, and no longer says seeding stays in Python; `docs/BRAIN_SERVER_DESIGN.md`'s
  "Built so far" and T7 row say what 0.3.0 built and what it left out; `docs/PLATFORM.md`'s status rows and
  `docs/CONSTRAINT_CONTRACT.md`'s status line say which part of the contract is built; the install lines point at
  `v0.3.0`.

## Non-goals

- Evaluating the kinds beyond `path`/`absent` (`present`, `all_in`, `membership`, `compare`, `count`, `required`,
  `scope`), the `on_fail` outcomes, `refuse_with_alternative`, the `as_of` input, structured verdicts, the learning
  write policy, `violations()` failing closed on an unknown item: the engine of `constraint/v1` is a library task.
  This task stores and returns the form; the brain's vetoes are what 0.2.0 vetoes.
- Reading or editing LEARNED or EPISODIC neurons and synapses over HTTP, `PATCH` routes, cold storage, recall and
  forget, the awareness report, the orchestrator: the waiter's admin routes beyond facts, constraints and signals.
- A second (use case or operator) admin token, roles, or more than one tenant per brain.
- Tasks, `advance`, `query` suggestions, `depends_on`, the resolution memory, the brain setup format (roadmap item
  2), the MCP server (item 6), publishing the client to a registry, tagging `v0.3.0`, deploying: the human does the
  tag after review.
- Known issues, listed so they stay out of this task's diff:
  - Learning overreacts: priors run from 0 to 1 while learned weights clamp at 5 (`LEARNED_MAX`).
  - The `committed` signal adds to an item's score in every context, not only the one it was learned in.
  - Suggestions never explore: the top-scored candidate always wins.
  - `_known_key` in `neurons/server.py` reads the library's internal `keys` prop; it should become a library error
    type in a later release. Not touched here.
