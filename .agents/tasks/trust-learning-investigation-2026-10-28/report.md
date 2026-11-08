# Trust / Learning Behavior Investigation — Neurons Brain Core

Read-only investigation. No code was changed. All findings cite files and symbols read directly in the repo at `/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons`.

---

## Summary answer (read this first)

**(A) The core's intended model is: capture REQUIRES a pre-declared key.** For the `TrustBrain` (the trust ladder — the subsystem the demo uses), a claim can only be captured under a key that was previously declared via `declare_key`. Capturing under an unknown key fails deterministically with `not_found`. Keys are catalogue entries that carry `patterns`, `fields`, `risk`, `template`, `ttl`, `connector`, `grants`, and optional `constraints`. There is no path to "capture under an arbitrary/derived key" in `TrustBrain`.

There is a *second, newer* subsystem — `KnowledgeBrain` (`neurons/knowledge.py`, the "Knowledge Reuse" pilot) — that does NOT require a pre-declared key catalogue. It observes structured claims that carry an adapter-supplied `key` label and resolves by exact key + context match. But it still does not capture arbitrary free-text question/answer pairs: an adapter must propose a *structured claim with provenance*, and an explicit **admin publish** step (not a model assertion, not positive feedback) is what makes anything reusable. So neither subsystem supports "auto-capture every LLM answer under a key derived from the question text."

**(B) Declaring keys is the tenant / use-case author's job, done up front as part of the brain definition** (seed time), using the **admin** credential. It is explicitly NOT a runtime (brain-token) responsibility, and the model is explicitly forbidden from inventing keys.

**(C) Of the demo's two proposed fixes, Option A (add a `trust_keys` section to the knowledge JSON schema so use-case authors declare learnable categories at seed time) is the one that matches the core design.** Option B (auto-capture every LLM answer under a key derived from the question text, no declaration) directly contradicts the core's design in multiple places. Evidence below.

The demo's existing gate — step 5 only captures when `trustResult.key` is non-null — is therefore **faithful to the core design, not a demo shortcut**. The real gap is that the user-seed path (`brunchit-knowledge.json` / `KNOWLEDGE_TEMPLATE`) gives authors no way to declare trust keys, so user-seeded brains have an empty key catalogue and can never capture. The demo hardcodes `DEMO_TRUST_KEYS` precisely to paper over that missing schema section.

---

## Evidence

### 1. `neurons/trust.py` — capture requires a declared key

**How a "key" is defined.** A key is a first-class catalogue node declared by `TrustBrain.declare_key(...)`. Its stored spec includes:

- `fields` (typed condition field names, max 16),
- `risk` (`low` / `medium` / `high`, with `grants` as a special medium variant),
- `patterns` (deterministic phrasings, up to 64, normalised via `_phrase`),
- `template` (placeholder phrasing; placeholders must reference declared fields or `answer`),
- `ttl_days`, optional `connector`, `scope` (`tenant` / `subject`), and optional declared `constraints` + `item`.

Keys are persisted as `KEY_TYPE` (`"trust_key"`) nodes in the EPISODIC layer (`add_node("trust:key:" + key, ...)`).

**Can a claim be captured under an arbitrary key?** No. `TrustBrain.capture(key, ...)` begins by calling `self._key(key)`:

```python
def _key(self, key):
    return self._node("trust:key:", _name(key), KEY_TYPE)

def _node(self, prefix, name, kind):
    node = self.graph.node(prefix + name)
    if node is None:
        _fail("not_found")          # <-- undeclared key => TrustError("not_found")
    ...
```

So the key node must already exist. `capture` then further requires the supplied `conditions` to exactly match the key's declared `fields`:

```python
spec = self._key(key)
if not isinstance(conditions, dict) or set(conditions) != set(spec["fields"]):
    _fail()
```

A claim id is derived from `[key, normalized conditions, normalized answer, owner]` — the *key is an input to identity*, not something derived from the question text.

**`declare_key` is the only place keys are registered,** and it validates patterns, template placeholders against declared fields, risk, ttl, and that any listed `constraints` were already declared through the constraints API ("constraints are declared first"). Keys are not auto-created as a side effect of capture.

**What `answer()` returns when no key matches a question.** When called with `question=` (not an explicit `key=`), `answer` normalises the question and looks for a declared key whose `patterns` contain that phrase:

