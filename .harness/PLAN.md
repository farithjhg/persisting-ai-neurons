# Plan

Task type: feature (new brain modules with tests seen red first) with a refactor constraint on the waiter (no
behaviour change: same replies, same events). Reviewer: for every AC a test seen failing first and none weakened; the
waiter diff limited to the three methods and one helper; the event stream of the probe visits identical to the base;
the evaluator reads FACT and EPISODIC only.

Guardrails (nxl-ea): no rule fires. The task adds in-process library code: no endpoint, service call, queue, store or
new copy of personal data; the constraint and protection neurons are additive FACT data in the existing event log,
written by the existing knowledge upgrade. ADVISE ARCH-DEC-02 (reversible but consequential: the rule-shape vocabulary,
names and fields, is what every later use case seeds): its record is `docs/BRAIN_SERVER_DESIGN.md`, "Constraints as
data", which this task implements as written.

Base: `brain-server-task-2@7b758b054a9a7d9ee0dc239459e1f96235590991` (cut from `brain-server-task-1`).

## Step 1 — Graph primitives: `paths` with a layer, the reserved type, protections as data
What: tests first, in `tests/brain/test_graph.py`: `paths(start, rels, layer=FACT)` ignores a LEARNED edge on
`works_on`/`carries` while `paths(start, rels)` still returns every layer; `add_node` of the reserved type raises
`ReservedTypeError` while replay/restore rebuild one; `delete_node` honours a `protection` FACT neuron (fake
`protection:hazard`: `type="hazard"`, `rel="carries"`: `ProtectedError` with cascade while the edge exists) and goes
through without the neuron. Then `neurons/graph.py`: `paths(self, start, rels, layer=None)` passing `layer` to `out`;
`RESERVED_TYPES = frozenset({"recommendation"})`, `ReservedTypeError`, checked in `add_node` only (`_apply`, replay,
`restore` untouched); `delete_node` loops over `find(type="protection", layer=FACT)` and raises `ProtectedError`
when the node's type matches and an incident edge has the protected relation. The allergen literal stays until step 3
so `tests/test_crud.py:66` keeps passing. `tests/brain/fakes.py` gains `seed_rules(g)` (the existing `seed` is
byte-identical: `test_graph.py:161` counts its 8 FACT nodes): the protection, the facts the constraint tests need
(`material:plywood -bonded_with-> material:resin`, `skill:sanding`, `task:finish -requires-> skill:sanding`,
`check:finish` with `answer`, `task:finish -checks-> check:finish`) and the three constraint neurons of step 2.
`neurons/__init__.py` exports `ReservedTypeError` and `RESERVED_TYPES`.
Files: `neurons/graph.py`, `neurons/__init__.py`, `tests/brain/test_graph.py`, `tests/brain/fakes.py`.
Verify: the new tests fail first (`TypeError: paths() got an unexpected keyword`, no `ReservedTypeError`, no
`ProtectedError` from data); then `python3 -m unittest discover -s tests/brain -t tests` is `OK`; the full suite is
`OK` with `Ran` >= 243; `git diff <base> -- tests/brain/fakes.py` shows additions only.

## Step 2 — `neurons/constraints.py` and `neurons/suggest.py`
What: `tests/brain/test_constraints.py` first (red: `ModuleNotFoundError`), at least 12 tests on the fake domain:
`path_hits_record` vetoes resin once the job records `cannot_handle` fumes (both path lengths: `[carries]` for resin,
`[bonded_with, carries]` for plywood) and allows oak; the record read through a record node
(`job -cannot_handle-> job:0001:d001 -mentions-> hazard:fumes`); `path_misses_fact` vetoes `task:finish` while
`skill:sanding` is not recorded as `mastered` and allows it once it is, by the episode or by its `subject` neuron's
FACT edges; `reply_omits_fact` vetoes a reply containing the `answer` of what the current task `checks` and allows
another; moments (a rule declaring `moments=["acting"]` is not consulted at suggesting); `recheck` returns the vetoes
per commitment (`<commitment> -of-> target`) after a change and nothing for safe ones; a LEARNED edge on `carries`
and a LEARNED edge on `cannot_handle` change no verdict; an unknown shape raises `ValueError`; `SHAPES` is exactly the
three; `suggest.record` raises `Vetoed` and writes no neuron and no edge, and otherwise writes `job:0001:r001` of
type `recommendation` with `item`, `for_item`, `outcome="pending"` and the extra props, and the edges `recommended`,
`suggests`, `for` in that order; a recorded suggestion survives a restart. Then the modules. `constraints.py`:
`SUGGESTING`, `ACTING`, `CHANGED`, `REPLYING`; `Veto(constraint, subject, witness, reason)`; `Vetoed(Exception)` with
`.vetoes`; `_walk(g, start, rels)` -> `g.paths(start, rels, layer=FACT)`; `_recorded(g, episode, rel)` -> the FACT
neurons reached by `episode -rel-> x` (EPISODIC) and, when `x` is an EPISODIC record, `x -mentions-> fact`, plus
`subject -rel-> fact` (FACT) when the episode's props name a `subject`; `SHAPES = {name: function}`; `rules(g, moment)`
(constraint neurons whose `moments` include it; a rule with no `moments` runs at the shape's defaults: the path shapes
at suggesting, acting and changed, the reply shape at replying); `check(g, episode, subject, moment)`,
`recheck(g, episode, kind, commitments)` (only rules whose `reads` include `kind`), `check_reply(g, episode, text)`.
Dispatch goes through `SHAPES`, `_walk` and `_recorded` as module globals at call time, so `dod.sh` can neuter them.
`suggest.py`: `SUGGESTION_TYPE = "recommendation"`; `record(g, episode, item, for_item=None, rel="recommended",
**props)` runs `check(..., SUGGESTING)`, raises `Vetoed`, else inside `g.lock` emits the node through the graph's
internal event path (the one place that may create the reserved type), then the three edges, and returns the id.
Files: `neurons/constraints.py`, `neurons/suggest.py`, `neurons/__init__.py`, `tests/brain/test_constraints.py`,
`tests/brain/fakes.py` (the constraint neurons of `seed_rules`, if not already placed in step 1).
Verify: red first; brain tests `OK` in isolation (the dod snippet) with >= 59 tests; full suite `OK`; the dod
mutation loop restricted to `brain.test_constraints` fails for each of the five mutants (three shapes, open walk
layer, open record layer).

