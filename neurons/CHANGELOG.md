# Changelog

All notable changes to the `neurons` package. The format follows [Keep a Changelog](https://keepachangelog.com/), and
the package follows [Semantic Versioning](https://semver.org/) (see the stability policy in [README.md](README.md)).

## 0.3.0 — unreleased (tagged `v0.3.0` after the pull request merges)

The admin API over HTTP, fact reads, and constraints in the `constraint/v1` form. Additive, apart from the one
behaviour changes under Changed (a second open of a held brain is refused; a constrained record that names an
unknown neuron is refused): nothing in 0.2.0's public API, HTTP API or
on-disk format changes.

### Added
- Consult (`neurons.consult`, `ConsultBrain`): a host asks the brain before its own model. It covers:
  - `recall`, a HIT or a MISS with a `learn_key`, and `learn`;
  - `rank` and `feedback`;
  - catalogues with exclusion rules (`declare`, `check`, `alternatives`; missing data is never allowed).

  The core names no business. HTTP routes are under `/v1/brains/<name>/consult/...` with the brain token; catalogues
  are declared through `/admin/consult/catalogues/<name>`, which `GET` reads and `DELETE` removes.
- Consult learn policy, declared as data (`PUT`, `GET`, `DELETE /admin/consult/policy`):
  - `never_labels`: questions on these topics are never learned or served;
  - `refuse_answers_mentioning`: an answer naming a node of these kinds is refused, as `refused_by_policy` (422);
    an answer holding letters the name matcher can't read (another script) is refused too;
  - `refuse_answers_matching`: regular expressions an answer may never match;
  - `check_answers`: a learned answer naming an item that the session's declarations exclude is not served.

  Catalogue nodes carry `names`.
- Evidence on learned answers. `ConsultBrain.outcome` and `POST .../consult/outcome` record each answer's served,
  confirmed and wrong counts. An answer is withdrawn on a staff correction, on net wrongs, or on two wrongs within the
  trust ladder's negative window. A conflicting event is 409 `conflict`. Every HIT carries `audit` (None, `sample` or
  `required`). The audited wrong rate has a one-sided Clopper-Pearson bound (`neurons.stats`), and the policy's
  `max_wrong_upper` gates on it.
- Outcome events are stored one neuron per event (`consult:event:<digest>`). Events recorded by the first
  unreleased draft (`consult:events:<digest>`, one neuron per question) are not read: retrying such an event counts it
  again. No released version wrote them.
- Domain packs (`neurons.pack`, `python -m neurons.pack check|plan|load|export`): a domain's declarations as one
  JSON file, loaded through the admin API of a running brain. Ownership is recorded per pack. Changing or removing a
  rule needs `--allow-rule-changes`. Exports carry declarations only, never what was learned.
- Storage integrity: the errors `CorruptLogError` (a `json.JSONDecodeError` naming the log and `line N`) and
  `BrainLockedError` (a `RuntimeError` naming the directory). `open_brain` takes an exclusive, non-blocking lock on the
  sidecar `brain.lock`, held until `graph.log.close()`; the server and MCP CLIs exit 2 with one line on a held brain.
  The on-disk format is unchanged: only the lock file and the forensic `events.jsonl.torn.<n>` files are new, and
  older versions ignore both. Advisory locks on AWS EFS, and the Linux lock path in general, are not yet verified
  (see [DEPLOY_AWS.md](../docs/DEPLOY_AWS.md)).
- Unreleased pilot replay (`examples/pilot`, outside the package): replays a design partner's answered transcripts
  through the trust core in report-back shadow mode and reports a PASS, FAIL or INCONCLUSIVE verdict. The package
  itself is unchanged.
- Unreleased evidence boundaries for the trust core: the brain token submits E0 and E4 only, with a weight of at
  most 0.25; E1 and E3 need the verifier token (`NEURONS_VERIFIER_TOKEN`, `/trust/verifier/evidence`), E2 the connector
  token (`NEURONS_CONNECTOR_TOKEN`, `/trust/connector/evidence`), and a weight above 0.25 a signed report (HMAC-SHA256
  with `NEURONS_REPORT_KEY`, 300-second window, single-use request ids held in memory, so a replay inside the window
  after a restart is accepted and is idempotent by event id). Keys can declare hard constraints and an
  `item`; `answer` takes an episode and returns `refused` with the violations when a declared constraint forbids the
  answer. Breaking for HTTP and MCP callers that sent E1, E2 or E3 or unsigned weights above 0.25 with the brain
  token. The TypeScript client adds `connectorEvidence`, `verifierEvidence` and `reportKey` signing.
  No release or version bump; product readiness is not established.
- Unreleased automatic trust core: public `TrustBrain` and `TrustError` (policy `trust/1`, standard library only).
  Catalogue keys, grounded documents and claims are EPISODIC nodes in the existing write-ahead log; the storage format
  is unchanged. Operations `declare_key`, `ground_document`, `capture`, `evidence` (E0-E5, idempotent event ids),
  `answer`, `claim` and `stats`, over HTTP (`/trust/...`, admin `/admin/trust/...`), MCP (`brain_trust_*`) and the
  TypeScript client. E1 grounding needs a verbatim quote stating whole values and an agreeing second extraction; every
  independent item expires with the key's ttl; personal data is refused (`personal_data`, HTTP 422). The Brain-as-a-
  Service trial now drives this core. No release, version bump or production-readiness claim: see the implementation
  status in [BRAIN_AS_A_SERVICE.md](../docs/BRAIN_AS_A_SERVICE.md).
- Unreleased knowledge-reuse pilot: public `KnowledgeBrain` and `KnowledgeError`, candidate observation, explicit administrative publication/revocation, subject/tenant scope, pinned provenance/dependencies, expiry/conflict refusal, persisted episode context, and authority-independent feedback. Resolution returns `answer`, `refresh`, `clarify` or `reason` with no core model/network calls. Additive HTTP/MCP operations and typed TypeScript client methods preserve existing episode/fact APIs and storage format. See [the contract/readiness report](../docs/KNOWLEDGE_REUSE.md); no version bump, release or production-readiness claim.
- Offline returns acquisition/evaluation fixtures and a console returns/waiter reuse workspace with simulated sources, real Brain operations, measured counters, optional targeted feedback, preserving process restart and confirmed isolated reset. All five knowledge operations join the existing API Explorer and generated contracts. Live economic evaluation remains unrun and compatibility exceptions remain explicitly documented.
- The admin API in `neurons/server.py`, under `/v1/brains/{brain}/admin`, behind its own token from
  `NEURONS_ADMIN_TOKEN` (`make_server(..., admin_token=)`): facts listed by type, one fact with its FACT synapses in
  both directions (what a client builds candidates and priors from), facts and synapses declared with `PUT` (which
  replaces) and deleted idempotently, constraints and signals declared, listed and deleted. The brain token opens no
  admin route and the admin token no other; without an admin token every admin route answers 403. The error codes
  `not_owner`, `conflict`, `referenced` and `protected`. See [README.md](README.md#http-server).
- `declare_constraint` takes the `constraint/v1` form (`docs/CONSTRAINT_CONTRACT.md`): `shape` (`path` with
  `expect` absent/present/all_in, `membership`, `compare`, `count`, `required`, `scope`, or 0.2.0's
  `path_hits_record`), `engine`, `owner` and `on_fail`, validated and stored, and any other field of a shape stored
  as given. All seven constraint shapes (`path_hits_record`, `path`, `membership`, `compare`, `count`, `required`,
  `scope`) are evaluated by the constraint engine; every constraint that is fully specified carries `enforced: true`.
  Redeclaring replaces the whole rule, stale fields included.
- `constraints(graph)` and `signals(graph)` are public (`neurons.__all__`). A constraint in the v1 form lists with
  every stored field plus `enforced`; a rule declared as 0.2.0 declared it keeps 0.2.0's listing shape (read
  `c.get("enforced", True)`).
- Ownership over HTTP: a constraint owned by `usecase:<name>`, or declared with the library without an owner, is not
  changed or deleted by a `tenant:<id>` actor (403 `not_owner`).
- `clients/typescript` 0.3.0: `adminToken` and the admin methods (`facts`, `fact`, `declareFact`, `deleteFact`,
  `declareSynapse`, `deleteSynapse`, `constraints`, `constraint`, `declareConstraint`, `deleteConstraint`,
  `signals`, `declareSignal`, `deleteSignal`), retried like reads and never keyed; its end-to-end test seeds the
  café over HTTP.

### Changed
- `EpisodeBrain.record` (and its HTTP and MCP calls) refuses, with a `ValueError` / `bad_request`, a record of a kind
  an enforced constraint reads whose `mentions` name a neuron that does not exist, and a kind that differs from such a
  kind only in case. Either one used to be stored and veto nothing, so a typo silently turned a constraint off.
  A mention of a type the reading path rule's paths never end at is refused too (see Fixed).
- `neurons.mcp.main` takes `prepare`, `prog` and `description` (all optional): `prepare(graph)` runs on a `--brain`
  directory before serving, so a use case can seed its knowledge, constraints and signals for agents without admin
  tools (`python -m examples.waiter_brain.brain_mcp` does).
- A second `open_brain` of a directory that is already open, in another process or in the same one, now raises
  `BrainLockedError` instead of being let in. One writer per directory was already the documented rule; it is now
  enforced, so code that opened a directory twice without closing it first must close it.
- A field of a constraint declared with the library is stored in its JSON form (a tuple becomes a list), as a
  replay gives it back.

### Fixed
- A torn final line of `events.jsonl` (a crash mid-write) is copied to `events.jsonl.torn.<n>` and cut off when the
  brain opens, so it is never applied and the next write no longer lands on its bytes. Before, that write was lost on
  reopen and two more writes made the brain unopenable (`JSONDecodeError`). A corrupt committed line now raises
  `CorruptLogError` and rewrites nothing.
- Two writers on one brain directory could reuse a sequence number, and the second write was lost on reopen; the lock
  above refuses the second writer.
- A `path` rule with `expect: absent` declared with `against` and no `record` was refused (`ValueError: record kind
  must be a non-empty string`, 400 over `PUT .../constraints/<id>` and in `neurons.pack`), although the engine lists
  such a rule as enforced and evaluates it. It is now accepted (`against` a non-empty string or list of them), and an
  absent rule with neither `record` nor `against`, or with no `record` and an empty or malformed `against`, is still
  refused. Every rule accepted before stores the same props.
- `EpisodeBrain.record` refuses a record of a kind that a path rule reads (`path_hits_record`, or `path` with
  `record`) when a mention's type is not a type the rule's paths end at: the types of the destinations of FACT
  synapses with each path's last relation, when those destinations are FACT neurons. Such a record used to be stored
  and veto nothing, so writing down `area:apps` where the rule reads `scope:apps` silently turned the rule off. The
  check is by type, not by reachability, so an allergen no dish reaches today can still be declared. With no such
  synapse yet, mentions are accepted as before. 400 `bad_request` over HTTP and MCP.
- `EpisodeBrain.open_episode` with a string `context.task` that is not an existing FACT neuron is refused before it
  touches the episode counter, so it writes nothing and uses up no id. Before, it logged the counter and the next open
  of that kind skipped an id.

### Not in this release
- Evaluating the kinds beyond `path`/`absent`, the `on_fail` outcomes, `as_of`, structured verdicts, the learning
  write policy; reading or editing learned synapses over HTTP; a second (use case) admin token; tasks and
  `advance`, the resolution memory. The `_known_key` check in the server still reads the episode's internal `keys`
  prop; it becomes a library error type in a later release.

## 0.2.0 — tagged `v0.2.0` (f8b67d9)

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
