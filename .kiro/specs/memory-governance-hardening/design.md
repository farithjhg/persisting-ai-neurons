# Design Document

## Overview

This feature hardens memory governance for the waiter brain through documentation and light, tested mechanism additions. It is explicitly not a rewrite: every existing behaviour and public contract is preserved, and the implementation uses the Python standard library only.

Four changes are delivered:

1. **`docs/THREAT_MODEL.md`** — maps the brain's existing defenses to the three SSGM failure points (arXiv:2603.11768) plus topology-induced leakage, and names the gaps the current mechanisms do not fully close.
2. **`docs/MEMORY_THRESHOLDS.md`** — a per-constant rationale for the hand-tuned memory tunables, each flagged heuristic or derived and mapped to the Policy field that controls it (cites arXiv:2605.08538).
3. **`Consistency_Guard`** — a minimal, pure pre-consolidation check in `waiter_brain/consolidation.py` that rejects a lesson which would push a synapse out of the learned weight range, or that contradicts an immutable Fact-layer safety/allergen relation. Rejection leaves the synapse untouched.
4. **Policy centralization** — the scattered learned-memory constants (`half_life_days`, `LONG_TERM_AT`, `LONG_TERM_SHARE`, `LONG_TERM_EPISODES`) gain commented fields on the `Policy` dataclass, wired through without breaking the `neurons/` re-exports or the existing test suite.

The design language is Python, matching the existing codebase.

## Architecture

### Current layout (grounded)

```
neurons/graph.py          Graph, Node, Edge; module constants LEARNED_MIN/MAX,
                          LONG_TERM_AT/SHARE/EPISODES; Graph.__init__(half_life_days=30.0)
neurons/store.py          open_brain(..., half_life_days=30.0)
neurons/__init__.py       re-exports LEARNED_MIN, LEARNED_MAX, Graph, ...
waiter_brain/graph.py     compatibility shim: from neurons.graph import *
waiter_brain/store.py     re-exports open_brain, compact, ColdStorage
waiter_brain/orchestrator.py   Policy dataclass (~line 34); Orchestrator.cycle()
waiter_brain/consolidation.py  consolidate(graph, visit_id) -> changes; reinforce() per lesson
waiter_brain/restaurant.py     seeds FACT edges: has_allergen, contains, pairs_with, serves
```

Learned relations produced by consolidation are `pairs_with` (dish → drink/dessert) and `popular` (restaurant → item). The immutable Fact layer carries `has_allergen` (item/ingredient → allergen) and `contains` (item → ingredient). The guard reasons about the relationship between a proposed learned lesson and these Fact edges.

### Where the changes land

```
docs/THREAT_MODEL.md          NEW  (Requirement 1)
docs/MEMORY_THRESHOLDS.md     NEW  (Requirement 2)
waiter_brain/consolidation.py EDIT: add Consistency_Guard + gate in consolidate() (Requirement 3)
waiter_brain/orchestrator.py  EDIT: add commented tunable fields to Policy (Requirement 4)
neurons/graph.py              UNCHANGED module constants remain the authoritative defaults
README.md                     EDIT: links to the two new docs (Requirement 5)
tests/test_consistency_guard.py  NEW: guard unit + property tests (Requirement 3.6)
```

### Flow: guard on the consolidation path

```
Orchestrator.cycle()
  -> consolidate(graph, visit_id)
       for each proposed lesson (src, rel, dst, delta):
           lesson = Lesson(src, rel, dst, delta)
           if Consistency_Guard.accepts(graph, lesson):
               graph.reinforce(src, rel, dst, delta, episode=visit_id)   # unchanged path
           else:
               skip   # synapse untouched, rejection recorded in returned changes
```

The guard is evaluated **before** `reinforce` is called for each lesson, satisfying Requirement 3.1. It is a pure predicate over the current graph state and the proposed lesson; it performs no writes itself, so a rejection is simply "do not call reinforce," which leaves the synapse unchanged (Requirement 3.4).

## Components and Interfaces

### 1. `docs/THREAT_MODEL.md` (Requirement 1)

Structure:

