# Approved UI Direction: Execution Amendment

Base: feat/live-brain-observability@31b3455, including the uncommitted core/SDK implementation already reviewed in steps 2-6.
Human design approval: "perfect" on 2026-10-22, in response to the two-flow UI review and proposal.
Gate: blocked until the human promotes next/GOAL.md and next/dod.sh and re-arms approval. Do not edit the active frozen files as the agent.

## Local Hypothesis And Evidence

The demo's live-chat adapter, not the new core resolver, controls the observed failures. It reads every fact and calls interpretation/composition for each answered turn; a new episode drops prior allergy declarations. A focused disposable-Brain probe returned Malbec with a Flat White veto on the first dairy-allergy request, then Flat White without vetoes on a same-conversation follow-up. Each turn sent eight facts and made two mocked model calls; neither called knowledge/resolve. The existing desktop/mobile browser suite passes despite this defect.

The smallest discriminating implementation check is a same-session allergy follow-up through the real HTTP adapter, asserting the stored restriction still blocks an unsafe answer. A warm equivalent request must then show an actual knowledge/resolve request and no mandatory model or source acquisition call. Build this regression before changing the orchestration.

## Steps

1. **Session safety and knowledge-first orchestration.** Extend live-chat.mjs and its existing helpers with explicit backend-bound test identities, persisted episode context, optional feedback and the knowledge SDK path. Add reuse-flow.test.mjs using existing disposable fixtures; first reproduce the allergy regression. Preserve legacy ranking tests. Verify focused acceptance and existing live-demo tests immediately; reviewer required.
2. **Two domain source workflows.** Implement labeled disposable returns policy/order and waiter menu/availability adapters using the existing knowledge schema and returns contract. Keep authoritative-source publication distinct from observations and feedback. Add source version changes, expiry, conflicts, unknowns, guest/customer isolation and candidate/refusal coverage. Domain code stays out of core. Verify both cold/warm paths, provenance and actual call counters; reviewer required.
3. **Runtime lifecycle.** Separate process restart preserving directory/state from confirmed reset and new conversation in demo-runtime.mjs/server.mjs. Stop the previous writer before starting its replacement; preserve server-side credentials and session access appropriately. Test real process exit/restart and subsequent reuse without acquisition, with reliable Windows cleanup and failure handling. Reviewer required.
4. **UI and public contracts.** Update the existing demo surfaces, contracts/catalog, samples and README. Present decisions, provenance/freshness, first/warm work and source controls; label mocked sources/provider usage. Expose separate lifecycle actions and optional feedback. Include all five knowledge operations without removing old operations. Add browser acceptance and inspect desktop/mobile screenshots and graph pixels. Reviewer required.
5. **Regression and combined final review.** Run the amended DOD, all browser suites and SDK/console tests; preserve/report prior full Python results and rerun meaningful core checks if any core code changes. Finish the original step 7 documentation/review without inventing acceptance of baseline failures. Final reviewer covers the full diff against Base plus the UI scope. COMPLETE only after a passing armed DOD and final APPROVE. No commit or branch creation without explicit permission.

## Limits

- No paid model calls, live brain seeding, private configuration reads, source-system writes or infrastructure changes.
- Existing core acceptance checks are retained in the proposed DOD. Full browser regression remains a separate required command so the focused gate stays bounded.
- UI source fixtures are not production integrations. Deterministic/mocked evidence is not a live economic benchmark.
- Review each step; retain rejection history and stop at three rejections. Do not treat expected-red reproduction as a passing implementation.
- Preserve the original PLAN/STATUS history. After human reapproval, append this execution amendment to the active plan and record the new phase without resetting completed core reviews.