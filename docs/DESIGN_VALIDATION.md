# Virtual waiter: design validation prototype

A throwaway-quality prototype, Python standard library only (the optional LLM layer
uses the Anthropic SDK), built to test whether
the "persisting neurons" design covers everything a virtual waiter needs before
the design is accepted.

```
python3 demo.py                                   # 5 nights, 2 restarts, an allergy guest
python3 -m unittest discover -s tests -t tests    # 113 tests
python3 simulate.py                               # customer agents dine with the waiter
python3 demo.py --llm                             # same, with Claude understanding the customers
python3 -m examples.waiter_brain.server --brain ./brain    # JSON API on :8000 (Claude; --nlu rules for offline)
```

## What was built

| Design element | Module | Proven by |
|---|---|---|
| Knowledge graph with 3 layers: FACT, EPISODIC, LEARNED | `graph.py` | `test_graph.py` |
| Append-only event log; the brain is rebuilt by replay ("wake up") | `store.py` | `PersistenceTest`, `WakeUpTest` |
| Curated restaurant knowledge: menu, ingredients, allergens, sommelier pairings, service flow | `restaurant.py` | `test_safety.py` |
| "Ears": text → intent, behind a swappable `Understander` interface; vocabulary read from the graph | `nlu.py` | `test_nlu.py` (27 phrasings) |
| Allergen guard: answers only from FACT traversals | `safety.py` | exhaustive test over every allergy pair × dish × category |
| Recommender: safe candidates ranked by prior + learned weight | `recommender.py` | `LearningTest` |
| Consolidation when the bill is paid: Hebbian strengthen/weaken, applied once | `consolidation.py` | `LearningTest` |
| Learned links fade when unused (30-day half-life) | `graph.py` | `test_unused_experience_fades` |
| Visit lifecycle from arrival to payment; many tables at once | `waiter.py` | `VisitFlowTest` |
| HTTP API | `server.py` | `test_server.py` |

The tests were checked by deliberately breaking the code. Disabling the allergen
guard, the aperitif rule, learn-once, decay, replay or frozen prices each makes
the suite fail.

## What the demo shows

1. **A full visit.** Drinks → starter (with "what's in it?") → main → a wine
   suggested proactively → allergen question → no dessert → bill → payment.
2. **Learning beats the sommelier's prior.** The sommelier ranks Malbec above
   Rioja with the ribeye. Guests keep choosing Rioja, so by night 4 the waiter
   leads with Rioja and explains why: "it has become a real favourite with
   guests who order the Ribeye Steak."
3. **Waking up.** The process stops and a new one replays `events.jsonl`. The
   learned weights are identical.
4. **A conversation survives a crash.** A visit is interrupted mid-meal, right
   after the waiter suggested a wine. After the restart, the customer's "Yes
   please" answers that pre-crash suggestion, and the bill includes everything
   ordered before the crash.
5. **Safety.** A nut-allergy guest sees unsafe dishes flagged, gets correct
   "is this safe for me?" answers, and is refused an unsafe order with a safe
   alternative. A test pumps the brownie's learned weight to the maximum: it
   becomes the top dessert, yet is still never offered to a nut-allergy table.

## Design flaws the prototype caught (fixed)

| Found | Why it matters | Fix |
|---|---|---|
| Beers ordered *before* the steak strengthened the "steak pairs with beer" link | Co-occurrence alone is not pairing; the brain was learning noise | Order lines record their conversation turn; only items ordered at or after a dish count |
| "Is the pear salad safe for me?" was handled as an **order** | The guard caught it, but a question became an action | Questions mentioning a dish never place orders; "safe for me" checks the declared allergies |
| Order and recommendation ids sorted as text (`o10` < `o2`) | Order history would scramble after 9 lines | Zero-padded ids, plus a test with 12 lines |
| A scripted customer saying "no" to every first suggestion made the ranking flip back and forth | Accept/reject is a noisy signal | Not a code bug; see open question 2 |

## Decisions taken

### 1. An LLM understands the customers (`examples/waiter_brain/llm.py`)

Claude (`claude-opus-5-5`) turns each customer message into an intent. It is the
waiter's ears only: it never speaks to the customer and never decides what is safe.

