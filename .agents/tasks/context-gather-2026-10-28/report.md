# Context Findings Report — persisting-ai-neurons

**Date:** 2026-10-28  
**Source branch:** main worktree at `/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons`

---

## Summary Answer

This is a well-structured, actively developed AI brain platform prototype. Its three-layer graph (FACT/EPISODIC/LEARNED), write-ahead log persistence, and episode API are solid and thoroughly tested. The core `neurons` library (v0.3.0) is clean and generic. The main gaps are: (1) several **unreleased features still flagged as not production-ready** (trust core, knowledge-reuse pilot, evidence boundaries); (2) the `on_fail` field of constraint/v1 is stored but **never enforced** — the constraint engine always raises a raw `Vetoed`; (3) **test count claims in the README are stale** (states 540/179 but the suite now has 762/349); (4) several **use-case-specific hardcoded guards** (`"allergen"`, `"has_allergen"`, `"visit history"`) live in the generic `neurons/graph.py`; and (5) the `BRAIN_AS_A_SERVICE.md` design is **escalated to owner** after failing design council review.

---

## 1. Project Structure

### Layout

```
neurons/           # installable brain library (standard library only, v0.3.0)
waiter_brain/      # virtual waiter: one use case of the brain (~14 modules)
tests/             # 762 pytest tests (root-level: waiter tests; tests/brain/: 349 generic brain tests; tests/server/: 185 HTTP/trust tests)
apps/console/      # vanilla-JS local web console (Node.js, no runtime deps on neurons)
clients/typescript/# TypeScript client for neurons.server (@neurons/client 0.3.0)
docs/              # 10 design and spec documents
infra/terraform/   # Terraform for AWS ECS/EFS deployment
examples/          # returns adapter, pilot replay, BaaS trial
postman-exports/   # Postman collection and environment
```

### Language Breakdown
- **Python** (primary): neurons library, waiter brain, all tests, demo scripts, examples
- **JavaScript/TypeScript**: Brain Console (Node.js, vanilla JS), TypeScript client
- **HCL**: Terraform infra in `infra/terraform/`
- **Shell**: launcher scripts (`run-brain.sh`, `.claude/harness/`)

### File Counts (excluding .venv, node_modules, .git)
- Python source: ~50 files across `neurons/`, `waiter_brain/`, `tests/`, `examples/`
- Test files: 30+ files with 762 collected tests (pytest)
- Docs: 12 markdown files
- No external Python runtime dependencies (pyproject.toml `dependencies = []`)

---

## 2. Core Architecture

### Three-Layer Graph

Implemented in `neurons/graph.py`. Layers are constants: `FACT = "fact"`, `EPISODIC = "episodic"`, `LEARNED = "learned"`.

| Layer | Authority | Who writes it |
|---|---|---|
| FACT | Curated; never learned | Use case via seed/admin API |
| EPISODIC | What happened in one episode | `EpisodeBrain` during runtime |
| LEARNED | Cross-episode experience with decay | `reinforce()` called from signals |

### Key Classes

| Module | Class/Function | Role |
|---|---|---|
| `neurons/graph.py` | `Graph` | Neurons, synapses, 3 layers, WAL, snapshots, activity tracking |
| `neurons/store.py` | `open_brain`, `EventLog`, `ColdStorage`, `compact` | WAL, snapshots, cold storage, locking |
| `neurons/episodes.py` | `EpisodeBrain`, `declare_constraint`, `declare_signal`, `violations` | Episode lifecycle, constraint engine |
| `neurons/trust.py` | `TrustBrain`, `evaluate` | Evidence-based trust promotion (unreleased) |
| `neurons/knowledge.py` | `KnowledgeBrain` | Knowledge-reuse pilot (unreleased) |
| `neurons/server.py` | `Api`, `BrainServer` | HTTP episode + admin API |
| `neurons/mcp.py` | `LocalBackend`, `McpServer` | MCP (stdio JSON-RPC) server |
| `waiter_brain/waiter.py` | `Waiter` | Visit manager, allergen guard, ordering, corroboration |
| `waiter_brain/consolidation.py` | `consolidate` | Learning after a closed visit |
| `waiter_brain/orchestrator.py` | `Orchestrator` | Memory management: abandon, consolidate, store-away, prune, forget, compact |

### Waiter Brain → Generic Brain Relationship

