State: IN_PROGRESS
Step: 5/7 - Base: feat/live-brain-observability@228baf2
Task: Automatic trust core (Brain-as-a-Service, no human in the loop).
Owner decisions: (1a) evidence-less knowledge stays provisional behind an E0 gate; (2) Anthropic only, no E3 verifier pair.
Approval: human ran approve.sh; gate armed for this GOAL/dod (sha256 -c .harness/.approved OK on 2026-10-25). Human said "go" on 2026-10-25.
Process note: steps 1 and 2 were implemented together before the gate was armed, so they are reviewed and committed together as "steps 1-2".
Current work: step 4 - TypeScript client: captureTrust, trustEvidence, answerTrust, trustClaim, trustStats, declareTrustKey, groundTrustDocument, adminTrustEvidence, typed results and evidence union; unit tests (routes, bodies, tokens, retries, 422 not retried, admin token required) and an end-to-end test against a real server (high-risk claim trusted by a source read with no human, E5 refused with the brain token, personal_data 422, replay, restart); README section.
Last verify (step 4):
    before the client patch: npm test -> error TS2339: Property 'declareTrustKey' does not exist on type 'BrainClient' (build fails)
    after: npm --prefix clients/typescript test -> # tests 44 / # pass 44 / # fail 0 / # skipped 0
Reviewer (step 4): APPROVE - rejections 0/3 - "VERDICT: APPROVE"; recommended (non-blocking): retry tests for answer/claim/stats/ground, weight in capture body, README E3 wording; carried into step 5's diff.
Reviewer (step 2): APPROVE - rejections 2/3 (committed 0f3fa0b)
Reviewer (step 3): APPROVE - rejections 2/3 - "VERDICT: APPROVE ... both blocking items from my second REJECT are fixed"; optional PLAN route list updated.
Next action: step 5 (trial on the core) plus the step-4 recommended follow-ups.
Live evaluation: not run; planned after the offline gate, capped at USD 1; needs the owner's explicit go-ahead before any paid call.
Product readiness: NOT ESTABLISHED.
