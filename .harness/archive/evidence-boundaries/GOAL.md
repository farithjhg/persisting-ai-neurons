# Evidence Boundaries and Hard Constraints for the Trust Core

Make independent trust evidence and verified customer weight require credentials the serving app does not hold, and
make `answer` refuse any answer a declared hard constraint forbids, so that holding the brain token alone can no
longer make a claim trusted.

Task type: feature with a security fix (two audit findings) and authorised changes to the trust transports.
Base: feat/live-brain-observability@bd9c8e1 (trust core and storage integrity COMPLETE).
Phase: evidence boundaries, the second production-readiness phase. Subject erasure, operations and the readiness
command are later phases with their own contracts.

## Findings this task closes (reproduced on Base)

1. **Caller-asserted evidence.** The brain token opens `POST /v1/brains/{name}/trust/evidence` for E0 to E4. One
   holder can capture a claim, submit its own E1 "independent second extraction" or an E2 "source read", and three E4
   accepts of weight 1.0 under invented subjects, and the claim becomes trusted after seven days with no other party
   involved (STATUS has the probe). The design requires E1, E2 and E3 to be independent of the proposing party
   (docs/BRAIN_AS_A_SERVICE.md section 7) and verified-customer weight to be attested by the tenant in a signed
   report-back (sections 5, 7 and 21).
2. **Hard constraints are not applied in `answer`.** `TrustBrain.answer` never consults the declared constraints
   (`neurons.episodes.violations`), so a trusted answer can name an item a hard rule forbids for the episode
   (section 10, step 3: rules are evaluated before any answer).

## Scope

May change:
- `neurons/trust.py`: evidence roles, the weight rule, hard constraints in `declare_key` and `answer`, `dispatch`.
- `neurons/server.py`: connector and verifier tokens and routes, signed report verification, `make_server` keywords,
  `main()` environment variables. `neurons/mcp.py`: trust tool roles (agent tools are the caller role).
- `neurons/__init__.py`: nothing new is required; additive exports only if needed.
- `clients/typescript/src/index.ts`, its tests and README: connector and verifier evidence methods with their tokens,
  signing of reports, `refused` decision, key constraints.
- Tests: new `tests/brain/test_trust_boundaries.py`, `tests/server/test_trust_boundaries.py`; authorised updates to
  `tests/server/test_trust.py` (E1, E2 and E3 move to the verifier and connector routes; weights above 0.25 are sent
  signed) and to the TypeScript trust tests for the same reason. Every assertion they make today must still be made,
  through the new route where the route changed.
- `examples/baas_trial/trial.py`: the simulated connector posts E2 with the connector token, the second extractor
  posts E1 with the verifier token, weighted outcomes are signed reports; `tests/brain/test_baas_trial.py` keeps every
  assertion.
- Docs: `neurons/README.md` (trust section), `neurons/CHANGELOG.md` (unreleased), `docs/BRAIN_AS_A_SERVICE.md`
  (implementation status: move the two findings from "not implemented" to "implemented" with their limits).

