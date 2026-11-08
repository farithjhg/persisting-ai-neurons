# Implementation Plan — Brain as a Service Demo

**Target worktree:** `/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.worktrees/baas-demo/apps/demo/`  
**Reference app:** `apps/console/` (same worktree, at `../console/` from the demo dir)

---

## Design Decisions

1. **Import `demo-runtime.mjs` directly from `../../console/demo-runtime.mjs`** rather than copying it.
   Rationale: avoids duplication and drift; the console's runtime already handles Python process lifecycle,
   temp-dir cleanup, and token generation correctly.

2. **Trust check uses `POST /v1/brains/{brain}/trust/answer` (not a GET with `?key=`)**.  
   Rationale: the actual server only exposes `POST .../trust/(capture|evidence|answer|claim)` — the GET
   variant described in the task spec does not exist in `neurons/server.py`. The `answer` endpoint with
   `key=<claim_key>` returns `{decision: "trusted", text: "..."}` when trusted, or `"miss"` when not.
   The claim key becomes the value passed to `key:` in that call.

3. **`brain-client.mjs` is a thin `fetch` wrapper** (not `BrainClient` from TypeScript). The demo only
   needs a small subset of routes (query, record, admin facts, trust/answer, trust/capture, trust/evidence)
   and the TypeScript client adds build complexity. The browser-side `app.js` talks only to the demo's own
   Express routes, never directly to the brain.

4. **Three-panel layout** rather than a modal/dialog. The demo lives in its own standalone URL with no
   sidebar nav; the three panels stack horizontally at wide viewport, vertically on mobile.

5. **Polling strategy**: trust feed polled every 3 s (`GET /api/trust`); stats polled every 5 s
   (`GET /api/stats`). No WebSocket needed for this demo scale.

6. **`seed-data.mjs` declares the product support scenario** (Neurons Platform, features, plans, FAQ)
   as plain JS objects exported as `DEMO_SEED`. The `/api/brain/seed` route imports it and writes via
   the brain admin API (facts, synapses, constraints, signals).

7. **Trust key declaration** happens at seed time via `POST .../admin/trust/keys`. The claim key format
   normalised in `chat-handler.mjs` (lowercase, strip punctuation, first 80 chars) is then passed as
   `key:` to `trust/answer` on each chat turn.

8. **Stats are tracked in-memory** on the server (no DB). The `GET /api/stats` route returns counters
   reset on brain reset.

---

## Prerequisites

The `apps/demo/` directory does not yet exist. The worktree is at
`/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.worktrees/baas-demo/`.
All relative paths below are from `apps/demo/` inside that worktree.

---

## Implementation Plan

- [ ] 1. Create `apps/demo/package.json`

  Declares `@neurons/demo`, Node 22+, ESM, with the exact dependency set specified.
  Start script: `tsx server.mjs`.

  Files: `apps/demo/package.json`

  Verify: `node -e "const p = JSON.parse(require('fs').readFileSync('package.json','utf8')); console.assert(p.name==='@neurons/demo')"` from `apps/demo/`

---

- [ ] 2. Create `apps/demo/brain-client.mjs`

  Thin `fetch` wrapper around the neurons HTTP API. Exposes:
  - `BrainClient(baseUrl, brain, token, adminToken)` class
  - Methods: `brainInfo()`, `query(spec)`, `facts(opts)`, `fact(id)`, `putFact(id, type, props)`,
    `putSynapse(src, rel, dst)`, `putConstraint(id, rule)`, `putSignal(id, rule)`,
    `openEpisode(kind, opts)`, `record(ep, kind, opts)`, `closeEpisode(ep, outcome, opts)`,
    `trustAnswer(req)` (POST .../trust/answer), `trustCapture(key, claim)` (POST .../trust/capture),
    `trustEvidence(id, evidence, opts)` (POST .../trust/evidence),
    `trustStats()` (GET .../trust/stats)
  
  Each method sends `Authorization: Bearer <token>` (brain token) or admin token for admin routes.
  Errors throw with `{status, code, message}`.

  Files: `apps/demo/brain-client.mjs`

  Verify: Import passes `node --input-type=module` syntax check:
  `node --input-type=module < apps/demo/brain-client.mjs` should exit 0.

---