The `waiter_brain/` re-exports `neurons/` modules (`waiter_brain/graph.py`, `waiter_brain/store.py`, `waiter_brain/privacy.py` are thin re-export shims) for backward compatibility. The waiter uses the raw `Graph` API directly (not `EpisodeBrain`) — the episode migration to the generic `EpisodeBrain` API is documented as a remaining task in `docs/BRAIN_SERVER_DESIGN.md` ("the waiter on the contract (T9)" — not built).

---

## 3. Trust Core

### Evidence Tiers

Implemented in `neurons/trust.py` (policy version `trust/1`). The six evidence kinds:

| Tier | Name | Description | Trusted alone? |
|---|---|---|---|
| E0 | Same-model verification | The same model family checks its own claim | No |
| E1 | Document grounding | Verbatim quote from a grounded document, with a second extraction | Yes (for low/medium risk keys) |
| E2 | Source-of-record read | A connector reads the authoritative system | Yes (all risk levels) |
| E3 | Cross-family verification | An independent model family confirms | Yes (configured pairs only; none configured = treated as E0) |
| E4 | Customer outcomes | Matured accepts (7 days, no negatives) with weighted sum ≥ 3.0 | Contributes to trust alongside E1/E3 |
| E5 | Admin review | Human approve/reject (admin token only) | Yes (optional override) |

### Trust States
`observed → provisional → trusted → stale/withdrawn`  
(Details: `neurons/trust.py:evaluate()`)

### Trust Promotion Logic
`evaluate()` is a pure function replaying evidence in chronological order. Each time-point recomputes state via `_step()`. Key rules:
- E0 + E4 alone never reach `trusted`
- Low-risk: needs one independent item (E1/E2/E3/E5) + customer outcomes ≥ 3.0 (weighted, matured)
- Medium-risk, source-of-record: E1 (SoR) + outcomes; else E2 or E5
- Grants/high-risk/subject-scope: only E2 or E5

### Caps on Unverified Evidence

**Documented as a known gap:** The per-subject weight cap is implemented (0.25 default per E4 record, max 1.0 per subject), but there is **no cap on total unverified weight** across subjects. From `docs/BRAIN_AS_A_SERVICE.md`:
> "That cap is per subject, not a total: once independent evidence (E1, E2 or E3) is present, twelve unsigned outcomes under subjects the caller names still meet the customer-outcome threshold. A later policy phase should cap the total unverified weight."

### Poisoning / Rate-Limiting Defenses
- **Probation period** (7 days): one negative outcome withdraws a newly trusted claim
- **30-day negative window**: two negatives within 30 days = withdrawn
- **Strict keys** (grants/high/subject scope): any negative = withdrawn immediately
- **Evidence boundary tokens**: E1/E3 require `NEURONS_VERIFIER_TOKEN`; E2 requires `NEURONS_CONNECTOR_TOKEN`; weights above 0.25 require HMAC-SHA256 signed reports (`NEURONS_REPORT_KEY`)
- **E0 never trusts alone**: prevents self-certification loops
- **Personal data refused**: `_private()` checks all evidence values/quotes for email, phone, card
- **MAX_ROWS = 512, MAX_ACCEPT_ROWS = 400**: rows per claim are bounded; `_redundant()` deduplicates to prevent grow-by-gate attacks

### Production Readiness Status
**NOT ESTABLISHED.** From `docs/BRAIN_AS_A_SERVICE.md`:
- No subject erasure
- No key rotation
- No operational metrics or kill switches
- 15-minute RPO not met
- No restore drills
- EFS lock behavior unverified
- E3 has no configured verifier pair (counts as E0)

---

## 4. Constraint Engine

### Shapes Implemented vs. Documented

| Shape | Documented in `CONSTRAINT_CONTRACT.md` | Enforced? (`_enforced_by`) |
|---|---|---|
| `path_hits_record` (v0.1.0 legacy) | Yes | **Yes** |
| `path` with `expect: absent` | Yes | **Yes** |
| `path` with `expect: present` | Yes | **Yes** (with `record` or `against` present, or with `engine=constraint/v1` and no `against`) |
| `path` with `expect: all_in` | Yes | **Yes** (with `record` or `against`) |
| `membership` | Yes | **Yes** |
| `compare` | Yes | **Yes** |
| `count` | Yes | **Yes** |
| `required` | Yes | **Yes** |
| `scope` | Yes | **Yes** |

