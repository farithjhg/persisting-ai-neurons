# Changelog

All notable changes to the `neurons` package. The format follows [Keep a Changelog](https://keepachangelog.com/), and
the package follows [Semantic Versioning](https://semver.org/) (see the stability policy in [README.md](README.md)).

## 0.2.0 — unreleased (tagged `v0.2.0` after the pull request merges)

The episode API over HTTP, and a TypeScript client. Additive: nothing in 0.1.0's public API or on-disk format changes.

### Added
- `neurons/server.py`: `python -m neurons.server --brain DIR [--name] [--host] [--port] [--lock-timeout]
  [--request-timeout]`, and `neurons.server.make_server` to run it inside a program. One brain per process, every
  route behind a bearer token from `NEURONS_BRAIN_TOKEN`, the `/v1` routes and the error table in
  [README.md](README.md#http-server), `Idempotency-Key` on record, commit, settle and close, 64 KB bodies, 200
  candidates, a lock budget answered with 503 and `Retry-After`, one JSON log line per request, a clean SIGTERM.
- `clients/typescript` in the repository: a dependency-free client for Node.js 18.15 or later (`@neurons/client`
  0.2.0, distributed as an `npm pack` tarball for now), with timeouts, retries with backoff and jitter only where a
  retry is safe, and idempotency keys on every keyed write.

### Not in this release
- Declaring facts, constraints and signals over HTTP (the admin API, T7): seeding is still done in Python.
- Tasks and `advance`, the resolution memory, `query` suggestions and `depends_on`, which the library doesn't have.

## 0.1.0 — tagged `v0.1.0` (3fb3517)

First release as an installable library.

### Added
- The episode API (`neurons.episodes`, exported from `neurons`):
  - `declare_constraint` (the `path_hits_record` shape) and `declare_signal`, both stored as FACT neurons.
  - `EpisodeBrain` with `open_episode`, `record`, `suggest`, `commit`, `withdraw`, `settle`, `close_episode`,
    `episode` and `episodes`.
  - Idempotency keys that survive restarts.
  - The errors `Vetoed`, `EpisodeClosed` and `AlreadySettled`.
- `neurons.__version__`.
- The snapshot's `"format": 1`. `open_brain` reads a snapshot without a format as format 1 and refuses any other value.
- `neurons/README.md`, with install instructions, a quick start, the API and the stability policy, as the package's long
  description.

### Already present before this release
- The graph: three layers, reinforcement with decay, long-term memory after enough distinct episodes, and evidence
  counting.
- Write-ahead persistence, snapshots and compaction.
- Cold storage.
- Masking of card numbers, phone numbers and email addresses.
