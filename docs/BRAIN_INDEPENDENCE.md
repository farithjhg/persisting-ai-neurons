# Brain independence: is the brain a reusable module with its own goal?

This review checks the code against one requirement, stated by the project owner: the AI-neurons brain should be an
independent module that other projects can use, with its own goal; the virtual waiter is just one use case of it,
one that keeps a goal active around a role and a group of tasks. The requirement is broken down into B01–B19 in
`.harness/GOAL.md`. This review changes no code: it says what already holds, what is tied to the restaurant, what is
missing, and what to change.

## Summary

Short answer: **not yet.** The brain's engine is close to reusable, but it isn't separable today, and it has no goal
of its own: the waiter's code is the goal.

- **The engine is mostly generic.** The graph, its three layers, CRUD, Hebbian weights with decay, the event log,
  snapshots, compaction and cold storage don't know about restaurants, apart from one allergen rule and some
  wording.
- **But it can't be used on its own.** Everything lives in one package, `waiter_brain`, and importing even the graph
  loads the whole waiter (menu, allergens, understanding, recommender), because the package's `__init__.py` imports
  the waiter.
- **There is no goal, role or task list as data.** The service stages are stored as neurons, but the waiter's code
  hard-codes what each stage means, what to learn after a visit, and when to act on its own.

The sections below show the evidence, module by module and requirement by requirement.

## Method

1. **Read every module** in `waiter_brain/` and record what it imports from the package and what ties it to the
   restaurant: names, ids, node types and rules. Every claim cites the code as `path:line`.
2. **Check the imports for real**, not only by reading: the Definition of Done parses each module and compares the
   imports listed below with the code. One extra check was run by hand:
   `python3 -c "import sys, waiter_brain.graph; print(sorted(m for m in sys.modules if m.startswith('waiter_brain')))"`
   lists `waiter_brain.restaurant`, `waiter_brain.nlu`, `waiter_brain.waiter` and others: importing the graph pulls in
   the whole use case.
3. **Classify each module** as BRAIN (reusable as it is), USE-CASE (belongs to the waiter) or MIXED (a reusable
   mechanism with restaurant rules inside it).
4. **Judge each requirement** B01–B19 with one verdict:
   - IMPLEMENTED: holds today.
   - PARTIAL: some of it holds.
   - COUPLED: the mechanism exists but is tied to the restaurant.
   - MISSING: nothing in the code does it.
5. **Propose a target architecture** and test it on paper against a second, unrelated use case.
6. **List the changes** with the files they touch, an effort estimate and a risk.

## Module inventory

| Module | Class | Package imports | What it does | What ties it to the restaurant |
|---|---|---|---|---|
| `waiter_brain/graph.py` | MIXED | imports: none | Neurons, synapses, three layers, CRUD, activity, Hebbian `reinforce`, decay, snapshots | One domain rule: an `allergen` can't be deleted while `has_allergen` links exist (`waiter_brain/graph.py:125`). The layer docs describe restaurant knowledge and visits (`waiter_brain/graph.py:5`) |
| `waiter_brain/store.py` | BRAIN | imports: graph | Event log, snapshot, wake-up (`waiter_brain/store.py:132`), compaction, cold storage | Nothing |
| `waiter_brain/consolidation.py` | MIXED | imports: graph | Idempotent learning from a closed episode | Every rule is the waiter's: the `restaurant:main` id (`waiter_brain/consolidation.py:12`), pairing suggestions `for_item` (`waiter_brain/consolidation.py:35`), orders, popularity, feedback |
| `waiter_brain/orchestrator.py` | MIXED | imports: consolidation, graph, restaurant, store, waiter | The memory cycle: consolidate, store away, prune, forget, compact, awareness | Episodes are found as `type="visit"` (`waiter_brain/orchestrator.py:68`); dormant facts are menu items (`waiter_brain/orchestrator.py:173`); the report lists tables (`waiter_brain/orchestrator.py:191`); it takes a `Waiter` |
| `waiter_brain/admin.py` | MIXED | imports: graph | CRUD over neurons and synapses over HTTP, recall, forget, cycle, awareness | Takes the waiter to reach the graph (`waiter_brain/admin.py:93`); the routes are named after visits (`waiter_brain/admin.py:167`) |
| `waiter_brain/privacy.py` | BRAIN | imports: none | Masks card numbers, phones and emails (`waiter_brain/privacy.py:93`) | Nothing |
| `waiter_brain/nlu.py` | MIXED | imports: restaurant | The understanding seam (`waiter_brain/nlu.py:59`), the `Intent`, and the keyword matcher | The vocabulary is read from the graph, but the intents, the menu lexicon (`waiter_brain/nlu.py:104`), the allergy and the staff phrases are the waiter's |
| `waiter_brain/llm.py` | MIXED | imports: nlu, restaurant | Constrained, validated LLM classification with a keyword fallback | The prompt is a restaurant's (`waiter_brain/llm.py:48`); the schema enumerates dishes and allergens (`waiter_brain/llm.py:89`) |
| `waiter_brain/proactive.py` | MIXED | imports: recommender, restaurant | An engine that fires idle-time rules once per episode (`waiter_brain/proactive.py:144`) | Every rule is a waiter's (`waiter_brain/proactive.py:130`): check back, refill, dessert, bill |
| `waiter_brain/safety.py` | USE-CASE | imports: none | The allergen guard, from facts only (`waiter_brain/safety.py:1`) | It is the waiter's hard constraint |
| `waiter_brain/recommender.py` | USE-CASE | imports: graph, restaurant, safety | Safe candidates ranked by pairing and learned weights | Menu items and restaurant popularity (`waiter_brain/recommender.py:29`) |
| `waiter_brain/restaurant.py` | USE-CASE | imports: graph | The curated knowledge: menu, allergens, pairings, stages (`waiter_brain/restaurant.py:88`), tables, upgrades | The restaurant itself (`waiter_brain/restaurant.py:110`) |
| `waiter_brain/waiter.py` | USE-CASE | imports: consolidation, graph, nlu, privacy, recommender, restaurant, safety | One visit from QR scan to payment (`waiter_brain/waiter.py:117`) | Seeds the restaurant when the brain is created (`waiter_brain/waiter.py:63`) |
| `waiter_brain/customer.py` | USE-CASE | imports: proactive | Customer agents that dine (`waiter_brain/customer.py:37`) | Personas are restaurant guests |
| `waiter_brain/server.py` | USE-CASE | imports: admin, consolidation, llm, orchestrator, proactive, restaurant, staff, store, waiter | The HTTP API, the service loop and the orchestrator loop (`waiter_brain/server.py:39`) | Built around the waiter |
| `waiter_brain/staff.py` | USE-CASE | imports: admin, waiter | Kitchen tickets and alerts (`waiter_brain/staff.py:31`) | Restaurant staff |

**What the inventory shows.** Two modules are reusable as they are (`store.py`, `privacy.py`). Seven are MIXED: each
holds a reusable mechanism wrapped around the waiter's rules (`graph.py`, `consolidation.py`, `orchestrator.py`,
`admin.py`, `nlu.py`, `llm.py`, `proactive.py`). Seven belong to the waiter. On top of that, the package entry point
imports the waiter (`waiter_brain/__init__.py:5`), so no module can be imported without the restaurant coming too.
