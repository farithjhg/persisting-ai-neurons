# Goal (T8): the HTTP episode API as a thin wrapper over the library, with a TypeScript client

Serve the `neurons` 0.1.0 episode API over authenticated HTTP (`python -m neurons.server`) and ship a dependency-free
TypeScript client, so a Node.js backend (ai-waiter-pro first) can run episodes against a brain without writing
Python for each request.

Task type: feature. Base: the merged library task (tag v0.1.0, 3fb3517). Design sources: `docs/BRAIN_SERVER_DESIGN.md`
("HTTP mapping", "Authentication", "Errors", "Idempotency", "Timeouts and retries", "Operations") and the ADR's
library-first amendment (`docs/adr/0001-episode-api-contract.md`), which says the wrapper "adds no behaviour the library
lacks" and leaves the exact `ValueError` mapping to this task.

## Scope

May change:
- `neurons/server.py` (new): the HTTP wrapper and its CLI. It ships in the same wheel, so one
  `pip install ...@v0.2.0` gives both the library and the server. Standard library only (`http.server`, `json`,
  `logging`, `secrets`, `signal`, `threading`).
- `neurons/__init__.py` and `pyproject.toml`: version 0.2.0 only (a minor release: additive, nothing removed).
- `neurons/README.md`, `neurons/CHANGELOG.md`, `README.md`, `docs/BRAIN_SERVER_DESIGN.md` ("Built so far", the final
  error mapping), `docs/PLATFORM.md` (status rows only), `docs/adr/0001-episode-api-contract.md` (one line pointing at
  the mapping this task fixes).
- `tests/server/` (new, Python, stdlib only) and `tests/brain/test_packaging.py` (its expected version moves from
  0.1.0 to 0.2.0; otherwise it may only gain checks).
- `clients/typescript/` (new): the client package, its tests, `package.json`, `package-lock.json`, `tsconfig.json`.
  No runtime dependencies; dev dependencies limited to `typescript` (and `@types/node` if needed), pinned exactly.

Must not change:
- The library's behaviour: `neurons/episodes.py`, `neurons/graph.py`, `neurons/store.py`, `neurons/privacy.py` are
  byte-identical to Base. If the wrapper needs something the library lacks, that is a scope change (BLOCKED).
- `waiter_brain/`, `simulate.py`, `demo.py`, `requirements.txt`, `.claude/`. Every Base test keeps passing, none is
  removed or renamed.

## The contract this task fixes

