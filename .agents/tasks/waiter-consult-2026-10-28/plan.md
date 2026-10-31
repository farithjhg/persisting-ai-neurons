# Implementation Plan — Virtual Waiter Brain "consult → serve → learn" (TDD)

Worktree: `/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.worktrees/waiter-consult` (branch `feat/waiter-consult`).
Python: `/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.venv/bin/python` (has pytest). Run pytest with cwd = worktree root.

## 0. BLOCKER discovered during exploration — the two input files are NOT in the worktree

The task states the BDD contract and the seed "already exist on disk, inside the worktree." They do **not**. They exist only in the **main workspace**, uncommitted to `feat/waiter-consult`:

- `docs/specs/waiter-brain.feature` — absent in worktree; present at `/Volumes/SSD_FARITH/.../persisting-ai-neurons/docs/specs/waiter-brain.feature`.
- `docs/brunchit-waiter-menu.json` — absent in worktree; present at `/Volumes/SSD_FARITH/.../persisting-ai-neurons/docs/brunchit-waiter-menu.json`. (The worktree only has `docs/brunchit-knowledge.json`, a different, multi-restaurant file — do NOT use it.)

The contents of both are known (read during planning and reproduced faithfully in the FEAT steps). **The very first implementation action is to copy both files into the worktree** at the same relative paths, then commit them, so seeding and the feature reference resolve. Everything else depends on this.

## Architecture decisions (made during exploration, grounded in code)

1. **Consult layer wraps `waiter_brain.Waiter`, not `neurons.EpisodeBrain`.** The contract's Background and every scenario are written in Waiter terms (seat a group at a table, declare an allergy in the ALLERGIES stage, order a dish, accept/decline a suggested drink, close on pay → consolidation). These map directly onto the tested Waiter mechanics (`waiter_brain/consolidation.py`, `waiter_brain/recommender.py:rank`, `waiter_brain/safety.py:conflicts/is_safe`, `neurons/graph.py:reinforce`/`effective_weight`). `EpisodeBrain` is a parallel generic constraint engine used only by `tests/brain/test_phase2_use_cases.py`; we bind to its existing tests, we do not route the waiter through it. Rationale: reuse the mechanics the task says to reuse; avoid reinventing the allergen/pairing/decay machinery that is already proven.

2. **The LLM is a host-injected callable; the Brain never calls a model.** The existing seam is `Waiter(graph, understander=...)` (see `waiter_brain/nlu.py` `Understander` and `waiter_brain/llm.py`). The consult layer keeps the core stdlib-only and model-free: the "LLM" for a MISS is a callable passed in by the host and, in tests, a counting fake (mirrors `ScriptedClaude` in `tests/test_corroboration.py`, which raises for unscripted input). The consult layer is new code in `waiter_brain/`, standard-library only (no new runtime deps; `requirements.txt` stays unchanged).

3. **New seed loader mirrors `waiter_brain/restaurant.py` node/edge shapes exactly** (see §Seed loader). It does not invent a schema; it emits the same `restaurant`/`allergen`/`ingredient`/`item`/`stage`/`table` nodes and `serves`/`contains`/`has_allergen`/`pairs_with`/`next`/`has_table` edges in the FACT layer, so `safety.py`, `recommender.py`, `consolidation.py` and the stage helpers all work against it unchanged.

4. **Consult result model is a new dataclass** with an explicit HIT/MISS outcome and a per-visit + aggregate LLM-call counter (see §Consult result model). A resolved MISS is fed back as a *learnable* pairing/fact through the existing `consolidation`/`reinforce` discipline (actions-not-words, governed decay), never stored as a blindly trusted string.

## The six scenario groups → exact mechanic binding

Source of truth: `docs/specs/waiter-brain.feature` (copy into worktree first). Each group below names the existing module/function it binds to, or the specific new code it needs.

