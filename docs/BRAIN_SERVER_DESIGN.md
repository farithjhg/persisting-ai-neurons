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
  idempotency key; the server bounds every request (body size, candidate count, one lock per brain) so a client's timeouts and
  retries are safe.
- **The resolution memory** adds two neuron types and one learned relation: a `request` pattern (intent plus entity
  types, never raw text), a `resolution` (the ordered actions that closed the request) and `request -solved_by->
  resolution`, reinforced by the episode's outcome signals and decayed like every learned weight. `suggest` consults it
  before the use case's own scores; constraints run after it and never read it; it holds masked identifiers only.
- **The one-way door** is the public shape of the episode API and the on-disk event schema. The ADR records it with
  `Status: proposed`; the HTTP implementation starts only once the ADR is accepted.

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
(`waiter_brain/waiter.py:68`), or joined by scanning a table's QR code (`waiter_brain/waiter.py:86`). Every message is
masked first (`waiter_brain/waiter.py:120`), understood by the use case's own matcher, and recorded as an utterance
with `mentions` edges to the facts it names (`waiter_brain/waiter.py:117`). An allergy declaration re-checks what was
already ordered and cancels conflicts (`waiter_brain/waiter.py:302`). A suggestion is refused when it conflicts with a
declared allergy, expires any pending one and is recorded as a `recommendation` neuron with a pending outcome
(`waiter_brain/waiter.py:379`); the pending suggestion is read back and expired by `waiter_brain/waiter.py:333` and
`waiter_brain/waiter.py:337`. An order is refused when unsafe and otherwise becomes an `order_line` with a kitchen
ticket, and settles the pending suggestion as accepted or rejected (`waiter_brain/waiter.py:514`). Payment closes the
visit and consolidates it at once (`waiter_brain/waiter.py:653`, `waiter_brain/waiter.py:658`). The candidates and
scores come from `waiter_brain/recommender.py:19`, the safety check from `waiter_brain/safety.py:17`.

**Learning, as the waiter does it.** Six fixed signals (`waiter_brain/consolidation.py:6`) turn a closed visit into
two learned relations, `pairs_with` and `popular` (`waiter_brain/consolidation.py:25`). The orchestrator's cycle
consolidates, stores away, prunes, forgets and compacts (`waiter_brain/orchestrator.py:63`) under a policy of days
and thresholds (`waiter_brain/orchestrator.py:34`). Proactive moves are a fixed list of waiter rules fired after a
quiet time (`waiter_brain/proactive.py:130`, `waiter_brain/proactive.py:144`).

**The HTTP surface, as the waiter does it.** The server exposes the customer routes (`waiter_brain/server.py:3`), the
admin API behind one bearer token checked in constant time (`waiter_brain/admin.py:83`, `waiter_brain/admin.py:87`)
and the staff API behind another (`waiter_brain/staff.py:23`); errors are one exception type carrying the status code
(`waiter_brain/admin.py:32`). The server is one process, one brain, one lock (`waiter_brain/server.py:152`).

**What the design keeps.** Episode ids `<kind>:<n>` and the prefix rule for an episode's own neurons, so the
orchestrator's "everything that starts with `visit:0003:`" keeps working (`waiter_brain/orchestrator.py:53`); the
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
| Suggestion | What the brain proposed and what became of it | `<episode>:r<n>`, EPISODIC, `outcome` in pending, accepted, rejected, lapsed (today's `ignored`, `waiter_brain/waiter.py:340`, renamed) |
| Commitment | What the episode committed to: an order line, a booked exercise, a reserved tool | `<episode>:c<n>`, EPISODIC, with `depends_on` edges to the facts a constraint may re-check |
| Signal | A use-case outcome that drives learning, declared as data | `signal:<id>`, FACT, with the relation it reinforces and the delta |
| Constraint | A hard rule the brain enforces, declared as data | `constraint:<id>`, FACT (see "Constraints as data" below) |

### Operations

**`open`** creates an episode. Python: `brain.open_episode(kind, context={...}, subject=None)` returns the episode id,
allocated from a per-brain counter as today (`waiter_brain/waiter.py:70`), so numbers are never reused after an
episode is stored away. `context` values are masked and stored as the episode's properties (today the table number,
masked at `waiter_brain/waiter.py:75`). The episode starts on the first task of the purpose, or on the task named in
`context.task` if the use case joins an episode mid-way.

