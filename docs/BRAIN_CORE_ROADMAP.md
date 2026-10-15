# Memory core roadmap

A memory core for AI coding agents: it keeps the reasoning behind a project (decisions, rationale, alternatives
rejected, open questions, conventions), links it to the code it explains, and serves it to any agent over MCP.

## The goal, and what it isn't

The README's opening problem: code is saved with Git, but the thinking that produced it is lost when the agent's
session ends. The memory core keeps that thinking, so the next session (or the next agent, or the next person)
starts from it.

It is a memory, not an intelligence. Claude (or any agent) does the reasoning; the core remembers, links, ranks,
forgets and can always say where a memory came from. It does not train a language model of its own.

## Where it stands

The engine from the waiter prototype carries over: neurons and synapses in three layers (fact, episodic,
learned), an append-only event log with snapshots and replay, cold storage, decay, pruning, forgetting, masking of
personal data and an awareness report. 193 tests cover it.

What's missing for this goal:

- **It can't be used without the waiter.** Importing the graph loads the waiter (`docs/BRAIN_INDEPENDENCE.md`).
- **No model of a project's thinking.** There are no decision, rationale, alternative, open-question or
  convention neurons, no link from a memory to the code it explains, and no lifecycle (proposed, accepted,
  superseded).
- **No way for an agent to reach it.** There is an HTTP admin API, but no MCP server and no capture from commits,
  pull requests or agent sessions.
- **Exact lookups only.** `graph.find` matches properties exactly (`waiter_brain/graph.py:265`). There is no search
  by meaning and no fitting of context to a token budget.
- **Nothing measures whether memory helps.**

## Where AI-NEURON fits

