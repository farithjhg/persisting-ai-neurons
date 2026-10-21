# Brain Console

A local, single-user test console for the generic Brain Server. All **24 native API operations** are available through forms or JSON with complete request/response inspection. Import structured knowledge, manage resources and episodes, test learning and constraints, or use the additional profile-based chat. The client-facing **DEMO** opens a live, isolated chatbot with the architecture and actual request trace beside the conversation. The existing [TypeScript client](../../clients/typescript/README.md) serves the profile-based chat and seed workflows; the allowlisted API executor uses direct HTTP to preserve native statuses, error bodies, and explicitly supplied idempotency keys. Neither path imports the Python graph or changes the Brain HTTP API.

The standard **Chat** view remains deterministic: matching uses a selected interaction profile and returns stored text. Anthropic is used only by the opt-in interactive DEMO; the Brain Server itself has no LLM dependency. There is no external knowledge, document ingestion, cloud provisioning, or automatic learning from chat text.

## Run

Requirements: Node.js 22+, npm, Python with this repository's `neurons` package, and a running configured `neurons.server` with distinct Brain and admin tokens. Set `ANTHROPIC_API_KEY` in the repository `.env` or process environment to enable live questions in the interactive demo. The model call is optional for the rest of the console. The app and its test dependencies are isolated here; the Python package gains no dependencies.

From the repository root:

```powershell
npm --prefix apps/console install
npm --prefix apps/console start
```

The console binds to `127.0.0.1:5173`, choosing the next free port if occupied, and prints its URL. `CONSOLE_PORT` changes the initial port. Tokens are read from the repository `.env` or the process environment; existing environment values win. The console starts a separate empty loopback Brain for the interactive demo; Support Lab is never used by that demo.

The default connection is `demo-support` at `http://127.0.0.1:8001`, using `NEURONS_BRAIN_TOKEN` and `NEURONS_ADMIN_TOKEN`. `CONSOLE_BRAIN_NAME` and `CONSOLE_BRAIN_URL` override its name and origin. To start that server separately:

```powershell
./run-brain.ps1 -BrainName demo-support -Port 8001
```

Do not run a second process against the same Brain directory if the server is already running. The console can read your populated demo Brain; importing its example may replace existing declarations and requires explicit confirmation.

For multiple servers, configure `apps/console/connections.local.json` following [connections.example.json](connections.example.json), retaining only entries whose credentials are available. Alternatively set `CONSOLE_CONNECTIONS` to a configuration file path. Each entry contains an ID, display label, Brain name, URL origin, and **environment variable names**, not token values. The local configuration file is ignored by Git. Every server needs its own persistent directory and listening port. Non-loopback connections require HTTPS.

Brain credentials never enter browser storage, seed documents, profiles, or request traces. This is a local administrative tool, not a multi-user authentication boundary: do not expose its port publicly or reverse-proxy it to other users. Only trusted local users should run it. The backend permits configured origins only, rejects redirects, checks local Host/same Origin, and requires a local session header for API access other than bootstrap.

## Use

The initial view is **API Explorer**. Its catalog comes from the published Brain OpenAPI contract, not from a domain-specific chat profile.

| View | Native operations available |
|---|---|
| Connections | Health and Brain status (2) |
| Knowledge / Facts | List with type/limit filters; inspect; PUT; DELETE with optional cascade (4) |
| Knowledge / Relationships | PUT and DELETE FACT synapses (2); fact inspection shows incoming/outgoing links and weights |
| Rules | List/read/PUT/DELETE constraints and list/PUT/DELETE learning signals (7) |
| Episodes | List with status/kind/context filters; open; read; record; suggest; commit; withdraw; settle; close (9) |
| API Explorer | All 24 operations, including optional negative authentication and malformed-JSON tests |
| Activity | Stored episode history from the Brain Server |
| Chat | Additional deterministic profile-based client, not the complete API |
| Contracts | Downloadable OpenAPI, JSON Schemas, and examples |

### Client Demonstration

