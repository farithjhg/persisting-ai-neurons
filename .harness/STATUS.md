State: IN_PROGRESS
Step: 6/7 - Base: feat/live-brain-observability@228baf2
Task: Automatic trust core (Brain-as-a-Service, no human in the loop).
Owner decisions: (1a) evidence-less knowledge stays provisional behind an E0 gate; (2) Anthropic only, no E3 verifier pair.
Approval: human ran approve.sh; gate armed for this GOAL/dod (sha256 -c .harness/.approved OK on 2026-10-25). Human said "go" on 2026-10-25.
Process note: steps 1 and 2 were implemented together before the gate was armed, so they are reviewed and committed together as "steps 1-2".
Current work: step 5 - examples/baas_trial/trial.py drives the core through the server's /trust routes (declare keys, ground the FAQ, capture, E0/E1/E2/E4/E5 evidence, answer, claim views, stats); no private policy (no Claim class, _evaluate, _transition, _mature or /knowledge/publish). The simulated connector, customers and optional reviewer stay in the trial. tests/brain/test_baas_trial.py keeps every earlier assertion and adds: trust_keys, policy trust/1, state counts equal core stats, promotions > 0 with zero human review, core rejects a wrong seed extraction, the trial source owns no policy. results/README.md marks the earlier Haiku report as produced by the old private policy; report-fake.* is the offline core-driven run. Step-4 review follow-ups: retry coverage for every trust method, weight on the wire, evidence snapshot, README E3 wording.
Last verify (step 5):
    strengthened brain.test_baas_trial against the old trial: Ran 5 tests / FAILED (failures=1, errors=2)
    against the core-driven trial: Ran 5 tests in 12.997s / OK
    tests/brain discover: Ran 276 tests in 50.828s / OK
    offline fake run (600 questions): trusted 243 answers, 0 wrong; model calls 358 vs 600 baseline; 12 promotions, all basis E2, 0 human review; learning-from-use check FAIL (0 promotions needed E4)
    npm --prefix clients/typescript test (with follow-ups): # tests 44 / # pass 44 / # fail 0
Reviewer (step 5): APPROVE - rejections 0/3 - "I approve. AC5 is met and no assertion was weakened." Recommended for step 6: docs say E4 can promote only grounded claims under trust/1; count trial-side seed drops separately; rename 'learned' to 'model-proposed'.
Reviewer (step 4): APPROVE - rejections 0/3 - "VERDICT: APPROVE"; recommended (non-blocking): retry tests for answer/claim/stats/ground, weight in capture body, README E3 wording; carried into step 5's diff.
Reviewer (step 2): APPROVE - rejections 2/3 (committed 0f3fa0b)
Reviewer (step 3): APPROVE - rejections 2/3 - "VERDICT: APPROVE ... both blocking items from my second REJECT are fixed"; optional PLAN route list updated.
Next action: step 6 (implementation status, README, CHANGELOG) plus the step-5 recommendations.
Live evaluation: not run; planned after the offline gate, capped at USD 1; needs the owner's explicit go-ahead before any paid call.
Product readiness: NOT ESTABLISHED.
