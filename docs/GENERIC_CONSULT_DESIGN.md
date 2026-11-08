# Generic consult: domain packs on the Neurons core

Status: P0 to P3 are built on `feat/live-brain-observability` (2026-11-08); P4 is not. See "Implementation status" just below. v1 was challenged on 2026-11-07 and found to "need revision before building": its learning loop could not trust a model answer automatically, its pattern learning was the model agreeing with itself, and it overlooked an existing branch. v2 starts from that branch and answers every challenge (see "Challenges answered"). The owner's decisions are listed at the end.

## Implementation status

| Phase | Commit | What was built | Where it differs from the design below |
|---|---|---|---|
| P0 | `22e13d9` | `feat/domain-agnostic-consult` merged; the waiter lives in `examples/waiter_brain`; Docker, MCP and Terraform point there | None. Another commit (`cc06ad3`) had already copied the consult routes into `neurons.server` and switched the deployed "nano" brain to it for ai-waiter-pro |
| P1 | `298d3ce`, `330f08c` | `neurons/pack.py`: `check`, `plan`, `load`, `export`, command line; admin read and delete of a catalogue; `examples/packs/restaurant.json` (built from the menu by `build_restaurant.py`) and `ecommerce.json` | Ownership is recorded in one manifest per pack (`pack:<id>`), not stamped on each declaration. A load writes a `pending` manifest first, so a load stopped halfway is retried without `--adopt`. `--allow-rule-changes` (not `--allow-remove-rule`) is needed to change or remove any rule: an enforced constraint, a catalogue rule, a catalogue, the learn policy. A fact something else still links to is not removed. The console DEMO still uses its own seed and hard-coded profiles: not done |
| P2 | `7fda989`, review fixes | Learn policy (`PUT/GET/DELETE /admin/consult/policy`): `never_labels`, `refuse_answers_mentioning`, `refuse_answers_matching` (regular expressions, as data), `check_answers`; catalogue `names` (a named id is a node of its own); recall reasons `not_learnable`, `policy`, `rule`; refusal `refused_by_policy`. The restaurant pack carries the waiter's allergen-claim patterns and the allergen spellings, both as data | Any answer naming a refused node is refused, not only claims of absence. This is stricter than the waiter: "it contains egg" is refused too, so dish descriptions that mention an allergen are not learned. Names match Latin-script words only, in the languages the pack lists: an answer holding letters of another script is refused when the policy refuses by name (fail closed). A Latin-script language the pack doesn't list ("Nüssen") is not caught by name. `check_answers` checks one catalogue's items, only for a session that declared something |
| P3 | `2f0cdf3`, review fixes | `ConsultBrain.outcome` and `POST /consult/outcome`; counters on every learned answer; withdrawal rules; recall reason `withdrawn`; `audit` on every HIT; the bound gate; `neurons/stats.py`; evidence metrics | The waiter's copy (`examples/waiter_brain/answer_memory.py`) is kept until P4, because its `/consult` server still uses it. With `max_wrong_upper` declared, every HIT says `audit: "required"` until enough audits bound the rate: with no audited error, about 59 audits for 5% and about 149 for 2% |

Safety parity (`tests/brain/test_consult_restaurant_parity.py`):
- **Rule verdicts:** every dish of the menu, plus one without allergen data, is checked against every allergen and every pair of allergens. `check` gives the waiter guard's verdict every time, safe alternatives per category match, and missing data is never allowed.
- **Allergen claims:** the waiter's own examples, the phrasings found in review, and every allergen spelling of the menu in seven claim templates. Every claim the waiter's filter refuses, the core refuses too.

No model is called anywhere in the core.

The final review (2026-11-08) found four more problems, all fixed with tests:
- a names cache that survived a catalogue being deleted and declared again;
- claims that named no allergen being learned (now `refuse_answers_matching`);
- a cap of 5,000 outcome events per question that blocked withdrawal, with a log growing quadratically (now one small neuron per event, with no cap);
- name screening that held the lock for about 17 s on a maximal catalogue (now an index by spelling).

