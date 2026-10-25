# Automatic Trust Core (Brain-as-a-Service, no human in the loop)

Move the trust ladder proven in `examples/baas_trial/` into the `neurons` core so a brain builds trusted knowledge from use and machine evidence alone, with no human review on the automatic path.

Task type: feature (core + API surfaces) and measured re-run.
Base: feat/live-brain-observability@228baf2.
Design source: `docs/BRAIN_AS_A_SERVICE.md` revision 3, with the owner decisions of this session: (1a) knowledge with no independent evidence stays provisional and is served only behind a same-model verify gate (E0); (2) Anthropic is the only provider, so cross-family verification (E3) has no configured verifier pair and therefore counts as E0.

## Scope

May change:
- Add `neurons/trust.py` with a public `TrustBrain` facade and `TrustError`, exported additively from `neurons/__init__.py`. Standard library only, stored through the existing Graph and write-ahead persistence APIs (new node types only; no storage-format change).
- Extend `neurons/server.py` and `neurons/mcp.py` additively with trust operations. Existing routes, tools, authentication and error meanings are unchanged.
- Extend `clients/typescript/src/index.ts`, its tests and README with the trust operations.
- Add `tests/brain/test_trust.py` and `tests/server/test_trust.py`.
- Rewrite `examples/baas_trial/trial.py` (and `world.py` only where the catalogue must be declared through the core) so the trial drives the core trust API instead of its private policy; update `tests/brain/test_baas_trial.py` accordingly without weakening its assertions.
- Update `docs/BRAIN_AS_A_SERVICE.md` (implementation status section), `neurons/README.md` and `neurons/CHANGELOG.md` (Unreleased).

Must not change:
- `KnowledgeBrain` behaviour, existing graph storage format, fact/constraint/preference semantics, `waiter_brain/`, `apps/console/` (the DEMO update is a later task), infrastructure, credentials, live brain directories.
- Existing tests, except the authorised trial-test update above. Never remove or weaken a test to get green.
- `.harness/active`, `.harness/.approved`, `approve.sh` (human only); this GOAL and dod after approval.

## Contract

`TrustBrain(graph)` operations (each also an HTTP route and an MCP tool; admin ones need the admin token):
- `declare_key` (admin): key, fields, risk (`low|medium|grants|high`), grants flag, connector name or null, scope (`tenant|subject`), phrasing patterns, answer template, ttl days.
- `ground_document` (admin): stores a source document by id and revision for E1 checks.
- `capture`: key, condition values, answer, origin (`model|seed|connector`), subject, idempotent event id. Returns claim id and current state.
- `evidence`: claim id, kind (`E0|E1|E2|E3|E4|E5`), idempotent event id, plus kind-specific payload. E1 is accepted only if the quote occurs verbatim in a grounded document and an independent second extraction yields the same condition set. E2 compares a connector value with the claim (mismatch withdraws). E3 counts as independent only for a configured verifier/generator family pair; none is configured in this task. E4 outcomes are accept/reject/reopen/escalate/correct with subject and weight. E5 is an optional admin override, never required.
- `answer`: question text or key, plus context and subject. Returns exactly one of `trusted` (rendered template, claim id, evidence summary), `provisional` (answer the caller must pass through an E0 gate before serving), `clarify` (missing fields), `miss` (call the model, then `capture`), or `unknown`.
- `stats`: claims by state, promotions by evidence basis, answers by decision.

Policy (pure function of a claim's evidence, policy version and the clock, so replay gives identical states): low risk becomes trusted on one independent item (E1, E2, or bounded E3) plus enough weighted E4 accepts without negatives; medium needs E1 from the system of record or E2, plus E4; grants and high need E2 (E4 never promotes them); E0 and E4 alone never make a claim trusted; probation demotes on negatives; ttl expiry needs re-confirmation; an E2 mismatch withdraws. Subject-scoped claims never answer another subject.

## Acceptance Criteria

1. `neurons.TrustBrain` is public, standard-library-only, and `tests/brain/test_trust.py` proves every policy rule above, including: no promotion from E0/E4 alone, no E4 promotion for grants/high, E2 mismatch withdrawal, probation demotion, ttl re-confirmation, subject isolation, and deterministic replay after reopening the brain from disk.
2. A no-human lifecycle test: declare catalogue, ground a document, capture, add machine evidence only, and reach `trusted` with zero E5 calls; a claim with no independent evidence is served only as `provisional`.
3. `tests/server/test_trust.py` covers every HTTP route and MCP tool, brain-versus-admin token separation, validation errors, and idempotent event ids; existing brain and server suites still pass.
4. The TypeScript SDK exposes the trust operations with tests; `npm --prefix clients/typescript test` passes.
5. `examples/baas_trial/trial.py` contains no private trust policy and drives the core API; `tests/brain/test_baas_trial.py` passes offline and still asserts zero wrong trusted answers.
6. Docs record what is implemented, what is not (E3 verifier, signed report-back, hard-rule wiring, storage redesign, DEMO), and that product readiness is not established.

## Non-Goals

Storage redesign (SQLite/PostgreSQL), DEMO/console changes, cross-family verifier, signed report-back (HMAC), hard-rule (constraint) wiring into `answer`, the 1,000-item registry limit of `KnowledgeBrain`, releases or deployment. A live Anthropic re-run is done after the offline gate, capped at USD 1, and reported, but it is not part of dod.
