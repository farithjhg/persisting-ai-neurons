# Design audit: the code against the original proposal

This audit compares the current code with the original design proposal for the virtual waiter, requirement by
requirement, and lists the code changes needed to close the gaps. The requirements (R01–R33) are frozen in
`.harness/GOAL.md`: the three kinds of memory, the flow of a visit, facts vs experience, the backend parts, the
AI-NEURON lessons the proposal said it would reuse, the project vision, and the open questions it raised.

## Summary

Written in step 4, once every requirement has been audited.

## Method

**Base.** Branch `claude/amazing-pasteur-96iu4t` at commit `8d228ee`. No code was changed for this audit.

**How each requirement was checked.**

1. Find the code path that implements it and read it. Every verdict cites the lines as `path:line`.
2. Find the test that exercises it, when there is one.
3. Where reading the code left doubt, run a probe: a short script that drives the real waiter and records what
   actually happens. The observed result is quoted in the row's Notes column. Probes don't modify the
   repository. The ones used:
   - **Service stages:** list the stages and order a dessert before anything else (R10, R11).
   - **Asking for a person:** a customer asks to speak to a human (R24).
   - **Personal data:** a customer types a card number and a phone number; check whether they reach the LLM
     request and the log on disk (R26).
   - **Money:** inspect the type and arithmetic of bill amounts (R15).
   - **Imports and limits:** search for a point-in-time replay, for imports outside the standard library, and
     for any limit on LLM calls (R18, R27, R30).
4. Judge the requirement as the proposal stated it, not as later decisions reshaped it. When a later decision
   intentionally changed a requirement, the verdict is DIVERGES and the decision is recorded under
   "Intentional divergences".

**Verdicts.**

| Verdict | Meaning |
|---|---|
| IMPLEMENTED | Built as proposed, with evidence in the code (and usually a test) |
| PARTIAL | Built, but part of what the proposal described is missing |
| DIVERGES | Built differently from the proposal, or contrary to it |
| MISSING | Not built |
| DEFERRED | An open question the proposal raised, tracked but deliberately not built yet |

Two tie-break rules: a requirement that is both built differently and incomplete is DIVERGES, with the gap in
its notes; an open question that is neither tracked nor decided is MISSING.

Every PARTIAL, DIVERGES or MISSING requirement has an entry under "Changes needed", with files, effort
(S = under a day, M = a few days, L = a week or more) and risk. For an intentional divergence that should stay
as it is, the entry says so: "keep as is", with the effort and risk of keeping it.

## Requirement-by-requirement