**`advance`** moves the episode to the next task. Python: `brain.advance(ep, to_task=None)`. With no argument the
brain follows the single `next` edge of the current task; with one, the target must be reachable from the current
task by `next` edges (one or more hops), otherwise the move is refused. This is what lets a flow loop or skip without
code: the tutor's "check → explain again" and the waiter's "no dessert, straight to the bill" are both edges.

**`record`** adds a record to the episode. Python: `brain.record(ep, kind, data, mentions=(), props=None)`. The brain
masks every string in `data` again (defence in depth: the use case should have masked already, as the waiter does at
`waiter_brain/waiter.py:120`), creates the record neuron, links each mentioned fact and activates it, exactly as the
waiter does for an utterance (`waiter_brain/waiter.py:126`). If `kind` is one that a declared constraint reads
(`declares_allergy` for the allergen rule), the brain re-checks every open commitment of the episode and returns the
conflicts; what to do with them stays the use case's decision (the waiter cancels the order line and its ticket,
`waiter_brain/waiter.py:312`). Two record kinds are reserved: `said` with `data.speaker` set to `assistant` is the
reply moment, where a `reply_omits_fact` constraint runs (and may veto the record, so the use case rephrases before
speaking); `declined` settles the episode's pending suggestion as rejected, which is what a plain "no thanks" does
today (`waiter_brain/waiter.py:598`). Every writing operation (`advance`, `record`, `suggest`, `commit`, `close`) may
also carry `props`, a mapping merged into the episode's own properties after masking: that is how the waiter's
`bill_presented`, `paid_total` and `needs_staff` travel, set today with `set_props` (`waiter_brain/waiter.py:650`).

**`suggest`** asks for the best candidate for a need. Python: `brain.suggest(ep, need, candidates=None)`. The
candidates come from the use case: a list of `(item, prior)` built by its own code, or the name of a **candidate
query** declared at seed time (for the waiter: "items the restaurant serves, in category X, kind Y, not yet ordered").
The brain then:

1. drops every candidate already committed to or already rejected in this episode, as the waiter's recommender
   does (`waiter_brain/waiter.py:365`), then every candidate a constraint vetoes, with the reason;
2. scores the rest: the use case's prior, plus the learned weight of the declared scoring relation (for the waiter
   `target -pairs_with-> item` or `root -popular-> item`, as `waiter_brain/recommender.py:19` does today), plus the
   resolution memory's vote (next section);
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
out-of-process use case calls from its own timer. A `declined` record with no pending suggestion is stored and settles
nothing, as a "no thanks" with nothing pending is treated as a skip today (`waiter_brain/waiter.py:594`). One small,
deliberate change for the in-process waiter: today the automatic stage advance after an order leaves a pending
suggestion pending (`waiter_brain/waiter.py:353`); with `advance` lapsing it, a suggestion never outlives its task. These are the moments the waiter expires a suggestion today: skipping a course
(`waiter_brain/waiter.py:614`), asking for the bill (`waiter_brain/waiter.py:649`), paying
(`waiter_brain/waiter.py:655`) and the proactive engine's quiet time (`waiter_brain/proactive.py:152`). Rejected and
lapsed are different signals for learning (`waiter_brain/consolidation.py:36` counts only accepted and rejected), so an HTTP use
case learns exactly what the in-process waiter learns.

