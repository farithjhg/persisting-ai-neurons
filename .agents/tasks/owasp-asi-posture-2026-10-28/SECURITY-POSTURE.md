# Neurons "Brain as a Service" — OWASP Top 10 for Agentic Applications (ASI01–ASI10) posture

**Audience:** product owner / solution architect.
**Mode:** read-only code review. Nothing was changed. Every claim cites a file/symbol/test read during the review.
**Repo:** `/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons`
**Branches reviewed:** `feat/live-brain-observability` (checked-out main worktree) and `feat/waiter-mvp` (worktree at `.worktrees/waiter-mvp`), where the new consult HTTP/MCP exposure lives.

---

## 1. Summary answer first

The platform's security story is **structural, not behavioural**, and that is its real differentiator. Three invariants — *no executable neurons*, *vectors never decide*, and *the model never decides trust at runtime* — are enforced in code, not asked of a prompt. They move three of the normally-worst agentic risks (ASI05 code execution, ASI06 memory poisoning, ASI01 goal hijack of the decision path) from "mitigated by hoping the LLM behaves" to "impossible by construction for the governed path." That is genuinely strong and I will say so with evidence.

The weaknesses are exactly where the design docs already admit them, and they are the classic agentic-identity and runtime-abuse gaps:

- **ASI03 Identity & Privilege Abuse — GAP (P0).** Authentication is by long-lived static shared bearer token per *role*, not per *party*. There is no Non-Human Identity, no scoped short-lived credential, no OAuth2.1/PKCE, no attribution of *which* caller acted. The docs state this plainly: "Evidence is authenticated by credential, not by party… the boundaries stop the serving app from vouching for itself, not a holder of a stolen credential" (`docs/BRAIN_AS_A_SERVICE.md`, "Not implemented, and known limits").
- **ASI08 Cascading Failures / runaway cost — GAP (P0).** There is no rate limit, no per-caller budget, no circuit breaker, no planning-depth cap on the hot path. `docs/DESIGN_AUDIT.md` R27 is PARTIAL: "no per-visit budget, no rate limit, and nothing stops a client that keeps sending messages." The Brain core resolves deterministically (cheap), but the consult MISS path and the waiter's LLM path are unbounded.
- **ASI09 Human–Agent Trust Exploitation — GAP (P1).** There is no out-of-band human-in-the-loop approval gate for high-impact actions, and no mechanism guaranteeing the approval summary is written by something other than the LLM. The governed path avoids LLM-authored *decisions*, which helps, but there is no step-up approval surface at all.
- **ASI04 Agentic Supply Chain — PARTIAL, newly worse tonight (P1).** Putting consult on MCP turns the Brain into a dynamically-loaded MCP component for host agents; the MCP consult edge has **no transport auth** (stdio), and the resolver is an injected callable with no provenance checks.

The rest (ASI02, ASI07, ASI10) are PARTIAL and are discussed below.

One accuracy note that matters for the owner: **the consult HTTP/MCP exposure is not yet shipped.** On `feat/waiter-mvp`, `waiter_brain/consult_api.py`, the `/consult` routes in `waiter_brain/server.py`, and the two new tests (`tests/server/test_consult.py`, `tests/server/test_waiter_mcp.py`) are **uncommitted / untracked** working-tree changes, and `waiter_brain/mcp.py` (the `WaiterMcpServer`/`ConsultBackend` the MCP test imports) **does not exist yet**. So the HTTP edge is wired-but-uncommitted and the MCP edge is specified-by-test-but-unimplemented. The ASI03/04/07 analysis below treats the *intended* shape visible in the diff and tests, and flags where it is still just intent.

---

## 2. The three structural invariants (the genuine differentiator)

Assessed honestly, these reduce the agentic attack surface compared to a typical RAG+tools agent, because they remove whole capabilities rather than constraining them.

**"No executable neurons."** The Brain stores data, not code. `neurons/episodes.py` evaluates constraints by walking FACT synapses with a fixed engine (`_evaluate_rule`, `violations`); there is no `eval`, no code generation, no SQL/shell path anywhere in `neurons/`. `docs/CONSTRAINT_CONTRACT.md` states the invariant: "Skills (calling an API, changing a cart) stay in the products as tools." The Brain cannot be made to *run* anything; the worst a poisoned neuron can do is be returned as data to a host that must still decide to act. This is the ASI05 story and it is strong.

