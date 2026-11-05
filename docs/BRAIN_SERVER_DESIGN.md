# Brain server: the episode API and the resolution memory

Jira: no ACTO ticket

This document designs the two pieces that turn the `neurons` brain into a server other systems can use: the
**episode API**, the contract through which a use case opens an episode, records what happens, asks for suggestions,
commits to actions and closes with an outcome; and the **resolution memory**, what the brain learns from the way a
request was solved so that the next episode is solved better. It builds on `docs/BRAIN_INDEPENDENCE.md`, whose
target architecture (purpose as data, generic episodes, constraints at brain level, learning from use-case signals)
it assumes, and it closes the two gaps that review left open: how a use case running in another process talks to the
brain, and what "learning from how requests were solved" means in terms of neurons and synapses.

Nothing here is implemented in this task. Steps 1–2 of the task made the brain importable alone (the `neurons`
package and `tests/brain/`); this document and the ADR beside it (`docs/adr/0001-episode-api-contract.md`) are the
design that later tasks implement.

## Summary

- **One brain, many use cases, two ways in.** A use case drives the brain either in-process through the Python
  contract or out-of-process through the HTTP episode API. Both expose the same six operations: `open`, `advance`,
  `record`, `suggest`, `commit`, `close`. The HTTP form never calls back into the use case: everything the brain needs
  from the use case arrives either as **data declared when the brain is seeded** (tasks, outcome signals, constraint
  rules, candidate queries) or **inline in the request** (candidates with their prior scores, actions, records).
- **Constraints are enforced by the brain.** A declared constraint is a path pattern over facts and the episode's own
  records (the allergen guard is `candidate -contains-> * -has_allergen-> A` or `candidate -has_allergen-> A`, with
  `A` declared in the episode). The
  brain runs it before every suggestion and every commitment and re-runs it when a record the rule reads arrives, so
  no learned weight, and no client bug, can get a forbidden option through. Constraints that need code run in-process
  only.
- **Every route is authenticated** with a per-brain bearer token distinct from the waiter's admin and staff tokens;
  the API is versioned under `/v1/` with an additive-only rule; `record`, `commit`, `settle` and `close` take an
  idempotency key; the server bounds every request (body size, candidate count, one lock per brain) so a client's
  timeouts and
  retries are safe.
- **The resolution memory** adds three neuron types and one learned relation: a `request` pattern (task, need and
  the types of what was mentioned, never raw text), a `strategy` (a declared way of producing and scoring candidates)
  and a `resolution` (the ordered steps that closed the request, with the strategy of each suggestion), joined by
  `request -solved_by-> resolution`, reinforced from the request's outcome and the use case's signals and decayed
  like every learned weight. `suggest` consults it only to pick the strategy; constraints run after it and never read
  it; it holds ids and types only.
- **The one-way door** is the public shape of the episode API and the on-disk event schema. The ADR records it, now
  `Status: accepted` with a library-first amendment: the Python library is the primary form and the HTTP mapping a
  thin wrapper over it, built in `neurons` 0.2.0.

## Built so far

`neurons` 0.1.0 (`neurons/README.md`, `neurons/episodes.py`) implements the first usable slice of T1 and T3,
in-process. It covers:

- `declare_constraint` (the `path_hits_record` shape) and `declare_signal`, as FACT neurons;
- `open_episode`, `record`, `suggest`, `commit`, `withdraw`, `settle`, `close_episode`, `episode` and `episodes`;
- idempotency keys that persist with the episode;
- learning once per episode from the declared signals, with evidence counting;
- the snapshot's `"format": 1`.

`neurons` 0.2.0 adds T8, the HTTP mapping, as a thin wrapper over the library (`neurons/server.py`, `python -m
neurons.server`), and a TypeScript client (`clients/typescript`). It covers the routes of "HTTP mapping" below that the
library can back, plus `POST .../commitments/{cid}/withdraw`; the per-brain bearer token on every route, health
included, with 403 when none is configured; the error shape and table; `Idempotency-Key` on record, commit, settle
and close; the 64 KB and 200-candidate limits; one lock per brain with a budget answered by 503 and `Retry-After`;
one JSON log line per request; `/v1/health` for liveness and `GET /v1/brains/{brain}` for readiness; and a SIGTERM
that finishes the requests in flight. The error mapping, which the ADR left to T8, is the table in
`neurons/README.md` ("HTTP server").

`neurons` 0.3.0 adds T7, the admin API over a brain, under `/v1/brains/{brain}/admin` behind its own token
(`NEURONS_ADMIN_TOKEN`): facts listed by type and read one at a time with their FACT synapses (so a client builds its
candidates and priors from the brain), facts and synapses declared and deleted, constraints declared in the
`constraint/v1` form of `docs/CONSTRAINT_CONTRACT.md` (`shape`, `engine`, `owner`, `on_fail` and the shape's fields,
answered with `enforced`) and signals declared, listed and deleted; a tenant can't change or delete a use case's
constraint. The TypeScript client gained the matching methods. The library's `declare_constraint` takes the same
form, and `constraints`/`signals` are public. It stops short of this document's admin routes for memory
(recall, forget, awareness, cycle), which stay the waiter's.

Not built yet: tasks and `advance` (T2), the resolution memory (T4, so no `advice` or `request` keys), the evaluation
of the constraint kinds beyond `path`/`absent` (they are stored and listed, not enforced), `query` suggestions,
`depends_on`, `props` on writing operations, and the waiter on the contract (T9).

Where the library differs from this document:

- **Episode storage.** Records, suggestions and commitments live on the episode neuron, not as neurons of their own.
- **Withdrawal.** `withdraw` is an operation of its own.
- **Idempotency keys** last for the episode's lifetime, not 24 hours, and a key belongs to one operation.
- **Closed episodes.** A write to a closed episode raises even when it repeats a key.
- **The HTTP form** (0.2.0) adds codes the error table below lacks: 408 `timeout` (a body that stops arriving) and
  409 `idempotency_conflict`; a 409 veto also carries the `item`. An `Idempotency-Key` on any other write is a 400,
  unknown body fields are a 400, and one process serves one brain. The episode in responses is the library's view
  (`records` is the list, not a count).

The ADR's amendment lists these differences, and they are documented in `neurons/README.md`. Sections below describe
the full design; where they disagree with the library, the library and its README are what is built.

## Context

What exists today, and what the design has to keep.

**The brain.** `neurons/graph.py` holds neurons and synapses in three layers; every change is an event written before
it is applied (`neurons/graph.py:187`), learned weights are Hebbian and clamped (`neurons/graph.py:172`), decay is
applied on read (`neurons/graph.py:293`), and whole groups of neurons can leave and re-enter active memory
(`neurons/graph.py:133`, `neurons/graph.py:138`). `neurons/store.py` wakes a brain from a snapshot plus the later
events (`neurons/store.py:132`) and compacts it (`neurons/store.py:121`). `neurons/privacy.py` masks card numbers,
phone numbers and email addresses (`neurons/privacy.py:93`). The brain is standard library only and, since step 2,
importable without the waiter.

