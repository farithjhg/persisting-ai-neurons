# Plan: expect-absent with `against`

Base: `claude/absent-against-fix` @ eaf438e (main's tip, `Feat/live brain observability (#11)`).
Python: the dod uses `$PYTHON`, else `.venv`, else `python3`. Test runs set `PYTHONPATH=.:tests`.

## Step 1 — Tests first (verify-first)
- **What.** Append, never edit:
  - `tests/brain/test_constraint_form.py`: a class `AbsentAgainstTest` with at least 5 tests:
    - AC1: the against-only call (string), exact props with no `record`, listed with `enforced: True`, and an
      `against` list of neuron ids.
    - AC2: an `EpisodeBrain` episode with no records. `suggest` vetoes the guarded item, `commit` raises `Vetoed`,
      and the other item wins and commits. Plus a replay through `BrainDir().wake()`.
    - AC4: neither given, and each malformed `against` (`""`, `[]`, `[""]`, `[3]`, `3`, `{"a": 1}`) → `ValueError`,
      `g.seq` unchanged. `path_hits_record` with `against` only → `ValueError`.
    - AC5: a v1 rule with both `record` and `against` still stores both, as on Base.
  - `tests/server/test_admin_rules.py`: a class `AbsentAgainstOverHttpTest(RulesTest)` with at least 3 tests:
    - AC3: PUT 201 and GET give the same body.
    - AC3: an episode over HTTP with no records. `suggest` vetoes the guarded item and `commit` is refused, with
      the status the existing visit test uses for a veto.
    - AC3: the neither-given body → `refused(400, "bad_request", ...)`.
- **Verify.** `python3 -m unittest -q brain.test_constraint_form server.test_admin_rules` on Base. The new
  declaration and veto tests fail with `ValueError` / 400. The refusal tests and the both-given test pass on Base
  already (they pin existing behaviour). Every existing test passes. Paste the counts into STATUS.md.

## Step 2 — The fix in `_rule`
- **What.** In `neurons/episodes.py` `_rule`, replace the single `_name(record, "record kind")` gate:
  - When `record is not None`, or the shape is `path_hits_record`: `_name(record, "record kind")` and store `record`,
    as today.
  - Otherwise, when `expect == "absent"`: require `fields["against"]` to be a non-empty string or a non-empty list of
    non-empty strings. Else raise `ValueError("a path rule with expect 'absent' needs a record kind or an against
    reference, got record=None and against=...")`.
  - No other line changes. `_enforced_by` and `_evaluate_rule` are untouched.
  - Update the `declare_constraint` docstring ("and ``record`` or ``against`` for ``absent``").
- **Verify.** Step 1's modules → all OK. `bash .harness/dod.sh` gets past the tests and the probe, and stops at docs.

## Step 3 — Docs
- **What.**
  - `docs/CONSTRAINT_CONTRACT.md`: in the `path` row or just under the table, say that `absent` takes `record` (a
    record kind) or `against` (a reference or a list), `record` wins when both are given, and a rule with neither is
    refused.
  - `neurons/README.md` (lines ~257-258): the same in one sentence.
  - `neurons/CHANGELOG.md`, 0.3.0 → Fixed: one bullet. A `path` rule with `expect: absent` declared with `against`
    and no `record` was refused (`ValueError`, 400 over HTTP), although the engine lists it as enforced and
    evaluates it; it is now accepted, and one with neither is still refused.
- **Verify.** `bash .harness/dod.sh` → DOD PASS.

## Step 4 — Final review
- **What.** The reviewer subagent on the full diff vs eaf438e. Information only, not a gate: the full suite
  `python3 -m unittest discover -s tests -t tests`, with results pasted into STATUS.md.
- **Verify.** dod.sh green and the reviewer's verdict APPROVE, quoted in STATUS.md. Then State: COMPLETE. The blocked
  `claude/session-recovery-071dc2` task can rebase onto it once this is merged; this task doesn't touch that branch.