```python
phrase = _phrase(_text(question, 2000))
keys = [node.props["key"] for node in self.graph.nodes.values()
        if node.type == KEY_TYPE and node.layer == EPISODIC and phrase in node.props["patterns"]]
if len(keys) != 1:
    return self._result("unknown", None, reason="no single key matches the question")
```

So with **no declared keys (or no single match), `answer` returns `decision="unknown"` and `key=None`.** That is exactly the `trustResult.key == null` situation the demo sees for a facts-only brain. Other decisions are `clarify`, `miss`, `trusted`, `provisional`, `refused`.

**Roles / credentials** (`ROLES`, `_authorize`, `dispatch`): `declare_key` and `ground_document` are `admin`-only operations (`ADMIN_OPERATIONS = ("keys", "documents", "evidence")`). The ordinary `caller` (brain token) may only `capture`, `evidence` (E0/E4), `answer`, `claim`, `stats`. **So the runtime/brain-token caller cannot declare keys at all — declaration is an admin act.**

### 2. `neurons/server.py` — the trust routes confirm the credential split

Route table (`BrainServer.routes`):

```python
("POST", A + r"/trust/(keys|documents|evidence)", "admin.trust"),      # A = admin-prefixed path
("POST", r"/v1/brains/([^/]+)/trust/(capture|evidence|answer|claim)", "trust"),
("POST", r"/v1/brains/([^/]+)/trust/(connector|verifier)/evidence", "trust.credential"),
("GET",  r"/v1/brains/([^/]+)/trust/stats", "trust.stats"),
```

- Declaring a key is `POST /v1/brains/<name>/admin/trust/keys` and runs under `op_admin_trust` → `_trust(request, operation, "admin")` (admin token).
- `POST .../trust/capture` runs under the brain token (`role = caller`/`reporter`).

The module docstring states the same split: the `admin/trust/(keys|documents|evidence)` route "takes the admin token." So **registering a trust key is an admin/setup action, and it is a prerequisite to capturing a claim for that key** (capture hits `_key` → `not_found` otherwise). Required fields to register a key come straight from `declare_key`: `key`, `fields`, `risk` (required) plus optional `grants`, `connector`, `scope`, `patterns`, `template`, `ttl_days`, `constraints`, `item` (see `OPERATIONS["keys"]`).

### 3. Design docs — who declares keys, and is capture gated

**`docs/BRAIN_AS_A_SERVICE.md` (the trust ladder design):**

- Section 6, "Key catalogue": the catalogue is "**declared by the tenant**, versioned, part of the brain definition." Fields listed: `key`, `patterns`, `context_fields`, `answer_schema`, `template`, `risk_class`, `connector`, `ttl`, `grants`. The `key` row says explicitly "the model never invents keys." (Paraphrased; content rephrased for compliance.)
- Section 9, "Seeding", step 3 (Classify): "keys not in the catalogue are not extracted but reported to the tenant as suggested new keys." I.e. the author owns the catalogue; unknown keys are *suggested*, never auto-created.
- Section 10, "Serving loop", step 5 (Capture): "**a miss becomes an observed claim only if the key resolved** and the claim validates against the schema." This is the exact gate the demo implements.
- Step 1 (Key resolution): deterministic matching against catalogue `patterns` first.

So the doc's intended learning loop is: tenant declares the key catalogue up front → at serve time the question resolves to a catalogue key → only then is the model's answer captured as a claim → evidence accrues → the claim climbs the trust ladder → future identical questions are answered from the catalogue template with zero model calls. Capture is unambiguously gated on a declared key.

**`docs/KNOWLEDGE_REUSE.md` (the newer pilot):** describes a different mechanism (see §5). It stresses: "The core does not invoke a model, parse arbitrary prose into facts... A model's assertion, semantic match or positive feedback cannot publish anything." Publication is an explicit administrative decision. So even here, arbitrary auto-capture from free text is explicitly out of scope.

### 4. Reference use cases / tests — "declare key first, then capture"

Every trust test and example follows declare-then-capture. In `tests/brain/test_trust.py` the harness helper `key(...)` calls `self.brain.declare_key(...)` with `patterns=[f"ask {key}"]`, and `capture(...)` is only ever called after a `key(...)` in each test. The negative test is decisive:

```python
self.error("not_found", lambda: self.capture("unknown.key"))
```

Capturing under an **undeclared** key raises `not_found`. (`tests/brain/test_trust.py`, in the input-validation test around the "same" event-id block.)