**The episode, as the waiter does it.** A visit is opened with a per-brain counter and an id of the form `visit:0003`
(`examples/waiter_brain/waiter.py:68`), or joined by scanning a table's QR code (`examples/waiter_brain/waiter.py:86`). Every message is
masked first (`examples/waiter_brain/waiter.py:120`), understood by the use case's own matcher, and recorded as an utterance
with `mentions` edges to the facts it names (`examples/waiter_brain/waiter.py:117`). An allergy declaration re-checks what was
already ordered and cancels conflicts (`examples/waiter_brain/waiter.py:302`). A suggestion is refused when it conflicts with a
declared allergy, expires any pending one and is recorded as a `recommendation` neuron with a pending outcome
(`examples/waiter_brain/waiter.py:379`); the pending suggestion is read back and expired by `examples/waiter_brain/waiter.py:333` and
`examples/waiter_brain/waiter.py:337`. An order is refused when unsafe and otherwise becomes an `order_line` with a kitchen
ticket, and settles the pending suggestion as accepted or rejected (`examples/waiter_brain/waiter.py:514`). Payment closes the
visit and consolidates it at once (`examples/waiter_brain/waiter.py:653`, `examples/waiter_brain/waiter.py:658`). The candidates and
scores come from `examples/waiter_brain/recommender.py:19`, the safety check from `examples/waiter_brain/safety.py:17`.

**Learning, as the waiter does it.** Six fixed signals (`examples/waiter_brain/consolidation.py:6`) turn a closed visit into
two learned relations, `pairs_with` and `popular` (`examples/waiter_brain/consolidation.py:25`). The orchestrator's cycle
consolidates, stores away, prunes, forgets and compacts (`examples/waiter_brain/orchestrator.py:63`) under a policy of days
and thresholds (`examples/waiter_brain/orchestrator.py:34`). Proactive moves are a fixed list of waiter rules fired after a
quiet time (`examples/waiter_brain/proactive.py:130`, `examples/waiter_brain/proactive.py:144`).

**The HTTP surface, as the waiter does it.** The server exposes the customer routes (`examples/waiter_brain/server.py:3`), the
admin API behind one bearer token checked in constant time (`examples/waiter_brain/admin.py:83`, `examples/waiter_brain/admin.py:87`)
and the staff API behind another (`examples/waiter_brain/staff.py:23`); errors are one exception type carrying the status code
(`examples/waiter_brain/admin.py:32`). The server is one process, one brain, one lock (`examples/waiter_brain/server.py:152`).

**What the design keeps.** Episode ids `<kind>:<n>` and the prefix rule for an episode's own neurons, so the
orchestrator's "everything that starts with `visit:0003:`" keeps working (`examples/waiter_brain/orchestrator.py:53`); the
event log and snapshot formats; masking before anything is stored; the guarantee that facts are never learned and
that a constraint beats learning; every behaviour the waiter's tests check.

## Episode API

The API has two forms with one meaning. The **Python contract** is what the waiter uses in-process after change 11 of
the review; the **HTTP mapping** is what a use case in another process uses. The brain calls no use-case code from
the HTTP form: what the Python contract gets from callbacks, the HTTP form gets from declared data and inline inputs.

### Concepts

| Concept | What it is | Neuron |
|---|---|---|
| Brain | One directory on disk: facts, episodes, learned weights, archive | the root fact of the use case (`shop:main`, `restaurant:main`) |
| Episode | One run of the use case's purpose for one party: a visit, a study session, a job | `<kind>:<n>`, EPISODIC, with `status`, `task`, `opened_at`, `closed_at`, `outcome`, optional `subject` |
| Task | A step of the purpose; `task -next-> task` edges give the order, and branches | `task:<id>`, FACT (today `stage:*`) |
| Record | Something that happened in the episode: a masked utterance, a declaration, feedback, a kitchen report | `<episode>:<kind><n>`, EPISODIC, with `mentions` edges to facts |
| Suggestion | What the brain proposed and what became of it | `<episode>:r<n>`, EPISODIC, `outcome` in pending, accepted, rejected, lapsed (today's `ignored`, `examples/waiter_brain/waiter.py:340`, renamed) |
| Commitment | What the episode committed to: an order line, a booked exercise, a reserved tool | `<episode>:c<n>`, EPISODIC, with `depends_on` edges to the facts a constraint may re-check |
| Signal | A use-case outcome that drives learning, declared as data | `signal:<id>`, FACT, with the relation it reinforces and the delta |
| Constraint | A hard rule the brain enforces, declared as data | `constraint:<id>`, FACT (see "Constraints as data" below) |

### Operations

**`open`** creates an episode. Python: `brain.open_episode(kind, context={...}, subject=None)` returns the episode id,
allocated from a per-brain counter as today (`examples/waiter_brain/waiter.py:70`), so numbers are never reused after an
episode is stored away. `context` values are masked and stored as the episode's properties (today the table number,
masked at `examples/waiter_brain/waiter.py:75`). The episode starts on the first task of the purpose, or on the task named in
`context.task` if the use case joins an episode mid-way.

**`advance`** moves the episode to the next task. Python: `brain.advance(ep, to_task=None)`. With no argument the
brain follows the single `next` edge of the current task; with one, the target must be reachable from the current
task by `next` edges (one or more hops), otherwise the move is refused. This is what lets a flow loop or skip without
code: the tutor's "check → explain again" and the waiter's "no dessert, straight to the bill" are both edges.

**`record`** adds a record to the episode. Python: `brain.record(ep, kind, data, mentions=(), props=None)`. The brain
masks every string in `data` again (defence in depth: the use case should have masked already, as the waiter does at
`examples/waiter_brain/waiter.py:120`), creates the record neuron, links each mentioned fact and activates it, exactly as the
waiter does for an utterance (`examples/waiter_brain/waiter.py:126`). If `kind` is one that a declared constraint reads
(`declares_allergy` for the allergen rule), the brain re-checks every open commitment of the episode and returns the
conflicts; what to do with them stays the use case's decision (the waiter cancels the order line and its ticket,
`examples/waiter_brain/waiter.py:312`). Two record kinds are reserved: `said` with `data.speaker` set to `assistant` is the
reply moment, where a `reply_omits_fact` constraint runs (and may veto the record, so the use case rephrases before
speaking); `declined` settles the episode's pending suggestion as rejected, which is what a plain "no thanks" does
today (`examples/waiter_brain/waiter.py:598`). Every writing operation (`advance`, `record`, `suggest`, `commit`, `close`) may
also carry `props`, a mapping merged into the episode's own properties after masking: that is how the waiter's
`bill_presented`, `paid_total` and `needs_staff` travel, set today with `set_props` (`examples/waiter_brain/waiter.py:650`).