| Id | Requirement | Verdict | Evidence | Notes |
|---|---|---|---|---|
| R01 | Restaurant knowledge graph of facts, entered by the restaurant, permanent | IMPLEMENTED | `waiter_brain/restaurant.py:104` (`seed`), `waiter_brain/restaurant.py:39` (menu), `waiter_brain/graph.py:31` (FACT layer), `waiter_brain/admin.py:7` (staff create dishes), `tests/test_orchestrator.py:192` | Dishes, ingredients, allergens, wines and beers are FACT nodes, seeded once and upgraded by knowledge version. Since the CRUD work, staff can also add or change them through the admin API, and a new dish is understood at once. The initial menu still lives in code constants rather than a file the restaurant edits |
| R02 | Visit graph per table, from arrival to payment, archived after the visit | IMPLEMENTED | `waiter_brain/waiter.py:57` (`open_visit`), `waiter_brain/waiter.py:160` (every turn), `waiter_brain/orchestrator.py:105` (`store_away`), `tests/test_orchestrator.py:43` | Each visit is a subgraph of utterances, order lines, suggestions and feedback. Once paid and learned from, and after a day unused, the orchestrator moves it to cold storage, and `recall` restores it intact |
| R03 | Learned weighted links strengthened when accepted, weakened when declined | IMPLEMENTED | `waiter_brain/consolidation.py:6` (+0.5 / −0.3 / +0.2), `waiter_brain/graph.py:171` (`reinforce`), `tests/test_waiter.py:87` | Hebbian updates when the visit closes. Validated: three guests choosing Rioja make it overtake the sommelier's Malbec. Declining is only inferred from "no" or from ordering something else, never from why |
| R04 | Unused learned links fade slowly | IMPLEMENTED | `waiter_brain/graph.py:284` (`effective_weight`, 30-day half-life), `tests/test_waiter.py:113` | Fading is computed at read time, so nothing has to run for weights to fade. Since the orchestrator, links that fade to almost nothing are also pruned |
| R05 | The visit opens on arrival with a greeting | IMPLEMENTED | `waiter_brain/waiter.py:75` (`scan`), `waiter_brain/waiter.py:57` | Arrival is the QR scan. The greeting now also asks about allergies, a later decision that strengthens it |
| R06 | Each message understood into intent plus entities | IMPLEMENTED | `waiter_brain/llm.py:157`, `waiter_brain/nlu.py:34` (`Intent`), `tests/test_nlu.py:39` | Claude by default, the keyword matcher as fallback. Entities are dishes with quantities, allergens, wine or beer, course and sentiment |
| R07 | Each message written into the visit graph | IMPLEMENTED | `waiter_brain/waiter.py:106` (`handle`), `waiter_brain/waiter.py:112` (mentions), `waiter_brain/waiter.py:227` (allergies), `tests/test_waiter.py:44` | Both sides of the conversation are utterance nodes, linked to the dishes and allergens they mention; orders, suggestions and feedback are nodes too |
| R08 | Answers and recommendations come from facts plus learned links | IMPLEMENTED | `waiter_brain/recommender.py:19` (`rank`: prior + learned), `waiter_brain/waiter.py:373` (allergen answers), `waiter_brain/waiter.py:283` | Descriptions and allergen answers come from facts only; recommendations add learned weights to the sommelier's pairing |
| R09 | Hard allergen check on everything recommended or served | IMPLEMENTED | `waiter_brain/recommender.py:21`, `waiter_brain/waiter.py:438` (orders), `waiter_brain/waiter.py:298` (every recorded suggestion), `tests/test_safety.py:25` | Three independent checks: ranking, ordering, and the guard on any suggestion. Tested over every pair of allergies × every dish × every course. Cross-contamination ("may contain traces") isn't modelled; that's a later concern, not part of this requirement |
| R10 | Stages DRINKS → STARTERS → MAINS → DESSERT → COFFEE → BILL | PARTIAL | `waiter_brain/restaurant.py:88` (`STAGES`) | Probe: the stages are `GREETING, ALLERGIES, DRINKS, STARTERS, MAINS, DESSERT, BILL, PAID`. **COFFEE is missing**, and there's nothing on the menu to serve at that stage |
| R11 | The service stages are a graph; the waiter adapts when guests go out of order | DIVERGES | `waiter_brain/restaurant.py:166` (order comes from a number), `waiter_brain/restaurant.py:135` (`next` links written, never read), `waiter_brain/waiter.py:272`, `waiter_brain/proactive.py:137` (check-back and refill) | The stages are stored as nodes with `next` links, but navigation uses a numeric `order` and only ever moves forward. Probe: a sorbet ordered first jumps straight to BILL ("Can I get you anything else, or shall I bring the bill?"); a main ordered afterwards stays at BILL. The proactive check-back and refill add some loops around the meal, but the flow itself is a straight line |
| R12 | Paying closes the visit and triggers consolidation | IMPLEMENTED | `waiter_brain/waiter.py:561` (`_on_pay`), `waiter_brain/waiter.py:566`, `waiter_brain/consolidation.py:25`, `tests/test_waiter.py:101` | Learned from exactly once. Since the orchestrator, a visit that misses consolidation (a crash after payment) is caught up on the next cycle |
| R13 | Allergen information never learned; comes from dish → ingredient → allergen | IMPLEMENTED | `waiter_brain/safety.py:6` (`allergens_of`), `tests/test_safety.py:16` | Allergens are FACT links only. No code path writes an allergen link from a conversation |
| R14 | Learned links only rank already-safe options | IMPLEMENTED | `waiter_brain/recommender.py:21` (filter before ranking), `tests/test_safety.py:36` | Tested: pumping the brownie's learned weight to the maximum makes it the top dessert, yet it is never offered to a nut-allergy table |
| R15 | Prices and the bill are exact records | PARTIAL | `waiter_brain/waiter.py:445` (price frozen on the order line), `waiter_brain/waiter.py:125` (`bill`), `tests/test_waiter.py:56` | The price at order time is recorded and the bill is computed from records, never learned. But amounts are binary floating-point numbers rounded with `round(…, 2)`. Probe: every menu price, `unit_price`, subtotal and total is a `float` (sorbet 5.5 + ribeye 24.0 → total 29.5). Today's totals come out right, but floats can't hold most cent values exactly (for example `0.1 + 0.2 = 0.30000000000000004`), so "exact" money should be whole cents or `Decimal`. A close call: records, not guesses, is fully met; only the representation falls short |
| R16 | Graph engine: nodes, typed links, weights, timestamps, traversal | IMPLEMENTED | `waiter_brain/graph.py:62` (`Edge`: weight, `updated_at`, count), `waiter_brain/graph.py:166`, `waiter_brain/graph.py:265` (`find`), `waiter_brain/graph.py:294` (`paths`), `tests/test_graph.py:55` | Plus CRUD, layers, activity and snapshots added later. There's no schema for node types: any type string is accepted |
| R17 | Append-only event log plus periodic snapshots | IMPLEMENTED | `waiter_brain/graph.py:186` (write before apply), `waiter_brain/store.py:43` (append), `waiter_brain/store.py:121` (`compact`: snapshot), `waiter_brain/orchestrator.py:40`, `tests/test_crud.py:85` | Snapshots are taken when the orchestrator removes something or the log passes 5,000 events, not on a fixed timer. That meets "periodic" in effect |
| R18 | Rebuild the brain, or replay it to any point in time | PARTIAL | `waiter_brain/store.py:132` (`open_brain`: rebuild), `waiter_brain/store.py:129` (compaction empties the log), `tests/test_graph.py:66` | Rebuilding works and is tested, including mid-visit. **Replaying to an earlier point in time doesn't exist**: no function replays up to a time or sequence number. And compaction (required for deletes and forgetting) discards the history such a replay would need. Probe: a search for any "as of" or replay-until API found none |
| R19 | Visit manager: many tables at once, each with its own graph and stage | IMPLEMENTED | `waiter_brain/waiter.py:103` (`open_visits`), `waiter_brain/graph.py:82` (one lock), `tests/test_waiter.py:68` | Two tables served from parallel threads don't mix. All tables share one lock in one process, which is fine for one restaurant |
| R20 | Understanding and reply layer | IMPLEMENTED | `waiter_brain/llm.py:157` (understand), `waiter_brain/waiter.py:311` (`_pitch`), `waiter_brain/waiter.py:329` (`_bill_text`), `waiter_brain/waiter.py:356` | Understanding: Claude with keyword fallback. Replies: templates filled from graph answers, which keeps every word traceable to the graph. The proposal allowed an LLM "mouth" but didn't require one |
| R21 | Recommendation engine: safe candidates ranked by learned links | IMPLEMENTED | `waiter_brain/recommender.py:19`, `waiter_brain/recommender.py:21`, `tests/test_waiter.py:87` | Ranked by sommelier prior plus learned pairing, or by learned popularity when there's no dish to pair with. It always picks the current favourite and never explores the runner-up (open question 2 in the validation doc) |
| R22 | Consolidation job when a visit closes | IMPLEMENTED | `waiter_brain/consolidation.py:25`, `waiter_brain/consolidation.py:29` (once only), `waiter_brain/waiter.py:566` | Runs inside payment rather than as a separate job; the orchestrator catches up any visit it missed |
| R23 | API for the customer channel (phone via QR code, tablet, or voice) | PARTIAL | `waiter_brain/server.py:83` (`GET /t/<token>`), `waiter_brain/server.py:90` (poll messages), `waiter_brain/server.py:123` (send a message) | A JSON API for text, used by the HTTP customer agent. There's **no page for the guest's phone** (scanning the QR link returns JSON) and **no voice**. The API itself is channel-neutral, so both are front-ends on top of it |
| R24 | API for staff: kitchen tickets, "call a human waiter" | PARTIAL | `waiter_brain/waiter.py:551` (complaint sets `needs_staff`), `waiter_brain/orchestrator.py:191` (`needs_attention`) | Staff can see tables needing attention in the awareness report. But **there are no kitchen tickets** (orders reach nobody in the kitchen), and **a guest can't ask for a person**. Probe: "Can I speak to a human, please?" → intent `unknown`, "Sorry, I didn't quite catch that" |
| R25 | Local-first: raw data stays on the restaurant's machine | DIVERGES | `waiter_brain/server.py:194` (Claude is the default), `waiter_brain/llm.py:167` (the request), `waiter_brain/llm.py:124` | The brain and its files stay local. But with the default `--nlu llm`, **every customer message, plus the last 6 turns of conversation, is sent to Anthropic's cloud API**. That follows from the decision to use a cloud LLM first; `--nlu rules` keeps everything local |
| R26 | Sanitize secrets and personal data before sending to an LLM | MISSING | `waiter_brain/llm.py:110` (`_context_text` copies text verbatim), `waiter_brain/waiter.py:166` (utterance text stored verbatim) | Probe: a guest typed "I'll pay with card 4111 1111 1111 1111, call me on 555-0100". **The card number reached the LLM request and was written to `events.jsonl`.** Nothing masks card numbers, phone numbers or emails, in the LLM request or on disk |
| R27 | Loop detection that stops runaway automated behaviour | PARTIAL | `waiter_brain/proactive.py:155` (each move once per visit), `waiter_brain/proactive.py:21` (unanswered suggestions lapse), `waiter_brain/customer.py:339` (simulator step cap) | Proactive moves can't loop: each fires at most once per visit, only on a quiet table. But there's **no limit on LLM calls**: no per-visit budget, no rate limit, and nothing stops a client that keeps sending messages. Probe: no budget or rate setting exists anywhere in the code |
| R28 | Digests: human-readable summaries of recent activity | PARTIAL | `waiter_brain/orchestrator.py:166` (`awareness`), `simulate.py:81` (service report) | The awareness report summarises the brain's *state*: memory, active neurons, synapses, dormant dishes, tables needing a human. There's **no digest of activity over a period**: covers, takings, complaints, suggestions accepted, messages not understood. "Not understood" messages are recorded but reported nowhere |
| R29 | Knowledge generated as graph neurons with every interaction, persisting across restarts | IMPLEMENTED | `waiter_brain/waiter.py:166` (utterance neurons), `waiter_brain/waiter.py:112` (links to what they mention), `waiter_brain/store.py:132`, `tests/test_waiter.py:130` | Every message, order, suggestion and comment becomes neurons, is persisted before being applied, and survives restarts; learned synapses carry the lessons across visits |
| R30 | No external libraries: everything on the standard library | DIVERGES | `waiter_brain/llm.py:136`, `waiter_brain/customer.py:215` | The brain, storage, server and orchestrator use only the standard library, and the tests run without the SDK (`tests/test_llm.py:11` imports it only if it is installed). The LLM layers import the official Anthropic SDK (lazily, only when Claude is used). This followed the decision to use an LLM, and the reference guidance to call Claude through its SDK. The SDK could be replaced by HTTP calls with `urllib` if the rule should hold strictly |
| R31 | Returning customers recognised, with consent | DEFERRED | `docs/DESIGN_VALIDATION.md:254`, `README.md:433` | Tracked as an open question; not built. Every visit is anonymous |
| R32 | Several diners per table: separate orders and allergies, split bill | DEFERRED | `docs/DESIGN_VALIDATION.md:256`, `README.md:432` | Tracked as an open question; not built. A second phone joins the same visit, but allergies apply to the whole table and there's one bill |
| R33 | Payment: hand-off to a payment system, or bill only | DEFERRED | `docs/DESIGN_VALIDATION.md:269`, `waiter_brain/nlu.py:131`, `waiter_brain/waiter.py:561` | Tracked only weakly: the validation doc notes that real payment processing is absent, but the choice between a hand-off and bill-only is never stated as a decision. Today it's bill only: saying "card" or "cash" closes the visit as paid, with nothing actually processed |

## Changes needed

Written in step 4.

## Intentional divergences

Written in step 4.
