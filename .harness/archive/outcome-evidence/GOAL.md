# Goal: outcome evidence on learned answers

Every learned consult answer records how often it was served and whether it was right. Wrong answers are withdrawn by fixed rules, and an optional audit occasionally checks a learned answer against a fresh one. The brain can then report a measured wrong rate for answers it gives without the LLM.

Source: proposal 1 in `docs/LESSONS_FROM_MEMORY_PROJECTS.md`. It brings Hippo's right/wrong marking (`netWrong`) and vCache's per-answer audit sampling.

## Scope

**May change**
- `waiter_brain/answer_memory.py`: entry counters, new log records, replay, withdrawal.
- `waiter_brain/consult.py`: `outcome()`, the audit on learned-answer hits, metrics.
- `waiter_brain/consult_api.py`, `waiter_brain/server.py` (`POST /consult/outcome`), `waiter_brain/mcp.py` (tool `waiter_consult_outcome`, local and `--url` backends).
- New `waiter_brain/stats.py` (Clopper-Pearson upper bound).
- New test file `tests/test_answer_outcomes.py`.
- New tests appended to `tests/server/test_consult_learn.py` and `tests/server/test_waiter_mcp.py`. No existing test is edited or removed.
- Docs: `docs/FUNCTIONAL-DOCUMENTATION.md` (learned answers section), `README.md` (consult section), and the status line of proposal 1 in `docs/LESSONS_FROM_MEMORY_PROJECTS.md`.

**Must not change**
- `neurons/` (the generic brain, including `knowledge.py` and `trust.py`; its constants are imported, not edited).
- `clients/`, `infra/`, `deploy/`, `apps/`, `examples/`.
- Any existing test.

## Non-goals
- **`KnowledgeBrain.feedback`.** It stays as it is. `KNOWLEDGE_REUSE.md` defines feedback as "not factual authority" there, so letting it withdraw knowledge items is a separate design decision.
- **Inferring outcomes from the waiter's `feedback` intent.** A guest's "that was wrong" can't be tied to one learned answer reliably. The host reports outcomes explicitly, with the `learn_key` it was given.
- **A model-backed auditor wired into the server CLI.** The auditor is an injected callable, like the resolver. No live model is called or tested in this task.
- **Matching reworded questions** (proposal 3), and any change to the learn key or to allergen handling.

## Rules this task fixes
- **Outcome.** `outcome(key, event_id, verdict, source)` with `verdict` ∈ {`confirmed`, `wrong`} and `source` ∈ {`guest`, `staff`, `audit`}.
  - It is idempotent on `(key, event_id)`. Sending the same `event_id` again with a different verdict is a conflict.
  - It applies only to a live, non-withdrawn entry. Otherwise it raises `KeyError`.
- **Withdrawal.** Checked after every `wrong`; the first matching rule gives the reason.
  1. `staff` marks it wrong → `staff-correction`.
  2. `wrong − confirmed ≥ 1` → `net-wrong` (Hippo's rule).
  3. Two `wrong` outcomes less than `neurons.trust.NEGATIVE_WINDOW` apart → `two-wrong-in-window` (the trust ladder's rule, using the imported constant).
- **After withdrawal.** The entry is never served again, and the same question becomes a learnable MISS that issues a new `learn_key`.
  - Learning it again creates a new entry with zero counters.
  - The withdrawn history stays in the log.
- **Injection.** `ConsultSession(..., auditor=None, rng=None)` and `brunchit_consult(..., auditor=None, rng=None)`. A missing `rng` means `random.Random()`.
- **Audit.** Only when an `auditor` is injected, and only on a learned-answer HIT.
  - Probability is `max(AUDIT_FLOOR, 1 / (1 + confirmed))` with `AUDIT_FLOOR = 0.05`, drawn from an injectable `random.Random`.
  - The auditor receives `{"question", "learned_answer", "context_slice"}` and returns `{"agree": bool, "answer": str}`.
  - **Agree:** records `confirmed`. The turn stays a HIT with the learned answer, `llm_calls=1`, `audited=True`.
  - **Disagree:** records `wrong` and applies the withdrawal rules. The turn is a MISS with reason `audit-disagreement` and the auditor's answer, `llm_calls=1`. The resolver is not called.

## Acceptance criteria
1. **AC1 Counters.**
   - Each learned answer carries `served`, `confirmed`, `wrong`, `last_served` and `state` (`live` | `withdrawn`), plus `withdrawn_reason` when withdrawn.
   - Every learned-answer HIT increments `served`.
   - All of it is rebuilt identically from the JSONL log after a restart.
   - A log written before this change loads with zero counters, and a torn last line is still skipped.
2. **AC2 Outcome API.**
   - `ConsultSession.outcome` is reachable through `consult_api.consult_outcome`, `POST /consult/outcome` (consult token, 401 without it) and the MCP tool `waiter_consult_outcome` (local and `--url` backends).
   - It returns the entry's counters and state.
   - Error statuses: bad input → 400, unknown or withdrawn key → 404, conflicting replay of an `event_id` → 409.
3. **AC3 Withdrawal.** Each of the three rules withdraws with its reason, and nothing else withdraws.
   - A withdrawn answer is not served: the next identical question is a MISS with a `learn_key`.
   - Re-learning serves the new answer with zero counters.
   - `learned_answers()` lists withdrawn entries with their state and reason. `answers_learned` counts live entries only.
4. **AC4 Audit.**
   - With no auditor there are no extra calls, and existing behaviour is byte-for-byte unchanged (existing consult tests pass unedited).
   - With an auditor and a seeded RNG, the audit rate follows the formula above.
   - Both agree and disagree paths behave exactly as specified.
   - Allergen-guard, menu-fact, service-flow and live-state turns are never audited.
5. **AC5 Metrics.** `consult_metrics` adds the following, computed from the persisted counters so they survive a restart:
   - `audits`, `audit_disagreements`, `answers_withdrawn`, `outcomes_confirmed`, `outcomes_wrong`
   - `wrong_rate` = wrong / (confirmed + wrong), 0.0 when there are none
   - `wrong_rate_upper_95`: one-sided Clopper-Pearson, equal to `examples.pilot.report.clopper_pearson_upper` within 1e-9

   `total_llm_calls` includes audit calls. The existing metric keys are unchanged.
6. **AC6 Scope and docs.**
   - The guarded paths are unchanged and the existing consult, server and MCP tests pass.
   - The docs describe the outcome endpoint, the withdrawal rules, the audit and the new metrics.
   - Proposal 1 in `docs/LESSONS_FROM_MEMORY_PROJECTS.md` is marked as implemented.