**`suggest`** asks for the best candidate for a need. Python: `brain.suggest(ep, need, candidates=None)`. The
candidates come from the use case: a list of `(item, prior)` built by its own code, or the name of a **candidate
query** declared at seed time (for the waiter: "items the restaurant serves, in category X, kind Y, not yet ordered").
The brain then:

1. drops every candidate already committed to or already rejected in this episode, as the waiter's recommender
   does (`examples/waiter_brain/waiter.py:365`), then every candidate a constraint vetoes, with the reason;
2. scores the rest: the use case's prior, plus the learned weight of the declared scoring relation (for the waiter
   `target -pairs_with-> item` or `root -popular-> item`, as `examples/waiter_brain/recommender.py:19` does today), the
   resolution memory having only chosen which strategy produced the candidates (next section);
3. expires the episode's pending suggestion, records the winner as a new pending suggestion, and returns the winner,
   the ranked list and the vetoed list.

`suggest` is the only operation that records a suggestion. The graph refuses the suggestion node type from any other
path (the reserved-type guard of the review's target architecture), so "an unsafe option is never suggested" is
enforced, not a convention.

**Settling a suggestion.** A pending suggestion ends in one of three ways, and each has an operation: **accepted**
when `commit` names the suggested item; **rejected** when `record(kind="declined")` arrives, or when `commit` names
another item of the same kind; **lapsed** when the episode moves on without an answer: `advance`, a new `suggest`,
`close`, or an explicit settle (Python: `brain.settle(ep, sid, outcome)`; HTTP: `POST .../suggestions/{id}` with
`{"outcome": "lapsed"}`), which the in-process agenda engine calls when its quiet-time rule fires and an
out-of-process use case calls from its own timer. `settle` also takes a request-kind record (`brain.settle(ep, rid,
"settled")`, HTTP `POST .../records/{rid}`) to say the request it opened was answered. A `declined` record with no
pending suggestion is stored and settles
nothing, as a "no thanks" with nothing pending is treated as a skip today (`examples/waiter_brain/waiter.py:594`). One small,
deliberate change for the in-process waiter: today the automatic stage advance after an order leaves a pending
suggestion pending (`examples/waiter_brain/waiter.py:353`); with `advance` lapsing it, a suggestion never outlives its task.
These are the moments the waiter expires a suggestion today: skipping a course
(`examples/waiter_brain/waiter.py:614`), asking for the bill (`examples/waiter_brain/waiter.py:649`), paying
(`examples/waiter_brain/waiter.py:655`) and the proactive engine's quiet time (`examples/waiter_brain/proactive.py:152`). Rejected and
lapsed are different signals for learning (`examples/waiter_brain/consolidation.py:36` counts only accepted and rejected), so an
HTTP use
case learns exactly what the in-process waiter learns.

**`commit`** records an action the episode commits to. Python: `brain.commit(ep, item, qty=1, depends_on=())`. The
brain runs the constraints on the action first and refuses a vetoed one with the reason, so the use case can explain
and offer an alternative as the waiter does for an unsafe order (`examples/waiter_brain/waiter.py:545`). An allowed commitment
settles the pending suggestion: accepted if it is the suggested item, rejected if it is another item with the same
values of the properties the use case declared as its "kind" (for the waiter, `category` and `kind`,
`examples/waiter_brain/waiter.py:541`), untouched otherwise (today `examples/waiter_brain/waiter.py:539`).

**`close`** ends the episode with an outcome. Python: `brain.close_episode(ep, outcome)`. The brain sets
`status`, `outcome` and `closed_at`, lapses any pending suggestion, and runs learning **exactly once** from the
declared signals, as consolidation is run at payment today (`examples/waiter_brain/waiter.py:658`) and guarded by the
`consolidated` flag (`examples/waiter_brain/consolidation.py:29`). It returns the learned changes. Closing a closed episode
with the same outcome returns the same result; with a different outcome it is refused.

Two reads complete the set: `GET episode` (state, task, properties, records, pending suggestion, commitments) and
`GET episodes` (open ones, by kind and by any property, as `examples/waiter_brain/waiter.py:114` lists open visits and
`examples/waiter_brain/waiter.py:86` finds the open visit at a table when a QR code is scanned: over HTTP that is
`?status=open&props.table=4`).

### What the use case supplies, and how

| The brain needs | Python contract (in-process) | HTTP form (out-of-process) |
|---|---|---|
| Tasks, signals, constraints, candidate queries, scoring relations | `UseCase.seed(brain)` writes them as FACT neurons | The same neurons, written once through the per-brain admin API (`/v1/brains/{brain}/admin/...`, the review's change 10, with its own admin token) |
| Candidates for a need | `UseCase.candidates(brain, ep, need)` | Inline in `suggest`, or a declared candidate query by name |
| A prior score per candidate | `UseCase.score(brain, ep, candidate)` | Inline `prior` on each candidate |
| Constraints | `UseCase.constraints`: declared rules plus, if needed, code | Declared rules only |
| Outcomes to learn from | `UseCase.outcomes(brain, ep)` may add to the declared signals | Declared signals only |
| Proactive moves | `UseCase.agenda` rules run by the in-process agenda engine | The use case polls `GET episode` and acts; agenda rules as data are a later task |

This is the deliberate asymmetry: the HTTP form is a subset that needs no callbacks. A use case that outgrows it
runs in-process. The waiter runs in-process; the tutor, written as proof, is designed to fit the HTTP subset.

### Constraints as data

A constraint neuron carries a rule in one of three shapes. The brain evaluates them; they read **facts and the
episode's own records (and the subject's summary)**, never learned weights.

| Shape | Rule | Example |
|---|---|---|
| `path_hits_record` | Veto a candidate or action if a path from it along any of `paths` ends in a neuron that the episode (or its subject) recorded with `record`. | Allergens: `paths: [[contains, has_allergen], [has_allergen]]`, `record: declares_allergy`. This covers both traversals of `examples/waiter_brain/safety.py:6`: allergens of an ingredient, and an item's own (the sulphites a wine carries, seeded at `examples/waiter_brain/restaurant.py:126`). |
| `path_misses_fact` | Veto if a path from it along `path` ends in a neuron **not** present in the subject's summary relation `fact`. | Tutor prerequisites: `path: [requires]`, `fact: mastered`. |
| `reply_omits_fact` | Veto a reply that contains the value of property `prop` of a neuron the episode's current task points at; evaluated on `record(kind="said")` with `data.speaker` = `assistant`. | Tutor: the answer of the exercise being graded. |

Each rule also declares the record kinds it reads, which is how `record` knows when to re-check commitments, and the
moments it runs at: suggesting, acting, something changed, replying. The waiter's allergen guard becomes one
`path_hits_record` constraint seeded by the waiter; its six guarantees and the tests that pin them are listed in
`docs/BRAIN_INDEPENDENCE.md` and must pass unchanged.

### HTTP mapping

Every route lives under `/v1/brains/{brain}`. The brain name is the directory the server was started with; a server
may host several (the one-process-one-brain limit of `examples/waiter_brain/server.py:152` becomes one lock per brain).

| Operation | Route | Body | Returns |
|---|---|---|---|
| open | `POST /v1/brains/{brain}/episodes` | `{"kind": "visit", "context": {...}, "subject": null}` | `201` episode |
| advance | `POST /v1/brains/{brain}/episodes/{id}/advance` | `{"to_task": "task:bill"}` or `{}` | `200` episode |
| record | `POST /v1/brains/{brain}/episodes/{id}/record` | `{"kind": "said", "data": {...}, "mentions": ["item:rioja"]}` | `200` `{"record": id, "conflicts": [...]}` |
| suggest | `POST /v1/brains/{brain}/episodes/{id}/suggest` | `{"need": "drink", "for": "item:ribeye-steak", "candidates": [{"item": "item:rioja", "prior": 0.9}, ...]}` or `{"need": "drink", "query": "drinks_not_ordered"}` | `200` `{"suggestion": id, "winner": {...}, "ranked": [...], "vetoed": [{"item", "reason"}]}` |
| commit | `POST /v1/brains/{brain}/episodes/{id}/commit` | `{"item": "item:ribeye-steak", "qty": 1, "depends_on": ["item:ribeye-steak"]}` | `200` commitment, or `409` with the veto reason |
| settle | `POST /v1/brains/{brain}/episodes/{id}/suggestions/{sid}` | `{"outcome": "lapsed"}` | `200` suggestion, or `409` if already settled |
| close | `POST /v1/brains/{brain}/episodes/{id}/close` | `{"outcome": "paid"}` | `200` `{"episode": {...}, "learned": [...]}` |
| read | `GET /v1/brains/{brain}/episodes/{id}` | | `200` episode with records, suggestions, commitments |
| list | `GET /v1/brains/{brain}/episodes?status=open&kind=visit&props.table=4` | | `200` `{"episodes": [...]}`, at most 200, oldest first |
| brain | `GET /v1/brains/{brain}` | | `200` stats per layer, learned synapses, open episodes count |
| health | `GET /v1/health` | | `200` `{"ok": true}`, nothing else |

Resource shapes, as JSON:

```json
{"id": "visit:0003", "kind": "visit", "status": "open", "task": "task:mains", "opened_at": 1760000000.0,
 "closed_at": null, "outcome": null, "subject": null, "props": {"table": "4"},
 "pending_suggestion": {"id": "visit:0003:r002", "item": "item:rioja", "for": "item:ribeye-steak",
                        "score": 1.19, "prior": 1.0, "learned": 0.19, "outcome": "pending"},
 "commitments": [{"id": "visit:0003:c001", "item": "item:ribeye-steak", "qty": 1, "status": "open",
                  "depends_on": ["item:ribeye-steak"]}],
 "records": 7,
 "advice": {"request": "request:task:mains/drink/main", "resolution": "resolution:suggest[pair_with_food]>accepted>commit",
            "weight": 0.42}}
```

Two keys come from the resolution memory (next section): `advice`, on `GET episode` and in every `record` response,
is the best-weighted resolution for the open request's pattern, or `null`; and `request`, in the response of the
operation that ended a request (`commit`, `settle`, `advance`, `close`, or the `suggest`/`record` that opened another),
is the id of the request record, `<episode>:q<n>`.

**Authentication.** Every route, the health route included, requires `Authorization: Bearer <brain token>`. The token
is per brain, given to the server at start (`--brain-token` or `WAITER_BRAIN_TOKEN`-style environment variable) and
never stored in the repository or the brain directory; it is checked in constant time as the admin and staff tokens
are today (`examples/waiter_brain/admin.py:87`). The waiter's admin token does not open the episode API and the brain token
does not open the admin API: a use case can run episodes but cannot edit facts. Without a configured token the
episode API answers `403` on every route, as the admin API does (`examples/waiter_brain/admin.py:84`). The standard-library
server speaks plain HTTP, so in any deployment beyond one machine it sits behind a TLS terminator; the design does not
add TLS to the server itself.

```
[BLOCK] ARCH-SEC-01: Endpoint or service-to-service call without authn/authz
Tenet: Security is job 0
Risk here: a brain reachable on a network would let anyone open episodes, read transcripts and steer learning
Do instead: a per-brain bearer token on every route including health, constant-time compared, separate from the admin
and staff tokens; 403 when no token is configured
```

```
[BLOCK] ARCH-SEC-03: Disabling TLS or plaintext sensitive data
Tenet: Security is job 0
Risk here: masked transcripts and tokens would cross the network in clear text
Do instead: localhost only, or a TLS terminator in front of the server; the brain directory stays on an encrypted disk
```

**Versioning.** The path carries the major version. Within `/v1/`, changes are additive only: new optional fields,
new routes, new rule shapes; a field is never removed or re-typed and an error code never changes meaning. A breaking
change opens `/v2/` and `/v1/` stays served for at least one release. The event schema gets the same rule: today's
events carry no version (`neurons/graph.py:184`), so the first implementation adds a `format` key to
`snapshot.json`, absent meaning format 1, and a reader that refuses a format it does not know; events keep their
shape and new ops are only ever added.

```
[WARN] ARCH-BND-05: Breaking API/event change without versioning
Tenet: Prefer two-way doors
Risk here: the first external use case would be tied to whatever shape shipped first
Do instead: /v1/ path version with an additive-only rule, a format key in the snapshot, new event ops only added
```

**Errors.** One error shape, `{"error": "...", "code": "..."}`, with the status codes the waiter's APIs already use
(`README.md:275`) plus two:

| Status | When |
|---|---|
| `400` | Invalid JSON, missing or mistyped field, unknown `kind`, unknown `status` filter |
| `401` | Missing or wrong brain token |
| `403` | Episode API disabled (no token configured), or a brain the token does not open |
| `404` | Unknown brain, episode, task, suggestion, record, record kind or neuron |
| `409` | Episode already closed; `advance` to a task not reachable by `next`; `commit` vetoed by a constraint; `close` with a different outcome than before; `settle` of a suggestion or record already settled |
| `413` | Body over 64 KB, or more than 200 candidates |
| `422` | Candidates or `mentions` naming neurons that do not exist, or a `prior` that is not a number |

**Idempotency.** `record`, `commit`, `settle` and `close` accept an `Idempotency-Key` header (any string up to 128
characters,
chosen by the client per logical action). The brain keeps the keys of the last 24 hours per episode as a property of
the episode; a repeated key returns the first result again with `"replayed": true` and writes nothing. `open` is not
idempotent by key (two opens are two episodes) but is cheap to undo: an episode with no records can be closed with
outcome `abandoned`. `advance` and `suggest` are safe to repeat: a repeated `advance` to the same task is a no-op and a
repeated `suggest` replaces the pending suggestion.

**Timeouts and retries.** The brain's handlers are bounded: the graph is in memory, one lock per brain is held for
the duration of one operation, and the costly operations are capped (200 candidates, 64 KB bodies, 200 episodes per
list). The server answers within the lock's budget or returns `503` with `Retry-After`; it never calls out. The
client sets a connect timeout and a read timeout (2 s and 10 s are the defaults the waiter's own simulator should use
when it moves to HTTP), retries only on `503`, connection errors and timeouts, with exponential backoff and jitter,
and always with the same `Idempotency-Key`, so a retry after a lost response cannot double-record.

```
[WARN] ARCH-RES-01: Network call without an explicit timeout
Tenet: Architect for failure
Risk here: a use case blocked on a brain that is compacting or locked would stall its own users
Do instead: client connect and read timeouts, server-side 503 with Retry-After instead of queueing behind the lock
```

```
[WARN] ARCH-RES-02: Retries without backoff, jitter, and an idempotent receiver
Tenet: Architect for failure
Risk here: a retried commit after a lost response would order twice and learn twice
Do instead: Idempotency-Key on record, commit, settle and close, kept 24 h per episode; retry only on 503, timeouts and
connection errors, with exponential backoff and jitter
```

**Operations.** Each request writes one structured log line (brain, episode, operation, status, duration, idempotency
replay flag) and the server counts requests and errors per operation; the health route reports liveness only, and a
`GET /v1/brains/{brain}` with the token reports readiness (snapshot loaded, log open). The SLO for a single brain on
one machine: 99% of operations under 50 ms, measured at the server, with compaction excluded and reported separately.

```
[ADVISE] ARCH-OPS-01: New service or endpoint with no SLO stated
Tenet: Architect for failure
Risk here: no way to tell a slow brain from a broken use case
Do instead: 99% of episode operations under 50 ms per brain, compaction reported separately; one log line per request
```

```
[ADVISE] ARCH-OPS-03: No health/readiness endpoints or graceful shutdown
Tenet: Architect for failure
Risk here: a restart during compaction could be mistaken for a crash by whatever supervises the server
Do instead: /v1/health for liveness, GET brain for readiness, and shutdown that finishes the in-flight operation and
flushes activity before closing the log. The probe carries the brain token like every other caller; a server started
without a token answers 403 and is reported unhealthy on purpose, since it cannot serve anyone
```

## Resolution memory

Today the brain learns **what** goes with what: `pairs_with` between dishes and drinks, `popular` between the
restaurant and a dish (`examples/waiter_brain/consolidation.py:25`). It does not learn **how** a request was solved. When a
guest asks for a drink recommendation, the waiter always pairs with the last food if there is one and falls back to
popularity otherwise (`examples/waiter_brain/waiter.py:364`, `examples/waiter_brain/recommender.py:24`); nothing records whether
pairing or popularity, or a hint or an easier exercise for the tutor, closed that kind of request well, so nothing
improves the choice next time. The resolution memory adds exactly that, as neurons and synapses, with the same
reinforce-and-decay mechanics as every other learned weight.

### What is learned

Three neuron types and one learned relation:

| Neuron | Layer | Id | What it holds |
|---|---|---|---|
| Request pattern | LEARNED | `request:<task>/<need>/<shape>` | A kind of request, by the **task** it arrived in, the **need** named by the use case (`drink`, `hint`, `person`), and the **shape**: the type of the `for` target, if any, plus the entity *types* mentioned and their counts, never ids, never text (`recommend` a drink for the last food, a `main`, with one drink kind named → `request:task:mains/drink/main+kind`) |
| Strategy | FACT | `strategy:<id>` | A way to produce candidates and score them, declared by the use case at seed time: a candidate query plus a scoring relation (`strategy:pair_with_food` = items of the asked category not yet ordered, scored by `last_food -pairs_with-> item`; `strategy:popular` = the same items scored by `root -popular-> item` plus the incoming learned `pairs_with` weights, as `examples/waiter_brain/recommender.py:29` does; a strategy whose query needs a `for` target is inapplicable without one and is skipped) |
| Resolution | LEARNED | `resolution:<steps>` | The ordered **kinds** of operations that took a request to its end within the task, with the strategy of each suggestion and how it was settled: `resolution:suggest[pair_with_food]>accepted>commit`, `resolution:suggest[pair_with_food]>declined>suggest[pair_with_food]>accepted>commit`, `resolution:suggest[pair_with_food]>lapsed>moved_on`, `resolution:record[call_staff]>settled` |

and the synapse `request -solved_by-> resolution` in the LEARNED layer, written only through `reinforce`, which
clamps and decays it like every learned weight (`neurons/graph.py:172`, `neurons/graph.py:293`). A request pattern
also carries two counters as properties, `seen`, which the brain increments when a request of that pattern ends, and
`closed_well`, incremented at `close` when the request's delta is positive, so the awareness report can say how often
a kind of request occurs and how often it ends well.

Nothing about a person enters this memory, and it is built only from records that were already masked. The pattern
holds a task id, a need and entity types; the resolution holds
operation kinds and strategy ids; the subject of an episode, when there is one, lives in the subject's summary (a
FACT record, `docs/BRAIN_INDEPENDENCE.md:315`) and never in a learned synapse, as the review already requires for the
tutor (`docs/BRAIN_INDEPENDENCE.md:301`).

