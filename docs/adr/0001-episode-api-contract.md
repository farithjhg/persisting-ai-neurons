# ADR-0001: The episode API contract and the event schema of the brain server

- Date: 2026-10-15
- Status: accepted
- Deciders: Farith Heras (project owner, acting tech lead), Nextlane EA
- Approved: 2026-10-16, by Farith Heras, project owner ("I accept ADR-0001"), given when approving the plan of the
  library task. No separate EA sign-off is recorded. The library-first amendment below records the direction of that
  approved plan; the owner reviews its final text in the pull request before it merges.
- Guardrail rule: ARCH-DEC-01 (BLOCK)

## Context

`docs/BRAIN_SERVER_DESIGN.md` turns the `neurons` brain into a server other systems can use. Two of its decisions are
one-way doors in the sense of the nxl-ea guardrails: the **public shape of the episode API** (the six operations `open`,
`advance`, `record`, `suggest`, `commit`, `close` plus `settle`, their HTTP routes, resource shapes, error codes and
idempotency rules) and the **schema of what the brain writes to disk** (the event log `events.jsonl`, the snapshot
`snapshot.json` and the cold-storage files, which today carry no version mark). Once a second use case runs against
the API and brains accumulate months of events, changing either means migrating data and breaking consumers.

ARCH-DEC-01 fires on both. This record is written before any of the HTTP implementation exists, as the rule
requires: the design document is complete, the brain is importable alone (the `neurons` package, with brain-only
tests), and the implementation tasks T1–T11 listed in the design wait for this ADR to be accepted before T8, the
HTTP episode API, starts.

The same design also raises ARCH-SEC-01, ARCH-SEC-03, ARCH-SEC-04 (all handled in the design, none overridden),
ARCH-BND-05, ARCH-RES-01, ARCH-RES-02, ARCH-OPS-01, ARCH-OPS-03 and ARCH-DATA-04; the design's "Guardrail notices"
section lists where each is handled. One divergence from the Nextlane greenfield standards is recorded here rather
than overridden: this repository is a personal design-validation prototype on the Python standard library with
files on disk (ARCH-CONV-01, ARCH-CONV-03, ARCH-CONV-04 would otherwise apply).

## Decision

Expose the brain to use cases through the episode API as specified in `docs/BRAIN_SERVER_DESIGN.md`: six
operations plus `settle`, with one meaning in two forms (an in-process Python contract and an HTTP mapping under `/v1/brains/{brain}`
that never calls back into the use case), a per-brain bearer token on every route, additive-only evolution within
`/v1/`, and a `format` key in the snapshot so the on-disk schema can be recognised and refused when unknown.

## Door classification

**One-way.** Reversing either decision after adoption means:

