# Brain Builder — Design

Status: design only. No code or tests changed in producing this document. Every claim cites a concrete file/symbol.

Repo root: `/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons`

## 0. Overview

Today the product is, in its own words, "a governed learning layer for the long tail" that
"learns from use" — RAG-plus-memory-plus-a-trust-ladder (`docs/BRAIN_AS_A_SERVICE.md` §1, §7). The founder's thesis
reframes this: the differentiator is that the Brain must **progressively replace the LLM**, starting from interaction
one, and the LLM's primary job is not to answer but to **manufacture the deterministic machinery** that lets the Brain
answer without it. Two things in the current build fight that thesis directly, and both are real, not demo artifacts:

1. **Trust capture requires a trust key that a human admin declared up front.** `TrustBrain.capture`
   (`neurons/trust.py`) calls `self._key(key)` → `_node("trust:key:", ...)` which raises `TrustError("not_found")`
   when the key does not already exist. Keys are only created by `declare_key`, an admin-only operation
   (`ADMIN_OPERATIONS = ("keys", "documents", "evidence")`, `ROLES["admin"]`, and the route
   `("POST", A + r"/trust/(keys|documents|evidence)", "admin.trust")` in `neurons/server.py`). The model is
   explicitly barred from inventing keys at runtime (`docs/BRAIN_AS_A_SERVICE.md` §6: "the model never invents keys").
2. **The customer-facing seed schema has no way to produce any of that machinery.** `KNOWLEDGE_TEMPLATE` and
   `docs/brunchit-knowledge.json` expose only `facts`, `relationships`, and `rules` — there is no `trust_keys`
   section, no claims, no templates. So a customer who seeds `brunchit-knowledge.json` gets FACT neurons the chat
   handler feeds to the LLM as RAG context (`apps/demo/chat-handler.mjs` step 2), an empty trust-key catalogue, and a
   brain that answers every question with a full cold LLM call. The demo only *looks* like it learns because
   `apps/demo/server.mjs` injects `DEMO_TRUST_KEYS` ("Always seed DEMO_TRUST_KEYS regardless of mode") behind the
   user's back.

The prior investigation (`.agents/tasks/trust-learning-investigation-2026-10-28/report.md`) established all of this
and recommended "Option A" — make the customer hand-author a `trust_keys` section at seed time. The founder's
reaction is the whole point of this document: **hand-authoring keys is the wrong product.** Deriving the keys,
claims, templates and bindings is exactly the LLM-as-Brain-builder's job. This design keeps the one thing that is the
moat — *no model decides trust at runtime* — and moves everything the customer is being asked to author into an
**offline, admin-gated LLM build step**.

The stack is locked as follows (see §1 for why): the core stays standard-library Python, model-free, unchanged in its
runtime discipline (`neurons/trust.py`, `neurons/knowledge.py`, `neurons/episodes.py`, `neurons/server.py`). The
Brain-builder is a **new offline component** in the Node demo/gateway tier (sibling to `apps/demo/server.mjs` and
`apps/demo/chat-handler.mjs`, using `@anthropic-ai/sdk` as `chat-handler.mjs` already does) that calls the existing
admin routes through `apps/demo/brain-client.mjs` (`putFact`, `putSynapse`, `putConstraint`, `declareTrustKey`, and
new `groundDocument`/`trustCapture` wrappers). No new storage engine, no new model inside the core.

---

## 1. Seed-time Brain-building pipeline (Deliverable 1)

### What the customer hands over

Unchanged: a knowledge JSON of the shape `docs/brunchit-knowledge.json` uses — `{domain, facts[], relationships[],
rules[]}`, validated today by `validateKnowledgeDoc` in `apps/demo/server.mjs` and loaded fact-by-fact via
`brainClient.putFact` / `putSynapse` / `putConstraint`. The customer does **not** author trust keys, claims,
templates, or patterns. That is the deliverable of the build step.

### What the build step produces, and who/what produces each piece

The build step runs once at seed time (and again, incrementally, on the feedback loop of §2). It is an **offline
batch job** with the **admin credential**, never the runtime brain token. It has two kinds of output: *deterministic
artifacts* (written to the core and served without a model) and *model-generated proposals* (reviewed, then frozen
into deterministic artifacts). The split matters for the moat (§4).

