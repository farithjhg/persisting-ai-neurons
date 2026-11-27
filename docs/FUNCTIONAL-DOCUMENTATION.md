# Neurons — Brain as a Service: Functional Documentation

**Version:** post-MVP (October 2026; updated November 2026 after the first external host integration, ai-waiter-pro)  
**Audience:** Technical architects and AI project experts evaluating the platform  
**Purpose:** Validate the core concept and answer the question: *why would anyone pay for this?*

---

## The one-sentence answer to "why pay"

> A host system that integrates the Brain pays a one-time learning cost to permanently eliminate the recurring LLM cost on every question the Brain has already answered — and safety-critical decisions are never guessable, from day one.

A plain RAG+tools agent pays the full model cost on **every single query, forever.** The Brain does not. That is the commercial thesis, and it is proven in code: in the Virtual Waiter demo, LLM calls per visit fall from 1.0 to 0.0 across a repeated shift, allergen safety produces 0 LLM calls from visit one, and those are failing-test assertions — not marketing claims.

---

## Part 1 — What the Brain actually is

### 1.1 The mental model

The Brain is not an agent, not a RAG system, and not a memory store. It is a **deterministic, auditable knowledge layer** that sits beside a host system and answers questions from its own earned, grounded neurons — with the LLM switched off.

```
User → Host System (owns the UX, tools, LLM, orchestration)
           │
           ├─ Brain.consult(question)
           │     ├─ HIT  → deterministic answer, 0 LLM, cites grounding  → STOP
           │     └─ MISS → compressed context slice for the host's LLM
           │
           ├─ (on MISS) Host resolves with its own LLM / tools
           │
           └─ Brain.learn(learn_key, host answer)   ← POST /consult/learn (built, see 1.3)
                   └─ governed entry into the knowledge graph
                      (provisional until evidence earns it trust)
```

The waiter Brain learns two ways: from **host answers** handed back for a learnable MISS (reused for the same question, Part 1.3), and from **closed visits** (what guests did, Part 1.4).

The host system owns the user interface, orchestration, and tools. The Brain is a **consultable sidecar** that reduces the fraction of queries that need a live model call — and grows that reduction with every interaction.

### 1.2 Three layers of knowledge

| Layer | What it holds | Who writes it | Can it be changed by learning? |
|---|---|---|---|
| **FACT** | Curated, stable knowledge: menu items, allergens, policies, prices, seeded from the operator's JSON | Operator, via admin seed API | No. Facts are immutable to learning. |
| **EPISODIC** | One session's records: what was asked, committed, declared, the visit's state | Runtime, from user interactions | No. Episodes are append-only and closed. |
| **LEARNED** | Cross-session intelligence: synapse weights reflecting what patterns repeated guests confirmed | Consolidation after each closed session | Yes — this is the only layer learning writes. |

The critical invariant: **learning can only reinforce or weaken connections between neurons that already exist as facts. It cannot create a new truth, modify a policy, or lift a safety veto.** This is enforced in code, not asked of a prompt.

### 1.3 How a question becomes a HIT