```
# Threat Model: Waiter Brain Memory Safety

## References
- SSGM — Structured Secure Graph Memory, arXiv:2603.11768  (the three failure points + topology leakage)

## Failure point 1 — Ingestion poisoning
  Description of the failure mode.
  Mapping table of existing defenses:
    | Defense | How it addresses ingestion poisoning |
    | Append-only event log | ... |
    | Dual-confirmation (a single guess never has a lasting effect) | ... |
    | PII masking of card / phone / email before storage | ... |

## Failure point 2 — Consolidation semantic drift
  Description.
  Mapping table:
    | Weight clamping to the learned range (LEARNED_MIN..LEARNED_MAX) | ... |
    | Decay of unused synapses | ... |
    | Long-term floor requiring 5 distinct visits | ... |
    | Consistency_Guard (this feature) | ... |

## Failure point 3 — Retrieval conflict & hallucination
  Description.
  Mapping table:
    | Immutable safety / allergen layer | ... |
    | Fact-only answer path | ... |

## Topology-induced knowledge leakage
  Separate section (not one of the three SSGM points): graph structure letting
  information cross a boundary it should not.

## Uncovered gaps
  A dedicated section naming each failure mode / attack surface the current
  mechanisms do not fully close (e.g. adversarial-but-in-range reinforcement,
  cross-visit inference via shared Fact nodes, no rate-limit on reinforcement).
```

Requirement coverage: 1.1 path, 1.2 citation, 1.3 ingestion-poisoning mapping, 1.4 semantic-drift mapping, 1.5 retrieval-conflict mapping, 1.6 topology-leakage section, 1.7 uncovered-gaps section.

### 2. `docs/MEMORY_THRESHOLDS.md` (Requirement 2)

Structure — one row per constant in a rationale table:

```
# Memory Thresholds Rationale

## Reference
- Microsoft Human-Inspired Memory Architecture critique, arXiv:2605.08538

## Constants
| Constant | Value | Heuristic / Derived | Rationale | Policy field |
| Decay half-life | 30 days | heuristic | ... | Policy.half_life_days |
| LONG_TERM_AT | 1.0 | heuristic | ... | Policy.long_term_at |
| LONG_TERM_EPISODES | 5 | heuristic | ... | Policy.long_term_episodes |
| LONG_TERM_SHARE | 0.25 | heuristic | ... | Policy.long_term_share |
| Prune floor | 0.05 | heuristic | ... | Policy.prune_below |
| Prune window | 60 days | heuristic | ... | Policy.prune_unused_days |
| Forget window | 90 days | heuristic | ... | Policy.forget_archived_after_days |
| abandon_after_minutes | 240 | heuristic | ... | Policy.abandon_after_minutes |

## How to change a value safely
  Each constant is tunable through Policy; name the field and the behaviour it governs.
```

Requirement coverage: 2.1 path, 2.2 citation, 2.3 all eight constants, 2.4 heuristic/derived flag column, 2.5 Policy-field column.

### 3. `Consistency_Guard` (Requirement 3)

**Where it lives:** `waiter_brain/consolidation.py`, alongside `consolidate()`, so it sits on the only path that writes learned synapses and needs no new module or import cycle.

**Shape:** a small, stdlib-only, pure structure. A `Lesson` namedtuple plus a guard function (or a tiny class with a static `accepts`). No state, no I/O.

```python
from collections import namedtuple
from .graph import FACT, LEARNED, LEARNED_MAX, LEARNED_MIN

# A proposed change to a Learned-layer synapse before it is applied.
Lesson = namedtuple("Lesson", "src rel dst delta")

# Relations whose Fact-layer presence makes a positive learned lesson unsafe.
SAFETY_RELS = ("has_allergen",)


def guard_rejects(graph, lesson):
    """Pure predicate. True if the lesson must NOT be applied.

    Rule 1 (range): the resulting weight would fall outside [LEARNED_MIN, LEARNED_MAX].
    Rule 2 (contradiction): a positive lesson reinforces a relation toward an item
    the immutable Fact layer marks unsafe (has_allergen) for a constraint the visit
    declared — recommending/pairing a dish that a Fact-layer safety edge forbids.
    """
    current = graph.effective_weight(lesson.src, lesson.rel, lesson.dst, LEARNED)
    resulting = current + lesson.delta
    if resulting < LEARNED_MIN or resulting > LEARNED_MAX:   # Rule 1 — Requirement 3.2
        return True
    if lesson.delta > 0 and _contradicts_safety(graph, lesson):  # Rule 2 — Requirement 3.3
        return True
    return False


def _contradicts_safety(graph, lesson):
    """True when a positive learned pairing/popularity lesson points at an item that
    an immutable Fact-layer safety/allergen edge rules out for the active constraint."""
    # Fact-layer safety edges are the authority; a learned lesson may never assert the
    # opposite of an immutable safety/allergen relation.
    for rel in SAFETY_RELS:
        if any(e.layer == FACT for e in graph.out(lesson.dst, rel, FACT)) and _violates(graph, lesson):
            return True
    return False
```

