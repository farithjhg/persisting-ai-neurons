# Design audit: the code against the original proposal

This audit compares the current code with the original design proposal for the virtual waiter, requirement by
requirement, and lists the code changes needed to close the gaps. The requirements (R01–R33) are frozen in
`.harness/GOAL.md`: the three kinds of memory, the flow of a visit, facts vs experience, the backend parts, the
AI-NEURON lessons the proposal said it would reuse, the project vision, and the open questions it raised.

> **Status since the audit (2026-10-14).** Changes 1 and 2 are implemented:
> - **Change 1 (R26).** Guest messages are masked (`examples/waiter_brain/privacy.py`) before they reach Claude or the
>   disk: card numbers, phone numbers and email addresses become `[card]`, `[phone]` and `[email]`. The `table`
>   value of a new visit is masked too, and a typed card number is never taken as payment.
> - **Change 2 (R24).** "Can I speak to a human?" is the `call_staff` intent in both understanding layers and
>   raises a staff alert. Every order line creates a kitchen ticket; the token-protected staff API
>   (`examples/waiter_brain/staff.py`, `/staff/tickets`, `/staff/alerts`) lists them and moves them along, and the
>   kitchen's real serving time drives the proactive service.
>
> R24 and R26 would now be IMPLEMENTED. The verdicts below are left as they were at the time of the audit.

## Summary

Of the 33 requirements in the original proposal:

| Verdict | Count | Requirements |
|---|---|---|
| IMPLEMENTED | 21 | R01–R09, R12–R14, R16, R17, R19–R22, R24, R26, R29 |
| PARTIAL | 6 | R10, R15, R18, R23, R27, R28 |
| DIVERGES | 3 | R11, R25, R30 |
| MISSING | 0 | |
| DEFERRED | 3 | R31, R32, R33 |

**What matches.** The core of the idea is built as proposed:
- **Three kinds of memory.** Facts, visits and learned links (R01–R04).
- **A complete visit.** From arrival to payment, every message is understood, remembered and answered (R05–R09, R12).
- **The safety line.** Facts are never learned, and learning never overrides an allergy (R13–R14). The bill is a record, not a guess, though money isn't yet exact (R15, partly).
- **The backend parts.** The graph engine, event log, visit manager, recommendation engine and consolidation (R16, R17, R19–R22).
- **The vision itself.** Knowledge persists as neurons with every interaction (R29).

**What needs to change.** In priority order:

1. **Personal data reaches the LLM and the disk (R26, MISSING).** A card number a guest types is sent to Claude
   and written to the event log. This is the most important gap: the proposal said to sanitize before anything
   reaches an LLM, and payment card data must not be stored.
2. **Guests can't ask for a person, and the kitchen gets nothing (R24, PARTIAL).** "Can I speak to a human?" isn't
   understood, and orders produce no kitchen ticket.
3. **No limit on LLM calls (R27, PARTIAL).** A client that keeps sending messages costs money without bound.
4. **The service flow is a line, not a graph (R11, DIVERGES; R10, PARTIAL).** Ordering dessert first jumps to the
   bill, the `next` links are never used, and there's no COFFEE stage.
5. **Money is stored as floating-point numbers (R15, PARTIAL).**
6. **Smaller gaps:** no page for the guest's phone (R23), no activity digest (R28), and no replay to an earlier
   point in time (R18).

