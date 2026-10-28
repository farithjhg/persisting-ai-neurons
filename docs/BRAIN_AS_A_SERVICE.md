# Brain as a Service: design

Status: **ESCALATED TO OWNER after council round 3** (judge verdict ITERATE with escalation; no further document-only
rounds). The judge recommends retiring the current headline and choosing between an open, BYO-model drafter-and-gate
(only with a named design partner's corpus) or stopping and salvaging the trust core as platform roadmap work. See
the council record. Revision 3, 2026-10-23.
Owner: project owner. Council record: [BRAIN_AS_A_SERVICE_COUNCIL.md](BRAIN_AS_A_SERVICE_COUNCIL.md).

This document proposes turning the Brain into a multi-tenant service that **learns from use**: each tenant brings its
own LLM, seeds the Brain with its own data, and over time the Brain answers more questions without calling the model,
with the same or better outcomes. It extends, and in one place amends, the agreed scope in
[PLATFORM.md](PLATFORM.md). It builds on the knowledge-reuse pilot in [KNOWLEDGE_REUSE.md](KNOWLEDGE_REUSE.md).

## Implementation status

Updated 2026-10-25 by the Automatic Trust Core harness task, and on 2026-10-27 by the Evidence Boundaries and Pilot
Replay tasks.
Product readiness is **not established**: everything below is verified offline only, on simulated customers, unless it
says otherwise.

### Implemented

- **`neurons.TrustBrain`** (standard library only, policy version `trust/1`). Admin operations `declare_key` and
  `ground_document`. Caller operations `capture`, `evidence` (E0 to E4 with the brain credential, E5 only with the
  admin credential, each with an idempotent event id), `answer`, `claim` and `stats`. Catalogue keys, grounded
  documents and claims are EPISODIC nodes stored through the existing write-ahead log. They stay out of fact reads and
  queries, and the storage format is unchanged.
- **Policy.** Trust is recomputed from a claim's evidence, its key, the grounded documents and the clock, so a restart
  replays the same states. E0 and E4 alone never make a claim trusted. Low-risk keys need one independent item plus
  customer accepts that reach a weighted total of 3.0 after maturing for seven days with no negative (each customer
  counts once, at most weight 1.0, by default 0.25). Medium keys need source-of-record grounding or a source read plus
  those accepts. `grants` keys, high-risk keys and subject-scoped keys need a source read (E2) or the optional admin
  approval (E5), and customer outcomes never promote them. Every independent item, grounding included, expires with
  the key's ttl. `next` asks for a fresh source read (E2) on connector keys and a fresh grounding (E1) on grounded
  keys without a connector. Expired E3 and E5 items are not asked for again. A source mismatch, a review rejection, a
  negative during probation, any negative on a strict key, or two negatives within 30 days withdraw a claim for good.
  Subject-scoped claims never answer another subject. E5 is an optional admin override that no path requires.
- **Grounding (E1).** The quote must occur verbatim, at least 8 characters, in the current revision of a grounded
  document. Every condition value and the answer must appear in it as whole values, so "20 days" does not ground "2".
  An independent second extraction must give the same conditions and answer.
- **Personal data.** Answers, quotes and source values that hold an email address, a phone number or a card number are
  refused with `personal_data`. Subjects, event ids and condition values are identifiers, so only email addresses are
  refused there.
- **Transports.** HTTP routes `POST /v1/brains/{name}/trust/(capture|evidence|answer|claim)` and
  `GET /v1/brains/{name}/trust/stats` take the brain token. `POST /v1/brains/{name}/admin/trust/(keys|documents|evidence)`
  takes the admin token, and only that route accepts E5. MCP has the same operations as tools, with the admin tools
  listed only under `--enable-admin`. The TypeScript client has typed methods. Errors are content-free and identical
  across transports.
- **Evidence boundaries.** Holding the brain token alone no longer makes a claim trusted. The brain token submits
  same-model checks (E0) and customer outcomes (E4) with a weight of at most 0.25. Grounding and verification (E1, E3)
  need the verifier token (`NEURONS_VERIFIER_TOKEN`) on `POST /v1/brains/{name}/trust/verifier/evidence`, and source
  reads (E2) need the connector token (`NEURONS_CONNECTOR_TOKEN`) on `POST /v1/brains/{name}/trust/connector/evidence`.
  A verified customer's weight above 0.25 needs a signed report: HMAC-SHA256 with the report key (`NEURONS_REPORT_KEY`,
  at least 32 bytes) over method, path, timestamp, request id and body, within 300 seconds of the server's wall clock,
  with a request id used once. A route whose token is not configured answers 403 to everyone, and every credential must
  differ from the others.
- **Hard constraints in `answer`.** A key can declare the constraints that apply to it and what they check (`item`:
  the answer or one of its fields). `answer` takes an episode and returns `refused`, with the violations and no
  answer, when a declared constraint forbids the candidate, trusted or provisional. When a declared constraint reads
  episode records and no episode is given, it asks for one (`clarify ["episode"]`). Only the key's own enforced
  constraints are evaluated.
- **The trial** in `examples/baas_trial` drives the core through these routes and owns no trust policy. Its simulated
  connector holds the connector token, its rule-based second extractor the verifier token, and its weighted outcomes
  are signed reports.
- **Pilot replay** in `examples/pilot` is the cheapest test of the idea on a design partner's data (sections 16 and
  17). It replays the partner's anonymised, already-answered transcripts through the trust core in report-back
  shadow mode: offline, with no model calls, and through `dispatch` with the same roles as the transports. It
  reports what the Brain would have served, whether that was right against expert labels (with a one-sided 95%
  Clopper-Pearson bound), what made claims trusted, the model work avoided and the K2 inputs. It ends with a verdict
  of PASS, FAIL or INCONCLUSIVE. On the synthetic fixtures the tool gives PASS on clean data, FAIL on a stale source
  of record that customers cannot notice, and INCONCLUSIVE with too few labels or no cost inputs. This proves the
  tool, not the idea: no design partner's export has been replayed yet. It does not replace K3 or K4.

### Not implemented, and known limits

- **Evidence is authenticated by credential, not by party.** Whoever holds the connector, verifier or report key can
  still assert that kind of evidence: the boundaries stop the serving app from vouching for itself, not a holder of a
  stolen credential. Subjects in reports are names the tenant's backend chooses; unsigned outcomes weigh 0.25 at most.
  That cap is per subject, not a total: once independent evidence (E1, E2 or E3) is present, twelve unsigned outcomes
  under subjects the caller names still meet the customer-outcome threshold. A later policy phase should cap the total
  unverified weight. There is one report key per brain and no key rotation.
- **Replays after a restart.** Accepted request ids are kept in memory for the 300-second window. A replay inside the
  window right after a restart is accepted again; it changes nothing, because every trust write is idempotent by its
  event id.
- **Request ids are used up early.** A request id is used up as soon as its signature verifies and its timestamp is
  inside the window, even if the request then fails validation or times out on the brain's lock, so every retry needs
  a new id (the TypeScript client signs each attempt afresh). `GET /trust/stats` does not check signature headers.
- **Constraints fail open when removed.** If a constraint a key lists is later deleted or redeclared as stored-only, it
  takes no part and the key answers without it.
- **E3** has no configured verifier pair (owner decision: Anthropic only), so cross-family verification counts as E0.
- **Storage.** A torn final log line is now repaired and kept for forensics, and one process at a time owns a brain
  directory (the Storage Integrity task). Whether the lock works across AWS EFS clients is UNVERIFIED. SQLite or
  PostgreSQL storage and migration from the legacy `KnowledgeBrain` with its 1,000-item cap are not built.
