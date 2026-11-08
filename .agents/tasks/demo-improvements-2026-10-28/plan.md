# Implementation Plan — BaaS Demo UI Improvements

**Worktree:** `/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.worktrees/demo-improvements`  
**Branch:** `feat/demo-improvements`  
**Base:** `feat/live-brain-observability`  
**All file paths below are relative to the worktree root. Use absolute paths when writing.**

---

## FEAT-001 — Human-readable Brain Setup panel

- [ ] 1. Add CSS classes for fact cards and type badges to `apps/demo/public/style.css`.
      New classes: `.fact-group`, `.fact-group-header`, `.fact-card`, `.fact-card-header`,
      `.fact-card-name`, `.type-badge` (with per-type color variants: `product` green,
      `feature` cyan, `plan` amber, `faq` purple, `constraint`/`rule` red), `.fact-card-meta`,
      `.fact-card-desc`. Also add `.badge-configured` (green) and `.badge-unconfigured` (amber)
      for the config status badge introduced in FEAT-002.
      Files: `apps/demo/public/style.css`
      Verify: `npm start` in `apps/demo` — server starts, no JS/CSS console errors in browser.

- [ ] 2. Add `GET /api/brain/constraints` route to `apps/demo/server.mjs`.
      Returns `{ constraints: DEMO_SEED.constraints }`. Place it after the existing
      `GET /api/brain/state` route. Import is already in scope.
      Files: `apps/demo/server.mjs`
      Verify: `curl -s http://127.0.0.1:5174/api/brain/constraints` returns JSON with a
      `constraints` array of length 3.

- [ ] 3. Rewrite `renderBrainState(data)` in `apps/demo/public/app.js` to render grouped fact cards.
      New signature: `renderBrainState(data, constraintsData)`.
      - Groups facts by type into buckets (product, feature, plan, faq, other).
      - Renders section headers: Products, Features, Plans, FAQs using `.fact-group-header`.
      - Each fact is a `.fact-card` with: display name (`f.props?.name ?? f.props?.question ?? f.id`),
        `.type-badge` colored by type, connection count (`N connections` — count synapse entries
        by building a Map of id → count from a `relationships` field on facts if present,
        otherwise show '0 connections'), description (`f.props?.description ?? f.props?.answer`,
        truncated to 120 chars).
      - Rules section from `constraintsData.constraints`: render each rule as a `.fact-card`
        with name = id stripped of `constraint:` prefix, badge class `type-badge rule`,
        description = plain-English on_fail mapping (`refuse`→`Block action`,
        `confirm`→`Require confirmation`, `drop`→`Silently drop`).
      - Update `loadBrainState()` to fetch both `/api/brain/state` and `/api/brain/constraints`
        in parallel and pass both to `renderBrainState`.
      Files: `apps/demo/public/app.js`
      Verify: Seed the brain via the UI, confirm Panel 1 shows section headers and cards with
      human-readable names (not raw IDs).

---

## FEAT-002 — Brain configuration stored in MongoDB

- [ ] 4. Add `mongodb@^6.0.0` to `apps/demo/package.json` dependencies. Run `npm install` in
      `apps/demo`.
      Files: `apps/demo/package.json`
      Verify: `npm install` exits 0; `ls node_modules/mongodb` in apps/demo succeeds.

- [ ] 5. Create `apps/demo/mongo-config.mjs`.
      Exports: `connectMongo()`, `getConfig(db, brainId)`, `saveConfig(db, doc)`.
      - `connectMongo()`: reads `process.env.MONGODB_URI` and `process.env.MONGODB_DB_NAME`
        (default `'neurons_demo'`). If MONGODB_URI is unset, returns `{ db: null, connected: false }`
        immediately. Otherwise attempts MongoClient.connect() up to 3 times with 2-second delays.
        On success returns `{ db: mongoClient.db(dbName), connected: true }`. On all retries
        exhausted, logs the error and returns `{ db: null, connected: false }` (no throw).
      - `getConfig(db, brainId='default')`: returns `db.collection('brain_configs').findOne({ brain_id: brainId })`.
      - `saveConfig(db, doc)`: upserts into `brain_configs` with `$set: { ...doc, updated_at: new Date() }`
        and `$setOnInsert: { created_at: new Date() }`, filter `{ brain_id: doc.brain_id ?? 'default' }`,
        option `{ upsert: true }`.
      Files: `apps/demo/mongo-config.mjs`
      Verify: `node --input-type=module` import test; server starts without MONGODB_URI set.