`tests/server/test_trust.py` shows the same over HTTP: the suite always calls `self.declare()` before `self.capture()`, and the invalid-input cases assert that capturing under a never-declared key returns **404 `not_found`** (e.g. `{"key": "private-value", ...}` → `404, "not_found"`, and the MCP variant `brain_trust_capture {"key": "private", ...}` → `"not_found"`). The same file confirms `brain_trust_declare_key` is admin-only: a brain-token (`HttpBackend(..., TOKEN)`) call to `brain_trust_declare_key` raises `forbidden`.

(No trust-key declaration pattern exists in `waiter_brain/` — grepping its Python for `declare_key` / `trust.capture` / `patterns` returned nothing — so the waiter brain predates / does not exercise the trust ladder; it is not a counter-example.)

### 5. `neurons/knowledge.py` — the alternative (`KnowledgeBrain`) design

`KnowledgeBrain` is the "Knowledge Reuse" pilot and represents a newer take on the same "answer without the LLM" goal. Key differences from `TrustBrain`:

- **No pre-declared key catalogue.** `observe(event, *, subject)` accepts a structured `claim` that carries its own `key` string (plus `kind` fact/procedure, `value`, optional `requires`/`match`/`dependencies`/`refresh`). There is no `declare_key` and no `patterns`; the `key` is "a canonical intent supplied by an adapter" (per `KNOWLEDGE_REUSE.md`).
- **It does NOT observe arbitrary free-text Q/A pairs.** The adapter must propose a *structured* claim with provenance (`source: {id, revision}`), and nothing becomes reusable until an **admin `publish(...)`** call approves it. `resolve(request, *, subject)` then answers only by exact `key` + `match`/`context` with a complete, current provenance set; otherwise it returns `reason`/`clarify`/`refresh`. Model assertions and positive feedback cannot publish.

So `KnowledgeBrain` relaxes the *pre-declared catalogue* requirement but keeps a hard "structured claim + explicit admin publication" gate. It still does not support Option B's "auto-capture every LLM answer under a derived key."

`docs/BRAIN_AS_A_SERVICE.md` (section ~571 / amendment notes) treats `neurons/knowledge.py` as the current shadow-mode mechanism that "cannot absorb automatic capture," with P1 replacing it with per-claim evidence records — i.e. the trust ladder in `trust.py` is the intended destination for automatic, evidence-graded capture.

### 6. The actual gap in the demo / seed path

- `apps/demo/chat-handler.mjs`, step 5: `const captureKey = declaredKey; if (captureKey) { ... trustCapture(...) }`. Capture only runs when `trustResult.key` was non-null. This mirrors the core's "capture only if the key resolved" rule — it is correct behavior, not a bug.
- `apps/demo/seed-data.mjs`: `DEMO_TRUST_KEYS` hardcodes two keys (`support.refund`, `support.upgrade`) with fixed `patterns`. `apps/demo/server.mjs` seeds them "regardless of mode" via `declareTrustKey`.
- But the knowledge JSON that *users* seed has no trust-key section. Both `docs/brunchit-knowledge.json` and `KNOWLEDGE_TEMPLATE` (`apps/demo/seed-data.mjs`) expose only `facts`, `relationships`, and `rules` (top-level keys confirmed by grep). There is no `trust_keys` key in either.

Net effect: a user who seeds from `brunchit-knowledge.json` gets facts + rules but an **empty trust-key catalogue**. Every question therefore resolves to `decision="unknown"`, `key=null`, so step 5 never captures and the brain never learns — exactly the symptom reported ("I don't see anything about learning after the interaction"). The demo only appears to learn because it injects `DEMO_TRUST_KEYS` behind the user's back.

---

## Conclusions

1. **Capture-requires-a-declared-key is the core's intended design for the trust ladder (`TrustBrain`), not a demo shortcut.** It is enforced in code (`capture` → `_key` → `not_found`), documented (BaaS §6/§9/§10), and locked by tests (`not_found` on undeclared key, in both the library and server suites).
2. **Key declaration is the tenant / use-case author's responsibility, performed up front with the admin credential as part of the brain definition.** The runtime brain-token caller cannot declare keys, and the model is explicitly barred from inventing them.
3. **The newer `KnowledgeBrain` relaxes the pre-declared *catalogue* but keeps a hard structured-claim + admin-publish gate.** Neither subsystem is designed to auto-capture arbitrary derived-key Q/A pairs.
4. **The demo's step-5 gate is faithful to the core.** The real defect is the missing authoring surface: the knowledge seed schema has no way for a use-case author to declare learnable categories, so user-seeded brains start with an empty catalogue and cannot learn.