| Guarantee | How |
|---|---|
| It cannot invent dishes or allergens | Structured output: the JSON schema lists the exact item and allergen ids currently in the graph. A new dish on the menu appears in the schema with no code change |
| Its output is checked again | Every id, intent and quantity is validated against the graph |
| The waiter keeps working when the API doesn't | On an error, refusal, truncation or invalid JSON, the rule-based matcher answers that message. Each utterance records who understood it (`llm`, `rules` or `fallback`), and `GET /brain` reports the counts |
| An allergy is never missed by one layer alone | The rule-based detector always runs too. If either layer hears an allergy, it is declared |
| It understands in context | It receives the service stage, the waiter's pending suggestion, the open question, declared allergies and the last 6 turns |
| Refusals are rescued | Server-side fallback (`fallbacks: "default"`) retries a declined request on another model |
| The cost stays low | `effort: "low"`; the stable part of the prompt (rules plus menu) is cached |

It runs on Anthropic's cloud API. A local model can replace it later behind the
same `Understander` interface, with the same validation, fallback and safety net.

### 2. The waiter asks about allergies at greeting

A new `ALLERGIES` stage follows `GREETING`. Each visit records `allergy_check`:
`pending`, `none` or `declared`.

- "No", "none", "no allergies" (also inside an order: "No allergies, two beers") → `none`.
- "Yes" → "Which allergy should I note?" → "Nuts" → `declared`.
- If the table skips the question, the waiter asks once more, **instead of** the
  next-course question, so there's only ever one question on the table. A plain
  "no" then answers the allergy question, not the course. After two tries the
  visit stays `pending`, ready to surface to staff.
- "No allergies" never erases an allergy that was already declared.
- Brains on disk from before this change are upgraded on wake-up (knowledge
  version 2), exactly once.

### Bugs implementing them exposed (fixed)

| Found | Fix |
|---|---|
| A reminder plus the next-course question in one reply: the customer's "no" skipped the starter and the allergy question was lost | One question at a time; "no" answers the open allergy question |
| "No allergies, two Estrellas" was read as an allergy declaration ("allergies" matched) | A negation wins over the allergy word |
| "We'll have the salad, my son is allergic to nuts" slipped past the safety net (the rules saw a question) | Any mention of an allergy with a named allergen declares it, whatever else the sentence asks |
| A bare "Nuts" in answer to "which allergy?" was not understood | Allergens named while the allergy question is open are declared |

Every one of these safety rules is guarded by a test, and each was checked by
deliberately breaking it: the suite fails.

### Not yet verified against the live API

This container has no Anthropic credentials, so the LLM path was tested with a
fake client and with the real SDK against a local stand-in server, which checks
the exact request that goes over the wire. Before relying on it: run
`python3 demo.py --llm` with credentials, and build a small set of real customer
phrasings to measure how often the LLM is right.

### 3. Customer agents and a proactive waiter

**Seating by QR code.** Each table has a QR code holding an unguessable token
(`GET /t/<token>`). Scanning seats the guest at that table. A second phone
scanning the same table joins the open visit, and the table is free again once
the bill is paid. Tables were added to brains on disk as knowledge version 3.

**Customer agents** (`examples/waiter_brain/customer.py`, `simulate.py`). An agent has a
persona and a mind. On each turn it decides to *say* something, *wait* (browse,
chat, eat) or *leave*.

| Personas | Minds | Channels |
|---|---|---|
| `regular`: beer, steak, takes the wine pairing<br>`nut_allergy`: checks every dish<br>`indecisive`: goes quiet and follows advice<br>`unhappy`: the steak arrives cold | `ScriptedMind`: deterministic and offline<br>`LLMMind`: Claude role-plays the persona | `InProcessChannel`: simulated clock, an hour-long dinner in a second<br>`HttpChannel`: a real HTTP client, like the phone that scanned the QR code |

