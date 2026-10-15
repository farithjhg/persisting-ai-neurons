# Goal

Move the waiter's allergen safety into the brain as data: constraint rules the brain evaluates over facts and the
episode's own record, one guarded way to record a suggestion, and protected relations stored as fact neurons, with
no change in what the waiter says or writes.

This is task T1 of `docs/BRAIN_SERVER_DESIGN.md` ("Next tasks"), change 3 of `docs/BRAIN_INDEPENDENCE.md`, as the
design refined it: the guard is no longer a use-case function the brain calls back but a `path_hits_record` rule the
waiter seeds. It is the safety-critical move of the brain-server work; every later task happens behind this hook.

Jira: no ACTO ticket

## Scope

May change:
- `neurons/constraints.py` (new): the three rule shapes (`path_hits_record`, `path_misses_fact`, `reply_omits_fact`),
  the four moments (suggesting, acting, changed, replying), `check`, `recheck`, `check_reply`, `Veto`, `Vetoed`.
- `neurons/suggest.py` (new): `record`, the only way to create a suggestion neuron; it owns the reserved type.
- `neurons/graph.py`: `paths(start, rels, layer=None)`; `RESERVED_TYPES` and `ReservedTypeError` in `add_node`;
  `delete_node` reads `protection` FACT neurons instead of the allergen literal, which leaves the file.
- `neurons/__init__.py`: exports and docstring.
- `waiter_brain/restaurant.py`: seeds `constraint:allergen` and `protection:allergen`; `KNOWLEDGE_VERSION` 4 with
  the upgrade step; nothing else in the seed changes.
- `waiter_brain/waiter.py`: `_place`, `_declare`, `_suggest_item` and one new private helper that turns the brain's
  vetoes into the conflict text the waiter already says. No other method.
- `tests/brain/fakes.py` (a `seed_rules` function added; the existing `seed` byte-identical), `tests/brain/test_graph.py`
  (tests added, none changed), `tests/brain/test_constraints.py` (new), `tests/test_safety_rules.py` (new),
  `README.md` (layout and test counts), `.harness/`.

Must not change:
- Every other module in `waiter_brain/`, including `safety.py` (its `allergens_of`, `conflicts`, names and labels
  stay the waiter's explanation helpers), `recommender.py`, `consolidation.py`, `orchestrator.py`, `admin.py`,
  `server.py`; `simulate.py`, `demo.py`, `requirements.txt`, `pyproject.toml`, `neurons/store.py`, `neurons/privacy.py`.
- Any existing test's assertions; every pre-existing test keeps its name and passes. `tests/test_safety.py`,
  `tests/test_kitchen.py`, `tests/test_allergy_greeting.py` and `tests/test_crud.py` are byte-identical to the base.
- On-disk formats and ids: `events.jsonl`, `snapshot.json`, `archive/`; neuron and synapse ids; the suggestion
  node's type string (`recommendation`), props and edges; the order of events a visit writes. Existing brains
  on disk open and are upgraded, never re-seeded.
- The names importable from `neurons`, `neurons.graph`, `waiter_brain` and its shims (additions are fine).

## Non-goals

- T2–T11 of the design: purpose as data, generic episodes (`open`, `advance`, `record`, `commit`, `close`),
  `brain.suggest` with candidate queries and scoring, learning from signals, the orchestrator and agenda, generic
  understanding, the admin API, HTTP, the tutor, `neurons/README.md`.
- Moving the recommender onto the brain: `rank` keeps its FACT pre-filter (`is_safe`) until T9; the brain
  re-checks every suggestion in `suggest.record`, as `_suggest_item` re-checks today.
- The generic `record` operation and settling suggestions: the waiter still writes its `declares_allergy` edges and
  calls the brain's recheck itself; `accepted`, `rejected`, `ignored` stay the waiter's writes.
- The subject summary: `path_misses_fact` reads the episode's own record and, when the episode names a `subject`,
  that neuron's FACT edges; writing summaries is T10.
- The answers in `_on_ask_allergens`, `_on_describe`, `_on_ask_menu`: they explain from facts, they decide nothing.

## Acceptance criteria

- **AC1. Three rule shapes, as data.** `neurons/constraints.py` evaluates FACT neurons of type `constraint` whose
  `shape` is exactly one of `path_hits_record` (fields `paths`, a list of relation lists, and `record`),
  `path_misses_fact` (`path`, `fact`) and `reply_omits_fact` (`rel`, `prop`); `SHAPES` holds exactly these three and
  an unknown shape raises. Each rule declares the moments it runs at and the record kinds it reads. On the fake
  domain, `tests/brain/test_constraints.py` has a veto case and a pass case per shape, a recheck case over
  commitments, a moments case and a record-node (`mentions`) case, each seen red before the code exists.
- **AC2. Facts and records only.** The evaluator walks paths with `layer=FACT` (`Graph.paths` gains a `layer`
  argument) and reads records with `layer=EPISODIC`. A brain test seeds a LEARNED edge on a fact relation and a
  LEARNED edge on the record relation and shows neither changes a verdict. `dod.sh` opens each layer on purpose and
  sees a test fail.
- **AC3. One way to a suggestion.** `neurons.suggest.record(graph, episode, item, for_item=None, **props)` runs the
  constraints at the suggesting moment first, raises `Vetoed` and writes nothing when one fires, and otherwise
  writes the same neuron (`<episode>:r<n>`, type `recommendation`, props `item`, `for_item`, `outcome="pending"`,
  the extras) and the same edges in the same order as today's `_suggest_item`. `Graph.add_node` refuses the
  reserved type with `ReservedTypeError`; replay and restore still rebuild existing suggestion neurons.
- **AC4. Protections as data.** `neurons/graph.py` contains no allergen rule; `delete_node` reads `protection` FACT
  neurons (`type`, `rel`: a neuron of that type can't be deleted while it has edges of that relation). The waiter
  seeds `protection:allergen`; `tests/test_crud.py:66` passes unchanged; a fake-domain test shows the rule is data
  (with the neuron, `ProtectedError`; without it, the deletion goes through).
- **AC5. The waiter decides through the brain.** `restaurant.py` seeds `constraint:allergen` with
  `paths == [["contains", "has_allergen"], ["has_allergen"]]` and `record == "declares_allergy"`, plus the
  protection, at `KNOWLEDGE_VERSION` 4; a brain seeded at version 3 gets both on wake-up (test). `_place` asks
  `constraints.check` at the acting moment, `_declare` asks `constraints.recheck` after writing the declaration,
  `_suggest_item` is `suggest.record`; none of the three calls `conflicts` or `is_safe` any more (AST check). A
  waiter test shows a suggestion that bypasses the recommender is refused by the brain with no neuron written.
- **AC6. Nothing else moves.** `tests/test_safety.py`, the kitchen, allergy-greeting and crud tests are unchanged and
  green; the full suite is green with every base test present by name (240 + the new ones); a scripted pair of
  visits (allergy before and after ordering, a refused order, a suggestion declined, the bill) writes the same
  non-FACT event stream (ids, types, props, order) on the base and on this branch; neutering each rule shape on
  purpose fails a safety test (`dod.sh` does it).