### How it is written

The brain keeps, per episode, at most one **open request**. It starts when `suggest` is called with a need and no
request is open, or when `record` arrives with a kind the use case declared as a request (`call_staff`, `ask_hint`).
While it is open, every `suggest` for the same need continues it, and every settlement of a suggestion is a step
inside it, not its end: `declined` (the record), `lapsed` (a lapse by `settle` or by the quiet-time rule),
`accepted` or `rejected` (by the commit that ends it). It ends at the first of:

- a `commit` of an item **of the requested need**: the step `accepted` if it is the pending suggestion, `rejected`
  if `commit` settles the pending suggestion as rejected (same declared kind properties), `lapsed` if a suggestion
  of another kind was pending, nothing if none was; then `commit`, outcome `committed`. A commit of another need (a
  dessert while a drink is pending) is not part of the request and does not
  end it;
- an explicit `settle` of a request-kind record (the staff call answered): outcome `settled`;
- `advance` or `close`: outcome `moved_on`, with a pending suggestion lapsing first (step `lapsed`);
- a `suggest` or request-kind record for a **different need**: outcome `moved_on`, and the new request opens.

The steps between start and end, in order, with the strategy of each `suggest`, name the resolution:
`suggest[pair_with_food]>accepted>commit`; `suggest[pair_with_food]>declined>suggest[pair_with_food]>accepted>commit`
("no thanks", then a second pairing suggestion taken); `suggest[pair_with_food]>lapsed>moved_on` (no answer, the
guest moved on); `record[call_staff]>settled`. When the request ends, the brain creates or touches the pattern and
resolution neurons (idempotent on their ids), records `<episode>:q<n>` as an EPISODIC record naming both and the
outcome, and returns that id in the response (`"request": "visit:0003:q002"`) so the use case can refer to it later.

