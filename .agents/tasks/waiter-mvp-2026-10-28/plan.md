# Implementation Plan — Virtual Waiter "Brain as a Service" MVP

Worktree (all absolute paths rooted here): `/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.worktrees/waiter-mvp`
Base branch: `feat/live-brain-observability`. Working branch: `feat/waiter-mvp`.
Python: the repo venv lives at the PARENT repo root, so tests run with
`/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.venv/bin/python -m pytest ...` from the worktree root (there is no `.venv` inside the worktree).
Baseline: 821 tests collected, green. No conftest; test files import `helpers`/sibling modules via pytest rootdir insertion — keep new tests in the existing `tests/` and `tests/brain/` layout.

## Sensible-default decisions (these feed MVP.md)

- **GF main (Deliverable 1):** add item key `huevos-rotos`, name **"Huevos Rotos con Aguacate"**, category `main`, price `12.50`.
  Ingredients: `huevo`, `patata` (NEW ingredient, no allergens), `aguacate`, `pimiento`, `aceite-oliva`.
  Direct allergens: none (egg comes through the `huevo` ingredient, which already maps to `allergen:egg`). NO gluten, NO bread, NO dairy, NO soy — a celiac-safe, dairy-free MAIN.
  Pairings (FACT priors): `zumo-green-detox: 0.8`, `cafe-con-leche: 0.6`, `agua-con-gas: 0.5`.
  Rationale: huevos rotos is a real Spanish brunch plate, naturally gluten-free when served without bread; keeps allergen data honest (egg is real, declared via ingredient).
- **/consult auth:** reuse the waiter server's **staff token** scheme (`staff.authorized`, `Authorization: Bearer <staff-token>`, `WAITER_STAFF_TOKEN`). Rationale: consult is a system-to-Brain integration call (the host system, not a seated guest), matching the staff/kitchen channel's "a system acts on the floor" role; the guest `/t/<token>` and visit routes stay untouched. When no staff token is configured the endpoint returns 403 exactly like `/staff/*`, so the demo (which owns the server and sets the token) always has access.
- **Resolver injection point:** the consult layer stays model-free. `waiter_brain/server.py` builds a Brunchit-seeded `ConsultSession` (via `brunchit_consult`) and injects a resolver. In the running server the resolver is a real Anthropic call (`waiter_brain/llm.py::make_client`, model default `claude-haiku-5-5`, `ANTHROPIC_API_KEY` + `ANTHROPIC_WORKSPACE_ID` header). In tests the resolver is the `CountingLLM` fake. `ConsultSession`/`Consult` are NOT modified.
- **Real-vs-fake-LLM fallback (Deliverable 3):** the demo prefers the real model. If a MISS resolver call fails (missing key, quota, network), the demo server catches it, logs a clear `[consult] live model unavailable, using counting fallback: <reason>` line, and resolves that MISS with a counting fake so the HIT/MISS/metrics story still renders. The badge then reads MISS as normal; the fallback is a server-log detail, not a silent HIT.
- **MCP tool:** add a small waiter MCP surface `waiter_brain/mcp.py` exposing `waiter_consult` and `waiter_consult_metrics` over stdio JSON-RPC, mirroring `neurons/mcp.py::McpServer` shape but holding an injected resolver (model-free core). Rationale: `neurons/mcp.py` wraps the generic neurons graph (Local/HttpBackend), not the waiter; the waiter has no MCP today. A dedicated thin module follows the existing registration/dispatch pattern without entangling the generic brain MCP.

## Protected tests — MUST stay green and UNEDITED-to-fit (review gates on this)

- `tests/test_learning_signals.py`, `tests/brain/test_phase2_use_cases.py`, `tests/test_safety.py`, `tests/test_allergy_greeting.py`, `tests/test_corroboration.py`, and all TrustBrain tests (`tests/brain/test_trust*.py`, `tests/server/test_trust*.py`).
  These use the GENERIC `restaurant.py` menu (La Neurona), not the Brunchit JSON, so the Deliverable-1 data change must not touch them. If any breaks, STOP and record it as a real conflict — do not edit it to fit.
- **Hero-metric provability:** `tests/test_waiter_consult.py::ConsultHeroMetricTest` must stay green (LLM/visit falls, HIT rate rises, `allergen_llm_calls()==0`, `visits_seen()==18`). This IS the pitch; review must confirm it passes untouched in substance.

## Order: Deliverable 1 (data) -> Deliverable 2 (consult over wire) -> Deliverable 3 (UI). Each is TDD-first.

---

- [ ] 1. (TDD) Update the Brunchit seed tests to expect exactly one gluten-free main before changing data.
      In `tests/brain/test_waiter_consult.py`: rewrite `test_no_main_is_gluten_free` into a test that asserts EXACTLY ONE main (`item:huevos-rotos`) is gluten-safe and every OTHER main is not; keep `test_shakshuka_and_tofu_scramble_are_not_gluten_free` as-is (still true); update `test_restaurant_serves_items` expected count 9 -> 10; add a `huevos-rotos` props/ingredient/GF assertion. In `tests/test_waiter_consult.py::AllergenVetoTest::test_gluten_vetoes_every_gluten_main_and_offers_a_safe_alternative`, update the comment/assertion so `safe_alternatives` now includes `item:huevos-rotos` (a real safe MAIN), while the 4 gluten mains are still vetoed.
      Files: `tests/brain/test_waiter_consult.py`, `tests/test_waiter_consult.py`
      Verify: `.venv/bin/python -m pytest tests/brain/test_waiter_consult.py tests/test_waiter_consult.py -q` — the updated tests FAIL (red) for the right reason (no such item yet).

