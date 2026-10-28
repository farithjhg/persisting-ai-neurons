# Brain as a Service: design council record

The council reviews [BRAIN_AS_A_SERVICE.md](BRAIN_AS_A_SERVICE.md) in rounds. Members are independent subagents:

| Member | Agent | Role |
|---|---|---|
| Analyst | `.claude/agents/design-analyst.md` | Completeness (checklist C1-C17), consistency, repository grounding |
| Challenger | `.claude/agents/design-challenger.md` | Strongest reasons the idea fails; concrete, answerable challenges |
| Judge | `.claude/agents/design-judge.md` | Rules on each challenge; verdict STOP, ITERATE or ACCEPT |

Run it with the `design-council` command (`.claude/commands/design-council.md`). The author revises the design between
rounds; only the judge changes its status. STOP requires a kill criterion met by credible evidence that no reachable
design change avoids. ACCEPT means ready to plan phase 1, not proven.

## Rounds

### Round 1 (design revision 1) — VERDICT: ITERATE

**Analyst.** Of C1-C17: C3 covered; C14 (migration) missing; all others partial. Blocking gaps:
A-1.1 economics have no numbers and omit phrasing, extraction, seeding, audits, hosting; A-1.2 risk rules leave almost
nothing promotable automatically (K2); A-1.3 verification, outcome taxonomy, attribution and demotion undefined. Major:
A-1.4 no migration from the pilot and the 1,000-item rewrite-per-mutation registry; A-1.5 matching underspecified;
A-1.6 Gateway multi-tenancy undesigned and the "per-tenant encryption exists" claim false
(`infra/terraform/modules/brain_service/secrets.tf` has no `kms_key_id`); A-1.7 legal/compliance missing; A-1.8 no
evaluation design; A-1.9 phases without exit criteria, phase 2 cannot measure v4 hit rates. Minor: A-1.10 ops,
A-1.11 hard rules not wired into `resolve`, A-1.12 competition. Contradictions found: "0 model calls" vs phrasing by
model; "2 episodes" vs distinct subjects; `scope=subject` vs K distinct subjects; G2 vs K3 thresholds; the amendment
ignores RAG, routing and the KNOWLEDGE_REUSE contract; embedding matches are not replayable.

**Challenger.** CH-1.1 [fatal] at verified prices (Sonnet 5.5 $2/$10/$0.10 cache read; Haiku 5.5 $0.10/$0.50) a
cached support question costs ~$0.004 or less; 20-31% repetition caps savings at a few dollars a month for small
tenants, below a per-tenant container. CH-1.2 a "trusted hit" still needs extraction and phrasing calls. CH-1.3
verification is not much cheaper than generation; routing to a cheap model gets similar savings without a Brain.
CH-1.4 corroboration is the same model agreeing with itself; silence counted as success. CH-1.5 static similarity
thresholds have unbounded error (vCache). CH-1.6 learn-from-use only covers a near-empty intersection. CH-1.7 Sybil
subjects, model-chosen keys and transcripts enable poisoning. CH-1.8 GDPR Art. 28, erasure, controller drift,
liability. CH-1.9 the cost side is commoditised (prompt caching, semantic caches, Mem0, Fin at $0.99/outcome); the
surviving difference is governed correctness. CH-1.10 platform drift and opportunity cost. CH-1.11 the store cannot
absorb automatic capture. CH-1.12 popular stale claims never decay. CH-1.13 report-back cannot prove savings.

**Judge.** CH-1.1 PARTIALLY SUSTAINED (cost cannot be the headline for small tenants on cheap models; K1 not met as
written because hosting is a design choice, repetition data is not support-specific, frontier/high-volume tenants
differ). CH-1.8 and CH-1.13 PARTIALLY SUSTAINED; all other challenges and all analyst gaps SUSTAINED. Kill criteria
K1-K6 all AT RISK, none MET. Required revisions: (1) value proposition and numeric economics for two named domains;
(2) verification and promotion evidence contract with independent evidence; (3) learnable-share study protocol for
K2; (4) matching specification; (5) poisoning and staleness controls; (6) kill-criteria tests and phase exit criteria
with the head-to-head experiment; (7) full platform amendment and opportunity cost, with a reduced option;
(8) storage and migration; (9) tenancy, security, legal, report-back usage protocol; (10) ops and hard-rule wiring.
Owner input: D1 widened, D2-D6, headline value, displaced roadmap items, tenancy unit. Warning: if revision 2 cannot
show a credible cost or correctness case for one domain, or the learnable share looks negligible, expect K1, K2 or K4
to be met in round 2 or 3.