**Finding:** As of `neurons/episodes.py` in the current working tree, `_enforced_by()` returns `True` for all seven v1 shapes. This is **more complete than what CONSTRAINT_CONTRACT.md and the CHANGELOG state.** The contract says "the engine evaluates `path`/`absent`... nothing else yet." The code actually evaluates all seven shapes. The CHANGELOG for 0.3.0 lists them as `enforced: False`. This is a **documentation drift**: the engine silently went further than the docs admit.

### `on_fail` — Stored Only, Not Emitted/Enforced

`on_fail` is validated and stored in the constraint neuron's props (lines 119–120 of `neurons/episodes.py`). However:
- `suggest()` calls `violations()` for each candidate, and if any violation is found, the candidate goes to `vetoed` list with `{"item": ..., "reason": ...}` — the `on_fail` value is never consulted
- `commit()` calls `violations()` and raises `Vetoed(item, reason)` directly — no `on_fail` lookup
- The `_evaluate_rule()` function returns a reason string or `None`, with no `on_fail` awareness
- There is no `recheck` outcome dispatch at the `record()` path either; conflicts are returned as plain dicts

**Conclusion:** `on_fail` is entirely stored and never emitted or enforced. All constraint failures produce a raw `Vetoed` exception at `act` moment and a plain veto entry at `suggest` moment, regardless of the declared outcome.

### Action Types and Failure Behavior
- `suggest` moment: failed constraints produce `{"item": item, "reason": reason_string}` entries in `vetoed` list
- `act` (commit) moment: raises `Vetoed(item, reason)` — caller must handle (mapped to HTTP 409 `vetoed`)
- `recheck` moment (on `record()`): returns `conflicts` list `[{"commitment", "item", "reason"}]` — no automatic outcome dispatch

---

## 5. WAL / Replay / Audit

### Implementation State

| Feature | Status | Evidence |
|---|---|---|
| Append-only log (`events.jsonl`) | **Implemented** | `neurons/store.py:EventLog.append()` — write then fsync |
| Write before apply | **Implemented** | `Graph._emit()` → log before in-memory apply |
| Snapshots (`snapshot.json`) | **Implemented** | `compact()` writes atomic snapshot, truncates log |
| Torn-tail repair | **Implemented** | `_repair()` copies tail to `.torn.<n>`, truncates log |
| Corrupt line detection | **Implemented** | `_scan()` raises `CorruptLogError` on non-JSON committed line |
| Idempotency keys | **Implemented** | Stored on episode nodes; `_replay()` returns first result |
| Crash-between-snapshot-and-truncate safety | **Implemented** | Replay skips events with `seq <= snapshot.seq` |
| Exclusive directory lock | **Implemented** | `_DirectoryLock` uses `flock` (POSIX) / `msvcrt.locking` (Windows) |
| Point-in-time replay | **Not built** | `docs/DESIGN_AUDIT.md` R18: "no function replays up to a time or sequence number; compaction discards the history such a replay would need" |
| Pilot replay harness | **Implemented (offline only)** | `examples/pilot/` — replays anonymized transcripts through trust core; no live partner data run |
| Fsync on directory (POSIX) | **Implemented** | `_fsync_directory()` called after truncation |
| Windows EFS lock verification | **NOT verified** | `CHANGELOG.md` and `BRAIN_AS_A_SERVICE.md` explicitly state "Advisory locks on AWS EFS are not yet verified" |

### Known Limits
- A close is at most once: a crash between writing the outcome and applying reinforcements loses that episode's learning (stated in `neurons/README.md` under "Known limits")
- Long episodes grow the log quadratically (each write logs full lists) until the next `compact`
- `.torn.<n>` forensic files are not auto-cleaned (noted: personal data erasure must cover them)

---

## 6. API Surface

### Generic Brain Server (`neurons/server.py`)

Routes registered in `Api.__init__()` (lines ~200–240 of `neurons/server.py`):