## Recommendation (for the user's A-vs-B decision)

**Option A aligns with the core design; Option B contradicts it.**

- **Option A** (add a `trust_keys` section to the knowledge JSON schema so authors declare learnable categories at seed time) is a direct implementation of "the key catalogue is declared by the tenant as part of the brain definition" (BaaS §6) and of seeding step 3's "keys come from the catalogue." It generalises what `DEMO_TRUST_KEYS` already does, but moves the declaration into the user's own seed document where it belongs. Each declared entry would map 1:1 onto `declare_key` arguments (`key`, `fields`, `risk`, `patterns`, `template`, optional `ttl_days` / `connector` / `grants` / `scope` / `constraints`). This makes user-seeded brains able to learn through the same gated, evidence-graded path the core was built around.

- **Option B** (auto-capture every LLM answer under a key derived from the question text, no declaration) is incompatible with the core on several counts: `TrustBrain.capture` rejects unknown keys with `not_found`; the design states "the model never invents keys" and routes unknown keys to the tenant as *suggestions* only; capture is explicitly gated on a resolved catalogue key with a schema-valid structured answer (BaaS §10 step 5); and keys carry `risk`/`grants`/`constraints`/`template` policy that a text-derived key cannot supply. Deriving keys from raw questions would also fragment identity (near-duplicate phrasings → different keys), defeating the "conditional claim generalises" model and the deterministic template phrasing that gives the "answer without the LLM" payoff.

Suggested shape for Option A (illustrative, not implemented):

```jsonc
// addition to the knowledge seed schema (KNOWLEDGE_TEMPLATE / brunchit-knowledge.json)
"trust_keys": [
  {
    "key": "menu.price",
    "fields": ["item"],
    "risk": "low",
    "patterns": ["how much is {item}", "price of {item}"],
    "template": "{item} costs {answer}."
    // optional: ttl_days, connector, grants, scope, constraints
  }
]
```

The seed loader would call `declareTrustKey` for each entry (the same call `server.mjs` already makes for `DEMO_TRUST_KEYS`), so facts-only brains gain a learnable catalogue without changing any core behavior. A secondary nicety, consistent with the design, is to surface the core's "suggested new keys" output so authors can discover which categories their traffic would benefit from declaring.

---

### Files / symbols cited

- `neurons/trust.py`: `TrustBrain.declare_key`, `capture`, `_key`, `_node`, `answer`, `_result`, `evaluate`, `OPERATIONS`, `ADMIN_OPERATIONS`, `ROLES`, `_authorize`, `dispatch`
- `neurons/server.py`: `BrainServer.routes`, `op_trust`, `op_admin_trust`, `_trust`, module docstring (trust routes & credentials)
- `neurons/knowledge.py`: `KnowledgeBrain.observe`, `resolve`, `publish`, `_proof`
- `docs/BRAIN_AS_A_SERVICE.md`: §6 Key catalogue / Claim, §9 Seeding (steps 2-4), §10 Serving loop (steps 1 & 5), amendment notes on `knowledge.py`
- `docs/KNOWLEDGE_REUSE.md`: Boundary, Python Contract (`observe`/`publish`/`resolve`)
- `tests/brain/test_trust.py`: declare-then-capture harness; `not_found` on `capture("unknown.key")`
- `tests/server/test_trust.py`: `self.declare()` precondition; undeclared-key capture → 404 `not_found`; admin-only `brain_trust_declare_key`
- `apps/demo/chat-handler.mjs`: step 1 trust resolve, step 5 `if (captureKey)` gate
- `apps/demo/seed-data.mjs`: `DEMO_TRUST_KEYS`, `KNOWLEDGE_TEMPLATE` (no `trust_keys`)
- `apps/demo/server.mjs`: seeding of `DEMO_TRUST_KEYS` via `declareTrustKey`
- `docs/brunchit-knowledge.json`: top-level keys `facts` / `relationships` / `rules` (no `trust_keys`)

_Note: doc passages above are paraphrased; content was rephrased for compliance with the project's own wording, with section references given for verification._