- [ ] 2. Add the gluten-free main to the menu data and confirm the seed loader carries it.
      In `docs/brunchit-waiter-menu.json`: add ingredient `patata: []`; add item `huevos-rotos` (name "Huevos Rotos con Aguacate", category main, price_eur 12.50, ingredients [huevo, patata, aguacate, pimiento, aceite-oliva], direct_allergens [], aliases ["huevos rotos","huevos","rotos"]); add pairings `huevos-rotos: {zumo-green-detox: 0.8, cafe-con-leche: 0.6, agua-con-gas: 0.5}`. The loader `waiter_brain/brunchit_seed.py` needs no code change (it reads items/ingredients/pairings generically); confirm by test. Adjust the Scenario note in `docs/specs/waiter-brain.feature` (Scenario "A declared allergy deterministically vetoes unsafe dishes") so the "safe main" example cites Huevos Rotos con Aguacate rather than the gluten-bearing shakshuka/tofu.
      Files: `docs/brunchit-waiter-menu.json`, `docs/specs/waiter-brain.feature`
      Verify: `.venv/bin/python -m pytest tests/brain/test_waiter_consult.py tests/test_waiter_consult.py tests/test_safety.py -q` — all green, including the step-1 tests now passing and `ConsultHeroMetricTest` still green.

- [ ] 3. (TDD) Write failing HTTP endpoint tests for POST /consult and GET /consult/metrics with the counting fake resolver.
      New file `tests/server/test_consult.py` following `tests/test_server.py`'s `serve(... )` + background-thread pattern, but constructing the server with a Brunchit-seeded consult session and an injected `CountingLLM` (import the fake from `tests/test_waiter_consult.py` or a shared helper). Cover: staff-token auth (401/403 without token, 200 with); a HIT turn (allergen question or service flow) returns `outcome:"HIT"`, `llm_calls:0`, `vetoed`/`safe_alternatives` where relevant; a MISS turn returns `outcome:"MISS"`, `llm_calls:1`, a scoped `context_slice`; a live-state question returns `live_state_required:true`, `llm_calls:0`; GET `/consult/metrics` returns per-visit and aggregate fields (`total_llm_calls`, `hit_rate`, `avg_llm_calls_per_visit`, `visits_seen`, `allergen_llm_calls`).
      Files: `tests/server/test_consult.py`
      Verify: `.venv/bin/python -m pytest tests/server/test_consult.py -q` — tests FAIL (endpoint not implemented yet).

- [ ] 4. Implement POST /consult and GET /consult/metrics on the waiter HTTP server.
      In `waiter_brain/server.py`: extend `make_handler`/`serve` to accept an optional `consult` session and staff token; add `do_POST` route `POST /consult {visit_id?, message}` → open a visit when `visit_id` is absent, call `consult.handle(vid, message)`, return the `Consult` as JSON (`outcome, answer, reason, visit_id, llm_calls, context_slice, live_state_required, vetoed, safe_alternatives`); add `do_GET` route `GET /consult/metrics` → aggregate + per-visit metrics from the session's counters. Both gated by `staff.authorized`. In `main()`, build the session with `brunchit_consult(DOCS_MENU_PATH, resolver=<real-anthropic-resolver>)` where the resolver wraps `llm.make_client()` into the `{"question","context_slice"}`->answer callable (model id default `claude-haiku-5-5`, overridable). Do NOT modify `consult.py`/`waiter.py`.
      Files: `waiter_brain/server.py`
      Verify: `.venv/bin/python -m pytest tests/server/test_consult.py tests/test_server.py -q` — all green (new endpoint tests pass, existing server tests unaffected).

- [ ] 5. (TDD) Write failing MCP tests for `waiter_consult` and `waiter_consult_metrics`.
      New file `tests/server/test_waiter_mcp.py` following `tests/server/test_mcp.py`'s JSON-RPC drive pattern (initialize, tools/list, tools/call) against the new waiter MCP server built with a Brunchit session + `CountingLLM`. Assert `tools/list` includes both tools with input schemas; `tools/call waiter_consult {message}` returns the Consult JSON (HIT 0 LLM / MISS 1 LLM); `waiter_consult_metrics` returns aggregate metrics; an allergen turn is a HIT with 0 LLM.
      Files: `tests/server/test_waiter_mcp.py`
      Verify: `.venv/bin/python -m pytest tests/server/test_waiter_mcp.py -q` — tests FAIL (module not implemented).