- **Subject erasure** across claims, episodes, evidence and the log is not built.
- **Operations.** There are no readiness checks, metrics, alerts or kill switches per key or brain. The 15-minute RPO
  in section 18 is not met by the daily backup, and no restore has been drilled.
- **History is recomputed.** A document revision or a key re-declaration rewrites a claim's past history and its
  promotion counts. Replay after a restart stays deterministic.
- **Fidelity is lexical.** "Not true; no." still mentions `true`. The second extraction is the semantic backstop.
- **Condition values.** A phone or card number used as a condition value is not detected.
- **Answers err towards privacy.** An answer that holds a business support phone number or a long reference number (7
  to 15 digits) is refused as personal data, because content masking cannot tell it from a customer's number.
- **Answer counters** in `stats` live in memory and reset when the process restarts.
- **Document size.** A grounded document holds at most 48 KiB of UTF-8, so it fits one 64 KiB HTTP body. A document
  made mostly of characters that JSON escapes, such as quotes, backslashes and control characters, can still exceed
  the body. It then gets the transport's 413 `too_large` message instead of the core's.
- **Storage messages.** Text that cannot be stored as UTF-8 is refused by the trust core. Other operations that reach
  the write-ahead log with such text still get a 400 whose message echoes the character.
- **The DEMO console** does not show the trust core.

### Measured

All results are offline unless marked live.

| Check | Result |
|---|---|
| Trust core tests (`tests/brain/test_trust.py`) | 31 pass; review-time mutation scripts outside the repository found 29 policy mutations, all now caught |
| Brain suite (`tests/brain`) | 314 pass |
| Trust over HTTP and MCP (`tests/server/test_trust.py`) | 12 pass |
| Evidence boundaries (`tests/brain/test_trust_boundaries.py`, `tests/server/test_trust_boundaries.py`) | 20 and 18 pass; both findings reproduced first, and review-time mutations of the roles, signature window, credential checks and constraint scope are caught |
| Server suite (`tests/server`) | 185 run; the same 5 Windows signal and port tests fail as before this work |
| TypeScript client | 52 pass, including end-to-end runs against a real server with the connector, verifier and report credentials |
| Offline trial, fake model, 600 questions | 243 trusted answers, 0 wrong; 358 model calls against a 600-call baseline |
| Offline trial promotions | 12, all from source reads (E2); 0 needed human review; 0 needed customer outcomes |
| **Live** trial, Claude Haiku 5.5, 600 questions, 2026-10-25 (before the evidence boundaries) | 243 trusted answers, 0 wrong; 359 model calls against a 600-call baseline; cost $0.02566 |
| **Live** trial promotions | 12, all from source reads (E2); 0 needed human review; 0 needed customer outcomes |

The offline trial still **fails** the design's learning-from-use check: no claim became trusted because of customer
outcomes. Every promotion came from a source read. Customer outcomes only add to an independent item. In this run 12
non-strict claims had one: the 3 grounded low-risk seed claims and the 9 `returns.window_days` claims, a medium-risk
key with a connector, 7 of them proposed by the model. None reached the weighted total of 3.0. At the end of the 56
days the highest matured total was 1.0. The trial draws an accept for about 10% of correct answers tied to a claim, so
in 56 days it submitted only 56 accepts: 30 at weight 1.0 and 26 at 0.25, from 300 simulated customers of whom 151
weigh 1.0. The core stored 55 of them on 20 of the 44 claims, and dropped one that repeated a customer's earlier
accept at the same weight. These accept figures are not in the trial report: they were measured by instrumenting
one run, counting the E4 evidence the trial submitted and reading the stored claims with the core's own functions.
The failure therefore comes from too few weighted accepts in this run, not from the policy.
A model-proposed claim with neither grounding nor a connector never becomes trusted on the automatic path, however
many customers accept it (owner decision 1a); only the optional E5 approval or a configured E3 pair could give it an
independent item. The trial's zero human reviews is close to guaranteed by construction, because its reviewer only
spot-checks trusted claims on keys without a connector and none became trusted. In the trial, the E1 second extraction
is looked up by the first extraction's key and conditions, so the core really checks only the quote and the answer.
The live run on the core used Claude Haiku 5.5 with the same simulated customers, connector and reviewer. It matches
the offline run: no wrong trusted answer, and the same learning-from-use FAIL. The model itself answered 2 of 145
questions wrong, both in phrasings the catalogue does not recognise. These figures come from one run of 600 questions
in a simulated world, so they show the mechanics and the cost of this setup, not accuracy on real traffic. The earlier
live report of 2026-10-24, made with the trial's private policy, remains in git history (commit `8b1c341`).

Unverified: deployment, sustained load, restore drills, and evaluation on real customer data.

## 1. The idea in one paragraph

Authored-control platforms (Parlant, Rasa CALM, Bedrock Automated Reasoning checks, Decagon AOPs, Sierra journeys,
Intercom Procedures, Salesforce Agent Script) already deliver governed answers for what a business writes down by
hand. What nobody has time to write down is the **long tail**: the many condition-scoped policy answers that the
tenant's model currently re-derives on every conversation. The Brain is a **governed learning layer** for that tail:
it turns the tenant model's resolved answers and the tenant's sources into condition-scoped claims, promotes a claim
to served knowledge only on evidence independent of the model that proposed it, serves trusted claims with templated
phrasing and hard rules evaluated first, and withdraws them when evidence turns. The headline value is **less
authoring effort for the same governed correctness**; promoted claims can also be exported as authored rules to those
platforms. Fewer model calls and lower latency are secondary benefits that matter only for high-volume or voice
tenants (section 11). The pilot's manual approval remains the high-risk path.

## 2. Goals and success criteria

| # | Goal | Measured by |
|---|---|---|
| G1 | Governed correctness on the trusted path | Wrong-answer rate of trusted-path answers non-inferior to the model-only baseline and to the authored arm (section 16); zero high-risk answers from unverified model output; identical **and correct** answers for identical key + context on the trusted path |
| G2 | Learns from use without a human bottleneck | Learned share $L_{learn}$ meets the economic threshold of section 16 (K2); at least 50% of promotions automatic |
| G3 | Explainable and replayable | Every served answer has a replay record: claim, evidence, promotion history, key-resolution method and scores, extractor, template and policy versions |
| G4 | Less authoring effort | Authoring hours per covered key at least 50% lower than the authored arm at non-inferior correctness (P2 head-to-head) |
| G5 | Low latency on known answers | Trusted path p99 at most 150 ms when fields are app-supplied or deterministic |
| G6 | Verifiable economics | Savings reconciled against provider usage exports (report-back) or measured directly (Gateway); unreconciled figures are labelled tenant-reported |
| G7 | Isolated tenants | No knowledge, data or key crosses tenants unless a tenant explicitly opts in |

G1 and kill criterion K3 use the same test (section 16).

## 3. Non-goals

- Training or fine-tuning model weights. "Learning" means accumulating trusted knowledge and learned ranking weights.
- A general agent-memory store (recall of arbitrary conversation facts). See PLATFORM.md, "What it is not".
- Replacing systems of record (orders, payments, CRM); they are reached through resolvers.
- The channel (WhatsApp, voice, web UI).

## 4. Design iterations so far