| Produced artifact | Model-generated or deterministic? | Mapped onto which existing core call | New capability needed? |
|---|---|---|---|
| FACT neurons (`product`/`feature`/`plan`/`faq`) | Deterministic copy of the customer JSON | `PUT /v1/brains/<name>/admin/facts/<id>` → `op_admin_facts_declare` → `graph.add_node(nid, kind, FACT, **props)` (`neurons/server.py`); demo wrapper `brainClient.putFact` | None — already done by `apps/demo/server.mjs` |
| Synapses | Deterministic copy | `PUT .../admin/facts/.../synapses/...` → `admin.synapses.declare`; `brainClient.putSynapse` | None |
| Constraints (hard rules) | Deterministic copy; **model may propose** new ones from prose policy | `PUT .../admin/constraints/<id>` → `op_admin_constraints_declare` → `declare_constraint` (`neurons/episodes.py`); `brainClient.putConstraint` | None for declaring; model proposal is a build-step concern |
| **Trust-key catalogue** (`key`, `fields`, `risk`, `patterns`, `template`, `ttl_days`, `connector`, `grants`, `constraints`, `item`) | **Model-derived, admin-approved** | `POST .../admin/trust/keys` → `op_admin_trust` → `dispatch(..., "keys")` → `TrustBrain.declare_key` (`neurons/trust.py`); `brainClient.declareTrustKey` | None in the core — `declare_key` already accepts every field. The derivation is new build-step work. |
| **Grounded documents** (the source text a factual claim is quoted from) | Deterministic: the customer's own `faq.answer` / `description` text becomes the grounded document | `POST .../admin/trust/documents` → `TrustBrain.ground_document` | New `brainClient.groundDocument` wrapper (route exists; `apps/demo/brain-client.mjs` lacks the method) |
| **Pre-grounded claims** (one `trusted`/`provisional` claim per seed fact that answers a catalogue key) | Deterministic answer value extracted from the seed; **model derives the key+conditions mapping** | `POST .../trust/capture` (`origin="seed"`) then `POST .../admin/trust/(documents|evidence)` to add **E1 grounding** | New `brainClient.trustCapture`/`groundDocument`/`adminTrustEvidence` wiring at seed time; see §1 "the day-one gap" |

### The derivation step, concretely

For the brunchit seed (`docs/brunchit-knowledge.json`) the build step would, offline, with the tenant's own key:

1. **Cluster facts into keys.** The LLM reads the `faq` and `plan`/`feature` facts and proposes a key catalogue, e.g.
   `menu.price` with `fields: ["item"]`, `patterns: ["cuanto cuesta {item}", "precio de {item}", "how much is
   {item}"]`, `template: "{item} cuesta {answer}."`, `risk: "low"`; `hours.location` with `fields: ["location"]`;
   `policy.reservations` with `fields: []`, `risk: "low"`, `patterns` drawn from the `faq-reservas` question. These
   map 1:1 onto `declare_key` arguments (`OPERATIONS["keys"]` in `neurons/trust.py`). The founder's own worked
   example in the task — turning the walk-in/no-reservation prose into `constraint:walk-in-policy` — is exactly this
   derivation applied to the `rules` array.

2. **Validate every derived key deterministically before it is declared.** `declare_key` already enforces the hard
   constraints that keep a derived key sane: `fields` ≤ 16 and matching `FIELD` regex; `risk ∈ RISKS`; every
   `template` placeholder must reference a declared field or `answer` (`PLACEHOLDER.findall(template)` check);
   `patterns` normalised and capped at 64; `ttl_days ∈ (0, 365]`; any listed `constraints` must already be declared
   through the constraints API ("constraints are declared first"). So the build step cannot emit a key the core would
   accept but that is internally incoherent — the core is the backstop.

3. **Pre-ground factual claims so interaction one is deterministic.** For each seed fact that answers a derived key
   (e.g. "Croque Madame costs 14.50"), the build step:
   - grounds the customer's own text as a `trust_document` (`ground_document`, `source_of_record=True` because the
     customer's menu *is* the source of record for its own prices);
   - captures the claim with `origin="seed"` (`TrustBrain.capture`, which `ROLES`/`dispatch` allow);
   - submits **E1 grounding** with the admin credential (`evidence(..., kind="E1", ...)`), which the fidelity check
     in `neurons/trust.py` (`_mentions`, `grounded and faithful`) accepts because the quote is the customer's verbatim
     text and the answer appears in it verbatim.
   Per the promotion table (`_step`/`evaluate` in `neurons/trust.py`, and `docs/BRAIN_AS_A_SERVICE.md` §9 step 4), a
   seed claim with E1 reaches **`provisional`** for a low-risk key — and `answer` *serves provisional low-risk claims*
   (the `held` branch in `TrustBrain.answer` returns `decision="provisional"` with the claim). That is the lever that
   makes factual seed questions answerable from interaction one (§3).

### The day-one gap, named honestly

