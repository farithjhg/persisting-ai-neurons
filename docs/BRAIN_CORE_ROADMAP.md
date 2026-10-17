# Brain core roadmap

One brain core that gives customer-facing AI agents a memory that persists, learns from every conversation, and
never lets learning break a hard rule. It serves two products:

1. **AI Waiter Pro** (`farithjhg/ai-waiter-pro`, `farithjhg/ai-waiter-pro-backend-api`): the restaurant SaaS.
2. **An e-commerce customer support chatbot**, kept as a reference use case: no product repository yet, so it is
   built and tested inside this repository.

This repository's virtual waiter is the prototype that proved the brain's design (193 tests). It stays as the
brain's reference use case and regression suite.

## What the brain adds to each product

The products keep their own LLM (AI Waiter Pro uses Genkit with Gemini), their own UI and their own database
(Firestore). The brain sits beside them and does what an LLM call can't do on its own:

| Brain capability | AI Waiter Pro | E-commerce support chatbot |
|---|---|---|
| **Facts** (source of truth, never changed by learning) | Menu, ingredients, allergens, pairings, per restaurant | Catalogue, stock rules, return, shipping and warranty policies, per store |
| **Hard rules that beat learning** (checked before every suggestion and action) | Never suggest or accept a dish with a declared allergen; cancel conflicting dishes when an allergy comes late | Never promise a refund or discount outside policy; never reveal another customer's order; hand over to a person when the rules say so |
| **Episodes** (one conversation, with its outcome) | A table's visit, from QR scan to payment | A support conversation, from first message to resolved, escalated or abandoned |
| **Learning from outcomes** (Hebbian weights with decay) | What sells, what pairs, what guests accept or decline. Today `popularity` is `Math.random() * 100` (`src/ai/conversation-manager.ts:179` in ai-waiter-pro) | Which answers resolve which issues, which products cause which problems, which questions have no good answer yet |
| **Memory across episodes** (with consent and forgetting) | A returning guest's allergies and favourites | A customer's previous orders, tickets and how they were resolved |
| **Proactive moves** (the agenda) | Check back, refill, offer dessert, offer the bill | Follow up an unresolved ticket, confirm a fix worked |
| **Audit and forgetting** | Why the waiter suggested a dish; forget a guest on request | Why the bot answered as it did; forget a customer on request |

## The shape: a brain service with a typed client

Both products are TypeScript (Next.js, Node/Express) on Firebase; the brain is Python. So the brain is a
**service with an HTTP API**, not a library the products import:

```
 AI Waiter Pro (Next.js, Genkit)      E-commerce chatbot
        │  TypeScript client                │
        └───────────────┬───────────────────┘
                        ▼
            Brain service (HTTP API, one brain per tenant:
            a restaurant or a store; API keys per tenant)
                        │
            neurons/ core library (Python): graph, event log,
            constraints, episodes, learning, agenda, orchestrator
                        │
            usecases/waiter/      usecases/support/
```

The core stays a Python library inside the service, so this repository's tests keep running against it directly.
The products call the service at four moments: **sync facts** (menu or catalogue changes), **check** (may I
suggest or do this?), **record** (what happened in the conversation), **close** (the outcome, which drives
learning). The products' LLM still does the understanding; the brain receives structured events, so it needs no
language understanding of its own.

## Where it stands

From `docs/BRAIN_INDEPENDENCE.md`: of 19 requirements for an independent brain, 1 is implemented, 7 partial, 8
coupled to the waiter and 3 missing. The engine (graph, layers, event log, snapshots, decay, cold storage,
forgetting, masking) is reusable; importing it loads the waiter, learning and proactive moves are the waiter's,
episodes must be visits, and the allergen rule lives in the graph core.

That review's 13 changes are the backbone of this roadmap, with three adjustments for these two products:

- **The second use case is the e-commerce support chatbot,** not the study tutor (change 12).
- **Generic language understanding (change 9) is dropped.** Both products already classify intent with their own
  LLM and send the brain structured events.
- **A service API and a TypeScript client are added,** because the products can't import Python.

## Phases

| Phase | Name | Starts after | Effort (days) |
|---|---|---|---|
| 0 | Split out the core | — | 2–3 (reviewed) |
| 1 | Hard rules at brain level | 0 | 3–4 (reviewed) |
| 2 | Purpose, episodes and learning as the use case's data | 1 | 6–7 (reviewed) |
| 3 | Brain service API and TypeScript client | 2 | 6–9 |
| 4 | AI Waiter Pro on the brain | 3 | 6–10 |
| 5 | E-commerce support on the brain | 3 | 6–10 |
| 6 | Proactive moves, customer memory and measured learning | 4 | 7–11 |
| | **Total, one developer** | | **36–54** |

- **AI Waiter Pro gets the brain after phase 4:** 23–33 days.
- **Both products on the brain after phase 5:** 29–43 days.
- Phases 0–2 come from the reviewed plan in `docs/BRAIN_INDEPENDENCE.md`; phases 3–6 are first estimates and each
  gets a code-level review before it starts.