> Note on the range comparison: `reinforce()` internally clamps to `[LEARNED_MIN, LEARNED_MAX]`, so an out-of-range lesson would otherwise be silently saturated rather than flagged. The guard inspects the *pre-clamp* resulting weight (`current + delta`) so that an out-of-range lesson is rejected and recorded, not quietly clamped. This is the behavioural distinction Requirement 3.2 asks for.

**Integration into `consolidate()`:** each place that currently calls `graph.reinforce(...)` is wrapped so the lesson is built and guarded first. Accepted lessons call `reinforce` exactly as before (Requirement 3.5 — applied unchanged); rejected lessons skip the call (Requirement 3.4 — synapse unchanged) and are appended to the returned `changes` list with a `"rejected"` outcome marker so the orchestrator's report still accounts for them. The existing idempotency (`consolidated` flag) and locking are untouched.

**Rejection rules:**
- *Out-of-range weight* (3.2): reject when `current + delta` lies outside `[LEARNED_MIN, LEARNED_MAX]`.
- *Contradiction with immutable Fact safety/allergen relation* (3.3): reject a positive lesson that would recommend/pair an item the Fact layer marks unsafe via `has_allergen` against the visit's declared constraint.
- *Rejection is inert* (3.4): because the guard is a predicate consulted before `reinforce`, a rejected lesson results in no write at all — weight, peak, evidence and recent all stay as they were.
- *Acceptance is transparent* (3.5): an accepted lesson flows into the identical `reinforce` call it would have taken without the guard; the guard changes neither the delta nor any field.

**Unit tests (3.6):** `tests/test_consistency_guard.py` with three example cases — out-of-range reject, contradictory reject, valid accept — plus the property tests below.

### 4. Policy centralization (Requirement 4)

Add four commented fields to the `Policy` dataclass in `waiter_brain/orchestrator.py`, with defaults equal to today's module-level values:

```python
@dataclass
class Policy:
    archive_visits_after_days: float = 1.0
    forget_archived_after_days: float = 90.0
    prune_below: float = 0.05
    prune_unused_days: float = 60.0
    dormant_fact_days: float = 30.0
    compact_after_events: int = 5000
    abandon_after_minutes: float = 240.0  # an open visit quiet this long is abandoned
    # Learned-layer tunables, centralized here (Requirement 4). Defaults mirror neurons/graph.py.
    half_life_days: float = 30.0      # days for an unused learned synapse to halve in weight
    long_term_at: float = 1.0         # |weight| a synapse must reach once to become long-term
    long_term_share: float = 0.25     # share of its peak a long-term synapse keeps when unused
    long_term_episodes: int = 5       # distinct episodes (per direction) needed for long-term standing
```

**Backward-compatibility strategy (the critical part):**

The learned constants are consumed deep inside `neurons/graph.py` (`reinforce`, `effective_weight`) and `Graph.__init__`/`open_brain` accept `half_life_days`. The `neurons/` package is the independent core; `waiter_brain/*` are compatibility shims that re-export from it. To avoid breaking the re-exports or the existing tests, the design keeps `neurons/graph.py`'s module constants and constructor default as the authoritative source of truth and does **not** make `neurons/` depend on `waiter_brain.Policy` (that would invert the dependency and create an import cycle).

Centralization therefore means: **Policy is the single documented place a maintainer reads and sets these values, and the orchestrator is responsible for passing them down.**

- `Policy.half_life_days` is wired at brain construction: wherever the orchestrator/waiter opens a brain, it passes `half_life_days=policy.half_life_days` into `open_brain(...)` / `Graph(...)`. The existing `open_brain(half_life_days=30.0)` signature already supports this, so no core change is needed and existing callers that pass nothing still get 30.0 (Requirement 4.4, no regression).
- `Policy.long_term_at / long_term_share / long_term_episodes` default to the exact values in `neurons/graph.py`. They are surfaced on Policy for documentation and future tuning. Because the `neurons/` core reads its own module constants (and the existing long-term/evidence tests import those constants directly), the defaults are kept identical so behaviour is byte-for-byte unchanged when a default Policy is used. Any future path that wants per-brain long-term tuning reads from Policy; the shipped code keeps the core constants authoritative.
- No `neurons/` re-exported name is removed or changed; `from neurons.graph import *` and the explicit re-exports in `waiter_brain/graph.py`, `waiter_brain/store.py` and `neurons/__init__.py` continue to resolve `LEARNED_MIN`, `LEARNED_MAX`, `Graph`, etc. unchanged.

