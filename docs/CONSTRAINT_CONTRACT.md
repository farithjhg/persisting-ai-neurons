# Constraint contract: `constraint/v1`

The neuron model and the hard-rule contract for the brain core. Phase 1 of `docs/BRAIN_CORE_ROADMAP.md` implements
it. Status: agreed design, not yet implemented.

## The invariant

**The brain is a pure function over its event log.** Given the same graph, the same episode and the same
*as-of time*, it returns the same ranked context and the same verdicts, every time.

Consequences:

- **No executable neurons.** Skills (calling an API, changing a cart) stay in the products as tools; side effects
  would break replay.
- **Vectors never decide.** An optional embedding may help turn free text into neuron ids before evaluation; it
  never takes part in a check.
- **Rules are data.** Constraint neurons are evaluated by a fixed engine with a closed list of check kinds.
- **Time is an input.** Learned weights decay with time (`effective_weight`, `waiter_brain/graph.py:284`), so every
  call carries an `as_of` timestamp from the episode's event, never the wall clock. Ties are broken by neuron id.

## Neurons and synapses

```json
{ "id": "dish:ribeye", "type": "dish", "layer": "fact",
  "props": { "name": "Ribeye Steak", "price": 24.5, "category": "main" },
  "provenance": { "source": "menu-sync", "at": "2026-10-17T12:00:00Z" },
  "activity": { "last_used": "2026-10-17T20:14:00Z", "uses": 312 },
  "embedding": null }
```

```json
{ "src": "dish:ribeye", "rel": "pairs_with", "dst": "drink:malbec",
  "layer": "learned", "weight": 1.8, "count": 41, "updated_at": "2026-10-17T20:30:00Z" }
```

Layers: **fact** (curated, never changed by learning), **episodic** (one conversation), **learned** (weights from
outcomes, decaying). "Firing" is spreading activation from the episode's resolved context over weighted synapses
for at most 3 hops, filtered by constraints at the `suggest` moment; the top neurons go to the product's LLM.

## Constraint neurons

```json
{ "id": "rule:no-declared-allergen", "type": "constraint", "layer": "fact",
  "engine": "constraint/v1", "owner": "usecase:waiter",
  "props": {
    "moments": ["suggest", "act", "recheck"],
    "check": "path", "expect": "absent",
    "paths": [["contains", "has_allergen"], ["has_allergen"]],
    "against": "episode.declared_allergies",
    "on_fail": { "suggest": "refuse_with_alternative", "act": "refuse_with_alternative", "recheck": "cancel" } } }
```

- `engine` pins the semantics, so a log replays the same way after the engine changes.
- `owner` is `usecase:<name>` or `tenant:<id>`. A constraint owned by the use case can't be edited or deleted
  through a tenant's admin API: a restaurant can't remove the allergen rule. Tenants may add their own.
- One check per constraint neuron. All applicable constraints must pass (AND). No OR, nesting or negation in v1;
  alternatives that belong to one rule (the two allergen paths) live inside the check as `paths`.
- `on_fail` is either one outcome for every moment, or a map per moment (the allergen rule refuses at `suggest`
  and `act` and cancels at `recheck`).

## References

```
ref :=
  | episode.<field.path>              live context, already resolved to neuron ids or scalars
  | subject[.rel]* [.props.<key>]     from the candidate neuron, walking named relations
  | <neuron-id>[.rel]* [.props.<key>] from a given neuron
  | <literal>                          number | string | bool | date | list
```

- **Every ref evaluates to a set.** A single value is a set of one. `compare` needs exactly one value on each side.
- **Walks follow fact and episodic synapses only.** A constraint never reads the learned layer, so learning can't
  change a verdict.
- **Resolution happens before evaluation.** Free text becomes ids in a normalisation step; checks see ids only.
- **Fail closed.** A ref that can't be resolved, or a `compare` operand that isn't exactly one value, is a
  violation, reported as `unresolved` with the ref that failed.

## Check kinds (closed list)

