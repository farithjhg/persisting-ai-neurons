# Brain Console

A local, single-user test console for the generic Brain Server. All **41 native API operations** are available through forms or JSON with complete request/response inspection, including knowledge observation, resolution, feedback, publication and revocation, graph queries, episode tasks and the trust layer (capture, evidence, answer, claims, statistics, catalogue keys, grounded documents, and connector/verifier evidence). The **DEMO** opens isolated E-commerce Returns and Virtual Waiter workflows with evidence, freshness, measured work and actual request traces. The existing [TypeScript client](../../clients/typescript/README.md) serves the chat, reuse and seed workflows; the allowlisted API executor uses direct HTTP to preserve native statuses, error bodies, and explicitly supplied idempotency keys. Neither path imports the Python graph.

The standard **Chat** view remains deterministic. The primary **DEMO** uses finite question matching, simulated sources and zero model calls. Only its separate **Open ranking demo** action uses Anthropic. The Brain Server itself has no LLM dependency. There is no real source-system integration, document ingestion, cloud provisioning, or automatic factual authority from chat text.

## Run

For a client demonstration without private configuration or paid services, run:

```powershell
npm --prefix apps/console run demo
```

This mode bypasses `.env`, connection files and Anthropic settings, even if model credentials exist in the environment. It exposes only two disposable demo Brains, binds to loopback and chooses the next free port. Open the printed URL: the **DEMO** opens automatically. Client-demo mode hides the legacy ranking demo, the profile-based **Chat** and the sample knowledge import; the remaining sidebar pages are developer tools. Press Enter or Ctrl+C in its terminal to stop and clean up the disposable data. It does not connect to Support Lab.

Requirements: Node.js 22+, npm, Python with this repository's `neurons` package, and a running configured `neurons.server` with distinct Brain and admin tokens for ordinary Explorer/Chat use. The reuse demo starts its own two disposable servers and needs no model key. Set `ANTHROPIC_API_KEY` only to enable questions in the optional legacy ranking demo. The app and its test dependencies are isolated here; the Python package gains no dependencies.

From the repository root:

```powershell
npm --prefix apps/console install
npm --prefix apps/console start
```

The console binds to `127.0.0.1:5173`, choosing the next free port if occupied, and prints its URL. `CONSOLE_PORT` changes the initial port. Tokens are read from the repository `.env` or the process environment; existing environment values win. The console starts separate empty loopback Brains for returns and waiter demos; Support Lab is never used by either demo.

The default connection is `demo-support` at `http://127.0.0.1:8001`, using `NEURONS_BRAIN_TOKEN` and `NEURONS_ADMIN_TOKEN`. `CONSOLE_BRAIN_NAME` and `CONSOLE_BRAIN_URL` override its name and origin. To start that server separately:

```powershell
./run-brain.ps1 -BrainName demo-support -Port 8001
```

Do not run a second process against the same Brain directory if the server is already running. The console can read your populated demo Brain; importing its example may replace existing declarations and requires explicit confirmation.

For multiple servers, configure `apps/console/connections.local.json` following [connections.example.json](connections.example.json), retaining only entries whose credentials are available. Alternatively set `CONSOLE_CONNECTIONS` to a configuration file path. Each entry contains an ID, display label, Brain name, URL origin, and **environment variable names**, not token values: `token_env` and `admin_token_env` (required), and optionally `connector_token_env` and `verifier_token_env` for the trust layer's connector (E2) and verifier (E1/E3) routes. Without them those routes answer 401/403; all configured tokens must differ. The default connection reads `NEURONS_CONNECTOR_TOKEN` and `NEURONS_VERIFIER_TOKEN` when they are set. The local configuration file is ignored by Git. Every server needs its own persistent directory and listening port. Non-loopback connections require HTTPS.

Brain credentials never enter browser storage, seed documents, profiles, or request traces. This is a local administrative tool, not a multi-user authentication boundary: do not expose its port publicly or reverse-proxy it to other users. Only trusted local users should run it. The backend permits configured origins only, rejects redirects, checks local Host/same Origin, and requires a local session header for API access other than bootstrap.

## Use

The initial view is **API Explorer** (in client-demo mode, DEMO opens on top of it). Its catalog comes from the published Brain OpenAPI contract, not from a domain-specific chat profile.

