# Goal: a constrained record can't silently veto nothing, and a refused open writes nothing

An episode record that a path constraint reads is refused when it mentions a neuron of a type that the constraint's
paths can never end at. A refused `open_episode` writes nothing and uses up no id.

Task type: **bug fix** (two bugs in `neurons/episodes.py`, found by using the brain from Claude Code). Evidence:
`docs/validation/NEURONS_IN_CLAUDE_CODE.md`, findings 1 and 2.

## The bugs

1. **Wrong-type mention.** `constraint:task-scope` is `path_hits_record`, with paths `[["in_scope"]]` and record
   `must_not_change`. Its paths end at `scope:` neurons (`area:X -in_scope-> scope:X`).
   - `record(ep, "must_not_change", mentions=["area:apps"])` is accepted, because `area:apps` exists.
   - `commit(ep, "area:apps")` then succeeds: the record vetoes nothing.
   - The 0.3.0 guard in `EpisodeBrain.record` (its comment: "a mention no path can reach would veto nothing,
     silently") only checks that a mention exists.
2. **Refused open leaves a trace.** `open_episode(kind, context={"task": "<not a FACT neuron>"})` raises
   `ValueError`, but before that it writes `episodes:counter`. The log gains an event, and the next open of that kind
   skips an id: `t:0001` refused, then `t:0002`. The same happens over HTTP (400, then `probe:0002`) and MCP.

## Definitions

- **Reaching rule of a kind K**: an enforced constraint whose `record` is K and which has `paths`. That means a
  0.2.0 / `path_hits_record` rule, or a `path` rule with `record`. Rules that read K only through an
  `episode.records[...]` reference in another shape are not reaching rules.
- **End types of a reaching rule**: the `type`s of FACT neurons that are the destination of a FACT synapse whose
  relation is the last relation of one of the rule's paths. They are computed from FACT synapses only, never from
  learned ones.
- **Expected types of K**: the union of the end types of all of K's reaching rules.

## Scope

**May change**
- `neurons/episodes.py`: `EpisodeBrain.record`, `EpisodeBrain.open_episode`, and new module-level private helpers
  (names starting with `_`). Nothing else in the file.
- `neurons/README.md` (the `record` and `open_episode` rows, plus at most one paragraph) and `neurons/CHANGELOG.md`
  (0.3.0's Fixed or Changed section).
- New test files `tests/brain/test_record_reach.py` and `tests/server/test_record_reach_api.py`.
- `.harness/**`, and `docs/validation/**` (this task's evidence).

**Must not change**
- Any other file, including `neurons/server.py`, `neurons/mcp.py` and `docs/CONSTRAINT_CONTRACT.md`. The fix lives in
  the engine, so HTTP and MCP inherit it through their existing `ValueError` → `bad_request` mapping.
- Any existing test: no line removed or changed.
- Constraint evaluation (`violations`, `suggest`, `commit` vetoes) and what a declaration stores.

## Non-goals
- **Exact reachability.** The check is by type. A guest may declare `allergen:sesame` when no dish on today's menu
  reaches it: the record is valid and must veto a sesame dish added later.
- Kinds read only by `membership`, `compare`, `count`, `required` or `scope` rules.
- The other findings in the report: local pack load, consult over MCP, inline-candidate priors, path-to-neuron
  lookup, and hooks.

## Acceptance criteria

1. **AC1 — Wrong type refused.**
   - A record of kind K mentioning an existing neuron whose type is not among K's expected types raises
     `ValueError`, when the expected types are non-empty.
   - The message names K, the mention, the mention's type and the expected types.
   - It writes nothing: `graph.seq` is unchanged and the episode has no new record.
   - The same call is 400 `bad_request` over HTTP and `bad_request` over MCP.
2. **AC2 — Right type still works.**
   - A mention whose type is expected is accepted and vetoes as before (`scope:apps` vetoes `area:apps`).
   - A mention of an expected type that no path reaches today is accepted, because the check is by type, not by
     reachability. Example: `allergen:sesame`, when no dish reaches it.
   - With two reaching rules for K, a mention matching either rule's end types is accepted.
3. **AC3 — Nothing to judge by.**
   - When K's expected types are empty (no FACT synapse with a last relation yet), mentions are accepted as today.
   - Kinds with no reaching rule are unchanged: a kind no constraint reads, and a kind read only through a reference
     by a non-path shape.
   - The existence check and the case check are unchanged.
4. **AC4 — A refused open writes nothing.**
   - `open_episode` with a `context.task` that is not an existing FACT neuron raises `ValueError` with `graph.seq`
     unchanged.
   - The next successful open of that kind gets the id it would have got with no refused call (`t:0001`).
   - Over HTTP: 400, and the next `POST /episodes` returns `<kind>:0001`.
   - A valid `context.task` behaves as before.
5. **AC5 — Docs and tests.**
   - `neurons/README.md` (the `record` row or its paragraph) and `neurons/CHANGELOG.md` state both rules.
   - `tests/brain/test_record_reach.py` has at least 8 tests and `tests/server/test_record_reach_api.py` at least 3.
     They cover AC1 to AC4, and they fail on Base where the behaviour is new.
   - `bash .harness/dod.sh` passes, and the full suite passes under the repository venv.
6. **AC6 — Scope.** Only the files under "May change" differ from Base. Inside `neurons/episodes.py`, only
   `EpisodeBrain.record`, `EpisodeBrain.open_episode` and new `_` helpers differ.