The **DEMO** button opens a live chatbot beside its architecture and observability panel. It starts with an empty Brain on a private loopback port and a temporary data directory. The user explicitly loads the sample support knowledge, types questions and follow-ups, and gives feedback before continuing. **New conversation** clears the transcript while retaining Brain knowledge and learned weights. **Restart isolated Brain** requires confirmation and creates a new empty Brain; it never resets or seeds Support Lab.

Anthropic interprets the question against the demo Brain's facts and relationships, returning only IDs from that Brain. The application records the interaction as a Brain episode and asks the Brain to rank its linked solutions and enforce its declared constraints. Anthropic then phrases an answer from the selected Brain evidence and ranking. The right rail shows actual Neurons, links, constraints, signals, request status/duration, candidate scores, vetoes, and feedback updates. These are recorded operations, not playback or simulated telemetry. Each interaction waits for the user's next action.

The Brain view uses a lateral brain-outline backdrop with the actual FACT Neurons and synapses overlaid. Selecting a Neuron shows its ID, current active state, roles, and distinct interactions in the current console process. A Neuron counts once per interaction even if multiple API calls read it. Starting a new conversation clears the active glow and transcript but retains use counts and history; restarting the demo clears them. These are adapter-derived observability values, not native Brain activation counters. The interaction-flow strip replays the actual ordered HTTP and Anthropic trace for setup, question, or feedback. Selecting a step highlights the component and related Neurons; status and measured request duration stay visible. Replay timing is illustrative, while the operations, order, statuses, and durations come from the completed requests.

The brain-outline background is [Brain-outline-lateral.svg](public/brain-outline-lateral.svg), CC0 1.0 from [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Brain-outline-lateral.svg).

The sample dataset covers slow application synchronization, restart/cache-rebuild options, offline context, a supported constraint, and accepted/rejected learning signals. A representative sequence is: ask while offline, see the Brain veto cache rebuilding, accept the restart suggestion, then start a fresh conversation and see the retained +0.20 learned weight. Candidate scores are not probabilities. Acceptance/rejection is user feedback, not verified real-world success; a declined rating closes the episode without applying a declared signal. Learning changes graph weights, not model parameters.

**Data sent to Anthropic:** the typed question, recent conversation turns (up to eight), and the demo Brain's sample facts/relationships for interpretation; the selected topic, solution, ranking, vetoes, context, and recent conversation for answer phrasing. No Support Lab facts or Brain credentials are sent. Calls use the configured Anthropic model (`CONSOLE_ANTHROPIC_MODEL`, default `claude-opus-5-5`), can incur API charges, and are subject to Anthropic's API data-handling terms. The API key remains server-side. Set `ANTHROPIC_WORKSPACE_ID` when required by the key, or put the selected `workspace_id` in the ignored `apps/console/anthropic.local.json`; the environment variable takes precedence. Without a key, the isolated Brain can still be inspected and set up, but chat is disabled.

The demo Brain process and its random credentials are owned by the console. Its temporary data directory is deleted on confirmed reset or normal console shutdown. If the console is forcibly terminated, an orphan process or temporary directory may require manual cleanup. The existing architecture-led **Guided walkthrough** remains available inside the live demo; its 24-scene, six-chapter recording makes no Brain requests and is documented in [demo.recording.json](public/examples/demo.recording.json). It is supplementary, not the chatbot experience.

### Execute Native Operations

