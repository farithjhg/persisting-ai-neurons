# Brain core roadmap

From a persistent memory with one learning rule to a brain core with its own knowledge, learning, evaluation and
trained capability.

## Where it stands

The engine is solid: one graph of neurons and synapses in three layers (fact, episodic, learned), an append-only
event log with snapshots and replay, cold storage, decay, pruning, forgetting and an awareness report.

What it is not yet:

- **Not independent.** `docs/BRAIN_INDEPENDENCE.md` scores 19 requirements: 1 implemented, 7 partial, 8 coupled to
  the waiter, 3 missing. Importing the graph loads the waiter.
- **Knowledge only comes in by hand.** Facts are seeded in code (`waiter_brain/restaurant.py`) or created through
  the admin API. Nothing carries a source, a confidence or a validity period.
- **Finding is exact only.** `graph.find` matches properties exactly (`waiter_brain/graph.py:265`) and `graph.paths`
  follows a fixed relation sequence (`waiter_brain/graph.py:294`). There is no search by meaning.
- **One learning rule.** Six hand-set constants (`waiter_brain/consolidation.py:7-12`) move the weights of two
  relations. Learning never creates a neuron, a concept or a relation, has no notion of confidence or context, and
  never explores: `recommender.rank` always takes the top score (`waiter_brain/recommender.py:32`).
- **Episodes don't become lessons.** Visits are stored away and deleted after 90 days
  (`waiter_brain/orchestrator.py:34`); only pair weights survive.
- **Nothing is trained and nothing is measured.** Understanding is Claude (`waiter_brain/llm.py`) or keywords
  (`waiter_brain/nlu.py`). No dataset, no model, no metric says whether learning made the brain better, and a bad
  learning cycle can't be rolled back.

## Principles that hold in every phase

- **Hard rules beat learning.** Nothing learned, ingested or trained writes to the fact layer without review, and
  constraints never read learned weights (the allergen guarantees carry over unchanged).
- **The core stays standard-library only.** Embeddings, model training and other heavy pieces are optional
  plug-ins with a working fallback, as the LLM layer is today.
- **Measure before changing behaviour.** Every learning or training change ships behind the evaluation harness
  (phase 2) and can be rolled back.
- **Personal data stays masked.** Datasets and summaries are built from masked text only, and forgetting an
  episode removes it from every dataset built from it.

## Phases

| Phase | Name | Depends on | Effort (days) |
|---|---|---|---|
| 0 | Independent brain | — | 17–25 (reviewed) |
| 1 | Knowledge | 0 | 10–15 |
| 2 | Evaluation | 0 | 6–9 |
| 3 | Learning | 1, 2 | 8–12 |
| 4 | Training | 2, 3 | 8–12 |
| 5 | Reasoning and core service | 1 | 10–15 |
| | **Total** | | **59–88** |

Phase 0's estimate comes from the reviewed plan in `docs/BRAIN_INDEPENDENCE.md`. Phases 1–5 are first estimates and
should each get the same code-level review before they start. Phases 1 and 2 can run in parallel after phase 0;
phase 5 can start after phase 1.

### Phase 0. Independent brain

The thirteen changes in `docs/BRAIN_INDEPENDENCE.md`: brain tests on a fake use case, the `neurons/` package,
constraints at brain level, purpose as data (goal, role, tasks, outcome signals), generic episodes, learning from
outcome signals, a generic orchestrator, the agenda engine, generic understanding, the admin API over a brain, the
waiter on the contract, and a study tutor as a second use case.

- **Exit:** the tutor runs on the contract with no brain change; today's safety tests pass unchanged.
- **Risk:** high at the constraint move (allergy safety); mitigated by the unchanged safety suite.

### Phase 1. Knowledge

How the brain takes in, keeps track of and finds what it knows.

- **Provenance on every fact:** source, author, confidence, valid-from and valid-to; superseded facts are kept,
  not overwritten, so the brain can answer "since when" and "according to whom".
- **Schema as data:** node types and relations declared as neurons, with allowed layers and protections; the admin
  API refuses what the schema doesn't allow.
- **Ingestion with a review queue:** documents and conversations become *candidate* facts with their source;
  a person (or a use-case rule) accepts them into the fact layer. Nothing ingested is trusted automatically.
- **Search by meaning:** an embedding index over neuron labels and descriptions, behind an optional plug-in, with a
  standard-library fallback (TF-IDF). "Something like the Malbec" becomes answerable.