- **Group 1 — Allergen veto is deterministic, 0 LLM calls** (feature scenarios: "A declared allergy deterministically vetoes unsafe dishes…", "A direct-allergen drink is vetoed…").
  Binds to: `waiter_brain/safety.py:conflicts`/`is_safe`/`allergens_of` (FACT-only traversal `item -contains-> ingredient -has_allergen-> allergen` and `item -has_allergen-> allergen`) and `waiter_brain/recommender.py:rank` (filters unsafe candidates). Declaration path: `Waiter._declare` / `_on_declare_allergy`. The consult layer classifies an allergen decision as a HIT with `llm_calls == 0` and records the allergen path as the veto reason. New code: only the consult wrapper's "is this an allergen decision" tagging; the veto itself is existing. Proven analogue: `tests/test_safety.py`, `tests/brain/test_phase2_use_cases.py` (path-absent constraint).

- **Group 2 — Cold Brain pays LLM for the novel; the flow is deterministic** ("The first visit pays LLM cost for a genuinely novel free-text question", "Walking the service flow does not itself require the LLM").
  Binds to: service flow is FACT procedural knowledge — `restaurant.py:stage_order`/`stage_for_category`/`stage_prompt` and the `stage`/`next` nodes/edges the seed loader emits; advancing is `Waiter._advance_after`/`_on_skip`. A novel free-text question with no grounded neuron → consult returns MISS + compressed context slice; host resolves via the injected callable (counter +1). New code: the MISS detection + context-slice builder in the consult layer.

- **Group 3 — Pairings learned from actions, then served as HITs** ("A pairing confirmed by many groups becomes a deterministic suggestion", "Learning follows actions, not words", "A confirmed pairing survives a quiet period; a one-off fades").
  Binds to: `waiter_brain/consolidation.py:consolidate` (ACCEPTED/REJECTED/CO_ORDERED deltas; the "declined in words, ordered anyway ⇒ accepted" rule already lives here), `neurons/graph.py:reinforce` (evidence counting per direction), `effective_weight` (half-life decay + long-term floor `LONG_TERM_AT`/`LONG_TERM_SHARE`/`LONG_TERM_EPISODES`), `waiter_brain/orchestrator.py:Orchestrator.cycle` (prune). Served suggestion: `recommender.py:rank` (prior + learned). Reuse the exact patterns in `tests/test_learning_signals.py` (`LearningFromActionsTest`, `LongTermMemoryTest`). Above-threshold learned pairing → consult HIT, 0 LLM. New code: a confidence-threshold check that decides a learned pairing is strong enough to serve as a deterministic HIT.

- **Group 4 — Hero metric: LLM calls per visit fall across a repeated shift** ("LLM calls per visit trend down as the shift repeats the same flow").
  Binds to: everything above plus the per-visit/aggregate counter. A simulated shift replays the three documented patterns; early visits MISS (counter +1) and the resolution is consolidated as a learnable pairing/fact; later visits HIT the learned pairing (0 LLM). New code: the shift simulation helper (test-side) and the aggregate-counter API. This scenario IS the product claim.

- **Group 5 — Live/per-visit state is never a stale HIT** ("Per-visit kitchen state always MISSes to the host").
  Binds to: `Waiter.tickets`/`move_ticket`/`course_finished_at`/`awaiting_kitchen` are per-visit EPISODIC state, never LEARNED. New code: the consult layer classifies time-sensitive "is my order ready?" intents as *always MISS → host live-state*, never served from learned/stored neurons, independent of any prior learning.

- **Group 6 — Re-seed invalidation** ("Re-seeding an updated menu retires superseded facts").
  Binds to: `restaurant.py:seed`/`_upgrade` idempotent-reseed pattern and `KNOWLEDGE_VERSION`; FACT props update via `graph.set_props`; removed-dish handling via `graph.delete_node`/retire; learned `pairs_with` edges on surviving dishes persist because they are LEARNED-layer and keyed by item id. New code: a re-seed path on the new loader that updates changed FACT props (e.g. price) deterministically, preserves LEARNED edges for surviving items, and makes removed items stop producing HITs.

## Seed loader (new code)

