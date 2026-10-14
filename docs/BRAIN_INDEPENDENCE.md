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
  loads the waiter and its knowledge (`waiter`, `restaurant`, `nlu`, `recommender`, `safety`, `consolidation`,
  `privacy`), because the package's `__init__.py` imports the waiter.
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
| `waiter_brain/graph.py` | MIXED | imports: none | Neurons, synapses, three layers, CRUD, activity, Hebbian `reinforce`, decay, snapshots | One domain rule: an `allergen` can't be deleted while `has_allergen` links exist (`waiter_brain/graph.py:125`). The layer docs and messages talk about restaurant knowledge, visits and serving guests (`waiter_brain/graph.py:5`, `waiter_brain/graph.py:7`, `waiter_brain/graph.py:124`, `waiter_brain/graph.py:142`); the rule that curated facts referenced by episodes can't be deleted is generic |
| `waiter_brain/store.py` | BRAIN | imports: graph | Event log, snapshot, wake-up (`waiter_brain/store.py:132`), compaction, cold storage | Nothing |
| `waiter_brain/consolidation.py` | MIXED | imports: graph | Idempotent learning from a closed episode | Every rule is the waiter's: the `restaurant:main` id (`waiter_brain/consolidation.py:12`), pairing suggestions `for_item` (`waiter_brain/consolidation.py:35`), course categories in the co-order rule (`waiter_brain/consolidation.py:47`), orders, popularity, feedback |
| `waiter_brain/orchestrator.py` | MIXED | imports: consolidation, graph, restaurant, store, waiter | The memory cycle: consolidate, store away, prune, forget, compact, awareness | Episodes are found as `type="visit"` (`waiter_brain/orchestrator.py:68`); dormant facts are menu items (`waiter_brain/orchestrator.py:173`); the report has `dormant_menu_items` (`waiter_brain/orchestrator.py:189`) and builds `needs_attention` from the waiter's allergy and staff props (`waiter_brain/orchestrator.py:192`); consolidation is hard-wired (`waiter_brain/orchestrator.py:25`). It takes a `Waiter` but only uses its graph (`waiter_brain/orchestrator.py:46`); the `waiter` import is for the command line only (`waiter_brain/orchestrator.py:209`) |
| `waiter_brain/admin.py` | MIXED | imports: graph | CRUD over neurons and synapses over HTTP, recall, forget, cycle, awareness | Takes the waiter to reach the graph (`waiter_brain/admin.py:93`); the routes are named after visits (`waiter_brain/admin.py:167`) |
| `waiter_brain/privacy.py` | BRAIN | imports: none | Masks card numbers, phones and emails (`waiter_brain/privacy.py:93`) | Nothing |
| `waiter_brain/nlu.py` | MIXED | imports: restaurant | The understanding seam (`waiter_brain/nlu.py:59`), the `Intent`, and the keyword matcher | The vocabulary is read from the graph, but the `Intent` fields are restaurant-shaped (items, allergens, wine or beer, course: `waiter_brain/nlu.py:47`), and the menu lexicon (`waiter_brain/nlu.py:104`), the allergy and staff phrases and the `[card]` payment case (`waiter_brain/nlu.py:172`) are the waiter's |
| `waiter_brain/llm.py` | MIXED | imports: nlu, restaurant | Constrained, validated LLM classification with a keyword fallback | The intent catalogue (`waiter_brain/llm.py:29`) and prompt (`waiter_brain/llm.py:48`) are a restaurant's; the schema enumerates dishes and allergens (`waiter_brain/llm.py:89`) with fixed wine/beer and course enums (`waiter_brain/llm.py:101`). The only third-party dependency, the `anthropic` SDK, comes in here (`waiter_brain/llm.py:137`) |
| `waiter_brain/proactive.py` | MIXED | imports: recommender, restaurant | An engine that fires idle-time rules once per episode (`waiter_brain/proactive.py:144`) | Every rule is a waiter's, in a fixed global list (`waiter_brain/proactive.py:130`): check back, refill, dessert, bill. The engine itself calls the waiter's private methods (`waiter_brain/proactive.py:152`, `waiter_brain/proactive.py:159`) and reads visit props (`waiter_brain/proactive.py:26`, `waiter_brain/proactive.py:150`) |
| `waiter_brain/safety.py` | USE-CASE | imports: none | The allergen guard, from facts only (`waiter_brain/safety.py:1`) | It is the waiter's hard constraint |
| `waiter_brain/recommender.py` | USE-CASE | imports: graph, restaurant, safety | Safe candidates ranked by pairing and learned weights | Menu items and restaurant popularity (`waiter_brain/recommender.py:29`) |
| `waiter_brain/restaurant.py` | USE-CASE | imports: graph | The curated knowledge: menu, allergens, pairings, stages (`waiter_brain/restaurant.py:88`), tables, upgrades | The restaurant itself (`waiter_brain/restaurant.py:110`) |
| `waiter_brain/waiter.py` | USE-CASE | imports: consolidation, graph, nlu, privacy, recommender, restaurant, safety | One visit from QR scan to payment (`waiter_brain/waiter.py:117`) | Seeds the restaurant when the brain is created (`waiter_brain/waiter.py:63`) |
| `waiter_brain/customer.py` | USE-CASE | imports: proactive | Customer agents that dine (`waiter_brain/customer.py:37`) | Personas are restaurant guests; the LLM mind uses the `anthropic` SDK (`waiter_brain/customer.py:215`) |
| `waiter_brain/server.py` | USE-CASE | imports: admin, consolidation, llm, orchestrator, proactive, restaurant, staff, store, waiter | The HTTP API, the service loop and the orchestrator loop (`waiter_brain/server.py:39`) | Built around the waiter |
| `waiter_brain/staff.py` | USE-CASE | imports: admin, waiter | Kitchen tickets and alerts (`waiter_brain/staff.py:31`) | Restaurant staff |

