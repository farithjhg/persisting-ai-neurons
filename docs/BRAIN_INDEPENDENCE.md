# Brain independence: is the brain a reusable module with its own goal?

This review checks the code against one requirement, stated by the project owner: the AI-neurons brain should be an
independent module that other projects can use, with its own goal; the virtual waiter is just one use case of it,
one that keeps a goal active around a role and a group of tasks. The requirement is broken down into B01–B19 in
`.harness/GOAL.md`. This review changes no code: it says what already holds, what is tied to the restaurant, what is
missing, and what to change.

## Summary

Short answer: **not yet.** The brain's engine is close to reusable, but it can't be separated today, and it has no
goal of its own: the waiter's code is the goal.

Of the 19 requirements: **1 IMPLEMENTED** (persistence), **7 PARTIAL**, **8 COUPLED**, **3 MISSING** (a goal as data,
a role as data, a second use case).

- **The engine is mostly generic.** The graph, its three layers, CRUD, Hebbian weights with decay, the event log,
  snapshots, compaction and cold storage don't know about restaurants, apart from one allergen rule and some
  wording. Two modules are reusable as they are (`store.py`, `privacy.py`); seven are a reusable mechanism wrapped
  around the waiter's rules.
- **But it can't be used on its own.** Everything lives in one package, `examples.waiter_brain`, and importing even the graph
  loads the waiter and these modules with it: `waiter`, `restaurant`, `nlu`, `recommender`, `safety`,
  `consolidation`, `privacy` and `store`, because the package's `__init__.py` imports the waiter.
- **There is no goal, role or task list as data.** The service stages are stored as neurons, but the waiter's code
  decides what each stage means, what a visit teaches and when to act on its own.

**What to do.** Split the code into a `neurons` brain package and a `usecases/waiter` package; give the brain its
purpose as data (goal, role, tasks, outcome signals), generic episodes, and a constraint hook that runs before every
suggestion and action, so "a hard rule always beats learning" becomes the brain's guarantee, not the waiter's. A
second use case, a study tutor, fits the design with two additions (subjects and a reply check). The thirteen
changes below take an estimated 17–25 days; the riskiest is moving the allergen guard behind the constraint hook,
and today's safety tests, unchanged, are its acceptance test.

## Method

1. **Read every module** in `examples/waiter_brain/` and record what it imports from the package and what ties it to the
   restaurant: names, ids, node types and rules. Every claim cites the code as `path:line`.