| Method | Path | Operation |
|---|---|---|
| GET | `/v1/health` | Liveness (no lock) |
| GET | `/v1/brains/{brain}` | Readiness: stats per layer, open episodes |
| POST | `/v1/brains/{brain}/episodes` | Open episode |
| GET | `/v1/brains/{brain}/episodes` | List episodes |
| GET | `/v1/brains/{brain}/episodes/{id}` | Read episode |
| POST | `/v1/brains/{brain}/episodes/{id}/advance` | Advance to next task |
| POST | `/v1/brains/{brain}/episodes/{id}/record` | Record an event |
| POST | `/v1/brains/{brain}/episodes/{id}/suggest` | Rank candidates |
| POST | `/v1/brains/{brain}/episodes/{id}/commit` | Commit action |
| POST | `/v1/brains/{brain}/episodes/{id}/commitments/{id}/withdraw` | Withdraw commitment |
| POST | `/v1/brains/{brain}/episodes/{id}/suggestions/{id}` | Settle suggestion |
| POST | `/v1/brains/{brain}/episodes/{id}/close` | Close episode |
| POST | `/v1/brains/{brain}/query` | Query graph |
| GET/PUT/DELETE | `/v1/brains/{brain}/admin/facts[/{id}]` | Fact CRUD |
| PUT/DELETE | `/v1/brains/{brain}/admin/facts/{id}/synapses/{src}/{rel}/{dst}` | Synapse CRUD |
| GET/PUT/DELETE | `/v1/brains/{brain}/admin/constraints[/{id}]` | Constraint CRUD |
| GET/PUT/DELETE | `/v1/brains/{brain}/admin/signals[/{id}]` | Signal CRUD |
| POST | `/v1/brains/{brain}/trust/(capture\|evidence\|answer\|claim)` | Trust operations (brain token) |
| GET | `/v1/brains/{brain}/trust/stats` | Trust statistics |
| POST | `/v1/brains/{brain}/trust/connector/evidence` | E2 evidence (connector token) |
| POST | `/v1/brains/{brain}/trust/verifier/evidence` | E1/E3 evidence (verifier token) |
| POST | `/v1/brains/{brain}/admin/trust/(keys\|documents\|evidence)` | Admin trust (admin token; E5 only here) |
| POST | `/v1/brains/{brain}/knowledge/(observe\|resolve\|feedback)` | Knowledge reuse (brain token) |
| POST | `/v1/brains/{brain}/admin/knowledge/(publish\|revoke)` | Knowledge admin |

### MCP Server (`neurons/mcp.py`)
Exposes all the same operations as MCP tools via JSON-RPC 2.0 over stdio. Admin tools disabled unless `--enable-admin` passed.

### Waiter Brain Server (`waiter_brain/server.py`)
Completely separate; no `/v1/` prefix. Uses its own token scheme (admin token, staff token).

| Endpoint | Purpose |
|---|---|
| `GET /t/{token}` | QR scan — seat or join visit |
| `POST /visits/{id}/messages` | Customer sends a message |
| `GET /visits/{id}/messages?after={turn}` | Poll new messages |
| `GET/POST /visits[/{id}]` | Open, list, read visits |
| `GET /brain` | Brain statistics |
| `GET/POST /admin/nodes[/{id}]`, `/admin/edges` | Admin CRUD |
| `POST /admin/visits/{id}/recall`, `/forget`, `/cycle` | Memory management |
| `GET /admin/awareness` | Awareness report |
| `GET /staff/tickets`, `POST /staff/tickets/{id}/preparing`, `POST /staff/tickets/{id}/served` | Kitchen tickets |
| `GET /staff/alerts`, `POST /staff/alerts/{visit}/resolve` | Staff alerts |

### Contract Docs vs. Implementation

The `docs/BRAIN_SERVER_DESIGN.md` and `neurons/README.md` are in close sync. The README accurately documents what 0.3.0 ships. Discrepancies:

1. **`advice` and `request` keys** in episode responses: documented in `BRAIN_SERVER_DESIGN.md` as part of the resolution memory; **not in the implementation** (`Not built yet: ... the resolution memory (T4, so no advice or request keys)`)
2. **`query` suggestions** (candidate queries by name): documented in `BRAIN_SERVER_DESIGN.md` but the `suggest` route only takes inline candidates, not a named query
3. **`depends_on`** on `commit`: documented; not implemented
4. **`props`** on writing operations: documented; not implemented  
5. **Tasks and `advance`**: partially implemented (`advance` exists) but `to_task` validation is present; task graph traversal is documented as complete in design
6. **`POST /v1/brains/{brain}/query`**: route exists in code but not documented in the README's route table

---

## 7. Documentation Drift

