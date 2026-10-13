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

## Changes needed

Written in step 4.

## Intentional divergences

Written in step 4.
