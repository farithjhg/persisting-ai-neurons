# Plan: Knowledge Reuse Pilot

Base: feat/live-brain-observability@31b3455.
The human approved the direction, not the frozen checks in this new packet. Execution starts only after the human promotes these files to `.harness/`, arms approval, and confirms the new gate.

## Local Hypothesis

The current `EpisodeBrain.close_episode` only reinforces declared relationship weights, and `query_graph` only searches existing fact structures. A separate lifecycle-aware resolver can answer a validated, scoped policy request with zero responder calls while returning refresh/clarify/reason for unsafe reuse. The cheapest discriminating check is an in-memory test that observes a policy interaction, refuses to answer while it is a candidate, publishes it, answers, then refuses reuse after revocation or expiry. The baseline lacks `neurons.KnowledgeBrain`, so the proposed DOD must currently fail before implementation.

## Steps

1. **Contract and red lifecycle tests (AC1, AC2, AC3).**
   Files: `docs/KNOWLEDGE_REUSE.md`, `tests/brain/test_knowledge.py`, existing `tests/brain/fakes.py` only if required.
   Define exact request and response schemas for `KnowledgeBrain.observe`, `publish`, `revoke`, `resolve`, and `feedback`; choose a minimal declarative representation for validated claims and bounded procedures. Pin trust and visibility requirements, identity conflict handling, source revisions, stable keys, validity timestamps, and bounded evidence before implementation. Reuse Clock and BrainDir. Tests must initially fail against Base, beginning with the local hypothesis above. Add attack cases before writing the corresponding behavior. No LLM/network dependency in core tests.
   Verify: `python -m unittest discover -s tests/brain -t tests -p test_knowledge.py` fails for the missing feature; reviewer checks coverage and the proposed contract against GOAL. No step approval is claimed merely because a red test exists.

2. **Persisted knowledge acquisition and lifecycle (AC1, AC3).**
   Files: `neurons/knowledge.py`, `neurons/__init__.py`, `tests/brain/test_knowledge.py`; minimal query/read protection if necessary.
   Implement schema validation before writes, idempotent observations, candidate state, explicit publication, revisions/dependencies, supersession, revocation, expiration, and factual authority independent of feedback. Use Graph public mutations and the existing snapshot format. Avoid storing derived state that cannot be reconstructed. Reserved knowledge types must not be mistaken for ordinary usable facts by legacy queries. Do not embed restaurant/returns vocabulary in core.
   Verify: lifecycle tests pass, restart and compaction tests pass, the unchanged graph/store/episode tests pass; reviewer examines partial-write risks, source spoofing, and alternate read paths.

3. **Resolution and context (AC2, AC3).**
   Files: `neurons/knowledge.py`, `tests/brain/test_knowledge.py`, `examples/returns/` adapters/declarations and acquisition fixtures.
   Implement the four resolution decisions with fail-closed applicability, scope, conflict and validity checks. Exact and structured lookup are the deterministic baseline. Semantic candidate providers are an adapter interface, with parity tests showing that fabricated/high-similarity candidates cannot bypass validation. Implement the returns workflow in its adapter, including authoritative policy extraction from structured source responses and an extraction-provider boundary for conversational evidence. Keep candidates distinct from approved evidence. Reuse authorized episode context for follow-ups; do not persist rendered answers as universal truth. No general NLP claim from a controlled fixture.
   Verify: all four decisions and denial cases; deterministic conversation acquisition replay; independent expected eligibility values; no responder calls on safe direct-answer cases. Review phase before adding transports.

4. **HTTP, MCP, and authorization boundaries (AC3, AC4).**
   Files: `neurons/server.py`, `neurons/mcp.py`, `tests/server/test_knowledge.py`, `tests/server/support.py` if necessary, existing MCP tests additively.
   Add observation/resolution/feedback operations for trusted backend callers and publication/revocation operations under admin authorization. Define exact routes and tool schemas in the contract first. Bind tenant to the served brain. Validate body fields and limits; preserve the existing lock, error, timeout and logging patterns. Do not trust user text as backend identity. Test requests without tokens, swapped tokens, cross-subject references, malicious candidate IDs, and inference through error text. Test two separate brain servers and restart persistence. No extra public endpoints to read unfiltered candidates.
   Verify: new HTTP/MCP integration tests fail first then pass; existing auth/query/route/MCP tests remain green. Reviewer checks all new and legacy ways to retrieve knowledge.