| Document | Claim | Reality | Severity |
|---|---|---|---|
| `README.md` (Quick start) | "540 tests" total, "179 brain-only tests" | Actual: **762 total** (pytest), **349 brain tests** | Stale count |
| `README.md` ("Validated scenarios" header) | "390 tests" | Actual: 762 collected | Stale count |
| `README.md` (Project layout) | "540 tests; tests/brain/ are the 179 brain-only ones" | Same stale count | Stale count |
| `CONSTRAINT_CONTRACT.md` | Status: "the form is built, the engine is proposed… `path` with `expect: absent`… and nothing else yet" | `_enforced_by()` returns `True` for all 7 constraint shapes | Understates implementation |
| `CHANGELOG.md` (0.3.0) | Other constraint kinds "stored and listed with `enforced: False` and take part in no veto until a later release evaluates them" | Code evaluates all 7 kinds | Same discrepancy as above |
| `neurons/README.md` (constraint API) | "this engine evaluates `path_hits_record` and `path`/`absent` exactly as 0.2.0... every other kind is stored and listed with `enforced: False`" | Code evaluates all 7 | Same |
| `DESIGN_AUDIT.md` summary table | R24 and R26 shown as PARTIAL/MISSING in table body | Text above the table says "Changes 1 and 2 are implemented. R24 and R26 would now be IMPLEMENTED" but the table rows were not updated | Confusing; table body contradicts the status note |
| `docs/BRAIN_SERVER_DESIGN.md` | `advice` and `request` keys present in episode responses | Not implemented | Design ahead of code |
| `neurons/graph.py` line 145 | `ProtectedError: "referenced by visit history"` | Uses waiter-specific language ("visit history") in generic library | Conceptual drift (see §8) |
| `neurons/graph.py` line 146-148 | Hardcodes `type == "allergen"` and `rel == "has_allergen"` as protection | Waiter-domain types in generic graph | Structural drift (see §8) |

---

## 8. Use-Case-Specific Logic in the Generic Core

**Finding:** `neurons/graph.py` contains two hardcoded waiter/allergen guards in `delete_node()`:

```python
# neurons/graph.py:145-148
if node.layer == FACT and any(e.layer == EPISODIC for e in incident):
    raise ProtectedError(f"{id} is referenced by visit history; retire it instead of deleting")
if node.type == "allergen" and any(e.rel == "has_allergen" for e in incident):
    raise ProtectedError(f"{id} is still linked to food; remove those has_allergen links first")
```

These two guards bake the waiter's domain model (`"allergen"`, `"has_allergen"`, `"visit history"`) directly into the generic brain library:
- The first rule (FACT node referenced by EPISODIC edges → refuse delete) is **correctly generic** but uses "visit history" in its message
- The second rule (type `allergen` with `has_allergen` edges → refuse cascade) is **explicitly waiter-domain** — it would refuse deletion in any use case that uses a neuron of type `"allergen"` with a `has_allergen` relation, even if that use case has no safety meaning for it

**Recommendation:** The second guard should be expressed as a declared constraint or a protection policy in the use-case declaration, not hardcoded in the generic graph engine.

The rest of `neurons/` (graph, store, episodes, trust, knowledge, server, mcp) contains no other waiter-specific identifiers.

---

## 9. Operational Readiness

### Readiness / Liveness Endpoints

| Endpoint | Token required? | What it checks |
|---|---|---|
| `GET /v1/health` | **Yes** (brain token, per code) | Returns `{"ok": true}` — no lock, just token check |
| `GET /v1/brains/{brain}` | Yes | Returns stats per layer, open episodes count; takes the graph lock |

Note: `docs/BRAIN_SERVER_DESIGN.md` says "health route" does not need a token for liveness; but the implementation (`neurons/server.py`) requires the brain token on every route including health. Clients polling health must have the token.

### Metrics, Alerts, Kill Switches
**None.** From `docs/BRAIN_AS_A_SERVICE.md`: "There are no readiness checks, metrics, alerts or kill switches per key or brain."

### Erasure Endpoint
- **Waiter brain:** `POST /admin/visits/{id}/forget` — erases visit from disk but keeps learned synapses
- **Trust core:** subject erasure across claims, episodes, evidence and the log is **not built** (stated in `docs/BRAIN_AS_A_SERVICE.md`)
- **Knowledge reuse:** no physical-erasure claim made; stated as "requires a separate product policy"
- `.torn.<n>` forensic files are not auto-cleaned; they must be manually removed when erasing personal data

