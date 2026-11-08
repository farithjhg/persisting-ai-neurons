# Neurons: Product-Quality and Go-to-Market Spec

*Spec v0.1 · 1 November 2026 · Follows the unicorn challenge assessment. Items marked (H) are hypotheses to be replaced by data, not facts.*

## 1. Purpose and decision rules

**Goal:** reach the quality bar at which one customer in a regulated vertical will pay for Neurons and run it in production, and find that customer before most of the engineering is built.

**Rules that govern every decision below:**

- **Evidence before engineering.** Each phase unlocks only when the previous gate passes. A failed gate means stop or pivot, not push on.
- **Claim only what can be proven.** The product claim is *deterministic policy enforcement on the governed path, with replayable audit*. Never "zero hallucination", never "provably correct".
- **Fail closed.** When the Brain is unsure, it declines (MISS or human handover). It never guesses.
- **Solo-founder realism.** Scope is sized for one architect with AI-assisted development. Anything that needs a team is deferred, bought or partnered.
- **Not legal advice.** Liability, GDPR and EU AI Act positions need review by qualified counsel before any contract is signed.

## 2. Assumptions to confirm or overturn in Phase 0

1. The buyer's pain is the cost of a wrong automated answer (fine, claim, complaint, rework), not LLM token cost.
2. A customer's policy domain can be expressed as 20-200 explicit rules (constraints) plus a stable fact base.
3. Enough traffic repeats around those rules for HIT coverage to matter (target set in section 7).
4. A compliance, risk or operations owner can sponsor a paid pilot without a procurement cycle longer than 8 weeks. (H)
5. The founder can access 2-3 relevant buyers through warm introductions, not cold outreach alone. (H)
6. If any channel runs through an employer's customers, domain knowledge or time, the employment contract's outside-activity and IP clauses must be checked first.

## 3. Positioning and ideal customer

**Positioning statement:** Neurons is a deterministic policy-enforcement and audit layer for customer-facing AI agents. Your LLM talks; Neurons decides what is allowed, and can prove why.

### 3.1 Wedge selection (decide by end of week 2)

Score each candidate 1-5 on each criterion; the highest total with a reachable buyer wins.

| Criterion | Why it matters |
| --- | --- |
| Cost of a wrong answer | Sets the premium a buyer will pay for audit |
| Codifiable policy | 20-200 rules that change quarterly, not daily |
| Repetitive traffic | Drives HIT coverage |
| Data access feasibility | Logs obtainable under a DPA within weeks |
| Reachable buyer | A named person you can meet within 3 weeks |
| Regulatory pull | A rule or auditor that asks for traceability |
| Competitive intensity | Lower is better |

**Candidates:**

| Candidate | Initial read |
| --- | --- |
| Insurance coverage and claims-status assistants (Spain/EU) | **Leading hypothesis.** High cost of wrong answers, explicit policy wording, regulatory attention |
| Automotive dealer warranty and goodwill-policy assistants | **Runner-up.** Rules defined by manufacturers, money attached to each decision; strong only if access is clean |
| Consumer lending and fintech support (complaints, refunds, chargebacks) | Plausible; crowded with compliance tooling |
| Public-sector benefits and grant eligibility | Strong fit for deterministic rules; long procurement cycles |
| Healthcare administration | Avoid for now: special-category data raises the compliance bar before any revenue |

### 3.2 Buyer map

- **Economic buyer:** head of risk, compliance, claims operations or customer operations.
- **Champion:** the AI or digital product lead who wants to ship an agent but cannot get compliance sign-off.
- **Blocker:** security, DPO and legal. They must be engaged in week 1 of any pilot, not at the end.

### 3.3 Disqualifiers

Decline or deprioritize prospects with: no production or imminent agent, policies that are unwritten or change daily, no executive sponsor, a requirement for certifications you do not yet hold as a condition of even a pilot, or interest only in token savings.

## 4. Product definition for v1

### 4.1 Integration modes

| Mode | Behaviour | Purpose |
| --- | --- | --- |
| **Shadow** | Brain runs beside the existing agent and never speaks. Decisions are logged and compared | Zero-risk pilot entry; produces the replay evidence |
| **Advisory** | Brain proposes and vetoes; a human or the host approves | First step toward production |
| **Enforced** | Brain vetoes and required actions are binding on the governed path | Production mode, only after gates pass |

### 4.2 In scope

