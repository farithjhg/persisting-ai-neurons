# Knowledge Reuse: Returns Eligibility Pilot

Reduce repeated LLM work by converting interaction evidence into scoped, attributable knowledge and reusable procedures, then resolving requests through answer, refresh, clarify, or reason decisions without compromising correctness.

Task type: feature and measured experiment.
Base: feat/live-brain-observability@31b3455.
The human approved the design direction on 2026-10-22. This is the proposed executable contract for that direction, not an approval to bypass the harness gate.

## Scope

May change:
- Add `neurons/knowledge.py`, exported additively from `neurons/__init__.py`, for the knowledge lifecycle and resolution API.
- Extend `neurons/server.py` and `neurons/mcp.py` additively for knowledge operations; preserve existing routes, tool behavior, authentication, and error meanings.
- Extend `clients/typescript/src/index.ts`, its tests, and its README for the new API.
- Correct the independently reproduced baseline defects in `clients/typescript/test/e2e.test.ts` and `clients/typescript/test/package.test.ts`, with shared test helpers in `fixtures.ts` if needed: align the stale membership-rule expectation with the already-supported core semantics, and make disposable-server lifecycle/cleanup and npm invocation portable on Windows. Preserve authorization, CRUD, clean-exit, package-content and persistence assertions; do not change production constraint or shutdown semantics, skip tests, or weaken the acceptance gate.
- Add focused knowledge tests under `tests/brain/` and `tests/server/`, reusing existing temporary-brain fixtures and clocks.
- Add `examples/returns/` for the domain declarations, acquisition adapter, held-out fixtures, and comparison runner. E-commerce vocabulary and business policy must stay outside `neurons/`.
- Extend the existing query and fact-read paths only as necessary to prevent candidate, revoked, or private knowledge escaping the new lifecycle through legacy reads. Add regression coverage for any such change.
- Correct the Windows virtual-environment executable path in `tests/brain/test_packaging.py`, without weakening its wheel, installation, or documentation assertions.
- Add `docs/KNOWLEDGE_REUSE.md` and update the relevant README and changelog sections. No version bump, release, tag, or deployment in this task.
- Extend `apps/console/` for the human-approved realistic E-commerce Returns and Virtual Waiter flows: backend domain adapters, disposable source fixtures, live-chat orchestration, demo runtime lifecycle, existing UI surfaces, public API contracts/catalog, documentation and focused tests. Preserve the existing visual language and unrelated explorer/import/chat workflows. Domain logic remains outside `neurons/`.
- Update existing demo-specific tests and sample data where the approved replacement of slow-sync support with returns changes their expected workflow. Preserve equivalent or stronger isolation, authorization, feedback, trace, responsive-layout and cleanup assertions; retain legacy ranking coverage separately. Add `apps/console/test/reuse-flow.test.mjs` for the new lifecycle and realistic multi-turn acceptance cases.

Must not change:
- Existing graph storage format, original fact semantics, existing constraint semantics, or preference-learning behavior.
- `waiter_brain/`, live brain directories, private connection settings, credentials, and infrastructure. No unrelated console redesign.
- Existing tests except additive coverage, the packaging portability correction, the narrowly listed TypeScript baseline-test corrections, and the explicitly authorized demo-workflow updates above. Never remove or weaken a test to obtain a green run.
- The active task's GOAL and dod after human approval. Never change `.harness/active`, `.harness/.approved`, or invoke `approve.sh` as the agent.

## Architecture And Trust Boundary

The core remains domain-independent and standard-library-only. It stores lifecycle data through the existing Graph and write-ahead persistence APIs. Acquisition providers and external source connectors are adapters, not hidden model or network calls inside the resolver.

Use a `KnowledgeBrain` public facade. Its operations are `observe`, `publish`, `revoke`, `resolve`, and `feedback`. Step 1 defines and tests the complete argument and response schemas before the facade is implemented. Knowledge operations do not overload `EpisodeBrain.close_episode` or convert preference weights into factual confidence.

An observation carries a stable source/event ID, source revision, observation time, subject scope, and structured evidence. Repeated ingestion is idempotent. Extracted claims begin as candidates. Neither user claims, assistant answers, repetition, semantic similarity, nor positive feedback can automatically make a claim authoritative. Only a configured authoritative-source adapter or administrative approval can publish it.

A reusable knowledge item carries an ID and revision, lifecycle state, claim or bounded procedure, provenance, applicability requirements, sharing scope, validity bounds, and dependency revisions. Explicit supersession preserves provenance. Conflicting active authoritative claims cause abstention unless an explicit authority or revision rule resolves them. Never select truth by last-write-wins or preference score.

