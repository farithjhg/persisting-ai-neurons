# Virtual waiter: design validation prototype

A throwaway-quality prototype, Python standard library only, built to test whether
the "persisting neurons" design covers everything a virtual waiter needs before
the design is accepted.

```
python3 demo.py                                   # 5 nights, 2 restarts, an allergy guest
python3 -m unittest discover -s tests -t tests    # 38 tests
python3 -m waiter_brain.server --brain ./brain    # JSON API on :8000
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

## Open questions the design must answer before acceptance

1. **Understanding real customers is the weakest link.** The keyword matcher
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
5. **Allergy policy needs the restaurant's rules.**
   - The waiter should **ask about allergies at greeting**. Missing a
     declaration is the most dangerous failure, and today it only knows about
     an allergy if the guest volunteers it.
   - Who confirms with the kitchen when an allergy is declared after the dish
     is already cooking?
   - Cross-contamination ("may contain traces of") is not modelled.
6. **Kitchen and staff are missing.** Orders should become kitchen tickets, and
   the guest needs a "call a human waiter" handoff. Tax, tips, discounts and
   real payment processing are also absent.
7. **The service flow is a straight line.** Ordering dessert first jumps
   straight to BILL. Real service loops: second rounds, coffee, a late
   starter. The flow should be a graph with more transitions.
8. **Storage growth and deletion.**
   - After just 5 demo visits, 77% of events are episodic, and the share keeps
     climbing because the fact layer stays fixed. The log needs snapshots, compaction, and
     archiving of closed visits once consolidated, plus a retention policy:
     transcripts are personal data.
   - The graph has no delete or tombstone operation. A dish leaving the menu
     needs an "active" flag, so its learned history stays valid.
9. **Scale.** The design is one process with a single lock, and visit ids come
   from a counter. That's fine for one restaurant, but several processes or
   locations would need a different id scheme and coordination.

## Verdict

The core holds up:
- The three-layer separation (facts never learned, experience never trusted
  for safety).
- The event log as the single source of truth.
- Learning only when a visit closes, and only once.
- The safety check runs before ranking.

The prototype ran a whole meal end to end, learned a real preference, and
survived two restarts. Questions 1, 2 and 5 should be decided before the
design is accepted. The rest can be phased in.