1. Select a configured Brain and an operation. Enter path/query parameters and a payload using **Form** or **JSON**. Forms cover published fields; JSON permits additional shape fields and deliberately invalid test bodies. Nothing executes when an operation is selected.
2. For PUT by ID, **Load existing declaration** retrieves the stored properties before editing. PUT replaces properties rather than merging. Relationship declarations can be inspected through the source fact's incoming/outgoing links.
3. Execute the request. Every non-GET operation opens a confirmation dialog with the connection and payload; PUT additionally acknowledges replacement and DELETE acknowledges deletion. Canceling sends no mutation.
4. Inspect **Response**, **Request**, and **History**. The native HTTP status, body, selected response headers, duration, and operation effect are shown even for errors. Ranking, vetoes, conflicts, learned deltas, replay flags, and constraint enforcement have structured views as well as complete JSON.
5. Returned episode/suggestion/commitment IDs are captured as suggestions for subsequent parameters. Existing draft parameters are not silently overwritten; use the ID suggestions or edit them explicitly for another episode.
6. **Prepare same request** fills the editor without executing. Reuse its `Idempotency-Key` to test replay, or generate a new key for a distinct supported operation. A new confirmation is still required for every mutation.
7. Export a request example or an execution result to reproduce or document the test. Exports never include the server's authorization tokens. Handle the exported knowledge and episode bodies as private data.

`Authentication: auto` selects the route's correct token. `brain`, `admin`, and `none` let you deliberately test authentication failures while credentials remain server-side. Admin routes and unsupported episode operations reject an `Idempotency-Key`; the explorer allows sending it to verify that behavior. The executor never automatically retries.

The 24-operation counter records successful 2xx operations in the current browser page, independently per selected connection. **It is not a certification of every possible input or failure condition.** History retains the most recent 50 executions per connection in browser memory; it and the explorer drafts clear on reload. The current view is restored from tab session storage. Other clients' requests and server logs are not captured by this history.

Only catalog operations on configured connections are accepted: there is no arbitrary URL/header proxy. Path parameters cannot override the connection's Brain. Execution bodies are bounded to 200 KB so the Brain's own 64 KB request limit can be tested. Transport failures or 5xx mutation responses show `effect: "unknown"`; inspect persisted state before retrying. Confirmation does not isolate the Brain from external writers or make a PUT transactional.

### Import And Chat

1. Choose a Brain in the sidebar. Connection status reflects a live status request.
2. In **Knowledge / Import**, upload or paste a seed document, then preview. Expand each operation to inspect existing and proposed properties. Approve replacements only after reviewing them, then import.
3. In **Chat**, select an available topic or enter a matching question. Adjust the interaction profile with the sliders button to use another domain.
4. Select explicit context facts under **Context** where relevant. For the support example, selecting the offline fact records an `environment` event and vetoes cache rebuilding. The adapter does not infer context, negation, or intent from free text.
5. Accept, reject, or skip an answer before sending the next message. These actions settle its suggestion and close its episode. Only declared signals can change learned weights; facts and initial weights do not change.
6. Inspect the ranking, vetoes, retrieved facts, request durations, and learning deltas beside the conversation. **Activity** reads stored episodes directly from the selected Brain.

Each answered turn opens its own episode; multiple turns share a UI conversation but **do not automatically share episode records or commitments**. Context selections are sent explicitly on each turn. No real-world action or commitment is automatically performed. An accepted answer means user feedback, not verified real-world success.

Conversation metadata, evidence snapshots, and chat request traces live in backend memory. The browser stores the current view and selected connection/conversation IDs in tab session storage and restores them on refresh while the backend is running. Changing Brains restores that Brain's own conversation. Restarting the backend loses these in-memory views; Brain facts, episodes, and learned weights remain on the Brain Server. Unfinished episodes remain inspectable through Activity and the Brain API; startup does not silently close or train them. Prefer dedicated test episodes in the explorer: changing an episode belonging to a pending chat turn can invalidate that chat's next action.

The API explorer is domain-neutral: facts of type `brand`, `branch`, `product`, or any other type can be inspected without the chat's `source_type` filter. This does not add a natural-language query engine to the server. A question such as "How many branches does this brand have?" still requires application-side interpretation and an appropriate graph query; it is not equivalent to a native `suggest` call. The chat now distinguishes a profile mismatch from an assertion that the Brain contains no knowledge.

## Integration Contracts

Download these from the Contracts view or consume the files directly:

| Artifact | Contract |
|---|---|
| [brain.openapi.json](public/contracts/brain.openapi.json) | Existing Brain Server 0.3.0 HTTP API: all 24 operations, separate Brain/admin bearer schemes, inputs, outputs, and errors |
| [adapter.openapi.json](public/contracts/adapter.openapi.json) | Local adapter API: native operation catalog/execution, connections, preview/import, conversation, messages, feedback, knowledge and history |
| [seed.schema.json](public/contracts/seed.schema.json) | Seed document v1.0, JSON Schema draft-07 |
| [profile.schema.json](public/contracts/profile.schema.json) | Interaction profile v1.0, JSON Schema draft-07 |
| [interaction.schema.json](public/contracts/interaction.schema.json) | Named request/response definitions; validate against a specific `#/definitions/...`, not the definitions-only root |
| [support.seed.json](public/examples/support.seed.json) | Complete support knowledge example, including constraint and learning signals |
| [support.profile.json](public/examples/support.profile.json) | Matching profile for that example and the existing HTTP demo |

The direct Brain API and the adapter API are separate contracts. There is still no `/seed` or `/chat` route on `neurons.server`. A custom application can skip this adapter and use the Brain API or client directly.

### Native Executor Contract

`GET /api/operations` returns the allowlisted catalog. `POST /api/brains/{connection_id}/execute` accepts an `ExecuteInput` and returns an `Execution` (both published in the interaction schema). For example, after obtaining the local `X-Console-Session` header from bootstrap:

```json
{
  "operation_id": "get__v1_brains_brain_admin_facts_id_",
  "path": { "id": "brand:brunchit" },
  "auth": "auto"
}
```

Obtain operation IDs from the catalog rather than constructing them. Query values go in `query`. Send either parsed `body` or string `raw_body`, not both. No arbitrary authorization headers are accepted. Mutations require `confirm_write: true`; PUT additionally requires `confirm_replace: true`, and DELETE requires `confirm_delete: true`. These are confirmations of the client's deliberate action, not a replacement for authentication.

HTTP 200 from the adapter means an execution envelope was returned. **The Brain's actual status is `response.status`**, including 400, 401, 404, 409 and other native errors. Status 0 means no complete upstream response. Inspect `effect`, `response.body`, `response.raw_body`, `request`, and `ms`. No complete upstream response must not be interpreted as proof that nothing was written.

The seed/profile JSON Schemas are authored files. [contracts.mjs](contracts.mjs) is the source for the generated OpenAPI and interaction-schema documents. After contract changes run:

```powershell
npm --prefix apps/console run contracts
```

The seed importer deliberately applies some stricter constraints than the underlying API (bounded resource counts, finite/safe numeric values, reserved property names, and explicit required arrays). JSON Schema checks structure; application validation checks normalized ID collisions, references, individual 64 KB Brain request limits, and nesting depth. Validate both before writing.

### Minimal Adapter Client

Node.js 22+ example, with the console already running:

```javascript
const base = 'http://127.0.0.1:5173';
const bootstrap = await (await fetch(`${base}/api/bootstrap`)).json();
async function post(path, body) {
  const response = await fetch(`${base}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Console-Session': bootstrap.session
    },
    body: JSON.stringify(body)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}