- **Thinking that persists:** decision, rationale and open-question neuron types, so the project's own reasoning can
  be stored, as the README's opening promises.
- **Exit:** a document ingested end to end with provenance; similarity search returns sensible neighbours on the
  menu; no candidate fact reaches the fact layer without acceptance.
- **Risk:** medium. A bad ingested fact could weaken safety; the review queue and the protected-relation rules
  block it.

### Phase 2. Evaluation

Know whether the brain is getting better before letting it change itself more.

- **Metrics per use case:** suggestion acceptance, understanding fallback rate, staff alerts, time per episode,
  safety refusals. Recorded per cycle and shown in the awareness report.
- **Replay evaluation:** run held-out episodes from the log against a candidate brain and compare decisions.
- **Versioned learned layer:** each consolidation cycle tagged; roll back the learned layer to any tag without
  touching facts or episodes.
- **Shadow mode:** a candidate ranking or model runs alongside the live one and is scored, not used.
- **Explanations:** "why did you suggest this?" from the prior, learned weight and confidence already in
  `Suggestion`, exposed through the admin API.
- **Exit:** `demo.py`'s five nights produce a metrics report; a deliberately bad learning rule is caught by replay
  and rolled back.
- **Risk:** low. It observes; it doesn't change behaviour.

### Phase 3. Learning

From one fixed rule to learning that knows how sure it is.

- **Counts and confidence:** every learned synapse keeps how many episodes support it; ranking uses the mean and the
  uncertainty, not the raw weight.
- **Context:** learned weights can be conditioned on episode context (a declared allergy, a time of day, a subject),
  falling back to the global weight when a context has little data.
- **Exploration:** Thompson sampling (or UCB) over safe candidates, so a new dish gets a fair chance and early
  winners don't lock in.
- **Episodes into lessons:** before an episode is stored away, a summarise step writes durable, reviewed lessons
  (learned layer, with provenance back to the episodes) that survive forgetting the episode itself.
- **New concepts:** learning may propose new learned neurons (for example a recurring combination) for review.
- **Learning settings as policy:** rates, half-life and thresholds per use case, tuned against phase 2's replay.
- **Poisoning guards:** limits per episode and per source, and anomaly flags on sudden weight swings.
- **Exit:** replay shows acceptance at least as good as today's rule; exploration never suggests an unsafe item
  (the existing exhaustive safety test still passes).
- **Risk:** medium. Behaviour customers see changes; shadow mode first, then switch.

### Phase 4. Training

A capability the brain owns, trained from its own experience.

- **Dataset export:** masked messages with labels from the log: Claude's intent, the keyword matcher's intent, and
  where they disagreed. Forgetting an episode removes its rows.
- **A local intent model:** a small classifier (standard-library naive Bayes first; an optional plug-in for
  stronger models) trained on that dataset, replacing the keyword fallback when it scores better.
- **Distillation loop:** Claude labels, the local model learns, phase 2 decides whether it ships; Claude remains the
  teacher and the fallback.
- **Model registry in the brain directory:** versioned models with their dataset version and metrics; rollback like
  the learned layer.
- **Scheduled training:** the orchestrator retrains when enough new labelled data exists, never mid-service.
- **Exit:** the local model beats the keyword matcher on held-out messages and handles Claude outages with fewer
  "didn't catch that" replies.
- **Risk:** medium. An allergy missed by a model is the danger; the keyword allergy detector keeps running beside
  any model, as it does beside Claude today.

### Phase 5. Reasoning and core service

- **Inference rules as data:** rules such as "contains is transitive through ingredients", evaluated by the brain,
  replacing hard-coded walks.
- **A query API:** pattern queries over the graph (type, relation, layer, weight, provenance).
- **The brain as tools:** an MCP server exposing search, query, explain and record, so Claude and other agents use
  the brain directly.
- **Storage beyond one file:** a SQLite backend behind the same event-log contract, for larger brains and
  concurrent readers.
- **Many brains:** one brain per tenant, knowledge packs to export and import facts and reviewed lessons.
- **Exit:** an agent answers questions through the MCP tools alone; the full suite passes on the SQLite backend.
- **Risk:** medium. The storage change touches persistence; the crash and replay tests are its acceptance test.

## How each phase runs

Each phase is one harnessed task (`.claude/harness/PROTOCOL.md`): a goal, a plan, a Definition-of-Done script,
human approval, an independent review after every step.