## Step 3 — The waiter seeds its rule and protection; the literal leaves the graph
What: `waiter_brain/restaurant.py`: `KNOWLEDGE_VERSION = 4`; `_seed_rules(graph)` writes `constraint:allergen`
(type `constraint`, FACT: `shape="path_hits_record"`, `paths=[["contains", "has_allergen"], ["has_allergen"]]`,
`record="declares_allergy"`, `reads=["declares_allergy"]`, `moments=["suggesting", "acting", "changed"]`) and
`protection:allergen` (type `protection`, FACT: `type="allergen"`, `rel="has_allergen"`), called from `seed` and from
`_upgrade` when `version < 4`. `neurons/graph.py` drops the allergen branch of `delete_node`. `tests/test_safety_rules.py`
(new): the seeded rule has both paths and the record kind; the protection neuron exists and
`delete_node("allergen:nuts", cascade=True)` raises `ProtectedError`; a brain seeded at version 3 (the
`KnowledgeUpgradeTest` pattern with `KNOWLEDGE_VERSION` patched to 3) has both neurons after wake-up and the upgrade
happens once.
Files: `waiter_brain/restaurant.py`, `neurons/graph.py`, `tests/test_safety_rules.py`.
Verify: removing the literal first turns `tests/test_crud.py:66` red; after the seed it is green again; the new tests
were red before the seed; full suite `OK`; `grep -ci allergen neurons/graph.py` prints 0.

## Step 4 — `_place`, `_declare` and `_suggest_item` decide through the brain
What: `waiter_brain/waiter.py` imports `constraints` and `suggest` from `neurons`. `_place`: `bad` comes from
`constraints.check(self.g, vid, item, ACTING)` turned into `{allergen: [sources]}` by a new private helper
`_found(vetoes)` (a witness path of three ids names the ingredient, of two means "itself"), so `_conflict_text` and
every reply are unchanged. `_declare`: after writing the `declares_allergy` edges, `constraints.recheck(self.g, vid,
"declares_allergy", [line ids of self._ordered_lines(vid)])`; each commitment with vetoes is cancelled with its
unserved tickets exactly as today. `_suggest_item`: `_expire_pending` then `return suggest.record(self.g, vid, item,
target, **why)`; `Vetoed` propagates (today a `ValueError` nobody catches). `safety.py` and `recommender.py` untouched.
`tests/test_safety_rules.py` gains: calling `_suggest_item` with the brownie for a table that declared nuts raises
`Vetoed` and leaves no `recommended` edge; a LEARNED `has_allergen` edge from the lemon sorbet to nuts does not refuse
the sorbet, and a LEARNED `declares_allergy` edge cancels nothing.
Files: `waiter_brain/waiter.py`, `tests/test_safety_rules.py`.
Verify: the new tests red first (`ValueError` instead of `Vetoed`); full suite `OK`; the dod probe (two scripted
visits) prints the same non-FACT event stream on the base checkout and here; the dod mutation loop over
`test_safety` + `brain.test_constraints` fails for all five mutants; the dod AST check: `_place`, `_declare`,
`_suggest_item` call no `conflicts`/`is_safe` and call `check`, `recheck`, `record`.

## Step 5 — README, package docstring, final review
What: `README.md` layout gains `constraints.py` and `suggest.py` under `neurons/`, rewords `safety.py` (allergen
explanations and names; the rule itself is a constraint neuron) and updates the test counts and the quick-start
comments; `neurons/__init__.py` docstring names constraints and suggestions.
Files: `README.md`, `neurons/__init__.py`.
Verify: `bash .harness/dod.sh` -> `DOD PASS`. Final: reviewer on the full diff against the base.
