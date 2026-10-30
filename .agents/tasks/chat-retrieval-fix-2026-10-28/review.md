# Review — Chat Retrieval Fix (4 bugs)

Branch: `fix/chat-retrieval` (worktree) vs base `feat/live-brain-observability`
Commit: `44a4055` — "fix: retrieve all brain facts so chat answers with seeded knowledge"

## Verdict: APPROVED

All four approved bugs are fixed, the diff is confined to `apps/demo`, and no reachable
correctness/security/data failure was found. The model-id correction was honored:
`claude-haiku-5-5` is kept as the default/fallback literal (the plan text asking for
`claude-3-5-haiku-20241022` is superseded by the authoritative model-name correction).

## Evidence reviewed

- Full diff via `git diff feat/live-brain-observability`.
- Full source of `apps/demo/chat-handler.mjs`, plus `server.mjs` and `public/app.js` changed regions.
- `brain-client.mjs` confirms the methods the fix depends on exist: `facts({limit})`,
  `fact(id)`, `query(spec)`, `brainInfo()`, `constraints()`.
- `docs/brunchit-knowledge.json` cross-check: 15 facts, 9 relationships; `product:brunchit`
  has 2 connections and `product:brunch-and-cake` has 4 (matches the verify fixtures and the
  recorded state check); `plan:croque-madame` carries top-level `name`/`description` with
  `props` only `{price_eur, category}` — confirming the seed-fold is genuinely required.
- Coder verification (commit message): `npx tsx verify-fixes.mjs` 5/5 pass; server booted on
  DEMO_PORT=5199 with no model error; seed `{facts:15, relationships:9}`; state shows folded
  `props.name`/`props.description` and 9 synapses with counts brunchit=2 / brunch-and-cake=4;
  live chat reply listed dishes with euro prices in Spanish, `source=llm+brain`.
- Spot-checks performed here: `node --check` on `chat-handler.mjs`, `server.mjs`,
  `verify-fixes.mjs`, and `public/app.js` — all pass. `git status` clean (no temp/untracked
  files). Only `console.log` calls are the gated `DEMO_DEBUG_PROMPT` line and the pre-existing
  listening line.

## Bug-by-bug

### Bug 1 — model resolution + wiring — FIXED
`createChatHandler` now destructures `llmModel`, `brainName`, `brainDomain`. Model resolves to
`llmModel.trim()` when a non-empty string, else `DEFAULT_LLM_MODEL = 'claude-haiku-5-5'`
(correct literal kept, with a comment stating so). `anthropic.messages.create` uses the
resolved `model`. `server.mjs` `rewireFromConfig()` reads Mongo config (`llm_model`, `name`,
`domain`, `llm_api_key`) and forwards it through `wireUp` → `createChatHandler`, with sane
fallbacks (`config?.llm_model || ''`, key falls back to `currentAnthropicKey`). Called at
bootstrap, `/api/config` POST, and `/api/brain/reset`. The stored doc has `llm_model: null`,
so the default path is exercised and handled (null → `''` → default literal).

### Bug 2 (MAIN) — retrieve all content facts + readable formatting — FIXED
`handleChat` now gathers all facts via `brainClient.facts({limit:100})`, with a per-type
fallback over `['product','feature','plan','faq']` when the listing is empty/throws. The
text-match pass is retained only for ranking (matched ids ordered first, then the rest, deduped
by id), capped at `MAX_CONTEXT_FACTS=100`. `formatFacts` emits one readable line per fact:
`[type] name — description (k: v, ...)`, drawing name from `props.name ?? props.question ?? id`
and description from `props.description ?? props.answer`, truncating descriptions at 200 chars
and excluding name/description/question/answer from the trailing props list (no duplication).
The seed-fold in `/api/brain/seed` folds top-level `name`/`description` into `props`
(explicit `props` win on collision), which is the necessary prerequisite — the brain stores
only `type`+`props`, so without the fold dish names could never be retrieved. `neuronsCount`
reflects included facts, keeping `source=llm+brain` when facts exist.

### Bug 3 — config-driven system prompt + language instruction — FIXED
`buildSystemPrompt({brainName, brainDomain, neuronsText})` builds the prompt from the brain
name/domain (`You are a helpful assistant for "${name}", a ${domain} service.`), falling back
to a neutral `You are a helpful assistant.` when either is absent. The "Reply in the same
language the user used." instruction is present in all branches (facts and no-facts). No
hardcoded "Neurons Platform" remains (removed from both prompt variants).

### Bug 4 — connection count from real edge list — FIXED
`GET /api/brain/state` now returns a `synapses` array built by reading each fact's `out` edges
via `brainClient.fact(id)` (`GET /admin/facts/{id}`), flattened to `{src, rel, dst}` and deduped
by `src|rel|dst`; wrapped in try/catch so failure yields `synapses: []` (non-fatal). Counts are
no longer derived from the seed doc. `renderBrainState` initializes every fact id to 0 and
increments both `src` and `dst` endpoints for each synapse (connected if source OR target). The
src/dst accessor fallbacks on both sides are consistent. Cross-checked against the real doc:
brunchit=2, brunch-and-cake=4.

## Non-blocking observations (not findings)

- The single seed rule returns HTTP 400 at the brain (`check=path_hits_record` missing
  record/paths). This is a pre-existing seed-mapping issue outside the four-bug scope and was
  recorded by the coder; relationships (9) and facts (15) seed fine.
- `/api/brain/state` issues one `fact(id)` request per fact (N+1) to assemble edges. Acceptable
  for the demo's small fact set and bounded by `limit:100`; not a correctness issue.
- `test-anthropic.mjs` still references `claude-haiku-5-5` — explicitly out of scope and, given
  the model-name correction, no longer even a concern.

## Blockers

None.