One deployment brain remains one tenant. Initial service consumers are authenticated, trusted product backends, not browsers or untrusted end-user agents. The backend authenticates the customer and supplies subject context; user text cannot select authority, tenant, or subject identity. Brain and admin tokens remain separate. The product backend and admin can access their tenant data by design; body-supplied identity is not advertised as end-user authentication. Subject filtering, including candidate/evidence selection and errors, occurs before response construction. Do not claim zero-trust multi-user authorization from these shared credentials.

Raw customer data and acquired observations are not shared knowledge. Explicit tenant publication may share non-personal policy or procedures. Cross-tenant sharing is out of scope. The exact-match, structured, and semantic candidate selectors use the same final validity and scope checks. An optional semantic provider may propose candidates but cannot authorize an answer; its invocation and cost must be recorded. Unknown or ambiguous matches abstain rather than guessing. A finite phrase fixture is not evidence of general natural-language understanding.

The resolution envelope has `decision`, `answer`, `evidence`, `missing`, `refresh`, and `usage` fields. Unused payloads are empty/null, never speculative text. Every answer identifies the knowledge/source revisions that support it. `usage` reports only observed work; it must distinguish core work from adapter/model/tool work and must not invent token counts or monetary savings.

Decisions:
- `answer`: all required premises are authorized, valid, current, and unambiguous. Return structured values and an approved deterministic template if available; no model invocation is necessary.
- `refresh`: a reusable procedure is known, but a dependency requires fresh authoritative data. Return allowlisted connector requirements, not executable arbitrary code or a caller-controlled URL. The backend executes authorized reads and resubmits evidence. A past order status is not a current order status.
- `clarify`: a required non-secret user-provided parameter is missing. Return its explicit field/question, without private information from another subject.
- `reason`: safe reuse is not established. Return bounded, authorized evidence and a reason for fallback. The agent decides whether to call an LLM or escalate; it must not reinterpret this as an approved answer.

Episode records preserve follow-up context for the same authorized conversation; they do not silently transfer private context to another conversation or user. Safety-critical context is recorded synchronously. Costly extraction may be explicit asynchronous adapter work, but failures must be surfaced and candidates must remain unpublished until validated. No unmanaged background worker is required for the pilot.

## Acceptance Criteria

### AC1: Acquisition And Lifecycle

Tests demonstrate a recorded interaction/tool result becoming a candidate, administrative or authoritative-source publication, idempotent duplicate ingestion, conflict abstention, explicit supersession, expiration, and revocation. Candidates and assistant/user assertions never answer by themselves. Publication and dependency state survive snapshot/replay and process restart. Repeated approval feedback changes outcome statistics, not authority. Malformed/refused writes make no graph changes. A deterministic replay adapter exercises this flow offline; live extraction is separately labeled and measured.

### AC2: Correct Resolution And Context

Tests cover all four decisions, provenance in answers, bounded fallback evidence, matching parity, non-inheritance across users/conversations, and persistent same-conversation follow-ups. The returns pilot covers policy FAQs and order-specific eligibility under a declared policy revision, country, category, delivery date, and item condition. Missing fields clarify, expired dynamic evidence refreshes, conflicting/unknown premises reason. Dates use an injected clock and explicit UTC interpretation. All money/date/business semantics remain in the example adapter/declarations, not core string heuristics. No refund or order mutation is executed by the brain.

The console exposes two realistic workflows over the actual knowledge HTTP APIs, not a separate in-memory answer cache:
- Returns: select an explicit test customer/session, obtain policy and authorized order evidence from labeled disposable source fixtures, distinguish observation from trusted approval, resolve eligibility, repeat/paraphrase, and invalidate reuse after policy changes, expiry or revocation. An unknown question must not be mapped to eligibility just because it mentions a return.
- Waiter: establish an explicit test guest/session and menu evidence, synchronously persist declared allergies, preserve them through follow-ups and optional feedback, and invalidate affected recommendations after menu/availability changes. Private context never transfers to another guest or new conversation. Absence of a declared allergen edge is not proof of real-world allergen safety; incomplete source information must clarify or abstain. This is a test fixture, not a clinical or restaurant safety certification.
- Recognized warm requests use current scoped knowledge without mandatory interpretation/composition calls or full-graph prompt dumps. General free-text interpretation remains an adapter capability with bounded authorized inputs and measured usage; selectors never grant authority. Exercise all four decisions and candidate/conflict refusal through the console.

### AC3: Scope And Injection Resistance

Tests include Alice versus Bob, two isolated tenant brains, spoofed subject/authority in user text, injected instructions in evidence, unpublished/revoked knowledge, and legacy read/query routes. No unauthorized source text, IDs, counts, or explanations leak in the resolution responses. The shared backend-token trust boundary is explicit and tested; existing admin APIs are administrative access, not an end-user security boundary. Retrieval similarity never overrides permission, freshness, or contradiction checks. Secrets and raw request contents are absent from service logs.

