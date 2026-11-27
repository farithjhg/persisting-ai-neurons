# Harness Protocol (task-agnostic)
State lives in ./.harness/: GOAL.md, PLAN.md, STATUS.md, dod.sh. Files are truth; your memory is not.
Project CLAUDE.md still governs stack and conventions.

## Phase 1 — Plan (gate disarmed)
1. Read the relevant code/docs first. No deliverable work in this phase.
2. GOAL.md: one-sentence goal; scope (may change / must not change); non-goals;
   3–6 acceptance criteria, each checkable.
3. PLAN.md: 3–8 steps. Each: what, files, how it is verified (command or reviewer check).
4. dod.sh: mechanical Definition of Done. Must FAIL now and PASS when done. Under ~2 min.
5. STATUS.md: State: PLANNING, Base: <branch>@<sha>. Then STOP for human approval.

## Phase 2 — Execute (gate armed)
- One step at a time. Verify-first: make the check fail before the change where possible.
- Paste the last lines of each verify run into STATUS.md.
- After each step: git add -A → "Use the reviewer subagent to review step N".
  Commit only after APPROVE: git commit -m "step N: …".
- REJECT → fix → re-review. 3rd REJECT on one step → State: BLOCKED: <reason>, stop.
- Plan assumption proven false → update PLAN.md first, log it in STATUS.md.
- Scope change needed → BLOCKED.
- Never edit dod.sh or GOAL.md after approval. If they're wrong → BLOCKED.
- Never create .harness/active, touch .harness/.approved, or run approve.sh.
- Final: reviewer on the full diff vs Base.
  COMPLETE only if dod.sh is green AND the verdict is APPROVE (quote it in STATUS.md).

## dod.sh and review focus by task type
| Task     | dod.sh checks                                   | Reviewer judges                                       |
|----------|-------------------------------------------------|-------------------------------------------------------|
| feature  | lint, typecheck, tests                          | each AC has a test seen failing first; none weakened  |
| bug fix  | repro test + full suite                         | repro failed before fix; root cause, not symptom      |
| refactor | full suite; public API surface unchanged        | no behavior change; diff is structural only           |
| dbt/data | dbt build -s <changed models>+ ; data tests     | grain, join fan-out, nulls, contract changes          |
| document | required headings present; no TODO/TBD/<<FILL;  | audience fit, accuracy, every AC addressed            |
|          | word-count bounds                               |                                                       |
| research | every claim line carries [S#]; every S# exists  | re-fetch 3 random sources; claims actually appear     |
|          | in sources.md                                   |                                                       |

## STATUS.md format
    State: PLANNING | IN_PROGRESS | BLOCKED: <reason> | COMPLETE
    Step: N/M — Base: <branch>@<sha>
    Last verify (step N): …
    Reviewer (step N): APPROVE | REJECT — rejections n/3 — …
    Next action: …

## Brain
The `repo-brain` MCP server (`.mcp.json`, `examples/repo_brain/`) is this repository's own Neurons brain: the areas,
checks and harness invariants of `examples/repo_brain/pack.json`, with no admin tools. When it is connected, a
harness task uses it like this:
- Episode. At the start of Phase 2, call `brain_open_episode` with kind `harness_task` and write its id in
  STATUS.md as `Brain episode: harness_task:NNNN`, so a resumed session keeps using it. A closed episode takes no
  more writes: when a BLOCKED task is resumed, open a new `harness_task` episode and write the new id.
- Scope. For each area that GOAL's "Must not change" puts wholly out of scope, call `brain_record` with kind
  `must_not_change` and mentions `["scope:<area>"]`. Don't record an area GOAL excludes only in part (for example
  "examples/ except the new package"): an area is the brain's smallest unit, and recording it would veto the task's
  own files. A refused mention (`bad_request`) is a typo: fix it, never drop it.
- Commit. Before editing files in an area, call `brain_commit` with item `area:<name>`. `vetoed` means don't edit
  it: the area is out of scope, or it is `area:harness-gate`, which only the human changes. Set BLOCKED if the task
  needs it.
- Checks. Before a step's verify, call `brain_suggest` with need `checks`, `for` the step's area, and that area's
  checks as candidates, each with its FACT `verified_by` weight as `prior` (or pass `query` with select
  `candidates`). Without priors a new brain ranks every check 0. Run the winner along with the step's own verify.
- Settle. An episode holds one pending suggestion. The next `brain_suggest`, `brain_advance_episode` or
  `brain_close_episode` lapses it, and a lapsed suggestion can't be settled. So settle it with `brain_settle` as soon
  as its step's verify and review are known, before suggesting again, by what happened in that step:
  - `accepted`: the suggested check ran in that step and was red at least once, so it caught something (a
    verify-first failure or a regression);
  - `rejected`: the reviewer REJECTed that step for a defect in that area while the check was green;
  - `lapsed`: anything else, which teaches nothing.
  A check that goes red in a later step counts toward that later step's suggestion.
- Close. At COMPLETE or BLOCKED, call `brain_close_episode` (outcome `complete` or `blocked`; the name is a label,
  and with this pack's signals only the settled suggestions teach). Closing turns them into learned `verified_by` weights.
The brain advises. Nothing stops an edit made without `brain_commit` until a `PreToolUse` hook exists.