A guest who is ignored for 45 minutes calls the waiter over ("Excuse me, could I
get the bill?"). The simulator reports each call as a proactivity failure.

**The proactive waiter** (`examples/waiter_brain/proactive.py`). In the server, a service
loop "walks the floor" every second. Each rule fires only after the table has
been quiet for a while (it never interrupts) and at most once per visit:

| Rule | What a real waiter does |
|---|---|
| `settle_in` | Table hasn't answered the greeting: "No rush. Let me know about allergies and drinks when you're ready." |
| `help_choose_drink` / `_starter` / `_main` | Table is stuck on a course: suggests something safe and popular. They can just say "yes" |
| `check_back` | 4 minutes after the main lands: "How is the Ribeye?" Skipped if the guest already said |
| `refill` | A glass has been empty for 25 minutes during the meal: "Another Malbec?" |
| `offer_dessert` | Only once the main course is finished. While it's cooking, the waiter says "I'll have that out to you shortly" instead |
| `offer_bill` | Dessert finished, or dessert offered and left unanswered: "Anything else, or shall I bring the bill?" |

Food has a simulated kitchen (prep and eating times per course); a real
deployment takes "served" from the kitchen system. Proactive suggestions are
ordinary recommendations, so a "yes please" is learned from like any other.

**New learned knowledge.** Every order and every comment on a dish adjusts the
restaurant's `popular` link to it. That's how the waiter can say "a real
favourite tonight". Comments come from a new `feedback` intent; a complaint
alerts staff and lowers the dish.

**Bugs the customer agents found (fixed):**

| Found | Fix |
|---|---|
| The nut-allergy guest heard "Yes, the brownie contains nuts" and was then left waiting forever | An unsafe answer comes with a safe alternative ("The Lemon Sorbet is safe for you, if you'd like that instead?") |
| A guest who never answered "another cola?" blocked dessert and the bill for the rest of the evening | Unanswered suggestions lapse after 10 quiet minutes |
| "The steak is a bit cold" was read as a question about the dish ("is"), so the complaint was lost | A question needs a question mark or a leading question word; feedback is checked first |
| The waiter asked about dessert right after taking the main course | Dessert is offered after the main is finished |
| Repeated "no thanks" to wine produced suggestion after suggestion | One alternative at most for a pairing; none for unprompted suggestions ("Of course, take your time.") |

Result: all four personas complete their meal, nobody has to call the waiter,
the nut-allergy guest is never served nuts, and the complaint reaches staff.
This holds over real HTTP too, with the server's service loop driving the
proactive moves.

### 4. Full CRUD and a memory orchestrator

**Where the neurons live.** A brain directory holds `events.jsonl`, an append-only
log written before each change is applied; `snapshot.json`, the whole active brain
at a sequence number; and `archive/`, cold storage. Waking up loads the snapshot,
then replays only the events after it. A crash between writing a snapshot and
emptying the log is safe, because those events are skipped by sequence number.

**CRUD** (`graph.py`, and over HTTP in `admin.py`, behind an admin token):

| | Graph | Admin API |
|---|---|---|
| Create | `add_node`, `add_edge` | `POST /admin/nodes`, `POST /admin/edges` |
| Read | `node`, `find`, `out`, `inn`, `edge`, `paths` | `GET /admin/nodes[/<id>]` (active or cold, with synapses and activity), `GET /admin/edges` |
| Update | `set_props`, `unset_props`, `update_edge`, `reinforce` | `PATCH /admin/nodes/<id>` (`null` removes a property), `PATCH /admin/edges` |
| Delete | `delete_node` (with `cascade`), `delete_edge` | `DELETE /admin/nodes/<id>?cascade=true`, `DELETE /admin/edges` |

Integrity rules:
- A node with synapses can't be deleted without `cascade`.
- A fact that visit history refers to (a dish someone ordered or asked about) can
  only be **retired**, by removing its `serves` link, never deleted.
- An allergen still linked to food can't be deleted, because a cascade would
  silently make every dish containing it look safe.
- Learned weights set through the API are clamped to the learned range.

A delete is permanent in memory immediately, and on disk once the log is
compacted. The orchestrator compacts whenever it removes something.

**Activity.** Neurons record when they last took part in serving a guest: a dish
mentioned or ordered, a synapse used for a recommendation, an allergen checked.
It's kept in memory and written to the log in batches each cycle.

**The orchestrator** (`orchestrator.py`) runs in the server every 10 minutes and
on demand (`POST /admin/cycle`, or `python3 -m examples.waiter_brain.orchestrator --cycle`):

| Step | Rule (configurable `Policy`) |
|---|---|
| Consolidate | Any paid visit never learned from (e.g. a crash right after payment) |
| Store away | A closed, learned-from visit unused for 1 day moves to cold storage; `recall` brings it back, and a recalled visit counts as used now |
| Prune | A learned synapse below 0.05 and unused for 60 days is deleted |
| Forget | A stored-away visit older than 90 days is deleted. `forget_visit` erases one on request (GDPR) and compacts at once; what was learned from it stays |
| Compact | Whenever something was removed, or the log passes 5,000 events |

The menu and allergens are never stored away or pruned automatically, because
they're the source of truth for safety. Dormant menu items are only reported.

**Awareness** (`GET /admin/awareness`) is the brain's report on itself:
- active memory per layer and how much is stored away;
- the most active neurons, the strongest and the fading synapses;
- dormant menu items;
- open visits that need a human (a complaint, or allergies never confirmed);
- the policy and what the last cycle did.

**Bugs this work found (fixed):**

| Found | Fix |
|---|---|
| Visit numbers came from counting visits, so archiving or deleting one would have reused a number | A persistent counter on the restaurant node |
| Batched activity was never cleared, so every cycle would have rewritten all of it | Cleared once written |
| The crash-replay test couldn't tell whether events were applied twice, because weight updates set absolute values | The test also compares each synapse's update counter, which a double apply bumps |

## Open questions the design must answer before acceptance

1. ~~**Understanding real customers is the weakest link.**~~ *Decided: an LLM (above).* The keyword matcher
   needed fixes for phrasings as simple as "Can I see the desserts?". Real
   guests will be far more varied, and multilingual. Options:
   - **(a)** an LLM as "ears and mouth", constrained to return only ids that
     exist in the graph. This needs an external service, which conflicts with
     the from-scratch rule.
   - **(b)** a guided interface: buttons and menu taps plus free text.
   - **(c)** grow the matcher from the `unknown` utterances the brain already
     records.

   This is the biggest decision.
2. **Learning signal quality.** A "no" might mean "too expensive" rather than
   "bad pairing". Two additions would help:
   - Record *why* a suggestion was declined, when the customer says so.
   - **Exploration.** Today the waiter always pitches its current favourite,
     so it never learns about the others ("rich get richer"). It should
     sometimes suggest the runner-up.
3. **Learning is one global brain.** It has no notion of context such as time
   of day, season or party size, and no returning-customer memory. Remembering
   individual customers needs identity and consent (GDPR).
4. **Tables with several diners.** Allergies apply to the whole table (safe but
   over-restrictive), orders aren't per seat, and there are no split bills. The
   graph handles this naturally (`visit -has_guest-> guest -declares_allergy->`),
   but the conversation needs to know who is speaking.
5. **Allergy policy needs the restaurant's rules.** *Partly decided: the waiter now asks at greeting.*
   - The waiter should **ask about allergies at greeting**. Missing a
     declaration is the most dangerous failure, and today it only knows about
     an allergy if the guest volunteers it.
   - Who confirms with the kitchen when an allergy is declared after the dish
     is already cooking?
   - Cross-contamination ("may contain traces of") is not modelled.
6. **Kitchen and staff are missing.** Orders should become kitchen tickets, and
   the guest needs a "call a human waiter" handoff. Tax, tips, discounts and
   real payment processing are also absent.
7. **The service flow is a straight line.** *Partly addressed: proactive rules now add loops (a refill, check-backs).* Ordering dessert first jumps
   straight to BILL. Real service loops: second rounds, coffee, a late
   starter. The flow should be a graph with more transitions.
8. ~~**Storage growth and deletion.**~~ *Addressed: full CRUD, snapshots and compaction, and the memory orchestrator (above).*
   - After just 5 demo visits, 77% of events are episodic, and the share keeps
     climbing because the fact layer stays fixed. The log needs snapshots, compaction, and
     archiving of closed visits once consolidated, plus a retention policy:
     transcripts are personal data.
   - The graph has no delete or tombstone operation. A dish leaving the menu
     needs an "active" flag, so its learned history stays valid.
9. **Scale.** The design is one process with a single lock, and visit ids come
   from a counter. That's fine for one restaurant, but several processes or
   locations would need a different id scheme and coordination.

## Audit against the original proposal

[DESIGN_AUDIT.md](DESIGN_AUDIT.md) checks the code against each of the 33 requirements in the original design
proposal: 19 implemented, 7 partial, 3 diverging (2 of them intentional), 1 missing (masking personal data before it
reaches the LLM), and 3 open questions. It lists the changes needed in priority order.

## Verdict

The core holds up:
- The three-layer separation (facts never learned, experience never trusted
  for safety).
- The event log as the single source of truth.
- Learning only when a visit closes, and only once.
- The safety check runs before ranking.

The prototype ran a whole meal end to end, learned a real preference, and
survived two restarts. Questions 1 and 5 are now decided (an LLM for
understanding, allergies asked at greeting). Still to decide before acceptance:
question 2 (learning signal and exploration), and the rest of question 5 (kitchen
confirmation, cross-contamination). The rest can be phased in.