- [ ] 3. Create `apps/demo/seed-data.mjs`

  Exports `DEMO_SEED` — a plain JS object with `{ facts, synapses, constraints, signals }` arrays
  matching the product support scenario:
  - 9 facts: product, 3 features, 3 plans, 2 FAQ nodes (types and props as specified)
  - 6 synapses: includes and offers edges
  - 3 constraints: no-refund-after-30d (path_hits_record), enterprise-requires-contract (membership),
    starter-single-brain (compare) — all with `shape`, `owner: "usecase:support-demo"`, `engine: "constraint/v1"`
  - 0 signals (trust is the learning mechanism in this demo, not episode outcomes)

  Also exports `DEMO_TRUST_KEYS` — array of trust key declarations to POST to admin/trust/keys at seed time:
  one key per FAQ (e.g. `"support.refund"`, `"support.upgrade"`) with `risk: "low"`, `patterns`, and `template`.

  Files: `apps/demo/seed-data.mjs`

  Verify: `node -e "import('./seed-data.mjs').then(m => { console.assert(m.DEMO_SEED.facts.length === 9); console.assert(m.DEMO_SEED.constraints.length === 3); console.log('ok'); })"` from `apps/demo/`

---

- [ ] 4. Create `apps/demo/chat-handler.mjs`

  Exports `createChatHandler({ connection, anthropicKey })`. Returns an object with:
  - `handleChat({ message, episode_id })` — main turn logic:
    1. Build `claim_key`: `message.toLowerCase().replace(/[^\w\s]/g,'').trim().slice(0,80)`
    2. Call `trust/answer` with `{ subject: "demo-user", key: claim_key }` via brain client
    3. If `decision === "trusted"`: return `{ reply: result.text, source: "brain", claim_key }`
    4. Else:
       - `POST .../query` with `{ start: { text: message }, select: "nodes", limit: 10 }`
         to get relevant neurons
       - Build system prompt using neurons text
       - Call Claude `claude-3-5-haiku-20241022` via `@anthropic-ai/sdk`
       - `POST .../episodes` to open a support episode, `record` the Q&A, `close` it
       - `POST .../trust/capture` with `{ key: claim_key, conditions: {}, answer: llm_answer,
         origin: "model", subject: "demo-seed", event_id: randomUUID() }`
       - Return `{ reply: llm_answer, source: neurons_count > 0 ? "llm+brain" : "llm", claim_key }`
  - `submitFeedback({ claim_key, outcome })` — submits E4 evidence:
    - Looks up claim by calling `trust/answer` with key to get `claim.id`
    - Posts `trust/evidence` with `{ id: claim_id, kind: "E4", outcome, event_id: randomUUID(),
      subject: "demo-user" }`
  - `getTrustClaims()` — calls `trust/stats()` and queries claims for display
  - Stats counter: `{ total_turns, brain_answered, llm_answered, llm_only }` incremented per call

  Files: `apps/demo/chat-handler.mjs`

  Verify: `node --input-type=module -e "import('./chat-handler.mjs').then(m => console.log(typeof m.createChatHandler))"` exits 0 and prints `function`.

---

- [ ] 5. Create `apps/demo/server.mjs`

  Express 5 app with the full route set. Structure:
  1. `import { config as dotenv } from 'dotenv'` → load from repo root `.env`
     (`dotenv({ path: '/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.env' })`)
  2. `import { createDemoRuntime } from '../../console/demo-runtime.mjs'`
  3. Start brain: `const runtime = await createDemoRuntime()` — this spawns the Python server
  4. Get connection: `const conn = runtime.connectionFor('support-demo')`
  5. Create `BrainClient` from `./brain-client.mjs` using `conn.base_url`, `conn.brain`, `conn.token`, `conn.adminToken`
  6. Create chat handler: `createChatHandler({ connection: conn, anthropicKey: process.env.ANTHROPIC_API_KEY })`
  7. Mount routes (all under `/api/`):
     - `POST /api/brain/seed` — seed with `DEMO_SEED` + declare trust keys
     - `POST /api/brain/reset` — `runtime.reset('support-demo')`, re-wire client
     - `GET  /api/brain/state` — `brainInfo()` + facts + constraints
     - `POST /api/chat` — delegate to `chatHandler.handleChat()`
     - `GET  /api/trust` — `chatHandler.getTrustClaims()`
     - `GET  /api/stats` — `chatHandler.getStats()`
     - `POST /api/trust/accept` — `chatHandler.submitFeedback({ claim_key, outcome: 'accept' })`
     - `POST /api/trust/reject` — `chatHandler.submitFeedback({ claim_key, outcome: 'reject' })`
  8. Serve static files from `./public`
  9. Serve font/icon assets: `/assets/icons` → `./node_modules/lucide/dist/umd`,
     `/assets/sans` → `./node_modules/@fontsource/ibm-plex-sans/files`,
     `/assets/mono` → `./node_modules/@fontsource/ibm-plex-mono/files`
  10. After `app.listen(port, '127.0.0.1', ...)`:
      `console.log(JSON.stringify({ listening: 'http://127.0.0.1:' + port }))`
  11. Graceful shutdown on SIGTERM/SIGINT: `server.close()` then `runtime.close()`

  Port: `Number(process.env.DEMO_PORT ?? 5174)` — choose a port not used by the console (5173).

  Files: `apps/demo/server.mjs`

  Verify: After `npm install`, `npm start` prints a JSON line like `{"listening":"http://127.0.0.1:5174"}` within 20 s then the server accepts `curl -s http://127.0.0.1:5174/` (returns the HTML).