Two divergences are deliberate and should stay for now: Claude in the cloud for understanding (R25), and the
Anthropic SDK in the LLM layer (R30). They're recorded below with what keeping them costs. The three open
questions (R31–R33) are still open, and the payment one has never been framed as a decision.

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
| R01 | Restaurant knowledge graph of facts, entered by the restaurant, permanent | IMPLEMENTED | `examples/waiter_brain/restaurant.py:104` (`seed`), `examples/waiter_brain/restaurant.py:39` (menu), `examples/waiter_brain/graph.py:31` (FACT layer), `examples/waiter_brain/admin.py:7` (staff create dishes), `tests/test_orchestrator.py:192` | Dishes, ingredients, allergens, wines and beers are FACT nodes, seeded once and upgraded by knowledge version. Since the CRUD work, staff can also add or change them through the admin API, and a new dish is understood at once. The initial menu still lives in code constants rather than a file the restaurant edits |
| R02 | Visit graph per table, from arrival to payment, archived after the visit | IMPLEMENTED | `examples/waiter_brain/waiter.py:57` (`open_visit`), `examples/waiter_brain/waiter.py:160` (every turn), `examples/waiter_brain/orchestrator.py:105` (`store_away`), `tests/test_orchestrator.py:43` | Each visit is a subgraph of utterances, order lines, suggestions and feedback. Once paid and learned from, and after a day unused, the orchestrator moves it to cold storage, and `recall` restores it intact |
| R03 | Learned weighted links strengthened when accepted, weakened when declined | IMPLEMENTED | `examples/waiter_brain/consolidation.py:6` (+0.5 / −0.3 / +0.2), `examples/waiter_brain/graph.py:171` (`reinforce`), `tests/test_waiter.py:87` | Hebbian updates when the visit closes. Validated: three guests choosing Rioja make it overtake the sommelier's Malbec. Declining is only inferred from "no" or from ordering something else, never from why |
| R04 | Unused learned links fade slowly | IMPLEMENTED | `examples/waiter_brain/graph.py:284` (`effective_weight`, 30-day half-life), `tests/test_waiter.py:113` | Fading is computed at read time, so nothing has to run for weights to fade. Since the orchestrator, links that fade to almost nothing are also pruned |
| R05 | The visit opens on arrival with a greeting | IMPLEMENTED | `examples/waiter_brain/waiter.py:75` (`scan`), `examples/waiter_brain/waiter.py:57` | Arrival is the QR scan. The greeting now also asks about allergies, a later decision that strengthens it |
| R06 | Each message understood into intent plus entities | IMPLEMENTED | `examples/waiter_brain/llm.py:157`, `examples/waiter_brain/nlu.py:34` (`Intent`), `tests/test_nlu.py:39` | Claude by default, the keyword matcher as fallback. Entities are dishes with quantities, allergens, wine or beer, course and sentiment |
| R07 | Each message written into the visit graph | IMPLEMENTED | `examples/waiter_brain/waiter.py:106` (`handle`), `examples/waiter_brain/waiter.py:112` (mentions), `examples/waiter_brain/waiter.py:227` (allergies), `tests/test_waiter.py:44` | Both sides of the conversation are utterance nodes, linked to the dishes and allergens they mention; orders, suggestions and feedback are nodes too |
| R08 | Answers and recommendations come from facts plus learned links | IMPLEMENTED | `examples/waiter_brain/recommender.py:19` (`rank`: prior + learned), `examples/waiter_brain/waiter.py:373` (allergen answers), `examples/waiter_brain/waiter.py:283` | Descriptions and allergen answers come from facts only; recommendations add learned weights to the sommelier's pairing |
| R09 | Hard allergen check on everything recommended or served | IMPLEMENTED | `examples/waiter_brain/recommender.py:21`, `examples/waiter_brain/waiter.py:438` (orders), `examples/waiter_brain/waiter.py:298` (every recorded suggestion), `tests/test_safety.py:25` | Three independent checks: ranking, ordering, and the guard on any suggestion. Tested over every pair of allergies × every dish × every course. Cross-contamination ("may contain traces") isn't modelled; that's a later concern, not part of this requirement |
| R10 | Stages DRINKS → STARTERS → MAINS → DESSERT → COFFEE → BILL | PARTIAL | `examples/waiter_brain/restaurant.py:88` (`STAGES`) | Probe: the stages are `GREETING, ALLERGIES, DRINKS, STARTERS, MAINS, DESSERT, BILL, PAID`. **COFFEE is missing**, and there's nothing on the menu to serve at that stage |
| R11 | The service stages are a graph; the waiter adapts when guests go out of order | DIVERGES | `examples/waiter_brain/restaurant.py:166` (order comes from a number), `examples/waiter_brain/restaurant.py:135` (`next` links written, never read), `examples/waiter_brain/waiter.py:272`, `examples/waiter_brain/proactive.py:137` (check-back and refill) | The stages are stored as nodes with `next` links, but navigation uses a numeric `order` and only ever moves forward. Probe: a sorbet ordered first jumps straight to BILL ("Can I get you anything else, or shall I bring the bill?"); a main ordered afterwards stays at BILL. The proactive check-back and refill add some loops around the meal, but the flow itself is a straight line |
| R12 | Paying closes the visit and triggers consolidation | IMPLEMENTED | `examples/waiter_brain/waiter.py:561` (`_on_pay`), `examples/waiter_brain/waiter.py:566`, `examples/waiter_brain/consolidation.py:25`, `tests/test_waiter.py:101` | Learned from exactly once. Since the orchestrator, a visit that misses consolidation (a crash after payment) is caught up on the next cycle |
| R13 | Allergen information never learned; comes from dish → ingredient → allergen | IMPLEMENTED | `examples/waiter_brain/safety.py:6` (`allergens_of`), `tests/test_safety.py:16` | Allergens are FACT links only. No code path writes an allergen link from a conversation |
| R14 | Learned links only rank already-safe options | IMPLEMENTED | `examples/waiter_brain/recommender.py:21` (filter before ranking), `tests/test_safety.py:36` | Tested: pumping the brownie's learned weight to the maximum makes it the top dessert, yet it is never offered to a nut-allergy table |
| R15 | Prices and the bill are exact records | PARTIAL | `examples/waiter_brain/waiter.py:445` (price frozen on the order line), `examples/waiter_brain/waiter.py:125` (`bill`), `tests/test_waiter.py:56` | The price at order time is recorded and the bill is computed from records, never learned. But amounts are binary floating-point numbers rounded with `round(…, 2)`. Probe: every menu price, `unit_price`, subtotal and total is a `float` (sorbet 5.5 + ribeye 24.0 → total 29.5). Today's totals come out right, but floats can't hold most cent values exactly (for example `0.1 + 0.2 = 0.30000000000000004`), so "exact" money should be whole cents or `Decimal`. A close call: records, not guesses, is fully met; only the representation falls short |
| R16 | Graph engine: nodes, typed links, weights, timestamps, traversal | IMPLEMENTED | `examples/waiter_brain/graph.py:62` (`Edge`: weight, `updated_at`, count), `examples/waiter_brain/graph.py:166`, `examples/waiter_brain/graph.py:265` (`find`), `examples/waiter_brain/graph.py:294` (`paths`), `tests/test_graph.py:55` | Plus CRUD, layers, activity and snapshots added later. There's no schema for node types: any type string is accepted |
| R17 | Append-only event log plus periodic snapshots | IMPLEMENTED | `examples/waiter_brain/graph.py:186` (write before apply), `examples/waiter_brain/store.py:43` (append), `examples/waiter_brain/store.py:121` (`compact`: snapshot), `examples/waiter_brain/orchestrator.py:40`, `tests/test_crud.py:85` | Snapshots are taken when the orchestrator removes something or the log passes 5,000 events, not on a fixed timer. That meets "periodic" in effect |
| R18 | Rebuild the brain, or replay it to any point in time | PARTIAL | `examples/waiter_brain/store.py:132` (`open_brain`: rebuild), `examples/waiter_brain/store.py:129` (compaction empties the log), `tests/test_graph.py:66` | Rebuilding works and is tested, including mid-visit. **Replaying to an earlier point in time doesn't exist**: no function replays up to a time or sequence number. And compaction (required for deletes and forgetting) discards the history such a replay would need. Probe: a search for any "as of" or replay-until API found none |
| R19 | Visit manager: many tables at once, each with its own graph and stage | IMPLEMENTED | `examples/waiter_brain/waiter.py:103` (`open_visits`), `examples/waiter_brain/graph.py:82` (one lock), `tests/test_waiter.py:68` | Two tables served from parallel threads don't mix. All tables share one lock in one process, which is fine for one restaurant |
| R20 | Understanding and reply layer | IMPLEMENTED | `examples/waiter_brain/llm.py:157` (understand), `examples/waiter_brain/waiter.py:311` (`_pitch`), `examples/waiter_brain/waiter.py:329` (`_bill_text`), `examples/waiter_brain/waiter.py:356` | Understanding: Claude with keyword fallback. Replies: templates filled from graph answers, which keeps every word traceable to the graph. The proposal allowed an LLM "mouth" but didn't require one |
| R21 | Recommendation engine: safe candidates ranked by learned links | IMPLEMENTED | `examples/waiter_brain/recommender.py:19`, `examples/waiter_brain/recommender.py:21`, `tests/test_waiter.py:87` | Ranked by sommelier prior plus learned pairing, or by learned popularity when there's no dish to pair with. It always picks the current favourite and never explores the runner-up (open question 2 in the validation doc) |
| R22 | Consolidation job when a visit closes | IMPLEMENTED | `examples/waiter_brain/consolidation.py:25`, `examples/waiter_brain/consolidation.py:29` (once only), `examples/waiter_brain/waiter.py:566` | Runs inside payment rather than as a separate job; the orchestrator catches up any visit it missed |
| R23 | API for the customer channel (phone via QR code, tablet, or voice) | PARTIAL | `examples/waiter_brain/server.py:83` (`GET /t/<token>`), `examples/waiter_brain/server.py:90` (poll messages), `examples/waiter_brain/server.py:123` (send a message) | A JSON API for text, used by the HTTP customer agent. There's **no page for the guest's phone** (scanning the QR link returns JSON) and **no voice**. The API itself is channel-neutral, so both are front-ends on top of it |
| R24 | API for staff: kitchen tickets, "call a human waiter" | PARTIAL | `examples/waiter_brain/waiter.py:551` (complaint sets `needs_staff`), `examples/waiter_brain/orchestrator.py:191` (`needs_attention`) | Staff can see tables needing attention in the awareness report. But **there are no kitchen tickets** (orders reach nobody in the kitchen), and **a guest can't ask for a person**. Probe: "Can I speak to a human, please?" → intent `unknown`, "Sorry, I didn't quite catch that" |
| R25 | Local-first: raw data stays on the restaurant's machine | DIVERGES | `examples/waiter_brain/server.py:194` (Claude is the default), `examples/waiter_brain/llm.py:167` (the request), `examples/waiter_brain/llm.py:124` | The brain and its files stay local. But with the default `--nlu llm`, **every customer message, plus the last 6 turns of conversation, is sent to Anthropic's cloud API**. That follows from the decision to use a cloud LLM first; `--nlu rules` keeps everything local |
| R26 | Sanitize secrets and personal data before sending to an LLM | MISSING | `examples/waiter_brain/llm.py:110` (`_context_text` copies text verbatim), `examples/waiter_brain/waiter.py:166` (utterance text stored verbatim) | Probe: a guest typed "I'll pay with card 4111 1111 1111 1111, call me on 555-0100". **The card number reached the LLM request and was written to `events.jsonl`.** Nothing masks card numbers, phone numbers or emails, in the LLM request or on disk |
| R27 | Loop detection that stops runaway automated behaviour | PARTIAL | `examples/waiter_brain/proactive.py:155` (each move once per visit), `examples/waiter_brain/proactive.py:21` (unanswered suggestions lapse), `examples/waiter_brain/customer.py:339` (simulator step cap) | Proactive moves can't loop: each fires at most once per visit, only on a quiet table. But there's **no limit on LLM calls**: no per-visit budget, no rate limit, and nothing stops a client that keeps sending messages. Probe: no budget or rate setting exists anywhere in the code |
| R28 | Digests: human-readable summaries of recent activity | PARTIAL | `examples/waiter_brain/orchestrator.py:166` (`awareness`), `simulate.py:81` (service report) | The awareness report summarises the brain's *state*: memory, active neurons, synapses, dormant dishes, tables needing a human. There's **no digest of activity over a period**: covers, takings, complaints, suggestions accepted, messages not understood. "Not understood" messages are recorded but reported nowhere |
| R29 | Knowledge generated as graph neurons with every interaction, persisting across restarts | IMPLEMENTED | `examples/waiter_brain/waiter.py:166` (utterance neurons), `examples/waiter_brain/waiter.py:112` (links to what they mention), `examples/waiter_brain/store.py:132`, `tests/test_waiter.py:130` | Every message, order, suggestion and comment becomes neurons, is persisted before being applied, and survives restarts; learned synapses carry the lessons across visits |
| R30 | No external libraries: everything on the standard library | DIVERGES | `examples/waiter_brain/llm.py:136`, `examples/waiter_brain/customer.py:215` | The brain, storage, server and orchestrator use only the standard library, and the tests run without the SDK (`tests/test_llm.py:11` imports it only if it is installed). The LLM layers import the official Anthropic SDK (lazily, only when Claude is used), and `requirements.txt:1` lists it as the project's one requirement. This followed the decision to use an LLM, and the reference guidance to call Claude through its SDK. The SDK could be replaced by HTTP calls with `urllib` if the rule should hold strictly |
| R31 | Returning customers recognised, with consent | DEFERRED | `docs/DESIGN_VALIDATION.md:254`, `README.md:433` | Tracked as an open question; not built. Every visit is anonymous |
| R32 | Several diners per table: separate orders and allergies, split bill | DEFERRED | `docs/DESIGN_VALIDATION.md:256`, `README.md:432` | Tracked as an open question; not built. A second phone joins the same visit, but allergies apply to the whole table and there's one bill |
| R33 | Payment: hand-off to a payment system, or bill only | DEFERRED | `docs/DESIGN_VALIDATION.md:269`, `examples/waiter_brain/nlu.py:131`, `examples/waiter_brain/waiter.py:561` | Tracked only weakly: the validation doc notes that real payment processing is absent, but the choice between a hand-off and bill-only is never stated as a decision. Today it's bill only: saying "card" or "cash" closes the visit as paid, with nothing actually processed |

