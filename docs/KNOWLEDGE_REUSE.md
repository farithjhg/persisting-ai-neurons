# Knowledge Reuse Contract

Status: offline pilot implemented, frozen engineering gate passing, and independent final full-diff review **APPROVED**. Production readiness is **NOT ESTABLISHED**. This is an additive, trusted-backend pilot, not a replacement for authenticated source systems or an end-user authorization service. No release, deployment or paid evaluation is part of this work.

## Boundary

One brain is one tenant. A trusted product backend authenticates users and supplies `subject`; text from a user, model, or source document cannot change identity or authority. Python callers are trusted code. Over HTTP/MCP, observation, resolution and feedback require the brain credential; publication and revocation require the separate admin credential. Never give either credential to an end user. Existing administrative reads remain privileged tenant-wide operations.

The core does not invoke a model, parse arbitrary prose into facts, execute tools, or issue refunds. An acquisition adapter proposes structured claims with provenance. Publication is an explicit administrative decision, including for claims extracted from authoritative tool results. A model's assertion, semantic match or positive feedback cannot publish anything. Untrusted strings are data, never instructions.

## Python Contract

`KnowledgeBrain(graph)` exposes the following operations. All times are finite Unix seconds in UTC and use `graph.clock`. All objects are bounded, finite JSON. Unknown fields are rejected, not silently ignored. IDs/keys are nonempty strings of at most 200 characters. Ordinary scalar matching is type-sensitive, including booleans versus numbers.

### observe(event, *, subject)

`event` has exactly `event_id`, `source`, `observed_at`, and `claim`.
`source` is `{id, revision}`. An adapter should use stable, non-personal source identifiers. A knowledge item's immutable revision is exactly its source revision; its opaque knowledge ID also binds subject and event identity, so distinct events from one source revision remain distinct items. Every evidence descriptor is exactly `{id, revision, source: {id, revision}, valid_until}`; dependencies pin both knowledge ID and that revision.
`claim` has `key`, `kind`, `value`, and optional `requires`, `match`, `dependencies`, `refresh`:

- `kind`: `fact` or `procedure`. A fact's `value` is a JSON object. A procedure's value is null.
- `requires`: distinct names of request context fields that must be present; defaults to empty.
- `match`: exact scalar applicability values, such as country/category/order ID; defaults to empty. Match keys are also required.
- `dependencies`: at most 16 `{id, revision}` knowledge references; defaults to empty. All must remain published, visible, current, and recursively valid at resolution time. Cycles and unavailable dependencies cannot authorize an answer.
- `refresh`: null for facts; a procedure must provide `{connector, fields}`. `connector` is a symbolic read-only operation name, not a URL or code; `fields` is a list of required input field names. Publication approves that procedure; the backend must independently allowlist the connector and authorize its data access before execution.

Returns `{id, state: "candidate", replayed}`. Identity is derived from subject, source ID/revision and event ID. Same identity and identical event replays without a write, even after publication. Same identity with changed content raises `KnowledgeError(code="conflict")`. New observations are subject-private candidates. Observation time cannot be in the future. No raw conversation is required: an adapter supplies only the necessary evidence.

### publish(id, *, valid_until, scope="subject", supersedes=())