### Backup / Restore
- **Backup:** `compact()` writes an atomic `snapshot.json` + empty log — usable as a snapshot backup; no scheduled backup mechanism built
- **Restore:** `open_brain(directory)` loads the snapshot + replays later events — this is the restore mechanism
- The 15-minute RPO mentioned in `docs/BRAIN_AS_A_SERVICE.md` "is not met by the daily backup, and no restore has been drilled"

### Multi-Tenancy
- **Model:** one brain = one tenant. Separate brain directories, separate tokens. There is no shared multi-tenant brain server
- Tenant isolation is enforced by separate processes and file locks, not by in-brain authorization
- `owner: tenant:<id>` on constraints prevents tenants from modifying use-case constraints; ownership is enforced in the admin API only
- A `scope` constraint is documented for cross-subject isolation, but enforcement relies on the use case supplying correct episode/subject context

### AWS Deployment
Documented in `docs/DEPLOY_AWS.md` and `docs/adr/0002-aws-deployment.md` (status: **proposed**). Terraform under `infra/terraform/`: ECS Fargate + EFS + ALB + WAF, one container per brain. EFS advisory lock behavior for the brain directory lock is explicitly **not verified**.

---

## 10. Test Coverage

### Counts (verified by running pytest collection)

| Scope | Count | Test files |
|---|---|---|
| `tests/brain/` (generic brain, no waiter) | **349 tests** | 11 files including test_graph, test_store, test_episodes, test_trust, test_isolation, test_packaging, test_store_integrity, test_store_lock, test_store_faults, test_tutor_use_case, test_privacy |
| `tests/server/` (HTTP + trust over HTTP) | **185 tests** | test_routes, test_auth, test_errors, test_limits, test_cli, test_trust, test_trust_boundaries |
| `tests/` root (waiter integration) | **762 total** from all `tests/` | test_waiter, test_customer, test_allergy_greeting, test_safety, test_proactive, test_learning_signals, test_corroboration, test_evidence, test_graph, test_crud, test_orchestrator, test_kitchen, test_privacy, test_nlu, test_llm, test_server |

**Stale README claims:** README says 540 total / 179 brain-only. Actual counts are 762 total / 349 brain-only.

### What's Well Covered
- Full visit lifecycle end-to-end (QR scan → payment)
- Allergen safety (every allergen × every dish × every course)
- WAL persistence: torn tail, corrupt lines, crash scenarios, snapshot/replay
- Corroboration (two-source confirmation for payment and allergy)
- Long-term memory and evidence counting
- Privacy masking
- Proactive service rules
- Admin CRUD protections
- Trust core (31 policy tests, 20 boundary tests, 12 HTTP tests)
- Knowledge reuse (52 tests; 28 held-out evaluation cases)
- Staff API and kitchen tickets

### What's NOT Tested / Gaps
- **Constraint `on_fail` outcomes are never tested for actual enforcement** — they can't be, because enforcement doesn't exist
- **`advance()` with task graph navigation** — only minimal coverage
- **Resolution memory** — not built, no tests
- **Point-in-time replay** — not built
- **EFS lock behavior** — not tested
- **LLM rate limiting / circuit breaker** — not built
- **Multi-tenant brain server** (one process, multiple brains) — not tested at scale
- **`POST /v1/brains/{brain}/query`** route — route exists in code but no test in the server test files
- **CLI test failures on Windows** (4 known failures noted in `KNOWLEDGE_REUSE.md`: SIGTERM tests)

---

## 11. Open Gaps

### Explicitly Marked in Code/Docs