## Changes needed

Ordered by priority: safety and privacy first. Each entry is sized so a follow-up task can take it on its own.

### 1. R26: mask personal data before it reaches the LLM or the disk
- **Change:** a sanitizer in a new `examples/waiter_brain/privacy.py`, applied in `Waiter.handle` before the message is
  understood or stored. It masks card numbers (Luhn-checked digit runs), phone numbers and email addresses, as
  `[card]`, `[phone]` and `[email]`. The original text is kept nowhere. The LLM request and the utterance node
  both get the masked text.
- **Files:** `examples/waiter_brain/privacy.py` (new), `examples/waiter_brain/waiter.py`, `examples/waiter_brain/llm.py`,
  `tests/test_privacy.py` (new).
- **Test:** the R26 probe becomes a test: the card number must not appear in the LLM request, in `events.jsonl` or
  in `snapshot.json`.
- **Effort:** S. **Risk:** low; the main risk is masking a harmless number, such as a quantity, so digit runs
  must be long enough and pass the Luhn check before they're treated as a card.

### 2. R24: a staff channel with kitchen tickets and "call a human waiter"
- **Change:**
  - A `call_staff` intent, in both the keyword matcher and the LLM schema ("can I speak to someone", "call the
    waiter"). It sets `needs_staff` with a reason and tells the guest a person is on the way.
  - Kitchen tickets: each placed order line becomes a `ticket` node with status `new`, `preparing` or `served`.
  - Staff endpoints, behind the admin token or a separate staff token: `GET /staff/tickets`,
    `POST /staff/tickets/<id>/served` and `GET /staff/alerts`.
  - "Served" from the kitchen replaces the simulated preparation time, which stays as the default for simulations.
- **Files:** `examples/waiter_brain/nlu.py`, `examples/waiter_brain/llm.py`, `examples/waiter_brain/waiter.py`, `examples/waiter_brain/server.py`,
  `examples/waiter_brain/proactive.py`, tests.
- **Effort:** M. **Risk:** medium. Proactive timing would depend on staff marking dishes served, so the simulated
  time must stay as the fallback.

### 3. R27: limit LLM calls
- **Change:**
  - A per-visit budget of LLM calls (for example 60), and a per-minute rate limit across the restaurant.
  - When either is exceeded, the keyword matcher answers and the message is recorded as `fallback`.
  - A circuit breaker: after several consecutive LLM failures, skip the LLM for a few minutes instead of waiting
    on each message.
  - Report the counts in the awareness report.
- **Files:** `examples/waiter_brain/waiter.py` (the per-visit count: `understand` doesn't receive the visit today),
  `examples/waiter_brain/llm.py` (rate limit and circuit breaker), `examples/waiter_brain/orchestrator.py`, `tests/test_llm.py`.
- **Effort:** S. **Risk:** low; the fallback path already exists and is tested.

### 4. R11: navigate the service flow as a graph
- **Change:**
  - Replace the numeric stage index with traversal of the `next` links.
  - Let a course ordered out of turn move the visit to that course's stage without skipping the ones still
    open. A dessert ordered first should still be followed by "anything else to start with?", not the bill.
  - Allow loops: a second round of drinks, coffee after dessert.
  - Keep `order` only for display.
- **Files:** `examples/waiter_brain/restaurant.py`, `examples/waiter_brain/waiter.py`, `examples/waiter_brain/proactive.py`, tests.
- **Effort:** M. **Risk:** medium; it changes the core of every visit, and several tests assume today's order.
  Traversal must skip the inactive `GREETING → DRINKS` link that the v2 upgrade left behind
  (`examples/waiter_brain/restaurant.py:200`), and the ALLERGIES step must still come first. Do it together with change 5.

### 5. R10: add the COFFEE stage
- **Change:** a COFFEE stage between DESSERT and BILL, coffee and tea items on the menu, and a proactive
  "Would you like a coffee?" after dessert. The new items need their ingredient → allergen facts (milk in a
  latte, for example) so the hard check covers them. Brains already on disk get a knowledge-version 4 upgrade.
- **Files:** `examples/waiter_brain/restaurant.py`, `examples/waiter_brain/proactive.py`, `tests/test_allergy_greeting.py` (the
  upgrade), `tests/test_proactive.py` (the bill now follows coffee, not dessert).
- **Effort:** S. **Risk:** low; tests that expect the bill straight after dessert change.

### 6. R15: store money as whole cents
- **Change:** prices, `unit_price`, subtotals and totals as integer cents (or `Decimal`), formatted only when
  shown. Brains already on disk need migrating: the menu (facts), and also visit data already recorded
  (`unit_price` on order lines, `paid_total`, visits in cold storage). The bill returned by the API changes format.
- **Files:** `examples/waiter_brain/restaurant.py`, `examples/waiter_brain/waiter.py`, `examples/waiter_brain/orchestrator.py` (stored-away
  visits), `examples/waiter_brain/admin.py` (add price validation), tests.
- **Effort:** S–M. **Risk:** low–medium; every place that reads a price must change in the same commit, and API
  clients see a new bill format.

### 7. R23: a page for the guest's phone
- **Change:** when a browser opens the QR link (`Accept: text/html`), serve a small chat page from the standard
  library server. The page polls `/visits/<id>/messages` and posts what the guest types; API clients keep getting
  JSON. Voice can come later, as speech-to-text in front of the same API.
- **Files:** `examples/waiter_brain/server.py`, `examples/waiter_brain/static/` (new), `tests/test_server.py`.
- **Effort:** M. **Risk:** low for the backend. A public page needs care: escape all text, and keep the token in
  the link only.

### 8. R28: an activity digest
- **Change:** `GET /admin/digest?since=` and `python3 -m examples.waiter_brain.orchestrator --digest`. A human-readable
  summary of a period: covers, takings, popular dishes, suggestions accepted and declined, complaints, tables with
  unconfirmed allergies, and the guest messages that weren't understood (the input for improving the waiter).
- **Files:** `examples/waiter_brain/orchestrator.py`, `examples/waiter_brain/admin.py`, `tests/test_orchestrator.py`.
- **Effort:** S. **Risk:** low; it only reads the graph.

### 9. R18: replay to an earlier point in time
- **Change:** `open_brain(directory, until_seq=…)` or `until_ts=…`, which stops replaying the log there. To keep
  history through compaction, keep each compacted log segment, after removing what was forgotten, instead of
  emptying the log.
- **Files:** `examples/waiter_brain/store.py`, `tests/test_crud.py`.
- **Effort:** M. **Risk:** medium, because it pulls against forgetting. A forgotten visit must be removed from
  kept segments too, so replay only ever covers what the brain is still allowed to know.

### 10. R25: keep Claude in the cloud for now, with less data sent
- **Change:** keep as is for now; it was a decision (see "Intentional divergences"). Two things reduce what
  leaves the machine: change 1 (masking), and sending fewer past turns (today 6). A local model can later
  replace Claude behind the same `Understander` interface, with the same validation, fallback and safety net.
- **Files:** none now; `examples/waiter_brain/llm.py` for the later local model.
- **Effort:** none to keep; L for a local model. **Risk:** keeping it: guest messages are processed by a third
  party, which the restaurant's privacy notice must say. A local model: lower accuracy.

### 11. R30: keep the optional Anthropic SDK
- **Change:** keep as is. The SDK is imported only in the two LLM layers, and only when Claude is used; everything
  else, including the tests, runs on the standard library. If the no-library rule must hold strictly, replace the
  two SDK calls with `urllib` requests to the same API.
- **Files:** none to keep; `examples/waiter_brain/llm.py` and `examples/waiter_brain/customer.py` to replace it.
- **Effort:** none to keep; S to replace. **Risk:** keeping it: one dependency to update. Replacing it: retries,
  timeouts and API changes would be ours to maintain.

### 12. R33: decide payment
- **Change:** decide between a hand-off to the restaurant's payment terminal or provider and bill-only. Then
  record it in `docs/DESIGN_VALIDATION.md`. Until it's decided, "card" and "cash" close the visit without
  processing anything. Because payment is matched on keywords, "I'll pay with card…" said early closes a visit
  with nothing ordered as paid at €0.00. Payment should require a presented bill.
- **Files:** `docs/DESIGN_VALIDATION.md`; later `examples/waiter_brain/waiter.py` and `examples/waiter_brain/server.py` for a
  hand-off.
- **Effort:** S to decide; M for a hand-off. **Risk:** a hand-off must never put card data through the waiter
  (see change 1).

## Intentional divergences

These differ from the proposal because of decisions taken in the session, not by oversight.

| Divergence | Decision | Cost of keeping it |
|---|---|---|
| **R25: guest messages are sent to the cloud.** The proposal said raw data stays local. | "Use an LLM for understanding", then cloud first, a local model later. | Guest messages, with the last 6 turns, go to Anthropic. Change 1 masks personal data; `--nlu rules` keeps everything local |
| **R30: the LLM layers import the Anthropic SDK.** The proposal said no external libraries. | The decision to use an LLM, and the guidance to call Claude through its official SDK. | One optional dependency; replaceable by `urllib` calls (change 11) |
| **The use case is a restaurant.** The repository's opening pitch is about saving the reasoning behind code written with AI agents. | The user chose the virtual waiter as the use case for the persisting-neurons idea. | The waiter is domain-specific (`examples/waiter_brain/`). The graph, storage and orchestrator would carry over to other domains, but haven't been separated out as a library |

The third row is framing rather than a requirement: the frozen proposal is itself about the waiter, so no
R01–R33 verdict depends on it. It's recorded so the gap between the repository's opening pitch and its code is
visible.

**Additions beyond the proposal.** These aren't divergences: they extend it without contradicting any requirement.
- The waiter asks about allergies at greeting.
- Proactive service.
- Seating by QR code.
- Customer agents for simulation.
- Full CRUD with an admin API.
- The memory orchestrator.