- Consult API with HIT, MISS and veto outcomes, each carrying grounding and policy version.
- Fail-closed mapping from free text to policy intents (section 6, WS1).
- Policy authoring pipeline with human approval queue (WS2).
- Per-caller scoped, short-lived credentials and per-tenant isolation (WS3, WS4).
- Subject-level erasure that preserves replay integrity (WS5).
- Audit export: for any decision, the rule, source clause, policy version, inputs (masked) and outcome.
- Shadow-mode comparison report generator.

### 4.3 Out of scope for v1

- Self-serve signup, billing automation, tenant console beyond a minimal admin.
- A hosted connector registry or credential vault (connectors stay in the host stack).
- Autonomous LLM derivation of policy without human approval.
- Inter-agent authentication (A2A) and certification programs (revisit after the first paid pilot).
- Any claim of regulatory compliance on behalf of the customer.

## 5. Quality bar

The product counts as **delivered** only when every row passes in a customer-like environment.

| Dimension | Requirement | Verification |
| --- | --- | --- |
| Decision determinism | Same inputs and policy version always yield the same decision; replay from the log reproduces state | Automated replay test on every build |
| Mapping safety | False-HIT rate per risk tier is below the customer's current baseline error rate (set with the customer); high-risk intents never return HIT without confirmation | Labelled golden set, section 7 |
| Fail-closed behaviour | Below-threshold confidence always routes to MISS or handover | Adversarial and out-of-domain test suite |
| Veto integrity | No input phrasing, injected text or learned weight can lift a veto | Property-based and red-team tests |
| Security | Short-lived scoped credentials, per-caller attribution in logs, no shared static tokens, secrets rotated | Independent penetration test before production |
| Privacy | PII masked before storage and model calls; subject erasure completes within the contractual window | Erasure drill with evidence |
| Availability | Target 99.5% in pilot (H); RPO 15 minutes, RTO 4 hours | Restore drill executed and timed |
| Latency | p95 consult HIT under 100 ms, MISS context slice under 300 ms (H) | Load test at 3x expected peak |
| Auditability | Auditor can reconstruct any decision within 5 minutes from an ID | Audit walkthrough with customer compliance |
| Developer experience | A new engineer reaches a working shadow integration in under one day | Timed onboarding with a customer engineer |

## 6. Technical workstreams

### WS1. Fail-closed mapping layer (highest priority)

The riskiest component, because a wrong mapping yields a confident, cited, wrong answer.

- Mapping returns a candidate intent, a confidence, and a margin over the runner-up. HIT requires all three to clear per-risk-tier thresholds.
- Risk tiers on every intent. High-tier intents require slot confirmation ("You are asking about X for policy Y, correct?") or handover.
- Out-of-domain detector so unfamiliar questions go to MISS.
- Every mapping decision is logged with its inputs so errors can be audited and the golden set can grow.

### WS2. Policy authoring pipeline with approval

- Input: policy documents, FAQs, clause tables. Output: candidate FACTs and constraints as structured proposals only.
- Each proposal carries its source span. Nothing becomes a FACT without named human approval, and approvals are versioned.
- Constraint extraction from prose is treated as assisted drafting, not automation. Expect the first customer's rules to be modelled jointly in a workshop.
- Diff view between policy versions so changes can be reviewed by compliance.

### WS3. Identity and access

- Replace static bearer tokens with short-lived scoped credentials (OAuth 2.1 client credentials or equivalent), one identity per calling system.
- Per-caller attribution on every log line; roles for operator, admin, auditor and consult-only.
- Key rotation for report and admin keys.

### WS4. Tenancy and hosting

- Decide between pooled multi-tenant with namespace isolation and single-tenant per customer. For the first 2-3 customers, **single-tenant deployments are acceptable** and cheaper to build; pooled hosting is a post-revenue decision.
- Per-tenant rate limits and LLM budget caps on the MISS path.

### WS5. Erasure compatible with an append-only log

This is an architecture decision, not a ticket. Options to evaluate in a one-week spike:

1. **Crypto-shredding:** encrypt each data subject's episodic and evidence payloads under a per-subject key stored outside the log; erasure deletes the key. The log stays append-only and replay still works over non-personal state.
2. **Compaction with tombstones:** periodic log rewrite that drops erased subjects, with a signed manifest to preserve auditability.
3. **Hybrid:** crypto-shredding for personal payloads plus compaction for housekeeping.

Open legal question: whether aggregated learned weights derived from many subjects are personal data. Get counsel's view before choosing.

### WS6. MISS-path hardening

- Provenance delimiters and spotlighting on the context slice handed to the host LLM.
- Output of the host LLM re-enters the Brain only as a provisional candidate, never trusted.

### WS7. Observability