| Kind | Operands | Passes when |
|---|---|---|
| `path` | `paths: [[rel, ...], ...]`, `against: set`, `expect: absent \| present` | reachability from the subject along any listed exact relation sequence to a member of `against` matches `expect`. Each sequence's length is its hop limit |
| `membership` | `values: set`, `allowed: set`, `expect: in \| not_in` | every value is (or no value is) in `allowed` |
| `compare` | `left`, `op` (`=`, `≠`, `<`, `≤`, `>`, `≥`), `right` | the comparison holds (numbers, strings, dates) |
| `count` | `set`, `min?`, `max?` | the set's size is within bounds |
| `required` | `ref` | the ref resolves to a non-empty set. Failing means the brain lacks grounds to proceed; if the rule sets no `on_fail`, the default is `refuse` |
| `scope` | `a`, `b`, `keys: [...]` | `a` and `b` agree on every key (data of one customer never reaches another's episode) |

## Moments

| Moment | When | What a failure does |
|---|---|---|
| `suggest` | assembling the ranked context for the LLM | removes the neuron from the context |
| `act` | before a product tool is dispatched (order, refund) | stops the action |
| `recheck` | an episode fact a constraint reads has changed (an allergy declared after ordering) | applies the outcome to items already committed in the episode |

Each constraint declares the episode record kinds it reads (`against`, `a`, `b`); `recheck` runs only the
constraints whose inputs changed.

`recheck` is not the same as re-filtering the next flow: `suggest` and `act` re-filter everything they see, but an
item already committed (a dish sent to the kitchen) is not seen again by either. `recheck` is what cancels it.

Learning writes are **not** a moment in v1. Learning writes only to the learned layer, and constraints never read
it, so a learned synapse can't make anything unsafe: it can only rank something that `suggest` will still filter.
A gate on learning becomes useful when learning may *propose new neurons* (phase 6); it is added then.

## The learning write policy

The argument above holds only if learning can't write anywhere else, so it is enforced structurally, not by
convention: the learning step receives a writer that can only upsert synapses with `layer: learned` (`weight`,
`count`, `updated_at`). It has no way to create, change or delete a neuron, a fact or episodic synapse, or a
constraint. A test gives a learning rule that tries each of these and expects a refusal.

Facts change only through fact sync and the admin API, under the existing protections (`ProtectedError`).

## Outcomes

```
handover > refuse > refuse_with_alternative > cancel > confirm > drop > flag
```

- The highest-precedence outcome among the failing constraints wins. `cancel` exists only at `recheck`.
- `refuse_with_alternative` re-runs `suggest` for the same need with all constraints applied.
- `drop` at `count` removes the lowest-ranked items first.
- No rewrite outcome: a refund above the limit is refused with the allowed amount as the alternative, never edited.
- Every verdict records the constraint id, the moment, the refs and their resolved values, so it can be explained
  and replayed.

## What stays out of the engine

- **Intent.** "Let me speak to a person" is routed by the product's intent handling. `handover` stays as an
  outcome for safety-triggered handovers.
- **Tenant isolation.** Separate brains and API keys per tenant, enforced by the service, not by a constraint a
  tenant could edit. `scope` guards customers within one tenant.
- **Softness.** Constraints are hard gates. Preferences, popularity and "usually works" live in synapse weights.

## Coverage

| Rule | Kind | Moments | Outcome |
|---|---|---|---|
| No dish or drink reaching a declared allergen (through an ingredient or directly) | `path` absent | suggest, act, recheck | refuse_with_alternative; cancel at recheck |
| A suggested item exists on the menu | `path` present | suggest | drop |
| Never show one customer's order to another | `scope` | suggest, act | refuse |
| At most N suggestions per turn | `count` | suggest | drop |
| Refund at most the policy maximum | `compare` ≤ | act | refuse_with_alternative |
| Refund within the return window | `compare` ≤ on dates | act | refuse |
| Recommend only allowed categories | `membership` in | suggest | drop |

The six allergen guarantees of the prototype (`docs/BRAIN_INDEPENDENCE.md`, constraints section) map onto the first
row; `tests/test_safety.py` and the allergy-greeting and kitchen tests are the acceptance test, unchanged.
