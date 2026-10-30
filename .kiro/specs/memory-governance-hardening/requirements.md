# Requirements Document

## Introduction

The waiter brain already carries several memory-safety mechanisms (an append-only event log, dual-confirmation so one guess never has a lasting effect, weight clamping, decay, a long-term floor gated on distinct visits, an immutable safety/allergen layer, and PII masking). What it lacks is a written account of how those mechanisms map to known agent-memory failure modes, a rationale for the hand-tuned constants that govern memory, and a guard that stops a contradictory or out-of-range lesson from ever being consolidated.

This feature hardens memory governance through documentation and light, tested mechanism additions only. It adds two design documents (a threat model and a thresholds rationale), a minimal pre-consolidation consistency guard with unit tests, Policy centralization and commenting of the scattered learned-memory constants, and README pointers to the new documents. It is not a rewrite: existing behaviour and public contracts are preserved. The implementation uses the Python standard library only.

The threat model references the SSGM paper (arXiv:2603.11768) and its three failure points plus topology-induced knowledge leakage. The thresholds rationale references the Microsoft Human-Inspired Memory Architecture critique (arXiv:2605.08538).

## Glossary

- **Brain**: The waiter_brain knowledge-graph memory system comprising the Fact, Episodic and Learned layers persisted under a brain directory.
- **Policy**: The dataclass in `waiter_brain/orchestrator.py` that holds the Brain's configurable memory tunables.
- **Threat_Model_Doc**: The new document `docs/THREAT_MODEL.md`.
- **Thresholds_Doc**: The new document `docs/MEMORY_THRESHOLDS.md`.
- **README**: The existing repository root `README.md`.
- **Consistency_Guard**: The new pre-consolidation check that accepts or rejects a proposed learned-memory change before it is applied.
- **Lesson**: A proposed change to a Learned-layer synapse produced by consolidation (a source neuron, a target neuron, a relation, and a weight delta).
- **Learned_Weight_Range**: The permitted Learned-layer weight interval, −2.0 to +5.0 inclusive, named `LEARNED_MIN` and `LEARNED_MAX`.
- **Learned_Constant**: A tunable that governs Learned-layer memory: the decay half-life in days, `LONG_TERM_AT`, `LONG_TERM_SHARE`, and `LONG_TERM_EPISODES`.
- **SSGM_Failure_Points**: The three memory failure points from arXiv:2603.11768 — ingestion poisoning, consolidation semantic drift, and retrieval conflict/hallucination.
- **Topology_Leakage**: Topology-induced knowledge leakage, where graph structure lets information cross a boundary it should not.
- **Uncovered_Gap**: A failure mode or attack surface that the Brain's current mechanisms do not fully address.

## Requirements

### Requirement 1: Threat model document

**User Story:** As a maintainer reviewing memory safety, I want a threat model that maps existing defenses to published failure modes, so that I can see which risks are covered and which remain open.

#### Acceptance Criteria

1. THE Threat_Model_Doc SHALL exist at the path `docs/THREAT_MODEL.md`.
2. THE Threat_Model_Doc SHALL cite the SSGM paper by its identifier arXiv:2603.11768.
3. THE Threat_Model_Doc SHALL address ingestion poisoning as a distinct failure point and map the append-only event log, the dual-confirmation rule, and PII masking of card, phone and email values before storage to that failure point.
4. THE Threat_Model_Doc SHALL address consolidation semantic drift as a distinct failure point and map weight clamping to the Learned_Weight_Range, decay, and the long-term floor requiring 5 distinct visits to that failure point.
5. THE Threat_Model_Doc SHALL address retrieval conflict and hallucination as a distinct failure point and map the immutable safety and allergen layer and the fact-only answer path to that failure point.
6. THE Threat_Model_Doc SHALL address Topology_Leakage as a distinct concern separate from the SSGM_Failure_Points.
7. THE Threat_Model_Doc SHALL name each Uncovered_Gap that the current mechanisms do not fully address in a dedicated section.

### Requirement 2: Thresholds rationale document

**User Story:** As a maintainer tuning the brain, I want a rationale for every hand-tuned memory constant, so that I understand why each value was chosen and how to change it safely.

#### Acceptance Criteria

1. THE Thresholds_Doc SHALL exist at the path `docs/MEMORY_THRESHOLDS.md`.
2. THE Thresholds_Doc SHALL cite the Microsoft Human-Inspired Memory Architecture critique by its identifier arXiv:2605.08538.
3. THE Thresholds_Doc SHALL provide a rationale for each of the following constants: the 30-day decay half-life, `LONG_TERM_AT` at 1.0, `LONG_TERM_EPISODES` at 5, `LONG_TERM_SHARE` at 0.25, the 0.05 prune floor, the 60-day prune window, the 90-day forget window, and `abandon_after_minutes` at 240.
4. THE Thresholds_Doc SHALL state, for each constant, whether its value is heuristic or derived.
5. THE Thresholds_Doc SHALL state that each constant is tunable through Policy and name the Policy field that controls it.

### Requirement 3: Pre-consolidation consistency guard

**User Story:** As a maintainer relying on consolidation, I want contradictory or out-of-range lessons rejected before they are applied, so that a bad lesson never corrupts learned memory.

#### Acceptance Criteria

1. WHEN consolidation produces a Lesson, THE Consistency_Guard SHALL evaluate that Lesson before the Lesson is applied to the Brain.
2. IF a Lesson would drive the target synapse weight outside the Learned_Weight_Range, THEN THE Consistency_Guard SHALL reject the Lesson.
3. IF a Lesson asserts a learned relation that contradicts an immutable Fact-layer safety or allergen relation, THEN THE Consistency_Guard SHALL reject the Lesson.
4. WHEN the Consistency_Guard rejects a Lesson, THE Consistency_Guard SHALL leave the target synapse unchanged.
5. WHEN the Consistency_Guard accepts a Lesson, THE Consistency_Guard SHALL allow consolidation to apply the Lesson unchanged.
6. THE Consistency_Guard SHALL be covered by unit tests that assert rejection of an out-of-range Lesson, rejection of a contradictory Lesson, and acceptance of a valid Lesson.

### Requirement 4: Centralized tunables in Policy

**User Story:** As a maintainer configuring the brain, I want every memory tunable centralized in Policy with a comment, so that I can find and adjust each value in one place.

#### Acceptance Criteria

1. THE Policy SHALL define a field for the decay half-life in days.
2. THE Policy SHALL define a field for `LONG_TERM_AT`, a field for `LONG_TERM_SHARE`, and a field for `LONG_TERM_EPISODES`.
3. THE Policy SHALL carry a code comment on each threshold field that states what the field controls.
4. WHERE a Learned_Constant was previously defined outside Policy, THE Brain SHALL read that constant's value from the corresponding Policy field.
5. WHEN the existing memory and learning test suite runs after the constants are centralized, THE Brain SHALL pass that suite.

### Requirement 5: README pointers

**User Story:** As a reader of the project, I want the README to point to the new documents, so that I can find the threat model and thresholds rationale from the main entry point.

#### Acceptance Criteria

1. THE README SHALL contain a link to `docs/THREAT_MODEL.md`.
2. THE README SHALL contain a link to `docs/MEMORY_THRESHOLDS.md`.