The fact and synapse routes now refuse consult's own neurons and links, and a pack version that drops catalogue
names needs `--allow-rule-changes`.

Limits that remain:
- **The audit source is the host's word.** An outcome with `source: "audit"` is whatever the host reports, so the
  bound assumes the host audits the HITs it was asked to, at random. The brain can't verify it.
- **Patterns are trusted admin data.** `refuse_answers_matching` runs the pack's regular expressions under the brain's
  lock on every learn and every HIT, and only their length (400 characters) is limited. A pattern with catastrophic
  backtracking would stall the brain.
- **Older catalogues are slower until re-declared.** A catalogue declared before the names token existed rebuilds its
  names index on every call until it is declared again.

## Goal

Make "ask the brain before the LLM" a capability of the `neurons` core that works for any domain.

- The core holds no business knowledge.
- A domain arrives as a **domain pack** (JSON) loaded through the admin API after the server starts.
- Everything else is learned from the host's interactions.
- The restaurant becomes one pack for the DEMO, and `waiter_brain` becomes an example.

Success means:
- repeated questions in any domain are answered without a model call;
- the wrong rate of those answers is measured, and capped by a declared bound;
- no learned answer can override a declared rule.

## Principles

1. **No business knowledge in code.** No domain words, intents, regexes or rules in `neurons/`.
2. **Knowledge is learned; policy is declared.** Answers are learned from the host's model and kept only while the evidence holds. What must never happen is declared by the pack as data and is never learnable.
3. **The core never calls a model, and never parses meaning.** The host (its model or its rules) says what a turn is about, as opaque context labels, and what the guest declared, as properties. The core keys, stores, checks and measures.

## Starting point: `feat/domain-agnostic-consult`

An unmerged branch (2026-11-05, three commits on `afea1d4`) already builds most of the core:

| Commit | What it adds |
|---|---|
| `6e7e707` | `neurons/consult.py` `ConsultBrain`: sessions; `recall` (HIT, or a MISS with a `learn_key`); `learn` (with `ttl_seconds`, invalidated by `version`); `rank` and `feedback` (Hebbian `label -engages-> candidate`, fading); persisted metrics; HTTP `/v1/brains/{b}/consult/…`. The key is the host's context labels, plus the content words of the masked text minus the host's `mentions`, plus the language. No domain words. |
| `dda19d5` | Moves the restaurant waiter to `examples/waiter_brain`, and adds `examples/ecommerce_support` as a second use case. |
| `347341e` | A generic rule engine. Catalogues of items, links and exclusion rules, declared as FACT through the admin token. A session `declare`s the properties it excludes. `check` returns `allowed`, `vetoed` with its path, or `unknown` (missing data is never allowed). `alternatives` lists what is allowed. Tested with a shop excluding materials and a pharmacy interaction check. |

**Decision: merge that branch first and build on it.** It already meets principle 1, and its key does not depend on patterns learned from the model. What it lacks:

- evidence that a learned answer is right (it serves after one host answer, forever, unless the TTL or version changes);
- learn policy as data;
- a pack format.

The outcome evidence built on `feat/live-brain-observability` on 2026-11-07 (`examples/waiter_brain/answer_memory.py`: counters, withdrawal rules, audit, Clopper-Pearson bound) is domain-free. It moves into `ConsultBrain`, and the waiter's copy is deleted.

The trust ladder (`neurons/trust.py`) stays as the path for keys that need **independent** evidence before any answer is served: high risk, or answers that grant something. Consult does not replace it, and it does not replace consult. Neither does knowledge reuse (`neurons/knowledge.py`, answers published by an admin).

## Architecture