2. **Check the imports for real**, not only by reading: the Definition of Done parses each module and compares the
   imports listed below with the code. One extra check was run by hand:
   `python3 -c "import sys, examples.waiter_brain.graph; print(sorted(m for m in sys.modules if m.startswith('examples.waiter_brain')))"`
   lists `examples.waiter_brain.restaurant`, `examples.waiter_brain.nlu`, `examples.waiter_brain.waiter` and others: importing the graph pulls in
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
| `examples/waiter_brain/graph.py` | MIXED | imports: none | Neurons, synapses, three layers, CRUD, activity, Hebbian `reinforce`, decay, snapshots | One domain rule: an `allergen` can't be deleted while `has_allergen` links exist (`examples/waiter_brain/graph.py:125`). The layer docs and messages talk about restaurant knowledge, visits and serving guests (`examples/waiter_brain/graph.py:5`, `examples/waiter_brain/graph.py:7`, `examples/waiter_brain/graph.py:124`, `examples/waiter_brain/graph.py:142`); the rule that curated facts referenced by episodes can't be deleted is generic |
| `examples/waiter_brain/store.py` | BRAIN | imports: graph | Event log, snapshot, wake-up (`examples/waiter_brain/store.py:132`), compaction, cold storage | Nothing |
| `examples/waiter_brain/consolidation.py` | MIXED | imports: graph | Idempotent learning from a closed episode | Every rule is the waiter's: the `restaurant:main` id (`examples/waiter_brain/consolidation.py:12`), pairing suggestions `for_item` (`examples/waiter_brain/consolidation.py:35`), course categories in the co-order rule (`examples/waiter_brain/consolidation.py:47`), orders, popularity, feedback |
| `examples/waiter_brain/orchestrator.py` | MIXED | imports: consolidation, graph, restaurant, store, waiter | The memory cycle: consolidate, store away, prune, forget, compact, awareness | Episodes are found as `type="visit"` (`examples/waiter_brain/orchestrator.py:68`); dormant facts are menu items (`examples/waiter_brain/orchestrator.py:173`); the report has `dormant_menu_items` (`examples/waiter_brain/orchestrator.py:189`) and builds `needs_attention` from the waiter's allergy and staff props (`examples/waiter_brain/orchestrator.py:192`); consolidation is hard-wired (`examples/waiter_brain/orchestrator.py:25`). It takes a `Waiter` but only uses its graph (`examples/waiter_brain/orchestrator.py:46`); the `waiter` import is for the command line only (`examples/waiter_brain/orchestrator.py:209`) |
| `examples/waiter_brain/admin.py` | MIXED | imports: graph | CRUD over neurons and synapses over HTTP, recall, forget, cycle, awareness | Takes the waiter to reach the graph (`examples/waiter_brain/admin.py:93`); the routes are named after visits (`examples/waiter_brain/admin.py:167`) |
| `examples/waiter_brain/privacy.py` | BRAIN | imports: none | Masks card numbers, phones and emails (`examples/waiter_brain/privacy.py:93`) | Nothing |
| `examples/waiter_brain/nlu.py` | MIXED | imports: restaurant | The understanding seam (`examples/waiter_brain/nlu.py:59`), the `Intent`, and the keyword matcher | The vocabulary is read from the graph, but the `Intent` fields are restaurant-shaped (items, allergens, wine or beer, course: `examples/waiter_brain/nlu.py:47`), and the menu lexicon (`examples/waiter_brain/nlu.py:104`), the allergy and staff phrases and the `[card]` payment case (`examples/waiter_brain/nlu.py:172`) are the waiter's |
| `examples/waiter_brain/llm.py` | MIXED | imports: nlu, restaurant | Constrained, validated LLM classification with a keyword fallback | The intent catalogue (`examples/waiter_brain/llm.py:29`) and prompt (`examples/waiter_brain/llm.py:48`) are a restaurant's; the schema enumerates dishes and allergens (`examples/waiter_brain/llm.py:89`) with fixed wine/beer and course enums (`examples/waiter_brain/llm.py:101`). The only third-party dependency, the `anthropic` SDK, comes in here (`examples/waiter_brain/llm.py:137`) |
| `examples/waiter_brain/proactive.py` | MIXED | imports: recommender, restaurant | An engine that fires idle-time rules once per episode (`examples/waiter_brain/proactive.py:144`) | Every rule is a waiter's, in a fixed global list (`examples/waiter_brain/proactive.py:130`): check back, refill, dessert, bill. The engine itself calls the waiter's private methods (`examples/waiter_brain/proactive.py:152`, `examples/waiter_brain/proactive.py:159`) and reads visit props (`examples/waiter_brain/proactive.py:26`, `examples/waiter_brain/proactive.py:150`) |
| `examples/waiter_brain/safety.py` | USE-CASE | imports: none | The allergen guard, from facts only (`examples/waiter_brain/safety.py:1`) | It is the waiter's hard constraint |
| `examples/waiter_brain/recommender.py` | USE-CASE | imports: graph, restaurant, safety | Safe candidates ranked by pairing and learned weights | Menu items and restaurant popularity (`examples/waiter_brain/recommender.py:29`) |
| `examples/waiter_brain/restaurant.py` | USE-CASE | imports: graph | The curated knowledge: menu, allergens, pairings, stages (`examples/waiter_brain/restaurant.py:88`), tables, upgrades | The restaurant itself (`examples/waiter_brain/restaurant.py:110`) |
| `examples/waiter_brain/waiter.py` | USE-CASE | imports: consolidation, graph, nlu, privacy, recommender, restaurant, safety | One visit from QR scan to payment (`examples/waiter_brain/waiter.py:117`) | Seeds the restaurant when the brain is created (`examples/waiter_brain/waiter.py:63`) |
| `examples/waiter_brain/customer.py` | USE-CASE | imports: proactive | Customer agents that dine (`examples/waiter_brain/customer.py:37`) | Personas are restaurant guests; the LLM mind uses the `anthropic` SDK (`examples/waiter_brain/customer.py:215`) |
| `examples/waiter_brain/server.py` | USE-CASE | imports: admin, consolidation, llm, orchestrator, proactive, restaurant, staff, store, waiter | The HTTP API, the service loop and the orchestrator loop (`examples/waiter_brain/server.py:39`) | Built around the waiter |
| `examples/waiter_brain/staff.py` | USE-CASE | imports: admin, waiter | Kitchen tickets and alerts (`examples/waiter_brain/staff.py:31`) | Restaurant staff |

**What the inventory shows.** Two modules are reusable as they are (`store.py`, `privacy.py`). Seven are MIXED: each
holds a reusable mechanism wrapped around the waiter's rules (`graph.py`, `consolidation.py`, `orchestrator.py`,
`admin.py`, `nlu.py`, `llm.py`, `proactive.py`). Seven belong to the waiter. On top of that, the package entry point
imports the waiter (`examples/waiter_brain/__init__.py:5`), so no module can be imported without the restaurant coming too.

## Requirement-by-requirement

Verdicts: IMPLEMENTED holds today; PARTIAL holds in part; COUPLED means the mechanism exists but is tied to the
restaurant; MISSING means nothing in the code does it.

### An independent module