Learning happens at `close`, once, with the episode's other learning (`examples/waiter_brain/waiter.py:658`,
`examples/waiter_brain/consolidation.py:29`). For every request record of the episode the brain reinforces
`request -solved_by-> resolution` by one delta, the sum of two parts:

- the delta for the request's **outcome**: `committed` and `settled` +0.3, `moved_on` −0.1, unless the use case
  declares other values;
- the deltas of the **signals attached to the request**. A signal is a record kind the use case declared with a delta
  (a `signal:` neuron, as the review's purpose-as-data proposes, `docs/BRAIN_INDEPENDENCE.md:170`); the settlement
  steps are signals too (the waiter declares `accepted` +0.5 and `rejected` −0.3, today's values,
  `examples/waiter_brain/consolidation.py:6`, `examples/waiter_brain/consolidation.py:7`, and nothing for `lapsed`). A signal record
  attaches to the request named in its
  `data.request`, or, when it names none, to the request that ended most recently in the same task. That is how a
  result arriving after the request ended still reaches it: the tutor's `solved_after_hint` on the next attempt, the
  waiter's praise of a dish at the check-back (`liked`, +0.3, `examples/waiter_brain/consolidation.py:10`).

The episode's own outcome (`paid`, `recap_done`) is not added to the delta; it is counted in the pattern's
`closed_well` and shown by the awareness report. The waiter's `pairs_with` and `popular` weights are learned from
the same settlement records with today's values, so they come out exactly as today; the resolution memory is learned
beside them.

### How it is read

`suggest` consults the memory **before** scoring and **only to choose the strategy**:

1. With inline candidates, the use case has already chosen how to look; the brain records the strategy as
   `strategy:client` and learns from the outcome, but changes nothing. This is the HTTP use case's position until it
   declares strategies.
2. With a declared candidate query, or with no candidates at all, the brain builds the request pattern for the
   current task, need and shape, drops the strategies that are inapplicable here (no `for` target, no pairing), and
   scores each remaining strategy `S` over the pattern's resolutions `R`, with `w(R)` the effective weight of
   `request -solved_by-> R`: `S` gains `w(R)` once for every `R` whose **last** suggestion used `S` (the one that
   was accepted, or the one standing when the request moved on), and loses `|w(R)|` once for every `R` in which `S`
   made a suggestion **before the last one** (it was declined or lapsed and the request went on). So
   `suggest[pair_with_food]>accepted>commit` at +0.8 credits pairing +0.8; `suggest[pair_with_food]>declined>
   suggest[pair_with_food]>accepted>commit` at +0.5 gives pairing +0.5 −0.5 = 0 (a strategy that needed two tries
   earns nothing from that resolution); `suggest[pair_with_food]>lapsed>moved_on` at −0.1 debits pairing 0.1. The
   strategy with the highest score wins; ties, and a pattern never seen, fall back to the use case's declared order,
   which with applicability gives today's behaviour (pairing when there is a last food, popularity otherwise,
   `examples/waiter_brain/recommender.py:24`). A strategy is chosen per `suggest` from the weights as they are, which change
   only at `close`, so within one request the same strategy is chosen again after a decline, as the waiter does today
   (`examples/waiter_brain/waiter.py:604`); a different strategy gets its turn when the first one's score has fallen below
   it. A use case may declare an exploration rate, under which that fraction of suggestions uses the second-best
   strategy so a once-rejected one can recover sooner; the waiter declares none, so its suggestions never diverge
   from today's. The choice is recorded on the suggestion (`strategy`, `explored`) so the awareness report can show
   what the brain tried.
