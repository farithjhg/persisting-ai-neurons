# @neurons/client

A TypeScript client for the neurons HTTP episode and admin APIs (`python -m neurons.server`, see
[neurons/README.md](../../neurons/README.md#http-server)). It has no runtime dependencies and runs on Node.js 18.15 or
later.

- One method per route, the admin routes included: with an `adminToken` the client declares facts, synapses,
  constraints and signals, and reads facts, so a backend seeds a brain and builds its candidates and priors from it
  without any Python. Every response type is open (`[key: string]: unknown`), so fields the server adds later reach
  you untouched.
- A server error answer throws a `BrainError` with the server's `status` and `code`, and for a veto its `item` and
  `reason`. No answer at all throws a `BrainError` with status 0 and code `timeout` or `unreachable`.
- Each attempt has a timeout (10 s by default).
- Retries use exponential backoff with full jitter (3 by default). They happen only where a retry can't do anything
  twice:
  - on 503, honouring `Retry-After` up to a cap, for every call;
  - on a timeout, a connection error or a 408, for reads, `suggest` and `withdraw`;
  - the same for `record`, `commit`, `settle` and `closeEpisode`, which always send an `Idempotency-Key`. The client
    generates one per call when you give none, and sends the same key on every retry of that call.
- `openEpisode` is retried on 503 only. The server writes nothing before a 503, but a lost answer may hide an episode
  that was opened.
- Every admin call is safe to repeat (reads, declarations that replace what was there, deletes that answer `existed`),
  so each is retried like a read and none sends an `Idempotency-Key`.

## Install

The package isn't published to a registry yet. Build a tarball from this directory and install that:

```sh
cd clients/typescript && npm ci && npm pack        # writes neurons-client-0.3.0.tgz
cd /path/to/your/app && npm install /path/to/neurons-client-0.3.0.tgz
```

It is an ES module. From CommonJS, use `await import("@neurons/client")`, or `require` on Node.js 20.19 or 22.12 and
later. The type declarations use the platform's `fetch` types (`Response`, `RequestInit`), so a TypeScript project
needs `@types/node` 18 or later, or the `DOM` lib.

## Use

```ts
import { BrainClient, BrainError } from "@neurons/client";

const brain = new BrainClient({
  baseUrl: "http://127.0.0.1:8000",
  brain: "cafe",
  token: process.env.NEURONS_BRAIN_TOKEN!,
});

const visit = await brain.openEpisode("visit", { context: { table: "4" } });
await brain.record(visit.id, "declares_allergy", { data: { text: "no dairy" }, mentions: ["allergen:dairy"] });

const s = await brain.suggest(visit.id, "drink", [
  { item: "drink:flat_white", prior: 1.0 },
  { item: "drink:espresso", prior: 0.7 },
], { for: "cake:carrot" });
console.log(s.winner?.item, s.vetoed);          // drink:espresso [{ item: "drink:flat_white", reason: "..." }]

try {
  await brain.commit(visit.id, "drink:flat_white");
} catch (err) {
  if (err instanceof BrainError && err.code === "vetoed") console.log("refused:", err.item, err.reason);
  else throw err;
}

// A key you choose lets you retry after a crash of your own process, too.
await brain.commit(visit.id, "drink:espresso", { idempotencyKey: `order-${visit.id}-espresso` });
const { learned } = await brain.closeEpisode(visit.id, "paid");
```

| Method | Route |
|---|---|
| `health()` | `GET /v1/health` |
| `brainInfo()` | `GET /v1/brains/{brain}` |
| `openEpisode(kind, { context?, subject? })` | `POST .../episodes` |
| `episode(id)` | `GET .../episodes/{id}` |
| `episodes({ status?, kind?, props? })` | `GET .../episodes?...` (returns the array) |
| `record(id, kind, { data?, mentions?, idempotencyKey? })` | `POST .../record` |
| `suggest(id, need, candidates, { for? })` | `POST .../suggest` |
| `commit(id, item, { qty?, idempotencyKey? })` | `POST .../commit` |
| `withdraw(id, commitmentId)` | `POST .../commitments/{cid}/withdraw` |
| `settle(id, suggestionId, outcome, { idempotencyKey? })` | `POST .../suggestions/{sid}` |
| `closeEpisode(id, outcome, { idempotencyKey? })` | `POST .../close` |

## Knowledge Reuse

These methods are for trusted product backends. Authenticate the user before supplying `subject`; never derive it from user text or give brain/admin tokens to browsers. One brain is one tenant. See the [knowledge contract](../../docs/KNOWLEDGE_REUSE.md) for authority, expiry and dependency rules.

| Method | Route |
|---|---|
| `observeKnowledge(event, { subject })` | `POST .../knowledge/observe` |
| `resolveKnowledge(request, { subject })` | `POST .../knowledge/resolve` |
| `knowledgeFeedback(eventId, id, outcome, { subject })` | `POST .../knowledge/feedback` |
| `publishKnowledge(id, { validUntil, scope?, supersedes? })` | `POST .../admin/knowledge/publish` |
| `revokeKnowledge(id)` | `POST .../admin/knowledge/revoke` |

Observation creates a private candidate, not an answerable fact. Publication and revocation require `adminToken`; publication is a separate trusted approval, never automatic validation of a model assertion. Times are UTC Unix seconds, not JavaScript milliseconds. Feedback cannot publish or extend validity.

`KnowledgeResolution` is a discriminated union: `answer` carries structured values and evidence; `refresh` carries a symbolic connector plan; `clarify` carries missing fields; `reason` abstains. Core `usage.llm_calls: 0` excludes all caller extraction, retrieval and responder work. The SDK executes no connector or refund.

```ts
const result = await brain.resolveKnowledge(
  { key: "returns.policy", context: { country: "ES", category: "standard" } },
  { subject: authenticatedCustomerId },
);
if (result.decision === "answer") {
  console.log(result.answer, result.evidence);
} else if (result.decision === "clarify") {
  console.log(result.missing);
}
```

All five methods retry lost replies, timeouts, 408 and 503 using stable bodies, without an `Idempotency-Key` header. Observation/feedback identity and frozen publication/revocation semantics make these retries safe. Conflicting payloads return `BrainError` code `conflict` and are not retried. Mutable input objects are snapshotted for a call; keep the original event IDs and timestamps when retrying after your own process restarts. Follow-up context is explicit: record `knowledge_context` with `data.fields`, then resolve with that episode's ID and the same authenticated subject.

## Trust

The automatic trust core (`neurons.TrustBrain`, policy `trust/1`) over HTTP. A claim earns trust only from evidence
independent of the model that proposed it, and no path needs a human. Like the knowledge methods, these are for
trusted product backends: `subject` is a pseudonymous id from your authentication, never user text.

| Method | Route |
|---|---|
| `captureTrust(key, { conditions, answer, origin, subject, eventId, weight? })` | `POST .../trust/capture` |
| `trustEvidence(id, evidence, { eventId, subject })` | `POST .../trust/evidence` (E0 and E4; a weight above 0.25 needs `reportKey`) |
| `answerTrust({ subject, question? \| key?, context?, episode? })` | `POST .../trust/answer` |
| `trustClaim(id, { subject })` | `POST .../trust/claim` |
| `trustStats()` | `GET .../trust/stats` |
| `declareTrustKey(key, { fields, risk, grants?, connector?, scope?, patterns?, template?, ttlDays?, constraints?, item? })` | `POST .../admin/trust/keys` |
| `groundTrustDocument(id, { revision, text, sourceOfRecord? })` | `POST .../admin/trust/documents` |
| `adminTrustEvidence(id, evidence, { eventId, subject })` | `POST .../admin/trust/evidence` (the only way to send E5) |
| `connectorEvidence(id, { kind: "E2", ... }, { eventId, subject })` | `POST .../trust/connector/evidence` (needs `connectorToken`) |
| `verifierEvidence(id, { kind: "E1" \| "E3", ... }, { eventId, subject })` | `POST .../trust/verifier/evidence` (needs `verifierToken`) |

Call `answerTrust` before your model. `trusted` carries the rendered `text`. `provisional` means you must run your
own verify step (E0) before serving `claim.answer`. On `miss`, call the model and `captureTrust` its answer. `clarify`
lists missing fields, and `unknown` means no single key matched. `TrustEvidence` is a union by `kind`. The HTTP server
configures no verifier pair and has no option for one, so E3 never counts as independent evidence over HTTP.

The brain token submits only E0 and E4 through `trustEvidence`, with a weight of at most 0.25. Grounding and
verification go through `verifierEvidence` and source reads through `connectorEvidence`, each with its own token. With
the `reportKey` option (the server's `NEURONS_REPORT_KEY`, at least 32 bytes, kept on your backend) `captureTrust` and
`trustEvidence` are signed reports and may carry a verified customer's weight up to 1.0; every attempt is signed with
a fresh request id, so a retried report is accepted and replays the same event. The client signs the path it sends,
base URL prefix included, so a proxy that strips a path prefix before the server makes every signature fail.
`answerTrust` takes an `episode`, and returns `refused` with `violations` when a constraint the key declares
(`constraints` and `item` in `declareTrustKey`) forbids the answer.

Every write carries your `eventId`, so a retry with the same body is replayed, never applied twice. All methods retry
like reads and send no `Idempotency-Key`. Personal data in an answer, quote or source value is refused with status 422
and code `personal_data`. In subjects, event ids and condition values only email addresses are refused.

## Admin Operations

The admin routes take the server's admin token (`NEURONS_ADMIN_TOKEN`), never the brain token, and a client without
`adminToken` rejects every admin call with a `TypeError` before sending anything. Declaring is `PUT` by id and replaces
what was there; deleting is idempotent and answers `{ deleted, existed }`. With them a backend seeds a brain once and
reads its facts to build the candidates and priors for `suggest`:

```ts
const brain = new BrainClient({
  baseUrl: "http://127.0.0.1:8000",
  brain: "cafe",
  token: process.env.NEURONS_BRAIN_TOKEN!,
  adminToken: process.env.NEURONS_ADMIN_TOKEN!,
});

await brain.declareFact("cake:carrot", { type: "cake" });
await brain.declareFact("drink:espresso", { type: "drink", props: { price: 2 } });
await brain.declareSynapse("cake:carrot", "pairs_with", "drink:espresso", { weight: 0.7 });   // a sommelier prior
await brain.declareConstraint("constraint:allergens", {
  shape: "path", expect: "absent", paths: [["contains", "has_allergen"]], record: "declares_allergy",
  engine: "constraint/v1", owner: "usecase:cafe",
  on_fail: { suggest: "drop", act: "refuse_with_alternative", recheck: "cancel" },
});
await brain.declareSignal("signal:pairs", { on: "accepted", relation: "pairs_with", delta: 0.5 });

// Candidates and priors from the brain, not from a copy of the menu in the backend:
const carrot = await brain.fact("cake:carrot");
const drinks = carrot.out.filter((s) => s.rel === "pairs_with").map((s) => ({ item: s.dst, prior: s.weight }));
const s = await brain.suggest(visit.id, "drink", drinks, { for: "cake:carrot" });
```

| Method | Route |
|---|---|
| `facts({ type?, limit? })` | `GET .../admin/facts?type=&limit=` (returns `{ facts, total }`) |
| `fact(id)` | `GET .../admin/facts/{id}` (the fact with its FACT synapses, `out` and `in`) |
| `declareFact(id, { type, props? })` | `PUT .../admin/facts/{id}` |
| `deleteFact(id, { cascade? })` | `DELETE .../admin/facts/{id}?cascade=true` |
| `declareSynapse(src, rel, dst, { weight?, props? })` | `PUT .../admin/facts/{src}/synapses/{rel}/{dst}` |
| `deleteSynapse(src, rel, dst)` | `DELETE .../admin/facts/{src}/synapses/{rel}/{dst}` |
| `constraints()` | `GET .../admin/constraints` (returns the array) |
| `constraint(id)` | `GET .../admin/constraints/{id}` |
| `declareConstraint(id, rule)` | `PUT .../admin/constraints/{id}` |
| `deleteConstraint(id, { owner })` | `DELETE .../admin/constraints/{id}?owner=` |
| `signals()` | `GET .../admin/signals` (returns the array) |
| `declareSignal(id, { on, relation, delta, src? })` | `PUT .../admin/signals/{id}` |
| `deleteSignal(id)` | `DELETE .../admin/signals/{id}` |

A constraint is declared in the `constraint/v1` form (`shape`, `owner`, `engine?`, `on_fail?` and the shape's own
fields) and comes back with `enforced`: whether this brain's engine evaluates it. Today that is `path_hits_record`
and `path` with `expect: "absent"`; every other kind is stored and listed but takes part in no veto, so check
`enforced` before relying on a rule. `owner` is `usecase:<name>` or `tenant:<id>`, and a tenant can't change or delete
a use case's constraint (`BrainError` 403 `not_owner`). The error codes are the server's (`neurons/README.md`):
`conflict`, `referenced`, `protected`, `not_owner`, `unknown_neuron` among them.

## Options

| Option | Default | |
|---|---|---|
| `baseUrl`, `brain`, `token` | required | `baseUrl` is an absolute `http(s)` URL without a query or fragment. The token is kept private: it is not in `client.options` and never printed. |
| `adminToken` | none | The admin token, for the admin methods. Kept private like `token`. |
| `timeoutMs` | `10000` | Per attempt, connection and answer together. |
| `retries` | `3` | After the first attempt. |
| `backoffMs`, `maxBackoffMs` | `100`, `2000` | The first backoff ceiling, which doubles per retry, and its cap. The wait is random below the ceiling. |
| `maxRetryAfterMs` | `5000` | The longest wait a server's `Retry-After` can ask for. |
| `fetch`, `sleep`, `random` | the platform's | For tests. |

## Develop

```sh
npm ci
npm test        # builds, then the unit tests, the type fixtures and an end-to-end test against a real server
```

The end-to-end test runs `python3` (or `$PYTHON`) from the repository: it starts `python -m neurons.server` on an
empty brain directory, declares a café through the admin methods, builds the drinks' priors from the brain's own
synapses, and drives a visit through the client.
