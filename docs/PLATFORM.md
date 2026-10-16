# The brain platform: goal and scope

Status: agreed with the project owner on 2026-10-16. This is the reference every later task is checked against: a
task that doesn't move the brain toward this document, or that only fits one use case, needs a reason. The detailed
designs live elsewhere: `docs/BRAIN_INDEPENDENCE.md` (the brain as an independent module), `docs/BRAIN_SERVER_DESIGN.md`
(the episode API and the resolution memory) and `docs/adr/0001-episode-api-contract.md` (the contract; accepted by the
owner on 2026-10-16, and recorded in the file, with a library-first amendment, by the current task).

## The problem

Every team that builds a support or task chatbot starts from scratch. The business logic has to live somewhere, and it
ends up in one of two places:

- **A large prompt or agent layer.** It's quick to start, but probabilistic: rules are forgotten, exceptions leak, the
  same question gets different answers, and nobody can say why the bot did what it did.
- **Custom backend code.** It's deterministic, but bespoke every time, and it grows with every exception.

This project's own first use case shows it. The virtual waiter handles 22 conversation exceptions in code (late
allergies, skipped questions, unsafe orders, declined suggestions, complaints, …; `README.md`, "Exceptions and how they
are handled"), and `waiter_brain/waiter.py` is about 700 lines, much of it exception handling. An e-commerce support bot on WhatsApp
needs as much logic in its backend to answer "where is my order?" safely. A sales call agent needs the same again for
qualifying questions, mandatory disclosures and discount limits.

## The goal

**A goal-driven brain platform. Any use case declares its purpose, knowledge and rules as data; the brain keeps the
goal active across episodes, enforces the rules deterministically, and learns from outcomes, durably and auditably.**

Building a chatbot then means writing a definition and connecting resolvers to the business's systems, not writing
decision code. The LLM is reduced to the language layer: it understands the customer and phrases the answer, while the
brain decides what is known, what is allowed, what is missing and what to do next.

## What it is not: an agent memory tool

The right-hand column describes the target. "Where it stands" below says which parts are built.

| | Agent memory tool | This brain |
|---|---|---|
| Purpose | Remember things for an agent's context window | Pursue a declared goal: goal, roles, tasks and signals as data |
| What it stores | Facts or summaries extracted from conversations | Three layers with different authority: curated facts (never learned), episodes, learned experience |
| How it's written | An LLM decides what to keep (probabilistic) | Deterministic rules and outcome signals; one guess never has a lasting effect |
| Role in decisions | Retrieval: "here is what I remember" | Takes part: ranks the allowed actions, vetoes the forbidden ones, refuses unsafe commitments |
| Learning | Accumulates text | Learns from outcomes: reinforcement, decay, evidence counts, long-term consolidation |
| Safety | None built in | Hard constraints that always beat learning |
| Forgetting | Ad hoc | Retention, pruning and erasure on request |
| Audit | Usually none | An append-only event log: any past state can be rebuilt and every decision explained |

The memory is necessary but not the point. If the project ever offers only storage and retrieval, it has drifted.

## Building a chatbot, before and after

| | Today, per chatbot | With the brain |
|---|---|---|
| Goal and flow | Scattered across prompt and code | Declared: goal, tasks, branches |
| Rules and exceptions | Prompt instructions, or `if`s in the backend | Declared constraints and policies, enforced deterministically |
| Entities (dishes, orders, products) | Custom lookups | Declared types; resolvers for live data |
| "What do I still need to ask?" | Prompt engineering | Required information per task, tracked by the brain |
| Next best action | The LLM guesses | The brain ranks the allowed actions: priors plus what worked before |
| Getting better | Manual prompt tuning | Learned from outcomes, with evidence and decay |
| "Why did it say no?" | Unknown | Explained from the rule and the event log |
| LLM integration | A hand-written prompt each time | One generic adapter: context and tools generated from the definition; the LLM proposes, the brain validates |

## Scope

| In scope: the brain platform | Out of scope: each product keeps it |
|---|---|
| Declaring a business: schema, purpose, rules, facts, priors, history | The channel: WhatsApp, voice and telephony, web UI |
| A decision API per turn: state, allowed actions, missing information, next action, vetoes | Speech-to-text, text-to-speech |
| Episodes, subjects, memory, learning, forgetting | Systems of record (orders, payments, CRM), reached through resolvers |
| A generic LLM adapter: generated context and tools, validation of the LLM's proposals | The LLM itself (Claude, through the Anthropic API or Bedrock) |
| Audit and explanations; setup interfaces (library, command line, admin API); templates | Each product's hosting and its own backend |

## A brain definition: six parts

Starting a brain for any use case means declaring six things. Nothing in the brain's code is specific to one use case.