| Req | Requirement | Verdict | Evidence |
|---|---|---|---|
| B01 | The brain is its own package, importable without any use-case module | COUPLED | One package holds brain and waiter. Its entry point imports the waiter (`examples/waiter_brain/__init__.py:5`), so `import examples.waiter_brain.graph` also loads `waiter`, `restaurant`, `nlu`, `recommender`, `safety`, `consolidation`, `privacy` and `store`. Creating a `Waiter` seeds the restaurant into whatever graph it is given (`examples/waiter_brain/waiter.py:63`) |
| B02 | The graph core holds no domain rules | PARTIAL | Neurons, synapses, layers and CRUD are generic (`examples/waiter_brain/graph.py:116`), including the rule that curated facts referenced by episodes can only be retired. One rule is the waiter's: an `allergen` with `has_allergen` links can't be deleted (`examples/waiter_brain/graph.py:125`). Docstrings and messages talk about visits and guests (`examples/waiter_brain/graph.py:124`) |
| B03 | Persistence is domain-free | IMPLEMENTED | Every change goes through one write-ahead event (`examples/waiter_brain/graph.py:181`); wake-up is snapshot plus replay (`examples/waiter_brain/store.py:132`); cold storage takes any key and payload (`examples/waiter_brain/store.py:88`). No restaurant name, id or rule appears in `store.py` |
| B04 | Learning primitives are generic; what to learn is supplied by the use case | PARTIAL | `reinforce` (clamped Hebbian update, `examples/waiter_brain/graph.py:171`) and decay (`examples/waiter_brain/graph.py:284`) are generic. What to learn from an episode is hard-coded in `consolidate` (`examples/waiter_brain/consolidation.py:25`), which the waiter calls directly at payment (`examples/waiter_brain/waiter.py:658`): nothing lets a use case supply its own rules |
| B05 | Memory orchestration works for any kind of episode | COUPLED | The cycle (consolidate, store away, prune, forget, compact) is a generic idea, but it finds episodes as `type="visit"` (`examples/waiter_brain/orchestrator.py:68`), calls the waiter's `consolidate` (`examples/waiter_brain/orchestrator.py:25`), reports dormant menu items (`examples/waiter_brain/orchestrator.py:173`) and builds `needs_attention` from the waiter's allergy and staff props (`examples/waiter_brain/orchestrator.py:192`) |
| B06 | The management API is generic | PARTIAL | CRUD over neurons and synapses, with layer and weight validation, is generic (`examples/waiter_brain/admin.py:91`). It reaches the graph through the waiter (`examples/waiter_brain/admin.py:93`), and the memory routes are named after visits (`examples/waiter_brain/admin.py:167`) |
| B07 | The understanding seam takes its vocabulary and intents from the use case | COUPLED | There is a seam (`examples/waiter_brain/nlu.py:59`) and the keyword matcher reads dish and allergen names from the graph (`examples/waiter_brain/nlu.py:104`). But `Intent` has restaurant fields (`examples/waiter_brain/nlu.py:47`), the intent catalogue and prompt are a restaurant's (`examples/waiter_brain/llm.py:29`, `examples/waiter_brain/llm.py:48`), and the schema's enums are fixed (`examples/waiter_brain/llm.py:101`) |
| B08 | Hard constraints are a brain-level hook; the allergen guard is the waiter's constraint | COUPLED | Coupled rather than partly done, because the only constraint mechanism that exists is the waiter's own guard. "Facts are never learned" holds at brain level: `reinforce` only ever writes the learned layer (`examples/waiter_brain/graph.py:177`). But "a constraint always beats learning" has no hook: the allergen guard is called by name from the recommender (`examples/waiter_brain/recommender.py:8`) and the waiter (`examples/waiter_brain/waiter.py:382`), and part of it sits in the graph core (`examples/waiter_brain/graph.py:125`) |
| B09 | No third-party dependency and no import from a use case | PARTIAL | The brain's own modules use the standard library only (`examples/waiter_brain/graph.py:26`). But the package entry point imports the waiter (`examples/waiter_brain/__init__.py:5`), and the `anthropic` SDK lives in the same package (`examples/waiter_brain/llm.py:137`, `examples/waiter_brain/customer.py:215`), so it can't be packaged on its own |

### Its own goal

| Req | Requirement | Verdict | Evidence |
|---|---|---|---|
| B10 | The brain holds an explicit goal, as data | MISSING | No neuron, property or parameter states a goal. The root fact is the restaurant, with a name and a knowledge version only (`examples/waiter_brain/restaurant.py:110`); "serve the table well, safely, from arrival to payment" exists only as the waiter's code |
| B11 | The role the brain plays is declared, as data | MISSING | Nothing declares a role. "Waiter" exists as a class name (`examples/waiter_brain/waiter.py:60`) and in the LLM prompt's wording (`examples/waiter_brain/llm.py:48`) |
| B12 | The group of tasks and their order are declared per use case, as data | PARTIAL | The service stages are neurons with an order and a prompt (`examples/waiter_brain/restaurant.py:132`), read back in order (`examples/waiter_brain/restaurant.py:164`). But what each task means is code: the waiter names stages directly (`examples/waiter_brain/waiter.py:75`, `examples/waiter_brain/waiter.py:657`), ties stages to menu categories, and the `next` links are never read |
| B13 | The episode is a generic unit: opened, moved through tasks, closed with an outcome, consolidated | COUPLED | All four moments exist, but only as the waiter's visit: opened with a greeting (`examples/waiter_brain/waiter.py:68`), closed by payment (`examples/waiter_brain/waiter.py:657`), consolidated straight after (`examples/waiter_brain/waiter.py:658`); the orchestrator only knows `visit` nodes (`examples/waiter_brain/orchestrator.py:68`) |
| B14 | Outcome signals that drive learning are defined by the use case, in terms of its goal | COUPLED | The signals and their sizes are constants in the brain's consolidation (`examples/waiter_brain/consolidation.py:6`): accepted, rejected, co-ordered, ordered, liked, disliked. They match the waiter's goal well, but another use case can't define its own (`examples/waiter_brain/consolidation.py:38`) |
| B15 | Keeping the goal active is a generic engine with use-case rules | COUPLED | The engine exists: rules fire after a quiet time, once per episode (`examples/waiter_brain/proactive.py:144`). But the rules are one fixed global list of waiter moves (`examples/waiter_brain/proactive.py:130`), and the engine calls the waiter's private methods (`examples/waiter_brain/proactive.py:152`) |