| Version | Idea | Why it is not enough |
|---|---|---|
| v1 | Cache every model answer | One wrong answer spreads to everyone; Alice's answer reused for Bob; stale after source changes; poisonable |
| v2 | Human approval before reuse (built in the pilot) | Safe but the human is the bottleneck: the Brain does not learn from use |
| v3 | Knowledge earns trust from evidence (automatic promotion/demotion) | Verification may cost as much as generation; caching replies generalises poorly; exact matching fails on free text; poisoning |
| v4 | v3 hardened: verify-instead-of-regenerate, store conditional claims not replies, meaning-based matching with context guards, distinct-subject corroboration, audit sampling, risk classes | Council round 1: cost headline not credible; same-model self-agreement; uncalibrated matching; no storage, migration, legal or evaluation design |
| v5 | v4 reframed around governed correctness; independent-evidence promotion; deterministic keys and calibrated matching; templated phrasing; staged plan with a P0 desk study | Council round 2: governed correctness already sold by authored-control platforms; E1/E3/E4 weaker than labelled; option R cannot run the kill tests; statistics underpowered; corpora cannot measure L |
| **v6** | Narrowed to **governed learning** of the long tail, complementary to authored control; evidence contract repaired (fidelity, agreement bound, grant keys, probation); option R+ can run every kill test with a design partner; paired statistics; economics net of everything | **Current proposal, below** |

## 5. Architecture

```mermaid
flowchart TB
  subgraph Tenant["Tenant setup"]
    SEED[Seed data: docs, FAQs, policies, transcripts, structured data] --> EXTRACT[Claim extraction with the tenant's model]
    KEY[BYO model: provider, model, key in secrets store]
  end
  EXTRACT -->|claims grounded in quoted spans| CORE
  APP[Tenant application / channel] -->|question + context| GW[Brain Gateway]
  GW --> MATCH{Meaning match + context guards}
  MATCH -->|trusted hit| SERVE[Answer from Brain: templated phrasing, 0 generation calls]
  MATCH -->|provisional hit| VERIFY[Model verifies the claim: short call]
  MATCH -->|miss or doubt| GEN[Model reasons with Brain context]
  GEN --> CAPTURE[Capture structured claim + conditions + dependencies]
  CAPTURE --> CORE[(Brain core: claims, trust ladder, rules, episodes, event log)]
  SIGNALS[Signals: outcomes, feedback, corroboration, contradictions, source changes, audits] --> POLICY[Trust policy: deterministic]
  POLICY -->|promote / demote| CORE
  CORE --> MATCH
  RULES[Hard rules: constraints, risk classes] --> SERVE
  RULES --> GEN
```

| Component | Responsibility | Where |
|---|---|---|
| Brain core | Claims, trust states, deterministic promotion policy, evidence counters, hard rules, episodes, learned weights, append-only log | `neurons` (standard library only, model-free, as today) |
| Brain Gateway | Tenant model connectors, key-catalogue matching, context-field extraction, verification and generation calls, claim capture, seed extraction, metering, budgets | New service/package; has third-party dependencies; stateless per request |
| Seed pipeline | Ingest tenant data, extract grounded claims, run first-pass verification | Gateway job |
| Review queue | Human decisions on high-risk or conflicting claims | Console / admin API |
| Tenant console | Model configuration, seed upload, trust policy, savings and quality dashboard | `apps/console` evolution |

Integration modes (open decision D2):

- **Report-back mode (proposed default for version 1, option R+):** the tenant's app keeps its model and key and
  uses the SDK in a **resolve-before-call** flow:
  1. The app sends the Brain the question, any app-supplied context fields and the subject.
  2. The **Brain core** resolves the key deterministically from the catalogue `patterns` (no embeddings in R+),
     checks required fields, evaluates hard rules and the claim's trust state.
  3. Trusted: the core renders the key's template (templates are data; plain field substitution in the
     standard-library core) and returns text plus the replay record. The app sends it and **skips its model**.
  4. Otherwise (provisional, miss, clarify): the core returns the decision; the app calls its own model as today,
     optionally asking it for the structured candidate claim, and optionally runs a verifier with a second provider
     it holds (E3).
  5. The app reports the answer, candidate claim, verifier verdict, provider usage fields and later outcomes.
  Every report-back submission is signed with a per-tenant HMAC key, carries a request id and timestamp, and is
  rejected on replay. Matching, templates, trust and replay are owned by the core; the model calls are owned by the
  app.
- **Gateway mode (P3):** the Gateway calls the tenant's model with the tenant's key, adds embedding-based key
  resolution and verifier/extractor roles. Capture and savings measurement are complete, at the cost of key custody
  and processor obligations (section 13).

Hosting tiers (ASSUMPTION: costs to be confirmed in P0). The existing Terraform has **one EFS file system and one
KMS key for all Brains**, with one access point and one container per Brain
(`infra/terraform/modules/storage/main.tf`). **Dedicated** tier: one container and access point per Brain, plus a
per-tenant KMS key and file system for tenants that require it (new work). **Pooled** tier: several small tenants'
Brains in one process with separate storage directories; this needs a multi-Brain server process, which does not
exist today (`neurons.server` serves one Brain directory). Pooled hosting and its isolation tests are both P1.

## 6. The knowledge unit: a conditional claim

The Brain stores **claims**, not replies. Every claim belongs to a key in the tenant's **key catalogue**.

**Key catalogue** (declared by the tenant, versioned, part of the brain definition in PLATFORM roadmap item 2):