- [ ] 6. Integrate MongoDB into `apps/demo/server.mjs`.
      - Import `connectMongo, getConfig, saveConfig` from `'./mongo-config.mjs'`.
      - After `dotenv` load, add `const { db, connected: mongoConnected } = await connectMongo();`
        (top-level await; the file already uses top-level await for `createDemoRuntime()`).
      - Add `function requireMongo(res)` helper (returns false + sends 503 if not connected).
      - Add module-level `let currentAnthropicKey = process.env.ANTHROPIC_API_KEY ?? '';`.
      - Change the `wireUp(conn)` call inside `app.post('/api/brain/reset')` and the initial
        `wireUp(runtime.connectionFor('support-demo'))` to pass `currentAnthropicKey`:
        `chatHandler = createChatHandler({ connection: conn, anthropicKey: currentAnthropicKey })`.
        (The existing chatHandler already receives it this way — this is just making it use
        the module variable instead of `process.env.ANTHROPIC_API_KEY` directly.)
      - Add `GET /api/config/status`: if not mongoConnected return
        `{ status: 'unavailable', message: 'MongoDB not connected' }`; else load config and
        return `{ status: config ? 'configured' : 'unconfigured', has_api_key: !!(config?.llm_api_key), name, domain, llm_provider, llm_model }`.
      - Add `GET /api/config`: requireMongo; load config; 404 if missing; return config
        object omitting `llm_api_key`.
      - Add `POST /api/config`: requireMongo; validate name+domain+llm_provider are strings;
        saveConfig; set `currentAnthropicKey = req.body.llm_api_key ?? ''`; re-call wireUp;
        return `{ saved: true }`.
      Files: `apps/demo/server.mjs`
      Verify: `curl -s http://127.0.0.1:5174/api/config/status` returns JSON (either
      `unavailable` or `unconfigured`); no crash on startup.

- [ ] 7. Add the Configure tab and config form to `apps/demo/public/index.html`.
      - In `.panel-setup .panel-header .toolbar`, add `<button id="btn-config-tab">⚙️ Configure</button>`.
      - In `.panel-setup .panel-body`, wrap the existing `<div id="brain-state">` content so it
        sits inside a `<div id="brain-view">`.
      - Add `<div id="config-badge" style="margin-bottom:8px"></div>` above `#brain-view`.
      - Add `<div id="config-panel" style="display:none">` containing:
        `<div id="config-status-area"></div>`,
        `<div class="form-group"><label>Brain Name</label><input id="cfg-name" type="text" placeholder="My Support Brain"></div>`,
        `<div class="form-group"><label>Domain</label><input id="cfg-domain" type="text" placeholder="product-support"></div>`,
        `<div class="form-group"><label>LLM Provider</label><select id="cfg-provider"><option value="anthropic">Anthropic</option><option value="openai">OpenAI</option></select></div>`,
        `<div class="form-group"><label>LLM API Key</label><input id="cfg-api-key" type="password" placeholder="sk-…"></div>`,
        `<div class="form-group"><label>Model</label><input id="cfg-model" type="text" placeholder="claude-haiku-5-5"></div>`,
        `<button id="btn-save-config" class="primary">Save Configuration</button>`,
        `<div id="config-save-msg" style="margin-top:8px;font-size:12px"></div>`.
      Files: `apps/demo/public/index.html`
      Verify: Browser shows ⚙️ Configure button in Panel 1 header.