| Location | Gap | Status |
|---|---|---|
| `CHANGELOG.md` 0.3.0 "Not in this release" | `on_fail` outcomes, `as_of`, structured verdicts, learning write policy, editing learned synapses over HTTP, second admin token, tasks/`advance` resolution memory | Not built |
| `docs/BRAIN_SERVER_DESIGN.md` "Not built yet" | Tasks and `advance` (T2), resolution memory (T4), constraint kinds beyond `path`/absent, `query` suggestions, `depends_on`, `props` on writes, waiter on the contract (T9) | Not built |
| `docs/BRAIN_AS_A_SERVICE.md` "Not implemented" | Subject erasure, key rotation, operational metrics/alerts/kill switches, SQLite/PostgreSQL storage, E3 verifier pair, total unverified weight cap | Not built |
| `neurons/README.md` "Known limits" | Close at most once (crash loses one episode's learning), quadratic log growth per long episode | Known |
| `README.md` "Known limits" | No printable QR images, no kitchen screen, masking edge cases, cold storage not indexed, abandonment waiter-nudge counting, one brain one process, decimal money representation | Known |
| `docs/BRAIN_SERVER_DESIGN.md` | `advice`/`request` keys in episode, resolution memory strategy tracking | Not built |
| `BRAIN_AS_A_SERVICE.md` status | **ESCALATED TO OWNER** after design council judge returned `ITERATE` with escalation | Blocked on owner decision |
| `docs/adr/0002-aws-deployment.md` | AWS deployment ADR status: **proposed** | Not approved |

### Structural Issues Found During Review

1. **`on_fail` stored but not enforced** — see §4. All constraint violations raise raw `Vetoed`. The declared outcomes (`handover`, `refuse`, `refuse_with_alternative`, `cancel`, `confirm`, `drop`, `flag`) have no runtime effect.

2. **Test count stale in README** — 540/179 vs actual 762/349. Any new contributor running the commands in the README quickstart will see a count mismatch.

3. **`_enforced_by()` code evaluates all 7 constraint kinds but docs say only `path`/absent** — the constraint engine is more complete than its own documentation. This is a positive gap (code is ahead), but creates confusion for users reading the contract.

4. **Waiter-domain hardcoding in generic graph** — `neurons/graph.py:146-148` hardcodes `type == "allergen"` and `rel == "has_allergen"`. This will surprise non-waiter use cases.

5. **Waiter does not use `EpisodeBrain`** — the generic episode API exists and is tested on its own domain (tutor use case), but the waiter (the only production use case) still uses the raw `Graph` API directly. T9 migration is deferred.

6. **No rate limiting on LLM calls** — `waiter_brain/llm.py` has no per-visit budget, no per-restaurant rate limit, and no circuit breaker. The design audit (R27) identified this as a change needed.

7. **Floating-point money** — bill amounts use `float` with `round(..., 2)`. The design audit (R15) flags this as technically incorrect for exact money; `Decimal` or integer cents are the proper fix.

8. **`GET /v1/health` requires a token** — inconsistent with standard liveness probe conventions (k8s health checks typically skip auth). The design document says health should be for liveness; requiring a token means the liveness probe itself needs credential rotation.

---

## Conclusions and Recommendations

### What's Solid
- The three-layer graph, WAL persistence, crash recovery, and cold storage are production-quality
- The allergen constraint (path_hits_record) is thoroughly tested and enforced
- Privacy masking is complete and tested
- The episode API design is clean; the HTTP/MCP wrappers are faithful thin layers
- Evidence tier architecture in the trust core is thoughtful and well-structured

### Priority Fixes

1. **Update README test counts** (trivial): change 540/179 to 762/349 (or run `pytest --co -q | tail -1` in CI and embed the result)

2. **Enforce `on_fail` or document it as permanently stored-only**: either implement the outcome dispatch in `suggest`/`commit`/`record` paths, or explicitly document in `CONSTRAINT_CONTRACT.md` that `on_fail` is metadata only and callers are responsible for inspecting the `vetoed`/`conflicts` lists and applying the outcome themselves

3. **Remove `"allergen"`/`"has_allergen"` hardcoding from `neurons/graph.py`**: expose a `protected_relations` or `safety_critical_types` hook in the use-case declaration instead

4. **Update constraint enforcement docs**: `CONSTRAINT_CONTRACT.md`, CHANGELOG, and `neurons/README.md` all say only `path`/absent is enforced. The code evaluates all 7 shapes. Reconcile.

5. **Rate-limit LLM calls** (waiter): add per-visit budget and a circuit breaker to `waiter_brain/llm.py`

6. **Make `/v1/health` token-optional**: health/liveness probes should not require the brain token (or provide a separate unauthenticated health path)

7. **Fix `DESIGN_AUDIT.md` table**: the table body says R24 and R26 are PARTIAL/MISSING but the note above says they are implemented. Update the table rows.

8. **Document the `POST /v1/brains/{brain}/query` route** in `neurons/README.md` — it exists in the routing table of `neurons/server.py` but is absent from the documented routes