---

- [ ] 6. Create `apps/demo/public/style.css`

  Three-panel layout. Reuse the console's CSS design tokens and base styles:
  - Same `@font-face` declarations pointing to `/assets/sans/...` and `/assets/mono/...`
  - Same CSS variables: `--ink`, `--muted`, `--paper`, `--ground`, `--line`, `--green`, `--tint`, `--amber`, `--red`, `--cyan`
  - Same base element styles (button, input, h1, h2, code, etc.) from console's `style.css`
  - Layout: `.demo-shell` as `display: grid; grid-template-columns: 1fr 1fr 1fr` at ≥1100 px,
    single column below; panels scroll independently
  - Panel 1 (Brain Setup): `.panel-setup` — seed form, state list, reset button
  - Panel 2 (Chat): `.panel-chat` — message list with `.turn` rows, source badges (`.badge-brain`,
    `.badge-llm`, `.badge-llm-brain`), thumbs buttons, composer textarea
  - Panel 3 (Brain Learning): `.panel-trust` — claim list, progress bars, celebration CSS
    (`@keyframes celebrate` pulse animation when a claim reaches trusted state)
  - Stats bar at the top spanning all panels
  - Mobile: single column, panels stacked

  Files: `apps/demo/public/style.css`

  Verify: Inspect in browser after server starts — no console errors, fonts load, layout renders.

---

- [ ] 7. Create `apps/demo/public/index.html`

  Standalone HTML. Loads `style.css` and `app.js` (as module). Structure:
  ```html
  <div class="demo-shell">
    <!-- Stats bar -->
    <header class="stats-bar"> ... </header>
    <!-- Panel 1: Brain Setup -->
    <section class="panel-setup" id="panel-setup"> ... </section>
    <!-- Panel 2: Chat -->
    <section class="panel-chat" id="panel-chat"> ... </section>
    <!-- Panel 3: Brain Learning -->
    <section class="panel-trust" id="panel-trust"> ... </section>
  </div>
  ```
  Panel 1 contains: brain state display (facts count, episode count), Seed Brain button,
  brain state list (scrollable), Reset Brain button.
  Panel 2 contains: conversation message list, source-badge legend, textarea + Send button.
  Panel 3 contains: heading "Brain Learning", claim list with progress bars, "Brain answered" counter.
  Stats bar: four numbers — Total Turns, Brain Answered, LLM+Brain, LLM Only.

  Files: `apps/demo/public/index.html`

  Verify: `curl -s http://127.0.0.1:5174/` returns HTML with `<section class="panel-chat"`.

---

- [ ] 8. Create `apps/demo/public/app.js`

  Vanilla JS ES module. No bundler. Responsibilities:
  - On load: `GET /api/brain/state` to render initial state; poll every 5 s
  - Seed button: `POST /api/brain/seed` → refresh state
  - Reset button: `POST /api/brain/reset` → clear chat, refresh state
  - Chat submit: `POST /api/chat` with `{ message }` → append turn to message list with
    source badge (🧠 brain / 🤖 llm+brain / ❓ llm) + thumbs up/down buttons
  - Thumbs up: `POST /api/trust/accept` with `{ claim_key }` → refresh trust panel
  - Thumbs down: `POST /api/trust/reject` with `{ claim_key }` → refresh trust panel
  - Trust panel: `GET /api/trust` every 3 s → render claim list with progress bars
    (E4 weight 0 → 3.0; bar fills to 100% at 3.0); add `.celebrated` class to trusted claims
  - Stats bar: `GET /api/stats` every 5 s → update four counters
  - Error display: surface API errors inline (red notice below the relevant panel action)
  - Keyboard: Ctrl+Enter or Cmd+Enter to send message
  - Disable send while a request is in flight

  The trust claim progress bar renders: current E4 weight / 3.0, capped at 100%.
  State badge next to each claim: `observed` (grey), `provisional` (amber), `trusted` (green),
  `withdrawn` (red).

  Files: `apps/demo/public/app.js`

  Verify: Full browser walkthrough — seed → chat → thumbs up → trust panel updates — no JS errors.