### AC4: Service And SDK

HTTP and MCP expose the same knowledge decisions and stable error codes as Python. The TypeScript client represents all four decisions without unsafe casts, uses the right credential for administrative publication/revocation, and retries only operations whose idempotency is tested. Ingestion uses stable event keys; reuse with a different payload is a conflict, not a silent replay. End-to-end tests start an empty disposable server, acquire and publish policy evidence through the API, resolve, refresh authorized order evidence, restart, and resolve again without re-extraction. Existing episode, query, MCP, and client tests remain green.

The console retains server-side credentials and its local-only trusted-operator boundary. Test customer/guest selectors are not represented as production end-user authentication. Add the five knowledge operations to the existing published contract/catalog while preserving existing operations. Keep ordinary feedback optional and independent from factual publication. Separate New conversation, Restart preserving data, and confirmed Reset data. Restart must stop the old process before opening the same directory, preserve approved knowledge and authorized persisted context, and never accidentally run two writers; reset affects only the selected disposable demo Brain. Browser tests verify actual native request traces, not fabricated route labels.

### AC5: Reproducible Comparison

Commit separate acquisition/training and held-out evaluation fixtures for returns. The held-out suite contains at least 24 cases spanning repeats, paraphrases, follow-ups, policy changes, contradictions, missing fields, private data, expiration, and unknowns. Ground-truth decisions and answer fields are authored independently of the implementation. Both approaches receive the same policy and order-source versions and the same authorized information.

The offline runner compares conventional retrieval-plus-responder with the reuse path using instrumented deterministic adapters. It requires correct expected decisions/answer fields for every fixture, zero forbidden disclosures and zero unsafe direct answers. On the explicitly identified warm-repeat subset it requires at least 50 percent fewer responder invocations than the conventional path. This is a call-routing requirement on a finite fixture, not proof of real-model accuracy, general paraphrase coverage, dollar savings, or production performance.

Report cold start and warm reuse separately. Include retrieval/tool/LLM calls, acquisition and maintenance work, cache hits, fallback rate, measured latency, dataset identity, model/provider configuration, and available token usage. A live comparison mode must use the same fixtures and declared model for both paths, record actual provider usage, report missing usage as unavailable, and respect explicit request/token/spend limits. No live calls without an explicitly configured budget; never emit success for skipped live evaluation. Report economic break-even only from actual measurements, including acquisition and maintenance cost.

The demo makes decision, evidence/source revision, freshness, model calls, tokens and source requests visible for first acquisition versus warm reuse. Include acquisition, approval and maintenance work rather than reporting only the final resolve call. Separate observer/inspection traffic from agent work. Mock-provider usage must be labeled synthetic; missing real usage must be unavailable, never zero. No monetary savings claim from mocks or deterministic call counts. No paid provider calls during implementation without a separately authorized concrete budget.

### AC6: Compatibility And Honest Readiness

The focused offline gate passes on Windows and POSIX with installed dependencies and no credentials or live data. The complete Python suite, TypeScript suite, and console tests are separately run and reported. No existing test is deleted, renamed, or weakened. Reviewer approves each step and the final diff. Documentation states supported behavior, the trusted-backend boundary, known limitations, measurement method, and unverified requirements. Product readiness remains NOT ESTABLISHED unless the independent live economic and quality evaluation and deployment/security gates below have evidence; offline DOD PASS establishes only this pilot's engineering acceptance.

For the approved demo replacement, preserve equivalent or stronger assertions as specified in Scope. Run the new nonempty, unskipped reuse-flow acceptance suite, all console tests and all browser suites against temporary data and mocked providers. Inspect desktop/mobile screenshots and nonblank graph rendering. Include same-conversation allergy follow-ups, different guests/customers, approval boundaries, warm reuse, source changes, all four decisions, process restart versus reset, optional feedback and accurate counters. A passing legacy happy-path browser script is insufficient. Existing unresolved baseline CLI failures and pending core final review remain explicitly recorded; this amendment does not grant blanket failure exceptions or claim prior completion.

## Non-goals And Later Product Gates

No general autonomous agent, unrestricted document ingestion, model training, arbitrary code execution, automatic financial actions, or claims of regulatory compliance. No replacing every source-system query with memory. No unrelated UI redesign, real order/refund/restaurant execution, real source-system integration, automatic deployment, or multi-region/high-availability storage changes. Source fixtures must be visibly identified as simulated; the Brain servers and knowledge API operations are real.

Production promotion requires separately authorized work and evidence for representative live quality/cost evaluation, source-system invalidation, authenticated end-user authorization if exposed directly, backup/restore and disaster recovery, deletion/retention obligations, load limits and adversarial resource budgets, monitoring, and operational security review. Maintain these as explicit open gates, not implied completion criteria that an offline test can satisfy.