**`commit`** records an action the episode commits to. Python: `brain.commit(ep, item, qty=1, depends_on=())`. The
brain runs the constraints on the action first and refuses a vetoed one with the reason, so the use case can explain
and offer an alternative as the waiter does for an unsafe order (`waiter_brain/waiter.py:545`). An allowed commitment
settles the pending suggestion: accepted if it is the suggested item, rejected if it is another item with the same
values of the properties the use case declared as its "kind" (for the waiter, `category` and `kind`,
`waiter_brain/waiter.py:541`), untouched otherwise (today `waiter_brain/waiter.py:539`).

**`close`** ends the episode with an outcome. Python: `brain.close_episode(ep, outcome)`. The brain sets
`status`, `outcome` and `closed_at`, lapses any pending suggestion, and runs learning **exactly once** from the
declared signals, as consolidation is run at payment today (`waiter_brain/waiter.py:658`) and guarded by the
`consolidated` flag (`waiter_brain/consolidation.py:29`). It returns the learned changes. Closing a closed episode
with the same outcome returns the same result; with a different outcome it is refused.

Two reads complete the set: `GET episode` (state, task, properties, records, pending suggestion, commitments) and
`GET episodes` (open ones, by kind and by any property, as `waiter_brain/waiter.py:114` lists open visits and
`waiter_brain/waiter.py:86` finds the open visit at a table when a QR code is scanned: over HTTP that is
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
| `path_hits_record` | Veto a candidate or action if a path from it along any of `paths` ends in a neuron that the episode (or its subject) recorded with `record`. | Allergens: `paths: [[contains, has_allergen], [has_allergen]]`, `record: declares_allergy`. This covers both traversals of `waiter_brain/safety.py:6`: allergens of an ingredient, and an item's own (the sulphites a wine carries, seeded at `waiter_brain/restaurant.py:126`). |
| `path_misses_fact` | Veto if a path from it along `path` ends in a neuron **not** present in the subject's summary relation `fact`. | Tutor prerequisites: `path: [requires]`, `fact: mastered`. |
| `reply_omits_fact` | Veto a reply that contains the value of property `prop` of a neuron the episode's current task points at; evaluated on `record(kind="said")` with `data.speaker` = `assistant`. | Tutor: the answer of the exercise being graded. |

Each rule also declares the record kinds it reads, which is how `record` knows when to re-check commitments, and the
moments it runs at: suggesting, acting, something changed, replying. The waiter's allergen guard becomes one
`path_hits_record` constraint seeded by the waiter; its six guarantees and the tests that pin them are listed in
`docs/BRAIN_INDEPENDENCE.md` and must pass unchanged.

### HTTP mapping

Every route lives under `/v1/brains/{brain}`. The brain name is the directory the server was started with; a server
may host several (the one-process-one-brain limit of `waiter_brain/server.py:152` becomes one lock per brain).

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
 "records": 7}
```

**Authentication.** Every route, the health route included, requires `Authorization: Bearer <brain token>`. The token
is per brain, given to the server at start (`--brain-token` or `WAITER_BRAIN_TOKEN`-style environment variable) and
never stored in the repository or the brain directory; it is checked in constant time as the admin and staff tokens
are today (`waiter_brain/admin.py:87`). The waiter's admin token does not open the episode API and the brain token
does not open the admin API: a use case can run episodes but cannot edit facts. Without a configured token the
episode API answers `403` on every route, as the admin API does (`waiter_brain/admin.py:84`). The standard-library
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
| `404` | Unknown brain, episode, task, suggestion, record kind or neuron |
| `409` | Episode already closed; `advance` to a task not reachable by `next`; `commit` vetoed by a constraint; `close` with a different outcome than before; `settle` of a suggestion already settled |
| `413` | Body over 64 KB, or more than 200 candidates |
| `422` | Candidates or `mentions` naming neurons that do not exist, or a `prior` that is not a number |

**Idempotency.** `record`, `commit`, `settle` and `close` accept an `Idempotency-Key` header (any string up to 128 characters,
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
