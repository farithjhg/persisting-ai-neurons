# Plan: Automatic Trust Core

1. **Contract tests first.** Write `tests/brain/test_trust.py` covering every operation's argument/response schema and every policy rule in GOAL (red). Verify: tests import and fail only for missing `neurons.trust`.
2. **Core `neurons/trust.py`.** Catalogue nodes per key, claim nodes per claim with an append-only evidence list, pure `evaluate(claim, policy, now)`, idempotent event ids, subject scoping, ttl, probation, E1 verbatim + fidelity check against grounded documents, E2 compare/withdraw, E3 pair gate (no pairs configured), E5 optional. Export from `neurons/__init__.py`. Verify: `tests/brain/test_trust.py` green; full `tests/brain` green; stdlib-only check.
3. **HTTP and MCP.** Routes `/v1/brains/{name}/trust/(capture|evidence|answer|stats)` and `/admin/trust/(keys|documents)`; MCP tools with the same dispatch. Write `tests/server/test_trust.py`. Verify: new and existing server suites green (excluding the known Windows SIGTERM cases in `test_cli`).
4. **TypeScript SDK.** Typed methods and tests. Verify: `npm --prefix clients/typescript test`.
5. **Trial on the core.** Replace the trial's private policy with calls to the core API through the real server; keep the report metrics. Update `tests/brain/test_baas_trial.py`. Verify: offline trial test green, zero wrong trusted answers, report shows promotions by basis and no E5.
6. **Docs.** Implementation status in `docs/BRAIN_AS_A_SERVICE.md`, `neurons/README.md`, `neurons/CHANGELOG.md`. Verify: `bash .harness/dod.sh` green.
7. **Live re-run and final review.** Run the trial against Anthropic Haiku 5.5 with a USD 1 cap, record the report, then the reviewer subagent on the full diff against Base. Verify: dod green and reviewer APPROVE quoted in STATUS.