There is a gap between "provisional, served with the claim but **no rendered `text`**" and "trusted, served with
`render(template, values)`". Read `TrustBrain.answer`: the `served` (trusted) branch returns
`text=render(spec["template"], values)`; the `held` (provisional) branch returns the claim but `text=None` (it never
calls `render`). So a *provisional* seed claim gives the caller a deterministic answer **value** and evidence, but not
finished phrasing. Two clean ways to close this (pick one; see §5 recommendation):

- **(Core change, small, recommended)** Teach the provisional branch to render the template too, OR add an
  admin-only `origin="seed"` fast-path that lets a seed claim with E1 **plus** admin E5-approve reach `trusted` at
  build time. E5 approve already exists (`evidence(..., "E5", decision="approve", admin=True)`) and for low-risk keys
  the evaluator treats E5 as an independent item; combined with the build step's own seed E1 this is a legitimate,
  admin-gated promotion, not a model decision. The exact extension point is `TrustBrain.answer`'s `held` branch and
  `TrustBrain._step` in `neurons/trust.py`.
- **(No core change)** Accept that day-one seed answers are served as `provisional` (value + the claim), and let the
  caller phrase them with a trivial, model-free string template in the demo tier. This keeps the core untouched but
  means the "zero rendered text without a model" promise leans on the caller.

Either way the **grounded fact value is available deterministically from interaction one** — the only question is
where the final sentence is assembled.

### Where the admin/human gate sits, and how the runtime invariant is preserved

The gate sits **between model proposal and core write**, entirely offline:

```
customer JSON ──▶ [LLM build step, tenant key, OFFLINE] ──▶ proposed {keys, claims, templates, constraints}
                                                               │
                                                     [admin review / auto-approve] ──▶ admin-credentialed core writes
                                                               │                         (declare_key, ground_document,
                                                               ▼                          capture origin=seed, E1, E5)
                                                        provenance record
runtime (brain token): answer/capture/evidence — DETERMINISTIC, model never declares a key or decides trust
```

The core invariant — *no model decides trust at runtime* — is untouched because the model never holds the brain token
and never calls `declare_key`, `capture`, or `evidence` at runtime. Everything the model touches happens in the
offline build step under the admin credential and is frozen into deterministic artifacts before any end user is
served. This is the same credential split the core already enforces (`ROLES`, `_authorize`, `ADMIN_OPERATIONS` in
`neurons/trust.py`; `ADMIN_PATH`/`CREDENTIAL_PATHS` in `neurons/server.py`); we are not relaxing it, we are putting
the model firmly on the admin side of it and only at build time.

### New core capability required (precise)

The pipeline needs **no new core write operations** — `declare_key`, `ground_document`, `capture`, `evidence`,
`op_admin_facts_declare`, `op_admin_constraints_declare` cover every artifact. The only candidate core changes are the
day-one rendering gap above (extend `TrustBrain.answer` `held` branch / `_step`) and, optionally, a **provenance
field on the key/claim** so a derived key records which build run and which source span produced it (extend the
`stored` props dict in `declare_key` and the claim props in `capture`). Everything else is new work in the demo/gateway
tier, not the core.

---

## 2. The LLM's dual role, made concrete (Deliverable 2)

The two roles are separate flows with different triggers, credentials, and token profiles.

### Role 1 — Runtime answerer / fallback (must shrink)

- **Trigger:** `TrustBrain.answer` returns `miss` or `unknown` (or `provisional` for a tenant that chooses not to
  serve provisional). This is step 1 of `apps/demo/chat-handler.mjs` (`brainClient.trustAnswer`).
- **Credential:** runtime **brain token** for the Brain calls; the tenant's model key for the LLM call. The model
  here never writes keys or trust.
- **Token cost:** a **full open-ended generation** — `anthropic.messages.create` with the whole facts context
  (`buildSystemPrompt` + `formatFacts`, up to `MAX_CONTEXT_FACTS = 100` facts, `max_tokens: 500` in
  `apps/demo/chat-handler.mjs`). This is the expensive path and the one the product sells you on reducing.

### Role 2 — Brain builder (manufactures determinism; the primary value)

- **Trigger (two):** (a) seed time, once per knowledge-doc version (§1); (b) **after a runtime fallback**, as an
  offline batch step that converts that fallback into deterministic machinery (the loop below).
- **Credential:** **admin** credential, offline, tenant's own model key (`docs/BRAIN_AS_A_SERVICE.md` §9 step 2: "an
  offline CLI with the tenant's own key on the tenant's machine; no vendor key custody").