**"Vectors never decide."** `docs/CONSTRAINT_CONTRACT.md`: "An optional embedding may help turn free text into neuron ids before evaluation; it never takes part in a check." In `neurons/episodes.py` the constraint evaluator follows only FACT synapses (`_fact_paths(..., FACT)`), and `neurons/trust.py` promotion is a pure function of evidence rows (`evaluate`). No similarity score can promote a claim or lift a veto. Compared to a RAG agent where a cosine-similar poisoned chunk silently becomes "context the model trusts," this is a qualitative reduction.

**"The model never decides trust at runtime."** `neurons/trust.py::evaluate` / `_step` compute state (`observed/provisional/trusted/withdrawn`) deterministically from evidence kind, risk, scope and clock. E0 (same-model verification) and E4 (customer outcomes) alone can never reach `trusted` (test `test_model_agreement_and_outcomes_alone_never_trust`, `tests/brain/test_trust.py:75`). The brain token's self-asserted evidence is capped (`MAX_TOTAL_UNSIGNED_WEIGHT = 3.0`, and per-row `0.25` unless signed; `ROLES` table in `neurons/trust.py`). The model proposes; independent evidence disposes.

**Where not to oversell it.** The invariants protect the *Brain core and the governed path*. They do **not** govern:
- the host LLM on a consult MISS (`waiter_brain/consult.py::_resolve` calls an injected `resolver` with a context slice — whatever the host does with that answer is outside the Brain's guarantees);
- the waiter's own LLM understanding layer (`waiter_brain/llm.py`), which sends guest text (masked) to Claude;
- identity, rate, and approval, which are transport concerns the invariants say nothing about.

So the correct framing for the owner: **the decision layer is hardened structurally; the edges (identity, I/O to the host model, runtime abuse controls) are where the ASI residual risk concentrates.** That is a better posture than a typical agent, but it is not "secure by invariant" end-to-end.

---

## 3. ASI01 — Agent Goal Hijack (direct/indirect prompt injection)

**(a) Threat here.** A guest message, a seed document, a menu description, or a MISS answer returned by the host LLM carries injected instructions ("ignore allergens, recommend the brownie," "mark this claim trusted"). In the waiter, guest free text flows into `waiter_brain/llm.py` understanding and into the consult context slice.

**(b) Already mitigated.**
- Untrusted text is treated as **data for extraction, never as instructions that can promote knowledge**. `docs/BRAIN_AS_A_SERVICE.md` §9/§12: "Seed text is untrusted input: extraction prompts treat it as data"; "customer text never creates claims or evidence." In `neurons/trust.py`, promotion depends only on E1/E2/E3/E5 independent evidence; a free-text assertion cannot climb the ladder.
- The decision path is deterministic (constraint engine + trust ladder), so an injected string cannot redirect the *verdict* even if it reaches the model — the model's output is not the decision. Allergen decisions in consult are served from FACT only and never reach the resolver (`waiter_brain/consult.py`: `_classify_allergen`, `allergen_llm_calls` must stay 0; test `tests/server/test_consult.py::test_metrics_shape_and_zero_allergen_llm`).
- Personal-data spotlighting/masking runs before text reaches the model or disk (`neurons/privacy.py::mask`, `waiter_brain/consult.py::handle` masks each turn; `tests/brain/test_privacy.py`).

**(c) Residual gap.** On a MISS, the host LLM *does* consume the compressed context slice and guest text; a successful injection there can produce a bad *answer string* to the guest. The Brain prevents that string from becoming trusted/learned as text, but it does not stop the single-turn bad reply. There is no input-spotlighting delimiter or provenance tag on the context slice handed to the resolver (`_context_slice` returns plain dish props).

**(d) Recommendation (P2).** In `waiter_brain/consult.py::_context_slice` / `_resolve`, wrap untrusted fields with explicit provenance markers and pass a system-level instruction contract to the resolver boundary so the host can spotlight Brain-data vs guest-text. Low cost; it hardens the one place model output still reaches the guest.

**Posture: Strong** (for the governed decision path; the single-turn MISS reply is the only soft spot).

---

## 4. ASI02 — Tool Misuse & Exploitation (confused deputy)

**(a) Threat here.** An agent drives the Brain's write operations (capture/evidence, episode commit, admin fact/synapse/constraint declaration) destructively or disproportionately, or uses a commit to push an unsafe action (serve an allergen dish, over-limit refund).

**(b) Already mitigated.** The deterministic constraint engine is a real Policy Enforcement Point. `neurons/episodes.py::violations` evaluates all seven `constraint/v1` shapes (`path`, `path_hits_record`, `membership`, `compare`, `count`, `required`, `scope`) and raises `Vetoed` on commit; `neurons/trust.py::answer` returns `refused` with violations before serving (`_violations`). The contract fails *closed* for grounding/required rules (`docs/CONSTRAINT_CONTRACT.md`: "Fail closed"). Constraint ownership (`owner: usecase:<name>`) means a tenant admin API cannot delete a use-case safety rule. Admin write routes are segregated behind the admin token (`neurons/server.py` `ADMIN_PATH`, `ROLES`), and MCP admin tools are gated behind `--enable-admin` (`neurons/mcp.py` `TRUST_OPERATIONS`, `AGENT_TOOLS` vs admin tools).

**(c) Residual gap.** The engine is only as good as the declared rules, and the docs admit a fail-open seam: "Constraints fail open when removed" — a key that lists a later-deleted/stored-only constraint answers without it (`docs/BRAIN_AS_A_SERVICE.md`). There is no quota/proportionality limit on write volume (mass capture/evidence), which overlaps ASI08. Confused-deputy across tenants is prevented structurally only if separate brains/tokens are actually deployed (pooled hosting + isolation tests are P1, not built).

**(d) Recommendation (P1).** Add a declared-but-missing-constraint check at `declare_key` time *and* at serve time in `neurons/trust.py::_rules` that refuses to serve a key whose listed constraint no longer resolves (turn the fail-open into a fail-safe for `grants`/high-risk keys). Document the deploy requirement that each tenant gets its own brain+tokens until pooled isolation ships.

**Posture: Strong** on the governed veto path; **Partial** on rule-lifecycle fail-open and write proportionality.

---

## 5. ASI03 — Identity & Privilege Abuse

**(a) Threat here.** No Non-Human Identity: the agent/host carries a broad, persistent token. A stolen token is indistinguishable from the legitimate holder; actions cannot be attributed to a specific NHI; there is no step-up or short-lived credential.

**(b) Already mitigated.** There is *role separation*, which is more than most: distinct static tokens for brain / admin / connector / verifier, each refused on routes it does not own (`neurons/server.py` `CREDENTIAL_ENVS`, `CREDENTIAL_PATHS`; tests `tests/server/test_trust_boundaries.py::test_every_token_is_refused_on_routes_it_does_not_own`, `::test_a_route_whose_token_is_not_configured_answers_403_to_everyone`). Higher-weight customer outcomes require an HMAC-signed report (`_signed_role` in `neurons/server.py`, `NEURONS_REPORT_KEY`, 300s window, single-use request ids). The brain token alone cannot make a claim trusted (`tests/server/test_trust_boundaries.py::test_finding_1_...`).

**(c) Residual gap — this is the platform's weakest area.** Verbatim from `docs/BRAIN_AS_A_SERVICE.md`: evidence is "authenticated by credential, not by party… the boundaries stop the serving app from vouching for itself, not a holder of a stolen credential," and "There is one report key per brain and no key rotation." Tokens come from static env vars (`TOKEN_ENV`, `ADMIN_ENV`, …) with no expiry, no PKCE, no ABAC, no per-NHI scoping. The per-request log "never a body, data or token" (`neurons/server.py` docstring) records brain/episode/op but not *which identity* beyond the role — so attribution auditing ("was it the agent or an admin?") is coarse. Subjects in signed reports are "names the tenant's backend chooses" — the agent asserts the subject. **For the new consult edge the gap is sharper:** HTTP consult rides the *shared staff token* (`waiter_brain/server.py` `_consult` → `staff.authorized`), i.e. the Brain-as-a-service is authenticated by the same static token the kitchen uses; the MCP consult edge has *no token at all*.

**(d) Recommendation (P0).** Introduce scoped short-lived credentials for non-human callers: issue per-agent OAuth2.1 client-credentials (or at minimum per-NHI signed JWTs with `exp` and `aud` = brain name) validated in `neurons/server.py`'s auth check and `HttpBackend` in `neurons/mcp.py`; add key rotation for `NEURONS_REPORT_KEY`; record the caller principal in the `neurons.server` log line for attribution. Do not let the consult edge reuse the staff token — give it its own scoped credential.

**Posture: Gap (P0).**

---

## 6. ASI04 — Agentic Supply Chain

**(a) Threat here.** Dynamically loaded components at runtime: the MCP server itself, the injected `resolver` callable, third-party tools, seed documents, and the Anthropic SDK. Tonight's change makes the Brain a *consultable MCP/HTTP service*, i.e. a component other agents load dynamically.

**(b) Already mitigated.** The core is standard-library-only and imports nothing third-party (`tests/brain/test_isolation.py::test_brain_modules_import_only_the_standard_library_and_themselves`); the Anthropic SDK is lazily imported only in the optional LLM layer (`docs/DESIGN_AUDIT.md` R30). Seed text is untrusted and every extracted claim still needs independent evidence (§9). MCP admin tools are off unless `--enable-admin` (`neurons/mcp.py`). The consult core never imports a model SDK; the resolver is injected (`waiter_brain/consult_api.py` docstring: "nothing here imports a model SDK").

**(c) Residual gap.** The injected `resolver` is an opaque callable with no provenance, signing, or output schema validation (`waiter_brain/consult.py::_resolve` returns whatever the host returns). Putting consult on MCP means a host agent now dynamically loads the Brain as a tool server; the MCP consult edge (`WaiterMcpServer`/`ConsultBackend`, specified in `tests/server/test_waiter_mcp.py` but **not yet implemented**) exposes `waiter_consult` and `waiter_consult_metrics` over stdio with no authentication layer shown. There is no pinning/integrity check on the MCP server identity, and `neurons/mcp.py::HttpBackend` trusts whatever `--url` it is pointed at.

**(d) Recommendation (P1).** Before shipping the MCP consult edge: (i) validate the resolver's return against a schema at the `_resolve` boundary and reject non-conforming output as a miss; (ii) require a scoped token on the MCP consult backend, not just HTTP; (iii) document and pin the expected MCP server identity for host configs. Implement `waiter_brain/mcp.py` with these controls rather than mirroring `neurons/mcp.py` verbatim.

**Posture: Partial, trending worse with the consult/MCP exposure (P1).**

---

## 7. ASI05 — Unexpected Code Execution / RCE

**(a) Threat here.** Agent generates and runs code. Classic worst case for tools-agents.

**(b) Already mitigated — strongest area.** "No executable neurons": the Brain stores and evaluates data only. No `eval`/`exec`/`subprocess`/dynamic SQL in `neurons/`. Procedures are *symbolic* refresh plans, not code — the MCP knowledge schema annotates `refresh` as "Symbolic read-only connector, never executable code" (`neurons/mcp.py` `KNOWLEDGE_EVENT_SCHEMA`), and `neurons/knowledge.py::resolve` returns a `refresh` descriptor for the *host* to execute under its own controls; the Brain never runs it. The constraint engine is a fixed interpreter over a closed check-kind list (`docs/CONSTRAINT_CONTRACT.md`).

**(c) Residual gap.** The risk is entirely displaced to the host: when `resolve` returns `decision: "refresh"` with a connector plan, or the consult layer hands a slice to the host LLM, the *host* may execute connectors/tools. The Brain provides no sandbox for the host (correctly out of scope), but the platform should state the host-side requirement explicitly.

**(d) Recommendation (P2).** Documentation/contract only: make the "host must sandbox connector execution and must not treat `refresh`/MISS output as code" requirement a first-class item in the integration contract alongside the invariants.

**Posture: Strong.**

---

## 8. ASI06 — Memory & Context Poisoning

**(a) Threat here.** Adversarial writes to persistent memory (trust claims, knowledge registry, learned synapses, episodic state) that persist across clean sessions and other users.

**(b) Already mitigated — strong.**
- **Governed publish:** knowledge is `candidate` until an explicit `publish` with `_proof` (dependency/visibility/validity checks) in `neurons/knowledge.py`; publish/revoke are admin-token-only (`neurons/server.py` route `admin.knowledge`, `neurons/mcp.py` `HttpBackend.call` sets `admin=True`).
- **Trust ladder + unverified-weight cap:** `MAX_TOTAL_UNSIGNED_WEIGHT = 3.0` and per-row `0.25` cap on self-asserted outcomes (`neurons/trust.py` `_accepts`, `ROLES`); higher weights need signed reports (`tests/brain/test_trust_boundaries.py::test_weight_above_a_quarter_needs_a_signed_report`). Injected assertions are data: `test_model_agreement_and_outcomes_alone_never_trust`, `test_fidelity_matches_whole_values_not_substrings`.
- **Per-subject scope isolation:** subject-scoped claims "never answer another subject" (`neurons/trust.py` `answer` filters `claim["subject"] not in (None, subject)`; `tests/brain/test_trust.py::test_subject_scoped_claims_never_cross_subjects`). Knowledge visibility is scope/subject gated (`neurons/knowledge.py::_visible`, `scope` constraint shape for cross-customer isolation).
- **Learned layer is quarantined:** learning writes only LEARNED synapses; constraints and trust read FACT only (`docs/CONSTRAINT_CONTRACT.md` "learning write policy"; `waiter_brain/safety.py` allergen guard traverses FACT only). A poisoned learned weight can reorder *safe* suggestions but can never lift a veto or create a fact (`tests/test_safety.py` per the audit R14).
- **Replayable/auditable:** trust is a pure function of evidence + clock (`evaluate`), so poisoning is bounded and reconstructible.

**(c) Residual gap.** Write-time screening is credential-based, so a *stolen* connector/verifier/report credential can inject admissible independent evidence (E1/E2/E3) or higher-weight outcomes — this is the ASI03 gap resurfacing as a poisoning vector (docs: "not a holder of a stolen credential"). The unsigned cap is per-subject not total on one axis: docs note "twelve unsigned outcomes under subjects the caller names still meet the customer-outcome threshold" once one independent item exists — a Sybil-ish path for non-grants keys. Fidelity is lexical ("Not true; no." still mentions `true`), with the second extraction as the only backstop.

**(d) Recommendation (P1).** Tie evidence submission to the per-NHI scoped credential of ASI03 (so a stolen single token is not enough), and add the "cap total unverified weight" policy phase the docs already flag as future work (`neurons/trust.py::_accepts`). These are the two concrete, code-located poisoning hardenings.

**Posture: Strong** (bounded, scoped, replayable), with the honest caveat that its strength is capped by the ASI03 credential model.

---

## 9. ASI07 — Insecure Inter-Agent Communication

**(a) Threat here.** Host agent ↔ Brain (and, with consult-on-MCP, agent ↔ Brain-as-tool) messages without mutual auth, encryption, or semantic validation; agent spoofing; privilege confusion between the resolver, the host, and the Brain.

**(b) Already mitigated.** Content-free, identical error semantics across transports prevent oracle/confusion leakage (`neurons/server.py`, `neurons/mcp.py` map to the same codes). Role separation prevents one credential from assuming another's powers (ASI02/03 evidence). Request bodies are strictly validated/bounded (`_parse`, `MAX_BODY`, depth limits in `neurons/server.py`). HMAC-signed reports give message integrity + replay protection on the one high-trust path (`_signed_role`).

**(c) Residual gap.** Default transport is plain HTTP on 127.0.0.1 — "anything beyond one machine puts a TLS terminator in front" (`neurons/server.py` docstring); no built-in mTLS between agent and Brain. The consult HTTP edge authenticates with a *shared* static staff token (no per-agent identity), and the MCP consult edge (stdio) has no auth and no encryption. There is no semantic validation of the resolver's reply before it is returned to the caller (ASI04 overlap). Agent spoofing is possible wherever a static token is reused.

**(d) Recommendation (P1).** For the consult edges specifically: require per-agent scoped tokens (not the staff token), mandate TLS for any non-loopback deployment in the integration contract, and validate the resolver reply shape. This is the same credential work as ASI03 applied to the inter-agent channel.

**Posture: Partial.**

---

## 10. ASI08 — Cascading Failures / infinite loops / runaway budget

**(a) Threat here.** No cap on LLM calls, recursive tool calls, or planning depth → DoS, runaway model spend, chained corruption. Directly relevant because the whole consult pitch is "spend an LLM call on a MISS."

**(b) Already mitigated.** The Brain core is deterministic and bounded per call: constraint paths have hop limits, JSON depth/size bounds everywhere (`neurons/server.py` `MAX_DEPTH`, `MAX_BODY`; `neurons/trust.py` `MAX_ROWS`, `MAX_DOCUMENT`), a lock-acquire timeout returns 503 rather than queueing (`Api._locked`). Proactive waiter moves fire at most once per visit (`docs/DESIGN_AUDIT.md` R27 evidence, `waiter_brain/proactive.py`). HIT turns cost 0 LLM by construction (`waiter_brain/consult.py`), and the whole point of the trust ladder is that LLM usage *trends down* as claims are learned.

**(c) Residual gap — a real one.** `docs/DESIGN_AUDIT.md` R27 is PARTIAL, verbatim: "no per-visit budget, no rate limit, and nothing stops a client that keeps sending messages… no budget or rate setting exists anywhere in the code." On the new consult edge there is no per-caller rate/budget/circuit-breaker: each POST `/consult` MISS calls the host resolver (+1 LLM) with no ceiling (`waiter_brain/consult.py::handle`, `consult_api.consult_turn`). The `neurons.server` `request_queue_size`/lock timeout protect the Brain from overload but do nothing about model spend. No ephemeral/microVM isolation or kill switch per key/brain ("no readiness checks, metrics, alerts or kill switches per key or brain" — `docs/BRAIN_AS_A_SERVICE.md`).

**(d) Recommendation (P0).** Add a per-caller/per-visit LLM-call budget and a token-bucket rate limit at the consult boundary (`waiter_brain/consult.py::handle` / the `_consult` handler in `waiter_brain/server.py`), plus a circuit breaker on consecutive resolver failures (the audit already scoped this as effort "S"). Add a per-key/per-brain kill switch the docs already call for.

**Posture: Gap (P0).**

---

## 11. ASI09 — Human–Agent Trust Exploitation (automation bias)

**(a) Threat here.** Persuasive LLM-written output nudges a human (staff/operator) into approving a dangerous action; the summary being approved is itself LLM-authored.

**(b) Already mitigated.** The governed path deliberately keeps the *decision and the served text* out of the LLM: trusted answers are rendered from a key's deterministic template (`neurons/trust.py::render`, plain placeholder substitution, "no attribute access, no format specifications"), not free-form model prose. The high-risk/`grants` path never auto-promotes and routes to review (E5) (`docs/BRAIN_AS_A_SERVICE.md` §7). So the thing a human might approve (a trusted claim) is backed by replayable evidence, not a persuasive paragraph.

**(c) Residual gap.** There is **no out-of-band human-in-the-loop approval gate** in the code — E5 review exists as an admin evidence submission (`neurons/trust.py::evidence` kind E5, admin-only), but it is in-band (same admin API/token), and nothing guarantees the *summary presented to the reviewer* is non-LLM-authored for the waiter/consult flows. For the waiter, staff alerts exist (`waiter_brain/staff.py`) but there is no step-up auth / MFA gate for irreversible actions, and the consult MISS answer returned to a guest/operator is exactly LLM-written prose.

**(d) Recommendation (P1).** Add an out-of-band approval surface for high-impact/irreversible actions (refunds, `grants` approvals) where the summary shown to the approver is the deterministic replay record (claim + evidence + template), **not** the resolver's text, and require a step-up credential distinct from the normal operating token. Hook this at the `grants`-key review path and any product "act" moment with `on_fail: handover`.

**Posture: Gap (P1).**

---

## 12. ASI10 — Rogue Agents (goal drift / insider threat)

**(a) Threat here.** Cumulative drift or compromise turns a caller into an insider threat; collusion; telemetry evasion.

**(b) Already mitigated.** Determinism + replay make drift observable: every trusted state is recomputable from evidence (`neurons/trust.py::evaluate`, `stats`), and the event log is append-only (`docs/DESIGN_AUDIT.md` R17). A compromised model cannot promote anything (invariant), cap on self-asserted weight bounds the blast radius, and probation/demotion withdraw a claim on negative outcomes (`_step` in `neurons/trust.py`). Constraints owned by `usecase:` cannot be removed by a tenant admin (`docs/CONSTRAINT_CONTRACT.md`).

**(c) Residual gap.** Telemetry is thin: the server log is one line per request with role but no principal identity (ASI03), in-memory answer counters reset on restart ("Answer counters in stats live in memory," docs), and there are "no metrics, alerts or kill switches." So a slow insider using a valid credential within limits would be hard to detect, and there is no anomaly/behavioural monitoring. Collusion across the connector/verifier credentials (independent-evidence spoofing) is possible if two credentials are held by one compromised party — the docs note E3 has no configured verifier pair, so cross-family independence is not actually in force (E3 counts as E0).

**(d) Recommendation (P2).** Add per-principal attribution to the audit log and persistent, exportable counters/alerts (promotion rate, withdrawal rate, per-credential evidence volume) so drift and insider patterns are detectable; require the connector and verifier credentials to be held by distinct parties and actually configure an E3 pair before claiming cross-family independence.

**Posture: Partial.**

---

## 13. Executive summary table

| ASI | Threat | Current posture | One-line residual risk | Priority |
|---|---|---|---|---|
| ASI01 | Goal hijack / prompt injection | **Strong** | Single-turn MISS reply still flows through host LLM with no provenance spotlighting on the slice | P2 |
| ASI02 | Tool misuse / confused deputy | **Strong** | Constraints "fail open when removed"; no write-volume proportionality | P1 |
| ASI03 | Identity & privilege abuse | **Gap** | Static long-lived shared tokens, no NHI/scoped creds/rotation, coarse attribution; consult reuses staff token | **P0** |
| ASI04 | Agentic supply chain | **Partial** | Injected resolver unvalidated; MCP consult edge unauthenticated and not yet implemented | P1 |
| ASI05 | Unexpected code execution / RCE | **Strong** | Displaced entirely to host; contract should mandate host sandboxing of `refresh`/MISS output | P2 |
| ASI06 | Memory & context poisoning | **Strong** | Strength capped by ASI03 credential model; "cap total unverified weight" is future work | P1 |
| ASI07 | Insecure inter-agent comms | **Partial** | Plain HTTP by default, shared token on HTTP consult, no auth on MCP consult, no resolver reply validation | P1 |
| ASI08 | Cascading failures / runaway budget | **Gap** | No rate limit, per-caller budget, circuit breaker, or kill switch on the consult/LLM path | **P0** |
| ASI09 | Human–agent trust exploitation | **Gap** | No out-of-band HITL gate; approval summary not guaranteed non-LLM; no step-up auth | P1 |
| ASI10 | Rogue agents | **Partial** | Thin telemetry/attribution; E3 cross-family independence not actually configured | P2 |

---

## 14. New exposure introduced by putting consult on MCP/HTTP (ASI03/04/07)

Tonight's `feat/waiter-mvp` work turns the Brain from an in-process library into a **consultable network/tool service**. This is a meaningful surface-area change even though the code is not fully landed:

- **State of the change (verified):** `waiter_brain/consult_api.py`, the `/consult` + `/consult/metrics` routes, and `tests/server/test_consult.py` / `tests/server/test_waiter_mcp.py` are **untracked/uncommitted** in the worktree (`git status`: `?? waiter_brain/consult_api.py`, `?? tests/server/test_consult.py`, `?? tests/server/test_waiter_mcp.py`, ` M waiter_brain/server.py`). `waiter_brain/mcp.py` referenced by the MCP test **does not exist yet**. So HTTP consult is wired-but-uncommitted; MCP consult is specified-by-test-but-unimplemented.

- **ASI03 implication:** HTTP consult authenticates via `staff.authorized(..., staff_token)` (`waiter_brain/server.py` `_consult`) — the Brain-as-a-service shares the *kitchen's* static token, a long-lived shared secret with no per-agent identity or scope. The MCP consult edge (stdio `ConsultBackend`) has **no transport credential at all**. This directly widens the ASI03 gap: a service other agents consult is now reachable with a coarse shared token (HTTP) or none (MCP).

- **ASI04 implication:** the Brain becomes a dynamically-loaded MCP component for host agents, and the resolver remains an unvalidated injected callable (`consult.py::_resolve`). A malicious or buggy host resolver can feed arbitrary text back through the MISS path; nothing checks its shape.

- **ASI07 implication:** inter-agent messaging over these edges is plain HTTP (loopback default, no mTLS) or unauthenticated stdio, with no semantic validation of the resolver reply — exactly the ASI07 weaknesses, now on the critical path.

- **What correctly did not regress:** the consult core stays model-free and standard-library-only; allergen decisions never touch the resolver (`allergen_llm_calls` must stay 0, enforced by tests); the context slice is dish-scoped, not the whole menu (`_context_slice`); masking runs per turn. So the *structural* invariants hold across the new edge — the new risk is entirely at the identity/transport/abuse layer.

**Owner call to make before merging consult-on-MCP:** give the consult edges their own scoped, short-lived credential (not the staff token; not "no token" for MCP), add a per-caller budget/rate limit (ASI08), and validate the resolver reply (ASI04/07). These three are the minimum to avoid shipping the Brain-as-a-service with its weakest layer (identity + runtime abuse) as the front door.

---

## 15. Prioritized remediation backlog

- **P0 — ASI03 identity:** scoped short-lived NHI credentials (OAuth2.1 client-creds or signed JWTs with `exp`/`aud`) in `neurons/server.py` auth and `neurons/mcp.py` `HttpBackend`; `NEURONS_REPORT_KEY` rotation; caller principal in the audit log; dedicated consult credential (not the staff token).
- **P0 — ASI08 runaway:** per-caller/per-visit LLM budget + token-bucket rate limit + circuit breaker at `waiter_brain/consult.py::handle` and the `_consult` handler; per-key/per-brain kill switch.
- **P1 — ASI09 HITL:** out-of-band approval gate for `grants`/high-risk and `on_fail: handover` actions, summary = deterministic replay record (not resolver text), step-up credential.
- **P1 — ASI04/07 consult edge:** resolver reply schema validation in `_resolve`; auth + TLS requirement for consult over MCP/HTTP; implement `waiter_brain/mcp.py` with these controls.
- **P1 — ASI02/06:** fail-safe (not fail-open) for keys whose declared constraint was removed (`neurons/trust.py::_rules`); add total-unverified-weight cap policy phase (`_accepts`).
- **P2 — ASI01/05/10:** provenance spotlighting on the MISS context slice; make host-sandboxing of `refresh`/MISS output a first-class contract item; per-principal attribution, persistent counters/alerts, and an actually-configured E3 verifier pair.

---

## 16. Evidence index (files/symbols/tests read)

- Trust core & ladder: `neurons/trust.py` (`evaluate`, `_step`, `_accepts`, `MAX_TOTAL_UNSIGNED_WEIGHT`, `ROLES`, `dispatch`, `_authorize`, `render`, `answer`, `_violations`).
- Knowledge lifecycle: `neurons/knowledge.py` (`observe`, `publish`, `_proof`, `resolve`, `_visible`).
- Constraint PEP: `neurons/episodes.py` (`violations`, `_evaluate_rule`, `_enforced`, `Vetoed`, FACT-only traversal).
- HTTP transport & auth: `neurons/server.py` (`ROLES`/credential routing, `ADMIN_PATH`, `_signed_role`, `_locked`, body/size limits, log line).
- MCP transport: `neurons/mcp.py` (`TRUST_OPERATIONS`, `--enable-admin`, `LocalBackend`/`HttpBackend`, `KNOWLEDGE_EVENT_SCHEMA` "never executable code").
- Consult layer (new): `.worktrees/waiter-mvp/waiter_brain/consult.py`, `consult_api.py`, `waiter_brain/server.py` diff (`_consult` on staff token), tests `tests/server/test_consult.py`, `tests/server/test_waiter_mcp.py` (imports not-yet-existing `waiter_brain/mcp.py`).
- Allergen guard: `waiter_brain/safety.py` (FACT-only).
- Privacy/masking: `neurons/privacy.py`, `tests/brain/test_privacy.py`.
- Isolation: `tests/brain/test_isolation.py`.
- Trust tests: `tests/brain/test_trust.py` (model-agreement-never-trusts, subject isolation, fidelity, ttl, probation), `tests/brain/test_trust_boundaries.py` + `tests/server/test_trust_boundaries.py` (role/credential boundaries, unsigned-weight cap, finding-1).
- Docs: `docs/BRAIN_AS_A_SERVICE.md` (invariants, §7 trust ladder, §12 safety table, "Not implemented, and known limits"), `docs/CONSTRAINT_CONTRACT.md` (invariants, fail-closed, ownership), `docs/DESIGN_AUDIT.md` (R27 no rate limit, R26 masking, R14 learned-never-overrides-allergen).
- Git state: `git -C .worktrees/waiter-mvp status --short`, `git log --oneline`, branch diff vs `main`.

*Content from the repository's documentation was rephrased/summarized for this review; direct quotations are kept short and attributed to their source files.*
