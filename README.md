# persisting-ai-neurons

When you work on a project with an AI agent, you generate a tremendous amount of thinking — ideas, decisions, debates, and architectural choices. You save your code with Git, but you have never saved the context and thinking behind the code — the reasoning that created it in the first place.

This repository explores *persisting neurons*: a brain made of a knowledge graph that grows with every interaction, is kept on disk, and wakes up after a restart knowing everything it learned. The use case is a **virtual waiter** that looks after a restaurant table from the moment guests scan the QR code until they pay, and getsq1 better with every guest.

It's a design-validation prototype: the aim is to prove the design covers everything a real waiter needs before building the product. The brain uses Python's standard library only. The command-line tools read the API key from a `.env` file with python-dotenv, and only the optional LLM layer needs the Anthropic SDK. 

## Contents

- [Quickstart: a brain for Claude Code in five minutes](docs/QUICKSTART.md) · [Stability contract](docs/STABILITY.md)
- [Quick start](#quick-start)
- [How the brain is organised](#how-the-brain-is-organised)
- [Main flow](#main-flow)
- [Exceptions and how they are handled](#exceptions-and-how-they-are-handled)
- [Validated scenarios](#validated-scenarios)
- [Known limits and what is not yet validated](#known-limits-and-what-is-not-yet-validated)
- [Project layout](#project-layout)

## Quick start

For the generic Brain Server, use the [Brain Console](apps/console/README.md): a local web client with all 29 native operations, JSON knowledge import, evidence inspection, and downloadable OpenAPI/JSON Schema contracts. Its **DEMO** contains returns and waiter reuse workflows with simulated sources, explicit approval, measured work and separate preserving-restart/reset controls; the primary flows need no model key.

The additive [knowledge reuse pilot](docs/KNOWLEDGE_REUSE.md) exposes `KnowledgeBrain.observe/publish/revoke/resolve/feedback` through Python, HTTP, MCP and TypeScript. Current scoped evidence may answer without repeated model reasoning; otherwise the resolver returns `refresh`, `clarify` or `reason`. Feedback is not factual authority. Offline fixtures demonstrate call routing, not real dollar savings. The offline gate passes with documented baseline compatibility exceptions; production readiness is **NOT ESTABLISHED**.

```
pip install -r requirements.txt                   # python-dotenv for .env; the Anthropic SDK for the LLM layer
python3 -m unittest discover -s tests -t tests    # 1140 tests
python3 -m unittest discover -s tests/brain -t tests  # the 526 brain-only tests, no waiter involved
python3 simulate.py                               # four customer agents dine, then the brain sleeps on it
python3 demo.py                                   # five nights of service with restarts and learning
```

**The brain holds no business logic.** The core is the `neurons` package; every use case lives with its host
application or under `examples/`. The restaurant waiter below (`examples/waiter_brain`, with the simulator) is one
example; `examples/ecommerce_support` is another. A host with its own model uses the generic consult API: it asks
the brain before each model call (`recall`), teaches it the answer on a MISS (`learn`, optional `ttl_seconds` and an
opaque context `version`), ranks its own candidates by what worked (`rank`, `feedback`, learned when a session
closes) and keeps evidence (`observe`). Labels and candidates are opaque strings; the only screening is personal data.
Deterministic safety is a generic rule engine: the host declares a catalogue (items, what they have directly or
through components, whether it has data for them, exclusion rules as relation paths), a session `declare`s what it
excludes, and `check` returns `allowed`, `vetoed` (with the path) or `unknown` (no data is never allowed), with
`alternatives` among the host's items. The brain never knows what an item or a property means.

```
NEURONS_BRAIN_TOKEN=... NEURONS_ADMIN_TOKEN=... python3 -m neurons.server --brain ./brain/waiter --port 8765
# POST /v1/brains/waiter/consult/sessions | recall | learn | rank | feedback | observe | forget | declare | check | alternatives
# PUT  /v1/brains/waiter/admin/consult/catalogues/<name> (admin token) · GET /v1/brains/waiter/consult/catalogues/<name>
# POST /v1/brains/waiter/consult/sessions/<s>/close · GET /v1/brains/waiter/consult/answers | metrics
```

Run the restaurant example (the simulator's waiter) as a server:

```
echo "ANTHROPIC_API_KEY=..." > .env               # or export it; .env is git-ignored, the real environment wins
echo "ANTHROPIC_WORKSPACE_ID=..." >> .env         # only if the key is not scoped to a workspace
python3 -m examples.waiter_brain.server --brain ./brain --print-qr --admin-token "$TOKEN" --staff-token "$STAFF_TOKEN"
python3 -m examples.waiter_brain.server --brain ./brain --nlu rules   # offline: keyword matcher instead of Claude
```

Use the brain from Claude Code: the checked-in [`.mcp.json`](.mcp.json) registers `neurons` as an MCP server (`python -m examples.waiter_brain.brain_mcp --brain ./brain`), so a new Claude Code session in this repo offers the brain's tools (`brain_query`, `brain_open_episode`, `brain_record`, `brain_suggest`, `brain_commit`, `brain_settle`, `brain_close_episode`, knowledge and trust tools) after you approve the server. It is `neurons.mcp` over a brain seeded on open with the restaurant's knowledge, so it works without admin tools, from an empty `./brain` or from one the waiter trained (`python3 demo.py ./brain`, whose nights end a few days before now so their lessons have barely faded). Seeding declares the waiter's allergen guard as `constraint:allergens`: record the table's allergies as `brain_record` with kind `allergy` and allergen ids in `mentions` (`allergen:nuts`), and an item reaching one, through an ingredient or directly, is vetoed in `brain_suggest` and refused by `brain_commit` however much it was learned. The guard fails closed: an `allergy` record naming a neuron that does not exist (`allergen:milk` for `allergen:dairy`), or the kind written `Allergy`, is refused rather than stored and ignored. It also declares `signal:pairing-accepted` / `-rejected` on `pairs_with` with the waiter's own consolidation deltas (+0.5 / -0.3), so closing an episode learns from its settled pairing suggestions what a waiter visit would; a lapsed one teaches nothing. Waiter visits and API episodes number `visit:` ids from one counter, so neither reuses an id the other issued, even once a visit is stored away, and erasing a waiter visit never touches an API episode. Only one process may hold a brain: stop the waiter server first, or point the MCP server at a running Brain Server instead (`"args": ["-m", "neurons.mcp", "--url", "http://127.0.0.1:8000", "--name", "<brain>"]` with `NEURONS_BRAIN_TOKEN` in `"env"`; that brain is seeded by whoever runs the server). Add `--enable-admin` for the admin tools. `tests/server/test_mcp_waiter.py` covers each of these, the `.mcp.json` command included, over stdio and across a restart.

`.mcp.json` also registers `repo-brain` (`python3 -m examples.repo_brain.mcp --brain ./.neurons/repo-brain`): a brain for developing this repository, and the first Neurons domain other than the restaurant. It is the generic engine seeded on open from [`examples/repo_brain/pack.json`](examples/repo_brain/README.md): the repository's areas and checks, `constraint:task-scope` (an area whose `scope:<area>` a harness task records as `must_not_change` is vetoed by `brain_commit`) and `constraint:human-only` (the harness gate files are vetoed in every episode). Its harness episodes learn which checks catch problems in which area, from real outcomes, and keep the lesson across restarts. `.claude/harness/PROTOCOL.md` ("Brain") says how a harness task uses it. It runs without admin tools, so only an edit to `pack.json` changes its rules. It advises rather than enforces: no `PreToolUse` hook stops an edit made without `brain_commit` yet. `tests/server/test_repo_brain.py` covers it.

| Command | What it does |
|---|---|
| `simulate.py [--persona NAME] [--llm-customer] [--llm-waiter] [--brain DIR]` | Seats customer agents; prints each conversation and a service report |
| `simulate.py --http <QR link> --speed 60` | A customer dines over real HTTP against a running server |
| `python3 -m examples.waiter_brain.server --speed 60` | Compresses time for simulations (one restaurant minute per real second) |
| `python3 -m examples.waiter_brain.orchestrator --brain DIR [--cycle]` | Runs one memory cycle and prints the brain's awareness report |

## How the brain is organised

**Neurons and synapses.** Everything the waiter knows is a node (a neuron) or a typed, weighted link (a synapse) in one graph, in one of three layers:

| Layer | What it holds | Who changes it |
|---|---|---|
| **Fact** | Menu, ingredients, allergens, sommelier pairings, the service flow, tables and their QR codes | The restaurant (seeded, or through the admin API). Never changed by learning |
| **Episodic** | One visit: who said what, orders, declared allergies, suggestions and their outcome, feedback | The waiter, during the visit |
| **Learned** | Experience across visits: which drink goes with which dish, how popular each dish is | Consolidation after each paid visit. Fades when unused |

**On disk** (one brain directory):

| File | Purpose |
|---|---|
| `events.jsonl` | Append-only log. Every change is written here before it is applied, so a crash can't lose a change the waiter acted on |
| `snapshot.json` | The whole active brain at a sequence number. Waking up loads it and replays only later events |
| `archive/` | Cold storage: visits the orchestrator stored away, one file each |

## Main flow

```
 Guest scans the table's QR code
        │
        ▼
 1. SEAT ─────────── new visit at that table (a second phone joins the same visit)
        │
        ▼
 2. GREET + ASK ALLERGIES ── "Good evening and welcome! ... any food allergies or intolerances?"
        │
        ▼
 3. EACH MESSAGE ─── understand → remember → answer behind the allergen guard → advance the stage
        │            DRINKS → STARTERS → MAINS → DESSERT → BILL
        │
        │   meanwhile, every second, the waiter "walks the floor" (proactive service)
        ▼
 4. PAY ──────────── visit closes → consolidation: the brain learns from it
        │
        ▼
 5. SLEEP ────────── every 10 minutes the orchestrator stores away, prunes, forgets and compacts
        │
        ▼
 Next guest: served by a slightly wiser waiter, even after a restart
```

### 1. Seating by QR code

Each of the 12 tables has a QR code holding a link with an unguessable token (`GET /t/<token>`). Scanning it opens a visit at that table. A second guest scanning the same table joins the open visit instead of opening another. Once the bill is paid, the table is free for the next guests.

A party that leaves without paying doesn't hold the table forever. A visit with no activity for 4 hours
(`abandon_after_minutes`, default 240) is **abandoned**: it closes with `outcome="abandoned"` (a paid one gets
`outcome="paid"`), the brain learns from it exactly as from a paid visit, and it is then stored away and forgotten
like one. The orchestrator abandons quiet visits on each cycle (reported under `"abandoned"`), and a guest who scans
the QR code of a table quiet for that long gets a new visit instead of joining the old party; after a shorter gap
(30 minutes, say) they still join.

### 2. Greeting and the allergy question

The waiter's first words always ask about allergies. The visit records `allergy_check`: `pending`, `none` or `declared`.

- "No", "none", "no allergies" (even inside an order: "No allergies, two beers please") → `none`, on to drinks.
- "Yes" → "Which allergy should I note?" → "Nuts" → `declared`, the kitchen is informed, on to drinks.
- If the table skips the question, the waiter asks once more, in place of the next-course question, so there is only one question at a time. After two tries it stops and the visit is flagged for staff.

### 3. Each customer message

0. **Mask.** Before anything else, card numbers (Luhn-valid, 13–19 digits), phone numbers and email addresses are
   replaced with `[card]`, `[phone]` and `[email]`. Claude, the visit graph and every file on disk only ever see
   the masked text. "3 Estrellas", prices, times and table numbers are left alone. A typed card number is never
   taken as payment: the waiter asks the guest not to type card details.
1. **Understand.** Claude (`claude-opus-5-5`) classifies the message into an intent: order, describe, ask about allergens, ask for a recommendation, accept or decline a suggestion, give feedback, ask for the bill, pay, and so on. Claude may only answer with dishes and allergens that exist in the graph. If Claude is unavailable or answers badly, the keyword matcher takes over for that message. The keyword allergy detector always runs as well.

   **One guess never has a lasting effect.** What can't be taken back counts only when Claude and the keyword
   matcher both hear it:
   - A payment only Claude hears ("I think we're ready to settle up") shows the bill and asks "How would you like
     to pay?"; the visit stays open until a payment both hear ("Card").
   - A "no allergies" only Claude hears (the answer itself, Claude's "no allergies" alongside an order, or a "no"
     while the allergy question is open) is never recorded: the waiter asks again, "Just to be sure I have it
     right: does anyone at the table have any food allergies or intolerances?". The rest of the message (an order,
     say) is handled as usual.
   - Feedback with no clear sentiment is recorded as neutral: no staff alert, no change in the dish's popularity,
     and the waiter just thanks the guest.

   When Claude is off or fails, the keyword matcher alone decides, exactly as before.
2. **Remember.** The message, the dishes and allergens it mentions, orders, suggestions and feedback become episodic neurons of the visit. The neurons involved record that they were used.
3. **Answer.** Answers come from facts. Allergen answers come only from facts: dish → ingredient → allergen. Recommendations start from safe dishes only, ranked by the sommelier's pairing plus what was learned. Prices are frozen when the dish is ordered.
4. **Advance.** The service stage moves forward as courses are ordered. After a main course, the waiter suggests a drink to pair with it. Dessert is offered only after the main course has been eaten.

### Proactive service

A real waiter doesn't wait to be called. A service loop checks every open table every second. Each move fires only when the table has been quiet for a while (so the waiter never interrupts), and at most once per visit.

| Move | When | What the waiter says |
|---|---|---|
| `settle_in` | No answer to the greeting for 3 minutes | "No rush at all. Whenever you're ready, just let me know about any allergies and what you'd like to drink." |
| `help_choose_drink` / `_starter` / `_main` | Stuck on a course for 3–4 minutes | A safe, popular suggestion: "Shall I bring you one?" |
| `check_back` | 4 minutes after the main course is served | "How is the Ribeye Steak? Is everything to your liking?" |
| `refill` | A drink served 25+ minutes ago, during the meal | "Can I get you another Malbec?" |
| `offer_dessert` | Main course finished | "I hope you enjoyed the … Can I tempt you with a dessert?" |
| `offer_bill` | Dessert finished, or dessert offered and not taken | "Can I get you anything else, or shall I bring the bill?" |

**Kitchen time.** Every order line becomes a kitchen ticket (see the staff API below). When the kitchen marks a dish
served, that real time drives the service: the check-back comes 4 minutes after it. While a dish is `preparing`,
the waiter doesn't check back, offer dessert or bring up the bill, for at most 3× the dish's preparation time
(45 minutes at least, counted from the order), so a ticket nobody updates can't stall the table. Without a
kitchen report, a simulated kitchen is the fallback: drinks 3 min, starters 12, mains 20, desserts 8, plus
eating time.

### 4. Payment and learning (consolidation)

Paying (or being abandoned) closes the visit and the brain learns from it, exactly once:

| What happened | Learned synapse | Change |
|---|---|---|
| Guest accepted a pairing suggestion | dish → drink | +0.5 |
| Guest declined it and didn't order it | dish → drink | −0.3 |
| Guest declined it but ordered it anyway in the same visit (not cancelled) | dish → drink | +0.5, as accepted |
| Guest chose a drink or dessert with a dish themselves | dish → drink/dessert | +0.2 |
| Dish ordered | restaurant → dish (popularity) | +0.1 |
| Guest praised it / complained about it | restaurant → dish (popularity) | +0.3 / −0.5 |
| Guest's feedback had no clear sentiment (neutral) | — | none |

Only what was ordered *at or after* a dish counts as going with it: an aperitif says nothing about the steak. Learned weights stay between −2 and +5 and halve every 30 days unless they are used again.

Learning follows what guests did, not only what they said: "No thanks" followed by ordering that very wine is a
yes, credited once (the co-ordering rule doesn't add to it).

**Long-term memory.** Once a learned synapse has reached a weight of 1.0 (`LONG_TERM_AT`, in either direction)
**and** at least 5 distinct visits (`LONG_TERM_EPISODES`) taught it in that direction, it is long-term memory: decay
never takes it below a quarter (`LONG_TERM_SHARE`) of the strongest weight it ever had, in the same direction.
Weight alone isn't evidence: three guests can push a pairing past 1.0, but a pattern three guests showed fades like
any other. Each visit counts once per synapse, however often it reinforced it (ordering a dish and praising it is
one visit); positive and negative visits are counted apart. A pairing 20 guests took keeps 1.25 after a quiet year
and is still offered first, so a season with the restaurant closed doesn't erase what it learned. Feedback can still
move it: a decline lowers it, and decay then stops at whichever is lower, what the decline left or a quarter of the
peak; feedback that flips its sign fades as usual. The peak and the visit counts are kept in the event log,
snapshots and cold storage, so the floor survives restarts and compaction. The brain counts visits only when the use
case says which visit taught a synapse (`reinforce(..., episode=visit_id)`, as consolidation does); a synapse taught
without visit ids, or written by an older log, keeps the earlier rule (1.0 is enough) until a counted visit reaches
it; from then on only counted visits count, and one that was already long-term when counting started stays long-term
in that direction. A synapse that never reached 1.0, such as a single visit's, fades and is pruned as before.

### 5. Memory orchestration (the brain's sleep)

Every 10 minutes (and on demand) the orchestrator manages the brain's memory and reports on it:

| Step | Rule |
|---|---|
| Abandon | Open visits with no activity for 4 hours are closed as abandoned and learned from |
| Consolidate | Any closed visit not yet learned from (for example after a crash right after payment) |
| Store away | Closed visits unused for 1 day move to cold storage; `recall` brings one back intact |
| Prune | Learned synapses below 0.05 and unused for 60 days are deleted (decay never takes long-term ones that low) |
| Forget | Stored-away visits older than 90 days are deleted (personal data); `forget` erases one on request |
| Compact | Whenever something was removed, or the log passes 5,000 events, so deleted data leaves the disk |

The menu and allergens are never stored away or pruned automatically, because they're the source of truth for safety. Dishes nobody has ordered in 30 days are only reported. All of these limits are configurable (`Policy`).

**Awareness report** (`GET /admin/awareness`): active memory per layer, what's stored away, the most active neurons, the strongest and fading synapses, dormant menu items, tables needing a human, and what the last cycle did.

### Managing the brain: CRUD

Staff manage neurons and synapses through the admin API, which needs `Authorization: Bearer <admin token>`. It's disabled unless the server starts with `--admin-token`.

| | Endpoint |
|---|---|
| Create | `POST /admin/nodes`, `POST /admin/edges` |
| Read | `GET /admin/nodes?type=&layer=`, `GET /admin/nodes/<id>` (active or cold, with synapses and activity), `GET /admin/edges?src=&rel=&dst=&layer=` |
| Update | `PATCH /admin/nodes/<id>` (`null` removes a property), `PATCH /admin/edges` |
| Delete | `DELETE /admin/nodes/<id>?cascade=true`, `DELETE /admin/edges?src=&rel=&dst=&layer=` |
| Memory | `POST /admin/visits/<id>/recall`, `POST /admin/visits/<id>/forget`, `POST /admin/cycle`, `GET /admin/awareness` |

A dish added this way is understood by the waiter straight away, by both Claude and the keyword matcher.

### Customer API

| Endpoint | Purpose |
|---|---|
| `GET /t/<token>` | QR code scanned: seat the guest or join the table |
| `POST /visits/<id>/messages` `{"text": ...}` | The guest speaks; the waiter replies |
| `GET /visits/<id>/messages?after=<turn>` | New messages, including the waiter's proactive ones |
| `GET /visits/<id>` | Visit state, transcript and bill |
| `POST /visits`, `GET /visits`, `GET /brain` | Open a visit without a QR code, list open visits, brain statistics |

### Staff API: kitchen tickets and calling a person

The floor and the kitchen use their own token: `Authorization: Bearer <staff token>`, set with `--staff-token`
(or `WAITER_STAFF_TOKEN`). Without it the staff API is disabled (`403`); a wrong token gets `401`. The admin token
doesn't open it, and the staff token doesn't open the admin API.

| Endpoint | Purpose |
|---|---|
| `GET /staff/tickets[?status=new\|preparing\|served\|cancelled]` | `{"tickets": [{"id", "visit", "table", "item", "name", "qty", "status", "allergies", "ordered_at", "served_at"}]}`, oldest first. `allergies` are the table's declared allergies, as they are now |
| `POST /staff/tickets/<id>/preparing` | The kitchen has started the dish |
| `POST /staff/tickets/<id>/served` | The dish is on the table; its time drives the proactive service |
| `GET /staff/alerts` | `{"alerts": [{"visit", "table", "reason"}]}`: open tables that need a person |
| `POST /staff/alerts/<visit>/resolve` | Someone has been to the table |

**Tickets.** Every placed order line creates a ticket, `new`. Moves: `new → preparing → served`, or
`new → served` (a drink). Anything else, such as a served or cancelled ticket going back to preparing, gets `409`.
When a dish is cancelled because of an allergy declared later, its ticket becomes `cancelled` (a ticket already
`served` keeps its history, and the dish isn't charged). A dish refused for an allergy never gets a ticket.
Tickets belong to their visit: they're stored away, recalled and forgotten with it.

**Calling a person.** "Can I speak to a human, please?", "Could you call the waiter?", "Can I get a member of
staff?" are understood as `call_staff` by both Claude and the keyword matcher. The waiter answers that a person
is on the way and the table appears in `GET /staff/alerts`. A complaint about the food raises the same alert.
Asked alongside something else ("Two Estrellas please, and get me the waiter"), the other request is handled too,
and an allergy named in the same message is always declared.

## Exceptions and how they are handled

### During the conversation

| Exception | Handling |
|---|---|
| Guest orders a dish containing a declared allergen | Order refused, the allergen and the ingredient it comes from are named, and a safe alternative is suggested |
| Guest asks "does it contain X?" about a dish unsafe for their table | Answered from facts, and a safe alternative is offered in the same reply |
| Allergy declared *after* ordering | Conflicting dishes already ordered are cancelled and the guest is told why |
| Allergy mentioned inside a question ("is the brownie OK for my nut allergy?") | The allergy is declared as well as answered |
| "No allergies" after an allergy was declared | The allergy is kept: "I'll keep the nut allergy on file" |
| Allergy question skipped | Asked once more as the only question; after two tries the visit is flagged for staff |
| Guest declines a pairing suggestion | One alternative at most; then the waiter moves on |
| Guest declines an unprompted suggestion | "Of course, take your time." No pushing |
| Guest never answers a suggestion | Lapses after 10 quiet minutes, so it can't block dessert or the bill |
| Guest complains about the food | Apology, staff alert ("our manager will come over"), and the dish loses popularity |
| Message not understood | "Sorry, I didn't quite catch that" plus the current question; the message is recorded as not understood |
| Guest names something not on the menu | Never invented; the guest is asked again |
| Message sent to a visit that is already paid | Refused (`409` over HTTP) |
| Party leaves without paying | After 4 quiet hours the visit is abandoned: closed, learned from, table freed |
| New guests scan a table whose party left without paying | A new visit after 4 quiet hours; before that they join the open visit |
| Abandoning a visit that is already closed | Refused (`VisitClosed`) |
| Guest declines a suggestion, then orders it anyway | Learned as accepted, not declined |
| Guest types a card number, phone or email | Masked before it is understood or stored; a card number is never taken as payment, and the guest is asked not to type card details |
| Guest asks for a person | `call_staff`: "a member of our team is on the way", alert for staff; an order, question or allergy in the same message is still handled |
| Guest pays and asks for the manager in one message | The bill is shown and the visit stays open, so the alert reaches staff |
| Kitchen slow to cook a dish it is preparing | Check-back, dessert and bill offers wait for "served", for at most 3× the preparation time |
| Menu price changes mid-meal | The bill keeps the price at order time |

### Understanding failures (LLM layer)

| Exception | Handling |
|---|---|
| Network or API error, timeout | The keyword matcher handles that message; it is recorded as `fallback` |
| Response is not valid JSON, has an unknown intent, dish or allergen, or was cut off (`max_tokens`) | Rejected; keyword matcher fallback |
| Claude declines the request (`refusal`) | Server-side fallback first retries on another model; if that also fails, the keyword matcher handles it |
| Claude misses an allergy the keyword detector hears | Declared anyway: if either layer hears an allergy, it counts |
| Claude says "no allergies" while the message names one | The allergy wins |
| Claude hears a payment the keyword matcher doesn't | The bill is shown and the guest asked how they'd like to pay; the visit stays open |
| Claude hears "no allergies" the keyword matcher doesn't | Not recorded: the waiter asks again ("Just to be sure …") |
| Claude hears feedback but no sentiment | Recorded as neutral: no staff alert, no popularity change |
| Absurd quantity (e.g. 500 colas) | Treated as 1 |
| SDK not installed | The server explains how to install it, or to use `--nlu rules` |

### Persistence and crashes

| Exception | Handling |
|---|---|
| Crash or restart mid-visit | The conversation continues where it stopped, including a suggestion made just before the crash |
| Torn last line in the log (crash mid-write) | Ignored: that event never happened |
| Corrupted line in the middle of the log | Startup stops with an error rather than load a wrong brain |
| Crash between writing a snapshot and emptying the log | Safe: events already in the snapshot are skipped by sequence number |
| Crash right after payment, before learning | The next orchestrator cycle learns from that visit |
| Brain saved by an older version of the code | Upgraded on wake-up, exactly once (allergy stage, tables) |
| Crash between orchestrator cycles | Up to one cycle of neuron activity is lost, never orders, bills or learning |

### Data integrity (CRUD)

| Exception | Handling |
|---|---|
| Delete a neuron that still has synapses | Refused unless `cascade=true` |
| Delete a dish that appears in a visit's history | Refused even with cascade: retire it instead (remove its `serves` link) |
| Delete an allergen still linked to food | Refused even with cascade: it would make every dish containing it look safe |
| Synapse to a neuron that doesn't exist | Refused |
| Unknown layer | Refused |
| Learned weight outside the allowed range | Clamped to −2…+5 |
| Suggestion of an unsafe dish recorded by any code path | Refused (last line of defence) |
| Store away or forget a visit still in service | Refused |
| Visit numbers after old visits are stored away or deleted | Always unique (persistent counter) |

### HTTP status codes

| Code | Customer API | Admin API | Staff API |
|---|---|---|---|
| `400` | Invalid JSON, missing `text`, bad `after` | Invalid id, layer, weight or properties | Unknown `status` filter |
| `401` | | Missing or wrong admin token | Missing or wrong staff token |
| `403` | | Admin API disabled (no token configured) | Staff API disabled (no token configured) |
| `404` | Unknown visit, table token or route | Unknown neuron, synapse or visit | Unknown ticket, visit or route |
| `409` | Visit already paid | Already exists, still referenced, protected, or visit still in service | Impossible ticket move |

## Validated scenarios

Every scenario below is checked by an automated test (`python3 -m unittest discover -s tests -t tests`, 1,140 tests). Important rules were also checked by deliberately breaking them: the suite fails each time.

### End-to-end: customer agents dining (`tests/test_customer.py`, `simulate.py`)

Four customer agents scan the QR code and dine from arrival to payment. Latest `simulate.py` service report:

| Persona | Behaviour | Outcome |
|---|---|---|
| `regular` | Knows what they want, takes the wine pairing | 49 min, €46.50, nobody had to call the waiter |
| `nut_allergy` | Declares a nut allergy, checks the brownie | 49 min, never served nuts, offered the sorbet instead |
| `indecisive` | Goes quiet at every course | 63 min, guided through every course by suggestions |
| `unhappy` | The steak arrives cold | 48.5 min, complaint reached staff, the dish lost popularity |

| Scenario | Test |
|---|---|
| Every persona dines and pays, allergies confirmed, check-back done, nobody waves the waiter over | `test_every_persona_dines_and_pays_without_calling_the_waiter` |
| The nut-allergy guest is never served nuts and gets the safe dessert | `test_nut_allergy_guest_is_never_served_nuts` |
| A complaint alerts staff and lowers the dish's popularity | `test_unhappy_guest_alerts_staff_and_lowers_the_dish` |
| An undecided guest is helped with the drink, starter and main | `test_indecisive_guest_is_guided_through_every_course` |
| A neglected guest calls the waiter over, and it is reported as a failure | `test_a_neglected_guest_calls_the_waiter_and_it_is_reported` |
| A full dinner over real HTTP, proactive moves driven by the server's service loop | `test_customer_dines_over_http` |
| The Claude-played customer sends a well-formed request and its answer is parsed | `test_request_and_action_parsing` |
| A refusal from the customer model is reported, not ignored | `test_refusal_is_not_silently_ignored` |

### Seating by QR code (`tests/test_proactive.py`)

| Scenario | Test |
|---|---|
| Scanning seats the guest at the table in the QR code | `test_scanning_seats_the_guest_at_that_table` |
| A second guest scanning the same table joins the open visit | `test_second_guest_joins_the_same_visit` |
| The table is free again after paying | `test_table_is_free_again_after_paying` |
| Tokens are unique and unguessable; a made-up token is rejected | `test_tokens_are_unique_and_unguessable` |

### Greeting and allergies (`tests/test_allergy_greeting.py`, `tests/test_safety.py`)

| Scenario | Test |
|---|---|
| The greeting asks about allergies first | `test_greeting_asks_about_allergies_first` |
| "No allergies" moves on to drinks | `test_no_allergies_moves_on_to_drinks` |
| A bare "No" answers the allergy question | `test_a_bare_no_answers_the_question` |
| "Yes" → "Which allergy?" → "Nuts" declares it | `test_yes_then_naming_the_allergen` |
| "No allergies, two Estrellas please" places the order and confirms no allergies | `test_no_allergies_alongside_an_order` |
| A skipped allergy question is asked once more, as the only question | `test_skipped_question_is_asked_once_more_as_the_only_question` |
| Asked at most twice, then left for staff | `test_asked_at_most_twice_then_left_for_staff` |
| "No allergies" never erases a declared allergy | `test_no_allergies_never_erases_a_declared_allergy` |
| An unsafe order is refused with a safe alternative | `test_unsafe_order_is_refused_with_safe_alternative` |
| "Is this safe for me?" is answered against the declared allergy | `test_safety_question_uses_declared_allergy` |
| An allergy declared after ordering cancels the conflicting dish | `test_allergy_declared_after_ordering_cancels_the_dish` |
| An allergy mentioned inside a question is declared | `test_allergy_mentioned_inside_a_question_is_declared` |
| The menu marks dishes unsafe for the table | `test_menu_marks_unsafe_items` |
| Allergens are traced to the ingredient they come from | `test_allergens_are_traced_to_their_ingredient` |
| Drinks carry their own allergens (beer: gluten, wine: sulphites) | `test_direct_allergens_on_drinks` |
| No recommendation is ever unsafe: every pair of allergies × every dish × every course | `test_no_recommendation_is_ever_unsafe` |
| Learning can never override an allergy, even when the unsafe dish is everyone's favourite | `test_learning_can_never_override_an_allergy` |

### Conversation and the service flow (`tests/test_waiter.py`, `tests/test_nlu.py`)

| Scenario | Test |
|---|---|
| A full visit: drinks, starter question, starter, main with wine pairing, allergen question, no dessert, bill, payment | `test_full_visit_from_arrival_to_payment` |
| The transcript keeps every turn in order | `test_transcript_keeps_every_turn_in_order` |
| A paid visit can't continue | `test_closed_visit_cannot_continue` |
| The price is frozen at order time | `test_price_is_frozen_at_order_time` |
| Many order lines keep their order | `test_many_lines_keep_their_order` |
| Two tables served concurrently don't mix | `test_concurrent_tables_do_not_mix` |
| 27 everyday phrasings are understood correctly by the keyword matcher | `test_utterances` |
| Wine or beer requests and accented spellings are understood | `test_kind_and_accents` |
| A new dish is understood with no code change | `test_new_menu_item_is_understood_without_code_change` |

### Proactive service (`tests/test_proactive.py`)

| Scenario | Test |
|---|---|
| Never interrupts an active table | `test_never_interrupts_an_active_table` |
| Comes back to a quiet table | `test_comes_back_to_a_quiet_table` |
| Each move happens at most once | `test_each_move_only_once` |
| Helps an undecided table with a suggestion they can accept by saying "yes" | `test_helps_an_undecided_table_with_a_suggestion_they_can_accept` |
| Dessert waits until the main course is finished; the check-back and a refill come first | `test_dessert_waits_until_the_main_course_is_finished` |
| No check-back after the guest already praised the dish | `test_no_check_back_after_the_guest_already_praised_the_dish` |
| Offers the bill when dessert is declined by silence | `test_offers_the_bill_when_dessert_is_declined_by_silence` |
| Proactive suggestions respect allergies | `test_proactive_suggestions_respect_allergies` |
| An unsafe suggestion can never be recorded | `test_an_unsafe_suggestion_can_never_be_recorded` |
| A paid visit gets no more proactive moves | `test_closed_visit_gets_no_visits` |

### Understanding with Claude (`tests/test_llm.py`)

| Scenario | Test |
|---|---|
| Requests follow the API contract: model, structured output, server-side fallback, cached instructions, no forced tool use | `test_request_follows_the_api_contract` |
| The output schema allows only dishes and allergens that exist in the graph | `test_schema_only_allows_ids_that_exist_in_the_graph` |
| Claude sees the pending suggestion and recent conversation | `test_context_carries_pending_suggestion_and_history` |
| Claude understands phrasings the keyword matcher can't ("a couple of those Spanish lagers") | `test_llm_understands_what_the_rules_cannot` |
| An API failure falls back to the keyword matcher | `test_api_failure_falls_back_to_rules` |
| Invalid JSON, invented dishes, allergens or intents, refusals and truncation all fall back | `test_unusable_responses_fall_back_to_rules` |
| An absurd quantity is treated as 1 | `test_absurd_quantity_is_clamped` |
| An allergy Claude missed is still declared | `test_allergy_the_llm_missed_is_still_declared` |
| An allergy beats a contradictory "no allergies" | `test_allergy_beats_a_contradictory_no_allergies` |
| The real SDK sends the expected request over the wire (against a local stand-in server) | `test_wire_format` |

### One guess never has a lasting effect (`tests/test_corroboration.py`)

| Scenario | Test |
|---|---|
| A payment only Claude hears shows the bill instead of closing; the payment that follows closes it | `test_a_payment_only_claude_hears_shows_the_bill_instead_of_closing`, `test_the_payment_that_follows_closes_the_visit` |
| A payment both hear still closes without asking for the bill | `test_a_payment_both_hear_still_closes_without_asking_for_the_bill` |
| A "no allergies" only Claude hears is asked again, and the answer is recorded | `test_no_allergies_only_claude_hears_is_asked_again`, `test_the_answer_to_asking_again_is_recorded` |
| An order carrying Claude's "no allergies" is placed but doesn't settle the allergy question | `test_an_order_carrying_claudes_flag_is_placed_but_doesnt_confirm` |
| A decline or skip only Claude hears while the question is open is asked again; later in the meal, once | `test_a_decline_or_skip_only_claude_hears_while_the_question_is_open_is_asked_again`, `test_asking_again_later_in_the_meal_asks_once_and_keeps_the_question_open` |
| "No allergies" both hear is recorded at once; a settled check isn't asked again; an allergy beats a "no" | `test_no_allergies_both_hear_is_recorded_straight_away`, `test_a_settled_allergy_check_isnt_asked_again`, `test_an_allergy_still_beats_a_contradictory_no` |
| Feedback with no sentiment is neutral and teaches nothing; praise and complaints still count | `test_feedback_without_a_sentiment_is_recorded_as_neutral`, `test_neutral_feedback_changes_no_popularity`, `test_praise_and_complaints_still_count` |

### Learning (`tests/test_waiter.py`)

| Scenario | Test |
|---|---|
| Guests' choices change the recommendation: Rioja overtakes the sommelier's Malbec | `test_guest_choices_change_the_recommendation` |
| An aperitif isn't learned as a pairing | `test_aperitif_is_not_learned_as_pairing` |
| A visit is learned from only once | `test_consolidation_happens_once` |
| An open visit teaches nothing yet | `test_open_visit_teaches_nothing_yet` |
| Unused experience fades (halves every 30 days) | `test_unused_experience_fades` |

### Abandoned visits, learning from actions, long-term memory (`tests/test_learning_signals.py`, `tests/brain/test_graph.py`)

| Scenario | Test |
|---|---|
| The default quiet time is 4 hours, on the policy and the waiter | `test_the_default_quiet_time_is_four_hours` |
| A quiet visit is abandoned by the cycle and learned from; one still in service is left alone | `test_a_quiet_visit_is_abandoned_by_the_cycle_and_learned_from`, `test_a_visit_still_in_service_is_left_alone` |
| Scanning after 30 minutes joins the party; after 5 quiet hours starts a new visit | `test_scanning_after_a_short_gap_joins_the_party`, `test_scanning_after_a_long_gap_starts_a_new_visit` |
| An abandoned visit is stored away and forgotten like a paid one, and survives a restart | `test_an_abandoned_visit_is_stored_away_and_forgotten_like_a_paid_one`, `test_abandoned_visits_survive_a_restart` |
| Abandoning is learned from once; a closed visit can't be abandoned; paid visits are marked paid | `test_abandoning_learns_exactly_once`, `test_abandoning_a_closed_visit_is_refused`, `test_a_paid_visit_is_marked_paid` |
| Declined then ordered counts as accepted, once; a genuine or cancelled-order decline stays negative | `test_a_declined_suggestion_that_is_ordered_anyway_counts_as_accepted`, `test_the_order_is_credited_once_not_twice`, `test_a_genuine_decline_stays_negative`, `test_a_declined_item_that_was_ordered_then_cancelled_is_not_credited` |
| A pairing 20 guests took survives a quiet year, compaction and a restart, and is still offered first | `test_a_pairing_twenty_guests_took_survives_a_quiet_year`, `test_the_long_term_floor_survives_compaction_and_restart` |
| One decline after a quiet year doesn't erase it; a single visit's synapse still fades and is pruned | `test_one_decline_after_a_quiet_year_doesnt_erase_it`, `test_a_single_visit_synapse_still_fades_and_is_pruned` |
| The floor on the brain alone (fake domain): thresholds, both directions, decay above it, feedback, old logs, restart and compaction | `LongTermMemoryTest` in `tests/brain/test_graph.py` |

### Long-term memory needs 5 distinct visits (`tests/test_evidence.py`, `tests/brain/test_graph.py`)

| Scenario | Test |
|---|---|
| A pairing three guests accepted (weight about 1.5) fades over a quiet year | `test_a_pairing_three_guests_accepted_fades_over_a_quiet_year` |
| A visit that orders and praises a dish counts once; three such visits fade over a quiet year | `test_each_visit_counts_once_even_when_it_reinforces_twice` |
| A pairing five guests accepted is long-term: survives a quiet year, compaction and a restart, offered first | `test_a_pairing_five_guests_accepted_is_long_term` |
| On the brain alone: the same or interleaved episodes count once; four leave no floor, five keep it; directions counted apart; no episodes or an old log keep the old rule; an already long-term synapse stays so; counts survive restart, compaction and cold storage | `EvidenceTest` in `tests/brain/test_graph.py` |

### Persistence, restarts and crashes (`tests/test_graph.py`, `tests/test_waiter.py`, `tests/test_crud.py`, `tests/test_allergy_greeting.py`)

| Scenario | Test |
|---|---|
| Replaying the log rebuilds an identical brain | `test_replay_rebuilds_identical_brain` |
| Restarting doesn't reseed or duplicate knowledge | `test_restart_does_not_reseed_or_duplicate` |
| A torn final line after a crash is ignored | `test_torn_final_line_is_ignored` |
| Corruption in the middle of the log is an error | `test_corruption_in_the_middle_is_an_error` |
| Every change is written to disk before it is applied | `test_every_event_is_persisted_before_being_applied` |
| The brain remembers what it learned after a restart | `test_brain_remembers_after_restart` |
| A conversation survives a restart mid-visit | `test_conversation_survives_restart_mid_visit` |
| The brain also works purely in memory | `test_brain_works_without_disk` |
| Events after a snapshot are replayed | `test_events_after_a_snapshot_are_replayed` |
| A crash between snapshot and log truncation doesn't apply events twice | `test_crash_between_snapshot_and_truncate_does_not_double_apply` |
| An older brain is upgraded on wake-up, exactly once | `test_old_brain_is_upgraded_on_wake_up`, `test_upgrade_happens_once` |

### Graph rules and CRUD (`tests/test_graph.py`, `tests/test_crud.py`)

| Scenario | Test |
|---|---|
| Fact and learned synapses between the same neurons stay separate | `test_layers_keep_fact_and_learned_synapses_apart` |
| A synapse to a missing neuron is rejected | `test_edge_to_missing_node_is_rejected` |
| An unknown layer is rejected | `test_unknown_layer_is_rejected` |
| Learned weights halve every half-life and are clamped | `test_learned_weight_halves_every_half_life`, `test_reinforce_is_clamped` |
| Following a chain of synapses (dish → ingredient → allergen) | `test_paths_follow_relation_sequence` |
| Update and remove properties | `test_update_and_unset_props` |
| Update a synapse, keeping its weight unless given | `test_update_edge_keeps_weight_unless_given` |
| Delete a synapse | `test_delete_edge` |
| Deleting a neuron with synapses needs cascade; deleting an unreferenced one works | `test_delete_node_refuses_while_referenced`, `test_delete_unreferenced_node` |
| A dish in a visit's history can only be retired; history stays intact | `test_menu_item_with_history_can_only_be_retired` |
| An allergen linked to food can't be deleted | `test_allergen_linked_to_food_cannot_be_deleted` |
| Deletes survive a restart | `test_deletes_survive_restart` |
| Compaction removes deleted data from disk | `test_compaction_removes_deleted_data_from_disk` |
| Neuron activity is saved in batches | `test_activity_is_persisted_in_batches` |
| Visit numbers stay unique after deletions | `test_visit_numbers_stay_unique_after_deletions` |

### Memory orchestrator (`tests/test_orchestrator.py`)

| Scenario | Test |
|---|---|
| Recent visits stay in active memory | `test_recent_visits_stay_in_active_memory` |
| Unused visits are stored away, survive a restart and are recalled intact | `test_unused_visits_are_stored_away_and_recalled_intact` |
| What was learned survives storing visits away | `test_learning_survives_storing_away` |
| Open visits are never stored away | `test_open_visits_are_never_stored_away` |
| Faded, unused synapses are pruned; strong ones are kept | `test_faded_unused_synapses_are_pruned`, `test_strong_or_recently_used_synapses_are_kept` |
| Stored-away visits are forgotten after the retention period, and the text is gone from disk | `test_archived_visits_are_forgotten_after_retention` |
| Forgetting a visit on request erases it from disk but keeps what was learned | `test_forget_visit_erases_it_from_disk_but_keeps_learning` |
| Forgetting a visit still in service is refused | `test_forgetting_an_open_visit_is_refused` |
| A paid visit never learned from is learned from | `test_unconsolidated_visits_are_learned_from` |
| The awareness report: stored-away visits, most active neurons, dormant dishes, last cycle | `test_awareness_report` |
| The awareness report flags tables whose allergies were never confirmed | `test_awareness_flags_unconfirmed_allergies` |
| The policy is configurable | `test_policy_is_configurable` |

### HTTP APIs (`tests/test_server.py`, `tests/test_orchestrator.py`)

| Scenario | Test |
|---|---|
| A visit over HTTP: open, order, bill, pay, then `409` for a paid visit | `test_visit_over_http` |
| Customer API errors: unknown visit, bad JSON, empty message, unknown route | `test_errors` |
| The admin API requires the token | `test_requires_the_admin_token` |
| The admin API is disabled without a token | `test_disabled_without_a_token` |
| Full CRUD on a new dish: created, understood by the waiter at once, updated, retired once in history; an unmentioned dish is deleted with cascade | `test_full_crud_on_a_new_dish` |
| Learned weights can be corrected and are clamped | `test_learned_weights_can_be_corrected_and_are_clamped` |
| Protections hold over HTTP: allergens, dishes in history, invalid layers and ids, missing neurons, visits in service | `test_protections_hold_over_http` |
| Run a cycle, read awareness, recall, forget | `test_cycle_awareness_recall_and_forget` |

### Learned answers: outcomes, withdrawal and audit (`tests/test_answer_outcomes.py`)

A consult answer learned from the host now records whether it was right. The host reports outcomes with `POST /consult/outcome` (MCP `waiter_consult_outcome`) as `confirmed` or `wrong`, from a `guest`, `staff` or `audit` source. Each `event_id` counts once.

A learned answer is withdrawn, and the question becomes learnable again, on any of three rules:
- `staff-correction`: staff mark it wrong;
- `net-wrong`: more wrongs than confirmations;
- `two-wrong-in-window`: two wrongs less than 30 days apart.

An optional host-injected auditor checks a learned-answer HIT against a fresh answer with probability `max(0.05, 1 / (1 + confirmed))`. When the auditor disagrees, the auditor's answer is served as a MISS (`audit-disagreement`). `GET /consult/metrics` adds `audits`, `audit_disagreements`, `answers_withdrawn`, `outcomes_confirmed`, `outcomes_wrong`, `wrong_rate` and `wrong_rate_upper_95` (the one-sided 95% Clopper-Pearson bound the pilot replay uses).

| Scenario | Test |
|---|---|
| Counters start at zero, count serves, and are rebuilt from the log after a restart (old logs load with zeros) | `CountersTest` |
| An outcome is idempotent on its `event_id`; a different verdict is a conflict; bad input and unknown keys are refused | `OutcomeApiTest` |
| Each withdrawal rule withdraws with its reason; wrongs outweighed by confirmations or 30 days apart do not | `WithdrawalTest` |
| A withdrawn answer is not served, can be learned again from scratch and stays listed | `WithdrawalTest` |
| No auditor, no audit; the audit rate follows the formula; agree, disagree and malformed auditor replies | `AuditTest` |
| Only learned-answer HITs are audited: allergen, price, live-state, greeting and unlearned-question turns never are | `test_only_learned_answer_hits_are_audited` |
| Metrics survive a restart; the bound matches the pilot replay | `MetricsTest` |
| `POST /consult/outcome`: 200, 400, 401, 404, 409; the MCP tool, local and `--url` | `tests/server/test_consult_learn.py`, `tests/server/test_waiter_mcp.py` |

### Privacy (`tests/test_privacy.py`)

| Scenario | Test |
|---|---|
| Card numbers (all lengths 13–19, spaces, dashes, dots), also with a CVV, expiry, quantity or table number next to them | `MaskTest` |
| Phone numbers and email addresses; ordinary orders, prices, times and dates untouched; a Luhn-invalid number left alone | `MaskTest` |
| Masking is fast and linear on long messages | `test_a_long_message_is_fast`, `test_time_grows_linearly_with_length` |
| Claude never sees a card, phone or email, nor do the event log and snapshot; the transcript shows the masked text | `WaiterMasksTest` |

### Staff channel and kitchen tickets (`tests/test_kitchen.py`)

| Scenario | Test |
|---|---|
| "Can I speak to a human?" raises an alert staff can resolve; Claude can call a person too | `CallStaffTest`, `LLMStaffTest` |
| An allergy named while asking for a person is declared; a safety question with a request for a person orders nothing | `CallStaffTest`, `test_nlu.py` |
| A typed card number never closes the visit, by keywords or by Claude | `CardMentionTest`, `test_an_llm_pay_on_a_typed_card_does_not_close_the_visit` |
| Tickets: created `new` with the table's allergies, cancelled with an allergy, moved `new → preparing → served`, impossible moves refused | `TicketTest` |
| The check-back follows the kitchen's real serving time; without a report the simulated time stays; a dish being prepared holds the service back, for a while | `RealServingTimeTest` |
| Tickets survive restarts and are stored away and forgotten with their visit | `TicketMemoryTest` |
| Staff API over HTTP: tokens, fields, filters, `404`, `409`, encoded ids, alerts | `StaffApiTest`, `StaffTokenOptionTest` |

## Known limits and what is not yet validated

- **Outcome evidence on learned answers is tested offline only.**
  - No host sends `/consult/outcome` yet.
  - No model-backed auditor is wired into the server CLI, so `wrong_rate_upper_95` stays 1.0 until outcomes arrive.
  - `wrong_rate` is wrong / (confirmed + wrong) over reported outcomes, not over serves. Guest and staff reports are self-selected; only the Brain's own audits are a random sample (a host can also report `source: audit`).
  - Every learned-answer HIT appends a `served` line to the answer log, and nothing compacts it yet.
  - The consult session has no lock under the threaded server. That is unchanged by this feature, but concurrent turns on the same learned answer can interleave.

- **Claude hasn't been tested live.** This environment has no Anthropic credentials. The LLM path is tested with a fake client and through the real SDK against a local stand-in server. Next step: run `simulate.py --llm-customer --llm-waiter` with a key, and measure accuracy on real customer phrasings.
- **No printable QR images yet.** The QR code is the link only (`--print-qr`).
- **The kitchen screen isn't built.** Kitchen tickets exist (staff API), but there's no screen for them; without
  kitchen reports, preparation and eating times are simulated per course.
- **Kitchen hold-back limits.** A ticket left `preparing` holds the service for at most 3× the dish's
  preparation time from the order; after that the service carries on, the check-back is skipped, and the ticket
  stays `preparing` in the staff list until someone moves it. Without a kitchen, the bill is offered about 3 minutes
  after a dessert is ordered (the dessert's eating time isn't waited for).
- **Masking limits.** A card glued to other digits with no separator isn't found; a card in an unusual layout right
  after a 4-digit number can show its last digits (rare); some long grouped numbers are masked as phones or cards.
- **Asking for a person in a question.** "Two Estrellas and can I see the manager?" calls staff and describes the
  beer, but orders nothing: a question is never read as an order, so nothing unsafe is ever ordered unchecked.
  "Two Estrellas please, and get me the waiter" does both.
- **An order and a new allergy in one message.** "A cola please, and I'm allergic to nuts" declares the allergy but
  doesn't order the cola.
- **One brain, one process.** One restaurant, one server process, one lock.
- **Activity can be lost.** A crash between orchestrator cycles loses up to one cycle of neuron activity.
- **Cold storage isn't indexed.** Finding a neuron there scans the archive files.
- **Abandonment limits.** The waiter's own proactive nudges count as activity, so a silent table is abandoned 4 hours
  after the last nudge, not after the guests' last message. The waiter and the orchestrator's `Policy` carry the same
  4-hour default by convention; changing one doesn't change the other.
- **What learning from actions doesn't check.** A suggestion accepted in words, or declined and ordered anyway, is
  credited even if the dish it was suggested for was cancelled or the drink was ordered before it (the co-ordering
  rule checks both). The change list reports such a pair as `accepted`, like a spoken yes.
- **When Claude and the keyword matcher disagree.** A guest who keeps paying in words the keyword matcher doesn't
  know ("settle up", "Apple Pay") is shown the bill again each time until they say cash, card or "here you go"; the
  same goes for answering the allergy question in words it doesn't know ("we don't have any"), which is asked again
  each time. Later in the meal, each such "no allergies" reopens the question. While the allergy question is
  open, a skip or decline the keyword matcher hears only as such ("skip", "that's all", "rather not") is asked again
  on Claude's path, where the keyword-only path takes it as "no allergies"; a plain "no" counts on both. A complaint
  Claude labels as feedback with no sentiment is recorded as neutral with no staff alert, even if
  the keyword matcher heard it as negative. The keyword matcher's own mistakes are not covered: it hears "can I pay by
  card?" as a payment, so if Claude also hears one, the visit closes.
- **Long-term memory limits.** The peak keeps the strongest weight ever reached, so feedback that flips a long-term
  synapse past 1.0 the other way gets no floor in the new direction. Feedback that leaves a long-term synapse at a
  small weight of the same sign (0.05 or more) keeps it there for good; it is never pruned. The admin view of an
  edge doesn't show the peak, and setting a learned weight by hand keeps the old peak (deleting the edge resets it).
- **Evidence limits.** Ranking still ignores how much evidence a weight has: one guest's accepted pairing (+0.5)
  can outrank the sommelier's choice the next evening; only long-term memory needs 5 visits. A synapse that was
  already long-term when visits started being counted (an older log) stays long-term in that direction for good,
  even if only three guests built it. Visit ids are compared after a round trip through JSON, so a use case must use
  strings. Counting is exact up to 5; beyond that, a visit that comes back after five others is counted again.
- **Still open for the restaurant to decide:**
  - Learning signal quality: why a guest declined a suggestion, and occasionally exploring beyond the favourite.
  - Learning from questions, kitchen times and misunderstood phrases.
  - Kitchen confirmation when an allergy is declared late, and cross-contamination ("may contain traces").
  - Tables with several diners: seats, per-person allergies, split bills.
  - Returning-customer memory, which needs consent.

The brain is an installable library: see [neurons/README.md](neurons/README.md) to install `neurons` from GitHub and use its episode API (declared constraints and signals, episodes the brain vetoes and learns from) in any Python project. Since 0.2.0 the same package serves that API over HTTP (`python -m neurons.server`, described in the same README), and [clients/typescript](clients/typescript/README.md) is a TypeScript client for it, for Node.js backends such as ai-waiter-pro. Since 0.3.0 the server also has an admin API, behind its own token, to declare facts, synapses, constraints (in the `constraint/v1` form) and signals and to read facts, so such a backend needs no Python at all.

See [docs/DESIGN_VALIDATION.md](docs/DESIGN_VALIDATION.md) for the design rationale, the decisions taken and every bug the prototype caught.

See [docs/PLATFORM.md](docs/PLATFORM.md) for the goal and scope of the brain platform: what it is (and is not), the six-part brain definition, the rule types, the three reference use cases and the roadmap.

See [docs/BRAIN_INDEPENDENCE.md](docs/BRAIN_INDEPENDENCE.md) for a review of whether the brain is an independent module with its own goal, and the changes needed to reuse it beyond the waiter. Its first two changes are done: the brain is the `neurons` package, importable and tested on its own.

See [docs/BRAIN_SERVER_DESIGN.md](docs/BRAIN_SERVER_DESIGN.md) for the design of the brain server: the episode API through which any use case, in-process or over HTTP, opens an episode, records what happens, asks for suggestions, commits and closes; and the resolution memory, what the brain learns from how a request was solved. The API contract is a one-way door recorded in [docs/adr/0001-episode-api-contract.md](docs/adr/0001-episode-api-contract.md) (status: accepted, with a library-first amendment).

See [docs/DEPLOY_AWS.md](docs/DEPLOY_AWS.md) for deploying the brain server on AWS with Terraform (one container and one HTTPS host name per brain) and for sharing a brain with its consumers. The decision is recorded in [docs/adr/0002-aws-deployment.md](docs/adr/0002-aws-deployment.md) (status: proposed).

See [docs/DESIGN_AUDIT.md](docs/DESIGN_AUDIT.md) for a requirement-by-requirement audit of the code against the original design proposal, and the prioritised list of changes it recommends. Changes 1 (masking personal data) and 2 (the staff channel with kitchen tickets) are implemented.

## Project layout

```
neurons/            the brain: standard library only, no use-case imports (pyproject.toml installs it alone)
  graph.py          neurons, synapses, layers, CRUD, activity, snapshots
  store.py          event log, snapshot, compaction, cold storage, wake-up
  privacy.py        masking of card numbers, phone numbers and email addresses
  episodes.py       declared constraints and signals; the episode API (EpisodeBrain)
  server.py         the episode API and the admin API over HTTP: python -m neurons.server
  README.md         the library's own README: install, quick start, API, stability policy
  CHANGELOG.md      what each release changed
examples/waiter_brain/       the virtual waiter: one use case of the brain
  graph.py          } re-exports of the neurons modules, kept so existing imports work
  store.py          }
  privacy.py        }
  restaurant.py     curated knowledge: menu, allergens, pairings, service flow, tables and QR codes
  safety.py         allergen guard (facts only)
  nlu.py            keyword understanding (offline fallback and allergy safety net)
  llm.py            Claude understanding: constrained, validated, with fallback
  recommender.py    safe candidates ranked by pairing + learned weights
  waiter.py         one visit from QR scan to payment, kitchen tickets, staff alerts
  proactive.py      proactive service rules
  consolidation.py  learning from a paid visit
  orchestrator.py   memory management and awareness
  customer.py       customer agents: personas, scripted and Claude minds, channels
  server.py         customer API, service loop, orchestrator loop
  admin.py          admin CRUD API
  staff.py          staff API: kitchen tickets and alerts
simulate.py         seat customer agents and print a service report
demo.py             five nights of service with restarts
tests/              1,140 tests; tests/brain/ are the 526 brain-only ones on a fake domain
Dockerfile          the brain server image: python -m neurons.server, one brain per container
infra/terraform/    Terraform for AWS: bootstrap (state bucket) and root (ECS Fargate, EFS, ALB, WAF per brain)
docs/DESIGN_VALIDATION.md
docs/DESIGN_AUDIT.md
docs/BRAIN_INDEPENDENCE.md
docs/BRAIN_SERVER_DESIGN.md
docs/DEPLOY_AWS.md
docs/adr/0001-episode-api-contract.md
docs/adr/0002-aws-deployment.md
```


## SSO Login and Terraform Deploy
```bash
# AWS SSO Login with local profile
aws sso login --profile nextlane-eu-datamesh-dev
export AWS_PROFILE=nextlane-eu-datamesh-dev
# from repo root, PowerShell:
.\scripts\build_lambda.ps1
.\scripts\build_dashboard.ps1
cd terraform
terraform plan -var-file=environments/dev.tfvars
terraform apply -var-file=environments/dev.tfvars -auto-approve
```