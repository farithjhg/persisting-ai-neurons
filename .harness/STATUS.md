State: COMPLETE
Step: 7/7 - Base: feat/live-brain-observability@228baf2
Task: Automatic trust core (Brain-as-a-Service, no human in the loop).
Owner decisions: (1a) evidence-less knowledge stays provisional behind an E0 gate; (2) Anthropic only, no E3 verifier pair.
Approval: human ran approve.sh; gate armed for this GOAL/dod (sha256 -c .harness/.approved OK on 2026-10-25). Human said "go" on 2026-10-25.
Process note: steps 1 and 2 were implemented together before the gate was armed, so they are reviewed and committed together as "steps 1-2".
Current work: step 7 - live re-run done by the owner (see Live evaluation). Recorded in examples/baas_trial/results (report-claude-haiku-5-5.* replaced; results/README.md relabelled) and in the design doc's Measured section. Final reviewer asked to check this delta before COMPLETE.
Last verify (step 7):
    bash .harness/dod.sh -> Ran 302 tests in 81.448s OK # tests 44 # pass 44 # fail 0 DOD PASS
    live report: policy trust/1, 600 questions answered, $0.02566, 359 model calls, 0 captures refused, wrong_ever_trusted 0, no secrets in the JSON
Reviewer (final, live delta): APPROVE - "VERDICT: APPROVE ... Every figure matches the staged report JSON, the report shows no budget stop and no secrets, the wording does not overstate, and dod still passes. ... Required changes: none."
Reviewer (final): APPROVE - rejections 1/3 - "VERDICT: APPROVE ... The one blocking item is fixed ... Required changes: none."
Reviewer (step 6): APPROVE - rejections 2/3 - "Both earlier blocking items are fixed. I re-measured every new number and each one matches". Minor carried to step 7: 'never becomes trusted' holds on the automatic path only (E5 or a configured E3 pair can still promote); rewrap long lines.
Reviewer (step 5): APPROVE - rejections 0/3 - "I approve. AC5 is met and no assertion was weakened." Recommended for step 6: docs say E4 can promote only grounded claims under trust/1; count trial-side seed drops separately; rename 'learned' to 'model-proposed'.
Reviewer (step 4): APPROVE - rejections 0/3 - "VERDICT: APPROVE"; recommended (non-blocking): retry tests for answer/claim/stats/ground, weight in capture body, README E3 wording; carried into step 5's diff.
Reviewer (step 2): APPROVE - rejections 2/3 (committed 0f3fa0b)
Reviewer (step 3): APPROVE - rejections 2/3 - "VERDICT: APPROVE ... both blocking items from my second REJECT are fixed"; optional PLAN route list updated.
Next action: none for this task. Production readiness is NOT ESTABLISHED; the next phases (storage integrity, evidence boundaries and hard constraints, subject erasure, operations, readiness command) each need their own harness contract armed by the owner. A draft storage-integrity contract is being prepared in a separate session.
Live evaluation: run by the owner on 2026-10-25 (owner ran the command after setting ANTHROPIC_WORKSPACE_ID): Claude Haiku 5.5, 600 questions, policy trust/1, cost $0.02566 of the USD 1 cap; trusted 243 answers, 0 wrong; 359 model calls vs 600 baseline; promotions 12, all E2; 0 human review; model wrong 2/145 (both unrecognised phrasings); learning-from-use check FAIL. Report: examples/baas_trial/results/report-claude-haiku-5-5.md.
Product readiness: NOT ESTABLISHED.