5. **TypeScript consumer and end-to-end reuse (AC4).**
   Files: `clients/typescript/src/index.ts`, existing test fixtures/client/e2e test files, client README.
   Add typed discriminated decision responses and knowledge methods. Test encoded IDs, token selection, retries, idempotency payload conflicts and no retry of unsafe operations. Extend the existing disposable Python server fixture for acquisition, publication, follow-up, refresh, replay and revocation. A client must not need to read every graph fact to resolve a request.
   Verify: `npm --prefix clients/typescript test`, including existing tests; reviewer validates wire parity and safe retries.

6. **Held-out experiment and measured economics (AC5).**
   Files: `examples/returns/evaluate.py`, distinct acquisition/evaluation fixture files, `tests/brain/test_reuse_evaluation.py`.
   Author at least 24 held-out cases independently of resolver branching and keep expected results outside production logic. Add an offline standard-library runner that checks both paths against the same oracle and reports cold/warm routing and actual instrumented operations. Include acquisition/maintenance counts; no synthetic token/dollar estimates presented as measured usage. Test the runner's accounting and nonzero exit when quality, safety, or warm-call gates fail. Include an optional explicit-budget live runner using adapters and provider-reported usage; missing credentials/budget skips live work visibly and never grants product-readiness status. Run the live comparison only after the human authorizes a concrete budget.
   Verify: `python -m unittest discover -s tests/brain -t tests -p test_reuse_evaluation.py`; `python examples/returns/evaluate.py --offline --check`; failure injection proves the evaluator cannot pass empty cases, copied expected results, or silent fallback leaks. Reviewer distinguishes routing proof from live economic evidence.

7. **Compatibility, readiness report, and final review (AC6).**
   Files: existing packaging test for Windows path portability, documentation, README/changelog, `.harness/STATUS.md` and PLAN progress only.
   Correct `venv/bin/python` selection to use `Scripts/python.exe` on Windows while preserving packaging assertions. Run full Python and TypeScript tests and the console's non-browser tests; do not update UI or real brain data. Record measured evidence, skipped external requirements, baseline defects, and the remaining production gates. Run the frozen DOD and obtain a final independent reviewer verdict against Base. A green pilot does not close the live-economic or production-security gates.
   Verify: `python -m unittest discover -s tests -t tests`, `npm --prefix clients/typescript test`, `npm --prefix apps/console test`, and `bash .harness/dod.sh`. Reviewer must approve the complete diff. Report any environmental test blocker rather than dropping its assertions.

## Execution Rules

- One step at a time. Use the reviewer agent after each step and on the full diff. Repair the same slice and rerun its focused tests after a failure; three reviewer rejections block the step.
- Paste exact validation summaries and reviewer verdicts into STATUS. Never claim a test, paid benchmark, security review, or deployment happened when it did not.
- Do not commit or create branches without explicit user authorization. The harness's prescribed commits are deferred until that permission; review the working-tree diff against Base in the meantime. Do not stage unrelated work.
- Update PLAN before changing a disproven implementation assumption. A change to frozen scope/acceptance criteria requires human reapproval.
- Installed dependencies and a usable Python/Node toolchain are prerequisites for the offline DOD. It performs no dependency installs or paid calls. Target the approximately two-minute focused budget; full regression runs remain a separate mandatory step.

## Baseline Evidence

- Worktree clean at planning start; current branch `feat/live-brain-observability`, commit `31b3455`.
- Prior review ran 181 core tests without behavior failures; packaging setup failed because it hard-codes `bin/python` on Windows. Three MCP tests and four live-demo tests passed.
- Direct in-memory probes confirmed that late allergy records report conflicts without cancelling commitments, capacity suggestions can be vetoed at commitment, and ordinary graph queries do not apply episode scope constraints. These existing behaviors are not fixed incidentally; new knowledge reuse must not mistake them for its own authorization guarantees.
- Existing active/.approved files refer to the completed T7 task. They are untouched; the new packet cannot borrow that approval.