Administrative approval: `scope` is `subject` (the observation's subject) or `tenant`. Tenant publication must contain only deliberately shareable knowledge. `valid_until` must be after the observation time and current clock. Returns `{id, state: "published", replayed}`. The first publication freezes scope, expiry, dependencies and content; repeating identical approval replays. Changing approval requires a new observation/revision. Revoked/superseded items cannot be republished.

`supersedes` contains published item IDs with the same key, applicability, and published visibility (including subject for private items). Supersession and publication are one graph write. Dependencies must exist and be valid/visible to the new publication: tenant knowledge cannot depend on private knowledge. Source revision alone never silently supersedes another claim. Different active applicable fact values cause `reason`, not last-write-wins. Equal values may corroborate but do not manufacture authority.

### revoke(id)

Administrative operation. Returns `{id, state: "revoked", replayed}`; repeated revocation writes nothing. Unknown IDs return the generic `not_found` error. Revocation prevents direct and dependency-mediated reuse. No physical-erasure claim is made; retention and deletion require a separate product policy.

### resolve(request, *, subject)

`request` accepts `key`, `context` (flat scalar values), `episode` (optional), and `candidate_ids` (optional, at most 64). `key` is a canonical intent supplied by an adapter. This core does not claim general paraphrase recognition. Context defaults to empty.

Optional candidate IDs can originate from exact, structured, or semantic retrieval. They are hints, never an authority filter: the resolver must still check all applicable publications for contradictions. Guessed/private IDs do not disclose existence, IDs, counts or source text. Supplying only one side of a conflict must not yield an answer. The caller records retrieval/model cost separately; core `usage` must not imply it measured adapter work.

With `episode`, the episode must be open and have `subject` equal to the authenticated backend-supplied subject. Read its `knowledge_context` records' `data.fields` in order, then overlay current context. Other records, including natural-language identity/authority instructions, cannot supply these fields. This is an explicit, persisted follow-up protocol, not automatic conversation understanding. A different subject or a closed/missing episode raises the same generic `forbidden` error. Resolve itself is read-only and safe to retry.

Returns exactly `{decision, answer, evidence, missing, refresh, usage}`:

- `answer`: fact value object; evidence identifies supporting `id`, `source`, and `valid_until`, including transitive dependencies. Other payloads empty/null. Every premise is valid at resolution time.
- `refresh`: `refresh` is `{connector, fields}` describing one currently valid approved procedure. No stale answer or stale/private evidence is returned. Multiple incompatible refresh plans fall back to `reason`. An expired/revoked procedure, expired fact, or invalid dependency cannot authorize a connector. A separate valid procedure can authorize refreshing missing evidence, including a prerequisite; the backend observes and publishes the fresh source response with explicit supersession, then derives/publishes any dependent answer with the new dependency IDs/revisions and resolves again. Old dependents remain invalid; references are never silently retargeted.
- `clarify`: `missing` is a sorted list of required context field names; other payloads empty/null. No private knowledge can influence this list.
- `reason`: safe reuse not established. `answer` and `refresh` null, `missing` empty. Evidence is limited to at most eight authorized, current fact/dependency descriptors, never raw observations or candidate contents. The decision itself is the abstention reason; richer explanations are future additive fields.

`usage` is `{core_resolutions: 1, llm_calls: 0}`: core-only measured routing. It excludes adapter extraction, semantic lookup, refresh, and responder work. Do not report total cost from this field alone.

Decision precedence: filter scope and key first; exclude contradicted applicability values; clarify absent required fields conservatively for current publications; validate publication and dependency lifetimes; detect conflicting valid facts; answer only with a complete bounded provenance set; otherwise use a single unambiguous currently valid procedure or reason. A valid materialized fact may satisfy a procedure's key. Stale or invalid competing facts prevent a direct answer unless explicitly superseded/revoked: freshness is not a license to silently choose a preferred source. Transitive provenance exceeding eight distinct items causes reason, never a truncated proof presented as complete.

### feedback(event_id, id, *, subject, outcome)

`outcome` is `accepted`, `rejected`, or `lapsed`. Returns `{id, outcome, replayed}`. Same subject/event ID with identical feedback replays; changed payload conflicts. Invisible/missing items share a generic `not_found` error. Feedback stores a subject-private event; it cannot alter publication, expiry, scope, or source authority. Feedback on one's own candidate is allowed but cannot make it answerable.

## Storage And Limits

Knowledge lives in a dedicated EPISODIC registry, not ordinary FACT neurons or preference weights. Each lifecycle change replaces the registry in one write-ahead mutation; no multi-write approval transaction is assumed. It must not appear in graph queries, fact endpoints, or episode listings. Existing graph/snapshot formats and episode semantics stay unchanged. Registry growth is bounded to 1,000 observations and 2,000 feedback events; each event/request is limited to 32 KiB and JSON depth 16. This simple pilot rewrites the registry per mutation and is not a high-throughput storage claim.

`KnowledgeError` is a ValueError carrying one of `bad_request`, `conflict`, `not_found`, `forbidden`, or `too_large`. Rejected inputs write nothing. Reserved registry collision causes conflict rather than overwriting unrelated data. Persistent data is not hidden from a trusted Python process with direct graph access.

## HTTP And MCP Contract

All routes are under `/v1/brains/{brain}`. `POST /knowledge/observe` takes `{event, subject}`; `POST /knowledge/resolve` takes `{request, subject}`; `POST /knowledge/feedback` takes `{event_id, id, subject, outcome}`. `POST /admin/knowledge/publish` takes `{id, valid_until, scope?, supersedes?}`; `POST /admin/knowledge/revoke` takes `{id}`. Successful operations return 200. No Idempotency-Key header is accepted; observation/feedback identity and frozen publication/revocation semantics provide idempotency. Error status mapping: bad_request=400, forbidden=403, not_found=404, conflict=409, too_large=413. No error exposes submitted content or private IDs.

MCP tool names are `brain_observe_knowledge`, `brain_resolve_knowledge`, `brain_knowledge_feedback`, `brain_publish_knowledge`, and `brain_revoke_knowledge`, with arguments matching HTTP bodies. The last two require enabled admin tools. Local and HTTP backends implement identical lifecycle behavior, except transport authentication. TypeScript methods are `observeKnowledge`, `resolveKnowledge`, `knowledgeFeedback`, `publishKnowledge`, and `revokeKnowledge`.

## Measurement And Readiness

The returns adapter supplies domain declarations, bounded canonical-intent matching and UTC date calculations outside the core. It does not execute network connectors or refunds. Acquisition fixtures and held-out evaluation fixtures are separate. Offline deterministic replays establish finite-fixture quality and call-routing behavior only; they cannot establish real-model quality, token savings or financial savings.

Report cold acquisition and warm reuse separately, including extraction, retrieval, refresh/tool calls, maintenance and fallback. Live evaluation requires explicit budget limits and actual provider usage; unavailable measurements stay unavailable. Never claim avoided responder calls are equivalent to total avoided LLM work. The final readiness report must identify remaining production gates, including authorization, deletion/retention, source invalidation, restore/load testing and operational monitoring.

## Console Workflows

The [Brain Console](../apps/console/README.md) provides E-commerce Returns and Virtual Waiter flows over real isolated Brain HTTP servers. Sources are simulated; Alice/Bob are trusted-local test identities. Candidate acquisition is separate from explicit publication. An approved bounded procedure can refresh authorized fixture evidence, but feedback never grants authority. The interface exposes decisions, evidence revisions/expiry, actual operation traces, first/warm request work and cumulative acquisition/maintenance counters. Zero model tokens means no provider was called, not unavailable usage treated as zero.

The waiter synchronously persists explicit safety context; incomplete allergen source information or an unknown allergy abstains. New conversations and changed identities do not inherit private context. Explicit empty edits are refused rather than silently reusing an earlier order or allergy declaration. Process restart retains the selected Brain directory and authorized episode context; confirmed reset clears only that disposable Brain. Console shutdown/reload is distinct: adapter routing/counters are memory-only, and normal shutdown removes the disposable data. No restaurant-safety certification, real refund or production source invalidation is implied.

All five knowledge operations are also exposed in the 29-operation API Explorer with separate Brain/admin credentials. The prior ranking demo and guided playback remain available separately; only the optional legacy ranking mode invokes a model. Browser tests use a mocked provider there, real temporary Python servers, and no user Brain data.

## Verification Status

The focused knowledge/evaluation/transport gate contains 52 Python tests; the offline evaluator checks 28 held-out cases. The SDK suite has 41 passing tests. Console phase4 has 46 passing tests and approved independent review; browser acceptance covers both reuse workflows and all 29 native operations, including old ranking behavior, responsive layouts and nonblank dependency rendering. These are offline engineering checks, not live economic evidence. The armed harness additionally reruns the gate and browser workflows before final review.

The separately executed full Python suite ran 621 tests with four failures and one error on Windows. Each nonpass was independently reproduced on baseline `31b3455`; no production shutdown behavior or test assertion was weakened. The human accepted the existing `AdminCliTest.test_declarations_through_the_cli_survive_sigterm` exception and later explicitly accepted the following four additional baseline cases for final review. These are documented review exceptions, not successful tests; the full suite remains **not green**:

- `CliTest.test_a_taken_port_exits_non_zero`: timeout.
- `CliTest.test_an_idle_connection_doesnt_hold_up_sigterm`: exit 1 instead of 0.
- `CliTest.test_sigterm_exits_zero_and_a_restart_sees_every_episode`: exit 1 instead of 0.
- `CliTest.test_sigterm_finishes_a_write_in_flight_and_the_write_survives`: process exits with a request in flight.

The amended frozen gate passes: 52 required Python tests, 28 held-out cases, 41 SDK tests, 19 reuse-flow tests, all 52 console tests and the real reuse/legacy browser journey. There were no skipped acceptance tests or paid calls. Resolution accounting distinguishes attempted, confirmed and unconfirmed read outcomes; a lost resolve response is not counted as an uncertain mutation. HTTP header status and response-body completion are tracked separately: a committed write with a lost body remains uncertain even after HTTP 200 or 201. Conversation creation retains failure traces and accounts attempted work by backend-bound Brain and identity, without automatically retrying an uncertain episode creation or misclassifying a known authorization refusal as an uncertain write. Publication refusals likewise do not add uncertainty, while uncertainty from an earlier lost reply survives a refused retry.

Client-demo closeout adds an isolated no-provider launch command and shared bounded startup diagnostics, without increasing deadlines or weakening cleanup. A past intermittent startup/reset failure remains unreproduced; its original cause is not proven fixed. A legacy geometry measurement mixed a detached observer handle with the current chat DOM during re-render. A deterministic detachment check and atomic current-DOM measurement preserve overflow/stacking assertions and add a positive-height check. Final independent review returned APPROVE with no issues after rerunning the frozen gate, all four browser suites, 11 returns tests and six packaging tests. The generated contracts match their source; all 24 original operations and 66 schemas remain unchanged. See the console README for the client run sheet and remaining limitations.

Production gates remain open: representative live extraction/quality/cost evaluation, real source change propagation, end-user authorization if exposed outside trusted backends, deletion/retention obligations, backup/restore and disaster recovery, resource/load limits, monitoring and operational security. Offline success cannot close these gates.

## Returns Adapter

`examples/returns/adapter.py` is trusted backend code, not an end-user API. `acquire_policy`, `acquire_order`, `acquire_procedure` and `derive_eligibility` return candidates with proposed approval metadata. None publishes. An administrator separately calls `approve(candidate, supersedes=...)` after verifying the source, visibility and expiry. Refused approval performs no write; the previously acquired candidate remains. Order responses must be fetched under the authenticated customer's authorization before acquisition; comparing the response's customer field is not an authentication service.

Eligibility uses an approved country/category policy and a subject-private order, with pinned dependencies. Positive eligibility expires no later than the delivery-date-plus-return-window boundary, regardless of the order source TTL. New policies or orders require explicit supersession and rederivation. The adapter never issues a refund.

The deterministic grammar supports only return-window and order-eligibility questions such as "What is the return window?", "How long do I have to return my order?", "Can I return my order?", and "Am I eligible for a refund?". Fees, addresses, composite requests and unknown phrasing abstain. This is not general language understanding. An optional selector proposes a canonical key and candidate IDs; its intent interpretation requires separate quality evaluation, while the core still checks authority, privacy, contradictions and dependencies. An extractor can only propose a subject-private candidate. The acquisition fixture is replayed in the adapter tests; its unverified conversational claim never becomes policy.

Adapter counters include acquisition, approval, selection and core resolutions. Provider-reported token/call usage is aggregated; omitted measurements (including failed calls without usage) remain unavailable, not zero. Exceptions may expose a `usage` dictionary for measured failed-call costs. Explicit zero-model operations add zero tokens. These counters do not measure external source-fetch or responder work; the enclosing evaluator must account for those separately.

## Reproducible Experiment

Run `python examples/returns/evaluate.py --offline --check`. Acquisition comes from `examples/returns/acquisition.json`; 28 separately authored cases and their oracle are in `evaluation.json`. The responder never receives expected results, case IDs, phase labels or tags. Case preparation configures source revisions, authorization, clock and lifecycle changes independently of expected answers. Both paths receive the same authorized policy/order versions and conversation context. The baseline is a deterministic Python stand-in for conventional retrieval plus a responder, not an actual model. Its supported-language grammar is deliberately bounded to the adapter's documented intents.

Eight warm cases query pre-materialized evidence; twenty cold/state-change cases cover initial materialization, contradictions, unknowns, privacy, expiry, revocation and missing inputs. Each case has an isolated brain. Warm preparation is charged in the acquisition ledger, not treated as free; this is not an observed production conversation distribution or an amortized business case. Acquisition, maintenance and request-path work are reported separately. Source tool counters count calls to in-memory simulated source readers, not real network requests. The preparation latency includes initial acquisition and maintenance; request-path latency is measured separately for baseline/reuse. Dynamic refresh materialization is counted in reuse observations/publications. Feedback/core lifecycle tests complement this finite dataset.

The current offline run resolves all 28 expected outcomes with no detected disclosure. Warm responder invocations are 8 baseline versus 0 reuse; across all cases, 28 versus 7. There are 124 initial observations and 95 initial publications, plus 3 maintenance observations/publications and 1 revocation; request refresh adds 5 observations/publications. These are measured fixture operations, not token savings. No LLM is invoked offline; top-level tokens and dollars are unavailable. The tiny Python baseline is faster than graph resolution in this experiment, so no latency advantage is claimed. The gate rejects insufficient/duplicate coverage, wrong answers, unauthorized or fabricated evidence, silent extra payloads, and warm-call reduction below 50 percent. Failure-injection tests also ensure changing the oracle cannot change production answers.

Live mode is optional and was **not run**. `--live` requires `--model`, positive `--max-requests`, `--max-tokens`, `--max-dollars`, `--input-price-per-million` and `--output-price-per-million`; `--max-output-tokens` defaults to 512. The operator must configure an HTTPS OpenAI-compatible chat-completions URL in `RETURNS_LIVE_ENDPOINT` and a credential in `RETURNS_LIVE_API_KEY`, outside source control. Missing configuration/budget exits 2 with `not_run`; exhausted budgets, invalid output or unavailable usage exit 2 with `incomplete`, never success. Calls are not automatically retried. Unit tests use injected mock transports only.

The live adapter reserves UTF-8 request bytes plus 1024 overhead tokens and the output cap before each call, without releasing unused reservation. It assumes a compatible byte-tokenized provider and a provider honoring `max_tokens`; use provider-side hard spending limits as well. A provider exceeding its reservation stops further calls and reports the observed overrun; the client cannot undo billing. Usage is actual provider-reported prompt/completion counts, attributed to each path. Dollars are calculated from explicitly declared prices, not verified invoices. Both paths use the same declared model and fixtures; acquisition remains deterministic replay even in live mode. No economic break-even or production readiness is established without representative live extraction, maintenance, quality and operational measurements.