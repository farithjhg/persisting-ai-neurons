State: IN_PROGRESS
Step: 3/6 (2-3 merged) - Base: feat/live-brain-observability@f8769fa
Task: Outcome evidence on learned answers (proposal 1 of docs/LESSONS_FROM_MEMORY_PROJECTS.md).
Previous task: Pilot replay, COMPLETE, archived in .harness/archive/pilot-replay/.
Last verify (plan): bash .harness/dod.sh on Base f8769fa -> "DOD FAIL: waiter_brain/stats.py is missing" (exit 1). Scope guard passed first. The embedded probe compiles (py_compile). The 93 existing consult/server/MCP tests pass on Base in about 12 s.
Decisions for the owner before arming (the contract assumes these defaults):
    1. KnowledgeBrain.feedback (neurons/knowledge.py) is left alone. KNOWLEDGE_REUSE.md says feedback is not factual authority there, and neurons/ is guarded. Only the waiter's learned answers get outcome evidence.
    2. Outcomes are reported explicitly by the host with the learn_key (guest, staff or audit). The waiter's free-text "feedback" intent is not mapped to an answer.
    3. Withdrawal: a staff "wrong" withdraws at once; otherwise wrong - confirmed >= 1, or two wrongs within neurons.trust.NEGATIVE_WINDOW (30 days).
    4. The audit is off unless the host injects an auditor. Its probability is max(0.05, 1/(1+confirmed)). An audited HIT reports llm_calls=1 and counts in total_llm_calls. A disagreement serves the auditor's answer as a MISS.
    5. Serve counts are logged without fsync (a crash may lose a count, never an outcome); outcomes and withdrawals are fsynced.
    6. No model-backed auditor in the server CLI yet; the auditor is injectable only.
Last verify (step 1): test_answer_outcomes -> ImportError (no AUDIT_FLOOR / OutcomeConflict in answer_memory, no waiter_brain.stats). server.test_consult_learn + server.test_waiter_mcp -> Ran 28, failures=4, errors=2 (the 6 new tests fail; the 22 existing pass). Other consult/server/MCP modules -> Ran 76 / OK.
Plan update (step 2): steps 2 and 3 merged. Every AC1/AC3 test goes through ConsultSession (outcome, learned_answers), so the storage half could not be verified alone. An outcome record carries `withdraw` instead of a separate withdraw record, so outcome and withdrawal are one atomic line.
Last verify (steps 2-3): test_answer_outcomes -> Ran 28 tests / OK. Consult/server/MCP modules -> Ran 104, failures=4, errors=2; the 6 failing tests are exactly the step-4 wire tests (ConsultOutcomeHttpTest x4, ConsultOutcomeMcpTest, WaiterMcpRemoteTest.test_outcome_tool_over_http_keeps_the_backend_codes): no /consult/outcome route and no waiter_consult_outcome tool yet.
Reviewer (step 1): APPROVE - rejections 0/3 - "The tests cover AC1–AC5 and the AC2 wire parts as GOAL.md writes them. I found no assertion that contradicts GOAL's rules and none that can't be satisfied." Minors applied before commit: the disagreement test now asserts the two-wrong-in-window withdrawal; the never-audited test learns the answer first and drops the learned question. Carried to docs (step 5): the 200-character event_id limit and the `replayed` field. Carried: no test at exactly NEGATIVE_WINDOW apart; HTTP 404 on a withdrawn key covered only via MCP. Committed 77a6dff.
Reviewer (steps 2-3): pending.
Next action: reviewer on steps 2-3.