### The waiter as a use case

| Req | Requirement | Verdict | Evidence |
|---|---|---|---|
| B16 | The virtual waiter is a use case on top of the brain | PARTIAL | The waiter is its own class (`examples/waiter_brain/waiter.py:60`) with its own knowledge module (`examples/waiter_brain/restaurant.py:88`). But part of it lives inside brain modules: its learning rules (`examples/waiter_brain/consolidation.py:12`), its proactive moves (`examples/waiter_brain/proactive.py:130`) and its allergen rule (`examples/waiter_brain/graph.py:125`) |
| B17 | A second use case can be built without changing the brain | MISSING | There is no second use case. One couldn't be built without editing the brain: episodes must be `visit` nodes (`examples/waiter_brain/orchestrator.py:68`), learning is the waiter's (`examples/waiter_brain/consolidation.py:25`), and importing the brain loads the waiter (`examples/waiter_brain/__init__.py:5`) |
| B18 | The brain has its own tests, separate from the waiter's | PARTIAL | Only the graph core and masking have tests that don't involve the waiter (`tests/test_graph.py:16`, `tests/test_privacy.py:15`). The persistence tests run on `BrainTestCase`, whose set-up builds a `Waiter` (`tests/test_graph.py:65`, `tests/helpers.py:25`); the shared helpers import the waiter (`tests/helpers.py:6`); the CRUD tests build one too (`tests/test_crud.py:57`) |
| B19 | The documentation presents the brain as a reusable module and the waiter as one use case | COUPLED | The package calls itself the "virtual waiter brain" (`examples/waiter_brain/__init__.py:1`), and the README presents the brain through the waiter (`README.md:5`). The design audit already notes that the graph, storage and orchestrator "would carry over to other domains, but haven't been separated out as a library" (`docs/DESIGN_AUDIT.md:259`). Nothing documents how another project would use the brain |

**Tally.** IMPLEMENTED 1 (B03), PARTIAL 7 (B02, B04, B06, B09, B12, B16, B18), COUPLED 8 (B01, B05, B07, B08, B13,
B14, B15, B19), MISSING 3 (B10, B11, B17).

## Target architecture

The proposal keeps everything that works and moves it into two layers: a **brain** package that knows nothing about
restaurants, and **use cases** that plug into it. The brain's job, for any use case, is the same: *keep a goal active
for a role across a group of tasks, remember every episode, and learn which actions served the goal, without ever
breaking a hard rule*.

### Two packages

```
neurons/                     the brain: standard library only, no use-case imports
  graph.py                   neurons, synapses, layers, CRUD, activity, reinforce, decay,
                             protected relations read from the graph       (from examples/waiter_brain/graph.py)
  store.py                   event log, snapshot, compaction, cold storage, wake-up            (moved as is)
  privacy.py                 masking before anything is understood or stored                   (moved as is)
  purpose.py                 NEW: goal, role, tasks and signals as neurons; reads the task graph
  episodes.py                NEW: open, advance, record, close; pending suggestions that lapse;
                             commitments; optional subject      (new module; some logic lifted from waiter.py)
  constraints.py             NEW: the hook every suggestion, action, reply and change passes through
  suggest.py                 candidates → constraints → use-case score → recorded suggestion   (flow from recommender.py)
  learning.py                consolidation driven by the use case's outcome signals            (from consolidation.py)
  understanding.py           the seam, a generic Intent, keyword and constrained-LLM matchers  (from nlu.py, llm.py)
  agenda.py                  the idle-time engine that keeps the goal moving                   (from proactive.py)
  orchestrator.py            the memory cycle for any episode kind                             (from orchestrator.py)
  admin.py                   CRUD API over a brain, not a waiter                               (from admin.py)
  usecase.py                 NEW: the contract a use case implements
usecases/waiter/             the virtual waiter: one use case
  knowledge.py               menu, allergens, pairings, tables, the service tasks              (from restaurant.py)
  allergens.py               the allergen guard, registered as a constraint                    (from safety.py)
  ranking.py                 candidates and scores: pairings, popularity                       (from recommender.py)
  outcomes.py                what a paid visit teaches (accepted +0.5, rejected −0.3 …)        (rules from consolidation.py)
  agenda.py                  check back, refill, dessert, bill                                 (rules from proactive.py)
  intents.py                 the waiter's intents, entities and phrases                        (from nlu.py, llm.py)
  waiter.py, server.py, staff.py, customer.py                                                   (the rest of the waiter)
```

The brain gets its own `__init__.py`, exporting only brain modules, and its own `pyproject.toml`, so it can be
installed alone. The only third-party dependency, the `anthropic` SDK, stays optional and is loaded only when a use
case asks for the LLM matcher.

### The brain's own goal: purpose as data

Four FACT neuron types, linked by synapses, make the goal explicit and readable by any code:

| Neuron | Example (waiter) | Synapses |
|---|---|---|
| `goal:<id>` | "Each table is served safely and well, from arrival to payment, and the next table is served better" | `goal -measured_by-> signal` |
| `role:<id>` | "Virtual waiter of La Neurona" | `role -pursues-> goal`, `role -performs-> task` |
| `task:<id>` | `task:drinks`, with a prompt and an order | `task -next-> task` (read, not just written), `task -part_of-> goal` |
| `signal:<id>` | `signal:suggestion_accepted`, weight +0.5 | read by learning |

`purpose.py` reads these. "What is the next task?" becomes a graph query over `next` links, so a use case can
describe a flow that isn't a line (dessert first, skip a course, loop back) without code changes. The awareness
report gains a section on the goal: which tasks episodes get stuck on, which signals fire, how often episodes close
with a good outcome.

### Episodes, generic

An episode keeps today's ids, `<kind>:<n>` (`visit:0003`), so existing logs, snapshots and cold-storage keys need no
migration; the kind is the use case's name for it. It has `status`, `task` (the current one), `opened_at`,
`closed_at`, an `outcome`, and an optional `subject` (see the second use case). Every neuron created during it
carries the episode's id as a prefix, as the waiter's do today (`visit:0003:o001`), which is how the orchestrator
already finds what to store away. Two ideas that today live inside the waiter become the brain's:

- **Pending suggestions.** A suggestion waits for an answer, is accepted or declined, or lapses after a quiet time
  (today `Waiter._pending` and `_expire_pending`, called by the proactive engine).
- **Commitments.** Things the episode has committed to (today: order lines and their kitchen tickets), each naming
  the fact it depends on, so the brain can re-check them.

```python
ep = brain.open_episode("visit", context={"table": "4"})
brain.advance(ep, to_task="task:mains")             # or brain.next_task(ep), from the task graph
brain.record(ep, "said", {"speaker": "guest", "text": masked})
brain.commit(ep, "item:ribeye-steak", qty=1)        # passes the constraints first
brain.close_episode(ep, outcome="paid")             # triggers learning, exactly once
```

### The use-case contract

```python
class UseCase:
    name: str
    def seed(self, brain): ...                          # goal, role, tasks, signals, protected relations, knowledge
    def upgrade(self, brain, version): ...              # knowledge versioning, as today
    vocabulary: Vocabulary                              # intents, entity types and how to find them in the graph
    constraints: list[Constraint]                       # hard rules: see below
    def candidates(self, brain, ep, need): ...          # what could be suggested for this need (a course, a pairing)
    def score(self, brain, ep, candidate): ...          # ranking: facts plus learned weights (brain helpers)
    def outcomes(self, brain, ep): ...                  # -> [(src, rel, dst, delta)] learned from a closed episode
    def summarize(self, brain, ep): ...                 # optional: facts to keep about the episode's subject
    agenda: list[AgendaRule]                            # (name, idle minutes, when(brain, ep), act(brain, ep, say))
    def awareness(self, brain): ...                     # extra report sections (dormant dishes, tables needing staff)
    def handle(self, brain, ep, intent, say): ...       # the use case's answer to one understood message
```

The brain calls these; it never imports the use case. `say(ep, text, why)` is the one output channel, used by
handlers and agenda rules alike, so the agenda engine needs nothing from the waiter. The waiter implements the
contract with today's code, moved: `candidates` and `score` are today's recommender, `outcomes` is today's
consolidation rules, `agenda` today's proactive rules, `awareness` today's dormant-dish and needs-attention lists.

### Constraints beat learning, at brain level