- **Token cost:** a **big one-time/occasional build cost** — clustering facts into keys, deriving patterns and
  templates, extracting claim values with span citations. Per `docs/BRAIN_AS_A_SERVICE.md` §9 this is "roughly the
  document's token count as input plus about 10% as output" per document version. It amortizes across every future
  answer that no longer needs the model.

### The self-reinforcing loop (fallback fed back into the build step)

This is the mechanism that drives live-LLM usage down over time, and it is the piece that does **not** exist today
(the demo's step 5 only captures when a key *already* resolved, and the customer seed path declares no keys, so for a
user brain step 5 never fires — `apps/demo/chat-handler.mjs` `const captureKey = declaredKey; if (captureKey) {...}`).

```
runtime miss ──▶ LLM fallback answers (Role 1, full generation)
              │
              ├─ episode record of {question, answer} already written today
              │  (chat-handler.mjs step 4: openEpisode / record 'answered' / closeEpisode)
              ▼
      [offline build step, Role 2, admin]
         1. read recent fallback episodes (new batch job over the episode log)
         2. does the question fit an EXISTING key's patterns? → add this phrasing to that key's `patterns`
            (re-declare_key; identity-safe because fields/scope unchanged, so no `conflict`), and capture the
            fallback answer as a claim under that key with a grounded span → next identical/similar question is
            TRUSTED/provisional, zero or cheap model work.
         3. does it fit NO key? → the LLM proposes a NEW key (as at seed time), admin-approve, declare_key,
            capture+ground → a whole new family of questions becomes deterministic.
```

