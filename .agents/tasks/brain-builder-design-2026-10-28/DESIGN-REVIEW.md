# Brain Builder — Design Review

Reviewer: design-review subagent (fresh read, no authoring context).
Scope: `/.agents/tasks/brain-builder-design-2026-10-28/DESIGN.md`, judged against the founder's "Brain progressively replaces the LLM / plug-and-play / LLM-as-Brain-builder / auditability moat" thesis and spot-checked against the live codebase.
Method: read the full design, then verified the load-bearing claims against `neurons/trust.py`, `neurons/knowledge.py`, `neurons/server.py`, `apps/demo/chat-handler.mjs`, `apps/demo/seed-data.mjs`, `apps/demo/brain-client.mjs`, `apps/demo/server.mjs`, `docs/brunchit-knowledge.json`, and the cited tests.

---

## Verdict: CHANGES_REQUESTED

HIGH findings: 2. MEDIUM findings: 4. (Any count > 0 of HIGH+MEDIUM ⇒ CHANGES_REQUESTED.)

The design is strong on structure and on the moat: it delivers all six required sections plus the config-UI note, it correctly identifies the two real thesis-blockers (admin-declared keys + a seed schema that produces no trust machinery), its citations are overwhelmingly accurate, and it keeps "no model decides trust at runtime" intact by putting the model on the admin side at build time only. It genuinely serves the thesis rather than re-describing RAG+memory.

It is **not yet actionable as-is** because of one real feasibility gap that undermines the headline promise (day-one deterministic answers for parameterized keys with no runtime field extraction specified) and one honest-but-unresolved core decision (the provisional-render "day-one gap" is left as "pick one" rather than decided). Both are fixable with a focused revision, not a rewrite.

---

## Findings

### 1. [HIGH] Day-one deterministic answer for parameterized keys has an unspecified runtime field-extraction step — the headline promise is not wired end to end

Where: §1 "derivation step" (the `menu.price` / `fields:["item"]` example) and §3 table case (a) ("precio de Croque Madame → 0 or near-0 model tokens, day one").

Problem: `TrustBrain.answer` resolves a key by matching the question phrase to `patterns`, but then it requires the key's declared `fields` to arrive as `context`:
```python
missing = [field for field in spec["fields"] if context.get(field) in (None, "")]
if missing:
    return self._result("clarify", key, missing=missing)
```
A `menu.price` key with `fields:["item"]` therefore returns `clarify` (not `trusted`/`provisional`) unless the caller supplies `context={"item": "croque-madame"}`. Today `apps/demo/chat-handler.mjs` calls `brainClient.trustAnswer({ subject, question })` with **no context at all**, so every parameterized key would clarify, not answer. The design never specifies how the free-text question "precio de Croque Madame" becomes `context.item = "croque-madame"` deterministically. If that extraction needs the LLM at runtime, the "0 model tokens day one" claim for case (a) is false; if it is a deterministic matcher, it has to be designed and is non-trivial (synonyms, accents, Spanish/English).

Concrete fix: either (a) commit to zero-field keys for the day-one factual tail (one key per concrete answer, `fields: []`, the item folded into `patterns` — e.g. key `menu.price.croque-madame` with patterns `["cuanto cuesta croque madame", "precio de croque madame", ...]`), which the trust path serves with no context and no model; or (b) specify a deterministic runtime field extractor (declared per key: an alias/regex table the build step emits alongside `patterns`, resolved in the demo tier with zero model tokens) and add it to the chat-handler flow as an explicit step between `trustAnswer` and the fallback. Pick one and write it into §1 and §3. Until then the day-one curve in §3 is aspirational for any key with `fields`.

### 2. [HIGH] The core "day-one render gap" is identified but left undecided, and one of the two proposed fixes contradicts the recommendation

Where: §1 "The day-one gap, named honestly" and §5 recommendation.

Problem: The design correctly verifies that the `held` (provisional) branch of `TrustBrain.answer` returns `text=None` (confirmed: `test_model_agreement_and_outcomes_alone_never_trust` asserts `("provisional", claim, None)`), while only the `served` (trusted) branch renders `render(spec["template"], values)`. So a day-one seed claim that reaches *provisional* yields a value but no rendered sentence. The design offers two options ("teach the provisional branch to render" OR "admin E5-approve seed+E1 to reach trusted at build time") and defers with "pick one; see §5." But §5's recommendation only says "the §1 day-one render fix is the one thing worth doing in the core" without choosing which fix — and the two are materially different:
- Rendering in the provisional branch changes serving semantics for *every* provisional claim (not just seed), which may surface unverified claims as finished sentences — a moat-relevant change the §4 reconciliation does not analyze.
- The E5-at-build-time path keeps provisional serving unchanged and promotes seed claims to `trusted` (which already renders). This is the moat-safe choice and is already proven viable: `test_seed_grounding_plus_customer_outcomes_reaches_trusted_without_review` shows E1 → provisional and the key reaches `trusted` with basis `E1+E4`; the design's admin-E5 variant is a legitimate independent item for low-risk keys.