- Location: `waiter_brain/brunchit_seed.py` (new module), standard-library only.
- Public signature: `seed_from_json(graph, path_or_dict, *, restaurant_id="restaurant:main") -> bool` (returns True on first seed / upgrade, mirroring `restaurant.seed`). Accept either a filesystem path or an already-parsed dict so tests can pass a dict.
- It MUST emit the SAME shapes as `restaurant.py:seed`:
  - `restaurant:main` node, type `restaurant`, FACT, props `name`, `version`.
  - `allergen:<key>` nodes, type `allergen`, FACT, props `name`, `aliases` (list), `label` (from `allergy_labels`, default = name).
  - `ingredient:<name>` nodes, type `ingredient`, FACT; edge `ingredient -has_allergen-> allergen:<a>` FACT for each listed allergen.
  - `item:<key>` nodes, type `item`, FACT, props `name`, `category`, `kind`, `price` (number; from JSON `price_eur`), `description`, `aliases`; edges `restaurant:main -serves-> item`, `item -contains-> ingredient:<ing>`, `item -has_allergen-> allergen:<a>` (direct).
  - `pairs_with` FACT edges `item:<dish> -pairs_with-> item:<drink>` with `weight` from the JSON `pairings` strengths (skip the `_comment` key).
  - `stage:<NAME>` nodes, type `stage`, FACT, props `name`, `category`, `prompt`, `order`; `stage -next-> stage` FACT edges in `service_flow` order.
  - Tables: reuse `restaurant._seed_tables(graph)` (or replicate its `table:<n>` node + `has_table` edge + `secrets.token_urlsafe` token) so `scan`/`qr_payload`/`table_by_number` keep working.
- Must set `graph.protected_types={'allergen'}` / `graph.protected_relations={'has_allergen'}` compatibility (the `Waiter.__init__` already sets these; the loader must not undo them).
- JSON→graph field mapping notes: `price_eur` → `price`; `kind: null` → `None`; `allergy_labels` → node `label`; ignore keys beginning `_comment`.

## Consult result model (new code)

- Location: `waiter_brain/consult.py` (new module), standard-library only.
- `@dataclass Consult`: fields `outcome` ("HIT" | "MISS"), `answer` (str | None, set on HIT), `reason` (str, e.g. the allergen path on a veto HIT), `context_slice` (dict | None, set on MISS), `llm_calls` (int, 0 for HIT, 1 for a resolved MISS), `visit_id` (str), `live_state_required` (bool, True for group-5 time-sensitive questions).
- Compressed context slice (MISS): a dict containing ONLY the relevant neurons — the dish(es) named (`item` props + its `contains`/ingredient allergens via `safety.allergens_of`), the current stage/prompt, and the table's declared allergies — NOT the whole menu. Shape documented in the module docstring so the host/LLM contract is explicit.
- Counter API:
  - Per visit: `ConsultSession`/wrapper keeps `llm_calls_for(visit_id) -> int` and increments on each MISS resolution.
  - Aggregate: `total_llm_calls()`, `visits_seen()`, `hit_rate()` (HITs / total consults), and `avg_llm_calls_per_visit(visit_ids) -> float` so a test can compare early vs later groups.
- A resolved MISS becomes learnable: after the host returns an answer, the consult layer records it as episodic evidence that feeds `consolidation.consolidate` / `graph.reinforce` on visit close (actions-not-words, governed decay) — it is NOT stored as a trusted answer string that short-circuits future safety or live-state checks.

## Counting-fake-LLM design (test-side)

- A callable `CountingLLM` in `tests/` (e.g. a small helper in the new test module or extended into `tests/helpers.py`): `__call__(context_slice) -> canned_answer` increments an internal counter each call. It never hits the network. It mirrors the existing `ScriptedClaude` pattern in `tests/test_corroboration.py` (scripted answers; raises/È counted for anything novel) but as the host-side resolver, not the NLU understander.
- Injected via the host seam (the consult wrapper takes `resolve=CountingLLM()`), keeping `Waiter`/core model-free. Tests assert on the counter, never on a real model.

## TDD order (red → green → refactor)

