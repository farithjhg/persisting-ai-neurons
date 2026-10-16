# MVP plan: the brain as a product

Shareable version: https://claude.ai/artifact/Ec2ipB9M8MjfWDEzR6vQfk

The prototype in this repository proves a design: a knowledge graph in three layers, kept on disk through a
write-ahead log, that learns from every closed episode without ever letting what it learned override a hard rule. The
MVP turns that into a brain server any LLM-fronted assistant can plug into, and validates it with a second,
unrelated use case (an e-commerce support bot) and one paying pilot. The estimates and the change list come from
[BRAIN_INDEPENDENCE.md](BRAIN_INDEPENDENCE.md) and [DESIGN_AUDIT.md](DESIGN_AUDIT.md); this document is their MVP cut.

## What the MVP proves

| Claim | Proof |
|---|---|
| A use case plugs in as data and handlers; the brain never imports one | The e-commerce bot lives in its own package, and a check fails any commit that touches both it and `neurons/` |
| The guarantees do work on real traffic | On the pilot: constraint vetoes above zero, one recommendation changed by learning within a counted number of episodes, suggestion acceptance measured before and after |
| Someone pays | One pilot customer on their own traffic and LLM key for four weeks, then a renewal decision |

## Starting point

Verified in the code today: the three-layer graph; the event log, snapshot, replay and crash handling; a conversation
surviving a restart mid-episode; the constraint running before ranking and beating maximum learned weight, tested
exhaustively; learning once per closed episode with decay, archive, prune, retention and forget on request; proactive
rules every second, once per episode, only when quiet, with external systems driving timing through tickets; the LLM
classifying only, under a schema of real ids, validated again, with a keyword fallback and the source recorded per
message; masking before the LLM, the graph and the disk.

Designed, not built: the brain as its own package (importing the graph loads the whole waiter); constraints as a
brain-level hook (the allergen guard is called by name in nine places); goal, role, tasks and outcome signals as data
(the stages' `next` links are never read); a subject remembered across episodes; use-case-supplied outcomes, agenda
rules, vocabulary and intents; observability; a live run against the real API; a hosted service.

## Build list

| # | Item | Why it is in the MVP | Effort | Task |
|---|---|---|---|---|
| 1 | Split into a `neurons` package importable alone, with brain-only tests on a fake domain and a check that no brain module imports a use case | Nothing else is credible until the brain imports without the waiter | 1.5–2.5 d | A |
| 2 | Constraint hook at brain level at three moments (suggest, act, re-check on change); protections as data; the allergen guard becomes the waiter's registered constraint | The headline guarantee must be the brain's | 3–4 d | A |
| 3 | Generic episodes, use-case outcomes, use-case agenda rules, tasks read from `next` links, the use-case contract | The contract has nothing to stand on without these | 5–7 d | B |
| 4 | Generic understanding: vocabulary and intents from the use case, schema built from them, optional reply check | The e-commerce bot has different intents and entities | 2–3 d | B |
| 5 | Subjects: a customer remembered across episodes, a per-subject summary as facts, forgotten on request | Support without order history is useless | 1.5–2 d | B |
| 6 | Observability module: decision traces, metrics, event stream, learning and gaps reports | Without it the second claim cannot be measured | 3–4 d | C |
| 7 | E-commerce support use case: catalogue, policies and orders as facts; four constraints; outcomes; two agenda rules; its own tests | The validation itself | 4–6 d | D |
| 8 | Live LLM run and a labelled set of real messages, with accuracy and fallback rate reported | The LLM path has never run against the real API | 2 d | E |
| 9 | Thin service wrapper: one brain per tenant directory, health endpoint, an LLM call budget per episode | Enough to host a pilot without a surprise bill | 2 d | E |

About 25 to 33 working days for one developer who knows the code.

## Harness tasks

Every change runs as a harnessed task (`.claude/harness/PROTOCOL.md`): a goal with acceptance criteria, a plan, a
mechanical Definition of Done that fails before the work and passes after, an independent reviewer after each step,
and a human who arms the gate.

| Task | Covers | Done when | Status |
|---|---|---|---|
| A. The brain as an independent package, constraints at brain level | 1, 2 | `neurons` imports alone; brain tests run on a fake domain; the allergen guard is a registered constraint; every existing safety test passes unchanged; the demo learns the same synapses | planned (`.harness/`) |
| B. The use-case contract | 3, 4, 5 | The waiter is a use case on the contract; a fake use case exercises every hook; a subject's summary survives storing its episodes away | |
| C. Observability | 6 | Every reply has a trace; metrics and the event stream are served; the two reports exist; no decision changed | |
| D. The e-commerce support bot | 7 | Lands with zero changes under `neurons/`, enforced by a check | |
| E. Live run and pilot wrapper | 8, 9 | Accuracy on real messages reported; one brain per tenant under a call budget | |

## Observability (task C)

Today the brain has an awareness report, a stats endpoint with understanding-source counts, the source recorded on
each message, and logging warnings. That is reporting. Observability is four things, built as one brain module so
every use case gets them for free. One rule for the module: it never changes a decision.

| Part | What it holds | Library | Service |
|---|---|---|---|
| Decision traces | On each reply's utterance node, in the episodic layer (persists, replays, is forgotten with the episode): the intent and which layer produced it, the facts consulted, every constraint evaluated with verdict and reason, candidates with prior and learned score, the handler or rule that spoke, LLM request id, latency and tokens | `brain.explain(episode, turn)` | `GET /episodes/<id>/turns/<n>/trace` |
| Metrics | Episodes opened and closed by outcome; messages by understanding source; LLM latency, tokens, failures; constraint vetoes by constraint; suggestions made, accepted, declined, lapsed; agenda rules fired; orchestrator cycle results; log size, snapshot age, sequence number | `brain.metrics()` | `GET /metrics` (Prometheus text format, standard library) |
| Event stream | The write-ahead log, already ordered and sequenced, exposed for the host's own tooling; adapters live outside the brain | `brain.subscribe(callback)` | `GET /events?after=<seq>` |
| Learning and gaps reports | The synapse changes consolidation already returns; the not-understood messages, recorded today and reported nowhere | `brain.learned_since(ts)`, `brain.not_understood(since)` | `GET /admin/digest?since=` |

## Validation plan

Before the pilot: the e-commerce use case lands with the brain-unchanged check green; the labelled message set scores
above an agreed accuracy and the fallback rate is known; the waiter demo still learns the same synapses.

During a four-week pilot: constraint vetoes by constraint; suggestion acceptance before and after the first learned
change to a recommendation; resolution without a human, and escalations; the not-understood backlog shrinking as the
customer adds facts.

Decision: vetoes at zero means the constraints are not earning their keep in that domain. Learning that never moves a
recommendation means the outcome signals are too weak or too rare. Both moving and a renewal means the brain is a
product.

## Deferred on purpose

Replay to a point in time (compaction discards that history and forgetting pulls against it); money as decimals;
several processes or locations on one brain; a guest-facing UI beyond the pilot's chat widget and the kitchen screen;
masking of names in free text. The per-brain, per-episode pricing is a proposal the pilot's renewal conversation sets.