A founder cannot implement an undecided core change, and the "render provisional" option has an un-analyzed moat cost.

Concrete fix: Decide for the E5/trusted-at-build-time path (admin submits seed E1 **and** admin E5-approve in the build step so the claim is `trusted` before any user is served, rendered via the existing `served` branch — no core change to `answer` at all). State explicitly that the "render the provisional branch" option is rejected because it would serve unverified claims as finished text. If any `TrustBrain` change remains, name the exact function and the before/after behavior. Note: verify E5 alone promotes a low-risk key to trusted at build time, or that E1+E5 does — the policy table in `_items`/`_step` admits E5 for all risk levels, so an admin E1+E5 seed claim should reach trusted immediately; add that assertion to §1 rather than leaving it implied.

### 3. [MEDIUM] "New wiring" claim for `trustCapture` / `adminTrustEvidence` is inaccurate — only `groundDocument` is actually missing

Where: §1 table, "Pre-grounded claims" row: "New `brainClient.trustCapture`/`groundDocument`/`adminTrustEvidence` wiring at seed time."

Problem: Verified against `apps/demo/brain-client.mjs`: `trustCapture` (line ~148) and `adminTrustEvidence` (line ~177) already exist and are already used by `chat-handler.mjs`. Only `groundDocument` is genuinely absent. Presenting all three as new work overstates the build and muddies the precise "what new capability is needed" answer the deliverable asks for.

Concrete fix: Correct the row to: "New `brainClient.groundDocument` wrapper only (route `POST /admin/trust/documents` exists; `brain-client.mjs` has `trustCapture` and `adminTrustEvidence` already, used today by `chat-handler.mjs`). Build-step work is the orchestration that calls them in the seed sequence, not new client methods beyond `groundDocument`."

### 4. [MEDIUM] The seed-claim promotion story omits the E1 fidelity precondition that can silently block grounding of real seed facts

Where: §1 step 3 and §4 mitigation 3.

Problem: The design leans on E1 grounding making seed claims provisional/trusted, and §4 correctly notes `evidence(... "E1")` runs a fidelity check (`_mentions`, `grounded and faithful`). But it understates how strict that check is, and that strictness directly threatens the plug-and-play promise. In `TrustBrain.evidence` the E1 path requires: the quote is literally a substring of the grounded document (`quote in document["text"]`, min 8 chars), AND every condition value AND the answer are each `_mentions`-present in the quote as whole-value tokens (numbers matched by the `NUMBER` regex, phrases by word-boundary). For the brunchit seed, "Croque Madame costs 14.50" only grounds if the answer value the build step extracts (e.g. `14.5` vs `14,50` vs `"14.50 €"`) matches a NUMBER token in the customer's own text verbatim after `_norm`. European decimal commas, currency symbols, and answers phrased as prose (the `faq-reservas` answer is a paragraph, not a value) will frequently fail fidelity and never reach provisional — so those facts fall back to the LLM on day one, contradicting §3 case (a).

Concrete fix: In §1 step 3, specify the build step's extraction contract so it passes fidelity: the extracted `answer` must be the exact numeric/string token as it appears in the source (the build step normalizes `14,50` → emits the answer that `_mentions`/`NUMBER` will match, and grounds the precise sentence as the quote). Call out explicitly which brunchit facts are groundable as values (prices, hours) versus which are prose-only (the reservations paragraph) and route prose-only facts to a different treatment (e.g. a zero-field key whose `answer` is the whole sentence and whose quote is that same sentence — fidelity then passes because the answer phrase is verbatim in the quote). Add this as a named precondition, not an assumption.

### 5. [MEDIUM] §2 self-reinforcing loop proposes re-`declare_key` to add patterns but does not reconcile with the redeclaration conflict rule it relies on

Where: §2 loop step 2: "add this phrasing to that key's `patterns` (re-declare_key; identity-safe because fields/scope unchanged, so no `conflict`)."

Problem: The claim is half-right and needs the exact rule stated. `declare_key` only raises `conflict` on redeclaration when `(fields, scope)` change *and claims already exist* for the key:
```python
if (current["fields"], current["scope"]) != (spec["fields"], spec["scope"]) and self._claims(key):
    _fail("conflict")
```
Changing only `patterns` is safe (it bumps `revision`, re-sorts/caps patterns at 64). But the design does not mention the **64-pattern cap** (`len(patterns) > 64 → _fail`) nor that patterns are de-duplicated and `_phrase`-normalized, so an unbounded feedback loop that keeps appending phrasings will eventually hit the cap and the re-declare will fail. It also does not say the re-declare must resend the *full* pattern set (the core replaces, not merges, `patterns`), so the build step must read the current key and union.