**What the inventory shows.** Two modules are reusable as they are (`store.py`, `privacy.py`). Seven are MIXED: each
holds a reusable mechanism wrapped around the waiter's rules (`graph.py`, `consolidation.py`, `orchestrator.py`,
`admin.py`, `nlu.py`, `llm.py`, `proactive.py`). Seven belong to the waiter. On top of that, the package entry point
imports the waiter (`waiter_brain/__init__.py:5`), so no module can be imported without the restaurant coming too.

## Requirement-by-requirement

Verdicts: IMPLEMENTED holds today; PARTIAL holds in part; COUPLED means the mechanism exists but is tied to the
restaurant; MISSING means nothing in the code does it.

### An independent module

| Req | Requirement | Verdict | Evidence |
|---|---|---|---|
| B01 | The brain is its own package, importable without any use-case module | COUPLED | One package holds brain and waiter. Its entry point imports the waiter (`waiter_brain/__init__.py:5`), so `import waiter_brain.graph` also loads `restaurant`, `nlu`, `recommender`, `safety` and `waiter`. Creating a `Waiter` seeds the restaurant into whatever graph it is given (`waiter_brain/waiter.py:63`) |
| B02 | The graph core holds no domain rules | PARTIAL | Neurons, synapses, layers and CRUD are generic (`waiter_brain/graph.py:116`), including the rule that curated facts referenced by episodes can only be retired. One rule is the waiter's: an `allergen` with `has_allergen` links can't be deleted (`waiter_brain/graph.py:125`). Docstrings and messages talk about visits and guests (`waiter_brain/graph.py:124`) |
| B03 | Persistence is domain-free | IMPLEMENTED | Every change goes through one write-ahead event (`waiter_brain/graph.py:181`); wake-up is snapshot plus replay (`waiter_brain/store.py:132`); cold storage takes any key and payload (`waiter_brain/store.py:88`). No restaurant name, id or rule appears in `store.py` |
| B04 | Learning primitives are generic; what to learn is supplied by the use case | PARTIAL | `reinforce` (clamped Hebbian update, `waiter_brain/graph.py:171`) and decay (`waiter_brain/graph.py:284`) are generic. What to learn from an episode is hard-coded in `consolidate` (`waiter_brain/consolidation.py:25`), which the waiter calls directly at payment (`waiter_brain/waiter.py:658`): nothing lets a use case supply its own rules |
| B05 | Memory orchestration works for any kind of episode | COUPLED | The cycle (consolidate, store away, prune, forget, compact) is a generic idea, but it finds episodes as `type="visit"` (`waiter_brain/orchestrator.py:68`), calls the waiter's `consolidate` (`waiter_brain/orchestrator.py:25`), reports dormant menu items (`waiter_brain/orchestrator.py:173`) and builds `needs_attention` from the waiter's allergy and staff props (`waiter_brain/orchestrator.py:192`) |
| B06 | The management API is generic | PARTIAL | CRUD over neurons and synapses, with layer and weight validation, is generic (`waiter_brain/admin.py:91`). It reaches the graph through the waiter (`waiter_brain/admin.py:93`), and the memory routes are named after visits (`waiter_brain/admin.py:167`) |
| B07 | The understanding seam takes its vocabulary and intents from the use case | COUPLED | There is a seam (`waiter_brain/nlu.py:59`) and the keyword matcher reads dish and allergen names from the graph (`waiter_brain/nlu.py:104`). But `Intent` has restaurant fields (`waiter_brain/nlu.py:47`), the intent catalogue and prompt are a restaurant's (`waiter_brain/llm.py:29`, `waiter_brain/llm.py:48`), and the schema's enums are fixed (`waiter_brain/llm.py:101`) |
| B08 | Hard constraints are a brain-level hook; the allergen guard is the waiter's constraint | COUPLED | "Facts are never learned" holds at brain level: `reinforce` only ever writes the learned layer (`waiter_brain/graph.py:177`). But "a constraint always beats learning" has no hook: the allergen guard is called by name from the recommender (`waiter_brain/recommender.py:8`) and the waiter (`waiter_brain/waiter.py:382`), and part of it sits in the graph core (`waiter_brain/graph.py:125`) |
| B09 | No third-party dependency and no import from a use case | PARTIAL | The brain's own modules use the standard library only (`waiter_brain/graph.py:26`). But the package entry point imports the waiter (`waiter_brain/__init__.py:5`), and the `anthropic` SDK lives in the same package (`waiter_brain/llm.py:137`, `waiter_brain/customer.py:215`), so it can't be packaged on its own |

