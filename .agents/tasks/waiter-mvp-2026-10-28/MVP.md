# Virtual Waiter MVP — Final Summary

Date: 2026-10-31
Feature branch: `feat/waiter-mvp` → merged (fast-forward) into base `feat/live-brain-observability`
Verdict: **APPROVED** (`.agents/tasks/waiter-mvp-2026-10-28/verdict.json`)

## What the MVP is

A Brain-as-a-service "virtual waiter" that answers guest questions from a seeded
Brunchit Chueca menu. Each turn is either a **HIT** (answered from the Brain's learned
neurons, **0 LLM calls**) or a **MISS** (the Brain doesn't know it yet, so it pays
**+1 LLM call** and learns). The demo surfaces the HIT/MISS badges plus a live metrics
panel whose LLM-calls-per-visit trend falls as the Brain learns — the payable story of
"intelligence that drives LLM cost down over repeated interactions."

## Merge result

- Base branch advanced by one commit while the feature was being built
  (`a2ed26a fix(security): bump body-parser to 2.4.0 — GHSA-27r3-jxmh-p828 DoS`).
- Resolved by **rebasing** the 3 feature commits onto base (clean, no conflicts), then
  a **`--ff-only`** merge. No merge commit, no force, not pushed.
- Resulting base HEAD: **`3b1f7aa`** (`feat/live-brain-observability` == `feat/waiter-mvp`).
  History below HEAD: FEAT-003 → FEAT-002 → FEAT-001 → the body-parser security bump.
- No byte-identical untracked doc copies needed removing: the branch's new tracked
  files live under `apps/`, `tests/`, `waiter_brain/` and none were present in the main
  working tree, so nothing blocked the fast-forward.

## Test counts (full Python suite)

- Baseline: **821 passed**
- After (worktree root, parent-root venv, `pytest tests/ -q`): **842 passed** (+ 777
  subtests), run both pre-rebase and post-rebase with identical results.
- Delta: **+21 tests, zero regressions.**
- The five named mechanics tests (`tests/test_safety.py`, `tests/test_learning_signals.py`,
  `tests/brain/test_phase2_use_cases.py`, `tests/test_allergy_greeting.py`,
  `tests/test_corroboration.py`) and all TrustBrain tests
  (`tests/brain/test_trust.py`, `tests/brain/test_trust_boundaries.py`,
  `tests/server/test_trust.py`) are green and confirmed **not edited to force a pass**
  (empty diff vs base). The only test edits on the branch strengthen assertions per the
  FEAT-001 spec and add new consult/MCP tests.

## Sensible-default decisions

### 1. Gluten-free main (FEAT-001)
- **Dish:** `huevos-rotos` — "Huevos Rotos con Aguacate", a `main`, 12.50 EUR.
- **Description:** huevos camperos rotos sobre patata panadera con aguacate, pimiento
  asado y aceite de oliva virgen extra.
- **Ingredients:** huevo, patata, aguacate, pimiento, aceite-oliva.
- **Allergens:** honest `egg` only (via the `huevo` ingredient). **No bread, no
  gluten** — a genuinely celiac-safe main, so a celiac guest is offered it as a real
  safe MAIN resolved with **0 LLM**. `restaurant.py` was left untouched.
- **Pairings (seed priors):** zumo-green-detox (0.8), cafe-con-leche (0.6),
  agua-con-gas (0.5). The learned layer reinforces `pairs_with` on top of these from
  real visits.

### 2. `/consult` + `/consult/metrics` auth
- The consult edge uses its **own dedicated, scoped bearer token** (`--consult-token`
  / `WAITER_CONSULT_TOKEN`), **separate from the staff and admin tokens.**
- Rationale (OWASP-justified): consult is the Brain-as-a-service integration surface.
  Reusing the kitchen (staff) or admin credential would let one role open another's
  routes and destroy attribution. This is a deliberate, stronger deviation from the
  gate's literal "staff-token" wording.
- Response scheme matches the server's other channels: **403** when the consult token
  is unset (edge disabled), **401** when the `Authorization: Bearer <token>` header is
  missing or wrong. Constant-time comparison (`secrets.compare_digest`).
- Enforced only at the wire edges (`server.py` HTTP routes, `waiter_brain/mcp.py` MCP
  tools) via shared `consult_api` helpers; `consult.py`/`waiter.py` stay model-free and
  unmodified.

### 3. Real-vs-fake LLM fallback (MISS resolution)
- `make_consult_resolver(model)` **prefers the real Anthropic model** (default model id
  `claude-haiku-5-5`, overridable via `--consult-model` / `WAITER_CONSULT_MODEL`).
- On **any** failure (missing key, quota, network, SDK import) it logs exactly one line
  — `[consult] live model unavailable, using counting fallback: <reason>` — flips to a
  degraded state, and resolves the MISS with a **deterministic, model-free counting
  fallback** that answers only from the compressed menu context slice (naming the dish
  and its known allergens so the reply stays grounded).
- Either way the turn still counts as a **MISS (+1 LLM)** from the metrics' point of
  view: only the resolution *source* changes, so the HIT/MISS/falling-LLM story keeps
  rendering with or without live credentials. The Anthropic client is built lazily on
  the first MISS, so missing credentials surface as a caught resolver failure rather
  than a startup crash.

## Demo run command

```bash
cd apps/demo
npm start                      # serves on http://127.0.0.1:5174 by default
# or, if 5174 is held by another process:
DEMO_PORT=5175 npm start
```

The server prints `{"listening":"http://127.0.0.1:<port>"}` once ready, boots a
Brunchit-seeded `python -m waiter_brain.server` (consult edge enabled, `--nlu rules`,
ephemeral brain dir), and the UI renders the Brain Setup panel from the real Brunchit
menu, the HIT/MISS badges, and the falling-LLM metrics panel.

### Boot verification (this run, DEMO_PORT=5175)
- Menu seeded: "Brunchit Chueca", 10 items.
- Allergen question "Do you have a gluten-free main?" → **HIT, 0 LLM** across repeat
  turns and a fresh visit (Brain-grounded safe answer).
- Off-menu question (wifi/parking) → **MISS, +1 LLM, reason `ungrounded`**, resolved by
  the real model (no fallback log emitted, so the live branch was exercised; the
  counting-fallback branch was verified during review).
- Metrics after the mix: `total_llm_calls=1`, `hit_rate=0.75`, `avg_llm_calls_per_visit≈0.33`
  — the falling-LLM trend is live.
