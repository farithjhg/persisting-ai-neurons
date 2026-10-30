# Implementation Plan: Memory Governance Hardening

## Overview

Harden memory governance for the waiter brain through light, tested mechanism additions plus documentation. This is not a rewrite: existing behaviour and public contracts are preserved and the implementation uses the Python standard library only. Work proceeds in this order: add the `Consistency_Guard` and wire it into `consolidate()` with unit and property tests; centralize the learned-memory tunables on `Policy` with commented fields and wire `half_life_days` through brain construction; author the two design documents (`docs/THREAT_MODEL.md`, `docs/MEMORY_THRESHOLDS.md`); add README pointers; and finish by running the full existing test suite as the regression gate.

## Tasks

- [ ] 1. Add the Consistency_Guard to the consolidation path
  - [ ] 1.1 Define the `Lesson` structure and pure guard predicate in `waiter_brain/consolidation.py`
    - Add a `Lesson = namedtuple("Lesson", "src rel dst delta")` and `SAFETY_RELS = ("has_allergen",)`
    - Implement `guard_rejects(graph, lesson)` as a pure, stdlib-only predicate: reject when the pre-clamp resulting weight (`current + delta`, read via `graph.effective_weight(src, rel, dst, LEARNED)`) falls outside `[LEARNED_MIN, LEARNED_MAX]`, and reject a positive lesson that contradicts an immutable Fact-layer `has_allergen` relation on the target
    - Implement the `_contradicts_safety` / `_violates` helpers; perform no writes and read `Graph` only
    - Import `FACT`, `LEARNED`, `LEARNED_MIN`, `LEARNED_MAX` from `.graph`
    - _Requirements: 3.2, 3.3_

  - [ ] 1.2 Integrate the guard into `consolidate()` before each `reinforce` call
    - Build a `Lesson` for each proposed change and consult `guard_rejects` before calling `graph.reinforce(...)`
    - Accepted lessons call `reinforce` exactly as before with the same delta; rejected lessons skip the call so the synapse is left unchanged
    - Append rejected lessons to the returned `changes` list with a `"rejected"` outcome marker; leave idempotency (`consolidated` flag) and locking untouched
    - _Requirements: 3.1, 3.4, 3.5_

  - [ ]* 1.3 Write unit tests for the three named guard cases
    - Create `tests/test_consistency_guard.py`
    - (a) a lesson whose resulting weight exceeds `LEARNED_MAX` is rejected and the synapse is unchanged
    - (b) a positive `pairs_with`/`popular` lesson toward an item with a Fact-layer `has_allergen` edge contradicting the declared constraint is rejected
    - (c) an in-range, non-contradictory lesson is accepted and applied exactly like `reinforce`
    - _Requirements: 3.6_

  - [ ]* 1.4 Write property test for out-of-range rejection
    - **Property 1: Out-of-range lessons are rejected**
    - stdlib `random` + `unittest`, ≥100 iterations; reject iff `current + delta` is outside `[LEARNED_MIN, LEARNED_MAX]`
    - **Validates: Requirements 3.2**

  - [ ]* 1.5 Write property test for safety-contradicting rejection
    - **Property 2: Safety-contradicting lessons are rejected**
    - stdlib `random` + `unittest`, ≥100 iterations; reject iff a positive lesson targets an item ruled out by an immutable Fact-layer safety/allergen relation
    - **Validates: Requirements 3.3**

  - [ ]* 1.6 Write property test for guard no-op-on-reject / pass-through-on-accept
    - **Property 3: The guard is a no-op on reject and a pass-through on accept**
    - stdlib `random` + `unittest`, ≥100 iterations; on reject the target synapse (weight, peak, evidence, recent) is identical before and after; on accept the synapse equals exactly what the un-guarded `reinforce` would produce
    - **Validates: Requirements 3.1, 3.4, 3.5**