- [ ] 8. Add config UI logic to `apps/demo/public/app.js`.
      - DOM refs: `btnConfigTab`, `configPanel`, `brainView`, `configBadge`, `cfgName`,
        `cfgDomain`, `cfgProvider`, `cfgApiKey`, `cfgModel`, `btnSaveConfig`, `configSaveMsg`.
      - `loadConfigStatus()`: fetches `/api/config/status`; sets `configured` module-level bool;
        renders `.badge-configured '⚙️ Configured ✓'` or `.badge-unconfigured '⚠️ Setup required'`
        into `#config-badge`; disables `btnSeed` when not configured.
      - `toggleConfigPanel(show)`: toggles `display:none` on `#config-panel` vs `#brain-view`.
        When showing config panel, also calls `loadConfigForm()`.
      - `loadConfigForm()`: fetches `/api/config`; populates name/domain/provider/model fields
        (never populates api-key).
      - `saveConfig()`: POSTs `{ name, domain, llm_provider, llm_api_key, llm_model }` to
        `/api/config`; on success sets `configSaveMsg` green text, calls `loadConfigStatus()`,
        toggles back to brain view.
      - Wire `btnConfigTab.addEventListener('click', () => toggleConfigPanel(true))`.
      - Wire `btnSaveConfig.addEventListener('click', saveConfig)`.
      - In `btnSeed` click handler, add guard: if `!configured` show error and return early.
      - Call `loadConfigStatus()` in DOMContentLoaded.
      Files: `apps/demo/public/app.js`
      Verify: ⚙️ Configure button toggles form; Save Configuration POSTs to /api/config;
      badge updates; Seed Brain disabled until saved.

---

## FEAT-003 — JSON Seed: paste or upload

- [ ] 9. Add `KNOWLEDGE_TEMPLATE` export to `apps/demo/seed-data.mjs`.
      Template object: `{ domain, facts (5 examples covering product/feature/plan/faq/constraint types),
      relationships (6 entries), rules (2 entries) }`. Each fact has `id, type, name, description, props`.
      Keep existing `DEMO_SEED` and `DEMO_TRUST_KEYS` exports unchanged.
      Files: `apps/demo/seed-data.mjs`
      Verify: `node --input-type=module -e "import { KNOWLEDGE_TEMPLATE } from './seed-data.mjs'; console.log(KNOWLEDGE_TEMPLATE.facts.length)"` prints 5.

- [ ] 10. Add `GET /api/brain/template` route to `apps/demo/server.mjs`.
       Import `KNOWLEDGE_TEMPLATE` from `'./seed-data.mjs'`.
       Returns `res.json(KNOWLEDGE_TEMPLATE)`.
       Place it before the existing `POST /api/brain/seed` route.
       Files: `apps/demo/server.mjs`
       Verify: `curl -s http://127.0.0.1:5174/api/brain/template` returns JSON with
       `facts` array of length 5.

