# Neurons — Brain as a Service: Functional Documentation

**Version:** post-MVP (October 2026)  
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
           └─ Brain.learn(question, resolved answer, provenance)
                   └─ governed entry into the knowledge graph
                      (provisional until evidence earns it trust)
```

The host system owns the user interface, orchestration, and tools. The Brain is a **consultable sidecar** that reduces the fraction of queries that need a live model call — and grows that reduction with every interaction.

### 1.2 Three layers of knowledge

| Layer | What it holds | Who writes it | Can it be changed by learning? |
|---|---|---|---|
| **FACT** | Curated, stable knowledge: menu items, allergens, policies, prices, seeded from the operator's JSON | Operator, via admin seed API | No. Facts are immutable to learning. |
| **EPISODIC** | One session's records: what was asked, committed, declared, the visit's state | Runtime, from user interactions | No. Episodes are append-only and closed. |
| **LEARNED** | Cross-session intelligence: synapse weights reflecting what patterns repeated guests confirmed | Consolidation after each closed session | Yes — this is the only layer learning writes. |

The critical invariant: **learning can only reinforce or weaken connections between neurons that already exist as facts. It cannot create a new truth, modify a policy, or lift a safety veto.** This is enforced in code, not asked of a prompt.

### 1.3 How a question becomes a HIT

1. The host sends `POST /consult {message}` to the Brain's HTTP/MCP interface.
2. The Brain matches the question against its known patterns (FACT neurons, learned synapse weights).
3. If confidence exceeds the threshold and the question is safety-safe (no constraint violations): **HIT** — returns a deterministic answer with the grounding citation. Zero LLM calls.
4. If not: **MISS** — returns a compressed context slice (the relevant neurons only, not the whole knowledge base) for the host to use as grounded input to its LLM. One LLM call at the host.
5. The host's answer can be submitted back as a candidate — governed, provisional, not trusted yet.

### 1.4 How a MISS becomes a HIT over time

Each completed session (visit, support interaction) is consolidated:
- Actions that were confirmed (guest ordered the suggested pairing) reinforce the relevant synapse.
- Actions that were declined and not recovered weaken it.
- Repeated confirmation across many sessions pushes the synapse weight above the HIT threshold.
- A pairing confirmed by 20 guests survives a year of inactivity; a one-off fades and is pruned.

This is **intelligence from actions, not from words.** A guest who says "no" but then orders the wine anyway gets credit for the acceptance — the system follows what happened, not what was said.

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

### 2.2 Virtual waiter use case (`waiter_brain/`)

| Capability | Status | Notes |
|---|---|---|
| Restaurant knowledge seed (menu, allergens, ingredients, pairings, flow) | ✅ Shipped | `waiter_brain/restaurant.py` ("La Neurona") |
| Brunchit Chueca real-world seed | ✅ Shipped | `waiter_brain/brunchit_seed.py` + `docs/brunchit-waiter-menu.json` |
| Allergen safety (deterministic, 0 LLM, path-based) | ✅ Shipped | Tested: 0 allergen LLM calls across all visits, any phrasing |
| Gluten-free main (Huevos Rotos con Aguacate) | ✅ Shipped | Egg-only allergen; genuinely celiac-safe |
| Service flow (GREETING→ALLERGIES→DRINKS→MAINS→DESSERT→BILL→PAID) | ✅ Shipped | Stage graph, deterministic prompt per stage |
| Pairing suggestions (seed priors + learned reinforcement) | ✅ Shipped | Brain suggests the confirmed-by-guests pairing, not the menu default |
| Learning from actions (accepted/rejected/ordered-anyway) | ✅ Shipped | Actions not words; idempotent; survives restart |
| Memory lifecycle (abandon/consolidate/archive/forget) | ✅ Shipped | Quiet-visit detection, orchestrator cycle |
| Consult layer (`waiter_brain/consult.py`) | ✅ Shipped | HIT/MISS model, per-visit LLM counter, compressed context slice |
| Consult over HTTP (`POST /consult`, `GET /consult/metrics`) | ✅ Shipped | Dedicated scoped consult token (not staff/admin) |
| Consult over MCP (`waiter_consult`, `waiter_consult_metrics` tools) | ✅ Shipped | Same scoped token; admin tools off by default |
| Falling-LLM hero metric (proven in tests) | ✅ Shipped | avg LLM/visit: 0.33 early → 0.0 later; allergen always 0 |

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
| **Non-Human Identity (NHI)** | Authentication is by long-lived static bearer tokens per role, not per party. A stolen token is indistinguishable from the legitimate holder. No scoped short-lived credentials, no OAuth2.1/PKCE, no per-caller attribution in logs. | `neurons/server.py` auth layer, token issuance service |
| **Rate limits and LLM budget caps** | No per-visit, per-tenant, or per-caller budget on the MISS/LLM path. An unconstrained client can exhaust quota silently. | `waiter_brain/consult_api.py`, `neurons/server.py` middleware |
| **Customer erasure (GDPR)** | Erasing one customer's episodic data, learned contributions, evidence, and WAL entries is not built. `.torn.<n>` forensic files are not auto-cleaned. | `neurons/store.py`, WAL lifecycle |
| **Restore drill + 15-min RPO** | Daily backups exist but no restore has been drilled. EFS advisory lock behavior on AWS is unverified. | Ops/infra |
| **Pooled multi-tenant hosting** | One Fargate task per brain at $50–55/month does not scale to many small tenants. There is no shared brain server with namespace isolation. | New architecture decision |

### P1 — Required before enterprise accounts

| Gap | Description |
|---|---|
| **Out-of-band HITL approval gate** | No mechanism for human approval of high-impact actions where the approval summary is not written by the LLM itself. Required for any action with financial, safety, or legal consequence. |
| **LLM-as-Brain-builder (seed-time key derivation)** | Today the operator must seed structured knowledge. The "plug-and-play from unstructured docs" path — where the LLM offline derives the key catalogue, patterns, and templates from raw input — is designed but not built. This is what makes the onboarding genuinely zero-work for the operator. |
| **Connector framework** | The `refresh` response tells the host which connector to call and with which fields. There is no hosted connector registry, credential vault, or execution sandbox. Connectors run in the host's own stack. |
| **Report key rotation** | One static report key per brain; no rotation mechanism. |
| **Operational metrics and alerts** | No readiness checks, metrics per brain, or alert on evidence-poisoning patterns, trust withdrawal spikes, or WAL growth. |
| **Input spotlighting on MISS** | The context slice handed to the host LLM has no explicit provenance delimiter. A prompt-injection in seed text could influence a MISS reply (the Brain's own decision path is unaffected, but the guest-facing reply could be manipulated). |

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

### 6.1 What the host implements

```
// 1. On a user question:
const result = await brain.consult(question, sessionId);