---

## Verification Checklist

```bash
# 1. Install dependencies (from the worktree's apps/demo/ directory)
cd /Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.worktrees/baas-demo/apps/demo
npm install

# 2. Start the server
npm start
# Expected output (within ~15 s): {"listening":"http://127.0.0.1:5174"}

# 3. Smoke-test the homepage
curl -s http://127.0.0.1:5174/ | grep 'panel-chat'
# Expected: prints the HTML containing panel-chat

# 4. Seed the brain
curl -s -X POST http://127.0.0.1:5174/api/brain/seed | python3 -m json.tool
# Expected: JSON with seeded facts/constraints

# 5. Send a chat message
curl -s -X POST -H 'Content-Type: application/json' \
  -d '{"message":"Can I get a refund?"}' \
  http://127.0.0.1:5174/api/chat | python3 -m json.tool
# Expected: JSON with reply, source (llm or llm+brain), claim_key

# 6. Check trust claims
curl -s http://127.0.0.1:5174/api/trust | python3 -m json.tool
# Expected: JSON array of claims with state, evidence weight

# 7. Submit positive feedback
curl -s -X POST -H 'Content-Type: application/json' \
  -d '{"claim_key":"can i get a refund"}' \
  http://127.0.0.1:5174/api/trust/accept | python3 -m json.tool
# Expected: JSON confirming E4 evidence recorded

# 8. Check stats
curl -s http://127.0.0.1:5174/api/stats | python3 -m json.tool
# Expected: { total_turns: 1, brain_answered: 0, llm_answered: 1, llm_only: 1 }
```

---

## Key Implementation Notes

### Trust answer vs GET claim
The spec mentions `GET /v1/brains/{brain}/trust/claim?key={claim_key}` but the actual `neurons/server.py`
only implements `POST .../trust/(capture|evidence|answer|claim)`. Use `POST .../trust/answer` with
`{ subject: "demo-user", key: claim_key }` — this returns `{ decision: "trusted", text: "..." }` when
trusted, or `{ decision: "miss" }` when not yet. This is the correct lookup path.

### Claim key derivation
The `key` field used for trust captures must match what the server stored. Since the trust key declaration
uses the FAQ pattern (`"can i get a refund"`), the claim_key built from the user message should match
the declared `patterns` array values. The trust/answer endpoint matches by `phrase in node.props["patterns"]`
(substring match), so as long as the claim_key is the first 80 chars of normalized text, it will work
for exact pattern strings. For general questions without declared patterns, `answer` returns `"unknown"`.
In that case the demo falls through to LLM + capture flow using `key: claim_key` (a new undeclared key).
The brain accepts undeclared keys on `trust/capture` — they just never become trusted (no key declaration).
**Fix**: at seed time, declare a catch-all trust key with `key: "general"` and `risk: "low"` is NOT the
right approach. Instead, use `trust/capture` with a per-message key. The demo's story is: repeated
identical questions build trust — the brain answers autonomously once E4 weight ≥ 3.0. The `trust/answer`
call with a raw claim_key will return `"unknown"` for undeclared keys, which means the demo will always
go to LLM for new questions. **That is the correct story** — only when a user explicitly seeds FAQ patterns
does the brain start recognizing them.

### `createDemoRuntime` and the `support-demo` brain ID
`createDemoRuntime()` starts two brains by default: `support-demo` and `waiter-demo`.
The demo only needs `support-demo`. Use `runtime.connectionFor('support-demo')`.
The returned connection has `{ base_url, brain, token, adminToken }`.

### Express 5 async error handling
Express 5 propagates rejected async route handler promises automatically — no explicit `next(err)` needed
for `async` handlers returning promises.

### .env path
The `.env` at repo root contains `ANTHROPIC_API_KEY`. The server must load it before creating the Anthropic
client. Use the absolute path to avoid path resolution issues when the server is started from a different cwd.