- Per-tenant metrics: HIT rate, MISS rate, veto rate, handover rate, false-HIT reports, trust withdrawals, log growth.
- Alerts on anomaly patterns (sudden promotion or withdrawal spikes, evidence-poisoning signatures).

### WS8. Operations and recovery

- Automated backups with a quarterly timed restore drill.
- Verify file-locking behaviour on the chosen storage before committing to it for production.
- Runbooks and an incident process.

### WS9. Developer experience

- Consult SDK (TypeScript and Python), quickstart, and a sample shadow-mode integration.
- A sandbox brain with a sample policy for evaluation.

## 7. Evaluation harness (build first, reuse for every customer)

**Datasets**

- **Golden set:** 300-500 real or realistic customer questions, labelled by a domain expert with the correct intent or "no governed intent". (H on size.)
- **Adversarial set:** paraphrases, typos, mixed languages, prompt-injection attempts, near-miss intents.
- **Drift set:** refreshed monthly from production shadow logs.

**Metrics**

| Metric | Definition | Pilot gate (H) |
| --- | --- | --- |
| HIT coverage | Share of in-scope traffic answered by HIT | Set from the buyer's economics; reject if below 25% |
| False-HIT rate | HIT with a wrong intent or wrong answer, per risk tier | Below the customer's baseline; zero tolerated for the highest tier |
| Fail-closed rate | Out-of-domain questions correctly routed to MISS | Above 99% |
| Veto recall | Policy violations in the test set that were caught | Above 99% |
| Handover rate | Share routed to humans | Tracked, no target |
| Decision agreement | Brain decision versus human expert on shadow traffic | Reported with confidence intervals |

Thresholds are placeholders. Replace them with numbers derived from the buyer's cost of an error and cost per human handover.

## 8. Phased plan with gates

### Phase 0: Discovery and wedge decision (weeks 0-3)

- Run 15-20 discovery conversations (section 9).
- Score the wedge candidates and choose one.
- Build the evaluation harness skeleton on synthetic data.
- **Gate 0:** at least 3 qualified prospects confirm a current or planned production agent and name an owner for the pilot. **Fail:** fewer than 2 prospects after 20 conversations means change the wedge or stop.

### Phase 1: Shadow pilot (weeks 4-10)

- Sign a DPA and a fixed-fee pilot with one design partner (second partner in parallel if possible).
- Model 20-50 rules for one narrow policy domain jointly with the partner.
- Build WS1, WS2 (minimal), and the shadow report. Single-tenant deployment.
- **Gate 1:** golden-set results meet section 7 gates, and the partner's compliance owner confirms the audit export is useful for their review. **Fail:** coverage or false-HIT outside bounds after two tuning cycles means stop or re-scope the domain.

### Phase 2: Paid production pilot (weeks 11-20)

- Advisory mode, then Enforced mode for the lowest-risk intents.
- Deliver WS3, WS5 (chosen option), WS6, WS7, WS8, and the independent penetration test.
- **Gate 2:** partner signs a production agreement or recurring contract; erasure drill and restore drill pass; no unresolved high-severity finding.

### Phase 3: Repeatability (weeks 21-36)

- Productize what was done by hand (authoring pipeline, onboarding, reports).
- Decide on pooled hosting and certification (SOC 2 or ISO 27001) based on pipeline demand, not before.
- **Gate 3:** two more customers onboarded using the packaged process, each in under half the time of the first.

## 9. Customer discovery and go-to-market

### 9.1 Target list

- Build a list of 60 named accounts in the chosen wedge (H), each with a role-level contact hypothesis.
- Prioritize companies already shipping or announcing AI assistants for customers, since they feel the compliance friction now.

### 9.2 Channels, ranked by likely conversion

1. **Warm introductions** from your professional network and former colleagues in the vertical.
2. **Existing audience:** technical posts and articles on LinkedIn and dev.to about governing agents with deterministic policy and audit. Offer a free "policy readiness review" as the call to action.
3. **Training and workshop channel:** the academy and consulting practice already in place can seed conversations with architects at target firms.
4. **Industry events and associations** in the vertical (insurance, banking, dealer groups).
5. Cold outreach last, and only with a specific, researched hook.

### 9.3 Discovery conversation guide

Goal: learn, not pitch. Ask about past behaviour, not hypothetical interest.

- Which customer-facing questions would you never let an AI answer without review? What happened the last time one went wrong?
- Who signs off on an AI agent going live, and what do they ask for?
- How do you evidence a decision to an auditor or regulator today?
- What does a wrong answer cost you, in money and in effort to fix?
- What have you already tried, and why did it stall?
- If this worked, who else would need to agree, and how long does approval typically take?

