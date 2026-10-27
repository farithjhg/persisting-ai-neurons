# Plan: Evidence Boundaries and Hard Constraints

Base: feat/live-brain-observability@bd9c8e1. Every step is verified by the command shown, then reviewed by the
reviewer subagent before its commit (explicit paths only: unrelated `apps/console/*` and `.harness/next/*` work stays
out of every commit).

1. **Tests first (red).** Write `tests/brain/test_trust_boundaries.py` (AC 3: roles and weights through `dispatch`,
   constraints in `answer` with `item` = answer and = field, `clarify ["episode"]`, foreign and missing episode give
   the same `forbidden`, undeclared constraint ids `conflict`, library calls without role unchanged) and
   `tests/server/test_trust_boundaries.py` (AC 1 and 2: finding-1 reproduction over HTTP, token-per-route matrix,
   connector and verifier routes, weight cap, MCP agent tools on both backends, every signature case, nothing written
   on refusal). Files: those two. Verify: run both on Base; record in STATUS which fail and why (expected: brain token
   E1/E2 accepted, routes 404, no `refused` decision, `constraints` rejected as unknown key fields). Reviewer checks
   every AC 1-3 element has an assertion that fails for the stated reason.
2. **Core roles, weights and constraints.** `neurons/trust.py`: `ROLES` table, `dispatch(..., role=)`, kind and
   weight checks before any write, `declare_key(constraints=, item=)` validated against declared constraints, `answer(
   episode=)` with subject check, `violations` evaluation for trusted and provisional candidates, `refused` decision
   and stats. Files: `neurons/trust.py`. Verify: `brain.test_trust_boundaries`, `brain.test_trust` (unchanged) green.
   *Plan update 2026-10-27 (step-2 review 1):* step 2 also adds tests to `tests/brain/test_trust_boundaries.py`
   (in GOAL scope): redeclaring a key without constraints removes them (the stored props were merged, so they stayed and
   an identical call stopped being a replay), a constraint that reads no records is evaluated without an episode, a
   node that is not an episode is `forbidden`, and a non-string role or kind is `bad_request`. Answers carry
   `violations` only when `refused`, so a key without constraints keeps Base's answer shape.
3. **Transports and signing.** `neurons/server.py`: `make_server(connector_token=, verifier_token=, report_key=,
   clock=)`, routes, per-route token check, HMAC verification with constant-time compare, 300 s window, in-memory
   replay set pruned by time, distinct-credential validation, environment variables in `main()`; `neurons/mcp.py`:
   agent tools pass `caller`, admin tools `admin`. Authorised update of `tests/server/test_trust.py` (E1/E2/E3 via the
   new routes, weights above 0.25 signed). Files: `neurons/server.py`, `neurons/mcp.py`, `tests/server/test_trust.py`.
   Verify: `server.test_trust_boundaries`, `server.test_trust`, and the server suite (only the five Base-known Windows
   CLI failures allowed).
   *Plan update 2026-10-27 (step-2 review 2):* step 3 also adds one test to `tests/brain/test_trust_boundaries.py`: a key whose only listed constraint was redeclared stored-only answers without asking for an episode (a mutant counting stored-only rules survived).
   *Plan update 2026-10-27 (step 3):* the trial update of step 5 moves into step 3. The server change refuses the trial's brain-token E1/E2 and unsigned weights, so committing step 3 alone would leave `brain.test_baas_trial` red. Step 3 therefore also changes `examples/baas_trial/trial.py` (connector and verifier credentials, signed weighted captures and outcomes, evidence counted by credential), adds three assertions to `tests/brain/test_baas_trial.py` (evidence came through the connector, verifier and signed-report credentials) and regenerates `results/report-fake.*`. Step 5 is then complete with step 3.
   *Plan update 2026-10-27 (step-3 review 1):* `tests/server/test_trust_boundaries.py` (in GOAL scope) gains the 300-second boundary test with a fixed server clock, an in-process `main()` credential test and accepted agent-tool E0/E4 calls on both backends.
4. **TypeScript client.** `connectorEvidence`, `verifierEvidence`, `connectorToken`/`verifierToken`/`reportKey`
   options (HMAC with `node:crypto`), `refused` in `TrustAnswer`, `constraints`/`item` in `TrustKeyDeclaration`;
   authorised update of the trust tests; new unit and end-to-end tests. Files: `clients/typescript/**`. Verify: `npm
   --prefix clients/typescript test`.
5. **Trial on the boundaries.** `examples/baas_trial/trial.py`: connector reads with the connector token, the
   rule-based second extraction with the verifier token, weighted capture and outcomes as signed reports; report
   records which credential produced each promotion basis. Files: `examples/baas_trial/trial.py`, regenerated
   `results/report-fake.*`. Verify: `brain.test_baas_trial` green with zero wrong trusted answers.
6. **Docs.** `neurons/README.md`, `neurons/CHANGELOG.md`, `docs/BRAIN_AS_A_SERVICE.md` implementation status. Verify:
   `bash .harness/dod.sh` green.
7. **Full suite and final review.** Full discovery (only the five Base-known Windows CLI failures allowed), then the
   reviewer subagent on the full diff against Base. Verify: dod green and reviewer APPROVE quoted in STATUS.