[AI-NEURON](https://ai-neuron.org/) (AGPLv3, v1.3.0 per its site, Rust) is a local index of a codebase's
*structure* for coding agents: filesystem watching, AST parsing, content hashing, SQLite with FTS5, context files
(`CLAUDE.md`, `.cursorrules`) and five MCP tools (`get_project_context`, `search_symbols`, `get_impact_graph`,
`get_symbol_info`, `get_file_content`), plus a loop guard and an activity digest.

It does **not** solve this goal on its own. Its site describes what the code *is* (symbols, impact of a change),
not *why* it is that way: there is no way described to record a decision, its rationale or the alternatives
rejected, and nothing on learning, provenance, lifecycle or forgetting. On 2026-10-15 its GitHub link
(`github.com/vishalkudmethe/ai-neuron`) returned 404, so none of this could be checked against its code, and its
performance claims have no published benchmarks.

So the two are complementary: AI-NEURON (or any symbol index) answers "what is this code and what does it touch";
the memory core answers "why is it like this, what was tried, what is still open". The core only needs a stable
*code anchor* (file, symbol, commit, content hash) to link a memory to code. Phase 1 builds a minimal anchor with
Python's `ast` and Git, so there's no dependency on AI-NEURON; an adapter to it, or to another index, can come later.
Check the AGPLv3 terms before linking its code into the core rather than calling it as a separate MCP server.

## Rules that hold in every phase

- **What a person accepted beats what was inferred.** An accepted decision is a fact; a summary or a learned
  weight never overrides it. Inferred memories enter as candidates and are reviewed.
- **Every memory says where it came from:** agent, session, commit, pull request or person, and when.
- **Superseded, not overwritten.** A changed decision links to the one it replaces, so the history of the thinking
  survives.
- **Secrets and personal data never enter.** Captured text is masked before it is stored, as guest messages are
  today, and forgetting removes a memory everywhere.
- **The core stays small.** Standard library plus SQLite; embeddings are an optional plug-in with a fallback.
- **Measure before changing ranking or learning.** Every such change runs against the evaluation set first.

## Phases

| Phase | Name | Starts after | Effort (days) |
|---|---|---|---|
| 0 | Split out the core | — | 2–3 (reviewed) |
| 1 | The project memory model | 0 | 10–14 |
| 2 | MCP server and capture | 1 | 8–12 |
| 3 | Evaluation | 2 | 5–8 |
| 4 | Search by meaning and context budget | 3 | 6–9 |
| 5 | Learning from use | 4 | 7–11 |
| 6 | Team service | 2 | 10–14 |
| | **Total, one developer** | | **48–71** |

- **First version an agent can use:** after phase 2, 20–29 days.
- **Measured first version:** after phase 3, 25–37 days.
- **With two developers,** phase 6 runs beside phases 3–5: about 38–57 days.

Phase 0's estimate is changes 1 and 2 of the reviewed plan in `docs/BRAIN_INDEPENDENCE.md`. Phases 1–6 are first
estimates and each gets a code-level review before it starts.

### Phase 0. Split out the core

Changes 1 and 2 of `docs/BRAIN_INDEPENDENCE.md`: brain tests on a fake domain, and a `neurons/` package (graph,
store, privacy) that imports nothing from the waiter, with re-export shims so the waiter and its 193 tests run
unchanged.

The other changes from that review are no longer done up front. Each is pulled in when the memory core needs it:
generic episodes (change 5) in phase 1, learning from outcome signals and the generic orchestrator (changes 6, 7) in
phase 5, constraints at brain level, the admin API over a brain and the waiter on the contract (changes 3, 10, 11)
in phase 6. Dropped: the agenda engine, generic natural-language understanding and the study tutor (changes 8, 9,
12). Agents write structured records over MCP, and the coding-agent memory is the real second use case.

- **Done when:** `neurons/` imports no waiter module (checked by a test); the full suite passes unchanged.
- **Risk:** low.

### Phase 1. The project memory model

The coding-agent use case, in `usecases/project_memory/`.

- **Neuron types:** decision, rationale, alternative (considered and rejected, with why), open question,
  convention, and session (an agent's working session, as a generic episode).
- **Lifecycle:** proposed, accepted, superseded (linked to its replacement), dropped.
- **Code anchors:** file, symbol, commit and content hash, built with Python's `ast` and Git. When an anchor's
  content changes, the memories linked to it are flagged for review.
- **Provenance:** author (agent or person), session, commit or pull request, time.
- **Done when:** the history of this repository's own design decisions (`docs/DESIGN_VALIDATION.md`, the reviews)
  is recorded as memories anchored to the code, and a code change flags the right memories as possibly stale.
- **Risk:** medium. The model is the product; getting the types wrong is costly later. Validate it on this
  repository before building on it.

### Phase 2. MCP server and capture

- **MCP tools:** `record_decision`, `record_question`, `supersede`, `search_memory`, `context_for` (the memories
  relevant to the files or task at hand), `explain` (why a symbol is as it is), `open_questions`.
- **Capture:** commits, pull request descriptions, `CLAUDE.md` and agent session transcripts become *candidate*
  memories; a person accepts, edits or drops them.
- **Claude Code hooks:** at session end, propose candidate decisions from the session; at session start, inject
  the accepted decisions and open questions for the files in play.
- **Done when:** a Claude Code session on this repository records a decision over MCP, and a fresh session gets it
  back unprompted when it touches the same code.
- **Risk:** medium. Capture can flood the memory with noise; the review queue and phase 3 keep it in check.

### Phase 3. Evaluation

- **An evaluation set from this repository:** questions about past decisions ("why is consolidation once per
  visit?") with the expected memories.
- **Metrics:** retrieval precision and recall, tokens of context injected, how often an agent repeats an approach
  that was already rejected, how often a stale memory is served.
- **Versioned learned layer** with rollback, and replay of recorded sessions against a candidate ranking.
- **Done when:** a metrics report runs in CI, and a deliberately worse ranking is caught.
- **Risk:** low.

### Phase 4. Search by meaning and context budget

- **Search:** TF-IDF in the standard library, and an optional embedding plug-in.
- **Ranking:** relevance to the task, link to the code in play, lifecycle (accepted first), freshness, and
  provenance.
- **Context budget:** pick the memories that fit a token budget, as summaries with links to the full record.
- **Done when:** the evaluation set improves on phase 3's baseline within the same token budget.
- **Risk:** low to medium.

### Phase 5. Learning from use

- **Usage signals:** a memory that is served and used is reinforced; one served and ignored fades (the Hebbian
  weights and decay the core already has, via changes 6 and 7 of the independence review).
- **Confidence:** counts behind every learned weight; ranking uses the uncertainty.
- **Lessons:** recurring patterns across sessions (for example "this kind of change keeps breaking the crash tests")
  proposed as candidate conventions.
- **Contradictions:** a new decision that conflicts with an accepted one is flagged before it is accepted.
- **Done when:** the evaluation set improves again, and nothing learned overrides an accepted decision.
- **Risk:** medium. Shadow mode first.

### Phase 6. Team service

- **SQLite backend** behind the same event-log contract; the crash and replay tests are its acceptance test.
- **Many projects and people:** one brain per project, linked projects, access control, a shared memory that
  syncs.
- **Forgetting and redaction on request,** for a memory, a session or a person.
- **The rest of the independence work:** constraints at brain level, the admin API over a brain, and the waiter on
  the contract (changes 3, 10, 11), so the waiter stays a working second use case.
- **Done when:** two people's agents share one project memory with access control, and the waiter suite passes on
  the new backend.
- **Risk:** medium.

## Not planned

- **Training a language model of its own.** Claude does the understanding; a local model only makes sense for
  offline use, cost or latency, and none of those is a requirement now.
- **A code-structure index of our own beyond anchors.** That is AI-NEURON's ground (or another index's); the core
  links to it.
- **More waiter features.** The waiter is frozen as the second use case and regression suite.

## How each phase runs

Each phase is one harnessed task (`.claude/harness/PROTOCOL.md`): a goal, a plan, a Definition-of-Done script,
human approval and an independent review after every step.