- [ ] 6. Implement the waiter MCP surface exposing the consult operation.
      New file `waiter_brain/mcp.py`: a minimal JSON-RPC 2.0 stdio server mirroring `neurons/mcp.py::McpServer` (initialize/ping/tools/list/tools/call), holding an injected `ConsultSession` (resolver injected by the host; model-free core). Register `waiter_consult` (args: `{visit_id?, message}`) and `waiter_consult_metrics` (no args). A `main()` builds a Brunchit session with the real Anthropic resolver, matching `neurons/mcp.py::main`'s arg/flow conventions.
      Files: `waiter_brain/mcp.py`
      Verify: `.venv/bin/python -m pytest tests/server/test_waiter_mcp.py -q` — all green.

- [ ] 7. Full Python suite regression gate after Deliverables 1-2.
      Files: none (verification only).
      Verify: `.venv/bin/python -m pytest tests/ -q` with `>=300s` timeout — report before (821) and after counts; all green; the five named mechanics tests and all TrustBrain tests unchanged and passing.

- [ ] 8. Rewire the demo backend onto the waiter consult endpoint.
      In `apps/demo/`: add `waiter-client.mjs` (thin fetch wrapper for the waiter server: `POST /consult`, `GET /consult/metrics`, staff bearer token). Spawn a `waiter_brain.server` process pre-seeded from the Brunchit menu with a staff token (either extend `apps/console/demo-runtime.mjs` to run `waiter_brain.server` for the `waiter-demo` brain, or add a focused spawner in the demo). Replace the TrustBrain chat path in `apps/demo/server.mjs`: `POST /api/chat {message, visit_id?}` now calls the waiter `/consult` and returns `{reply, outcome, llm_calls, reason, vetoed, safe_alternatives, visit_id}`; add `GET /api/metrics` proxying `/consult/metrics`; keep Mongo brain-config read working (model id / key override, graceful when Mongo absent). Implement the real-vs-fake resolver fallback and logging on the server side (see decisions). Keep the Brain Setup panel seeding from the Brunchit menu, not `DEMO_SEED`; boot already seeded with Brunchit Chueca.
      Files: `apps/demo/server.mjs`, `apps/demo/waiter-client.mjs` (new), `apps/console/demo-runtime.mjs` (if extended), `apps/demo/seed-data.mjs` (Brunchit seed path)
      Verify: `cd apps/demo && npm install && DEMO_PORT=5174 npm start` boots and prints `{"listening":...}`; `curl -s localhost:5174/api/chat -d '{"message":"Soy celiaco, que plato principal puedo tomar?"}'` returns a HIT with a safe main and `llm_calls:0`.

- [ ] 9. Rewire the demo UI: HIT/MISS badges, live metrics panel, and a "run a shift" control.
      In `apps/demo/public/{index.html,app.js,style.css}` (vanilla JS/HTML/CSS, match existing style): each chat reply shows a badge — HIT (🧠 Brain, 0 LLM) vs MISS (🤖 LLM, +1); replace the trust feed with a live metrics panel showing LLM calls per visit and running HIT rate (poll `GET /api/metrics`); add a "Run a shift" button (or step-through) that drives several scripted guest visits through `/api/chat` so the LLM-per-visit trend visibly falls to zero on repeats; declaring an allergy visibly vetoes unsafe dishes (0 LLM) and surfaces the safe main. Update the stats bar labels to the consult story.
      Files: `apps/demo/public/index.html`, `apps/demo/public/app.js`, `apps/demo/public/style.css`
      Verify: with the demo running, smoke-test end to end against a running waiter server + real model: a repeated common question flips MISS->HIT, the metrics panel trends LLM/visit toward 0, an allergy declaration vetoes unsafe dishes and offers Huevos Rotos. If the live model is unavailable, confirm the counting fallback still renders the HIT/MISS/metrics story and logs the fallback reason.

- [ ] 10. Final verification and summary (Deliverable 4 — also enforced by the convergence/review tail).
      Full suite green from worktree root (`.venv/bin/python -m pytest tests/ -q`, `>=300s`), report before/after counts, no regressions, five named mechanics + TrustBrain tests green and unedited-to-fit. Demo boots seeded with Brunchit and the HIT/MISS + falling-LLM story is visible (use `DEMO_PORT` if 5174 is occupied by a user process; never kill user processes). Write the summary to `.agents/tasks/waiter-mvp-2026-10-28/MVP.md` capturing the default decisions above and before/after metrics.
      Files: `.agents/tasks/waiter-mvp-2026-10-28/MVP.md`
      Verify: `.venv/bin/python -m pytest tests/ -q` green; `MVP.md` exists with before/after test counts and the demo story.
```
```

## Gaps / assumptions

- The repo venv is at the PARENT root, not inside the worktree; the plan uses its absolute path. If a worktree-local `.venv` is expected, create it from `requirements.txt` first.
- `neurons/mcp.py` is the generic-brain MCP; the waiter has no MCP surface, so a new `waiter_brain/mcp.py` is the least-entangling way to meet "add an MCP tool ... otherwise wire through the same backend".
- The demo currently spawns `neurons.server`; the consult story needs a `waiter_brain.server`. The plan spawns the waiter server for the demo rather than bending the generic brain to serve `/consult`.