This satisfies Requirement 4.1–4.3 (fields with comments), 4.4 (the brain reads half-life from Policy via the constructor, and the other constants' Policy defaults equal the values the core uses), and 4.5 (existing suite passes because defaults and re-exports are unchanged).

### 5. README pointers (Requirement 5)

Add two links in the README "Contents" / an appropriate section:
- `[Threat model](docs/THREAT_MODEL.md)`
- `[Memory thresholds rationale](docs/MEMORY_THRESHOLDS.md)`

## Data Models

```python
Lesson = namedtuple("Lesson", "src rel dst delta")
#   src   : source neuron id (e.g. a dish item id, or RESTAURANT for popularity)
#   rel   : learned relation ("pairs_with" or "popular")
#   dst   : target neuron id (the drink/dessert/item being reinforced)
#   delta : proposed weight change (ACCEPTED=+0.5, REJECTED=-0.3, CO_ORDERED=+0.2, ...)
```

The guard reads but never mutates `Graph`. Fact edges consulted: `has_allergen` (FACT layer) on the lesson's target. Learned weight read via `graph.effective_weight(src, rel, dst, LEARNED)`.

## Error Handling

- The guard raises nothing on a rejected lesson; it returns a boolean and `consolidate()` skips the write. A rejected lesson is reported in the `changes` list with a `"rejected"` outcome so observability is preserved.
- The guard tolerates a lesson whose target or endpoints are missing (e.g. `effective_weight` returns 0.0 for an unknown synapse); such a lesson is evaluated by range normally and is not treated as a contradiction unless a matching Fact edge exists.
- No change to existing exceptions (`ReferencedError`, `ProtectedError`), locking, or the append-only log semantics.

## Testing Strategy

**Dual approach.** Example unit tests pin the three concrete cases Requirement 3.6 names; property tests (stdlib `random` + `unittest`, ≥100 iterations each) cover the input-varying guard logic. The existing memory and learning suites are run unchanged as the Requirement 4.5 regression gate.

- **Unit (examples, Req 3.6):** `tests/test_consistency_guard.py` — (a) a lesson whose resulting weight exceeds `LEARNED_MAX` is rejected and the synapse is unchanged; (b) a positive `pairs_with`/`popular` lesson toward an item with a Fact-layer `has_allergen` edge contradicting the declared constraint is rejected; (c) an in-range, non-contradictory lesson is accepted and applied exactly like `reinforce`.
- **Property tests:** the four properties below, each tagged and run with ≥100 iterations.
- **Regression (Req 4.5):** `python3 -m unittest discover -s tests -t tests` and `-s tests/brain -t tests` pass unchanged after centralization; Policy defaults and `neurons/` re-exports are untouched, so the existing `test_graph.py`, `test_evidence.py`, and brain suites stay green.
- **Config:** each property test carries ≥100 iterations because of randomization, and references its design-document property via the tag below.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Out-of-range lessons are rejected

*For any* current synapse weight and any proposed delta, the Consistency_Guard SHALL reject the lesson if and only if the resulting weight (`current + delta`) falls outside the inclusive interval `[LEARNED_MIN, LEARNED_MAX]`.

**Validates: Requirements 3.2**

### Property 2: Safety-contradicting lessons are rejected

*For any* Fact layer and any positive learned lesson, the Consistency_Guard SHALL reject the lesson if and only if the lesson reinforces a relation toward a target that an immutable Fact-layer safety/allergen relation rules out for the active constraint.

**Validates: Requirements 3.3**

### Property 3: The guard is a no-op on reject and a pass-through on accept

*For any* proposed lesson applied through consolidation, if the guard rejects it the target synapse (weight, peak, evidence, recent) SHALL be identical before and after; and if the guard accepts it the resulting synapse SHALL equal exactly what the un-guarded `reinforce` call would have produced for the same lesson.

**Validates: Requirements 3.1, 3.4, 3.5**

### Property 4: Half-life is read from Policy

*For any* half-life value supplied through Policy, a brain constructed with that Policy SHALL decay unused learned synapses according to the supplied half-life rather than any hard-coded value, and the Policy default SHALL reproduce the brain's existing 30-day decay behaviour.

**Validates: Requirements 4.4**