- [ ] 11. Rewrite `POST /api/brain/seed` handler in `apps/demo/server.mjs`.
       New logic:
       - If `req.body.facts` is a non-empty array: use it as the knowledge document.
         Validate with inline `validateKnowledgeDoc(doc)` — must have facts as non-empty array,
         each with id (string) and type (string); relationships items need from/rel/to strings;
         rules items need id and check strings.
         If validation fails: return 400 `{ error: validationMessage, code: 'validation' }`.
         Seed loop:
         - `facts`: `brainClient.putFact(f.id, f.type, f.props ?? {})` — catch per item, push
           to errors array.
         - `relationships`: `brainClient.putSynapse(r.from, r.rel, r.to)` — catch per item.
         - `rules`: `brainClient.putConstraint(r.id, { shape: r.check, on_fail: r.on_fail,
           owner: 'usecase:support-demo', engine: 'constraint/v1' })` — catch per item.
         - Always seed `DEMO_TRUST_KEYS` at the end (non-fatal catch).
         - Return `{ seeded: { facts: N, relationships: N, rules: N }, errors: [] }`.
       - If `req.body.facts` is absent: fallback to original DEMO_SEED logic, returning
         `{ seeded: true, facts_count, constraints_count }` (backwards compat shape kept
         so existing callers don't break).
       Files: `apps/demo/server.mjs`
       Verify: `curl -s -X POST http://127.0.0.1:5174/api/brain/seed -H 'Content-Type: application/json' -d '{}'`
       returns `{ seeded: true, ... }`. `curl` with a facts body returns `{ seeded: { facts: 1 } }`.

- [ ] 12. Add Knowledge JSON section to `apps/demo/public/index.html`.
       Inside `.panel-setup .panel-body` (inside `#brain-view`), add a `<div id="knowledge-section">`
       ABOVE the existing `#brain-state` div. Contents:
       `<h3 style="margin-bottom:8px">Knowledge JSON</h3>`,
       `<p class="muted" style="font-size:12px;margin-bottom:8px">Paste or upload a JSON knowledge document, or use the default demo data.</p>`,
       `<div class="knowledge-actions">`,
       `  <button id="btn-upload-json">📂 Upload JSON file</button>`,
       `  <a id="link-download-template" class="btn-link" href="/api/brain/template" download="knowledge-template.json">⬇ Download template</a>`,
       `</div>`,
       `<input type="file" id="file-input" accept=".json" style="display:none">`,
       `<textarea id="knowledge-json" rows="8" placeholder="Paste your knowledge JSON here…" style="margin-top:8px"></textarea>`,
       `<div id="json-validation-msg" class="validation-msg"></div>`.
       Files: `apps/demo/public/index.html`
       Verify: Browser shows Knowledge JSON section above Brain state area in Panel 1.

- [ ] 13. Add CSS for Knowledge JSON section to `apps/demo/public/style.css`.
       `.knowledge-actions { display:flex; gap:8px; margin-bottom:8px; flex-wrap:wrap; align-items:center; }`,
       `.btn-link { display:inline-flex; align-items:center; justify-content:center; gap:8px; min-height:36px; padding:7px 12px; border:1px solid var(--line); border-radius:5px; background:var(--paper); font-weight:500; font:inherit; color:inherit; text-decoration:none; }`,
       `.btn-link:hover { background:var(--tint); border-color:#aac4b2; text-decoration:none; }`,
       `.validation-msg { font-size:12px; padding:4px 0; min-height:18px; }`,
       `.validation-msg.valid { color:var(--green); }`,
       `.validation-msg.invalid { color:var(--red); }`.
       Also add `.form-group { margin-bottom:12px; }` for the config form fields.
       Files: `apps/demo/public/style.css`
       Verify: No visual regressions in browser.

- [ ] 14. Add JSON seed UI logic to `apps/demo/public/app.js`.
       - DOM refs: `knowledgeJson` (textarea), `jsonValidationMsg`, `btnUploadJson`, `fileInput`.
       - `validateJson(text)`: if empty return `{ valid: true, message: '' }` (empty = use default).
         Otherwise: parse JSON; check `doc.facts` is an array with length > 0; return
         `{ valid: true, message: `✓ Valid — ${doc.facts.length} facts` }` or
         `{ valid: false, message: 'Error: ' + e.message }`.
       - Debounced input listener on `knowledgeJson`: 500ms debounce; on fire call `validateJson`,
         update `jsonValidationMsg.textContent` and class (`valid`/`invalid`).
       - `btnUploadJson` click: calls `fileInput.click()`.
       - `fileInput` change: reads file with `FileReader.readAsText()`; on load sets
         `knowledgeJson.value = e.target.result`; immediately calls `validateJson` and
         updates `jsonValidationMsg`.
       - Modify `btnSeed` click handler:
         - Read `knowledgeJson.value.trim()`.
         - If non-empty: run `validateJson(text)`; if invalid show error in panel body and return.
           Parse JSON; POST to `/api/brain/seed` with the parsed object as body.
           On success show `✓ Seeded: N facts, N relationships, N rules` in a success message
           near the seed button.
         - If empty: POST `{}` to `/api/brain/seed` (DEMO_SEED fallback).
         - In both cases: set `seeded = true`, enable `btnSend`, update `chatStatus`,
           call `loadBrainState()`.
       Files: `apps/demo/public/app.js`
       Verify: Paste a valid JSON doc into textarea → green message; paste invalid JSON → red message
       after 500ms. Clicking Seed Brain with valid JSON seeds correctly and shows fact cards.

---

## Commit order

After all 14 items pass: commit in the worktree with message
`feat(demo): human-readable brain panel, MongoDB config, JSON seed UI`.
Never push. The workflow's merge step handles the final integration.