const conversation = await post('/api/conversations', {
  brain_id: bootstrap.brains[0].id,
  profile: bootstrap.profile
});
const turn = await post(`/api/conversations/${conversation.id}/messages`, {
  message: 'sync is slow',
  records: []
});
console.log(turn.answer, turn.evidence, turn.suggestion);
```

For feedback, POST `{"outcome":"accepted"}`, `rejected`, or `lapsed` to `/api/conversations/{conversation}/turns/{turn}/feedback`. Only send a real explicit outcome. Repeating the same outcome is safe; a different outcome is refused. Read requests also require `X-Console-Session`, except bootstrap. The console session header is not a Brain credential.

For seeding, POST `{"seed": <document>}` to `/api/brains/{connection_id}/seed/preview`. Inspect the returned operations and warnings, then POST `{"preview_id":"...","allow_replace":false}` to the corresponding `/seed/import`. Set `allow_replace:true` only with explicit replacement approval. The connection ID is the configured alias, not the Brain's server name.

### Import Semantics

- The document requires `schema_version`, `facts`, `synapses`, `constraints`, and `signals`. Arrays can be empty. IDs appear in the document but are moved into URL paths when the importer calls the Brain API.
- Imports execute facts first, then synapses, constraints, and signals. Synapse references must point to ordinary facts already present or declared in the document. Learning signal sources must resolve before writes.
- PUT **replaces** properties, not merges them. Removing a resource from the JSON does not delete it from the Brain. There is no automatic reset or delete action.
- Preview is read-only, bound to one connection, expires after ten minutes, and is consumed before writing. Relevant resource state is re-read before import; changes invalidate the preview. This does not provide isolation from external writers: use a dedicated Brain or exclude other writers during import.
- Imports are **not atomic**. A failure stops the sequence and returns `completed`, `failed`, and `unattempted`. A lost response or server failure has `effect: "unknown"`; inspect current state before retrying through a new preview. There is no automatic rollback or write retry.
- Only `path_hits_record` and `path` with `expect: "absent"` constraints are currently enforced. Other supported shapes are accepted with a visible NOT ENFORCED warning. The response's `enforced` field is authoritative. Never present stored-only rules as guarantees.

### Interaction Semantics

- `source_type` selects facts to search. `search_fields` names direct fact property keys; each value may be a string or an array of strings. IDs also match.
- Matching uses case-insensitive exact values or Unicode word overlap. Non-exact matches require at least two common words and the configured fraction of the stored phrase's words (`minimum_match`, at least 0.5). Equal best scores return `ambiguous`; no matches return `insufficient_knowledge`. This is not semantic understanding or a confidence probability.
- `relation` selects outgoing FACT edges from the resolved source; `need` filters destination fact types. Their weights become candidate priors passed to `suggest`. The Brain ranks and vetoes them.
- `answer_fields` is an ordered list of direct property keys. The first stored string found on the winning fact is rendered as plain text, never interpreted as HTML. No answer text is generated by a language model. Missing answer text yields insufficient knowledge.
- `record_kind` is the UI's context-event kind. Custom clients may submit explicit typed `records` with fact IDs in `mentions`. No context or constraints are inferred from chat text.
- Factual answers come from the selected Brain, but the adapter does not establish whether the seed itself is true. Evidence snapshots identify the source and winning fact, not an LLM rationale.
- The adapter refuses incomplete retrieval when more than 1000 facts exist because the current Brain API does not paginate facts. Candidate lists are limited to 200. Activity exposes the server's first 200 episodes, oldest first; it is not a complete archive browser.
- Backend memory is bounded to 100 conversations, 100 turns each, and 100 active previews. Opening conversations and posting messages are not idempotent and are not automatically retried. Inspect the conversation and episode after ambiguous failures.

## Verification

```powershell
npm --prefix apps/console test
```

Runs seed/profile/contract tests, executor safety tests, and isolated live Python Brain integration tests. The native executor test successfully exercises every catalog operation and tests replay, authentication failure, malformed JSON, missing resources, vetoes, mutation guards, CRUD and learning. It uses the repository virtual environment when available; `PYTHON` can select another interpreter.

For UI tests, from this directory:

```powershell
npx playwright install chromium
npm run test:browser
```

On a managed Windows machine with a certificate-chain error, Node 22.19+/24 supports `NODE_USE_SYSTEM_CA=1` to use trusted system certificates. Do not disable TLS verification.

The two browser suites check the original import/chat workflow and execute **all 24 native operations through the UI**, including forms and JSON, canceled/confirmed mutations, PUT replacement, authentication errors, malformed JSON, missing resources, commit vetoes, idempotent replay, learning, request history, exports, connection isolation and resource-specific views. They also check asset loading, nonblank relationship rendering, and 360/390/1440/1920px layouts. Screenshots go to ignored `test-results/`. All test seeding uses temporary Brain storage; tests never reseed the user's running Brain. These are functional checks, not load testing or production security certification.