Must not change:
- The library API for in-process callers: `TrustBrain` methods called without a role behave as on Base (the transport
  is the security boundary; in-process code is the tenant's own). `tests/brain/test_trust.py` passes unchanged.
- The trust policy (`evaluate`, `_step`, thresholds, `POLICY_VERSION`), storage format, `neurons/store.py`,
  `KnowledgeBrain`, `EpisodeBrain` and constraint semantics, existing non-trust routes, tools, tokens and error
  meanings, `waiter_brain/`, `apps/console/`, `.harness/next/`, `infra/`, credentials, live brain directories.
- Existing tests other than the authorised updates above. Never remove, skip or weaken an assertion.
- `.harness/active`, `.harness/.approved`, `approve.sh` (human only); this GOAL and dod.sh after approval.

## Contract

**Roles.** `neurons.trust.dispatch(brain, operation, body, *, role)` takes one role per transport credential:

| Role | Credential | Operations | Evidence kinds | Weight |
|---|---|---|---|---|
| `caller` | brain token | capture, evidence, answer, claim, stats | E0, E4 | at most 0.25 |
| `reporter` | brain token plus a valid signed report | capture, evidence | E0, E4 | at most 1.0 |
| `connector` | connector token | evidence | E2 | not applicable |
| `verifier` | verifier token | evidence | E1, E3 | not applicable |
| `admin` | admin token | keys, documents, evidence | E0 to E5 | at most 1.0 |

A kind outside the role's set, or an operation outside it, is `TrustError("forbidden")` (HTTP 403, MCP code
`forbidden`) and writes nothing. A `weight` above the role's limit (on `capture` or on E4) is `forbidden` and writes
nothing; a request without `weight` keeps today's default 0.25. A role that is not in the table is `bad_request`.
In-process callers that pass no role keep Base behaviour.

**HTTP routes.** Unchanged paths keep their tokens; the evidence route checks the role:
- `POST /v1/brains/{name}/trust/evidence`: brain token, role `caller`, or `reporter` when signed.
- `POST /v1/brains/{name}/trust/capture`: the same rule.
- `POST /v1/brains/{name}/trust/connector/evidence`: connector token only, role `connector`.
- `POST /v1/brains/{name}/trust/verifier/evidence`: verifier token only, role `verifier`.
- Admin routes unchanged, role `admin`.
The connector token comes from `NEURONS_CONNECTOR_TOKEN`, the verifier token from `NEURONS_VERIFIER_TOKEN`
(`make_server(connector_token=, verifier_token=)`). When a route's own token is not configured, every request to
that route answers 403, whatever bearer it carries (an empty bearer included), and writes nothing. When it is
configured, each token opens only its own routes: any other token, on any route, answers 401, as the admin and brain
tokens do today. All four tokens and the report key must differ from each other: `make_server` raises `ValueError` and
`main()` exits with a parser error otherwise; a report key shorter than 32 bytes is refused the same way.