### Its own goal

| Req | Requirement | Verdict | Evidence |
|---|---|---|---|
| B10 | The brain holds an explicit goal, as data | MISSING | No neuron, property or parameter states a goal. The root fact is the restaurant, with a name and a knowledge version only (`waiter_brain/restaurant.py:110`); "serve the table well, safely, from arrival to payment" exists only as the waiter's code |
| B11 | The role the brain plays is declared, as data | MISSING | Nothing declares a role. "Waiter" exists as a class name (`waiter_brain/waiter.py:60`) and in the LLM prompt's wording (`waiter_brain/llm.py:48`) |
| B12 | The group of tasks and their order are declared per use case, as data | PARTIAL | The service stages are neurons with an order and a prompt (`waiter_brain/restaurant.py:132`), read back in order (`waiter_brain/restaurant.py:164`). But what each task means is code: the waiter names stages directly (`waiter_brain/waiter.py:75`, `waiter_brain/waiter.py:657`), ties stages to menu categories, and the `next` links are never read |
| B13 | The episode is a generic unit: opened, moved through tasks, closed with an outcome, consolidated | COUPLED | All four moments exist, but only as the waiter's visit: opened with a greeting (`waiter_brain/waiter.py:68`), closed by payment (`waiter_brain/waiter.py:657`), consolidated straight after (`waiter_brain/waiter.py:658`); the orchestrator only knows `visit` nodes (`waiter_brain/orchestrator.py:68`) |
| B14 | Outcome signals that drive learning are defined by the use case, in terms of its goal | COUPLED | The signals and their sizes are constants in the brain's consolidation (`waiter_brain/consolidation.py:6`): accepted, rejected, co-ordered, ordered, liked, disliked. They match the waiter's goal well, but another use case can't define its own (`waiter_brain/consolidation.py:38`) |
| B15 | Keeping the goal active is a generic engine with use-case rules | COUPLED | The engine exists: rules fire after a quiet time, once per episode (`waiter_brain/proactive.py:144`). But the rules are one fixed global list of waiter moves (`waiter_brain/proactive.py:130`), and the engine calls the waiter's private methods (`waiter_brain/proactive.py:152`) |

### The waiter as a use case

