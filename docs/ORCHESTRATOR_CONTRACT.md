# Orchestrator contract

**Status:** draft 2, 2026-12-02. Implemented: what the table in "What exists today" marks as existing, including the
gate on every tool, fail closed, and the guarded wiring.

## Purpose

Neurons is the memory; the orchestrator is what makes every agent in a flow use it. The agent does not decide whether
to consult memory, record what happened, or learn from it: the orchestrator does all three on every interaction, and
an action that has not passed through it does not run.

The flow gets better with each interaction because each one is briefed with what earlier ones proved, every action is
checked against rules learning can't change, and every interaction ends with a recorded outcome and a set of
proposed facts that are admitted only through a deterministic gate.

**The invariant:** *no action without the orchestrator, no memory without admission, no interaction without an
outcome.*

## Terms

| Term | Meaning |
| --- | --- |
| **Interaction** | One request to the agent (a user prompt, a task handed over by another agent), up to the agent's answer. One interaction is one Neurons **episode**. |
| **Action** | One thing the agent does inside an interaction: a tool call, a command, a file change, a message to another agent, or the final answer. |
| **Read action** | An action with no side effect: reading a file, searching, listing. |
| **Act action** | An action with a side effect: an edit, a write, a shell command, a network call, a message out, the final answer. A command is an act unless the orchestrator can show it reads only. |
| **Fact** | A claim about the world the flow works in ("the console's CSP is `style-src 'self'`"). |
| **Concept** | A reusable relation or rule of thumb the flow discovered ("an edit to `neurons/hygiene.py` is verified by the console tests"). |
| **Candidate** | A proposed fact or concept, stored but never served. |
| **Admitted** | A candidate that passed the admission gate: published knowledge, served in briefs. |
| **Outcome** | How an interaction or a suggestion ended: `accepted`, `rejected`, `abandoned`, or `unknown`, with who decided. |

## The loop

Every interaction runs these seven steps, in order. Steps 1, 2, 3, 6 and 7 are deterministic. Only step 4 may use a
model.

### 1. Open

- Open an episode: `open_episode(kind="interaction", context={"interaction": id, "parent": parent_id})`. A task
  handed over by another agent names its parent interaction, so a flow is one tree of episodes.
- Build the **brief**: the admitted knowledge relevant to the request (`resolve`), the rules in force (constraints),
  and the strongest learned rankings for the areas the request names.
- Inject the brief into the agent's context before it acts.
- The brief is a pure function of the brain at sequence number *N* and the request text. The same brain and the
  same request always give the same brief: no model, no randomness, a stable order. The episode records *N*.

### 2. Gate every action

Before every action, with no exceptions for any tool or agent:

- Classify the action as **read** or **act**, and map it to the items it touches (areas, files, services).
- **Read:** record it and let it run. A read is never vetoed, except reads of paths the rules mark secret.
- **Act:** `commit(episode, item)` for each item, then evaluate the constraints.
  - A veto refuses the action and gives the agent the rule's reason. The action does not run.
  - If the action passes, `suggest` the checks that verify the touched items, and tell the agent the ranking.
- Every gate decision is journaled with the action, the items, the rules evaluated and the result.

### 3. Observe every result

After every action, whether it succeeded or failed:

- Record what happened: exit status, the files actually changed (compared against the state before), and errors.
- A command that changed files the gate never saw (a script, `git checkout`) is committed after the fact. A changed
  item in a vetoed area is reported to the agent to revert.
- Settle pending suggestions from the facts alone. A run counts only when its exit status is the check's own: not
  piped, not followed by another command, not a narrower run.

### 4. Extract

At the end of the interaction, before the answer is released:

- The **extractor** reads the interaction (the request, the actions, their results, errors and fixes) and proposes
  candidates: facts, concepts, decisions, and errors with their fixes.
- The extractor may be a model. Everything it produces is a **candidate** (`observe`). Nothing it produces is
  served, used in a brief, or able to change a rule.