3. The chosen strategy's candidates then go through the constraints, the exclusions and the scoring exactly as
   the Episode API section describes. The memory never adds a candidate, never changes a score and never bypasses a
   veto: it decides which declared way of looking is tried first, nothing else.

For requests that are not suggestions, the memory is **advice**: `GET episode` and the `record` response carry, for
the open request's pattern, the best-weighted resolution and its weight (`"advice": {"request":
"request:task:mains/person/-",
"resolution": "resolution:record[call_staff]>settled", "weight": 0.42}`). An in-process use case can read it in an
agenda rule; an
out-of-process one can read it from the response. The brain never acts on this advice itself.

### Why a constraint still beats it

Three properties of the design make it impossible for the memory to get a forbidden option through:

- Constraints read FACT and EPISODIC neurons only: the rule evaluator walks paths with the layer fixed to FACT and
  reads records with it fixed to EPISODIC (today `paths` and `out` return every layer when none is given,
  `neurons/graph.py:295`, `neurons/graph.py:272`; `paths` has no layer argument today, so T1 gives it one and the
  evaluator always passes FACT). The memory lives in LEARNED neurons
  and synapses, and no rule shape reads a learned weight.
- The memory runs before the constraints and only picks a strategy; every candidate the strategy produces is vetoed
  or kept by the constraints afterwards, and `suggest` is the only path to a suggestion node.
- `reinforce` writes the LEARNED layer and nothing else (`neurons/graph.py:178`), so no amount of learning can
  create, delete or re-link a fact, a constraint or a task.

The waiter's six allergen guarantees (`docs/BRAIN_INDEPENDENCE.md:242`) therefore hold unchanged, and the test that
pins "learning never ranks an unsafe dish" (`tests/test_safety.py:36`) is the acceptance test for this section as
well: a brain whose resolution memory is saturated in favour of the strategy that would produce an unsafe dish must
still never suggest it.

### Decay, pruning and forgetting

The memory ages like every other learned weight. A `solved_by` synapse halves every half-life unused
(`neurons/graph.py:293`), is pruned by the orchestrator when its weight falls under the policy's threshold and it has
not been used for the policy's number of days (`examples/waiter_brain/orchestrator.py:79`, `examples/waiter_brain/orchestrator.py:83`),
and a request or resolution neuron with no synapses left is deleted in the same cycle. Request records
(`<episode>:q<n>`) belong to their episode: they are stored away and forgotten with it
(`examples/waiter_brain/orchestrator.py:105`, `examples/waiter_brain/orchestrator.py:132`).
Forgetting an episode keeps the anonymous weights, as
today
(`examples/waiter_brain/orchestrator.py:134`); forgetting a subject deletes its summary and its episodes, and the patterns stay
because they hold nothing of the subject.

```
[BLOCK] ARCH-SEC-04: PII copied to a new store without purpose and retention
Tenet: Security is job 0
Risk here: a memory of "how requests were solved" could become a shadow transcript of what guests and students said
Do instead: patterns hold task ids, needs and entity types; resolutions hold operation kinds and strategy ids; no
text, no entity ids of people, no subject ids. Purpose: choosing the strategy for the next request of the same kind.
Retention: decay and pruning under the orchestrator's policy. Deletion: request records go with their episode on
forget; patterns and resolutions are anonymous and are deleted when their last synapse is pruned
```

## Constraints and privacy

**Order of evaluation.** For every `suggest`: resolution memory (strategy choice) → candidate query or inline list →
exclusions (committed, rejected) → constraints at the suggesting moment → scoring → record. For every `commit`:
constraints at the acting moment → settle the pending suggestion → record. For every `record`: masking → store →
constraints at the "something changed" moment over open commitments, when the record's kind is one a rule reads →
reply constraints, when the record is the assistant speaking. Constraints run inside the brain's lock, on the graph
as it is at that moment, so a declaration and a commitment from two requests of the same episode cannot interleave.

**What a constraint may read.** FACT neurons and edges, the episode's EPISODIC records and commitments, and the
subject's summary (FACT), with the walk's layer fixed, never left open. A rule shape that reads LEARNED weights does
not exist and is not to be added: that is the whole
guarantee. Constraints never call out of the process and never read the clock, so they
are deterministic and
replayable from the event log.

**What is stored where, and what masking covers.**

| Data | Where | Masked? | Leaves with |
|---|---|---|---|
| What was said (`said` records) | EPISODIC, the episode's prefix | Yes, by the use case and again by the brain (`neurons/privacy.py:93`) | the episode (store away, forget) |
| Declarations, commitments, suggestions, request records | EPISODIC, the episode's prefix | Values are neuron ids and numbers; strings masked | the episode |
| Episode properties (`props`) | EPISODIC, on the episode | Yes | the episode |
| Subject summary | FACT, `subject:<id>` | The use case writes facts about a subject id, never a name | forgetting the subject |
| Learned weights, request patterns, resolutions | LEARNED | Nothing to mask: ids and numbers only | pruning |
| Brain token | Server process environment | Never stored | the process |

Masking covers card numbers, phone numbers and email addresses (`neurons/privacy.py:93`); names are not masked, which
is why a use case that may receive names (the tutor) must keep them out of records and out of the subject summary, as
the review already states (`docs/BRAIN_INDEPENDENCE.md:301`).

## Worked examples

**The waiter: a drink for the steak.** A guest at task `task:mains` has ordered the ribeye and asks "what would you
recommend to drink?". The use case's understander yields a `recommend` intent with category `drink` and the last food
as the target (`examples/waiter_brain/waiter.py:500`). Over the Python contract it calls `brain.suggest(ep, need="drink")`
with no candidates. The brain builds `request:task:mains/drink/main` (the `for` target is a main, nothing else was
mentioned), scores the two applicable strategies from the pattern's resolutions (say 0.9 for pairing, from visits
where the pairing was taken, 0.2 for popularity), picks `strategy:pair_with_food`, runs its candidate query (drinks
not yet ordered), drops the Rioja if a sulphite allergy is declared (the `path_hits_record` rule through
`[has_allergen]`), scores the rest by the fact pairing plus the learned pairing, as `examples/waiter_brain/recommender.py:25`
does, records the suggestion and returns it. The guest orders it: `commit` settles the suggestion (step `accepted`)
and ends the request as `resolution:suggest[pair_with_food]>accepted>commit`, outcome `committed`. At payment,
`close` reinforces `pairs_with` by +0.5 as today and `request -solved_by-> resolution` by +0.8: +0.3 for
`committed` and +0.5 for the `accepted` signal.

Had the guest said "no thanks" (a `declined` record, a step) and taken the second pairing suggestion, the one
resolution would have been `suggest[pair_with_food]>declined>suggest[pair_with_food]>accepted>commit`, reinforced by
+0.5 (+0.3 committed, +0.5 accepted, −0.3 rejected), and pairing would gain and lose 0.5 on it: nothing learned
about the strategy, while `steak -pairs_with-> rioja` is debited and `steak -pairs_with-> albariño` credited
exactly as today. Had the guest not answered and ordered dessert, the request would have ended at `advance` as
`suggest[pair_with_food]>lapsed>moved_on`, −0.1, debiting pairing by 0.1; after enough visits where pairing
suggestions for this pattern lapsed, pairing's score falls below popularity's (0 while never tried), popularity is
tried first, and from then on its own resolutions decide. The `pairs_with` weights are never touched by the memory;
they are learned as today.

**The tutor: a stuck student.** A student at task `task:practise` has answered an exercise wrongly twice. The tutor
records `ask_hint` (a declared request kind). Its declared strategies are `strategy:explain_again` (explanations of
the concept, scored by `misconception -resolved_by-> explanation`) and `strategy:easier_exercise` (exercises of the
concept with lower difficulty). The pattern is `request:task:practise/hint/concept`. For a new course the weights are
empty, so the declared order applies and an explanation is suggested; the `reply_omits_fact` rule vetoes any
explanation text containing the graded exercise's answer, and the `path_misses_fact` rule vetoes a concept whose
prerequisites are not in the student's summary. The tutor commits to the explanation (step `accepted`, the request
ends as `resolution:record[ask_hint]>suggest[explain_again]>accepted>commit`, and the response names it,
`session:0007:q003`). If the student solves the next attempt, the tutor records `solved_after_hint`, a kind it
declared as a signal of +0.5, with `data.request` set to that id (or omitted: it would attach to the request that
ended last in `task:practise` anyway); if the student is still wrong, it records `still_wrong`, declared −0.3. The
tutor declares no settlement deltas, so at `close` the resolution is reinforced by +0.8 in the first case (+0.3
committed, +0.5 solved) and by 0 in the second
(+0.3 −0.3). Over the course's sessions the brain learns, per pattern, whether explaining again or an easier exercise
unblocks students, without ever holding a student's name or words in the learned layer.

**What the second example shows.** The tutor runs over HTTP with declared strategies and no code in the brain, and
needs nothing from the brain the waiter does not: the same six operations, the same three rule shapes, the same
memory. Its one extra is the `summarize` step that writes the subject's summary, already in the review's target
architecture.

## Guardrail notices

Every nxl-ea notice this design raises, in one list for the ADR and the PR. The notices shown in full above are
summarised here with where they are handled; the two not shown above are given in full.

| Rule | Tier | Handled |
|---|---|---|
| ARCH-DEC-01, one-way door (public API shape, event schema) | BLOCK | `docs/adr/0001-episode-api-contract.md`, `Status: accepted` (2026-10-16) with the library-first amendment; T8 becomes a thin wrapper over the library |
| ARCH-SEC-01, unauthenticated endpoint | BLOCK | per-brain bearer token on every route including health; 403 when none is configured (Episode API, "Authentication") |
| ARCH-SEC-03, plaintext sensitive data | BLOCK | localhost or a TLS terminator; encrypted disk (Episode API, "Authentication") |
| ARCH-SEC-04, PII in a new store without purpose and retention | BLOCK | ids and types only; purpose, decay, pruning and deletion stated (Resolution memory, "Decay, pruning and forgetting") |
| ARCH-BND-05, breaking change without versioning | WARN | `/v1/` path version, additive-only, snapshot format key (Episode API, "Versioning") |
| ARCH-RES-01, network call without a timeout | WARN | client timeouts; server 503 with Retry-After (Episode API, "Timeouts and retries") |
| ARCH-RES-02, retries without backoff and an idempotent receiver | WARN | Idempotency-Key on record, commit, settle and close; backoff and jitter (same) |
| ARCH-OPS-01, no SLO | ADVISE | 99% of operations under 50 ms per brain; one log line per request (Episode API, "Operations") |
| ARCH-OPS-03, no health or readiness, no graceful shutdown | ADVISE | `/v1/health`, `GET brain`, shutdown that finishes in-flight work (same) |
| ARCH-DATA-04, unbounded query or payload | ADVISE | below |

```
[BLOCK] ARCH-DEC-01: One-way door taken casually: public API shape, unversioned event schema
Tenet: Prefer two-way doors
Risk here: the episode API's shape and the event log's schema will have external consumers and years of data behind them
Do instead: docs/adr/0001-episode-api-contract.md, Status: proposed, reviewed by the tech lead and EA before the
HTTP implementation starts; /v1/ with an additive-only rule; a snapshot format key
```

```
[ADVISE] ARCH-DATA-04: Unbounded query, payload, or result set
Tenet: Architect for failure
Risk here: a list of every episode, or a request with thousands of candidates, holding the brain's lock
Do instead: 200 episodes per list, 200 candidates per suggest, 64 KB bodies, 413 beyond
```

Also applies: ARCH-CONV-01/03/04 (BLOCK, greenfield only): this is a personal prototype on the Python standard library
with files on disk, not a Nextlane production service; the divergence from PostgreSQL, containers and the TypeScript,
Java or C# standard is recorded in the ADR as the accepted state of a prototype, to be revisited if the brain server is
ever productised. ARCH-CONV-14 (ADVISE): one brain directory per use case is the tenant partitioning today, by
construction; a shared multi-tenant brain is out of scope and would reopen the ADR.

## Next tasks

The implementation, in the order the dependencies allow, each as its own harnessed task. Review change numbers refer
to `docs/BRAIN_INDEPENDENCE.md`; effort is in working days for one developer who knows the code.

| # | Task | Builds on | Effort | Done when |
|---|---|---|---|---|
| T1 | **Partly built in `neurons` 0.1.0: the `path_hits_record` shape and the evaluator.** Constraints as data (change 3): `neurons/constraints.py` with the three rule shapes, `neurons/suggest.py` with the reserved suggestion type, the allergen rule seeded by the waiter with both paths, protections as data | this task | 3–4 | `tests/test_safety.py` and the kitchen and allergy-greeting tests pass unchanged; breaking each rule shape on purpose fails a safety test; a test seeds a LEARNED edge on a fact relation and shows the evaluator never follows it |
| T2 | Purpose as data (change 4): goal, role, task and signal neurons; `advance` through `next` edges; a knowledge upgrade turning `stage:*` into tasks | T1 | 2–3 | the customer-agent simulations give the same transcripts |
| T3 | **Partly built in `neurons` 0.1.0: episodes without tasks or `advance`.** Generic episodes (change 5) with `open`, `advance`, `record`, `commit`, `close`, `settle`, `props`, reserved record kinds, idempotency keys | T2 | 2–3 | restarts mid-episode and replayed logs behave as today; the persistence and crash tests pass |
| T4 | Learning from declared signals (change 6) and the resolution memory: request, strategy and resolution neurons, `solved_by`, strategy choice in `suggest`, advice in responses | T3 | 3–4 | learned `pairs_with`/`popular` weights after `demo.py`'s five nights are identical to today's; a new test shows a strategy overtaking another after rejections, and `tests/test_safety.py:36` still passes with a saturated memory |
| T5 | Orchestrator and agenda for any episode (changes 7, 8), including request neurons in pruning and awareness | T4 | 2–2.5 | the orchestrator and proactive tests pass; awareness reports request patterns |
| T6 | Generic understanding (change 9) | T1 | 2–3 | zero changes in the before/after intent diff over every test string |
| T7 | **Built in `neurons` 0.3.0 for facts, synapses, constraints and signals (the memory routes stay the waiter's).** Admin API over a brain, per brain (change 10) | T1 | 0.5–1 | admin tests pass with `/v1/brains/{brain}/admin/...`; a client seeds a brain and reads its facts over HTTP (no aliases of the waiter's routes: they stay in `examples/waiter_brain/admin.py`) |
| T8 | **Built in `neurons` 0.2.0, as a thin wrapper over the library, with a TypeScript client.** The HTTP episode API: routes, brain token, errors, idempotency store, limits, health, logging, `format` key in the snapshot | T3, T7, ADR accepted | 3–4 | a test client runs a visit end to end over HTTP with a declined and a lapsed suggestion, replays an idempotent commit, and is refused without the token |
| T9 | The waiter on the contract (change 11), in-process | T1–T7 | 1–2 | full suite, `simulate.py` and `demo.py` give the same results |
| T10 | The study tutor over HTTP (change 12), with subjects and `summarize` | T4, T5, T8 | 2–3 | `tests/tutor/` passes with no brain change in the same commit |
| T11 | **`neurons/README.md` built in 0.1.0.** Documentation (change 13): `neurons/README.md`, the top-level README brain-first, the design validation note | T10 | 0.5–1 | `neurons/README.md` builds the fake use case of `tests/brain/` end to end and the top-level README's quick start runs as written |

About 21–30 days in total. T6 can run alongside T2–T5. T8 (`neurons` 0.2.0) and T7 (0.3.0) are built, as thin wrappers over the library. The first user-visible outcome
comes with T4: the waiter choosing pairing or popularity from experience rather than by a fixed rule.
