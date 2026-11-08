# Virtual Waiter consult layer: deterministic HIT/MISS with falling LLM usage

The change adds the "consult -> serve -> learn" layer that is the product pitch: a Brunchit-seeded Waiter answers each customer turn deterministically when it can (allergen veto, menu fact, scripted flow prompt, or a learned pairing above a confidence line) for zero LLM calls, and only MISSes to a host-injected resolver when it has no grounded answer. Resolved MISSes are recorded as structured episodic evidence that feeds the existing consolidation/reinforcement, so a repeated pattern becomes a HIT on later visits and per-visit LLM usage trends down while allergen safety stays deterministic from visit one. The work is three new feature commits on top of `main` (FEAT-001 seed loader, FEAT-002 consult model + hero metric, FEAT-003 the remaining contract groups), test-first, adding only new files. All six contract scenario groups are bound to existing tested mechanics against the Brunchit seed.

Watch for: a contract-vs-seed-data mismatch on the gluten-free main (confirmed) — the feature file says a gluten-free main "may be offered" but no main in `docs/brunchit-waiter-menu.json` is gluten-free, so the implementation honestly falls back to offering safe drinks. This is a product/data decision the coder deliberately escalated rather than altering safety-critical allergen data, and it does not weaken the safety guarantee.

**Verdict**: APPROVED

## High-level view

The seed loader (`brunchit_seed.py`) mirrors `restaurant.py`'s FACT node/edge shapes exactly, so `safety`, `recommender`, `consolidation` and the stage helpers run against the Brunchit graph unchanged. No existing source file was touched; the loader pins the restaurant node to `KNOWLEDGE_VERSION` so the Waiter's own `seed()` becomes a no-op and the Brunchit menu is not overwritten — a clean seam that avoids editing `waiter.py`/`restaurant.py`.

The consult layer classifies each turn from its understood intent: safety intents are always HITs served from the FACT-only allergen guard (0 LLM, by construction `allergen_llm_calls()` stays 0); flow/menu intents are HITs; a dish+drink "describe" turn is a pairing question that HITs once FACT+LEARNED weight crosses `CONFIDENCE = 1.0` and otherwise MISSes while recording a learnable pairing; everything ungrounded MISSes to the resolver. The hero metric is driven by that last loop: a cold pairing MISSes once (one LLM call), consolidation learns it on close, and the identical later turn is a 0-LLM HIT.

Live-state questions ("is my order ready?") are detected before intent routing and always MISS with `live_state_required=True`, never calling the resolver and never served from stored neurons — a structural hand-off, so recurrence never turns them into a cached HIT. Re-seeding updates changed FACT props in place, refreshes FACT pairing priors only (LEARNED edges preserved for surviving dishes), and retires removed dishes (delete when no episodic history, otherwise unlink-and-flag to respect episodic memory and protected allergen relations).

The one open item is the gluten-free-main contract gap: safety is never compromised (every gluten-bearing main is correctly vetoed), but the "offer a safe main" leg of the contract can only be satisfied with a drink given the current seed. This is flagged for a restaurant/product decision, not patched in the diff.

<details>
<summary>Issues (1)</summary>

1. **Gluten-free main is unsatisfiable in the seed (confirmed)** — the feature contract's Group 1 names "Shakshuka"/"Tofu Scramble" as gluten-free mains that may be offered, but all four mains in `docs/brunchit-waiter-menu.json` carry a gluten bread, so no gluten-free main exists; the implementation correctly vetoes them and falls back to safe drinks. Decide at the product level whether the menu should include a gluten-free main (a safety-critical seed-data change) or the contract prose should be corrected; do not change allergen data without restaurant sign-off.

</details>

<details>
<summary>Details</summary>

### Seed loader reuses the restaurant.py contract instead of a parallel one

`brunchit_seed.seed_from_json` emits the same node types (restaurant/allergen/ingredient/item/stage/table) and relations (serves/contains/has_allergen/pairs_with/next/has_table) as `restaurant.seed`, maps `price_eur -> price` and `kind: null -> None`, skips `_comment` pairing keys, and reuses `restaurant._seed_tables`. Idempotency follows the same discipline as `restaurant.seed` via a `SEED_VERSION` guard. Because the loader pins `restaurant:main` to `restaurant.KNOWLEDGE_VERSION` in `brunchit_consult`, the Waiter constructor's own `seed(graph)` no-ops and does not clobber the Brunchit menu — the reason no change to `waiter.py`/`restaurant.py` was needed.

### Allergen decisions are a HIT by construction, so allergen LLM calls are structurally zero

`_classify_allergen` runs for the safety-intent set and builds `vetoed` from `safety.conflicts` (allergen -> source ingredients) and `safe_alternatives` from `recommender.rank` filtered by declared allergies. The resolver is never on this path, so `allergen_llm_calls()` cannot be incremented for a safety decision — this is what underwrites the contract's "no allergen decision ever required an LLM call" claim across the whole shift, not just a per-visit assertion. The hero-metric test checks both the per-turn count and the aggregate.