Concrete fix: In §2 step 2 state: "re-declare the key with the **union** of existing + new patterns (the core replaces the pattern set, it does not merge), staying within `MAX` 64 patterns; when the cap is reached, derive a new sibling key rather than appending. Pattern-only redeclaration never conflicts (`fields`/`scope` unchanged)." Cite the 64 cap and the replace-not-merge behavior from `declare_key`.

### 6. [MEDIUM] §2 loop reads "recent fallback episodes" via a batch job over the episode log that does not exist and is not specified as a new capability

Where: §2 loop step 1 ("read recent fallback episodes (new batch job over the episode log)").

Problem: The design elsewhere is scrupulous about naming the exact core call for each action, but here it introduces "a batch job over the episode log" without pointing at any read API. The chat-handler writes episodes via `openEpisode`/`record('answered')`/`closeEpisode`, but the design does not identify how the offline build step **enumerates** past support episodes (is there a list/query route for closed episodes with their `answered` records? by `usecase:support-demo`?). This is exactly the "proposes a new core capability without pointing at the exact function/route" gap the review is asked to catch. Without a specified read path, the loop (the mechanism that drives the LLM curve down over time, the thesis's core promise) is not implementable.

Concrete fix: Name the read path. Either cite an existing episode-listing route/method in `neurons/episodes.py`/`neurons/server.py` that returns closed episodes and their records, or declare a **new core read capability** explicitly (e.g. `GET /v1/brains/<name>/admin/episodes?usecase=...&since=...` returning closed episodes with `answered` records) with the same precision used for the write path in §1. If the episode records are not queryable today, that is a required new capability and must appear in the "new core capability" summary, which currently says "no new core write operations" and is silent on reads.

### 7. [NIT] Route-op citation string for admin trust is slightly off

Where: §0 point 1: `("POST", A + r"/trust/(keys|documents|evidence)", "admin.trust")`.

Problem: The `admin/trust` routes exist and are admin-gated (verified in `neurons/server.py` docstring and `op_admin_trust`), but the op-name token and exact tuple shape in the design are paraphrased rather than copied (the routes table uses dotted op names like `"admin.facts.declare"`; the admin-trust entry maps to `op_admin_trust`). Harmless, but the deliverable asks for plausibly-exact citations.

Concrete fix: Quote the route from `Api.routes` verbatim or cite it as "the admin-trust route mapped to `op_admin_trust`, admin-token only (`neurons/server.py`)."

### 8. [NIT] §3 "flat at 100%" is correct for the user-seed path but the DEMO path caveat could state the measured number

Where: §3 "what the current architecture actually delivers."

Problem: The claim that a user-seeded brain is flat at 100% LLM is correct and well-grounded (no `trust_keys` in `brunchit-knowledge.json`; `chat-handler.mjs` only captures when `declaredKey` is set, which never happens for user seeds). Minor: the honest-caveat paragraph cites the `h_t ≈ 40%` trial without noting that figure is for the DEMO/simulated corpus, which could be misread as the brunchit brain's rate.

Concrete fix: Add one clause: "(that 40% is the simulated 600-question trial in `docs/BRAIN_AS_A_SERVICE.md`, not the brunchit brain, which is flat at 100% today)."

---

## Verified assumptions (checked against source)

- **Admin-only key declaration is real and is the thesis-blocker.** `ADMIN_OPERATIONS = ("keys", "documents", "evidence")` and `ROLES["admin"]`; the brain token's role is `"caller"` which lacks `keys`; `_authorize` raises `forbidden`. `TrustBrain.capture` → `_key` → `_node` raises `not_found` for an undeclared key. (`neurons/trust.py`) ✓
- **The customer seed schema produces no trust machinery.** `KNOWLEDGE_TEMPLATE` and `docs/brunchit-knowledge.json` expose only `{domain, facts, relationships, rules}`; no `trust_keys`. (`apps/demo/seed-data.mjs`, `docs/brunchit-knowledge.json`) ✓
- **The demo injects keys behind the user's back.** `apps/demo/server.mjs` has the verbatim comment "Always seed DEMO_TRUST_KEYS regardless of mode" and loops `declareTrustKey` over `DEMO_TRUST_KEYS`. (`apps/demo/server.mjs`) ✓
- **For a user-seeded brain, capture never fires.** `chat-handler.mjs` `const captureKey = declaredKey; if (captureKey) {...}` — with no declared keys, `trustResult.key` is null, so step 5 never captures. ✓
- **`DEMO_TRUST_KEYS` are `risk:high`** (§6 claim). Confirmed: both `support.refund` and `support.upgrade` are `risk: 'high'`. (`apps/demo/seed-data.mjs`) ✓
- **Seed E1 grounding reaches provisional on a low-risk key, and provisional serves without rendered text.** `test_seed_grounding_plus_customer_outcomes_reaches_trusted_without_review` (E1 → provisional → trusted `E1+E4`) and `test_model_agreement_and_outcomes_alone_never_trust` (provisional served with `text=None`). (`tests/brain/test_trust.py`) ✓
- **`held` branch serves provisional only for non-grants keys; `served` branch renders `render(template, values)`.** Confirmed in `TrustBrain.answer`. ✓
- **`declare_key` validates fields≤16, risk∈RISKS, template placeholders ⊆ fields∪{answer}, patterns capped at 64, ttl∈(0,365], constraints declared first.** All present in `declare_key`. ✓
- **`origin="seed"` is a valid capture origin.** `ORIGINS = ("model", "seed", "connector")`. ✓
- **All cited tests exist** with the stated names: `test_tools_listed_and_admin_gated`, `test_review_override_needs_the_admin_token`, `test_invalid_input_is_atomic_and_content_free` (`tests/server/test_trust.py`); `test_seed_grounding_...`, `test_model_agreement_and_outcomes_alone_never_trust`, `test_human_review_is_an_optional_admin_override`, `test_unknown_clarify_and_conflicts`, `test_idempotent_events_and_validation` (`tests/brain/test_trust.py`). ✓
- **`KnowledgeBrain.observe/publish/resolve` exist and `resolve` reports `usage: {core_resolutions: 1, llm_calls: 0}`** (Option B claim). (`neurons/knowledge.py`) ✓
- **Server ops exist:** `op_admin_trust`, `op_admin_facts_declare`, `op_admin_constraints_declare`, `op_knowledge`/`op_admin_knowledge`, `ADMIN_PATH`, `CREDENTIAL_PATHS`. (`neurons/server.py`) ✓
- **The brunchit `faq-reservas` fact matches the design's walk-in/reservations derivation example** (prose answer about walk-in, no-reservation). (`docs/brunchit-knowledge.json`) ✓
- **E5 is admin-only** (`evidence(..., kind="E5")` requires `admin`; `ROLES["caller"]` lacks E5). ✓

## Unverified / wrong assumptions

- **WRONG (Finding 3):** `brainClient.trustCapture` and `adminTrustEvidence` are described as "new wiring" but both already exist in `apps/demo/brain-client.mjs`. Only `groundDocument` is missing.
- **UNVERIFIED (Finding 1):** The claim that free-text questions produce deterministic `context` for parameterized keys (so case (a) answers with 0 model tokens day one) is not backed by any field-extraction mechanism in the design or the code; `answer` returns `clarify` without it.
- **UNVERIFIED (Finding 6):** "a batch job over the episode log" assumes an episode read/enumeration path that the design never cites and I could not confirm exists as an admin-reachable route.
- **UNDERSTATED (Finding 4):** The E1 fidelity check's strictness (verbatim substring quote + `_mentions` whole-value match of answer and every condition) is real; whether real brunchit facts (decimal-comma prices, prose answers) pass it is not demonstrated and is likely to fail for several without a specified extraction/grounding contract.
- **UNDECIDED (Finding 2):** Which of the two day-one-render fixes is adopted, and the moat cost of the "render provisional" option, is not resolved.
- **NOT RE-DERIVED (acceptable):** The prior investigation report's conclusions and the `docs/BRAIN_AS_A_SERVICE.md` "Measured" trial numbers were taken as given per instructions; I did not re-run trials.

---

## Does it serve the thesis?

Yes, directionally. The design's spine — model as offline admin-credentialed Brain-builder that manufactures deterministic keys/claims, runtime stays model-free, LLM usage descends from build events rather than from waiting on end-user thumbs-ups — is exactly the differentiator the founder described and is not a conventional RAG+memory stack. The moat reconciliation (§4) is honest and names the real trade-off (human-authored key → model-proposed/admin-approved/core-verified key). Option C (grounded-facts-first on the trust ladder) is the right recommendation and is tied to the thesis rather than to convenience.

What must change before a founder can act on it: resolve Finding 1 (how parameterized keys get their fields at runtime without the LLM, or commit to zero-field keys for the day-one tail) and Finding 2 (decide the single core change for day-one rendering and reject the moat-risky alternative), then tighten Findings 3–6 so the build pipeline's exact new capabilities (only `groundDocument` client-side; a possibly-new episode read route; the E1 extraction/fidelity contract; the pattern-union/cap rule) are each pinned to a concrete call. These are a focused revision, not a redesign.