**Signed reports.** A request is signed when it carries `X-Neurons-Timestamp` (integer Unix seconds),
`X-Neurons-Request-Id` (1 to 128 printable ASCII characters) and `X-Neurons-Signature: v1=<hex>`, where hex is
HMAC-SHA256 with the report key (`NEURONS_REPORT_KEY`, at least 32 bytes; `make_server(report_key=)`) over the bytes
`METHOD\nPATH\nTIMESTAMP\nREQUEST_ID\n` followed by the raw body. The brain token is still required. A signature that
does not verify is 401 `bad_signature`; a timestamp more than 300 seconds from the server's wall clock is 401
`stale_signature` (`make_server(clock=time.time)`, independent of the brain's clock); a request id already accepted
within the window is 409 `replayed_request`. Partial signature headers, a timestamp that is not an integer and a
request id outside 1 to 128 printable ASCII characters are 400 `bad_request`. No report key configured: any signed
request is 403 `forbidden`. Errors are content-free: no error body echoes the signature, the request id or the request
body.
Accepted request ids are kept in memory for the window; after a restart a replay inside the window is accepted again, which
is harmless because trust writes are idempotent by event id (documented).

**Hard constraints.** `declare_key` takes optional `constraints` (a list of declared constraint ids, each must exist
or the declaration is `conflict`) and `item` (`"answer"` or one of the key's fields), required together. `answer`
takes an optional `episode` id; the episode must exist and belong to the asking subject or have no subject (otherwise
`forbidden`, with the same error whether the episode exists or not). Before returning `trusted` or `provisional`, the
core evaluates the key's constraints with `neurons.episodes.violations(graph, item_value, records, episode_state)`,
where `item_value` is the candidate claim's answer or the context value of the named field. Any violation returns the
decision `refused` with `violations` (constraint id and reason) and no text or claim answer. A key whose constraints
read episode records (`constraint_record_kinds`) and an `answer` without `episode` returns `clarify` with `missing`
`["episode"]`. Only the constraints the key declares are evaluated: a violated constraint the key does not list is
ignored, and a key without constraints answers exactly as on Base. A declaration with only one of `constraints` and
`item`, an empty or duplicated list, or an `item` that is neither `"answer"` nor a field is `bad_request`. Constraints
are evaluated read-only; `refused` is counted in stats. `constraints`, `item` and `episode` are accepted over HTTP
(`/admin/trust/keys`, `/trust/answer`) and MCP like every other field.

**Clients.** The TypeScript client gains `connectorEvidence` and `verifierEvidence` (using `connectorToken` and
`verifierToken` options), a `reportKey` option that signs `captureTrust` and `trustEvidence` requests, the `refused`
decision and the key's `constraints` and `item`. MCP agent tools use the `caller` role; the admin tools `admin`.

## Acceptance Criteria

1. **Finding 1 closed.** `tests/server/test_trust_boundaries.py` reproduces finding 1 over HTTP (seen failing on
   Base) and now proves: the brain token cannot submit E1, E2 or E3 (403, nothing written); unsigned weight above 0.25
   is refused on capture and E4; the connector token submits E2 only and the verifier token E1 and E3 only; every token
   is refused (401) on every trust route it does not own and on an episode route; a route whose token is not
   configured answers 403 to every bearer; a claim reaches `trusted` only when evidence arrives through the
   independent credentials; MCP agent tools refuse E1 to E3 on both backends with identical errors; credentials that
   are not distinct, or a short report key, are refused by `make_server`.
2. **Signed reports.** The same module proves: a valid signature allows weight 1.0 on E4 and on capture; a wrong key,
   a changed body, path, method, timestamp or request id gives `bad_signature`; a timestamp 301 seconds off gives
   `stale_signature`; a reused request id gives `replayed_request`; partial headers, a malformed timestamp and a bad
   request id give 400; no report key gives 403; none of these write and no error body echoes the signature, request
   id or body.
3. **Finding 2 closed.** `tests/brain/test_trust_boundaries.py` (seen failing on Base) proves: a declared constraint
   turns a trusted and a provisional answer into `refused` with the violation, for `item` = answer and for `item` = a
   field; no violation leaves `trusted` unchanged; a key without constraints, and a violated constraint the key does
   not declare, leave `trusted` unchanged; a record-reading constraint without `episode` gives `clarify`
   `["episode"]`; another subject's episode is `forbidden` with the same error as a missing one; undeclared constraint
   ids are `conflict` and incomplete declarations `bad_request`; library calls without a role behave as on Base
   (weight 1.0 and E1/E2 still accepted). `tests/server/test_trust_boundaries.py` proves the same end to end over
   HTTP: a constraint declared through `PUT /admin/constraints/...`, a key declared with `constraints` and `item`
   through `/admin/trust/keys`, an episode opened and recorded through the episode routes, and `/trust/answer` with
   `episode` giving `refused` with the violation and without `episode` giving `clarify ["episode"]`.
4. **Compatibility.** `tests/brain/test_trust.py` passes unchanged; the authorised updates to
   `tests/server/test_trust.py` keep every assertion; the trial test passes with zero wrong trusted answers and its
   trial reaches trusted only through connector and verifier credentials; the existing server, MCP and knowledge suites
   pass; `npm --prefix clients/typescript test` passes with new tests for both new methods, signing and `refused`.
5. **Docs.** README, CHANGELOG and the implementation status describe roles, tokens, signing, the replay window and
   its restart limit, constraints in `answer`, and state that product readiness is not established.

## Non-Goals

Key rotation for the report key, per-tenant multi-key stores, asymmetric signatures, the Gateway, pooled hosting,
cross-family verifier configuration (E3 pairs stay unconfigured), subject erasure, operations, policy changes, and the
known Windows failures of the five CLI tests.
