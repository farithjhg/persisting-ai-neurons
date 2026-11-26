# Goal: a `path` rule with `expect: "absent"` can be declared with `against` instead of `record`

`declare_constraint` (and so `PUT /admin/constraints/<id>` and `python -m neurons.pack check|load`) accepts an
expect-absent `path` rule that names its targets with `against` and has no `record`. The evaluator and the
`enforced` flag already handle that rule; only the declaration refuses it.

Task type: bug fix.

## The bug (reproduced on Base eaf438e)

```python
declare_constraint(g, "constraint:human-only", paths=[["guarded_as"]], shape="path", expect="absent",
                   against="guard:human-only", owner="usecase:repo", on_fail="refuse")
# ValueError: record kind must be a non-empty string, got None
```

- `_rule` in `neurons/episodes.py` (lines 109-111) calls `_name(record, "record kind")` for every expect-absent rule.
- `_enforced_by` (line 134) already treats `record` **or** an `against` that is a string or a list as enforced.
- `_evaluate_rule` (lines 407-413) already evaluates `against` through `_resolve_ref` when there is no `record`.
- The admin route passes the body to the library, so the same rule is a 400 `bad_request` over HTTP and fails
  `python -m neurons.pack check`.
- The contract's own example in `docs/CONSTRAINT_CONTRACT.md` ("Ownership and versioning") is exactly such a rule,
  and is refused today.

Why now: the blocked task on `claude/session-recovery-071dc2` (the repo brain, `examples/repo_brain/`) fixes
`constraint:human-only` as `{"shape":"path","expect":"absent","paths":[["guarded_as"]],"against":"guard:human-only",
"on_fail":"refuse"}`. That task may not change `neurons/`, so this fix lands first and that task resumes unchanged.

## Scope

**May change**
- `neurons/episodes.py`: `_rule` (the expect-absent branch) and the `declare_constraint` docstring. Nothing else.
- Tests, appended only: `tests/brain/test_constraint_form.py`, `tests/server/test_admin_rules.py`.
- Docs: `docs/CONSTRAINT_CONTRACT.md`, `neurons/README.md` (the `declare_constraint` paragraph), and
  `neurons/CHANGELOG.md` (one bullet under 0.3.0 → Fixed).
- `.harness/` (this task's files).

**Must not change**
- Every other file under `neurons/`, including `server.py`, `pack.py`, `mcp.py` and the rest of `episodes.py`
  (`_enforced_by`, `_evaluate_rule`, `_resolve_ref`, `constraints`).
- `examples/` (in particular `examples/repo_brain/`, which is not on this branch), `waiter_brain/`, `clients/`,
  `infra/`, `deploy/`, `apps/`, `server/`.
- Any existing test: existing test files may only gain lines.
- The branch `claude/session-recovery-071dc2`.

## Non-goals
- Changing how any rule is evaluated, listed or replayed.
- Refusing a rule that gives both `record` and `against`. Existing tests declare such rules
  (`tests/brain/test_constraint_form.py` with `against="episode.records"`, `tests/server/test_admin_rules.py` with
  `against="x"`); they keep working and `record` keeps winning in evaluation, as today.
- Checking that an `against` reference names an existing neuron or record kind (no rule kind checks that today).
- `present` / `all_in` validation, and the other five shapes.

## Rules this task fixes
- `shape="path", expect="absent"` needs **at least one** of:
  - `record`: as today, a non-empty string. A `record` that is given but empty or not a string is still refused,
    even when `against` is also given.
  - `against` (when there is no `record`): a non-empty string, or a non-empty list of non-empty strings.
- With neither (or with no `record` and an `against` that is `""`, `[]`, a list holding a non-string or `""`, a
  number, or a map), the declaration raises `ValueError` naming both `record` and `against`, and writes nothing.
  Over HTTP that is 400 `bad_request` with nothing logged.
- An against-only rule is stored as given, with no `record` key: `{"shape": "path", "expect": "absent", "paths":
  [...], "against": ..., ...}`. `constraints()` lists it with `enforced: True`.
- `shape="path_hits_record"` (and no shape) keeps requiring `record`, `against` or not.
- Every declaration accepted on Base is accepted with the same stored props, and the 0.2.0 listing form (no
  `enforced` key for a plain `path_hits_record` call) is unchanged.

## Acceptance criteria
1. **Library.** The call above returns `"constraint:human-only"`. The neuron's props are exactly the given fields
   with no `record` key, `constraints()` lists it with `enforced: True`, and an `against` list of neuron ids is
   accepted the same way. Pinned by new tests in `tests/brain/test_constraint_form.py`, seen failing on Base.
2. **Veto with no records.** In an `EpisodeBrain` episode with no records at all, an item with a FACT path
   `guarded_as -> guard:human-only` is vetoed by `suggest` (its reason names the constraint) and `commit` raises
   `Vetoed`. An item without that path is the winner and commits. The rule survives a replay of the log.
3. **HTTP.** `PUT /v1/brains/<name>/admin/constraints/constraint%3Ahuman-only` with the against-only body answers 201
   with the body plus `id` and `enforced: true`, and `GET` returns the same. An episode opened over HTTP with no
   records gets the veto. The neither-given body is 400 `bad_request` and writes nothing. New tests in
   `tests/server/test_admin_rules.py`, seen failing on Base (the 201 ones).
4. **Refusal.** Neither `record` nor `against`, and each malformed `against` listed above, raise `ValueError` and
   leave `g.seq` unchanged. `path_hits_record` with `against` only is still refused.
5. **Nothing else moves.** Every existing test passes unchanged. The legacy call and a v1 call with both `record`
   and `against` store the same props as on Base. Only the files under "May change" differ from Base.
6. **Docs.** `docs/CONSTRAINT_CONTRACT.md` and `neurons/README.md` say an `absent` rule takes `record` or
   `against`, and that one with neither is refused. `neurons/CHANGELOG.md` 0.3.0 → Fixed has a bullet for it.