| Part | What it declares |
|---|---|
| 1. The brain | Its own isolated space: identity, storage, retention policy, how subjects are identified (a pseudonymous id, never raw personal data), erasure |
| 2. Schema | Entity types and their properties; relations, marked learnable or safety-critical; **reference types** for live external entities (orders, shipments) with a freshness limit; id patterns and aliases for recognising entities in text; which properties are sensitive |
| 3. Purpose | The goal, roles, the task flow (with branches and loops), the information each task requires, the constraints, and the outcome signals |
| 4. Facts | The curated instances, validated against the schema, each with its provenance (manual, import, AI draft) and, for safety-critical facts, a sign-off |
| 5. Priors | Expert starting weights on learnable relations (a sommelier's pairings, an exercise's difficulty) |
| 6. History (optional) | Past episodes imported to warm up learning (past orders, past tickets) |

Every part is set up through one document format and updated through changesets that are validated as a whole before
anything is written, can be dry-run, report their differences, retire rather than delete, and are idempotent. Changes
go through the brain's own event log, so the brain keeps its knowledge history itself: what is live, who changed what,
and what it looked like on any date. Templates ("restaurant", "e-commerce support", "sales calls") hold parts 2 and 3;
a tenant instantiates one and adds its facts and priors.

## A turn, from the use case's side

