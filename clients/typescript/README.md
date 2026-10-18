# @neurons/client

A TypeScript client for the neurons HTTP episode API (`python -m neurons.server`, see
[neurons/README.md](../../neurons/README.md#http-server)). It has no runtime dependencies and runs on Node.js 18.15 or
later.

- One method per route. Every response type is open (`[key: string]: unknown`), so fields the server adds later reach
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

## Install

The package isn't published to a registry yet. Build a tarball from this directory and install that:

```sh
cd clients/typescript && npm ci && npm pack        # writes neurons-client-0.2.0.tgz
cd /path/to/your/app && npm install /path/to/neurons-client-0.2.0.tgz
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

## Options

| Option | Default | |
|---|---|---|
| `baseUrl`, `brain`, `token` | required | `baseUrl` is an absolute `http(s)` URL without a query or fragment. The token is kept private: it is not in `client.options` and never printed. |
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

The end-to-end test runs `python3` (or `$PYTHON`) from the repository: it seeds a café brain with the library, starts
`python -m neurons.server` on it, and drives a visit through the client.