| Req | Requirement | Verdict | Evidence |
|---|---|---|---|
| B16 | The virtual waiter is a use case on top of the brain | PARTIAL | The waiter is its own class (`waiter_brain/waiter.py:60`) with its own knowledge module (`waiter_brain/restaurant.py:88`). But part of it lives inside brain modules: its learning rules (`waiter_brain/consolidation.py:12`), its proactive moves (`waiter_brain/proactive.py:130`) and its allergen rule (`waiter_brain/graph.py:125`) |
| B17 | A second use case can be built without changing the brain | MISSING | There is no second use case. One couldn't be built without editing the brain: episodes must be `visit` nodes (`waiter_brain/orchestrator.py:68`), learning is the waiter's (`waiter_brain/consolidation.py:25`), and importing the brain loads the waiter (`waiter_brain/__init__.py:5`) |
| B18 | The brain has its own tests, separate from the waiter's | PARTIAL | Graph and persistence are tested directly (`tests/test_graph.py:4`), but the shared test helpers import the waiter (`tests/helpers.py:6`), and the CRUD, orchestrator and consolidation tests go through a `Waiter` |
| B19 | The documentation presents the brain as a reusable module and the waiter as one use case | COUPLED | The package calls itself the "virtual waiter brain" (`waiter_brain/__init__.py:1`), and the README presents the brain through the waiter (`README.md:5`). Nothing documents how another project would use the brain |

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
                             protected relations read from the graph       (from waiter_brain/graph.py)
  store.py                   event log, snapshot, compaction, cold storage, wake-up            (moved as is)
  privacy.py                 masking before anything is understood or stored                   (moved as is)
  purpose.py                 NEW: goal, role, tasks and signals as neurons; reads the task graph
  episodes.py                NEW: open, advance, record, close; pending suggestions that lapse;
                             commitments; optional subject                                     (from waiter.py helpers)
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
(including what the episode's subject has done before), **never learned weights**, so no amount of learning can turn
a forbidden option into an allowed one.

| Moment | Hook | Brain behaviour |
|---|---|---|
| Suggesting | `allows(brain, ep, candidate)` | `brain.suggest` asks the use case for candidates, drops every vetoed one, scores the rest, records the winner. Recording a suggestion any other way is refused |
| Acting | `allows(brain, ep, action)` | `brain.commit` refuses a vetoed action and returns the reason, so the use case can explain and offer an alternative |
| Something changed | `recheck(brain, ep, commitments)` | When an episode's constraint inputs change (a new declaration), the brain re-checks every open commitment and reports the conflicts; the use case decides what to do (the waiter cancels) |
| Replying | `allows_reply(brain, ep, text)` | Optional: a reply can be vetoed or rewritten before it is said |

Plus two rules that don't need the use case at all:

- **Facts are never learned.** Unchanged: `reinforce` only writes the learned layer (`waiter_brain/graph.py:177`).
- **Protected relations are data.** The allergen rule in the graph core (`waiter_brain/graph.py:125`) becomes a
  `protection` fact neuron the waiter seeds ("a node of type allergen can't be deleted while it has `has_allergen`
  links"). The generic graph reads protections from the graph itself, so a brain opened without the waiter still
  enforces them.

**The waiter's allergen guarantees, mapped (six today):**

| Guarantee today | Where today | Kept by |
|---|---|---|
| Allergen answers come from facts only | `waiter_brain/safety.py:1` | Unchanged: the guard moves to `usecases/waiter/allergens.py` as is, and constraints never see learned weights |
| Learning never ranks an unsafe dish | `waiter_brain/recommender.py:19` (filters before ranking) | `brain.suggest`: constraints run before `score` |
| An unsafe dish is never suggested | `waiter_brain/waiter.py:382` | `brain.suggest` is the only way to record a suggestion, and it re-checks the constraints |
| An unsafe order is refused | `waiter_brain/waiter.py:519` | `brain.commit` with the "acting" hook |
| A late allergy cancels conflicting dishes | `waiter_brain/waiter.py:310` | The "something changed" hook: the brain reports the conflicting commitments, the waiter cancels them and their tickets |
| An allergen can't be deleted while linked to food | `waiter_brain/graph.py:125` | A protected relation stored as data |

The tests that check these today (`tests/test_safety.py:53`, `tests/test_safety.py:65`, the allergy-greeting and
kitchen tests) move with the waiter and must pass unchanged: that's the acceptance test for the split.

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
| Constraints | Never suggest or order a dish with a declared allergen; cancel it if an allergy comes later | Acting: never start a concept whose prerequisites the student hasn't mastered (read from the subject's past episodes). Replying: never state the answer to a graded exercise |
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

1. **Subjects.** An optional `subject` on an episode, the subject's past episodes readable by constraints, and the
   orchestrator keeping a returning subject's history while still forgetting it on request.
2. **A reply check.** The "replying" constraint moment. The waiter doesn't need it today, since its replies are
   built from facts by its own code; the tutor does, because its constraint is about what is said.

A third need sits with the use case, not the brain: if a tutor ever records student names in free text, masking
names is new work for `privacy.py` (today it masks card numbers, phones and emails only, `waiter_brain/privacy.py:93`).
