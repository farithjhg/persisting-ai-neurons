# Plan: outcome evidence on learned answers

Each step ends with the reviewer subagent. A step is committed only after the reviewer returns APPROVE.
Unless stated otherwise, tests run from the repo root with:

```
PYTHONPATH=".;tests" .venv/Scripts/python.exe -m unittest -q <modules>
```

1. **Tests first (AC1–AC5).**
   - Write `tests/test_answer_outcomes.py` with at least 20 tests:
     - counters and restart replay, including a pre-change log and a torn line
     - outcome idempotency and conflict
     - each withdrawal rule, plus a negative case where none applies
     - withdrawn → MISS → re-learn
     - audit off; audit rate under a seeded RNG; agree and disagree paths; never-audited turn kinds
     - metrics, including the Clopper-Pearson match against `examples.pilot.report`
   - Append HTTP tests to `tests/server/test_consult_learn.py` (outcome route: 200, 400, 401, 404, 409) and an MCP tool test to `tests/server/test_waiter_mcp.py`.
   - **Verify:** the new tests fail (missing `outcome`, `stats` and so on) while the 93 existing consult tests still pass.
2–3. **Answer memory and consult session (AC1, AC3, AC4, AC5), one step.** Merged during execution: every AC1/AC3 test goes through `ConsultSession` (`outcome`, `learned_answers`), so the storage half cannot be verified on its own.
   - In `waiter_brain/answer_memory.py`: entry counters, `served` and `outcome` log records (an `outcome` record carries `withdraw` when it withdrew the answer, so outcome and withdrawal are one atomic line), replay and backward-compatible loading.
   - `outcome` records are fsynced. `served` records are flushed but not fsynced, so a crash may lose a serve count but never an outcome.
   - Withdrawal rules use `neurons.trust.NEGATIVE_WINDOW`.
   - In `waiter_brain/consult.py`: `outcome()`; skip withdrawn entries when serving; audit sampling with an injected `auditor` and `rng`; `Consult.audited`; audit calls counted.
   - Add `waiter_brain/stats.py` and the new metric keys in `consult_api.consult_metrics`.
   - **Verify:** `test_answer_outcomes` passes, and so do the existing consult tests.
4. **Wire surfaces (AC2).**
   - `consult_api.consult_outcome`
   - `POST /consult/outcome` in `server.py`, with error mapping ValueError → 400, KeyError → 404, conflict → 409
   - The MCP tool `waiter_consult_outcome` (schema, local dispatch, `HttpConsultBackend.ROUTES`)
   - **Verify:** the server and MCP tests pass.
5. **Docs (AC6).**
   - `docs/FUNCTIONAL-DOCUMENTATION.md` and `README.md`: the outcome endpoint, the three withdrawal rules, the audit (off unless injected), the new metrics and their limits.
   - Mark proposal 1 as implemented in `docs/LESSONS_FROM_MEMORY_PROJECTS.md`.
   - **Verify:** `bash .harness/dod.sh` passes; the reviewer checks the docs match the code.
6. **Final review.** The reviewer reads the full diff against Base, and `bash .harness/dod.sh` passes. The full test suite is run once for information; known Windows failures are listed in `KNOWLEDGE_REUSE.md`.
