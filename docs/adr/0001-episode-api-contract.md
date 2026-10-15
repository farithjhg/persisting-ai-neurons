# ADR-0001: The episode API contract and the event schema of the brain server

- Date: 2026-10-15
- Status: proposed
- Deciders: Farith Heras (project owner, acting tech lead), Nextlane EA
- Approved: pending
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