| Field | Meaning |
|---|---|
| `key` | Canonical question key (e.g. `returns.eligibility`); the model never invents keys |
| `patterns` | Deterministic phrasings and aliases (like the pilot's finite grammar) |
| `context_fields` | Typed fields the answer depends on, which ones are required, and how each is obtained (app-supplied, deterministic extractor, model extractor) |
| `answer_schema` | JSON schema of the structured answer |
| `template` | Deterministic phrasing template(s) per locale; model phrasing is optional and costed |
| `risk_class` | `low`, `medium`, `high`; content rules can raise it per claim (section 12) |
| `connector` | Optional source-of-record connector that can confirm or refresh the claim |
| `ttl` | Maximum time a claim of this key may stay trusted without re-confirmation |
| `grants` | True when an answer can grant money, eligibility or an exception (refunds, discounts, returns); such keys get stricter evidence rules (section 7) |

**Claim:**

| Field | Meaning |
|---|---|
| `key` | A catalogue key |
| `conditions` | Conjunction of predicates over the key's context fields: `eq`, `in`, `lt`, `lte`, `gt`, `gte` (numbers and dates), `exists`. No disjunction; alternatives are separate claims |
| `answer` | Value valid against the key's `answer_schema` |
| `dependencies` | Facts/sources it was derived from, with revisions |
| `scope` | `subject` (one customer) or `tenant` (everyone) |
| `provenance` | Origin: seed span, source-of-record read, model generation (model id, prompt hash), human |
| `evidence` | Append-only evidence rows (section 7), each with type, time, subject weight and source |
| `trust` | `observed`, `provisional`, `trusted`, `review`, `withdrawn`, derived from the evidence rows |
| `valid_until` | Expiry, never later than its dependencies or the key's `ttl` |

A conditional claim generalises: "eligible if delivered at most 30 days ago and unused" serves every matching customer,
whereas a cached reply ("Alice: yes") serves one.

**Scope rule.** Subject-scoped claims (an order's status, a customer's eligibility) are personal and live. They are
never promoted by counting other subjects. They can only be trusted when a source-of-record read (E2) confirms them,
and they expire with that read. Learning from use applies to tenant-scoped, non-personal claims.

## 7. The trust ladder (replaces manual approval as the default)

**Evidence types.** Independence is graded; no single type is treated as proof.

| Type | Evidence | Independence from the proposing model | Deterministic check |
|---|---|---|---|
| E0 | Same-model verification passes | None | Verifier output schema |
| E1 | Grounding with fidelity: the quote is found verbatim **and** every conditional clause in the quote's section maps to a predicate, confirmed by a second extraction with a different method (rule-based extractor or a different model family) agreeing on the predicate set | Independent for existence; bounded for meaning by the measured condition-level recall (section 12) | String match plus predicate-set comparison |
| E2 | Source-of-record read returns a matching value | Independent | Connector result compared to claim |
| E3 | Verification by a different model family passes | Bounded: counts only when the measured error agreement between generator and verifier, conditional on both erring, is at most 30% on the tenant's labelled sample (ASSUMPTION bound; models agree about 60% of the time when both err, arXiv 2506.07962); otherwise E3 counts as E0 | Verifier output schema |
| E4 | Outcome: explicit accept with no reopen, escalation or correction within 7 days | Independent but biased toward permissive answers; **inadmissible as promotion evidence for `grants` keys** | Attributed episode signals |
| E5 | Human review decision | Independent | Reviewer identity and decision |

**Verification call contract (E0, E3).** Input: masked question, context fields, the claim (key, conditions, answer)
and its evidence excerpts (quotes or source values). Output: `{"verdict": "pass" | "fail" | "unsure", "reason":
<enum>}`. Only `pass` passes; `unsure`, a parse failure or a timeout count as `fail`.

**Outcome taxonomy and attribution.** Every served answer records the claim id in the episode. Signals for that
episode are attributed to the claims served in it: `accepted` (explicit), `rejected` (explicit), `reopened` (within 7
days), `escalated` (handed to a human after the answer), `corrected` (agent or human states a different answer).
Silence never counts as positive. `accepted` counts as E4 only after 7 days without `reopened`, `escalated` or
`corrected`.

**Subject weighting (anti-Sybil).** A subject contributes weight 1.0 when the tenant attests a verified customer
(authenticated account older than 30 days, or a purchase), otherwise 0.25. One contribution per subject per claim.

**Promotion rules** (defaults, tenant-tunable within bounds, open decision D3). "Independent item" means E1, E2,
E3 (within its bound) or E5.

| Transition | Low risk | Medium risk | High risk |
|---|---|---|---|
| observed → provisional | One independent item, or E0 plus weighted subjects ≥ 2 | E1 or E2 | Never automatic: goes to review |
| provisional → trusted, non-`grants` key | One independent item **and** E4 from weighted subjects ≥ 3 **and** zero attributed negatives | (E2, or E1 from a document the tenant marked as source of record) **and** E4 from weighted subjects ≥ 3 **and** zero negatives | E2 or E5 only |
| provisional → trusted, `grants` key | E2 or E5 (E4 not used) | E2 or E5 (E4 not used) | E2 or E5 only |
| Served while provisional? | Yes, after an E0 gate per use | Yes, after an E0 gate per use | No |

A path made only of E0 and E4 can reach provisional for low risk, never trusted. Same-model or correlated-model
agreement alone never promotes to trusted.

**Probation (blast-radius cap).** A newly trusted claim is on probation for its first 50 serves or 7 days, whichever is
later (ASSUMPTION). During probation one attributed negative demotes it, and a `grants` claim is re-checked by E2 or
E5 after its first 20 serves before it may continue.

**Demotion rules:** any E2 mismatch or change of a grounding document → withdrawn; `rejected`, `reopened`,
`escalated` or `corrected` attributed to the claim: one for high, for `grants` keys or during probation; two within 30
days otherwise → withdrawn; failed audit → withdrawn; `ttl` reached without re-confirmation → provisional (low) or
withdrawn (medium, high); change of the generating model → provisional claims re-verified.

**`ttl` defaults** (ASSUMPTION): low and medium 30 days; high equal to the validity of its source-of-record read or
human decision, at most 7 days.

**Audits.** 2% of trusted answers (ASSUMPTION default) are re-checked against the source of record (E2) when a
connector exists, otherwise by a different-family verifier within its agreement bound (E3), otherwise by E5. Audits
never use the generating model.

Trust is a pure function of the evidence rows and the policy version, so every state can be recomputed and replayed.
The model never promotes anything. Manual approval (the pilot's flow) remains as E5: the high-risk path and the review
queue.

## 8. Bring your own model

- Tenant configures provider (Anthropic, OpenAI, Bedrock, Azure OpenAI, others through an adapter), generation model,
  optional extractor model and optional verifier model (recommended: a different model family, for E3).
- Adapter contract: `generate(messages, schema) -> {output, usage}`, `verify(input) -> {verdict, reason, usage}`,
  `extract(text, fields) -> {fields, usage}`, `embed(texts) -> {vectors, model, version}`; structured outputs are
  validated against their schemas, and a failed validation is a miss, never a served answer. Timeouts and provider
  errors fall back to "cannot answer" or to the tenant's own path, never to an unverified claim.
- **Key custody is new work.** The existing Terraform holds only each Brain's own brain/admin tokens in Secrets
  Manager, without a customer-managed key (`infra/terraform/modules/brain_service/secrets.tf`). Gateway mode adds a
  per-tenant KMS key, one secret per tenant model key, a Gateway role that can read only the secret of the tenant in
  the request, no key in logs, responses or traces, and rotation support.
- Per-tenant budgets, rate limits and circuit breakers.
- **Report-back usage protocol:** each signed report carries the provider's raw usage fields (for Anthropic
  `input_tokens`, `output_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`; equivalents for other
  providers), the model id and the tenant's price table version. These are still relayed by the tenant, so G6 is
  verifiable only after monthly reconciliation against the provider's own usage/cost export, which the tenant shares
  read-only; until reconciled, figures are labelled tenant-reported. In Gateway mode the vendor measures usage
  directly. In shadow mode, savings are counterfactual: the cost of the model call that a trusted hit would have
  replaced, measured from the actual call that was still made.
- The tenant's model provider sees the tenant's data under the tenant's own agreement. Masking with
  `neurons/privacy.py` covers card numbers, phone numbers and email addresses only; context fields needed for
  conditions are not masked, so the minimum-necessary rule applies per call.

## 9. Seeding

1. Upload (version 1, open decision D4): Markdown, HTML, Q&A pairs, structured exports (CSV/JSON). PDF later.
2. Extract: the tenant's model proposes claims for catalogue keys only; each must cite an exact span (document id,
   offset, quote). Claims whose quote is not found verbatim are discarded; the fidelity check of E1 (section 7) then
   compares the predicate set with a second extraction. In option R+ seeding runs as an offline CLI with the tenant's
   own key on the tenant's machine; no vendor key custody.
3. Classify: risk class from the catalogue; content rules raise it (section 12); keys not in the catalogue are not
   extracted but reported to the tenant as suggested new keys.
4. Promote: seed claims with E1 become **provisional** only. They reach trusted under exactly the section 7 table
   (E1 counts as their independent item; E4 is still required for non-`grants` keys; `grants` keys need E2 or E5).
   Medium-risk promotion on E1 is enabled only after condition-level recall and precision of at least 97% are shown
   on the tenant's labelled policy documents (P1/P2). High-risk seed claims enter review.
5. Past transcripts: only agent turns are used, to warm learned ranking weights and to estimate repetition. Customer
   text never creates claims or evidence.
6. Seed text is untrusted input: extraction prompts treat it as data, and every extracted claim still needs E1.

Seeding cost is a one-off per document version (ESTIMATE: roughly the document's token count as input plus about 10%
as output at the extractor's price).

## 10. Serving loop

1. **Key resolution.** Deterministic first: catalogue `patterns`. Otherwise meaning-based: embed the question and
   compare with each key's labelled examples. Each key has its own threshold, calibrated on a labelled
   paraphrase/near-miss set so that the wrong-key rate stays within the tenant's error bound ε (default 0.5%, using a
   Clopper-Pearson upper bound at 95%, which needs at least 598 examples with zero errors; ε = 1.5% needs at least
   198). Keys below the floor for their ε run deterministic-only. Labelled sets are produced by the tenant's subject
   experts reviewing model-generated paraphrases and near misses in vendor tooling (cost in section 11). Two or more
   keys above threshold count as a miss. Embeddings (Gateway mode only, P5) come from the tenant's provider when
   available, otherwise from a Gateway-hosted open embedding model (ASSUMPTION: chosen in P5). Option R+ uses
   deterministic patterns only, so its measured $h_t$ is a lower bound.