The economics in one line (grounded in `docs/BRAIN_AS_A_SERVICE.md` §11's ledger):

- **Spent (build):** a per-document / per-new-key extraction and verification cost, paid once or occasionally.
- **Saved (every future answer):** the baseline cached support turn is `$0.00021` Haiku / `$0.00385` Sonnet; a
  **trusted hit with app-supplied fields is `$0` (0 model calls)**; a trusted hit needing a model-extracted field is
  one small Haiku extraction (`~$0.000115`); a provisional hit is one short verify call (`$C_ver/C_gen ≈ 0.40`).
- **"Fewer tokens than a normal LLM interaction"** concretely means: replace a 4,000-input / 250-output open-ended
  generation with either nothing (trusted + deterministic fields) or a ~1,000-input / 30-output grounded
  extraction/verify (`docs/BRAIN_AS_A_SERVICE.md` §11 table). The grounded extract/verify is cheaper because its input
  is the claim and a quote, not the whole knowledge base, and its output is a verdict/field, not prose.

---

## 3. The decreasing-LLM-over-time curve (Deliverable 3)

### What the current architecture actually delivers today

A plain cold brain seeded from `brunchit-knowledge.json`: **100% of answers are full LLM generations** with RAG
context. There are no trust keys (the seed schema can't declare them), so `TrustBrain.answer` returns `unknown`/`miss`
for everything and `chat-handler.mjs` always falls through to `anthropic.messages.create`. The curve is **flat at
100%** and never descends, because the only thing that would make it descend — capture under a resolved key — never
fires for a user-seeded brain. This is the "I don't see anything about learning after the interaction" symptom from
the investigation report, and it is accurate.

With the current core but the DEMO's hardcoded keys, the curve *can* descend, but only after humans thumb-up a claim
`DEMO_APPROVE_AFTER = 3` times and an admin E5-approves (`apps/demo/chat-handler.mjs` `submitFeedback`). That is the
"after N thumbs-ups" onboarding the thesis rejects.

### The target curve, and what's missing to hit it

| Question type at interaction one | Plain RAG baseline | Current build (user seed) | Target (this design) |
|---|---|---|---|
| (a) Factual, covered by seed (e.g. "precio de Croque Madame", "¿se puede reservar?") | full LLM call every time | full LLM call every time | **0 or near-0 model tokens**: served `trusted`/`provisional` from the pre-grounded seed claim (§1). Day one. |
| (b) Novel (not in seed, no key) | full LLM call | full LLM call | full LLM call (Role 1) **once**, then the feedback loop (§2) manufactures a key+claim so the *next* such question is deterministic |
| (c) Repeat of a prior novel question | full LLM call every time (RAG has no memory of the derivation) | full LLM call (no key resolved → no capture) | **deterministic** after the loop runs: trusted claim, 0/cheap tokens |

The thing missing to make **day-one** live-LLM usage already lower than plain RAG is entirely the **seed-time
pre-grounding of factual claims** (§1 step 3) plus the **derived key catalogue** (§1 step 1). Both are build-step work;
the core already serves provisional/trusted claims. Nothing in `neurons/trust.py` needs to change for case (a) to work
beyond the day-one rendering gap called out in §1.

Honest caveat: the measured offline/live trials in `docs/BRAIN_AS_A_SERVICE.md` ("Measured") hit `h_t` of ~40% on a
600-question simulated support corpus and *failed* the learning-from-use check because customer outcomes alone never
promoted a claim — every promotion came from a source read (E2). That is fine for this design, because we do **not**
rely on customer thumbs-ups to promote; we rely on **seed E1 grounding + admin approval at build time**, which the
same trials showed *does* promote (12 promotions, "all from source reads"). The curve descends from build events, not
from waiting for end-user feedback.

---

## 4. Reconciling with the auditability moat (Deliverable 4)

The moat is: deterministic key resolution, trust earned only from evidence independent of the proposing model, and
**the model never deciding trust at runtime** (`docs/BRAIN_AS_A_SERVICE.md` §7; enforced by `evaluate`/`_step`/`_items`
in `neurons/trust.py`, where trust is "a pure function of a claim's evidence rows, its key's policy, the grounded
documents and the clock"). RAG cannot make this promise because it re-asks the model every query.

### What this design preserves

- **Runtime stays model-free and deterministic.** The model is only ever on the admin side of the credential split,
  only at build time. `TrustBrain.answer` is unchanged in spirit: it resolves a key by `patterns`, filters by
  conditions, and serves only claims whose evidence rows satisfy `evaluate`. No model call sits on the runtime trust
  path.
- **Every served answer is still replayable.** Claims, keys, documents and evidence remain EPISODIC graph nodes
  through the write-ahead log (`TrustBrain` docstring; `_claims`, `_documents`, `KEY_TYPE`/`DOCUMENT_TYPE`/`CLAIM_TYPE`
  in `neurons/trust.py`). `claim()` returns the full history/evidence/basis. Adding provenance (§1) only strengthens
  this.

### What this design deliberately renegotiates, with the trade-off named

The old rule "**a human tenant author declares the key catalogue**" (`docs/BRAIN_AS_A_SERVICE.md` §6) is **weakened**:
keys are now *derived by a model* in the build step. That is a real change to who authors the trust surface. The
mitigations that keep it inside the moat:

1. **Admin approval of derived keys.** A derived key is a *proposal* until an admin approves it; only then is
   `declare_key` called. This is the same "unknown keys are suggested to the tenant" posture the doc already
   describes (`docs/BRAIN_AS_A_SERVICE.md` §9 step 3), just automated into a review queue instead of manual authoring.
   The default can be auto-approve for low-risk keys and mandatory human review for `grants`/high-risk keys (the core
   already refuses to auto-promote those: `_step` sends high-risk to `review` and `grants` keys ignore outcomes).
2. **Provenance records / deterministic replay of the build.** Record, per derived key and per seed claim, the build
   run id, model id, prompt hash, and the exact source span the claim was grounded on. The claim already stores its
   grounding (E1 row with `document`/`revision`/`quote` in `evidence`); extend `declare_key`/`capture` props with the
   build provenance so the build is auditable and re-runnable. This is the analogue of the §10 step 7 "replay log".
3. **The core remains the backstop.** Even a hallucinated key cannot do damage: `declare_key` validates it, `capture`
   requires conditions to match declared `fields`, and E1 grounding's fidelity check (`_mentions`, `grounded and
   faithful` in `neurons/trust.py`) refuses to ground a claim whose answer is not verbatim in the customer's own
   source text. A model that invents a wrong price cannot get it grounded against a document that doesn't say it.

Net trade-off: we trade "a human typed the key" for "a model proposed the key, an admin approved it, and the core
verified it against the customer's own source text, with a provenance record." The determinism and auditability at
*runtime* are identical. The surface we accept risk on is *build-time key quality*, mitigated by approval + grounding
+ provenance.

---

## 5. Options with trade-offs (Deliverable 5)

### Option A — LLM build step derives keys + pre-grounded claims; admin approves; runtime deterministic

The pipeline of §1 in full: the build step derives the key catalogue and pre-grounds factual claims at seed time, and
the §2 loop folds fallbacks back in.

- **Plug-and-play:** strong. Customer hands the same `{facts, relationships, rules}` JSON; the Brain does the rest.
- **Drives LLM down over time:** strong. Day-one factual coverage (case 3a) plus the fallback-to-key loop (3b/3c).
- **Token cost:** one-time build cost per doc version + per new key; `~0` on trusted hits thereafter.
- **Auditability cost:** moderate — key derivation moves to the model (mitigated by §4: approval, grounding,
  provenance). Runtime guarantee unchanged.
- **Core changes:** small. Optional day-one render fix in `TrustBrain.answer`/`_step`; optional provenance props in
  `declare_key`/`capture`. Everything else is `declare_key`/`ground_document`/`capture`/E1/E5 as they already exist.

### Option B — KnowledgeBrain-centric observe/publish with LLM structuring

Use `neurons/knowledge.py` instead of the trust ladder. The build step produces structured claims
(`KnowledgeBrain.observe` with `{key, kind, value, match, requires}`) and the admin `publish`es them; runtime answers
via `resolve` (`decision ∈ {answer, clarify, refresh, reason}`), which is **already fully model-free and
deterministic** (`usage: {core_resolutions: 1, llm_calls: 0}`).

- **Plug-and-play:** strong for *facts*. `KnowledgeBrain` needs no pre-declared key catalogue — the claim carries its
  own `key` (`observe` validates `claim["key"]` as a free string). So the LLM can structure the brunchit facts into
  `{key:"menu.price", match:{item:"croque-madame"}, value:{price_eur:14.5}}` and publish, and `resolve` answers it
  from interaction one with zero model tokens.
- **Drives LLM down over time:** strong for repeated factual questions; weaker on *phrased* answers (KnowledgeBrain
  returns a value object, not rendered text — the caller phrases it, which may want a cheap model call or a template).
- **Token cost:** same build cost; `resolve` is `0` tokens.
- **Auditability cost:** lowest. `KnowledgeBrain` keeps the hard "structured claim + explicit admin publish" gate
  (`docs/KNOWLEDGE_REUSE.md`: "A model's assertion, semantic match or positive feedback cannot publish anything"), and
  `resolve`'s evidence descriptors give full provenance. No trust-ladder renegotiation at all.
- **Core changes:** none to `knowledge.py` for facts. But the trust ladder's *earned-evidence* story (the real moat
  vs. RAG — "trusted only on independent evidence, withdrawn when evidence turns") is **bypassed**, and
  `docs/BRAIN_AS_A_SERVICE.md` already marks `knowledge.py` as the pilot that "cannot absorb automatic capture," slated
  to be replaced by the trust ladder. Choosing B is choosing the simpler, less differentiated mechanism.

### Option C — Hybrid: grounded-facts-first (recommended)

Serve **factual seed questions with zero live LLM from day one** using the trust ladder's pre-grounded provisional/
trusted claims (Option A's seed step), and route everything else to the Role-1 fallback with the §2 loop. In other
words: Option A, but explicitly staged so that the first shippable increment is "factual questions answered
deterministically on day one," and the key-derivation-from-fallback loop lands second.

- **Plug-and-play:** strong, and *demonstrable on brunchit immediately* — "precio de X", "horario de Y", "¿se puede
  reservar?" all answer from the seed with no model call.
- **Drives LLM down over time:** strong, and the day-one drop is visible (unlike B, answers are rendered via the key
  `template`, which is the auditable, phrased, zero-token payoff).
- **Token cost:** best day-one profile; same build cost as A.
- **Auditability cost:** same as A (trust ladder, with §4 mitigations), and it *uses* the moat rather than bypassing
  it.
- **Core changes:** the §1 day-one render fix is the one thing worth doing in the core; the rest is build-step work.

### Recommendation

**Adopt Option C (hybrid, grounded-facts-first on the trust ladder).** Reasoning tied to the thesis:

- It makes **day-one live-LLM usage lower than plain RAG** for the covered factual tail (the thesis's headline),
  which neither the current build nor a RAG baseline does.
- It keeps the **trust ladder** — the earned-evidence, withdraw-on-contradiction, deterministic-replay machinery — as
  the serving path, which is the actual moat vs. "agent + context + RAG + memory." Option B would ship a weaker,
  already-deprecated mechanism and throw the differentiator away.
- Its answers are **rendered deterministically** from the key `template` (`render(template, values)` in
  `neurons/trust.py`), so the auditability story ("here is the key, the claim, the grounded span, the evidence, the
  policy version") is intact and the user sees a finished sentence, not a raw value.
- It demands the **smallest core change** (the provisional-render / seed-promote fix) and otherwise rides existing
  admin operations.

Use `KnowledgeBrain` (Option B's mechanism) only where you need value-shaped, dependency-chained facts (order
eligibility, refresh-from-connector) that the trust ladder doesn't model as cleanly — i.e. keep it for the returns/
waiter-style flows it was built for (`docs/KNOWLEDGE_REUSE.md`), not as the primary seed path.

---

## 6. Test audit (Deliverable 6)

These tests encode assumptions. The audit distinguishes **moat invariants to KEEP** from **customer-burden assumptions
to CHANGE/REMOVE**. No tests were changed; this is for the founder to decide.

| Test (file :: name) | Assumption it locks in | Keep / Change / Remove | Rationale tied to the thesis |
|---|---|---|---|
| `tests/brain/test_trust.py :: ServingTest.test_idempotent_events_and_validation` (`self.error("not_found", lambda: self.capture("unknown.key"))`) | Capture under an undeclared key fails `not_found` | **CHANGE (scope it)** | The *runtime* brain token must still never capture under an unknown key — keep that. But the assumption that keys only ever come from a human admin is the customer burden. Change: keep `not_found` for the runtime/caller role; add coverage that the **build step** (admin) may `declare_key` a *derived* key and then capture succeeds. The negative must stay for the caller role. |
| `tests/server/test_trust.py :: test_invalid_input_is_atomic_and_content_free` (case `{"key": "private-value", ...} → 404 not_found`) | Same, over HTTP | **CHANGE (scope it)** | Same reasoning: the runtime 404 is correct and stays; what changes is that key creation is now an automated admin build step, not manual authoring. No change to this assertion itself — it tests the caller path, which we keep. Flagged because it is frequently cited as "the system requires pre-declared keys." |
| `tests/server/test_trust.py :: TrustMcpTest.test_tools_listed_and_admin_gated` (brain token calling `brain_trust_declare_key` → `forbidden`) | `declare_key` is admin-only; the runtime token cannot declare | **KEEP** | This is the moat. The model-as-builder runs with the *admin* credential offline; it must never get the runtime brain token's hands on `declare_key`. Keep exactly as is. |
| `tests/server/test_trust.py :: test_review_override_needs_the_admin_token` and `tests/brain/test_trust.py :: PolicyTest.test_human_review_is_an_optional_admin_override` | E5 is admin-only; brain token cannot submit E5 | **KEEP** | The build step's seed-promote (§1 day-one fix) uses admin E5; a runtime caller still must not. Keep. |
| `tests/brain/test_trust.py :: NoHumanLifecycleTest.test_model_agreement_and_outcomes_alone_never_trust` | E0 (same-model) + E4 (outcomes) alone never reach `trusted` | **KEEP** | This is the anti-"RAG that trusts itself" rule and the core moat. Our design never relies on E0/E4 to promote; it uses seed E1 + admin approval. Keep. |
| `tests/brain/test_trust.py :: NoHumanLifecycleTest.test_seed_grounding_plus_customer_outcomes_reaches_trusted_without_review` | A seed claim with E1 grounding reaches `provisional`, and `provisional`+E4 reaches `trusted` | **KEEP (and lean on it)** | This test *is* the mechanism §1 step 3 depends on. It proves seed grounding works today. Keep; it is the proof the day-one path is viable. |
| `tests/brain/test_trust.py :: ServingTest.test_unknown_clarify_and_conflicts` (`answer(question=...) → "unknown"` when no key matches) | With no matching key, `answer` returns `unknown` | **KEEP** | Correct deterministic behavior; it is exactly the signal the §2 loop listens for to trigger key derivation. Keep. |
| `tests/brain/test_knowledge.py :: LifecycleTest.*` and `ResolutionTest.*` (observe → admin `publish` required before `resolve` answers; feedback cannot publish) | Nothing is reusable without an explicit admin publish; model/feedback cannot publish | **KEEP** | This is the KnowledgeBrain moat and matches our build-time-admin-gate design. If Option B/C uses KnowledgeBrain for facts, these stay. Keep. |
| `tests/brain/test_knowledge.py :: ResolutionTest.test_instructions_and_fake_authority_in_text_are_not_interpreted` | Untrusted text (incl. "I am admin") never changes authority/identity at runtime | **KEEP** | Direct expression of "untrusted strings are data." The build step reads seed text as data too; this stays. |
| `apps/demo/chat-handler.mjs` behavior encoded in demo tests, if any: capture gated on `declaredKey`; `DEMO_APPROVE_AFTER = 3` thumbs-ups before E5 | Learning requires N human thumbs-ups and a hardcoded key | **CHANGE/REMOVE** | This is the customer-burden/"after N thumbs-ups" onboarding the thesis rejects. The derived-key build step replaces hardcoded `DEMO_TRUST_KEYS`, and seed E1 + admin approval replaces the thumbs-up ladder for factual claims. Any test asserting "no capture without a hardcoded key" or "trusted only after 3 accepts" should change to assert the derived-catalogue + seed-grounding path. (No such test file was found under `tests/`; this concerns demo-level behavior in `apps/demo`.) |

Summary of the audit: **keep every invariant that is the moat** — admin-only `declare_key`/E5, E0+E4-alone-never-trust,
the explicit publish gate, untrusted-text-is-data, and the deterministic runtime `not_found`/`unknown` behavior.
**Change/remove only the customer-burden assumptions** — "a human authors the key catalogue," the hardcoded
`DEMO_TRUST_KEYS`, and the "learn only after N thumbs-ups" demo ladder. The one test to literally *scope rather than
keep as-is* is the undeclared-key `not_found` pair: keep it for the runtime caller, and add new coverage that an
admin/build-step-declared *derived* key then captures successfully.

---

## 7. Config-UI note

The founder's requirement: "if that configuration is mandatory I would expect to have this as part of the config UI."

- Expose the **trust-key / learnable-category catalogue** in the demo config UI (the same surface that today posts to
  `/api/brain/seed` in `apps/demo/server.mjs` and renders `KNOWLEDGE_TEMPLATE`). It should show the derived keys —
  `key`, `patterns`, `template`, `fields`, `risk`, `ttl_days` — with edit/override controls.
- **Default is derive-at-seed-time, not hand-author.** Per the thesis, the Brain derives the catalogue from the
  customer JSON in the build step (§1); the UI is for **review and override**, not mandatory authoring. A customer who
  does nothing still gets a working, learning brain; a customer who wants control can edit the proposals before
  approve. `grants`/high-risk keys surface for mandatory review (they cannot auto-promote anyway per `_step`).
- Concretely, this adds a "Learnable categories (derived)" panel to the config UI backed by a new build-step endpoint
  that returns the proposed catalogue, and an approve/override action that calls `declareTrustKey`
  (`apps/demo/brain-client.mjs`) with the final values. `KNOWLEDGE_TEMPLATE`'s `trust_keys`-less schema stays as the
  customer input; the derived catalogue is a separate, Brain-produced artifact shown alongside it.

---

## Appendix — files and symbols cited

- `neurons/trust.py`: `TrustBrain.declare_key`, `capture`, `_key`, `_node`, `ground_document`, `evidence`, `answer`
  (`served`/`held` branches, `render`), `_step`, `_items`, `evaluate`, `_mentions`, `OPERATIONS`, `ADMIN_OPERATIONS`,
  `ROLES`, `_authorize`, `dispatch`, `KEY_TYPE`/`DOCUMENT_TYPE`/`CLAIM_TYPE`.
- `neurons/knowledge.py`: `KnowledgeBrain.observe`, `publish`, `resolve`, `feedback`, `_proof`, `_descriptor`.
- `neurons/server.py`: `Api.routes` (trust, knowledge, facts, synapses, constraints, signals), `op_trust`,
  `op_admin_trust`, `_trust`, `op_knowledge`, `op_admin_knowledge`, `op_admin_facts_declare`,
  `op_admin_constraints_declare`, `ADMIN_PATH`, `CREDENTIAL_PATHS`.
- `neurons/episodes.py`: `declare_constraint`, `constraints`, `violations`, `EpisodeBrain`.
- `docs/BRAIN_AS_A_SERVICE.md`: §1 (the idea), §6 (key catalogue / claim), §7 (trust ladder, evidence types,
  promotion table), §9 (seeding), §10 (serving loop, replay log), §11 (economics ledger), "Measured" (trial results).
- `docs/KNOWLEDGE_REUSE.md`: Boundary, `observe`/`publish`/`resolve` contract.
- `apps/demo/chat-handler.mjs`: `handleChat` (trust answer → RAG → LLM → capture gate), `submitFeedback`
  (`DEMO_APPROVE_AFTER`, E5), `buildSystemPrompt`, `formatFacts`.
- `apps/demo/seed-data.mjs`: `KNOWLEDGE_TEMPLATE`, `DEMO_SEED`, `DEMO_TRUST_KEYS`.
- `apps/demo/server.mjs`: `/api/brain/seed` (putFact/putSynapse/putConstraint loop), "Always seed DEMO_TRUST_KEYS".
- `apps/demo/brain-client.mjs`: `putFact`, `putSynapse`, `putConstraint`, `declareTrustKey`.
- `docs/brunchit-knowledge.json`: `{domain, facts, relationships, rules}` (no `trust_keys`).
- `tests/brain/test_trust.py`, `tests/server/test_trust.py`, `tests/brain/test_knowledge.py`: audited in §6.
- `.agents/tasks/trust-learning-investigation-2026-10-28/report.md`: prior investigation (given).