One brain per server process, named at start (`--name`, default: the brain directory's base name). Routes, all under
`/v1`, every one requiring `Authorization: Bearer <token>`:

| Route | Library call | Success |
|---|---|---|
| `GET /v1/health` | none | `200 {"ok": true}` |
| `GET /v1/brains/{b}` | `graph.stats()` + open episodes count | `200` (readiness) |
| `POST /v1/brains/{b}/episodes` `{kind, context?, subject?}` | `open_episode` | `201` the episode |
| `GET /v1/brains/{b}/episodes?status=&kind=&props.<k>=` | `episodes` | `200 {"episodes": [...]}` |
| `GET /v1/brains/{b}/episodes/{id}` | `episode` | `200` the episode |
| `POST .../episodes/{id}/record` `{kind, data?, mentions?}` | `record` | `200` |
| `POST .../episodes/{id}/suggest` `{need, candidates, for?}` | `suggest` | `200` |
| `POST .../episodes/{id}/commit` `{item, qty?}` | `commit` | `200` |
| `POST .../episodes/{id}/commitments/{cid}/withdraw` `{}` | `withdraw` | `200` the episode |
| `POST .../episodes/{id}/suggestions/{sid}` `{outcome}` | `settle` | `200` |
| `POST .../episodes/{id}/close` `{outcome}` | `close_episode` | `200` |

Response bodies are the library's return values as JSON (plus `"replayed": true` on a replay). `advance`, `query`
suggestions, `advice` and `depends_on` are not served: the library 0.1.0 lacks them. Unknown body fields are refused
with 400 rather than silently dropped. `withdraw` is a new route, additive to the design's table.

Errors: one shape `{"error": "<message>", "code": "<code>"}` (a veto adds `"reason"`):

| Status | code | When |
|---|---|---|
| 400 | `bad_request` | invalid JSON, a body that isn't an object, a missing, mistyped or unknown field, a bad `status` filter, an `Idempotency-Key` over 128 characters |
| 401 | `unauthorized` | missing or wrong token |
| 403 | `forbidden` | the server has no token configured (every route, health included) |
| 404 | `not_found` | unknown route, brain, episode, commitment or suggestion (`KeyError`) |
| 409 | `vetoed` / `episode_closed` / `already_settled` / `idempotency_conflict` | `Vetoed`, `EpisodeClosed`, `AlreadySettled`, or a key reused for another operation |
| 413 | `too_large` | a body over 64 KB, or more than 200 candidates |
| 422 | `unknown_neuron` / `bad_prior` | a candidate, `for`, mention or committed item naming no neuron; a prior that is not a finite number |
| 503 | `busy` | the brain's lock not acquired within the server's budget; `Retry-After` set, nothing written |

## Acceptance criteria

- **AC1 Authentication.** Every route, health included, answers 403 when the server has no token, 401 without or with
  a wrong `Bearer` token (compared with `secrets.compare_digest`), and serves only with the right one. The token comes
  from the `NEURONS_BRAIN_TOKEN` environment variable, never a command-line argument, and never appears in a log line.
- **AC2 Routes and error mapping.** Each route above calls the library operation named and returns its result; each
  row of the error table is produced by at least one Python test, and no request reaches the library with input the
  table says is refused (so a refused request writes nothing to the event log).
- **AC3 Idempotency, limits and back-pressure.** An `Idempotency-Key` on record, commit, settle and close replays the
  first result with `"replayed": true` and no new log write; a key reused for another operation is 409
  `idempotency_conflict`; bodies over 64 KB and over 200 candidates are 413; a request that can't take the brain's lock
  within the budget is 503 with `Retry-After` and writes nothing.
- **AC4 Operations.** Each request emits exactly one JSON log line on the `neurons.server` logger with `brain`,
  `episode` (or null), `op`, `status`, `ms` and `replayed`, and no body, data or token. `python -m neurons.server
  --brain DIR --port 0` prints one line `{"listening": "http://127.0.0.1:<port>"}` to stdout; on SIGTERM it finishes
  the in-flight request, closes the event log and exits 0, and a restart on the same directory sees every episode.
- **AC5 TypeScript client.** `clients/typescript` builds with `tsc` (strict) into ESM JavaScript plus `.d.ts`, has no
  runtime dependencies, and works on Node 18+ (global `fetch`). It exposes one method per route, throws a typed error
  carrying `status`, `code` and `reason`, applies a per-request timeout (default 10 s), retries with exponential
  backoff and jitter only on 503 (honouring `Retry-After`), timeouts and connection errors, and only where a retry is
  safe (reads, `suggest`, `withdraw`, and record/commit/settle/close, which always send an `Idempotency-Key`, generated
  when the caller gives none and reused across retries); `open` retries only on 503. Unit tests with an injected fetch
  pin each of these. An end-to-end test drives a real `python -m neurons.server` on a seeded temporary brain: a visit
  with a vetoed commit (409 `vetoed`), a declined and a lapsed suggestion, an idempotent commit replayed, a close that
  reports what it learned, and a refusal without the token. `npm pack` produces a tarball that installs offline in an
  empty directory and imports.
- **AC6 Release and docs.** Version 0.2.0 in `pyproject.toml` and `neurons.__version__`; the CHANGELOG lists the
  server and the client; `neurons/README.md` documents running the server, the token, the routes and the error table,
  and that seeding is done in Python before the server starts (the admin API, T7, is not built); the client has its
  own README; the wheel contains `neurons/server.py`; the design's "Built so far" names what this task built and what
  it left out.

## Non-goals

- The admin API over HTTP (T7): facts, constraints and signals are still declared in Python before the server starts.
- `advance`, tasks, the resolution memory (`advice`, `request`), `query` suggestions, `depends_on`, `props` on writes,
  keys expiring after 24 hours: none exists in the library, and the wrapper adds no behaviour.
- Several brains per process, TLS in the server (it binds 127.0.0.1 by default; a TLS terminator goes in front),
  metrics endpoints, rate limiting per client.
- Publishing the client to an npm registry, tagging v0.2.0, or deploying anything: the human does those after review.
- The MCP server (PLATFORM roadmap item 6) and the brain setup format (item 2).