The gluten case exposes the seed gap: every main carries a gluten bread (`pan-challah`, `pan-masa-madre`, `pan-aceituna-kalamata`), so the four mains are all vetoed for a celiac guest and `safe_alternatives` falls back to safe drinks (`rank(..., "drink", ...)`) when the asked-for category yields nothing safe. The fallback is the honest behavior — it offers what the table can actually be served rather than inventing a safe main — but it means the contract's "a gluten-free-safe main may be offered" leg is met with a drink, not a main. Confirmed against `docs/brunchit-waiter-menu.json`.

### The MISS -> learn -> HIT loop is what makes LLM usage fall

On a cold pairing question `_classify_describe` returns a MISS tagged `cold-pairing` with a `learn_pairing` payload; `handle` resolves it through the host and calls `_record_pairing`, which writes a PENDING episodic `recommendation` node mirroring `Waiter._suggest_item` (never storing the resolver's text as a trusted answer). When the guest then orders that drink the Waiter flips it to ACCEPTED and `consolidation.consolidate` on close reinforces `main -pairs_with-> drink`. Once FACT prior + LEARNED weight reaches `CONFIDENCE = 1.0` (aligned to the graph's long-term threshold), the identical later turn is a `learned-pairing` HIT at 0 LLM. The hero-metric test demonstrates the trend strictly (avg LLM/visit down, HIT rate up) with a single LLM call across the whole 18-visit shift, and the dedicated MISS->HIT test shows the same pairing costing 1 call then 0.

### Live-state is a structural hand-off, not an LLM guess

`_is_live_state` matches English/Spanish order-status phrases against `nlu.normalize(text)` before intent routing. A match returns a MISS with `live_state_required=True`, `answer=None`, `llm_calls=0`, and does not let the Waiter act on the turn (which would advance the stage) nor call the resolver. Because the classification is independent of learning, recurrence never converts it to a HIT — the contract's "never serves a previously-learned answer to this time-sensitive question" is satisfied by construction, and the test drives it across six visits to prove it. The zero LLM cost here is consistent with the contract, which only requires that the Brain signal the host needs live state, not that it spend a generation.

### Re-seed preserves learned knowledge and retires removals safely

`reseed_from_json` updates changed FACT props in place via `set_props` (a changed price surfaces immediately through the `menu-fact` price HIT), refreshes FACT pairing priors only, and leaves LEARNED edges intact so guest-taught pairings for surviving dishes are preserved (the test asserts equality to 6 places). Removed dishes go through `_retire_item`: delete with cascade when there is no episodic history, otherwise unlink the `serves` edge and flag `retired=True` so episodic memory and the FACT-referenced-by-EPISODIC protection are respected. `delete_node` still enforces `ProtectedError`, so protected allergen relations are never undone.

### Scope and test coverage

The diff is six new files: two input docs, `waiter_brain/brunchit_seed.py`, `waiter_brain/consult.py`, and two test files (`tests/brain/test_waiter_consult.py` loader unit tests, `tests/test_waiter_consult.py` the six contract groups). No existing source file is modified, and none of the five named mechanics tests (`test_learning_signals`, `brain/test_phase2_use_cases`, `test_safety`, `test_allergy_greeting`, `test_corroboration`) appear in the diff — confirmed by `git diff --name-only`, so they are unchanged. The core imports no model SDK; the resolver is an injected callable and the tests use a counting fake that raises on an unscripted prompt, so no real model is ever called.

Recorded verification evidence (FEAT findings, not re-run here): baseline 782 passed -> FEAT-001 802 -> FEAT-002 810 -> FEAT-003 821 passed, 777 subtests, in ~150s, with the five named mechanics modules reported green (54 passed/4 subtests). The only non-pass noted in evidence was `tests/test_privacy.py::MaskTest::test_time_grows_linearly_with_length`, a wall-clock benchmark unrelated to this change that passes in isolation. The evidence is specific (command, before/after counts, named-test status) and the diff scope corroborates it, so no suite re-run was warranted.

</details>

<details>
<summary>File map</summary>

- `docs/specs/waiter-brain.feature` — the BDD contract (copied into the worktree).
- `docs/brunchit-waiter-menu.json` — the single-restaurant seed (copied into the worktree).
- `waiter_brain/brunchit_seed.py` — deterministic seed loader + re-seed/retire path, std-lib only.
- `waiter_brain/consult.py` — the consult layer: `Consult` dataclass, `ConsultSession`, HIT/MISS taxonomy, counters.
- `tests/brain/test_waiter_consult.py` — loader unit tests (shapes + allergen determinism).
- `tests/test_waiter_consult.py` — the six contract groups (allergen veto, hero metric, learned pairing, live state, re-seed).

Full diff: `git diff af05922~1..HEAD` in the worktree at `.worktrees/waiter-consult`.

</details>