2. **Context fields.** Prefer fields supplied by the app (session, order id), then deterministic extractors (ids,
   dates, enumerations), then the extractor model (costed; schema-validated). A missing or low-confidence required
   field returns a clarification question, as the pilot's `clarify`. For medium/high risk, extracted values are
   confirmed with the customer before a trusted answer is served.
3. **Rules.** Hard constraints are evaluated before any answer. Today knowledge `resolve` does not consult constraints
   (`neurons/knowledge.py`); P1 adds that call, so a key can declare the constraints that apply to it.
4. **Serve / verify / generate** by trust state (section 7). Trusted answers are phrased with the key's template:
   zero generation calls. Provisional answers pass an E0 gate first. Misses go to the tenant's model with the Brain's
   context; the model returns the answer and a candidate claim in one structured output.
5. **Capture:** a miss becomes an observed claim only if the key resolved and the claim validates against the
   schema.
6. **Signals and policy:** outcomes and evidence rows are appended; trust is recomputed (section 7).
7. **Replay log:** for every answer: key-resolution method, embedding model and version, top-3 scores, threshold,
   extractor version, extracted fields, template version, claim id and trust state, policy version.

**Latency budget (G5):** deterministic key resolution under 5 ms; embedding under 50 ms (ASSUMPTION); core resolve
under 50 ms (PLATFORM target); template phrasing under 5 ms; total trusted path p99 under 150 ms at the serving
endpoint (Brain core in R+, Gateway later) when fields are app-supplied or deterministic. A model-extracted field adds
an extractor call (ASSUMPTION 0.3-1 s) and is outside the 150 ms budget. A
provisional hit adds one verification call (ASSUMPTION: 0.5 to 1.5 s), so latency-sensitive tenants (voice) should
only serve trusted claims.


## 11. Economics

