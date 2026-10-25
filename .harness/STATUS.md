State: IN_PROGRESS
Step: 7/7 - Base: feat/live-brain-observability@228baf2
Task: Automatic trust core (Brain-as-a-Service, no human in the loop).
Owner decisions: (1a) evidence-less knowledge stays provisional behind an E0 gate; (2) Anthropic only, no E3 verifier pair.
Approval: human ran approve.sh; gate armed for this GOAL/dod (sha256 -c .harness/.approved OK on 2026-10-25). Human said "go" on 2026-10-25.
Process note: steps 1 and 2 were implemented together before the gate was armed, so they are reviewed and committed together as "steps 1-2".
Current work: step 6 - docs/BRAIN_AS_A_SERVICE.md "Implementation status" (implemented, not implemented and known limits, measured; product readiness not established) and a revision-log row; neurons/README.md "Automatic trust (unreleased)" section with a verified example; neurons/CHANGELOG.md Unreleased entry. Step-5 recommendations: trial counts seed rows it drops (no second extraction) apart from core refusals, labels model-proposed claims, tests assert both counts; report-fake regenerated; docs state that E4 can promote any non-strict claim with a valid independent item (here 3 grounded seed claims and 9 E2-backed returns.window_days claims, 7 model-proposed), that none reached the weighted 3.0 in this run (best matured total 1.0), and that zero human review is near-guaranteed by construction.
Last verify (step 6):
    before the docs: bash .harness/dod.sh -> DOD FAIL: BRAIN_AS_A_SERVICE.md has no implementation status section (all tests before it green)
    after review-2 fixes: bash .harness/dod.sh -> Ran 302 tests in 73.106s OK # tests 44 # pass 44 # fail 0 DOD PASS
    tests/brain discover: Ran 277 tests in 53.364s / OK; brain.test_baas_trial: Ran 6 tests / OK
    instrumented offline run: 12 non-strict claims with an independent item (3 E1 seed, 9 E2 returns.window_days, 7 model-proposed); best matured weighted accept total 1.0 of 3.0; the trial submitted 56 accepts (30 at weight 1.0, 26 at 0.25; 151 of 300 customers weigh 1.0), the core stored 55 on 20 of 44 claims and dropped 1 exact repeat
Reviewer (step 6): APPROVE - rejections 2/3 - "Both earlier blocking items are fixed. I re-measured every new number and each one matches". Minor carried to step 7: 'never becomes trusted' holds on the automatic path only (E5 or a configured E3 pair can still promote); rewrap long lines.
Reviewer (step 5): APPROVE - rejections 0/3 - "I approve. AC5 is met and no assertion was weakened." Recommended for step 6: docs say E4 can promote only grounded claims under trust/1; count trial-side seed drops separately; rename 'learned' to 'model-proposed'.
Reviewer (step 4): APPROVE - rejections 0/3 - "VERDICT: APPROVE"; recommended (non-blocking): retry tests for answer/claim/stats/ground, weight in capture body, README E3 wording; carried into step 5's diff.
Reviewer (step 2): APPROVE - rejections 2/3 (committed 0f3fa0b)
Reviewer (step 3): APPROVE - rejections 2/3 - "VERDICT: APPROVE ... both blocking items from my second REJECT are fixed"; optional PLAN route list updated.
Next action: step 7 - final reviewer on the full diff vs Base; the live Anthropic re-run needs the owner's go-ahead and ANTHROPIC_API_KEY (not set).
Live evaluation: not run; planned after the offline gate, capped at USD 1; needs the owner's explicit go-ahead before any paid call.
Product readiness: NOT ESTABLISHED.
