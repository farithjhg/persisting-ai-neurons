# Goal

Audit the current code against the original design proposal, requirement by requirement, and write down
in `docs/DESIGN_AUDIT.md` what matches, what diverges, what is missing, and which code changes are needed.

## Scope

May change:
- `docs/DESIGN_AUDIT.md` (new)
- `README.md` and `docs/DESIGN_VALIDATION.md`: only to add a link to the audit

Must not change:
- Any code or test: `waiter_brain/`, `tests/`, `simulate.py`, `demo.py`, `requirements.txt`, `.claude/`

## Non-goals

- Implementing the changes the audit recommends. They are proposed with files, effort and risk, so a
  follow-up task can implement the ones you choose.
- Re-auditing features added after the proposal (LLM understanding, allergy-first greeting, proactive
  service, customer agents, CRUD, orchestrator), except where they satisfy or affect an original requirement.

## The original design proposal (frozen reference)

Source: the design proposal given in the session ("Do you understand my idea?" answer), the AI-NEURON
lessons it said would be reused, and the project vision. Each item is audited as **R01–R33**.

Three kinds of memory
- R01 Restaurant knowledge graph (facts: dishes, ingredients, allergens, wines, beers), entered by the restaurant, permanent
- R02 Visit graph per table, from arrival to payment, archived after the visit
- R03 Learned weighted links, strengthened when a suggestion is accepted and weakened when declined (Hebbian)
- R04 Learned links nobody uses fade slowly over time

Flow of a visit
- R05 The visit opens when the customer arrives, with a greeting
- R06 Each message is understood into an intent plus entities
- R07 Each message is written into the visit graph (utterance, order, declared allergy...)
- R08 Answers and recommendations come from the knowledge graph plus the learned links
- R09 A hard allergen safety check applies to everything recommended or served
- R10 The stage moves forward: DRINKS → STARTERS → MAINS → DESSERT → COFFEE → BILL
- R11 The service stages are themselves a graph, and the waiter adapts when a customer goes out of order (e.g. dessert first)
- R12 Paying closes the visit and triggers consolidation ("sleep"), so the next table gets a wiser waiter

Facts vs experience
- R13 Allergen information is never learned from conversations; it comes from dish → ingredient → allergen
- R14 Learned links only rank options that are already safe; they never override a fact
- R15 Prices and the bill are exact records, not learned guesses

Backend parts
- R16 Graph engine: nodes, typed links, weights, timestamps, traversal queries
- R17 Persistence: append-only event log plus periodic snapshots
- R18 The brain can be rebuilt, or replayed to any point in time
- R19 Visit manager: many tables at once, each with its own visit graph and stage
- R20 Understanding and reply layer: text → intent and entities, graph answers → natural sentences
- R21 Recommendation engine: safe candidates from the restaurant graph, ranked by learned links
- R22 Consolidation job when a visit closes, updating learned weights
- R23 API for the customer channel (phone via QR code, tablet, or voice)
- R24 API for staff: kitchen tickets, "call a human waiter"

Lessons from AI-NEURON the proposal said to reuse
- R25 Local-first: raw data stays on the restaurant's machine
- R26 Sanitize secrets and personal data before anything is sent to an LLM
- R27 Loop detection that stops runaway automated behaviour
- R28 Digests: human-readable summaries of recent activity

Project vision
- R29 Knowledge is generated as graph neurons with every user interaction, and persists across restarts
- R30 No external libraries: everything is built from scratch on the standard library (the user's stated rule)

Open questions the proposal raised (audited for whether they are tracked or decided, not necessarily built)
- R31 Returning customers recognised, with consent
- R32 Several diners per table: separate orders and allergies, split bill
- R33 Payment: hand-off to an existing payment system, or bill only

## Acceptance criteria

1. `docs/DESIGN_AUDIT.md` has one table row per requirement R01–R33, each with exactly one verdict:
   IMPLEMENTED, PARTIAL, DIVERGES, MISSING or DEFERRED.
2. Every IMPLEMENTED, PARTIAL or DIVERGES row cites at least one code location as `path:line`, and every
   cited location exists in the repository.
3. Every PARTIAL, DIVERGES or MISSING requirement has an entry in the "Changes needed" section with its id,
   the proposed change, the files it touches, and an effort and risk estimate.
4. The document has the sections Summary, Method, Requirement-by-requirement, Changes needed and
   Intentional divergences, has no TODO, TBD or placeholder text, and is between 1,500 and 6,000 words.
5. No code or test changed relative to the base commit, and all 113 tests still pass.
6. The reviewer re-checks at least five cited code locations and confirms that each verdict matches the code.