**Signals of real pain:** a specific incident, an existing budget line or workaround, a person already blocked, a deadline. **Signals of politeness:** "interesting, send me something", no named owner, no incident.

### 9.4 The offer

- **Free:** a 2-hour policy readiness review of one process: which rules are codifiable, what a shadow pilot would measure.
- **Paid pilot:** fixed-fee, 6-8 weeks, shadow mode, jointly modelled rules, a written results report, and a defined path to production. Pilot fee has a written credit against year-one contract. (Fee range in section 10.)

### 9.5 Pipeline planning assumptions (H)

| Stage | Target |
| --- | --- |
| Conversations held | 30 |
| Qualified (pain, owner, data access) | 10 |
| Pilot proposals sent | 4 |
| Paid pilots signed | 1-2 |

If the conversion is far worse, the signal is about the wedge or the message, not the volume. Change one, then repeat.

### 9.6 Credibility assets to build in parallel

- A public technical note on the architecture and its limits, including what the Brain does not do.
- A security and privacy pack: architecture diagram, data flow, subprocessors, erasure approach, test results.
- A short case study from the shadow pilot, with the partner's approval.

## 10. Commercial model (hypotheses)

| Element | Hypothesis |
| --- | --- |
| Paid pilot | Fixed fee of roughly EUR 8,000-15,000 for 6-8 weeks, credited against year one (H) |
| Platform subscription | EUR 2,000-5,000 per month per governed workflow or domain (H) |
| Usage component | Small per-governed-decision fee above an included volume, to align with value (H) |
| Services | Policy modelling workshops billed separately at day rates |

Validate by asking prospects to react to a price early, in conversation 3 or 4, not after the pilot.

## 11. Compliance, liability and legal

- **Contract structure:** DPA, limitation of liability, clear statement that the customer owns the policy content and its correctness, and that Neurons enforces the approved rules.
- **Insurance:** obtain professional indemnity (errors and omissions) and cyber cover before production use.
- **Allocation of responsibility under the EU AI Act:** determine with counsel whether you act as provider of a component, and what documentation customers will need. Do not claim to make a customer compliant.
- **GDPR:** controller and processor roles, lawful basis, retention, subprocessors (including the LLM host), data location in the EU.
- **Certification:** defer SOC 2 or ISO 27001 until a signed customer asks for it; use the security pack and a third-party penetration test in the meantime.
- **Employment and IP:** confirm in writing that the product, its code and any customer relationships do not conflict with any employer's contract or IP terms.

## 12. Risks and kill criteria

| Risk | Mitigation | Stop condition |
| --- | --- | --- |
| Mapping errors cause wrong cited answers | Fail-closed design, risk tiers, golden set | False-HIT above bound after two tuning cycles |
| No buyer will pay for audit | Early price test, paid pilot | No paid pilot after 30 conversations and one wedge change |
| Policy modelling is too manual to scale | Joint workshops, reusable templates per vertical | First customer takes more than 3x planned modelling effort |
| Erasure design blocks sales | WS5 spike in the first month | No viable option that counsel accepts |
| Hyperscalers bundle similar features | Stay narrow and vertical, own the audit workflow and customer relationship | Two target customers choose a bundled option for the same need |
| Founder bandwidth | Strict phase gates, single-tenant first, buy rather than build | Calendar slips by more than 50% on any phase |
| Liability from a wrong decision | Contracts, insurance, shadow-first rollout | Insurer refuses cover |

## 13. The first 30 days

**Week 1**

- Confirm employment and IP position; decide the working vertical shortlist (2 candidates).
- List 60 target accounts and 15 warm-introduction paths.
- Draft the discovery guide and the one-page problem statement.

**Week 2**

- Hold 8-10 discovery conversations.
- Score the wedge candidates; commit to one.
- Start the WS5 erasure spike (timeboxed to one week).

**Week 3**

- Hold 8-10 more conversations; present the policy readiness review to the best 3.
- Draft the pilot proposal and a first-pass DPA with counsel.
- Build the evaluation harness skeleton on synthetic data.

**Week 4**

- Send pilot proposals to qualified prospects.
- Run the Gate 0 review; decide continue, change wedge, or stop.

## 14. Open decisions

1. Final wedge, once discovery is done.
2. Single-tenant first or pooled hosting.
3. Erasure approach, after the spike and counsel's view.
4. Whether to keep the name and "Brain as a Service" framing, or position as a governance layer.
5. Weekly time budget available, which determines whether phase dates hold.