1. **Understand.** The use case's LLM (or keyword matcher) reads the message and proposes intents and entities.
2. **Record and observe.** The use case records what was said and supplies the current state of any live entity it
   resolved (an order's status, as of now). The brain accepts a proposed entity only if it exists.
3. **Decide.** The brain returns the episode's state: what is still missing, which actions are allowed and why the
   others are not, the ranked next action, and anything that must be said.
4. **Phrase.** The LLM turns that into words; the brain can check the reply against disclosure rules before it is sent.
5. **Commit.** Actions with effects (an order, a refund, a booking) go through the brain, which can refuse them.
6. **Close and learn.** The episode closes with an outcome; signals that arrive later (a reopened ticket, a rating)
   still count.

The generic LLM adapter generates steps 1 and 4's context and tools from the definition, so no use case needs a
hand-written prompt to know its rules.

## Rule types

A small set of composable rule types, declared as data and evaluated by the brain. They read facts, observations and the
episode's records, never learned weights.

| Rule type | Vetoes or requires | Example | Status |
|---|---|---|---|
| Path hits a record | An option whose facts lead to something the episode declared | A dish containing a declared allergen | Designed; built in the current task |
| Path misses a fact | An option whose prerequisites the subject lacks | A lesson before its prerequisite is mastered | Designed |
| Reply omits a fact | A reply that reveals something it must not | A graded exercise's answer | Designed |
| Disclosure | Revealing an entity's details unless it belongs to the subject or the subject is verified | Order details on WhatsApp | New |
| Property predicate | An action outside a declared condition on properties, dates or thresholds | A refund more than 30 days after delivery; a discount above list | New |
| Required information | Moving on before a task's information is gathered | Budget and timing before a sales offer | New |
| Must say | Ending a step without a mandatory statement | A legal disclosure on a sales call | New |
| Unknown is unsafe | An option whose safety-critical facts are missing | A dish with unconfirmed allergens, for a table with an allergy | New (generalises the allergen rule) |

The known trap is a rule language that grows until it is as complex as the code it replaced. The rule set grows only
when one of the three reference use cases below needs it, and an in-process code hook remains the escape hatch for the
rare rule that truly needs code.

## Three reference use cases

| | Virtual waiter | E-commerce support (WhatsApp) | Sales call agent |
|---|---|---|---|
| Goal | Serve each table safely and well; the next one better | Resolve each request correctly on the first contact | Turn interested callers into well-fitted purchases |
| Episode / subject | A visit / none (anonymous) | A conversation / the customer (pseudonymous) | A call / the lead |
| Facts | Menu, ingredients, allergens, service flow | Catalogue, policies (returns, refunds, shipping) | Products, price lists, scripts, compliance rules |
| Live references | — | Orders, shipments, payments | Stock, the lead's CRM record |
| Rules | Allergens (path hits a record; unknown is unsafe) | Disclosure; refund window (property predicate) | Required information; must say; discount limit |
| Learns | Pairings, popularity | Which resolution works for which entity type, state and request | Which offer converts for which profile (needs exploration) |
| Late signals | — | Reopened ticket, rating | Purchase completed days later |

The waiter is built and validated by simulation and tests (Claude hasn't been tested live). The other two are the design
tests: a capability belongs in the platform when at least two of the three need it. The study tutor of
`docs/BRAIN_INDEPENDENCE.md` stays a fourth, smaller design test: the two "Designed" rule types above come from it, and
they are built only when a reference use case needs them.

## Design principles already proven in this repository

- Curated facts are never written by learning (`reinforce` writes only the learned layer).
- Constraints run before ranking; no learned weight can make an unsafe option win.
- One guess never has a lasting effect, for what can't be taken back: a payment or a table's "no allergies" counts only
  when the deterministic matcher agrees with the LLM (`waiter_brain/llm.py`), and feedback with no clear sentiment
  teaches nothing (`waiter_brain/waiter.py`, `waiter_brain/consolidation.py`). A sentiment only the LLM hears still
  changes popularity: a known limit.
- Learning follows what people did, counts distinct episodes, decays when unused, and needs five episodes to become
  long-term memory.
- Every change is written to an append-only log before it is applied; a restart rebuilds the same brain.
- Personal data is masked before it is understood or stored; episodes are stored away and forgotten after a retention
  period.
- The brain is standard-library Python and importable on its own (`neurons`, with its own tests on a fake domain).

## Where it stands

| Capability | State |
|---|---|
| Knowledge graph in three layers, write-ahead persistence, snapshots, cold storage, masking | Built (`neurons/`) |
| Learning: reinforcement, decay, long-term floor, evidence counts | Built |
| A complete use case on the brain (the waiter), 22 conversation exceptions handled | Built, but its rules are code, not data |
| Constraints and signals as data; episodes with suggest, commit, veto and close; a pip-installable library | The current task |
| The six-part definition with validation, provenance and changesets | Next |
| Requests inside an episode; the resolution memory | Designed (`docs/BRAIN_SERVER_DESIGN.md`, T4) |
| Live references with observations; late signals | New |
| The new rule types; exploration; the generic LLM adapter | New |
| HTTP wrapper and admin API | Designed (T7, T8) |
| Hosting: a container per brain first, serverless only after a store with one writer per brain | Planned (the ADR amendment in the current task) |

## Roadmap

Each item is a harnessed task; the order follows the dependencies.

1. **Episodes, constraints and signals as a library** (current task).
2. **Brain setup:** the six-part definition format, validation, provenance, changesets, templates (planned as the
   task after the current one).
3. **Live references and observations**, with entity recognition helpers from the schema.
4. **Requests and the resolution memory**, plus late signals.
5. **The new rule types**, each introduced with a reference use case that needs it.
6. **The generic LLM adapter:** generated context and tools; proposals validated by the brain.
7. **The HTTP wrapper and admin API**, for non-Python clients, and the first hosted deployment.
8. **The waiter on a definition:** its 22 conversation exceptions expressed as data, and `waiter.py` shrinking to
   the channel and the phrasing. This is the platform's proof.
9. **E-commerce support, sales calls and the study tutor as reference definitions**, built with no change to the brain
   in the same commit.

How this maps to the design's tasks (`docs/BRAIN_SERVER_DESIGN.md`, "Next tasks"): item 1 is the in-process subset of T1 and T3 (the
rest of T1 and T3, such as `advance`, the other rule shapes and the waiter's own allergen rule as data, follows in
items 2, 5 and 8); item 2 takes
in T2 (purpose as data, `advance`); item 4 is T4; T5 (orchestrator and agenda for any episode) and T6 (generic
understanding) come with items 6 and 8; item 7 is T7 and T8; item 8 is T9; T10 (the tutor) is folded into item 9;
T11 (documentation) goes with every item.

## Success criteria

1. A new chatbot is built by writing a definition and connecting resolvers, with no custom decision code: the commit
   that adds a reference definition changes nothing under `neurons/`.
2. The same engine runs the three reference use cases; only the definitions differ.
3. Every rule is enforced deterministically, and every decision can be explained from the rules and the log: each rule
   type has a test that breaks it on purpose and fails.
4. Each use case improves from its own outcomes: its outcome rate (suggestions accepted, requests resolved on first
   contact, calls converted) rises over simulated episodes compared with priors alone.
5. Each brain operation meets the design's target: 99% under 50 ms per brain on one machine, measured at the server,
   compaction excluded (`docs/BRAIN_SERVER_DESIGN.md`, "Operations"). Voice use cases depend on it.

## Risks

- **The rule-language trap:** contained by growing rule types only on demand from the reference use cases, with a code
  hook as the escape hatch.
- **The LLM boundary:** the LLM must never be able to bypass the brain. Commitments go only through the brain, and the
  adapter treats every LLM output as a proposal.
- **Scale:** one writer per brain is enough for a restaurant or a small shop (the 50 ms target above); large tenants
  will need partitioning or a different store behind the same event log.
- **Privacy:** subjects are pseudonymous, messages are masked, retention and erasure are part of each brain's
  definition.

## Open decisions

1. Who sets up a brain: developers through the library and API, or business users through a UI built on that API?
2. How strict the schema is: typed from the start, or open with optional types?
3. The tenancy unit: one brain per customer and use case, or one per customer shared by several use cases?