1. The host sends `POST /consult {message, visit_id?, table?}` to the Brain's HTTP/MCP interface.
2. The Brain's understander (in the consult server: the offline rule-based matcher, English keywords) turns the message into an intent and the dishes and allergens it names.
3. If the intent is an allergen question or declaration, a price, a service-flow step, or a pairing learned above the confidence line: **HIT** — a deterministic answer with its `reason` (`allergen-guard`, `menu-fact`, `service-flow`, `learned-pairing`), plus `vetoed` (the allergen path) and `safe_alternatives` when a dish conflicts with the table's declared allergies. Zero LLM calls.
4. If not: **MISS** — the consult layer builds a compressed context slice (the named dishes and their allergens, the stage, the table's allergies). Over HTTP the **Brain server resolves the MISS itself** with its own resolver (Anthropic model, or a no-cost counting fallback when the model is unavailable) and returns that `answer` together with the `context_slice`; the MISS counts one LLM call. A host that answers with its own LLM sends `"resolve": false`: the Brain then does not call its resolver, returns `answer: null`, and counts the one LLM call the host pays.
5. **Learn → reuse.** A MISS on a knowledge question also returns a `learn_key`. The host answers with its own flow and posts that answer to `POST /consult/learn`; the next guest asking the same question gets it as a HIT (`reason: learned-answer`, 0 LLM). "The same question" is the Brain's understanding of it: the dishes it names, its content words without filler (word order and phrasings like "what is" / "tell me about" / "¿qué es?" do not matter; negations do), and the answer language. An answer about a dish carries a fingerprint of that dish's name, description and price; when the menu changes, the answer is stale and the question is learned again. Never learnable: allergen topics (the guard owns them), live state, service-flow turns, follow-ups that point back without naming a dish ("is it spicy?"), questions with personal data. Never learned: answers that make an allergen claim or carry personal data (refused with 422). Learned answers are kept in an append-only file (`--consult-answers`) and survive restarts; staff can list them (`GET /consult/answers`) and drop one (`POST /consult/forget`).
6. **Outcome evidence → withdrawal.** Each learned answer counts how often it was served and how often it was confirmed or marked wrong. The host reports outcomes with `POST /consult/outcome {learn_key, event_id, verdict: confirmed|wrong, source: guest|staff|audit}`, once per `event_id`. An answer is withdrawn, never served again, when:
   - staff mark it wrong (`staff-correction`);
   - it has more wrongs than confirmations (`net-wrong`);
   - two wrongs arrive less than 30 days apart, the trust ladder's negative window (`two-wrong-in-window`).

   The next guest asking that question gets a learnable MISS again, and the withdrawn answer stays listed with its reason. A host can also inject an **auditor**, a callable like the resolver. When one is injected, a learned-answer HIT is checked against a fresh answer with probability `max(0.05, 1 / (1 + confirmed))`: every new answer is checked the first time it is served, and a well-confirmed one about one time in twenty.
   - If the auditor agrees, the answer is confirmed and served; the turn reports `audited: true` and 1 LLM call.
   - If it disagrees, the answer is marked wrong, and the auditor's answer is served as a MISS with `reason: audit-disagreement`. The withdrawal rules then apply: a first disagreement on a never-confirmed answer withdraws it (`net-wrong`), and that turn carries a `learn_key` so the auditor's answer can be learned.

   `GET /consult/metrics` reports `wrong_rate` and its one-sided 95% Clopper-Pearson upper bound `wrong_rate_upper_95`, the same bound the pilot replay uses.
   - `wrong_rate` is wrong / (confirmed + wrong) over reported outcomes from all sources, not over serves.
   - Guest and staff reports are self-selected; only the Brain's own audits (event ids `audit#…`) are a random sample. A host may also report `source: audit`, which counts in `audits`. Read the rate with that in mind.

### 1.4 How a MISS becomes a HIT over time

Each completed session (visit, support interaction) is consolidated:
- Actions that were confirmed (guest ordered the suggested pairing) reinforce the relevant synapse.
- Actions that were declined and not recovered weaken it.
- Repeated confirmation across many sessions pushes the synapse weight above the HIT threshold.
- A pairing confirmed by 20 guests survives a year of inactivity; a one-off fades and is pruned.

This is **intelligence from actions, not from words.** A guest who says "no" but then orders the wine anyway gets credit for the acceptance — the system follows what happened, not what was said.

Consolidation runs when a visit **closes**. In the floor waiter a visit closes on payment, or the orchestrator abandons it once it goes quiet. A consult-API visit closes only when the guest's own message is a payment ("cash", "paid", "pay now"): the consult API has no close or abandon call, and the orchestrator only watches the floor waiter, not the consult session. A host that takes payment outside the chat therefore never closes its consult visits, and nothing is learned from them (see Part 5).

---

## Part 2 — Implemented functionality (what exists today)

### 2.1 Core brain engine (`neurons/`)

| Capability | Status | Notes |
|---|---|---|
| Three-layer graph (FACT/EPISODIC/LEARNED) | ✅ Shipped | Standard-library Python only, no external runtime deps |
| Write-ahead log (append-only, fsync) | ✅ Shipped | Crash-safe; torn-tail repair on restart |
| Snapshots + WAL replay | ✅ Shipped | Deterministic: same log → same state, always |
| Cross-graph isolation (one brain = one directory) | ✅ Shipped | No cross-tenant leakage |
| Deterministic constraint engine (7 shapes) | ✅ Shipped | path, path_hits_record, membership, compare, count, required, scope |
| `on_fail` propagation (refuse, drop, confirm, handover, flag, cancel, refuse_with_alternative) | ✅ Shipped | Callers receive the exact required action, not just "vetoed" |
| Learning signals (reinforce/decay, actions not words) | ✅ Shipped | Synapses only; learning never creates or modifies facts |
| Long-term memory floor (confirmed pairings survive years) | ✅ Shipped | Tested: 20-guest pairing survives 365-day quiet period |
| Privacy masking (personal data before disk/model) | ✅ Shipped | PII masked before storage and before LLM calls |
| Episode API (open/record/suggest/commit/withdraw/close) | ✅ Shipped | Idempotency keys; deterministic replay |
| Trust ladder (observed → provisional → trusted → withdrawn) | ✅ Shipped | Evidence-graded; E0+E4 alone never reach trusted |
| Knowledge reuse / refresh (KnowledgeBrain, procedures) | ✅ Shipped | Returns `refresh` for live data so host executes, Brain governs |
| HTTP server (`/v1/brains/…`) | ✅ Shipped | Token-segregated roles: brain / admin / connector / verifier |
| MCP server (stdio JSON-RPC) | ✅ Shipped | All operations; admin tools behind `--enable-admin` |
| Cold storage + orchestration (archive/forget lifecycle) | ✅ Shipped | Multi-stage memory lifecycle with policy |

### 2.2 Virtual waiter use case (`examples/waiter_brain/`)

| Capability | Status | Notes |
|---|---|---|
| Restaurant knowledge seed (menu, allergens, ingredients, pairings, flow) | ✅ Shipped | `examples/waiter_brain/restaurant.py` ("La Neurona") |
| Brunchit Chueca real-world seed | ✅ Shipped | `examples/waiter_brain/brunchit_seed.py` + `docs/brunchit-waiter-menu.json` |
| Allergen safety (deterministic, 0 LLM, path-based) | ✅ Shipped | 0 LLM for every allergen question the understander **recognises**. The rule-based understander is English-keyword based: Spanish phrasings such as "¿es seguro el Croque Madame para mí?" or "tengo alergia al gluten" are classified MISS and sent to the resolver LLM (see Part 5, P0) |
| Unknown allergen data fails closed | ✅ Shipped (520bcbd) | A dish with no ingredients, no direct allergens and no `allergen_free` declaration conflicts with every declared allergy ("no ingredient information"): never offered to an allergic table, never called "free from the major allergens". The menu loader logs which items have no data |
| Gluten-free main (Huevos Rotos con Aguacate) | ✅ Shipped | Egg-only allergen; genuinely celiac-safe |
| Service flow (GREETING→ALLERGIES→DRINKS→MAINS→DESSERT→BILL→PAID) | ✅ Shipped | Stage graph, deterministic prompt per stage |
| Pairing suggestions (seed priors + learned reinforcement) | ✅ Shipped | Brain suggests the confirmed-by-guests pairing, not the menu default |
| Learning from actions (accepted/rejected/ordered-anyway) | ✅ Shipped | Actions not words; idempotent; survives restart **for the floor waiter** (`--brain` WAL). The consult session is in memory and starts fresh on every server start |
| Memory lifecycle (abandon/consolidate/archive/forget) | ✅ Shipped | Quiet-visit detection, orchestrator cycle |
| Consult layer (`examples/waiter_brain/consult.py`) | ✅ Shipped | HIT/MISS model, per-visit LLM counter, compressed context slice |
| Consult over HTTP (`POST /consult`, `GET /consult/metrics`) | ✅ Shipped | Dedicated scoped consult token (not staff/admin) |
| Learn loop: host answers → learn → reuse (`POST /consult/learn`, `GET /consult/answers`, `POST /consult/forget`, MCP `waiter_consult_learn`) | ✅ Shipped (`feat/consult-learn`) | Host-resolved MISS (`resolve: false`), per-language keys, menu fingerprints, allergen-claim and personal-data refusal, persisted answers. Verified through ai-waiter-pro: app LLM calls per visit 3 → 0 → 0 (Part 9) |
| Outcome evidence on learned answers (`POST /consult/outcome`, MCP `waiter_consult_outcome`, optional host auditor) | ✅ Shipped (offline tests only) | Per-answer served/confirmed/wrong counters persisted in the answer log; withdrawal rules `staff-correction`, `net-wrong`, `two-wrong-in-window`; audit sampling; metrics `audits`, `audit_disagreements`, `answers_withdrawn`, `outcomes_confirmed`, `outcomes_wrong`, `wrong_rate`, `wrong_rate_upper_95`. No model-backed auditor is wired into the server CLI yet, and no live host has sent outcomes |
| Consult over MCP (`waiter_consult`, `waiter_consult_metrics` tools) | ✅ Shipped | Same scoped token; admin tools off by default |
| Falling-LLM hero metric (proven in tests) | ✅ Shipped | avg LLM/visit: 0.33 early → 0.0 later, in-process with closed visits. `allergen_llm_calls` is 0 by construction (no code path increments it), so it cannot reveal an allergen question the understander misread as a MISS |
| First external host: ai-waiter-pro (Next.js + Firestore + Genkit) | 🧪 Demo | Host-side adapter behind a flag, menu exporter from Firestore, metrics proxy, HIT/MISS badge; recorded runs in ai-waiter-pro's `DEMO.md` (branch `claude/neurons-joint-demo-d8b35c`). See Part 9 |

### 2.3 E-commerce returns use case (`examples/returns/`)

| Capability | Status | Notes |
|---|---|---|
| Returns policy (static, deterministic, 0 LLM) | ✅ Shipped | "What is the return window?" → answer, 0 LLM |
| Live order eligibility (refresh → host executes) | ✅ Shipped | Brain returns `refresh {connector, fields}`, host calls order API |
| Cross-customer isolation (scope constraint) | ✅ Shipped | Bob's order never visible to Alice, tested |
| Refund limit + return window (compare constraints) | ✅ Shipped | €100 cap and 30-day window enforced deterministically |
| Prerequisite checks (all_in constraint) | ✅ Shipped | Both verifications required before refund is committable |
| Governed train (LLM can propose, not publish) | ✅ Shipped | `test_extraction_and_semantic_provider_cannot_publish` |

### 2.4 Demo application (`apps/demo/`)

| Capability | Status | Notes |
|---|---|---|
| Brain Setup panel (human-readable, grouped by type) | ✅ Shipped | Cards with name/description/connections; custom types supported |
| JSON seed (paste or upload) with downloadable template | ✅ Shipped | Live validation, partial-failure surfacing |
| MongoDB brain config (name, domain, LLM key, model) | ✅ Shipped | Graceful degradation when MONGODB_URI absent |
| LLM API key stored per-brain in MongoDB (never returned by GET) | ✅ Shipped | Key preserved on re-save even if field is blank |
| Chat panel rewired onto waiter consult layer | ✅ Shipped | HIT (🧠) / MISS (🤖) badges per reply |
| Brain Learning panel (live metrics, falling-LLM chart) | ✅ Shipped | LLM/visit trend, running HIT rate, allergen LLM calls |
| "Run a shift" control | ✅ Shipped | Steps through repeated patterns to show the trend |
| Allergen veto with safe alternatives | ✅ Shipped | Gluten-free guest → vetoes croque-madame, offers Huevos Rotos |
| Real-model with degradation fallback | ✅ Shipped | Prefers claude-haiku-5-5; on failure, counting fallback + clear log |

### 2.5 Repo brain for this repository's own development (`examples/repo_brain/`)

The first Neurons domain other than the restaurant: Claude Code working on this repository gets the generic brain over MCP (`repo-brain` in `.mcp.json`), seeded from one pack. Details and limits: [`examples/repo_brain/README.md`](../examples/repo_brain/README.md).

| Capability | Status | Notes |
|---|---|---|
| Pack of areas, scopes, checks and invariants (`neurons.pack/1`) | ✅ Shipped | `python3 -m neurons.pack check examples/repo_brain/pack.json` exits 0 |
| Seeded on open, idempotent, upgrades and prunes | ✅ Shipped | `pack:repo` manifest with version and content hash; dropped rules are removed |
| Task scope guard (`constraint:task-scope`) | ✅ Shipped | A `must_not_change` record of `scope:<area>` vetoes `brain_commit` of that area; a typo is `bad_request` |
| Human-only gate files (`constraint:human-only`) | ✅ Shipped | `area:harness-gate` vetoed in every episode, with no record |
| Learning which checks catch problems | ✅ Shipped | Settled check suggestions become LEARNED `verified_by` weights (+0.5 / -0.3), kept across restarts |
| Harness procedure | ✅ Shipped | `.claude/harness/PROTOCOL.md`, "Brain" |
| Enforcement through a `PreToolUse` hook | ❌ Not built | The brain advises; an edit without `brain_commit` isn't stopped |
| Committed brain data | ❌ Not built | the repo brain lives in the Git directory every worktree shares (`<git common dir>/neurons/repo-brain`), opened per tool call so every session uses and teaches the same brain; it is never committed, and `.neurons/` stays ignored |
| Edit enforcement (repo brain) | ✅ Built | Claude Code hooks (`examples/repo_brain/hook.py`) open a session episode on the first edit, commit each area, and block an edit to a vetoed area; edits made through Bash are not seen |

---

## Part 3 — The three structural security invariants

These are not configuration or policy — they are properties of the code that cannot be changed by a prompt, a seed document, or a runtime LLM call.

### Invariant 1: No executable neurons
The Brain stores and evaluates data. There is no `eval`, `exec`, `subprocess`, or dynamic code path in the core. The constraint engine is a fixed interpreter over a closed list of 7 check shapes. Skills (calling an API, mutating a cart) stay in the host system as tools. The Brain cannot be made to run anything — the worst a malicious neuron can do is be returned as data to a host that still decides whether to act.

**OWASP ASI05 (RCE): impossible by construction on the governed path.**

### Invariant 2: Vectors never decide
Similarity scores (embeddings, semantic search) may help map free text to neuron IDs before evaluation. They never take part in a check, never promote a claim, and never lift a veto. The constraint engine walks only FACT synapses. The trust ladder is a pure function of evidence rows, risk, scope, and clock — not of model confidence.

**OWASP ASI06 (memory poisoning): a poisoned RAG chunk cannot climb the trust ladder.**

### Invariant 3: The model never decides trust at runtime
The model proposes; independent evidence disposes. A model assertion (E0) plus any number of customer outcomes (E4) can never reach `trusted` state alone. Reaching `trusted` requires independent evidence: a grounded document quote (E1), a source-of-record read (E2), a cross-family verification (E3), or an admin review (E5). The total unsigned weight is capped (3.0); individual outcome weight is capped (0.25). This is enforced in `neurons/trust.py::evaluate` and locked by tests.

**OWASP ASI01 (goal hijack): an injected instruction cannot redirect the trust verdict.**

---

## Part 4 — What "why pay" means concretely

### 4.1 The cost curve

| Phase | Question type | Brain does | LLM calls |
|---|---|---|---|
| Day one, first visit | Covered factual (menu price, allergen) | HIT from seed | **0** |
| Day one, first visit | Novel / compositional | MISS + compressed context | 1 (host pays) |
| Day one, repeat of same question | Covered + confirmed | HIT from seed | **0** |
| After N visits | Novel that recurred | HIT from reinforcement | **0** |
| After N visits | Genuinely novel | MISS + context | 1 (host pays) |
| Any visit | Live/per-user data (order status) | MISS + refresh descriptor → host calls tool | 0 (Brain) + 1 tool call (host) |

The LLM cost on the *repetitive covered tail* trends to zero. A plain RAG stack pays the full generation cost on every query in that tail, forever. The larger the covered tail relative to total traffic, the larger the saving.

### 4.2 Who pays for what, specifically

| Cost | RAG baseline | Brain (after warmup) |
|---|---|---|
| Menu price question, 10,000×/day | 10,000 LLM calls/day | **0** |
| Allergen safety check | 1 call/check (hoped to be correct) | **0, deterministic** |
| Policy question (returns, reservations) | 1 call/question | **0** |
| Novel question | 1 call | 1 call (same) |
| Learning cost | None (RAG never improves) | ~one extraction pass per new key, amortized |

For a high-volume, repetitive workload — a restaurant chain, an e-commerce support tier, a regulated FAQ — the saving is measurable in the first month and grows as the Brain learns the real traffic patterns.

### 4.3 What a semantic cache cannot do

A semantic cache is the obvious objection. "I'll cache the LLM answer and serve it on similar questions." That costs nothing to build and works for some percentage of traffic. But:

| Property | Semantic cache | Neurons Brain |
|---|---|---|
| Safety | Replays the LLM's last answer, including the hallucination | Serves only claims with grounded, independent evidence |
| Auditability | Cannot explain why an answer is trustworthy | Cites the evidence tier, source span, policy version, and evidence count |
| Learning | Caches strings; learns nothing about patterns | Reinforces synapse weights; gets better at routing, ranking, and pairing |
| Invalidation | No clean signal when an answer goes stale | Re-seed on menu/policy change retires superseded neurons; TTL + revoke for dynamic data |
| Compliance | "The LLM said it last time" | "This claim has E1 grounding against the operator's source document, version P2" |

For a restaurant: "the cache says it's safe" is not the same as "the Brain's constraint engine traversed the allergen graph and found no path." The latter is defensible to a customer with a nut allergy; the former is not.

For a regulated industry (finance, insurance, healthcare, legal): the audit trail — claim, grounding, evidence, policy version, deterministic replay — is often the difference between "allowed to deploy" and "not allowed to deploy." That is the premium market.

---

## Part 5 — Pending work: what is not yet built

These are honest gaps, not deferred "nice to haves." They are required for a production multi-tenant "Brain as a Service" deployment.

### P0 — Required before taking real money from tenants

| Gap | Description | Where to build |
|---|---|---|
| **Non-Human Identity (NHI)** | Named callers are built: `NEURONS_CALLERS_FILE` gives each caller its own token (stored as a SHA-256 hash), every log line names the caller, and one caller is revoked by deleting its entry. Still missing: scoped short-lived credentials, OAuth2.1/PKCE, and named admins (the admin role is one token). | `neurons/server.py` auth layer, token issuance service |
| **Rate limits and LLM budget caps** | No per-visit, per-tenant, or per-caller budget on the MISS/LLM path. An unconstrained client can exhaust quota silently. | `examples/waiter_brain/consult_api.py`, `neurons/server.py` middleware |
| **Customer erasure (GDPR)** | Erasing one customer's episodic data, learned contributions and evidence is not built. Compaction now removes deleted and forgotten data from the WAL (`POST .../admin/compact`, MCP `brain_compact`, `python -m neurons.maintain compact`), but nothing schedules it, and `.torn.<n>` forensic files are not auto-cleaned. | `neurons/store.py`, WAL lifecycle |
| **Restore drill + 15-min RPO** | Daily backups exist but no restore has been drilled. EFS advisory lock behavior on AWS is unverified. | Ops/infra |
| **Pooled multi-tenant hosting** | One Fargate task per brain at $50–55/month does not scale to many small tenants. There is no shared brain server with namespace isolation. | New architecture decision |
| **Allergen understanding beyond English** | The consult server's rule-based understander matches English intent words. Non-English allergen questions ("¿es seguro … para mí?") and declarations ("tengo alergia al gluten") become MISS and reach the resolver LLM, and the declared allergy is not recorded. Also, "soy celíaco" declares a **soy** allergy as well as gluten, because Spanish "soy" ("I am") matches the soy alias. A real restaurant's guests write in their own language: this is a safety gap, not a UX one. | `examples/waiter_brain/nlu.py` (multilingual intent words, alias collisions), or a host-side understander |
| **Consult visit lifecycle** | The consult API has no close/abandon call and the orchestrator does not watch consult visits, so a visit closes only when the guest types a payment. Hosts that take payment outside the chat never close visits: nothing is consolidated, nothing is learned, and the falling-LLM curve stays flat. | `examples/waiter_brain/consult_api.py` (`POST /consult/visits/<id>/close`), orchestrator |
| **Consult session persistence** | Learned answers persist (`--consult-answers`). The consult graph itself is still built in memory from the menu file at every start (the `--brain` WAL belongs to the floor waiter), so a restart loses learned pairings, visits and metrics. | `examples/waiter_brain/consult.py`, `examples/waiter_brain/server.py` |

### P1 — Required before enterprise accounts

| Gap | Description |
|---|---|
| **Out-of-band HITL approval gate** | No mechanism for human approval of high-impact actions where the approval summary is not written by the LLM itself. Required for any action with financial, safety, or legal consequence. |
| **LLM-as-Brain-builder (seed-time key derivation)** | Today the operator must seed structured knowledge. The "plug-and-play from unstructured docs" path — where the LLM offline derives the key catalogue, patterns, and templates from raw input — is designed but not built. This is what makes the onboarding genuinely zero-work for the operator. |
| **Connector framework** | The `refresh` response tells the host which connector to call and with which fields. There is no hosted connector registry, credential vault, or execution sandbox. Connectors run in the host's own stack. |
| **Report key rotation** | One static report key per brain; no rotation mechanism. |
| **Operational metrics and alerts** | No readiness checks, metrics per brain, or alert on evidence-poisoning patterns, trust withdrawal spikes, or WAL growth. |
| **Input spotlighting on MISS** | The context slice handed to the host LLM has no explicit provenance delimiter. A prompt-injection in seed text could influence a MISS reply (the Brain's own decision path is unaffected, but the guest-facing reply could be manipulated). |
| **Learned-answer quality review** | The Brain reuses whatever the host answered. In the ai-waiter-pro run the host answered "Do you have wifi?" with the restaurant's description, and that answer was learned and replayed. `GET /consult/answers` and `POST /consult/forget` let staff review and drop answers. `POST /consult/outcome` now carries thumbs-up/down and staff corrections, and withdraws wrong answers, and an injected auditor can spot-check them. There is still no review queue, and no host sends outcomes yet. (Host-resolved MISS, the earlier gap here, is built: `resolve: false`.) |
| **Knowledge vs. transactional HITs** | `service-flow` HITs (order, bill, pay) answer from the Brain's own visit state; for an external host that owns the cart, "Here is your bill: €0.00" is wrong. The response has a `reason` but no intent, so hosts must relay only knowledge reasons (`allergen-guard`, `menu-fact`, `learned-pairing`). The consult reply should carry the intent and a "host owns this" flag. |
| **Menu sync for the consult session** | `reseed_from_json` exists but no API exposes it to the consult session. A host's menu change reaches the Brain only through a re-export and a server restart (which also loses what was learned). |
| **Non-English answers** | HIT answers are English strings. A host serving Spanish guests either shows English text or translates it, and translating a safety sentence with a model reintroduces the risk the Brain removes. Answers should come as structured verdicts plus per-locale templates. |

### P2 — Required before general availability

| Gap | Description |
|---|---|
| **Brain gateway / tenant console** | No hosted gateway that manages tenant onboarding, credential issuance, billing, and brain lifecycle. Each brain is currently a manual deploy. |
| **Seed pipeline with approval queue** | No UI for reviewing and approving LLM-derived key proposals before they are declared in the Brain. The admin-approval gate exists in the core; the review UI does not. |
| **Trust panel in the console** | No console view showing live claim states, evidence weight, and promotion history per tenant. |
| **Inter-agent authentication (A2A)** | No signed JWT / mTLS between agents in multi-agent deployments. If the Brain is a node in a larger agent network, agent-to-agent messages are unauthenticated. |
| **Waiter → EpisodeBrain migration (T9)** | The waiter still uses the raw Graph API directly. The generic episode API exists and is tested on the tutor use case; migrating the waiter to it is deferred. |

---

## Part 6 — Architecture decision record: the consult integration pattern

This is the integration pattern a paying tenant would implement. It answers the "how does this actually work in my stack" question architects will ask.

### 6.0 The consult HTTP contract as built

```
POST /consult              Authorization: Bearer <consult token>
  {"message": "...", "visit_id": "visit:0001"?, "table": "5"?, "language": "es"?, "resolve": false?}
  → 200 {"outcome": "HIT"|"MISS", "answer": str|null, "reason": str, "visit_id": str,
         "llm_calls": 0|1, "context_slice": {...}|null, "live_state_required": bool,
         "vetoed": {item: {allergen: [sources]}}|null, "safe_alternatives": [item ids]|null,
         "learn_key": str|null, "audited": bool}
  → 400 blank message / bad language / bad resolve · 401 wrong token · 403 consult token not set
    · 404 unknown visit · 409 visit closed
POST /consult/learn        {"learn_key": "...", "answer": "..."}
  → 201 {"learned": true, "key", "learned_at"} · 409 key not issued or already learned
    · 422 {"refused": "allergen-claim"|"personal-data"|"empty"|"too-long"}
POST /consult/outcome      {"learn_key": "...", "event_id": "...", "verdict": "confirmed"|"wrong",
                            "source": "guest"|"staff"|"audit"}
  → 200 {"key", "served", "confirmed", "wrong", "last_served", "state": "live"|"withdrawn",
         "withdrawn_reason": "staff-correction"|"net-wrong"|"two-wrong-in-window"|null, "replayed": bool}
  → 400 bad input (event_id blank or over 200 characters, unknown verdict or source; checked before the key)
    · 404 no live answer under learn_key · 409 event_id already reported with another verdict
GET /consult/answers       → {"answers": [{"key", "text", "source", "learned_at", "stale", "served", "confirmed",
                                           "wrong", "last_served", "state", "withdrawn_reason"}]}
                              (withdrawn answers are listed before the live one under the same key)
POST /consult/forget       {"learn_key": "..."} → {"forgotten": bool, "key"}
GET /consult/metrics       → {"total_llm_calls", "hit_rate", "avg_llm_calls_per_visit", "visits_seen",
                              "allergen_llm_calls", "answer_hits", "answers_learned", "audits",
                              "audit_disagreements", "answers_withdrawn", "outcomes_confirmed", "outcomes_wrong",
                              "wrong_rate", "wrong_rate_upper_95", "per_visit": {visit_id: {"llm_calls"}}}
```

Outcomes. An `event_id` counts once per `learn_key`: sending it again with the same verdict returns `replayed: true` with the counters of the answer it was reported for, even when that answer was withdrawn or learned again since. Answer-log lines without a numeric time or a string event id are skipped on load. `total_llm_calls` includes audit calls. An auditor reply that is not `{"agree": bool, "answer": str}` (an answer is required when it disagrees) raises before any outcome is recorded (its LLM call is still counted), and an auditor exception propagates like a resolver failure (no LLM call counted). The outcome counters and metrics are rebuilt from the answer log after a restart. A crash may lose a serve count but never an outcome, because outcomes are fsynced and serves are only flushed. The 30-day window is `neurons.trust.NEGATIVE_WINDOW`; the MCP tool description quotes it as text. Every learned-answer HIT appends one `served` line to the answer log, and nothing compacts that file yet. Re-learning a stale answer (its menu facts changed) replaces the entry, so its per-answer counters leave `/consult/answers` while the totals keep them. On a disagreement the auditor's answer is served as given, like a resolver's: the allergen-claim and personal-data filters apply only when an answer is learned.

Omitting `visit_id` opens a new visit; send the returned `visit_id` with the next message from the same table so the Brain keeps the table's declared allergies. Start the server with `--consult-token` (or `WAITER_CONSULT_TOKEN`), `--nlu rules`, `--menu <file>` and `--consult-answers <file.jsonl>` (or `WAITER_CONSULT_ANSWERS`) to keep learned answers across restarts.

**Integration rules learned from the first host (ai-waiter-pro, November 2026):**

- Consult first, behind a server-side flag, with a short timeout. On a MISS, a timeout or any error, fall through to the host's existing flow unchanged. The token never reaches a browser.
- Relay only knowledge HITs (`allergen-guard`, `menu-fact`, `learned-pairing`, `learned-answer`). Send `service-flow` turns to the host, which owns the cart and the bill.
- Consult with `resolve: false` and the guest's `language`; when the host's own flow answered a learnable MISS with knowledge (not an order, the bill, a service request or a cart change), post that answer to `/consult/learn`.
- Keep one `visit_id` per real table. Never share a visit across unrelated guests (a host's virtual "web order" table, a menu opened outside a table): one guest's declared allergy would apply to the next. Open a fresh visit per message there.
- Feed the Brain the host's real menu with an exporter that never invents allergen data. Only staff-entered allergens become facts; dishes without data stay unknown (they fail closed since 520bcbd). Ingredients guessed from descriptions are kept as proposals awaiting human approval, outside the fields the loader reads.
- Where the host's own LLM writes about a dish, remove the host's unverified allergen fields from its input, tell the model not to make allergen claims, and append the Brain's allergen sentence verbatim.

### 6.1 Host pattern

```
// 1. On a user question:
const result = await brain.consult({ message: question, visit_id, language, resolve: false });

if (result.outcome === 'HIT') {
  return { reply: result.answer, source: 'brain', llm_calls: 0 };
}

// 2. On a MISS: use the Brain's compressed context to ground the LLM
const llmReply = await myLLM.complete({
  system: buildSystemPrompt(result.context_slice),  // Brain-provided, grounded context
  user: question
});

// 3. If the reply is reusable knowledge, hand it back: the next guest asking gets it from the Brain, 0 LLM.
//    The Brain refuses (422) allergen claims and personal data.
if (result.learn_key && isKnowledge(llmReply)) await brain.learn(result.learn_key, llmReply);

return { reply: llmReply, source: 'llm+brain', llm_calls: 1 };
```

### 6.2 What the Brain enforces regardless of the host

- Allergen/policy vetoes fire on the Brain side, before the host sees a candidate
- Scope constraints prevent one customer's data reaching another's session
- Trust promotion requires independent evidence — the host's LLM answer alone never becomes trusted
- The full decision path is deterministic and replayable from the WAL

### 6.3 What the Brain does not do (by design)

- It does not call the host's APIs or databases
- It does not execute tools
- It does not decide whether a non-Brain answer is correct
- It does not store raw conversation text (privacy masking runs first)

---

## Part 7 — The honest competitive position

### What the Brain is better at than alternatives

| Scenario | RAG | Agent + memory | Neurons Brain |
|---|---|---|---|
| High-volume repetitive Q&A | Full LLM cost every time | Full LLM cost + memory overhead | Near-zero LLM after warmup |
| Safety-critical decisions (allergens, refund limits, scope) | Hoped-to-be-correct | Hoped-to-be-correct | Deterministic, constraint-enforced, 0 LLM |
| Auditability / compliance | "The model said so" | "The model said so, and we logged it" | "This claim has E1 grounding, evidence version P2, policy version V3, deterministic replay available" |
| Learning from real usage | Does not learn | Learns (but can't prove what it learned) | Learns and can prove which synapses strengthened from which confirmed actions |
| Prompt injection resistance | Semantic match can be poisoned | Memory can be poisoned | Injection cannot change a trust verdict or lift a safety veto |

### Where the Brain is not better

| Scenario | Honest assessment |
|---|---|
| Low-volume, high-novelty traffic | The Brain adds latency and setup cost with limited savings. Plain RAG is fine. |
| Fully dynamic data (order status, account balance) | Brain correctly MISSes and routes to the host tool. No LLM saving vs. RAG for this traffic type. |
| Open-ended, unstructured domains | The Brain works best when the operator can seed a structured knowledge graph. Amorphous domains with no repeating question patterns gain little. |
| Teams that need a quick prototype | The demo works; production deployment requires real infrastructure work (see Part 5). |

---

## Part 8 — How to run and evaluate the MVP

### Prerequisites
- Node.js ≥ 22, Python 3.12+
- Repo cloned, `.venv` created (`python -m venv .venv && .venv/bin/pip install -e .`)
- `.env` at repo root with `ANTHROPIC_API_KEY` (and `ANTHROPIC_WORKSPACE_ID` if using a user-scoped key)
- MongoDB Atlas connection string in `.env` as `MONGODB_URI` (optional — app degrades gracefully without it)

### Start the demo
```bash
cd apps/demo
npm install   # first run only
npm start     # prints listening URL on stdout
```

### What to show an architect

1. **Allergen safety (day one, 0 LLM)** — Declare "I am allergic to gluten." Ask "Is the Croque Madame safe for me?" The Brain vetoes it (gluten in the Challah bread) and offers Huevos Rotos. LLM calls: 0. The decision is not "the model thinks it's unsafe" — it is "the constraint engine traversed `croque-madame → contains → pan-challah → has_allergen → allergen:gluten`." Use English: with the rule-based understander, "soy celíaco" also declares a soy allergy, and "¿es seguro el Croque Madame para mí?" is a MISS that goes to the LLM (Part 5, P0).

2. **Falling LLM cost across a shift** — Use the "Run a shift" button. Watch the LLM/visit counter fall toward 0 and the HIT rate climb. Ask the same question a few times manually. The second occurrence of a covered question is a HIT; the first occurrence of a novel question is a MISS.

3. **The audit question** — Look at the consult response itself rather than asking the chat "why?" (that is just another MISS). A HIT carries its `reason`; an allergen veto carries the path (`vetoed: {item:croque-madame: {allergen:gluten: [pan-challah]}}`) and the `safe_alternatives`. For trust-ladder items in the core engine, the evidence and grounding are derivable from the WAL. That is what "auditable" means here — not a log, a derivable proof.

4. **The "why not just cache it?" challenge** — Ask "How much is the Croque Madame?", then "What does the croque cost?". Both are HIT `menu-fact`: the rule-based understander matches the dish alias and the price words, so a reworded question is still answered from the menu fact, while a cache keyed on the earlier text would miss it. Then declare an allergy and ask about a dish that contains it: the constraint engine finds the allergen path whatever the wording, as long as the understander recognises an allergen question. Two limits to state honestly: matching is by keywords, not learned paraphrases; and a sentence without a question mark that names a dish, like "price of the croque madame please", is read as an order (a `service-flow` HIT that adds the dish to the Brain's bill).

---

## Part 9 — First external host: ai-waiter-pro (November 2026)

ai-waiter-pro is a production restaurant app (Next.js, Firestore, Genkit/Gemini). Its AI logs showed the failure the Brain exists to prevent: guests were told dishes with egg or peanut "contain no allergens". A joint demo (ai-waiter-pro branch `claude/neurons-joint-demo-d8b35c`, `DEMO.md`) wired it to this repo's consult server without changing the Brain's code.

**How the knowledge gets in.** One-way snapshot: a read-only exporter turns one restaurant's Firestore menu into the menu JSON this repo loads (`brunchit_seed.py` format), and the consult server loads it at startup. The two apps share only `/consult` calls; the Brain never reads Firestore. The real restaurant's menu: 197 dishes, **none** with staff-entered allergens. All 197 are exported as unknown and fail closed (520bcbd). 48 have ingredients proposed from their descriptions (e.g. the Guatita's "maní" → peanut), kept as proposals awaiting approval.

**Recorded results (real servers, real menu):**

| Turn | Brain | Host |
|---|---|---|
| "Does the Guatita contain peanuts?" | HIT allergen-guard, 0 LLM: "I can't tell … no ingredient information on file … check with the staff." | relayed |
| "I am allergic to peanuts" → "Is the Guatita safe for me?" | HIT allergen-guard, 0 LLM: "No … it may contain peanuts … not safe" (same visit) | relayed |
| "How much is the Pisco Sour Clasico?" | HIT menu-fact, 0 LLM | relayed |
| "What is the Encebollado?" | MISS, +1 LLM | host orchestrator answered (its answer adds details the menu does not state) |
| "Can I get the bill?" | HIT service-flow ("Here is your bill: €0.00") | not relayed; host orchestrator answered |
| "Explain this dish" on the real table page | HIT allergen-guard, 0 LLM, appended verbatim | the host model describes the dish and makes no allergen claim |

The same "explain" prompts with the Brain stopped show the host model's own claims, e.g. for a burger with a fried egg it warned about gluten and lactose and left out the egg. Whole-request time for a relayed HIT was about 0.3–0.5 s, against 2–3.5 s for a host LLM turn.

**The learn loop through the real app** (branch `feat/consult-learn`, ai-waiter-pro `scripts/neurons/demo-shift.ps1`, real Gemini answers, menu with a test-fixture owner worksheet): app LLM calls per visit **3 → 0 → 0**, then **2** for a visit with new questions in Spanish, then **0**. A Spanish chat question ("¿Qué es la guatita?") reused the explanation the Brain had learned from the menu card's "Explain this dish" flow. One Gemini answer was refused by the allergen-claim filter and not learned. After a Neurons restart the learned answers were still served as HITs with 0 LLM.

**What the integration exposed** (all now listed in Part 5): Spanish allergen questions and declarations MISS with the rule-based understander; consult visits never close when payment happens outside the chat, so nothing is learned; the consult session is lost on restart; MISSes are resolved on the Brain server even when the host answers with its own LLM; `service-flow` HITs are not usable by a host that owns the cart; answers are English-only.

---

*This document reflects the state of `feat/live-brain-observability` as of October 2026, updated in November 2026 (through 520bcbd and the ai-waiter-pro integration). All capability claims correspond to passing tests in the repository. Pending work is stated without softening — a platform that cannot yet be deployed in production should say so.*