```
domain pack (JSON) ──► neurons.pack load ──► admin API
     catalogues (items, links, exclusion rules) · learn policy · facts/synapses/constraints/signals · trust keys

host turn ──► POST /v1/brains/{b}/consult/recall {text, language, context: {labels, version, mentions}, session}
               ├─ learn policy: is this question learnable at all?         (pack data)
               ├─ key = labels + content words − mentions + language       (core, no model)
               ├─ HIT  if a learned answer is live, current, and its evidence holds
               │        └─ sometimes audit: the host checks it once and reports confirmed/wrong
               └─ MISS + learn_key ──► host model answers once ──► /consult/learn (learn policy screens it)
host safety ──► /consult/declare {session, properties} (add-only) · /consult/check {catalogue, items} → allowed|vetoed|unknown
host outcome ──► /consult/outcome {learn_key, event_id, verdict, source}
```

## The domain pack (P1)

`schema: "neurons.pack/1"`, one JSON file:

```json
{
  "schema": "neurons.pack/1", "id": "restaurant", "version": "2026-11-07.1",
  "catalogues": { "menu": { "version": "…", "items": {…}, "links": […], "rules": […] } },
  "learn_policy": { "never_labels": ["topic:allergen"], "refuse_answers_mentioning": ["menu:property"],
                    "max_wrong_upper": 0.02, "audit_floor": 0.05 },
  "facts": […], "synapses": […], "constraints": […], "signals": […],
  "trust": { "documents": […], "keys": […] }
}
```

| Section | Loaded through | Restaurant |
|---|---|---|
| `catalogues` | `PUT /admin/consult/catalogues/{name}` (branch) | The menu: dishes and drinks with a `group` and `known`; `has_ingredient` and `has_allergen` links; a rule "exclude a declared allergen by path; unknown is never allowed" |
| `learn_policy` | New `PUT /admin/consult/policy` | Allergen-topic turns are never learned; an answer that mentions an allergen is refused; learned answers stop being served if the wrong-rate upper bound passes 2% |
| `facts`, `synapses`, `constraints`, `signals` | Existing admin routes | The sommelier's pairings and the accepted/rejected signals, for hosts that use episodes |
| `trust` | `POST /admin/trust/(documents\|keys)` | Optional: high-risk keys |

**Loader:**

```bash
python -m neurons.pack check examples/packs/restaurant.json
```

```bash
python -m neurons.pack plan examples/packs/restaurant.json --url http://localhost:8000 --brain demo
```

```bash
python -m neurons.pack load examples/packs/restaurant.json --url http://localhost:8000 --brain demo
```

- `plan` prints the difference against the brain and writes nothing.
- `load` applies it. The admin token is read from `NEURONS_ADMIN_TOKEN`.
- Every declaration is stamped `owner: pack:<id>@<version>`.
- An identical pack writes nothing.
- A second pack that declares an id another pack owns is refused.
- Removing an enforced constraint or catalogue rule needs `--allow-remove-rule`.
- A trust key whose fields or scope changed after claims exist is refused in `plan`, not halfway through `load`.
- `export` writes **declarations only**. Learned answers and claims never leave the brain, for privacy and erasure.

The console DEMO swaps its hard-coded `DEMO_PROFILES` (`apps/console/live-chat.mjs:22-31`, which names `dish`, `declares_allergy` and `pairs_with`) for whatever the loaded pack declares.

## Learn policy as data (P2)

The branch leaves "any business rule about what may be learned" to host code. That puts business knowledge in every host. v2 makes it pack data, checked by the core:

- **`never_labels`.** A recall whose labels include any of these returns `not_learnable`, with `learn_key: null`. This replaces the waiter's `_ALLERGY_TOPIC` words. The host's own understanding decides that a turn is about an allergen, and labels it `topic:allergen`.
- **`refuse_answers_mentioning`.** `learn` refuses an answer that names any catalogue node of these kinds, by its `name` or `aliases`, with word-bounded and accent-folded matching. This replaces `makes_allergen_claim`. It is checked again when a learned answer is served, because a catalogue can gain an alias later.
- **Item answers are checked.** If a learned answer names a catalogue item, `recall` runs `check` for the session before serving it. An answer naming a `vetoed` or `unknown` item becomes a MISS with reason `rule`, so a learned "try the walnut cake" is never served to a table that declared nuts.