| View | Native operations available |
|---|---|
| Connections | Health and Brain status (2) |
| Knowledge / Facts | List with type/limit filters; inspect; PUT; DELETE with optional cascade (4) |
| Knowledge / Relationships | PUT and DELETE FACT synapses (2); fact inspection shows incoming/outgoing links and weights |
| Rules | List/read/PUT/DELETE constraints and list/PUT/DELETE learning signals (7) |
| Episodes | List with status/kind/context filters; open; read; record; suggest; commit; withdraw; settle; advance; close (10) |
| API Explorer | All 41 operations, including five reusable-knowledge operations, graph query, ten trust operations and optional negative authentication/malformed-JSON tests |
| Interactions | Live, read-only timeline of an agent's MCP calls on a local brain (see below); no Brain Server or token needed |
| Activity | Stored episode history from the Brain Server, newest first |
| Chat | Additional deterministic profile-based client, not the complete API |
| Contracts | Downloadable OpenAPI, JSON Schemas, and examples |

### Watching an agent's brain (Interactions)

**Interactions** shows what an agent (Claude Code over MCP) does on a brain, call by call, while it works. It reads two files in a local brain directory, without a token, without the brain's lock and without writing:

- `interactions.jsonl`, the MCP journal: one line per tool call, written by `python -m examples.repo_brain.mcp` (on by default) or `python -m neurons.mcp --journal <path>`. It includes what the brain itself never stores: a vetoed `brain_commit` with its constraint and reason, a suggestion's full ranking (prior, learned, score), and the weight changes a `brain_close_episode` learned. Trust and knowledge tools are journaled by name and outcome only.
- the current learned weights, read by the brain itself (by default the repository's shared brain, `<git common dir>/neurons/repo-brain`; `CONSOLE_INTERACTIONS_BRAIN` points elsewhere): the console runs `python3 -m neurons.maintain inspect --brain <dir>` (read-only, no lock) when the brain's files change, and shows each weight as the brain ranks with it now (decayed by age) next to its stored value. Above them, **Brain health** shows the hygiene report (`neurons/hygiene.py`): how many settled suggestions taught something, and any findings (starved learning, a ranking flipped on thin evidence, a contested lesson, a stale episode). **Lessons** lists the repo brain's knowledge under the subject `repo` (`examples/repo_brain/learn.py`): each lesson's key, text and check, the commit it was proven at, when it expires and its state, with the `stale_lesson` (proven at a commit other than the repository's `HEAD`, which the console passes as `--head`, or expiring within 7 days) and `unproven_candidate` findings; `python3 -m examples.repo_brain.learn recheck` proves stale ones again or revokes them. Each call carries a source badge: `agent` for the agent's own MCP call, or the program that made it on the agent's behalf (`hook`, `checks`, `learn`, `prime`). Knowledge calls (observe, publish, revoke) are journaled with the lesson's key, item id and resulting state, never its value, so a lesson's propose and publish (or refusal) shows in the timeline. `CONSOLE_PYTHON` picks the interpreter; if it can't run, the view says so and the journal still shows.

Calls are grouped by episode, newest first, each with its date, duration and who made the calls (the agent, or a program the journal names in `source`, such as the edit hook, shown as `by hook`); vetoes and errors are marked. Every suggestion shows its fate: settled (accepted or rejected), not settled yet, or *lapsed* when its episode closed before it was settled. A lapsed suggestion taught the brain nothing, so the view counts them on top ("5 of 6 suggestions lapsed") and says how to settle one; this is usually why learned weights stay empty. The grouping lives in `public/interactions-model.js`, tested without a browser. The view polls every two seconds and can be paused. The directory is the repository's shared brain (`<git common dir>/neurons/repo-brain`, shared by every worktree) unless `CONSOLE_INTERACTIONS_BRAIN` (or `NEURONS_REPO_BRAIN`) names another, relative to the repository root. Client-demo mode turns the view off.

The stdio MCP server holds the brain, so no `neurons.server` is needed: `npm --prefix apps/console start` with no Brain tokens configured starts the other views on the disposable demo Brains and keeps Interactions on the local brain. Calls made before the journal existed only appear in Activity (through a server) or the brain's `events.jsonl`. The journal is as private as the brain's data: it is created owner-only and ignored by Git with the rest of `.neurons/`. `CONSOLE_BRAIN_LABEL` renames the default connection.

### Client Demonstration

#### Five-Minute Run Sheet

The message is **less repeated model work with the same verified answer**, not a general-purpose chatbot or an unmeasured cost-saving claim. The step guide at the top of DEMO (Ask, Acquire, Approve, Ask again, Change a source) highlights the next action from the Brain's real state, and the suggested-question buttons send supported wordings.

1. Open **DEMO**, keep Returns / Alice / `ORDER-A`, and ask `Can I return my order?`. The Brain answers "Nothing approved yet": it refuses instead of guessing.
2. **Acquire evidence** and ask again: "acquired but is not approved". Then **Approve evidence** and ask again: "Derived from approved knowledge, then stored", with the supporting policy/order revisions and zero source reads.
3. Repeat `Can I return my order?`: "Answered from approved knowledge", same evidence, zero source reads and zero model calls. Cumulative totals still include acquisition and approval work.
4. Apply the three-day policy change and ask again. Alice's seven-day-old order becomes ineligible: the old answer is invalidated, not blindly cached.
5. Switch to Waiter, acquire/approve menu evidence and ask `What drink pairs with Ribeye Steak?`: it asks for the guest's allergies. Declare dairy (or send `I have a dairy allergy`), ask again, then follow with `Which drink should I have with the steak?` without restating the allergy. Show menu unavailability or incomplete allergen data to demonstrate safe invalidation/abstention.

Optional close: **Restart preserving data**, repeat a question, and inspect retained evidence. **New conversation** is different from restart; **Reset selected Brain** is destructive and confirmed. **Open guided walkthrough** is an illustrated 16-scene explanation of the same flow; it sends no requests and is not live telemetry.

The automated returns experiment separately checks 28 held-out cases and warm responder routing (8 baseline invocations versus 0 reuse). Its baseline is deterministic, not a paid model. This supports the architecture demonstration; actual token/dollar savings and production readiness remain unmeasured.

#### Workflow Details

The primary **DEMO** is a trusted-local test workspace, not a production customer portal. Alice/Bob are explicit fixture identities bound to backend conversations, not end-user authentication. Sources are visibly labeled **Simulated sources**. The HTTP knowledge operations, persisted episodes, publication authority, provenance and process lifecycle are real. No orders, refunds or restaurant actions are executed.

**Returns:** choose Alice (`ORDER-A`, delivered seven days ago) or Bob (`ORDER-B`, delivered 45 days ago), Spain, standard category and unused/used condition. **Acquire evidence** creates candidates for the fixture policy, authorized order and bounded refresh procedure. They cannot answer yet. **Approve evidence** explicitly authorizes publication and subsequent allowlisted source refreshes. Ask `Can I return my order?`, `Am I eligible for a refund?`, or `What is the return policy?`. The first eligibility answer materializes dependency-bound knowledge; repeating it reuses current evidence without a model or source read. Change the policy from 30 to three days to invalidate dependent answers and force fresh evidence.

**Waiter:** acquire and approve menu evidence, select Ribeye Steak, and explicitly declare dairy allergy or no known allergies. An undeclared restriction yields `clarify`; it is never assumed absent. Ask `What drink pairs with Ribeye Steak?`. `I have a dairy allergy` is also synchronously recorded, including as a standalone message; subsequent questions retain that restriction. A declaration cannot be cleared within that session. Unknown allergy language suspends positive reuse and requires a new reviewed conversation. Menu unavailability yields no available pairing; incomplete allergen information abstains. Fixture completeness is not real-world allergen-safety certification.

Question matching uses a finite full-question grammar with common variations (for example `Is my order returnable?` or `What wine goes with the steak?`), not a general language model; no paid fallback runs. Each answer is labeled in plain language from an additive `guidance` code: reused from approved knowledge, derived from approved knowledge, source re-checked under the approved procedure (only when facts were missing or withdrawn), missing information, source unable to verify, nothing approved yet, evidence awaiting approval, approved evidence needing review, unverifiable allergy needing staff review, question not recognised (with suggested questions), or context recorded. The underlying decisions (`answer`, `refresh`, `clarify`, `reason`) and complete envelopes remain inspectable. Evidence lists source revisions, item IDs and UTC validity bounds; the dependency diagram is adapter bookkeeping over observed knowledge, not native FACT-Neuron activation telemetry. Historical turn evidence is a snapshot, not a guarantee it is still valid now. Inspect or ask again after source changes.

**Measured work** separates the latest question from identity-scoped cumulative work. Totals include acquisition, approval, refresh, feedback, maintenance and failed/uncertain mutations. Resolution attempts, confirmed responses and unconfirmed outcomes are separate; a lost read-only resolve response is not an uncertain write. Read-only observer snapshots are excluded from agent work. Each question shows measured latency; model calls/tokens are zero because this path has no provider, not because usage is missing. There is no dollar-saving or latency-saving claim. Order/menu evidence expires after five minutes, policy after one hour and the bounded procedure after one day; a derived answer never outlives its dependencies or return deadline. Source changes explicitly revoke old dependent evidence. Feedback is optional, targets one selected evidence item and never publishes, extends expiry or grants authority.

The lifecycle controls are distinct:

- **New conversation** opens a fresh persisted episode and clears private context/transcript, retaining approved knowledge. Switching identity or use case also starts a fresh session.
- **Restart preserving data** confirms and stops the old Python process before reopening the same directory with the same credentials. Current session context and published knowledge survive without reacquisition.
- **Reset selected Brain** requires confirmation, deletes that disposable Brain's data and clears its adapter sessions. The other Brain and Support Lab are unaffected. Canceling does nothing. Cleanup failures remain visible rather than silently losing process ownership.

Only the Python Brain process restart is persistent in this demo. Console shutdown deletes its disposable data; source fixtures, session routing, counters and approval bookkeeping are memory-only. Browser reload starts a fresh demo conversation. These limits do not imply production retention or recovery guarantees. The separate [knowledge guide](../../docs/KNOWLEDGE_REUSE.md) describes core durability and remaining product gates.

Reuse traces retain native HTTP header `status` and a separate `complete` flag for SDK response-body consumption. Even HTTP 200 can have `complete: false`; such a write remains uncertain, while a read-only resolve is counted as an unconfirmed resolution. Durations include body consumption, not only time to headers.

Startup failures retain elapsed time, the unchanged 15-second deadline, process state, stdout/stderr byte counts and recognized Python error categories. Raw child output and credentials are not logged. Lifecycle failures log these diagnostics to the console terminal while browser errors remain sanitized. A past intermittent startup/reset failure has not been reproduced; these diagnostics do not establish that its unknown cause is fixed.

### Legacy Ranking Demonstration

**Open ranking demo** retains the previous support/waiter ranking workflow and its independent regression coverage. It is hidden in client-demo mode. Its slow-sync support example is not the returns workflow above. The descriptions in this subsection apply only to that optional legacy mode.

Legacy mode opens a chatbot beside its architecture and observability panel, sharing the selected disposable Brain with the primary workflow. The user explicitly loads sample ranking knowledge when empty, types questions and follow-ups, and gives feedback before continuing. **New conversation** clears its transcript while retaining Brain knowledge and learned weights. Its older **Restart isolated Brain** label means confirmed destructive reset, not the primary workflow's preserving restart; it never resets or seeds Support Lab.

Anthropic interprets the question against the demo Brain's facts and relationships, returning only IDs from that Brain. The application records the interaction as a Brain episode and asks the Brain to rank its linked solutions and enforce its declared constraints. Anthropic then phrases an answer from the selected Brain evidence and ranking. The right rail shows actual Neurons, links, constraints, signals, request status/duration, candidate scores, vetoes, and feedback updates. These are recorded operations, not playback or simulated telemetry. Each interaction waits for the user's next action.

The Brain view uses a lateral brain-outline backdrop with the actual FACT Neurons and synapses overlaid. Selecting a Neuron shows its ID, current active state, roles, and distinct interactions in the current console process. A Neuron counts once per interaction even if multiple API calls read it. Starting a new conversation clears the active glow and transcript but retains use counts and history; restarting the demo clears them. These are adapter-derived observability values, not native Brain activation counters. The interaction-flow strip replays the actual ordered HTTP and Anthropic trace for setup, question, or feedback. Selecting a step highlights the component and related Neurons; status and measured request duration stay visible. Replay timing is illustrative, while the operations, order, statuses, and durations come from the completed requests.

The brain-outline background is [Brain-outline-lateral.svg](public/brain-outline-lateral.svg), CC0 1.0 from [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Brain-outline-lateral.svg).

The sample dataset covers slow application synchronization, restart/cache-rebuild options, offline context, a supported constraint, and accepted/rejected learning signals. A representative sequence is: ask while offline, see the Brain veto cache rebuilding, accept the restart suggestion, then start a fresh conversation and see the retained +0.20 learned weight. Candidate scores are not probabilities. Acceptance/rejection is user feedback, not verified real-world success; a declined rating closes the episode without applying a declared signal. Learning changes graph weights, not model parameters.

**Data sent to Anthropic:** the typed question, recent conversation turns (up to eight), and the demo Brain's sample facts/relationships for interpretation; the selected topic, solution, ranking, vetoes, context, and recent conversation for answer phrasing. No Support Lab facts or Brain credentials are sent. Calls use the configured Anthropic model (`CONSOLE_ANTHROPIC_MODEL`, default `claude-opus-5-5`), can incur API charges, and are subject to Anthropic's API data-handling terms. The API key remains server-side. Set `ANTHROPIC_WORKSPACE_ID` when required by the key, or put the selected `workspace_id` in the ignored `apps/console/anthropic.local.json`; the environment variable takes precedence. Without a key, the isolated Brain can still be inspected and set up, but chat is disabled.

The demo Brain process and its random credentials are owned by the console. Its temporary data directory is deleted on confirmed reset or normal console shutdown. If the console is forcibly terminated, an orphan process or temporary directory may require manual cleanup.

### Execute Native Operations

1. Select a configured Brain and an operation. Enter path/query parameters and a payload using **Form** or **JSON**. Forms cover published fields; JSON permits additional shape fields and deliberately invalid test bodies. Nothing executes when an operation is selected.
2. For PUT by ID, **Load existing declaration** retrieves the stored properties before editing. PUT replaces properties rather than merging. Relationship declarations can be inspected through the source fact's incoming/outgoing links.
3. Execute the request. Every non-GET operation opens a confirmation dialog with the connection and payload; PUT additionally acknowledges replacement and DELETE acknowledges deletion. Canceling sends no mutation.
4. Inspect **Response**, **Request**, and **History**. The native HTTP status, body, selected response headers, duration, and operation effect are shown even for errors. Ranking, vetoes, conflicts, learned deltas, replay flags, and constraint enforcement have structured views as well as complete JSON.
5. Returned episode/suggestion/commitment IDs are captured as suggestions for subsequent parameters. Existing draft parameters are not silently overwritten; use the ID suggestions or edit them explicitly for another episode.
6. **Prepare same request** fills the editor without executing. Reuse its `Idempotency-Key` to test replay, or generate a new key for a distinct supported operation. A new confirmation is still required for every mutation.
7. Export a request example or an execution result to reproduce or document the test. Exports never include the server's authorization tokens. Handle the exported knowledge and episode bodies as private data.

`Authentication: auto` selects the route's correct token. `brain`, `admin`, and `none` let you deliberately test authentication failures while credentials remain server-side. Admin routes and unsupported episode operations reject an `Idempotency-Key`; the explorer allows sending it to verify that behavior. The executor never automatically retries.

The 41-operation counter records successful 2xx operations in the current browser page, independently per selected connection. **It is not a certification of every possible input or failure condition.** Knowledge operations reject `Idempotency-Key`; observation/feedback use event IDs, while publication retries must retain identical approval metadata. History retains the most recent 50 executions per connection in browser memory; it and the explorer drafts clear on reload. The current view is restored from tab session storage. Other clients' requests and server logs are not captured by this history.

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
| [brain.openapi.json](public/contracts/brain.openapi.json) | Brain Server 0.3.0 HTTP API: all 41 operations, separate Brain, admin, connector and verifier bearer schemes (health needs none), inputs, outputs, and errors |
| [adapter.openapi.json](public/contracts/adapter.openapi.json) | Local adapter API: native executor, `/api/reuse/*` workflows/lifecycle, legacy demo, connections, preview/import, profile chat and history |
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
- `trust` (optional) is `{ "key": "...", "field": "..." }`. Each answered turn first asks the trust layer (`trust/answer`) about the matched source, then captures the rendered answer as a claim (`origin: "seed"`, conditions `{ <field>: <source fact id> }`, subject `console-<conversation id>`). Accepted and rejected feedback becomes a customer outcome (E4) on that claim; skipped feedback adds nothing. A claim is never trusted by being captured: it needs grounding (E1, verifier token) and matured accepts from several subjects. Once trusted, its stored text is served. A new conversation declares the key (`risk: low`, `template: {answer}`) only when the Brain has no key by that name; an existing key is never overwritten. A trust failure is shown on the turn and never blocks the answer. The bundled support profile uses `support.solution` / `issue`.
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

The browser suites retain the original import/chat and ranking coverage and execute **all 41 native operations through the UI**. The walkthrough suite starts client-demo mode and checks the auto-opened DEMO, hidden legacy screens, the step guide, explained refusals, suggested questions, every walkthrough scene and chapter, playback, responsive layouts and that the walkthrough sends zero requests. The reuse journey verifies candidates versus approval, first/warm answers, all four decisions, targeted optional feedback, policy/menu changes, same-session allergies, new guests, real process restart, reset confirmation/cancel and accurate counters. Native Explorer checks retain forms/JSON, mutation guards, replay, errors, learning, history and isolation. Asset loading, nonblank dependency pixels and desktop/mobile layouts are checked; screenshots go to ignored `test-results/`. All test seeding uses temporary Brain storage and the legacy provider is mocked; tests never reseed the user's running Brain or make paid calls. These are offline functional checks, not live economic evidence or production security certification.