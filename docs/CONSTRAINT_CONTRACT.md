# Constraint contract: `constraint/v1`

Status: **the form is built and all seven shapes are enforced**. `neurons` 0.3.0 declares, stores and lists constraints in
this form (`shape`, `engine`, `owner`, `on_fail`, the kinds' fields), in Python and over the admin API, with
`enforced: true` for all seven shapes (`path`, `path_hits_record`, `membership`, `compare`, `count`, `required`, `scope`).
All shapes are evaluated by the engine. The check kinds beyond it, the outcomes, `as_of`, structured verdicts and the learning write policy are
still proposals. It extends what v0.1.0 built: the `path_hits_record` shape in `neurons/episodes.py` and the
"Constraints as data" section of `docs/BRAIN_SERVER_DESIGN.md`.

It is written for the two products the brain serves: AI Waiter Pro and an e-commerce support chatbot (kept as a
reference use case). The HTTP wrapper (T8) should expose constraints in a form that leaves room for the check kinds
below rather than hard-coding `path_hits_record`.

## The invariant

**The brain is a pure function over its event log.** Given the same graph, the same episode and the same
*as-of time*, it returns the same ranked context and the same verdicts, every time.

- **No executable neurons.** Skills (calling an API, changing a cart) stay in the products as tools.
- **Vectors never decide.** An optional embedding may help turn free text into neuron ids before evaluation; it
  never takes part in a check.
- **Rules are data,** evaluated by a fixed engine with a closed list of check kinds.
- **Time is an input.** Learned weights decay (`effective_weight`), and the episode API stamps records with
  `graph.clock()`. Every evaluation therefore takes an `as_of` from the episode's event, and ties break by neuron id.

## What v0.1.0 already guarantees, and keeps

From `docs/BRAIN_SERVER_DESIGN.md` ("Why a constraint still beats it") and `neurons/episodes.py`:

- Constraints read FACT synapses and the episode's records only, never learned weights.
- Learning writes the LEARNED layer only (`reinforce`), so it can't create, delete or re-link a fact or a constraint.
- Recording a kind a constraint reads re-checks the open commitments and returns conflicts.
- `path_hits_record` takes a list of relation paths: the allergen rule uses
  `[["contains", "has_allergen"], ["has_allergen"]]`, so a drink's own allergen (beer and gluten) is caught.

## Check kinds (closed list)

| Kind | Operands | Passes when | v0.1.0 equivalent |
|---|---|---|---|
| `path` | `paths: [[rel, ...], ...]`, `against: set`, `expect: absent \| present \| all_in` | `absent`: no path reaches `against`. `present`: some path does. `all_in`: every end of every path is in `against` | `absent` = `path_hits_record`; `all_in` = the designed `path_misses_fact` (tutor prerequisites) |
| `membership` | `values: set`, `allowed: set`, `expect: in \| not_in` | every value is (or no value is) in `allowed` | none |
| `compare` | `left`, `op` (`=`, `≠`, `<`, `≤`, `>`, `≥`), `right` | the comparison holds (numbers, strings, dates) | none |
| `count` | `set`, `min?`, `max?` | the set's size is within bounds | none |
| `required` | `ref` | the ref resolves to a non-empty set; failing means the brain lacks grounds to proceed (default outcome `refuse`) | none |
| `scope` | `a`, `b`, `keys: [...]` | `a` and `b` agree on every key: one customer's data never reaches another's episode | none |

A `path` rule with `expect: absent` names what no path may reach in one of two ways: `record`, a record kind whose
mentions in the episode are the targets (v0.1.0's form), or `against`, a reference or a list of them (see References below). With
both, `record` decides. A rule with neither, or with no `record` and an empty or malformed `against`, is refused when it is declared (`ValueError`, 400 over HTTP), so it can't
be stored as a rule that never vetoes. `present` and `all_in` take either too.

The designed `reply_omits_fact` shape (tutor: never say the answer) stays a reply-moment rule, outside these kinds;
neither product needs it.

Each path's length is its hop limit, so evaluation is bounded. One check per constraint neuron; all applicable
constraints must pass (AND); no OR, nesting or negation in v1.

## References

```
ref :=
  | episode.<field.path>              records and context, already resolved to neuron ids or scalars
  | subject[.rel]* [.props.<key>]     from the candidate neuron, walking named relations
  | <neuron-id>[.rel]* [.props.<key>] from a given neuron
  | <literal>                          number | string | bool | date | list
```

- Every ref evaluates to a set; `compare` needs exactly one value on each side.
- Walks follow FACT synapses; `episode.*` reads EPISODIC records. Never the learned layer.
- Free text is resolved to ids before evaluation; checks see ids only.
- **Fail closed.** A ref that can't be resolved, or a `compare` operand that isn't exactly one value, is a violation
  reported as `unresolved`. This changes one v0.1.0 behaviour: `violations()` returns no violation for an item
  that isn't in the graph (`if graph.node(item) is None: return found`). Under v1 an unknown item fails a
  `required`/`path present` grounding rule instead of passing silently.

## Moments

| Moment | When | Failure |
|---|---|---|
| `suggest` | ranking candidates in `suggest` | the candidate is vetoed (listed with its reason) |
| `act` | `commit`, or a product action such as a refund | the action is refused (`Vetoed`) |
| `recheck` | `record` of a kind some constraint reads | each open commitment that now fails gets the rule's recheck outcome |

v0.1.0 returns recheck conflicts to the caller; v1 adds an outcome so the brain can say what to do (the waiter cancels
an un-served dish when an allergy is declared after ordering). `recheck` is not re-filtering: an item already
committed never passes through `suggest` or `act` again.

There is no learning-write moment: learning writes only learned synapses, which no constraint reads. It returns when
learning may propose new neurons.

## The learning write policy

The argument above holds only while learning can write nothing else. v0.1.0 already routes learning through
`reinforce`; v1 makes it structural: the learning step receives a writer that can only upsert `layer: learned`
synapses (`weight`, `count`, `updated_at`), and a test gives a learning rule that tries to write a neuron, a fact
or episodic synapse, or a constraint, and expects each to be refused.

## Outcomes

```
handover > refuse > refuse_with_alternative > cancel > confirm > drop > flag
```

- `on_fail` is one outcome for every moment, or a map per moment. The allergen rule:
  `{"suggest": "drop", "act": "refuse_with_alternative", "recheck": "cancel"}`.
- The highest-precedence outcome among failing constraints wins. `cancel` exists only at `recheck`.
- `refuse_with_alternative` re-runs `suggest` for the same need with all constraints applied.
- No rewrite outcome: an over-limit refund is refused with the allowed amount offered, never edited.
- `handover` is for safety-triggered escalation; "let me speak to a person" is the product's intent routing.
- Every verdict records the constraint id, the moment, the refs and their resolved values.

## Ownership and versioning

```json
{ "id": "constraint:no-declared-allergen", "type": "constraint", "layer": "fact",
  "engine": "constraint/v1", "owner": "usecase:waiter",
  "shape": "path", "expect": "absent",
  "paths": [["contains", "has_allergen"], ["has_allergen"]],
  "against": "episode.records[declares_allergy].mentions",
  "on_fail": { "suggest": "drop", "act": "refuse_with_alternative", "recheck": "cancel" } }
```

- `engine` pins the semantics so an old log replays the same way. A neuron without it is a v0.1.0
  `path_hits_record` and keeps its current meaning.
- `owner` is `usecase:<name>` or `tenant:<id>`. A use-case constraint can't be changed or deleted through a
  tenant's admin API, so a restaurant can't remove the allergen rule. Tenant isolation itself is the service's job
  (separate brains and keys), not a constraint.
- Constraints are hard gates only; preferences live in synapse weights.

## Coverage

| Rule | Kind | Moments | Outcome |
|---|---|---|---|
| No dish or drink reaching a declared allergen | `path` absent | suggest, act, recheck | drop / refuse_with_alternative / cancel |
| A suggested item exists on the menu | `path` present (or `required`) | suggest | drop |
| Tutor: every prerequisite mastered | `path` all_in | suggest | drop |
| Never show one customer's order to another | `scope` | suggest, act | refuse |
| At most N suggestions per turn | `count` | suggest | drop (lowest-ranked first) |
| Refund at most the policy maximum | `compare` ≤ | act | refuse_with_alternative |
| Refund within the return window | `compare` ≤ on dates | act | refuse |
| Recommend only allowed categories | `membership` in | suggest | drop |

## Open for the implementing task

- Should `recheck` also fire when a *fact* changes mid-episode (a kitchen adds an allergen to a dish already
  ordered)? v0.1.0 re-checks on records only.
- The exact ref syntax for selecting records by kind (`episode.records[<kind>].mentions` above is a placeholder for
  v0.1.0's `record` field).