Write the test first, watch it fail (red), implement minimally, watch it pass (green), refactor. All new tests live in `tests/test_waiter_consult.py` (waiter integration tier; uses `BrainTestCase`/`memory_waiter`/`Clock` from `tests/helpers.py`). Pure-core seed-loader unit checks may go in `tests/brain/test_waiter_consult.py` if they need no Waiter.

Phase A (build first — riskiest/pitch-defining):
1. Seed loader (`waiter_brain/brunchit_seed.py`). Verify: `.venv/bin/python -m pytest tests/brain/test_waiter_consult.py -q` — loader unit tests pass (node/edge shapes match `restaurant.py`; a `Waiter` built on the Brunchit graph answers an allergen query via `safety.conflicts`).
2. Consult model + counting fake + **Group 4 (hero metric)** and **Group 2 (cold MISS pays, flow walk is 0 LLM)**.
   Group-4 key assertions (test `tests/test_waiter_consult.py`):
   - `avg_llm_calls_per_visit(later_groups) < avg_llm_calls_per_visit(early_groups)` (strictly lower) on the three repeated patterns.
   - `hit_rate(later_groups) > hit_rate(early_groups)` (strictly higher).
   - Across EVERY visit, the count of allergen decisions resolved by an LLM call is exactly 0.
   Group-2 key assertions: a genuinely novel free-text question → `outcome == "MISS"`, a context slice scoped to the named dish, `llm_calls > 0` for that visit; walking GREETING→ALLERGIES→DRINKS→MAINS→DESSERT→BILL→PAID and asking each scripted prompt → `llm_calls == 0`.

Phase B (bind the rest):
3. **Group 1** — allergen veto deterministic, 0 LLM, against the Brunchit seed (gluten vetoes Croque Madame / Avo Toast; Shakshuka/Tofu Scramble offerable; dairy vetoes Café con Leche; Flat White Avena & Agua con Gas offerable). Assert veto reason cites the allergen path and `llm_calls == 0`.
4. **Group 3** — 20 groups order Avo Toast + take Green Detox ⇒ learned `pairs_with` weight rises above seed prior and becomes the deterministic top suggestion at 0 LLM; "declined in words, ordered anyway" is credited (reuse `LearningFromActionsTest`); confirmed pairing survives a quiet year above the floor, a one-off is pruned (reuse `LongTermMemoryTest` + `Orchestrator.cycle`).
5. **Group 5** — "¿está lista mi comida?" always `outcome == "MISS"` with `live_state_required == True`, never served from learned/stored neurons even after repetition.
6. **Group 6** — re-seed with a changed price ⇒ dish price question reflects new price deterministically; LEARNED pairings on surviving dishes preserved; removed dish stops producing HITs.

## No-regression gate and test-audit obligation

- Baseline recorded during planning: **782 tests passed, 777 subtests passed in ~154s** (`.venv/bin/python -m pytest tests/ -q`). The full suite takes ~2.5 min (server/packaging/fault tests dominate), so **run it with a timeout ≥ 300s** — a 120s timeout will falsely appear to hang.
- After implementation, re-run the full suite from the worktree root and report before/after counts. New tests increase the total; **no existing test may change from pass to fail.**
- Test-audit obligation: `tests/test_learning_signals.py`, `tests/brain/test_phase2_use_cases.py`, `tests/test_safety.py` (plus `tests/test_allergy_greeting.py`, `tests/test_corroboration.py`) MUST pass **unchanged**. If any of them breaks, **STOP and report** — do not edit it to fit; a break signals a real behavioural conflict the product owner must decide. Do **not** touch the TrustBrain customer-authored-keys tests (`tests/brain/test_trust*.py`) — out of scope.
- Core stays standard-library-only and model-free; `requirements.txt` and `pyproject.toml` dependencies unchanged.

## Out of scope (do not build)

Rewiring `apps/demo` frontend/UI; MCP exposure of the consult result; the e-commerce use case; real-LLM integration. Any `apps/demo` seam must stay minimal and behind the Python capability.