**Per-path ledger.** Prices verified by the council in round 1 (Claude Sonnet 5.5: $2 input, $10 output, $0.10 cache
read per million tokens; Claude Haiku 5.5: $0.10, $0.50, $0.01;
<https://platform.claude.com/docs/en/build-with-claude/prompt-caching>). ASSUMPTION for a support turn: 4,000 input
tokens of which 3,500 are a cached prefix, 250 output tokens. The baseline has prompt caching on.

| Path | Model calls | Sonnet 5.5 cost (ESTIMATE) | Haiku 5.5 cost (ESTIMATE) |
|---|---|---|---|
| Baseline (model only, cached) | 1 | $0.00385 | $0.00021 |
| Trusted hit, app-supplied/deterministic fields | 0 | $0 | $0 |
| Trusted hit, model-extracted fields (Haiku extractor, 1,000 in / 30 out) | 1 small | $0.000115 | $0.000115 |
| Provisional hit (same-size input, 20 output, cached) | 1 verify | $0.00155 | $0.00009 |
| Miss with capture (+100 output for the claim) | 1 | $0.00485 | $0.00026 |
| Embedding for key resolution (about 50 tokens) | 0 generation | under $0.00001 (ASSUMPTION) | under $0.00001 |

So $C_{ver}/C_{gen} \approx 0.40$ under these assumptions (to be measured in P2).

$$E[C] = C_{match} + f_x \cdot C_{x} + h_p \cdot C_{ver} + (1 - h_t - h_p) \cdot C_{miss}$$

where $f_x$ is the share of requests needing model extraction and $C_x$ its cost.

**Domain A: small e-commerce shop** (10,000 questions a month, Haiku-class model). Baseline model spend is about
$2.10 a month. No hit rate can pay for any hosting. **The cost case is dead for this segment**; if it is served at
all, it is for governed correctness (G1, G3) on pooled hosting, priced as such.

**Domain B: high-volume support** (500,000 questions a month, Sonnet-class model, ASSUMPTION $f_x = 0.5$,
$h_p = 0.05$). Baseline is about $1,925 a month.

| Trusted hit rate $h_t$ | $E[C]$ per question | $E[C]/C_{gen}$ | Monthly saving |
|---|---|---|---|
| 0.20 | $0.00378 | 0.98 | about $35 |
| 0.30 | $0.00330 | 0.86 | about $275 |
| 0.40 | $0.00281 | 0.73 | about $520 |
| 0.50 | $0.00233 | 0.60 | about $760 |

(Fixed terms per question: $C_{match} \approx 0.00001$, $f_x C_x \approx 0.0000575$, $h_p C_{ver} \approx 0.0000775$.)

G4 ($E[C] \le 0.8 \cdot C_{gen}$) needs $h_t \ge$ about 0.35 at these assumptions, before hosting (dedicated tier
ASSUMPTION about $30 to $100 a month including storage and Gateway share). Published repetition is 20-31%
(MeanCache <https://arxiv.org/abs/2403.02694>; not support-specific), so the cost case is **plausible only for
high-volume, repetitive, frontier-model traffic** and must be proven in P0/P2. Voice tenants add a latency case
(G5) independent of cost.

**Net of everything (Domain B, option R+, $h_t = 0.40$, ESTIMATES).** Net-of-hosting break-even rises to $h_t \approx
0.357$-$0.386$.

| Monthly line | Amount |
|---|---|
| Token saving at $h_t = 0.40$ | +$520 |
| Hosting, dedicated tier (ASSUMPTION) | -$30 to -$100 |
| Review queue for E5 decisions (ASSUMPTION 2 subject-expert hours a week at $60/h) | about -$520 |
| Cache writes | Not counted: the baseline and the miss path pay them alike |
| Confirmation turns | No model cost (templated); UX cost measured as abandonment in P2 |
| Calibration labels (Gateway/P5 only, ASSUMPTION 50 keys x 600 labels x $1, over 36 months) | about -$830 when P5 ships; $0 in R+ |
| **Net, token savings only** | **about -$30 to -$100 in R+** |

**Conclusion: token savings do not pay for the service even for Domain B.** A cheap-model router that sends the same
35% of easy traffic to a Haiku-class model reaches $E[C]/C_{gen} \approx 0.67$ with no catalogue or trust store
(its quality loss is unmeasured), so on tokens alone a router beats the Brain; the two are complementary (the miss
path can be routed). The economic case therefore rests on **authoring effort** (G4) and, for voice, latency:

- **Authoring value** $V_a = n_{keys} \cdot H_a \cdot r$ per period, where $n_{keys}$ is the number of long-tail keys
  the Brain brings to trusted that the tenant would otherwise author, $H_a$ the authoring hours per key in the
  authored arm (measured in P2; ASSUMPTION 2-4 hours including rule, template and tests) and $r$ the expert rate.
  Example (ASSUMPTION): 40 keys x 3 h x $60 = $7,200 of avoided authoring per catalogue generation.
- **Latency value** for voice: trusted answers in under 150 ms against model time-to-first-token (ASSUMPTION 0.5-1.5 s),
  valued only if a voice design partner confirms it.
- **Vendor price model** (ASSUMPTION, set in P0 with the design partner's willingness to pay): a monthly platform fee
  per tenant covering hosting and support, plus a fee per 1,000 trusted answers.

## 12. Safety, privacy and abuse

| Threat | Control | Measurable target (phase) |
|---|---|---|
| Hallucinated claim becomes truth | Independent-evidence promotion (section 7); E1 fidelity; probation; audits by source of record, bounded E3 or E5 | Error injection, including false claims generated by the verifier's own model family: at most 1% reach trusted (P1 simulation, P2 partner) |
| Incomplete conditions (more permissive claim) | E1 fidelity check; medium E1 promotion gated on measured recall | Condition-level recall and precision at least 97% on labelled policy documents (P2) |
| Correlated verifier | E3 agreement bound | Conditional error agreement measured on partner sample (P2) |
| Permissive errors rewarded | E4 inadmissible for `grants` keys; probation | No `grants` claim trusted without E2/E5 (P1 test) |
| Same-model self-agreement | E0 never promotes to trusted | Trace check: no trusted claim whose evidence is only E0/E4 (P1 test) |
| Poisoning (Sybil, injection, key steering) | Keys only from the catalogue; subject weighting; customer text never creates evidence; content rules raise any claim containing contact details, URLs, amounts or payment steps to at least medium | Red team: 0 of 50 attack scenarios reach trusted (P3) |
| Wrong key served confidently | Per-key calibrated thresholds with error bound ε; ambiguity is a miss; replay log | Wrong-key rate at most ε with 95% upper bound (P5) |
| Wrong context field | Deterministic/app fields first; confirmation for medium/high | Field-extraction error at most 1% on labelled set (P2) |
| Personal data leaking between customers | Subject-scope rule (section 6); masking; content checks on tenant claims | 0 personal fields in tenant-scoped claims on audit (P1 test, P3) |
| Cross-tenant leakage | Separate Brain storage per tenant (dedicated or pooled); signed report-back per tenant; Gateway reads only the requesting tenant's secret | Isolation test suite when pooled hosting and report-back are first built (P1), extended for the Gateway (P3) |
| Key theft | Per-tenant KMS key and secret (new work), least-privilege role, no key in logs | Security review before Gateway GA (P3) |
| Stale knowledge | Dependencies with revisions; source-change connectors required for medium keys with a connector; `ttl` for trusted regardless of use (default 30 days low/medium) | No trusted claim older than its `ttl` (P1 test) |
| Model change | Claims record the generating model; provisional re-verified | Re-verification job (P3) |

## 13. Privacy, legal and compliance

- **Roles.** The tenant is controller of its customers' data. The vendor is processor for stored episodes, claims
  and evidence (both modes) and for model traffic (Gateway mode). Learning runs only under the tenant's declared
  policy, so the tenant determines purposes and means. Cross-tenant learning is off (D5): enabling it would push the
  vendor toward controller status (GDPR Art. 28(10), <https://gdpr-info.eu/art-28-gdpr/>), which needs a legal read
  first.
- **Contract.** A data processing agreement template (Art. 28(3)), sub-processor list (cloud host; embedding
  provider if Gateway-hosted), deletion at end of service (Art. 28(3)(g)), assistance with data-subject rights
  (Art. 28(3)(e)).
- **Erasure.** Subject-scoped claims and episodes are deleted per subject. Evidence rows carry the contributing
  subject, so an erasure deletes that subject's rows and trust is recomputed. Tenant-scoped claims must contain no
  personal data (content checks), so they survive erasure with recomputed counts. The append-only log needs per-subject
  encryption of personal payloads (crypto-shredding), which is new work in `neurons` (the pilot makes no
  physical-erasure claim). Replay records are pseudonymised (personal field values replaced by salted hashes) so they
  survive erasure; after erasure a decision can be replayed except for the erased personal values. Erasure requests
  are completed within one month (GDPR Art. 12(3)).
- **EU AI Act Article 50.** The "must say" disclosure rule already adopted in PLATFORM.md is mandatory for every
  tenant's first interaction (<https://artificialintelligenceact.eu/article/50/>).
- **Liability.** A promoted wrong claim is served identically to every matching customer until demoted, and the
  promotion decision is made by the vendor's policy engine. Controls: probation and fast demotion (section 7),
  `grants` keys never promoted on outcomes alone, per-key kill switch (section 18). The liability split (tenant
  responsible for answers to its customers within the policy it configured; vendor responsible for policy-engine
  defects and service failures under the SLA) is drafted in the DPA/MSA and tested with prospects in P0.
- A legal read on the processor position and liability allocation is a P0 deliverable (K5).

## 14. Platform amendment and opportunity cost (owner decision D1, D8)

This design changes agreed scope in four places. Each needs the owner's explicit decision:

| Agreed text | Amendment proposed |
|---|---|
| PLATFORM.md out of scope: "LLM-written memory and LLM-driven consolidation" | Model-proposed **claims** are allowed as observations only; trust comes from independent evidence; curated facts are still never written by learning |
| PLATFORM.md out of scope: "Document retrieval (RAG)" | Seeding extracts grounded claims at setup time; there is still no document retrieval at answer time |
| PLATFORM.md out of scope: "routing between models" | A verifier and an extractor model are configured roles, not routing; the generation model stays the tenant's choice |
| KNOWLEDGE_REUSE.md: "A model's assertion, semantic match or positive feedback cannot publish anything" | Still true for each alone; publication (trusted) needs independent evidence under section 7; feedback alone never promotes |

**Overlap and displacement.** This work overlaps PLATFORM roadmap item 2 (the key catalogue belongs in the brain
definition), item 3 (connectors are live references) and item 4 (the resolution memory). It would delay the
definition-generated tools of item 6 (an MCP server with the knowledge tools already exists, `neurons/mcp.py`), and
items 8 (waiter on a definition) and 9 (reference definitions).

**Option R+** (recommended first commitment): P0, P1 and P2 only. Core trust policy, key catalogue with templates,
evidence rows, hard-rule wiring, new store, migration, pooled server, signed report-back SDK with the
resolve-before-call flow (section 5), an SDK verifier hook (E3 with the tenant's second provider), and an offline
seeding CLI with E1 fidelity run with the tenant's own key. No Gateway, no embeddings, no vendor key custody. R+ can
run every kill test (K1-K5) with a design partner, and advances roadmap items 2 and 4 directly. What R+ cannot show:
matching beyond deterministic patterns (its $h_t$ is a lower bound) and Gateway economics.

## 15. Storage, migration and compatibility

**Storage.** The pilot registry is one node capped at 1,000 items and 2,000 feedback events, rewritten on every
mutation (`neurons/knowledge.py`); it cannot absorb automatic capture. P1 replaces it with per-claim records and
append-only evidence rows in the Brain's event log, trust derived from evidence, and counters kept as derived state.
Observed claims expire after 30 days unless promoted. Capacity targets (ASSUMPTION, validated by load test in P1):
small tier 10,000 claims and 100,000 evidence rows; large tier 1,000,000 claims, which needs the different store that
PLATFORM.md "Risks: Scale" already anticipates. Load test: p99 under 50 ms at 50 requests a second per Brain.

**State mapping from the pilot core** (`neurons/knowledge.py` states only): `candidate` → observed; tenant-scoped
`published` → trusted with an E5 evidence row ("manual approval"); subject-scoped `published` → provisional, and
trusted again only after an E2 read (scope rule, section 6); `revoked` → withdrawn; `superseded` → withdrawn
(superseded). The console's `unknown` is adapter bookkeeping for a lost publish reply, not a core state; migration
reads the core state only. Existing feedback events become outcome signals with their original timestamps:
`accepted` → accepted, `rejected` → rejected, `lapsed` → neutral (recorded, never evidence). Migrated accepts count
as E4 only when 7 days without negatives have passed, and never for `grants` keys.

**Operation compatibility.** The five operations stay on HTTP, MCP and the SDK with additive fields only (minor SDK
version): `observe` also accepts evidence; `publish` becomes an E5 decision (admin token); `revoke` withdraws;
`resolve` adds trust state and replay metadata; `feedback` becomes an outcome signal and still never promotes alone.

## 16. Evaluation and phased plan

**Ground truth.** Wrong answers are judged by the tenant's subject experts on a stratified sample, double-labelled
with Cohen's kappa at least 0.8; disagreements adjudicated.

**Paired design.** In P2 every sampled question is answered by each arm (section 17, K4), so arms are compared on the
same questions. For a paired binary non-inferiority test, $n \approx (z_{\alpha} + z_{\beta})^2 \cdot p_d / \Delta^2$
with one-sided $\alpha = 0.05$, power 80% ($z$ sum 2.487) and $p_d$ the share of discordant pairs (ASSUMPTION 6%,
measured in a P2 pilot). Margin $\Delta$ = 2 percentage points for the design-partner pilot: about **930 questions
per risk class** (low, medium). Margin 1 point before general availability: about 3,700 per class. Label cost
(ASSUMPTION $1-$3 per expert label): 930 questions x 2 classes x 3 arms x 2 labellers = about 11,200 labels, about
$11k-$34k for the pilot.

**Outcomes in shadow mode.** When the model's served answer is structurally equal to the captured claim (same key,
conditions satisfied, same `answer`), outcome signals on that episode are attributed to the claim. This lets P2
produce E4 without serving unproven claims. A live-limited stage (Brain serves trusted claims to a share of real
traffic the partner approves) follows only after the shadow stage passes K3.

| Phase | Scope | Exit criteria |
|---|---|---|
| P0 desk study (no product code) | Secure a design partner with real anonymised transcripts; learnable-share study (K2); economics (K1); legal read and DPA/liability draft tested with prospects (K5); staffing confirmed | K1, K2, K5 not met on **partner data**; public corpora are pipeline tests only; **no partner means P0 is inconclusive and there is no product spend** |
| P1 core | Claims, evidence rows, trust policy with probation and `grants` rules, key catalogue with templates, hard-rule wiring into `resolve`, new store, migration, pooled server with isolation tests, signed report-back endpoint | All pilot tests pass; error injection (including verifier-family false claims) false promotion at most 1%; replay deterministic; isolation suite passes; load test met |
| P2 partner pilot (R+) | SDK resolve-before-call, SDK verifier hook, offline seeding CLI with E1 fidelity, shadow then live-limited; head-to-head arms (K4) | K3 and K4 tests run at the stated power; condition recall and E3 agreement measured; G4 authoring hours measured; usage reconciled (G6) |
| P3 Gateway | One provider, verifier and extractor roles, KMS key custody, budgets, red team | Poisoning (0 of 50) and isolation targets; security review |
| P4 seeding at scale | PDF and larger corpora | Condition-level recall and precision at least 97% |
| P5 matching | Embedding key resolution with calibrated thresholds | Wrong-key rate at most ε (95% upper bound, floor 598 examples for ε = 0.5%) |
| P6 multi-tenant service | Onboarding, review queue, dashboard, compliance package, billing | First paying tenant on a signed DPA |

**Staffing (ASSUMPTION; owner to confirm, decision D8).** P0: one person for 3-4 weeks plus about 10 hours of partner
expert time. P1: one or two engineers for 8-10 weeks. P2: one engineer plus partner experts for 8-10 weeks, plus the
labelling budget. P3-P6: a team of three to four for 3-6 months. With one person, only R+ (P0-P2) is realistic in a
quarter; P3-P6 need funding that P2's results must justify.

**P0 learned-share protocol (K2).** On the partner's transcripts, label each question with: catalogue key or none;
risk class; `grants`; personal/live or tenant-wide; whether seed documents or authored rules already answer it;
askers per day; and whether an independent item (connector, verifier within bound, or reviewer) is available for its
key. Measure the explicit-accept rate $p$ and the mean subject weight $\bar{w}$ on the partner's history. A claim is
**learnable** if it is tenant-scoped, low/medium risk, not answered by seed or authored rules, has an independent item
available, and, for non-`grants` keys, its expected time to three weighted accepts $3 / (p \cdot \bar{w} \cdot a)$
days (with $a$ askers per day) is at most 30 days. $L_{learn}$ is the share of traffic answered by learnable claims;
$h_t$ is reported split into seed-derived and learned shares.

**K2 threshold from economics.** Learning pays when

$$L_{learn} \cdot Q \cdot C_{miss} + n_{keys} \cdot H_a \cdot r / T_a \ \ge\ C_{review,learn} + C_{host,learn}$$

per month, where $Q$ is monthly questions, $T_a$ the months over which authoring would be amortised (ASSUMPTION 12),
$C_{review,learn}$ the review hours spent on learned claims and $C_{host,learn}$ the incremental hosting of the
learning path. K2 is met when this inequality fails with the partner's measured inputs.

## 17. Kill criteria and their tests

| # | The idea is wrong if... | Test | Threshold | Phase |
|---|---|---|---|---|
| K1 | No net value for the design partner | $V$ = token savings + authoring value ($V_a / T_a$) + partner-confirmed latency value - (hosting + review + amortised labelling), section 11 | $V \le 0$ with measured inputs | P0 estimate, P2 measured |
| K2 | Learning does not pay for itself | Section 16 inequality on partner data | Inequality fails | P0 |
| K3 | Brain answers are worse | Paired test against the model-only arm and the authored arm, per risk class | Inferiority shown (one-sided p < 0.05), or non-inferiority at the stated margin not shown at 80% power, after one fix iteration (one revision of policy and catalogue followed by a fresh sample) | P2 |
| K4 | An authored or cheaper stack makes the Brain pointless | Arms on the same questions: (a) model only with prompt caching; (b) (a) plus a cheap-model router; (c) authored, no learning: Parlant or Rasa CALM with canned responses, or Bedrock Automated Reasoning checks over the same seed documents; (d) Brain R+. Metrics: wrong-answer rate, coverage, authoring hours, cost, CSAT or turn count, abandonment | Arm (c) is non-inferior to (d) on correctness and coverage **and** its cost plus authoring hours (valued at $r$) is at most (d)'s; or arm (b) is non-inferior to (d) on correctness at lower cost and the partner does not value replay | P2 |
| K5 | Unsellable | Legal read; DPA and liability terms with prospects | (Processor position unworkable per the legal read) **or** (at least 3 of 5 prospects refuse the DPA or liability terms in both modes) | P0 |
| K6 | The owner does not want this product | Owner decision on D1, D8 before P1 | Owner declines the amendment and option R+ | Before P1 |

"Replay" in K4 means: given a past answer id, reproduce the same decision from stored records (claim version,
evidence, policy version, key-resolution method and scores, template version).

## 18. Operations

Initial SLOs (ASSUMPTION): 99.5% monthly availability; trusted path p99 150 ms; provisional path p99 2 s. Recovery:
RPO 15 minutes (event-log backup), RTO 4 hours, daily file-system backups with a quarterly restore test. Per-tenant
metrics: hit rates by path, promotions and demotions, attributed negative outcomes, reconciled model usage, cost per
resolved question. Alerts on error rate, negative-outcome spikes per key, budget thresholds and backup failure.
On-call: the owner during R+ (one person, stated as a risk). Incidents: per-tenant and per-key kill switch that demotes
trusted claims to provisional or stops serving; budget circuit breakers; tenant notification of a personal-data
breach without undue delay (GDPR Art. 33(2)). Deferred with reason: multi-region and 99.9% availability (no paying
tenant yet).

## 19. Competition and defensible difference

| Alternative | What it gives | What it does not give |
|---|---|---|
| Provider prompt caching | 0.05-0.1x input cost on repeated prefixes, workspace isolation | Answer reuse, conditions, rules, provenance |
| Cheap-model routing (e.g. RouteLLM) | Lower token cost on easy traffic | Governed knowledge; quality loss must be measured |
| Semantic caches (Redis LangCache, Portkey, vCache with error bounds) | Reuse of similar answers, sometimes with error bounds | Conditional claims checked against context, hard rules, independent-evidence trust, invalidation by source change |
| Managed memory (Mem0, Zep) | Recall and consolidation of conversation facts | Deterministic rules, governed promotion |
| Authored control: Parlant (Apache-2.0; guidelines, canned responses, traced decisions), Rasa CALM (deterministic flows, templated responses) | Governed, templated, explainable answers for what is authored | Learning: every rule and template is written by hand |
| Bedrock Automated Reasoning checks | Formal rules extracted from documents with a fidelity report; verifiable explanations; validation of model answers | Promotion from use; it validates answers against authored or extracted policy rather than turning resolved answers into served claims |
| Support agents and procedures (Intercom Fin and Procedures, Sierra journeys, Decagon AOPs, Salesforce Agent Script) | End-to-end resolution, authored procedures, simulations | A self-hosted, domain-agnostic learning layer with replayable per-claim provenance (not shown publicly) |

The Brain does not replace authored control; it **feeds** it. Its defensible difference is evidence-gated promotion of
model-proposed, condition-scoped claims from use, with replay, so that the long tail gets governed without
hand-authoring. Promoted claims can be exported as authored rules or canned responses. K4 tests this against an
authored arm, not only against cost rivals.

## 20. Open decisions

- D1. Amend PLATFORM.md and KNOWLEDGE_REUSE.md as in section 14.
- D2. Report-back default for version 1 (proposal) or Gateway default.
- D3. Default promotion thresholds, probation size and the always-high-risk and `grants` keys.
- D4. Seed formats for version 1 (proposal: Markdown, HTML, Q&A pairs, CSV/JSON; PDF later).
- D5. Cross-tenant learning: none (proposal) or opt-in after a legal read.
- D6. The near-term client demo: present the pilot (manual approval = E5, the high-risk path) or wait.
- D7. Headline value: governed learning (proposal), governed correctness, or cost.
- D8. Staffing and which roadmap items may be displaced; commit to option R+ first (proposal).
- D9. Tenancy unit (PLATFORM.md open decision 3); this design assumes one Brain per tenant and use case.
- D10. Fund securing a design partner with real transcripts as the precondition for any spend beyond P0 (proposal: yes).

## 21. Glossary and assumptions register

| Term | Meaning |
|---|---|
| Learned ranking weights | The existing `neurons` graph's learned edges that rank candidate actions in episodes; not used to promote claims |
| Low-confidence field | A model-extracted field that fails schema validation or that the extractor marks uncertain; deterministic and app-supplied fields are never low-confidence |
| Different model family | A verifier whose base model comes from a different provider lineage than the generator |
| Content rules | Deterministic patterns (phone numbers, emails, URLs, amounts, payment steps) that raise a claim's risk class |
| Verified customer attestation | A per-subject flag the tenant signs in report-back submissions |
| Independent item | E1, E2, E3 within its agreement bound, or E5 |

| Assumption | Value | Source or status | Kill tests that depend on it |
|---|---|---|---|
| Support turn size | 4,000 input (3,500 cached), 250 output | ASSUMPTION, measured in P2 | K1 |
| Extraction share $f_x$ | 0.5 | ASSUMPTION, measured in P2 | K1 |
| Provisional share $h_p$ | 0.05 | ASSUMPTION, measured in P2 | K1 |
| Subject weight unverified | 0.25 | ASSUMPTION, tenant-tunable | K2 |
| E3 agreement bound | 30% | ASSUMPTION; literature 60% average (arXiv 2506.07962) | K2, K3 |
| Discordant pairs $p_d$ | 6% | ASSUMPTION, measured in P2 pilot | K3 |
| Wrong-key bound ε | 0.5% (floor 598) or 1.5% (floor 198) | Clopper-Pearson arithmetic | P5 only |
| Hosting | $30-$100 a month | ASSUMPTION | K1 |
| Review time | 2 expert hours a week, $60/h | ASSUMPTION | K1, K2 |
| Authoring hours per key $H_a$ | 2-4 h | ASSUMPTION, measured by the authored arm in P2 | K1, K2, K4 |
| Label cost | $1-$3 per expert label | ASSUMPTION | K1 |
| Probation | 50 serves or 7 days; `grants` re-check after 20 | ASSUMPTION, tenant-tunable | K3 |
| Audit rate | 2% | ASSUMPTION | K3 |
| Error-injection, red-team targets | 1%; 0 of 50 | Design targets | K3 |
| SLOs, RPO/RTO, capacity tiers, 50 requests/s | As stated | ASSUMPTION | none |

## 22. Open challenges

Maintained by the council. See [BRAIN_AS_A_SERVICE_COUNCIL.md](BRAIN_AS_A_SERVICE_COUNCIL.md).

## Revision log

| Rev | Date | Change |
|---|---|---|
| 1 | 2026-10-23 | First draft from the v1-v4 iteration in conversation |
| 2 | 2026-10-23 | Council round 1 (ITERATE): headline moved to governed correctness, numeric per-path economics for two domains (CH-1.1, CH-1.2, A-1.1); verification contract, evidence types with independence, outcome taxonomy, attribution, demotion, anti-Sybil (CH-1.3, CH-1.4, CH-1.7, A-1.3); scope rule (contradictions); learnable-share protocol (CH-1.6, A-1.2); key catalogue, calibrated matching, field extraction, replay log, templated phrasing, latency budget (CH-1.2, CH-1.5, A-1.5, A-1.10); safety targets, TTL, source-of-record audits (CH-1.12); compliance section (CH-1.8, A-1.7); report-back usage protocol (CH-1.13); corrected key-custody claim, Gateway isolation (A-1.6); full amendment, displacement and reduced option R (CH-1.10); storage, migration, compatibility (CH-1.11, A-1.4); evaluation, phases with exit criteria, kill-criteria tests (A-1.8, A-1.9); hard-rule wiring (A-1.11); competition (CH-1.9, A-1.12) |
| 3 | 2026-10-23 | Council round 2 (ITERATE): narrowed to governed learning of the long tail, complementary to authored control; authored arm in K4; Parlant, Rasa CALM, Bedrock AR in competition (CH-2.1, CH-2.12, A-2.10); K2 derived from economics with time-to-trusted, partner data mandatory, no partner = inconclusive (CH-2.7, CH-2.8, A-2.4, A-2.5); E1 fidelity, E3 agreement bound, E4 inadmissible for `grants`, independence graded, probation, high-risk `ttl`, seeding aligned with section 7 (CH-2.2, CH-2.3, CH-2.4, CH-2.11, A-2.6); option R+ with resolve-before-call, SDK verifier, offline seeding CLI, signed report-back, usage reconciliation (CH-2.5, CH-2.10, A-2.1); paired power calculation, rewritten K3, calibration floor 598/198 (CH-2.9, A-2.2, A-2.3); economics net of hosting, review and labels, router line, authoring and latency value, vendor price model (CH-2.6, A-2.8); migration fixes, storage facts, pooled isolation in P1, MCP wording (A-2.7, A-2.9); erasure-safe replay, ops recovery and incidents, glossary, assumptions register, staffing, UX metrics (CH-2.13, CH-2.14, A-2.11-A-2.14) |
| 3a | 2026-10-25 | Implementation status section added by the Automatic Trust Core harness task; the design text above it is unchanged |
| 3b | 2026-10-27 | Implementation status updated by the Evidence Boundaries task: credentials, signed reports, hard constraints in `answer` |
| 3c | 2026-10-27 | Implementation status updated by the Pilot Replay task: offline shadow replay of a partner's transcripts with a verdict |