A constraint is a use-case function the brain calls at four moments. It reads **facts and the episode's own record**
(including the subject's summary, a fact record written when an episode closes), **never learned weights**, so no amount of learning can turn
a forbidden option into an allowed one.

| Moment | Hook | Brain behaviour |
|---|---|---|
| Suggesting | `allows(brain, ep, candidate)` | `brain.suggest` asks the use case for candidates, drops every vetoed one, scores the rest, records the winner. `suggest.py` owns the suggestion node type, and the graph refuses to create that type from anywhere else (a reserved-type guard), so this is enforced, not a convention |
| Acting | `allows(brain, ep, action)` | `brain.commit` refuses a vetoed action and returns the reason, so the use case can explain and offer an alternative |
| Something changed | `recheck(brain, ep, commitments)` | Each constraint declares the record kinds it reads (the allergen guard: `declares_allergy`). When the episode records one of them, the brain re-checks every open commitment and reports the conflicts; the use case decides what to do (the waiter cancels) |
| Replying | `allows_reply(brain, ep, text)` | Optional: a reply can be vetoed or rewritten before it is said |

Plus two rules that don't need the use case at all:

- **Facts are never learned.** Unchanged: `reinforce` only writes the learned layer (`examples/waiter_brain/graph.py:177`).
- **Protected relations are data.** The allergen rule in the graph core (`examples/waiter_brain/graph.py:125`) becomes a
  `protection` fact neuron the waiter seeds ("a node of type allergen can't be deleted while it has `has_allergen`
  links"). The generic graph reads protections from the graph itself, so a brain opened without the waiter still
  enforces them.

**The waiter's allergen guarantees, mapped (six today):**

| Guarantee today | Where today | Kept by |
|---|---|---|
| Allergen answers come from facts only | `examples/waiter_brain/safety.py:1` | Unchanged: the guard moves to `usecases/waiter/allergens.py` as is, and constraints never see learned weights |
| Learning never ranks an unsafe dish | `examples/waiter_brain/recommender.py:19` (filters before ranking) | `brain.suggest`: constraints run before `score` |
| An unsafe dish is never suggested | `examples/waiter_brain/waiter.py:382` | `brain.suggest` is the only way to record a suggestion, and it re-checks the constraints |
| An unsafe order is refused | `examples/waiter_brain/waiter.py:519` | `brain.commit` with the "acting" hook |
| A late allergy cancels conflicting dishes | `examples/waiter_brain/waiter.py:310` | The "something changed" hook: the brain reports the conflicting commitments, the waiter cancels them and their tickets |
| An allergen can't be deleted while linked to food | `examples/waiter_brain/graph.py:125` | A protected relation stored as data |

The tests that check these today (`tests/test_safety.py:25`, `tests/test_safety.py:36`, `tests/test_safety.py:53`,
`tests/test_safety.py:65`, `tests/test_safety.py:77`, the allergy-greeting and kitchen tests) move with the waiter and
must pass unchanged: that's the acceptance test for the split.

### Understanding, generic

`Intent` keeps a name, a text and a source, and gets generic `entities` (`[(type, id, qty)]`) and `flags`. The waiter's
items, allergens, kind and course become entity types and flags in its vocabulary. The LLM matcher builds its schema
from the vocabulary (intent names, and entity ids read from the graph), so constrained output, validation, the
keyword fallback and "if either layer hears a safety-critical entity, it counts" stay, without being restaurant-specific.
This touches every waiter handler that reads `intent.items`, `.allergens`, `.kind` or `.category`: a mechanical
change, but across the whole of `waiter.py`.

### Tests, documentation and the admin API

- **Tests.** `tests/brain/` tests the brain with a tiny fake use case (two tasks, one constraint, one signal) and no
  restaurant; `tests/waiter/` keeps today's tests. A check fails the build if anything in `neurons/` imports a use case.
- **Documentation.** `neurons/README.md` explains purpose, episodes, constraints, learning and the contract, with the
  fake use case as the worked example; the top-level README presents the waiter as one use case.
- **Admin API.** `admin.handle` takes the brain instead of a waiter, and its memory routes become
  `/admin/episodes/<id>/recall|forget`; `/admin/visits/...` stays as an alias for the waiter.

### What stays the same, and what it costs

The event log format, ids, snapshots, sequence numbers, compaction, decay, clamping, cold storage, masking, CRUD and
its protections, knowledge versioning, and every waiter behaviour the tests check. The work is four new brain modules
(`purpose`, `episodes`, `constraints`, `usecase`), one extracted from today's flow (`suggest`), the generic `Intent`,
and moving the rest. It is a refactor across most files, not a rewrite.

## A second use case

To check that the target needs no further brain change, here is a second, unrelated use case mapped onto it: a
**study tutor** that helps students learn a course's topics over several sessions.

| Brain concept | Waiter | Study tutor |
|---|---|---|
| Goal | Each table served safely and well; the next one better | Each student masters the course's concepts; the next student is taught better |
| Role | Virtual waiter of La Neurona | Tutor for one course |
| Tasks (graph) | greeting → allergies → drinks → starters → mains → dessert → bill | greeting → check prior knowledge → explain → practise → check understanding → (back to explain, or) recap |
| Episode | A visit, from QR scan to payment | A study session, from opening to recap |
| Subject | None: visits are anonymous | The student, so later sessions know what was mastered |
| Facts | Menu, ingredients, allergens, pairings | Concepts, prerequisites (`concept -requires-> concept`), exercises, known misconceptions |
| Constraints | Never suggest or order a dish with a declared allergen; cancel it if an allergy comes later | Acting: never start a concept whose prerequisites the student hasn't mastered (read from the subject's summary). Replying: never state the answer to a graded exercise |
| Candidates and score | Dishes and drinks; pairing prior plus learned pairing and popularity | Explanations and exercises for the concept; prior difficulty plus learned "resolved this misconception" |
| Learned synapses | dish → drink pairings; dish popularity | misconception → explanation that resolved it; exercise → difficulty for this course |
| Outcome signals | suggestion accepted +0.5, declined −0.3, praised +0.3 … | solved after an explanation +0.5, still wrong −0.3, student asked to move on +0.1 |
| Agenda (idle) | check back after serving, refill, offer dessert, offer the bill | stuck for 3 minutes: offer a hint; no answer after a hint: offer an easier exercise |
| Understanding | order, ask allergens, recommend, pay … | answer, ask for a hint, ask why, skip, I'm done |
| Privacy | Card numbers, phones and emails masked | The same masking; the student is a subject id, never a name in a learned synapse |

**What the tutor writes:** its knowledge (`seed`), two constraints, `candidates` and `score`, an outcomes function,
two agenda rules, an awareness section, a vocabulary and its handlers. **What it doesn't touch:** any brain module.

**What the tutor shows about the design.** Its prerequisite rule is a graph query over facts plus the subject's
record, the same shape as the allergen guard (facts plus the episode's declarations), so one hook serves both. Its
flow loops (check → explain again), which today's line of stages can't express but `task -next-> task` read from the
graph can. And its learned synapses (which explanation resolves which misconception) are the tutor's version of the
waiter's pairings: built from outcome signals, decayed when unused, never overriding a constraint.

**What the second use case asks of the brain that the waiter doesn't.** Two things, both included in the target above
and in the changes below:

1. **Subjects.** An optional `subject` on an episode, and a per-subject summary neuron (`subject:<id>`, for the tutor
   the concepts mastered). The use case's `summarize` hook writes it as plain facts on the subject when an episode
   closes, never as learned weights, so constraints may read it. Constraints read the summary, not old episodes, so storing episodes away after a day (`examples/waiter_brain/orchestrator.py:35`) doesn't blind them;
   forgetting a subject on request deletes its summary and its episodes, active or stored away.
2. **A reply check.** The "replying" constraint moment. The waiter doesn't need it today, since its replies are
   built from facts by its own code; the tutor does, because its constraint is about what is said.

A third need sits with the use case, not the brain: if a tutor ever records student names in free text, masking
names is new work for `privacy.py` (today it masks card numbers, phones and emails only, `examples/waiter_brain/privacy.py:93`).

## Changes needed

In the order to do them. Effort is in working days for one developer who knows the code; risk is what could go
wrong and how to catch it.

### 1. Brain tests on a fake use case, first
**Covers B18.** A `tests/brain/` suite that tests the brain with no restaurant. What runs on today's code: the graph,
persistence and masking on a fake domain (neurons that aren't dishes), built without a `Waiter`. What is added as
each later step lands: the fake use case (two tasks, one constraint, one signal) with step 3 onwards, and an import
check that fails if `neurons/` imports a use case, with step 2.
- Files: `tests/brain/` (new), `tests/helpers.py`
- Effort: 1–1.5 days
- Risk: low. It only adds tests.

### 2. Split the package
**Covers B01, B09.** Create `neurons/` with `graph.py`, `store.py` and `privacy.py` moved as they are, its own
`__init__.py` exporting only brain modules, and a `pyproject.toml`. The old `examples/waiter_brain/graph.py`, `store.py` and
`privacy.py` become one-line re-exports, so nothing else changes yet, and `examples/waiter_brain/__init__.py` stops importing
the waiter. The rest of the waiter stays in `examples/waiter_brain/` until step 11. The `anthropic` SDK stays optional,
imported only by the LLM matcher.
- Files: `examples/waiter_brain/__init__.py`, `examples/waiter_brain/graph.py`, `examples/waiter_brain/store.py`, `examples/waiter_brain/privacy.py`,
  `neurons/__init__.py`, `neurons/graph.py`, `neurons/store.py`, `neurons/privacy.py` (new), `pyproject.toml` (new)
- Effort: 0.5–1 day
- Risk: low. Import paths change everywhere; the full suite and step 1's import check catch any miss.

### 3. Constraints at brain level
**Covers B08, B02.** `neurons/constraints.py` with the four moments (suggesting, acting, something changed, replying),
`neurons/suggest.py` as the only way to record a suggestion (it owns the suggestion node type, guarded in the graph),
and protected relations stored as
fact neurons instead of the allergen rule in the graph core. The allergen guard moves to
`usecases/waiter/allergens.py` unchanged and registers as the waiter's constraint, declaring `declares_allergy` as the
record kind it reads; `_place`, `_declare` and `_suggest_item` in the waiter call the brain instead.
- Files: `neurons/constraints.py` (new), `neurons/suggest.py` (new), `neurons/graph.py`,
  `usecases/waiter/allergens.py` (new, from `examples/waiter_brain/safety.py`), `examples/waiter_brain/waiter.py`,
  `examples/waiter_brain/recommender.py`
- Effort: 3–4 days
- Risk: **high**: this is where allergy safety lives. Mitigation: `tests/test_safety.py` and the allergy-greeting and
  kitchen tests must pass unchanged; break each constraint moment on purpose and see a safety test fail; a
  knowledge upgrade seeds the protection neuron into existing brains.

### 4. Purpose as data
**Covers B10, B11, B12.** `neurons/purpose.py` with goal, role, task and signal neurons, and the next task read from
`task -next-> task` links. The waiter's stages become its tasks (a knowledge upgrade turns today's `stage:*` neurons
into tasks and adds the goal, role and signals), and the waiter stops naming stages in code where the task graph can
answer.
- Files: `neurons/purpose.py` (new), `examples/waiter_brain/restaurant.py`, `examples/waiter_brain/waiter.py`
- Effort: 2–3 days
- Risk: medium. The service flow is behaviour customers see; the customer-agent simulations and the stage tests
  must give the same transcripts.

### 5. Generic episodes
**Covers B13.** `neurons/episodes.py`: open, advance, record, commit, close; pending suggestions that lapse; ids stay
`<kind>:<n>`, so no data migration. The waiter's `open_visit`, `_pending`, `_expire_pending` and `_on_pay` use it.
- Files: `neurons/episodes.py` (new), `examples/waiter_brain/waiter.py`
- Effort: 2 days
- Risk: medium. Restarts mid-visit and replayed logs must behave as today; the persistence and crash tests cover it.

### 6. Learning from the use case's outcome signals
**Covers B04, B14.** `neurons/learning.py` runs once per closed episode, exactly as `consolidate` does, but asks the use
case for its changes (`outcomes`). The waiter's rules move to `usecases/waiter/outcomes.py` with their current values.
- Files: `examples/waiter_brain/consolidation.py`, `neurons/learning.py` (new), `usecases/waiter/outcomes.py` (new)
- Effort: 1 day
- Risk: medium. Learned weights must come out identical: replay `demo.py`'s five nights before and after and compare
  every learned synapse.

### 7. The orchestrator for any episode
**Covers B05.** Episodes found by kind, learning through step 6, and an `awareness` hook for the waiter's dormant
dishes and tables needing staff. 
- Files: `examples/waiter_brain/orchestrator.py`, moved to `neurons/orchestrator.py`
- Effort: 1 day
- Risk: low. The orchestrator tests already cover store away, recall, prune and forget.

### 8. The agenda engine
**Covers B15.** `neurons/agenda.py` runs idle-time rules supplied by the use case, through the `say` channel and the
brain's pending suggestions (step 5), with no call into the waiter. `say` is introduced here as a plain callback and
becomes part of the contract in step 11. The waiter's moves move to `usecases/waiter/agenda.py`.
- Files: `examples/waiter_brain/proactive.py`, `neurons/agenda.py` (new), `usecases/waiter/agenda.py` (new),
  `examples/waiter_brain/customer.py`
- Effort: 1–1.5 days
- Risk: low to medium. The proactive tests and the customer-agent runs pin the timing.

### 9. Generic understanding
**Covers B07.** A generic `Intent` (name, text, source, entities, flags) and matchers driven by the use case's
vocabulary; the waiter's intents, phrases and LLM schema move to `usecases/waiter/intents.py`. Every waiter handler
that reads `intent.items`, `.allergens`, `.kind` or `.category` changes.
- Files: `examples/waiter_brain/nlu.py`, `examples/waiter_brain/llm.py`, `examples/waiter_brain/waiter.py`, `neurons/understanding.py` (new),
  `usecases/waiter/intents.py` (new)
- Effort: 2–3 days
- Risk: medium. Understanding regressions are easy to miss; rerun the before/after intent diff over every string in
  the tests and scripts (the method used in the staff-channel task) and require zero changes.

### 10. The admin API over a brain
**Covers B06.** `admin.handle` takes a brain, not a waiter; memory routes become `/admin/episodes/<id>/...`, with
`/admin/visits/...` kept as an alias.
- Files: `examples/waiter_brain/admin.py`, moved to `neurons/admin.py`; `examples/waiter_brain/server.py`
- Effort: 0.5 day
- Risk: low. The admin tests cover every route.

### 11. The waiter on the contract
**Covers B16.** `neurons/usecase.py` defines the contract; `usecases/waiter/` implements it with the pieces moved in
steps 3–9, and `server.py`, `staff.py` and `customer.py` follow.
- Files: `neurons/usecase.py` (new), `usecases/waiter/` (new), `examples/waiter_brain/waiter.py`, `examples/waiter_brain/server.py`,
  `examples/waiter_brain/staff.py`
- Effort: 1–2 days
- Risk: medium. It's where the moves meet; the full suite, `simulate.py` and `demo.py` must give the same results.

### 12. A second use case, as proof
**Covers B17.** A small study tutor in `usecases/tutor/`, built only on the contract, plus the two brain additions it
needs: subjects with a per-subject summary written by `summarize` (kept when the subject's episodes are stored
away, deleted when the subject is forgotten, so the orchestrator learns about subjects here), and the reply check. Its tests run in `tests/tutor/` with no brain change
allowed in the same commit.
- Files: `usecases/tutor/` (new), `tests/tutor/` (new), `neurons/episodes.py`, `neurons/constraints.py`,
  `neurons/orchestrator.py`, `neurons/usecase.py`
- Effort: 2–3 days
- Risk: low. It doesn't touch the waiter. If it needs a brain change beyond the two additions, the contract is wrong,
  which is exactly what it's there to find.

### 13. Documentation
**Covers B19.** `neurons/README.md`: purpose, episodes, constraints, learning, the contract, with the fake use case as
the worked example. The top-level `README.md` presents the brain first and the waiter as one use case.
- Files: `neurons/README.md` (new), `README.md`, `docs/DESIGN_VALIDATION.md`
- Effort: 0.5–1 day
- Risk: low.

**In total**, about 17–25 days (the sum of the estimates above, 17.5 to 24.5).

**Order and dependencies.** Step 1 comes first and grows with every step. Step 2 makes the brain importable on its
own. Step 3, the safety-critical one, comes next, so every later move happens behind the constraint hook. After it,
the steps depend on each other like this:

- step 4 (tasks as data) before step 5, because episodes advance through tasks;
- step 5 (episodes) before steps 6 and 8, because learning runs per closed episode and the agenda uses the brain's
  pending suggestions;
- step 6 (learning) before step 7, because the orchestrator consolidates through it;
- steps 9 (understanding) and 10 (admin API) need only step 2, and can go at any point after it;
- step 11 (the contract) after steps 3–10, since it gathers what they moved;
- step 12 (the tutor) after step 11, and step 13 (documentation) last.