if (result.outcome === 'HIT') {
  return { reply: result.answer, source: 'brain', llm_calls: 0 };
}

// 2. On a MISS: use the Brain's compressed context to ground the LLM
const llmReply = await myLLM.complete({
  system: buildSystemPrompt(result.context_slice),  // Brain-provided, grounded context
  user: question
});

// 3. After resolution: submit back to the Brain (governed, not blindly trusted)
await brain.learn(question, llmReply, { source: 'model', session: sessionId });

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

1. **Allergen safety (day one, 0 LLM)** — Declare "soy celíaco." Ask "¿es seguro el Croque Madame para mí?" The Brain vetoes it (gluten in the Challah bread), offers Huevos Rotos. LLM calls: 0. The decision is not "the model thinks it's unsafe" — it is "the constraint engine traversed `croque-madame → contains → pan-challah → has_allergen → allergen:gluten`."

2. **Falling LLM cost across a shift** — Use the "Run a shift" button. Watch the LLM/visit counter fall toward 0 and the HIT rate climb. Ask the same question a few times manually. The second occurrence of a covered question is a HIT; the first occurrence of a novel question is a MISS.

3. **The audit question** — Ask: "why did the Brain answer that?" For a HIT, the Brain can cite the neuron, the synapse weight, and (for trust-ladder items) the evidence and grounding. This is what "auditable" actually means — not a log, a derivable proof.

4. **The "why not just cache it?" challenge** — Ask the Brain a covered question, then ask a variation with different phrasing. A semantic cache misses the paraphrase. The Brain matches it via the learned pattern. Then ask about the nut allergy and the walnut salad — a cache returns whatever the model said last time; the Brain's constraint engine finds the allergen path regardless of how the question was phrased.

---

*This document reflects the state of `feat/live-brain-observability` as of October 2026. All capability claims correspond to passing tests in the repository. Pending work is stated without softening — a platform that cannot yet be deployed in production should say so.*