What stays with the host:
- turning "I'm allergic to nuts" into `declare(session, ["allergen:nuts"])`;
- turning "is my order ready" into a live-data call.

This is the honest limit of principle 3. A host without a model needs its own rules for those turns. The core's job is to make the rule outcome deterministic once the host has said what was declared.

`declare` is **add-only**: it is already, on the branch (`declared += …`). A session's exclusions are never removed by a turn; removal is an admin or staff operation. "I'm not allergic anymore" therefore can never lift a restriction, in any domain.

## Evidence on learned answers (P3)

The 2026-11-07 outcome evidence, made generic:

- **Counters per learned answer:** `served`, `confirmed`, `wrong`, `last_served`, `state`. They are stored on the answer neuron, so they are written ahead and survive a restart.
- **`POST /consult/outcome {learn_key, event_id, verdict, source: user|staff|audit}`.** It is idempotent per `(learn_key, event_id)` across every answer learned under that key.
- **Withdrawal:**
  - a staff `wrong` withdraws at once;
  - `wrong − confirmed ≥ 1` withdraws;
  - two wrongs less than `neurons.trust.NEGATIVE_WINDOW` apart withdraw.

  A withdrawn answer is listed but never served, and the question becomes learnable again.
- **Audit (vCache's idea, simplified):** on a HIT, with probability `max(audit_floor, 1/(1+confirmed))` from the pack, `recall` returns `audit: "sample"` with the answer (`"required"` while the bound gate is tripped, null otherwise). The host checks it with its model once and reports `source: audit`. The core never calls the model.
- **The bound as a gate.** `wrong_rate_upper_95` (one-sided Clopper-Pearson, from `examples/pilot/report.py`) is computed over **audit outcomes only**. User and staff reports are self-selected, so they withdraw answers but don't feed the bound. When the bound exceeds the pack's `max_wrong_upper`, learned answers are served only after an audit until it recovers.

This answers the v1 blocker "no automatic path to trusted". A learned answer is served at once, as on the branch. What earns or keeps that right is the measured, audited wrong rate, not one model agreeing with itself. Keys that may not risk even one unaudited wrong answer go to the trust ladder instead.

## Phases

| Phase | Work | Done when |
|---|---|---|
| **P0 Merge** | Rebase `feat/domain-agnostic-consult` onto the current branch. Resolve the waiter move against the 2026-11-07 changes by keeping them in `examples/waiter_brain`. The deployed `/consult` stays on `examples.waiter_brain.server` | Full suite green except the 5 known Windows signal tests; the ai-waiter-pro route still works |
| **P1 Packs** | `neurons/pack.py` (check, plan, load, export), schema, ownership and conflict rules; `examples/packs/restaurant.json` and `ecommerce.json`; console DEMO reads the pack | Both packs load into a fresh `neurons.server`; `plan` on an unchanged pack is empty; the console DEMO shows no hard-coded domain words |
| **P2 Learn policy and safety parity** | `never_labels`, `refuse_answers_mentioning`, item answers checked, add-only `declare`. Replay the waiter's safety tests (`test_safety`, `test_unknown_allergens`, `test_allergy_greeting`, consult allergen cases) as host-labelled calls through `ConsultBrain` with the restaurant pack | Every replayed scenario gives the same veto, unknown or refusal; no allergen-topic answer is ever learned or served |
| **P3 Evidence** | Move counters, outcome, withdrawal, audit and the bound gate into `ConsultBrain`; delete `examples/waiter_brain/answer_memory.py`'s copy | The 2026-11-07 outcome tests pass against `neurons.consult`; the bound gate trips on a synthetic wrong-source replay |
| **P4 Host switch** | ai-waiter-pro calls `/v1/…/consult/*`. Terraform `kind = "consult"` runs `neurons.server`. `examples/waiter_brain` keeps only the demo | ai-waiter-pro's demo shift reaches 0 LLM calls on repeated visits through the generic routes |
| **Later** | A slot-labelling helper for hosts without a model; HippoRAG-style ranking; trust-ladder routing per key | Each one designed separately |

## Challenges answered

| v1 challenge | Answer in v2 |
|---|---|
| CH-1.1 No automatic path to trusted | Learned answers are served at once, gated by an audited, bounded wrong rate (P3); the trust ladder only for keys that need independent evidence |
| CH-1.2 N-subject pattern promotion | Dropped. There are no learned patterns: the key is the host's labels plus content words (branch design) |
| CH-1.3 `learnable` routing could be bypassed | `never_labels` keys on the host's topic label. `refuse_answers_mentioning` screens answers at learn and at serve time. Item answers are checked against the session's exclusions |
| CH-1.4 Nothing writes records; unknown data | `declare` (add-only) writes exclusions; `check` already returns `unknown` for items without data. Turning text into a declaration stays the host's job, stated as a limit |
| CH-1.5 Structured MISS contract | Gone. The host answers a MISS as it does today, and passes labels it already has. The value is stated as latency, determinism and measured accuracy, with token savings measured, not assumed |
| CH-1.6 Fact-template answers always trusted | Removed from v2. A later fact-answer helper must use a word-bounded matcher and `clarify` on ambiguity |
| CH-1.7 Multi-slot, list, negation, anaphora, languages | Labels are a list, so two items are two labels. Language is part of the key. Negation words stay in the content words. A turn with no labels and only pointing words is `not_learnable` (branch). List and filter questions are a later helper |
| CH-1.8 Pack versioning and conflicts | Owner stamping, `plan` diff, conflict refusal, guarded rule removal, declarations-only export (P1) |
| CH-1.9 Cost per request | Answers are found by key hash (`_answer_id`), not by scanning; P2 adds a p95 latency check on 10k learned answers |
| CH-1.10 Counters in memory | The branch keeps counters on graph neurons; P3 keeps outcome counters there too |
| CH-1.11 Earlier attempt ignored | It is now P0 |
| Grounding errors 1–12 | v1's claims about `refresh`, E3 from hosts, template syntax, `query.py` spans, pattern storage, masking and the seed are removed or corrected above |

## What this does not solve

- **The host still understands the turn.** Labels, declared properties and live-data questions come from the host's model or rules. The core makes the result deterministic and measured, not the understanding.
- **Paraphrases** hit only when content words match after stopwords are removed. A different wording is a MISS until learned.
- **Savings are unmeasured on real traffic.** The success test is the pilot replay (`examples/pilot`) on a design partner's export, with the pack loaded. No partner data has been run yet.
- **Token savings may be modest at small-model prices.** The live 600-question trial cost $0.026 in total. The stronger value is latency, determinism, rules that can't be overridden, and a measured wrong rate.

## Decisions for the owner

1. **Merge `feat/domain-agnostic-consult` first (P0)** and build on `ConsultBrain`, not on the trust ladder. Was that branch left unmerged on purpose?
2. **Learn policy is pack data** (`never_labels`, `refuse_answers_mentioning`), checked by the core.
3. **The bound gate:** default `max_wrong_upper` 2% over audit outcomes only, and what happens when it trips (audit-before-serve, as proposed, or stop serving).
4. **`declare` stays add-only** (as on the branch) in every domain; removal only through admin or staff.
6. **Stopwords and pointing words** (English and Spanish, in `neurons/consult.py` on the branch) count as language, not business knowledge. Moving them to `neurons/lang/*.json` is a small P1 item.
5. **ai-waiter-pro switch timing** (P4) depends on the host team.