- rewriting every client of the API (the waiter's own HTTP mode, the study tutor, and any later use case) and
  keeping the old shape served until they move;
- migrating every brain directory in use, since events and snapshots are the system of record and are replayed on
  wake-up; a format change without a reader for the old format loses the brain.

The cost of reversing is weeks, not an afternoon, and grows with every consumer and every day of events. The parts
that remain two-way are deliberately kept so: strategies, constraints, signals and candidate queries are data in the
brain, so a use case can change how it learns without touching the API; the in-process contract can gain callbacks
the HTTP form does not have without breaking HTTP clients.

## Alternatives considered

1. **Library only, no server.** Every use case imports `neurons` and runs in the brain's process. Simplest, and it
   is what the waiter does today. It was rejected as the only form because the requirement is a brain other systems
   can use, including ones not written in Python, and because it leaves no boundary at which to enforce
   authentication and constraints independently of the client's code.
2. **Callbacks from the brain to the use case over HTTP (webhooks).** The brain would call the use case for
   candidates, scores and constraint verdicts. Rejected: it adds a synchronous chain on the user-facing path
   (ARCH-RES-03), needs authentication in both directions, makes every brain operation depend on the client's
   availability, and moves the enforcement of constraints back into the client. The chosen design replaces callbacks
   with declared data plus inline inputs.
3. **A message-driven API (queue in, events out).** Better for throughput and decoupling, worse for the request and
   reply shape of a conversation where the use case needs the suggestion before it answers the guest. It stays open
   as a later addition for the outcome and learning side (a use case publishing signals asynchronously) and would be
   an additive change under `/v1/`.
4. **gRPC instead of JSON over HTTP.** Stronger contracts and streaming, but a third-party dependency in a brain whose
   value proposition includes standard library only, and a harder first client. JSON over HTTP with a documented
   shape was preferred; a gRPC facade later would be additive.

What the chosen option gives up: every `suggest` over HTTP ships its candidates across the wire; without callbacks, a
constraint that needs code can only run in-process; and there is no streaming, so a long reply is the use case's to
assemble. Each is accepted for the first two use cases and reversible by addition.
5. **No version mark on disk, keep the formats as they are.** Rejected: the snapshot is the system of record and a
   silent format change is exactly the failure this ADR exists to prevent. The `format` key is absent-means-1, so no
   existing brain needs migration.

## Accepted risk

The API shape is fixed from the first external consumer on. If the six operations prove to be the wrong cut
(for example, if real use cases need the brain to drive the conversation rather than answer the use case), a `/v2/`
is needed and `/v1/` has to be served alongside it for at least one release. The design mitigates this with the
study tutor mapped onto the API on paper before any client exists, and with T10 building the tutor over HTTP with no
brain change allowed in the same commit; if that fails, the contract is wrong and this ADR is reopened before any
other consumer is written.

The prototype standards divergence (standard library server, files on disk, no containers) is accepted for a
design-validation prototype. It means the server is not production-grade: one process, one lock per brain, plain
HTTP behind a TLS terminator, no horizontal scaling.

## Revisit trigger

- Any of: a second external use case beyond the tutor, a brain directory older than 90 days in use, or a request to
  deploy the brain server outside one machine. Each reopens the standards divergence and the scaling limits.
- T10 (the tutor over HTTP) needing a brain change: the contract is wrong; reopen before T8 ships to anyone else.
- A `/v2/` being proposed: this record is superseded by the ADR that introduces it.
- Date: 2027-04-15 at the latest, six months after this record, whatever has happened.

## Library-first amendment

- Date: 2026-10-16. It records the direction the project owner gave ("let's build the brain as a library that could
  be installed in any project from GitHub") and the plan they approved for it (`.harness/PLAN.md`, step 6, in the
  library task). Its final text is confirmed by the owner's review of the pull request, not yet given.

**What changes.** The decision above stands, apart from the order and the primary form:

- The **Python library is the primary form** of the episode API: the `neurons` package, installed from a git tag
  (`pip install "neurons @ git+https://github.com/farithjhg/persisting-ai-neurons@v0.1.0"`), with its own README,
  changelog and stability policy (`neurons/README.md`).
- The **HTTP mapping becomes a thin wrapper over the library**, built as the next task, for non-Python clients. The
  first of these is the ai-waiter-pro backend, written in Node.js. The wrapper maps the library's operations to the
  routes in `docs/BRAIN_SERVER_DESIGN.md` and its errors to the status codes of the design's error table:
  - `KeyError` (an unknown episode, suggestion or commitment) maps to 404;
  - `Vetoed`, `EpisodeClosed` and `AlreadySettled` map to 409;
  - `ValueError` covers several rows of that table: a malformed field maps to 400, and a candidate, `for_item` or
    item naming a neuron that doesn't exist maps to 422. An idempotency key reused for another operation has no
    row yet. The wrapper task (T8) fixes the exact mapping, telling the cases apart before it calls the library.
    Built in `neurons` 0.2.0: the mapping is the error table in `neurons/README.md` ("HTTP server"), with a key
    reused for another operation answered 409 `idempotency_conflict`.

  It adds the brain token, the request limits and the logging. It adds no behaviour the library lacks. An MCP server
  (`docs/PLATFORM.md`, roadmap item 6) is another wrapper of the same kind.
- Alternative 1 ("library only, no server") was rejected as the *only* form. The amendment makes the library the
  *first* form; it is still not the only one.

**What 0.1.0 implements.** The first usable slice of T1 and T3, in-process:

- `declare_constraint` with the `path_hits_record` shape only, and `declare_signal`.
- `open_episode`, `record`, `suggest`, `commit`, `withdraw`, `settle`, `close_episode`, `episode` and `episodes`.
- Idempotency keys that persist with the episode.
- The snapshot's `"format": 1`, which the design had placed in T8.

It does not implement tasks and `advance` (T2), the resolution memory (T4), the `path_misses_fact` and
`reply_omits_fact` shapes, or `props` on writing operations.

Where it differs from the design document:

- **Episode storage.** Records, suggestions and commitments are kept on the episode neuron rather than as neurons of
  their own, and a suggestion's id is `<episode>:s<nnn>` (a record's `<episode>:r<nnn>`, a commitment's `<episode>:c<nnn>`).
- **Withdrawal.** `withdraw` is an operation of its own.
- **Idempotency keys** are kept for the episode's lifetime rather than 24 hours. A key belongs to one operation.
- **Closed episodes.** A write to a closed episode raises `EpisodeClosed` even when it repeats a key; only
  `close_episode` replays after the close.

Each difference is documented in `neurons/README.md`. A change to any of them is a breaking change under the
library's stability policy.

**Deployment direction.** Each item is a follow-up task, not part of this record's scope:

- **A container per brain first.** One process owns one brain directory, which keeps the one-writer rule the store
  relies on.
- **AWS Lambda only after a store built for it.** That means a DynamoDB (or S3) store with conditional writes on the
  event `seq` and one writer per brain. Lambda's concurrent instances and its ephemeral disk break both assumptions of
  today's file store.
- **Amazon Bedrock** for the use cases' own LLM calls (understanding, replies). The brain makes none.
- **AgentCore Runtime and Gateway** for a conversational agent built on a use case:
  - The agent may call the brain's read and suggest operations through the gateway.
  - A `commit` goes only through the use case's backend, so a model can never commit past a veto.
  - AgentCore Memory may hold conversation recall. It does not replace the brain's facts, constraints or learned
    weights.

**Revisit triggers added.** Any of these reopens this amendment:

- a request to run the brain on Lambda or with more than one writer;
- a second non-Python client needing an operation the library lacks;
- the first 1.0 release of the library.