- Each candidate carries its source (which interaction, which actions) and, where it can, the evidence that would
  prove it: a command, a document, a record.

### 5. Admit

A candidate becomes admitted knowledge only through one of these rules, all of them deterministic:

| Rule | Admits when | Engine |
| --- | --- | --- |
| **A1 Command proof** | A command the candidate names does what it says: `pass`, `fail`, or `fail-on-head` on a clean checkout. The orchestrator runs it, not the model. | `examples/repo_brain/learn.py` |
| **A2 Independent evidence** | Evidence independent of the proposing model reaches the policy's threshold: grounding in a source document, a source-of-record read, a cross-model check, or matured accepted outcomes across distinct interactions. | `neurons/trust.py` |
| **A3 Human approval** | A named person approves it. The approval is journaled with who and when. | new |

- A model's assertion, its confidence, or a single positive outcome never admits anything.
- Every admitted item names **where it holds**: `repo` (true of the code at a commit), `environment` (true of one
  machine or setup), or `flow` (true of this flow's own decisions). A proof only shows that the claim held where it
  ran. An item proven in an environment the flow does not share stays local, and is never shared or briefed outside
  it. The parallel test (`evals/parallel.py`) admitted three true lessons about its own test setup; without this
  scope they would have entered the shared memory as noise.
- Admission writes the proof with the knowledge: the rule used, the evidence, and the commit or sequence number it
  held at.
- Admitted knowledge expires. It is proven again on change (`recheck`) and revoked the moment its proof fails. A
  revoked item leaves the next brief immediately.

### 6. Outcome

Every interaction ends with exactly one outcome, recorded explicitly:

- `accepted` or `rejected` by the user, a reviewer, a check, or CI; `abandoned` when the interaction was cut off;
  `unknown` when nothing decided it.
- `unknown` is a recorded outcome, never silence. The share of `unknown` is a health metric: a flow that cannot tell
  whether its interactions worked cannot get better.
- Suggestions made during the interaction are settled against the outcome. Settled outcomes are what the learned
  rankings learn from.

### 7. Close

- `close_episode(episode, outcome)`. The episode is complete: brief, every gate decision, every result, the
  candidates, the admissions, the outcome.
- Any interaction can be replayed from the journal: the same brain at sequence *N* and the same actions give the
  same gate decisions.

## Obligations

Each obligation is a MUST and is tested.

1. **No bypass.** Every action of every agent passes step 2. The only calls that do not are the orchestrator's own
   calls to Neurons.
2. **Fail closed for acts.** If the orchestrator or the brain can't answer within its time budget, an **act** is
   refused with that reason. A **read** proceeds and is journaled as `unchecked`. Today's hooks fail open for both;
   this contract changes that.
3. **Determinism.** The brief and every gate decision are pure functions of the brain state (sequence *N*) and the
   input. The journal records *N* for each, so any decision can be reproduced.
4. **Rules above learning.** Constraints are evaluated on declared facts only. No learned weight, admitted fact or
   model output can lift a veto.
5. **Nothing served unadmitted.** Briefs and answers use admitted knowledge only. Candidates are visible for review,
   never served as true.
6. **Every interaction has an outcome**, from step 6, including `unknown`.
7. **Everything journaled with its source.** Every call names its actor: `agent`, `orchestrator`, `extractor`,
   `human`, `ci`.
8. **Unlearning.** Admitted knowledge carries its proof and an expiry, is proven again when what it depends on
   changes, and is revoked when the proof fails.
9. **The agent can't switch the orchestrator off.** The orchestrator's wiring (`.claude/settings.json` and the files
   it runs), its configuration, the pack and the brain's files are guarded like the harness gate: an act on them is
   always vetoed for an agent. Only a human changes them.
10. **No secrets in memory.** Candidates are masked (`neurons/privacy.py`) before they are stored. A candidate that
    still holds a credential is refused whole.

## What exists today

| Step | Claude Code event | Neurons call | Today |
| --- | --- | --- | --- |
| 1 Open | `UserPromptSubmit`, `SessionStart` | `open_episode`, `resolve` | One episode per **session**, opened on the first edit; a briefing at session start and recall on prompts. **New:** one episode per interaction, opened at the prompt. |
| 2 Gate | `PreToolUse` (`*`) | `commit`, constraints, `suggest` | **Exists:** every tool goes through `hook gate`, classified read, act or brain and logged to `<brain>/gate.jsonl`; edits commit their area; fail closed for acts. |
| 3 Observe | `PostToolUse`, `PostToolUseFailure` (`*`) | `record`, `settle` | **Exists:** every tool's result is logged by `hook observe`; Bash and edits settle from real exit status. **New:** `record` of each result in the episode. |
| 4 Extract | `Stop`, `PreCompact` | `observe` | The stop hook asks the agent once per session to propose a lesson. **New:** an extractor proposes candidates every interaction. |
| 5 Admit | none (orchestrator) | `publish` | A1 exists (`learn propose`, `recheck`, CI `verify`). A2 exists in `neurons/trust.py`, not wired to this flow. **New:** A3, and A2 wiring. |
| 6 Outcome | `Stop`, the user's next prompt | `settle` | Only when a check goes red then green. **New:** an explicit outcome every interaction. |
| 7 Close | `Stop`, `SessionEnd` | `close_episode` | At session end. **New:** at the end of each interaction. |

**Closed** (2026-12-02):

1. ~~`.claude/settings.json` belongs to no area~~: it is `area:wiring`, guarded by `constraint:human-only` like the
   harness gate. An edit of it is refused; a shell command that changes it is caught after it ran and reported to
   revert (obligation 9).
2. ~~The gate sees only edit tools and Bash~~: `PreToolUse`, `PostToolUse` and `PostToolUseFailure` match every tool
   (obligation 1).
3. ~~The hooks fail open~~: an act the brain could not check is refused; a read runs, logged `unchecked`;
   `NEURONS_FAIL_OPEN=1`, set by the human who starts Claude Code, opens it (obligation 2).

**Still open:**

4. Outcomes are recorded only by chance, when a check goes red and then green (obligation 6).
5. One episode per session, not per interaction (step 1).
6. No extractor (step 4), A2 not wired, no A3 (step 5).

**Limits of the gate as built:**

- A shell command is checked before it runs only for what the brain can know then: it does not name the files it
  will change, so its areas are committed after it ran, and a change to a vetoed area is reported to revert, not
  prevented. A busy brain therefore does not refuse a command; it refuses an edit.
- Read, act and brain are classified by tool name. A tool not on the read list is an act, which errs toward checking.
- If the hook process itself does not answer within Claude Code's hook timeout (15 s), what Claude Code does is
  outside the gate's control.

## How to test the contract

- **No bypass:** for every tool the agent has, an action raises a journaled gate decision. A tool with no gate
  record fails the test.
- **Fail closed:** with the brain locked or missing, an edit and a command are refused, and a read runs as
  `unchecked`.
- **Determinism:** replaying a recorded interaction against the same brain gives the same brief and the same gate
  decisions, byte for byte.
- **Admission:** a candidate the extractor proposes is not in the next brief; after its command proof holds, it is;
  after the proof fails, it is gone again.
- **Guarded wiring:** an agent's edit of `.claude/settings.json` is vetoed with the rule's reason.
- **Outcome:** every closed episode has exactly one outcome.

## How to tell the flow is getting better

Measured per interaction, over time, on the same kind of work:

- **Repeated mistakes:** how often an interaction hits an error that an admitted fact already describes. Should fall.
- **Consistency:** the same request on the same brain gets the same brief and the same gate decisions. Should be
  100%.
- **Unknown outcomes:** the share of interactions ending `unknown`. Should fall.
- **Admission yield:** the share of candidates admitted, and of admitted knowledge later revoked. A high revocation
  rate means the extractor proposes noise.
- **Cost to done:** turns and spend per accepted interaction, against a control flow without the orchestrator.