### Phase 0. Split out the core

Changes 1 and 2 of the independence review: brain tests on a fake domain, and a `neurons/` package (graph, store,
privacy) that imports nothing from the waiter, with re-export shims so the 193 tests run unchanged.

- **Done when:** `neurons/` imports no waiter module (checked by a test); the full suite passes unchanged.
- **Risk:** low.

### Phase 1. Hard rules at brain level

Change 3, built to the agreed contract in `docs/CONSTRAINT_CONTRACT.md` (`constraint/v1`): constraint neurons
as data, evaluated by a fixed engine with six check kinds (`path`, `membership`, `compare`, `count`, `required`,
`scope`) at three moments (`suggest`, `act`, `recheck`), failing closed, never reading the learned layer; one
guarded way to record a suggestion; use-case constraints that a tenant can't delete. The allergen guard becomes the waiter's
constraint, unchanged. This is the brain's main promise to both products, so it comes first.

- **Done when:** the safety, allergy-greeting and kitchen tests pass unchanged, and breaking each constraint
  moment on purpose makes a safety test fail.
- **Risk:** high (allergy safety). The unchanged safety suite is the acceptance test.

### Phase 2. Purpose, episodes and learning as the use case's data

Changes 4, 5, 6 and 7: goal, role, tasks and outcome signals as neurons; generic episodes (open, record, commit,
close, pending suggestions that lapse); learning that asks the use case what an episode's outcome teaches; the
orchestrator over any episode kind. Change 10 (admin API over a brain) folds into phase 3, change 11 (the waiter on
the contract) into phase 4.

- **Done when:** a fake use case with two tasks, one constraint and one signal runs on the brain with no waiter
  code; `demo.py`'s five nights give identical learned weights before and after.
- **Risk:** medium; the persistence, crash and customer-agent tests cover it.

### Phase 3. Brain service API and TypeScript client

- **Tenants:** one brain per restaurant or store, isolated on disk, with API keys per tenant (the products already
  scope integrations by restaurant).
- **Endpoints:** sync facts; check a suggestion or action; open, record and close an episode; ranked suggestions;
  explain a decision; forget a customer; the existing admin and awareness routes.
- **TypeScript client** published for the products, with types generated from the API schema.
- **Hosting:** a container next to the products (Cloud Run fits their Google/Firebase setup); decided in the
  phase's review.
- **Done when:** a TypeScript test opens an episode, is refused an unsafe suggestion, closes the episode, and sees
  the learned weights change; two tenants can't see each other's data.
- **Risk:** medium. Tenant isolation and keys are security work; covered by tests that try to cross tenants.

### Phase 4. AI Waiter Pro on the brain

- **Fact sync:** menu, ingredients and allergens from Firestore into the restaurant's brain on every change.
- **Hard rules:** Genkit's order and suggestion tools ask the brain before suggesting or accepting a dish.
- **Learning:** episodes recorded from the conversation; popularity and pairings come from the brain's learned
  layer instead of `Math.random()`.
- **Done when:** ai-waiter-pro's own tests pass, an allergen-unsafe suggestion is refused end to end, and
  recommendations change after simulated visits.
- **Risk:** medium. It touches the live product's ordering path; behind a per-restaurant feature flag.

### Phase 5. E-commerce support on the brain (reference use case)

`usecases/support/` in this repository: catalogue and policies as facts; constraints for refunds, discounts, privacy
and handover; support conversations as episodes; outcome signals (resolved, escalated, reopened, abandoned); and
simulated customers that test it end to end, as the waiter's customer agents do today. There is no product
repository yet; when one exists, it connects through the TypeScript client from phase 3.

- **Done when:** the support use case runs with no brain change (the proof the brain is generic), an out-of-policy
  refund is refused, and answers that resolve issues rank higher after simulated conversations.
- **Risk:** low to medium; it doesn't touch a live product.

### Phase 6. Proactive moves, customer memory and measured learning

- **Agenda engine** (change 8): the waiter's proactive moves and the chatbot's follow-ups as use-case rules.
- **Customer memory across episodes,** with consent, masking and forgetting on request.
- **Measured learning:** acceptance and resolution rates per cycle; counts and confidence behind learned weights;
  exploration over safe candidates so new dishes and answers get a fair chance; rollback of a bad learning cycle.
- **Done when:** both products show their metrics in the awareness report, and a deliberately bad learning rule is
  caught and rolled back.
- **Risk:** medium; shadow mode before switching.

## Not planned

- **A language model of the brain's own.** The products' LLMs understand; the brain remembers, checks and learns.
- **Generic language understanding in the brain** (change 9 of the independence review).
- **The study tutor** (change 12); the support chatbot is the second use case.
- **A memory product for coding agents.** Explored on this branch and set aside: it isn't what the two products need.

## How each phase runs

Each phase is one harnessed task (`.claude/harness/PROTOCOL.md`): a goal, a plan, a Definition-of-Done script,
human approval and an independent review after every step.