- [ ] 2. Centralize learned-memory tunables on Policy
  - [ ] 2.1 Add the four commented tunable fields to the `Policy` dataclass
    - In `waiter_brain/orchestrator.py`, add `half_life_days`, `long_term_at`, `long_term_share`, `long_term_episodes` with defaults equal to the current `neurons/graph.py` values (30.0, 1.0, 0.25, 5)
    - Add a code comment on each threshold field stating what it controls
    - Leave `neurons/graph.py` module constants and constructor default as the authoritative source of truth; do not invert the dependency
    - _Requirements: 4.1, 4.2, 4.3_

  - [ ] 2.2 Wire `half_life_days` from Policy through brain construction
    - Where the orchestrator/waiter opens a brain, pass `half_life_days=policy.half_life_days` into `open_brain(...)` / `Graph(...)`
    - Keep the existing `open_brain(half_life_days=30.0)` signature; callers that pass nothing still get 30.0, and no `neurons/` re-exported name is removed or changed
    - _Requirements: 4.4_

  - [ ]* 2.3 Write property test that half-life is read from Policy
    - **Property 4: Half-life is read from Policy**
    - stdlib `random` + `unittest`, ≥100 iterations; a brain constructed with a Policy half-life decays unused learned synapses by that value, and the Policy default reproduces the existing 30-day behaviour
    - **Validates: Requirements 4.4**

- [ ] 3. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 4. Author the threat model document
  - [ ] 4.1 Create `docs/THREAT_MODEL.md`
    - Cite the SSGM paper by identifier arXiv:2603.11768
    - Ingestion-poisoning failure point mapping the append-only event log, dual-confirmation, and PII masking of card/phone/email before storage
    - Consolidation semantic-drift failure point mapping weight clamping to the learned range, decay, the long-term floor requiring 5 distinct visits, and the new Consistency_Guard
    - Retrieval conflict/hallucination failure point mapping the immutable safety/allergen layer and the fact-only answer path
    - A separate topology-induced knowledge leakage section distinct from the three SSGM points
    - A dedicated uncovered-gaps section naming each failure mode/attack surface the current mechanisms do not fully close
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7_

- [ ] 5. Author the thresholds rationale document
  - [ ] 5.1 Create `docs/MEMORY_THRESHOLDS.md`
    - Cite the Microsoft Human-Inspired Memory Architecture critique by identifier arXiv:2605.08538
    - Provide a rationale row for each of the eight constants: 30-day decay half-life, `LONG_TERM_AT` 1.0, `LONG_TERM_EPISODES` 5, `LONG_TERM_SHARE` 0.25, 0.05 prune floor, 60-day prune window, 90-day forget window, `abandon_after_minutes` 240
    - For each constant state whether it is heuristic or derived
    - For each constant state that it is tunable through Policy and name the controlling Policy field
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_

- [ ] 6. Add README pointers
  - [ ] 6.1 Add links to the two new documents in `README.md`
    - Add a link to `docs/THREAT_MODEL.md`
    - Add a link to `docs/MEMORY_THRESHOLDS.md`
    - _Requirements: 5.1, 5.2_

- [ ] 7. Final checkpoint - Run the full existing test suite as the regression gate
  - Run `python3 -m unittest discover -s tests -t tests` and `python3 -m unittest discover -s tests/brain -t tests`; the existing memory and learning suites (e.g. `test_graph.py`, `test_evidence.py`, brain suites) must stay green after centralization because Policy defaults and `neurons/` re-exports are unchanged
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 4.5_

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP; they are the unit and property tests.
- Each task references specific requirements for traceability.
- Checkpoints ensure incremental validation; the final checkpoint is the Requirement 4.5 regression gate over the existing suite.
- Property tests validate the universal correctness properties from the design; each runs ≥100 iterations with stdlib `random` + `unittest`.
- Implementation is Python standard library only; no existing behaviour or public contract is changed.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "4.1", "5.1", "6.1"] },
    { "id": 1, "tasks": ["1.2", "2.1"] },
    { "id": 2, "tasks": ["1.3", "1.4", "1.5", "1.6", "2.2"] },
    { "id": 3, "tasks": ["2.3"] }
  ]
}
```