### Round 2 (design revision 2) — VERDICT: ITERATE

**Analyst.** 3 of the 10 required revisions addressed, 7 partial; §11 arithmetic verified correct but computed before
hosting. Blocking: A-2.1 report-back option R has no serving flow (all serving functions sit in the Gateway); A-2.2
non-inferiority at 1,000 per class has about 27% power (needs about 5,900 per arm unpaired); A-2.3 a 200-example
calibration floor cannot certify ε = 0.5% (needs at least 598). Major: no E4 in public-corpus replay; L decoupled from
promotion rules and G4; §9.4 bypasses §7; migration errors (`unknown` is console-only, subject-scoped `published` vs
E2-only, `lapsed` unmapped); not net of hosting; pooled isolation tested after pooled hosting is built; one EFS and one
KMS key for all brains (§5 partly false). Minor: K4/K5 logic, ops, undefined terms, unsourced numbers.

**Challenger.** CH-2.1 [fatal] governed correctness is already sold (Parlant, Rasa CALM, Bedrock Automated Reasoning
checks); only automatic learning is unique, and it is the least governed part. CH-2.2 E1 checks a quote, not
condition completeness. CH-2.3 different-family verifiers share errors ("models agree 60% of the time when both models
err", arXiv 2506.07962). CH-2.4 E4 rewards permissive answers and explicit accepts are rare. CH-2.5 option R cannot
test K2-K4. CH-2.6 net-of-hosting break-even 0.357-0.386 above cited repetition; a cheap-model router reaches 0.67;
labelling uncosted. CH-2.7 Bitext is synthetic and ABCD role-played: neither can measure L. CH-2.8 L = 10% is worth
about $240 a month. CH-2.9 statistics underpowered. CH-2.10 report-back usage is tenant-relayed. CH-2.11 a wrong
trusted claim replicates to everyone. CH-2.12-2.14 minor: identity, UX taxes, staffing.

**Judge.** CH-2.1 PARTIALLY SUSTAINED (headline not unique; evidence-gated promotion of model-proposed condition-scoped
claims is still unique and K4 has not been run). CH-2.6, CH-2.11, CH-2.14 PARTIALLY SUSTAINED; all other round-2
challenges and analyst gaps SUSTAINED. Round 1: CH-1.2, 1.7, 1.10, 1.11 RESOLVED; the rest carried forward. Kill
criteria all AT RISK, K4 highest. Required revisions: (1) narrow to governed learning and test K4 against an authored
no-learning arm; (2) make K2 economic and decidable, real partner transcripts mandatory for P0; (3) repair the
evidence contract (E1 fidelity, E3 agreement bound, E4 inadmissible alone for grants, blast-radius cap); (4) make the
first commitment able to run the kill tests, signed report-back, usage reconciliation; (5) fix statistics; (6)
recompute economics net of everything, router line, vendor price model, voice test; (7) repository-grounded
corrections; (8) minor items and staffing. **Escalation warning:** if round 3 still lacks a real partner corpus plan,
an economically derived K2 and a K4 test against an authored no-learning arm, the judge will escalate to the owner
recommending STOP on K2/K4, salvaging the trust core as platform roadmap work.

### Round 3 (design revision 3) — VERDICT: ITERATE, ESCALATED TO OWNER (no further document-only rounds)

**Analyst.** Checklist: 10 covered, 7 partial. Required revisions: 3 addressed, 5 partial. Escalation conditions:
economic K2 and authored K4 arm present in form but not executable; partner corpus plan is a commitment, not a plan.
Arithmetic correct except: the "net-of-hosting break-even 0.357-0.386" is the 20%-reduction target (real break-even
0.199-0.227); label count used 3 arms, K4 has 4; Clopper-Pearson floor for ε = 1.5% is 199. K2 values a learned hit
at $C_{miss}$ instead of $C_{gen} - f_x C_x$ (about 30% overstated). All repository claims checked true.

**Challenger.** CH-3.1 [fatal] under the design's own rule (3 weighted accepts, 7-day E4 wait, one contribution per
subject per claim) a claim needs about 63-313 accepting askers a month; on an assumed Zipf distribution only the
"neck" (2.3-15.5% of traffic) is learnable, not the tail. CH-3.2 learned claims cannot use E1, medium needs E2, E3
likely fails its own bound, so promotion is mostly E5 (human). CH-3.3 incumbents already draft rules from transcripts
with human approval (Decagon Autopilot, Suggestions, Duet Apprentice; Intercom Fin Recommendations; Sierra Expert
Answers). CH-3.4 the Brain cannot add keys, so authoring value is double-counted. CH-3.5 option R+ (patterns only)
cannot observe the tail. CH-3.6 the authored arm must be LLM-assisted (c'). CH-3.7 `ttl` erases threshold claims'
trusted lifetime. CH-3.8 export gives up the difference.

**Judge.** CH-3.2, 3.4, 3.5, 3.6 SUSTAINED; CH-3.1, 3.3, 3.7, 3.8 PARTIALLY SUSTAINED (incumbent quotes verified;
what none shows publicly is an open, BYO-model, self-hostable layer with deterministic per-claim serving, replay and
demotion). All analyst gaps SUSTAINED. K2 AT RISK (severe, closest to MET); K1, K3, K4, K5, K6 AT RISK. **Escalated**:
the partner-corpus blocker has survived three rounds (CH-1.6, CH-2.7, A-3.1) and only the owner can unblock it. STOP
not allowed: no kill criterion met on measured data and a reachable reframe exists. Recommendation: retire the
headline "governed learning of the long tail without a human bottleneck" and G2's "50% automatic". Owner chooses:
(1) continue as an **open, BYO-model drafter-and-gate** (drafts condition-scoped claims from resolved conversations;
E2/E5 approve; deterministic serving with replay, probation, demotion; export to authored platforms with demotion
propagated; must beat LLM-assisted authoring), with partner sourcing funded under a hard deadline and **no further
design rounds until a named partner's corpus is in hand**; or (2) **stop Brain-as-a-Service and salvage the trust
core** (claim model, evidence rows, replayable trust policy, probation/demotion/ttl, `grants` rule, hard rules in
`resolve`, new store and migration, key catalogue in the brain definition, signed report-back) as PLATFORM roadmap
items 2 and 4. Required revisions 1-9 apply only if the owner chooses (1); the next council input must be P0 results.

### Owner trial after round 3 (not a council round; simulated customers, real model)

`examples/baas_trial/trial.py` ran the section 7 policy (option R+) on a real `neurons` Brain over HTTP with Claude
Haiku 5.5. The returns world, seed FAQ, customers, outcomes and reviewer are simulated, so this is **not** P0 partner
data. Report: `examples/baas_trial/results/report-claude-haiku-5-5.md`.

- Upload: 21 FACT neurons, 45 synapses; 6 of 6 model-extracted seed claims passed E1 fidelity.
- 600 questions over 8 simulated weeks: Brain trusted 243 (0 wrong), Brain provisional 200 (0 wrong, one same-model
  verification call each), model 157 (2 wrong). Model calls 372 against 600 for model-only; $0.027 against $0.045.
- All 23 promotions came from source-of-record reads (E2) on `grants` keys or E2 `ttl` re-confirmation; **0 came from
  customer outcomes (E4)**. Same-family models only, so E3 was unavailable.
- Offline sensitivity (same policy, fake model): use-promoted traffic share in the final two weeks was 0-1.3% at 600
  questions with 5-10% explicit accepts, 20% at 25% accepts, and 15-38% at 3,000 questions; at 3,000 questions with
  10% accepts, 8 of 11 use-based promotions still needed human review.
- Reading: the serving, safety and source-of-record path works as designed; learning from use (K2, CH-3.1, CH-3.2)
  depends on volume and explicit-accept rate exactly as the council predicted, which only partner data can settle.
