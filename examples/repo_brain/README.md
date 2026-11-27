# The repo brain (`examples/repo_brain/`)

This is a Neurons brain for developing this repository. Claude Code gets it over MCP as the `repo-brain` server in
[`.mcp.json`](../../.mcp.json). It is the generic engine in `neurons/` seeded from one pack, so it is the first use of
Neurons outside the restaurant: the brain holds no business logic, and the domain arrives as `pack.json`.

```bash
python3 -m examples.repo_brain.mcp --brain ./.neurons/repo-brain
```

| File | What it is |
|---|---|
| `pack.json` | The pack (`neurons.pack/1`, id `repo`): areas, scopes, the guard, checks, two constraints, two signals |
| `seed.py` | `seed(graph)`: validates the pack and declares it in a local brain; idempotent; upgrades and prunes |
| `mcp.py` | `neurons.mcp.main(prepare=seed)`: seeds `--brain` on open, then serves it over stdio |

## What the brain holds

- **Areas**: FACT `area:<name>` neurons with a `paths` prop. They are `area:neurons`, `area:clients`,
  `area:infra`, `area:deploy`, `area:apps`, `area:examples`, `area:tests`, `area:docs`, `area:harness-spec` (GOAL,
  PLAN, STATUS, dod.sh) and `area:harness-gate` (`.harness/active`, `.harness/.approved`,
  `.claude/harness/approve.sh`).
- **Scopes**: one `scope:<name>` per area, linked by `area:<name> -in_scope-> scope:<name>`.
- **Guard**: `guard:human-only`, linked from `area:harness-gate` by `guarded_as`.
- **Checks**: FACT `check:<name>` neurons with a `command` prop (`check:brain-tests`, `check:server-tests`,
  `check:all-tests`, `check:dod`), and FACT `area -verified_by-> check` synapses whose weights are the priors.
- **`constraint:task-scope`** (`path_hits_record`, paths `[["in_scope"]]`, record `must_not_change`, refuse).
  Inside an episode, a `must_not_change` record mentioning `scope:neurons` makes `brain_commit` of `area:neurons`
  return `vetoed`, and `brain_suggest` lists it under `vetoed`. Mentions must be `scope:` neurons that exist. A typo
  (`scope:nope`) or an `area:` id is refused with `bad_request`, so a slip can't silently switch the guard off.
- **`constraint:human-only`** (`path`, `expect: absent`, paths `[["guarded_as"]]`, `against: "guard:human-only"`,
  refuse). It needs no record, so it holds in every episode: `brain_commit` of `area:harness-gate` is always
  `vetoed`. It is the only rule that pins `engine: constraint/v1`. A rule without `engine` is read as the
  v0.1.0 `path_hits_record` form (docs/CONSTRAINT_CONTRACT.md), which is what `task-scope` is.
- **`signal:check-caught`** (`accepted`, +0.5) and **`signal:check-missed`** (`rejected`, -0.3) on
  `verified_by`. Closing an episode turns its settled check suggestions into LEARNED `verified_by` weights. The
  FACT priors are never changed.

The constraint evaluator follows FACT synapses only, so nothing learned can lift a veto.

## How a harness task uses it

`.claude/harness/PROTOCOL.md` ("Brain") is the procedure. In short:

1. Open one episode per task, kind `harness_task`. Open a new one if a BLOCKED task resumes, because a closed
   episode takes no more writes.
2. Record each area GOAL puts *wholly* out of scope as `must_not_change` with `scope:` mentions.
3. Call `brain_commit` for each area before editing it.
4. Before each step's verify, ask `brain_suggest` (need `checks`, `for` the area) which checks to run. Pass each
   check with its `verified_by` weight as `prior`, or a new brain ranks them all 0.
5. Settle that suggestion with `brain_settle` as soon as the step's verify and review are known, by the outcome
   rule below. An episode holds one pending suggestion: the next suggest, advance or close lapses it for good.
6. Close the episode with `brain_close_episode` at COMPLETE or BLOCKED. The outcome name is a label; only settled
   suggestions teach.

**Outcome rule for check suggestions.** The brain learns only from real outcomes, never a score the agent gives
itself. Each suggestion is judged by its own step:
- `accepted`: the suggested check ran in that step and was red at least once (a verify-first failure or a
  regression), so it caught something;
- `rejected`: the reviewer REJECTed that step for a defect in that area while the check was green, so it missed it;
- `lapsed`: anything else, which teaches nothing.

## Extending the pack

Edit `pack.json`, run `python3 -m neurons.pack check examples/repo_brain/pack.json`, and bump `version`
(dotted numbers: `1`, `2`, `1.3`). On the next open `seed` redeclares the pack and removes anything the new version
no longer declares (facts, FACT synapses, constraints, signals). It also redeclares when the content hash differs
with no version bump. A brain seeded by a newer version than the file is left alone, with a warning. What the brain
learned is kept. The server runs without `--enable-admin`, so the agent can't redeclare or weaken a rule: only an
edit to `pack.json`, which a human reviews, changes them.

## Limits

- **Advisory only.** There is no `PreToolUse` hook yet. An agent that edits a file without calling
  `brain_commit` is not stopped. The brain vetoes what it is asked about.
- **Not every guarded file is an area.** `.mcp.json`, `.gitignore`, `.claude/harness/PROTOCOL.md`, `gate.sh`,
  `resume.sh`, `.claude/settings.json` and `.claude/CLAUDE.md` belong to no area, so they can't be committed to or
  guarded through the brain. Nor do the top-level scripts, Dockerfiles, `pyproject.toml`, `requirements.txt`,
  `.github/` and the other root files. The gate files in `area:harness-gate` are covered.
- **Areas are coarse.** A scope covers a whole area. A partial exclusion ("examples/ except the new package",
  "any existing test") can't be recorded without vetoing the task's own files, so those parts stay unguarded.
- **The priors are starting guesses.** The `verified_by` weights in `pack.json` are judgment calls for episodes
  to correct, not measurements.
- **Pack edits have edges.**
  - A fact's type can't change: retyping an owned fact makes `seed` refuse, and the server won't start until
    `pack.json` is reverted. Give it a new id instead.
  - Dropping a check fact also drops what was learned about it.
  - Dropping `guard:human-only` while `constraint:human-only` still names it would silently unguard the gate.
  - `1` and `1.0` are the same version but different text, so switching between them redeclares once.
- **No brain data is committed.** Only `.neurons/**/brain.lock` is ignored. Once a brain exists, its
  `events.jsonl` and `snapshot.json` show as untracked and are left out of commits on purpose (don't `git add -A`
  them). Whether to track `events.jsonl` and
  `snapshot.json` is left to the first task that uses the brain. A cloud container's brain is lost with the
  container unless they are committed.
- **One process per brain.** A second session on the same `--brain` directory fails to start its server.
- **`python3`.** The `.mcp.json` entry runs `python3`. Where only `python` exists (some Windows installs), change
  the command locally.

`tests/server/test_repo_brain.py` covers the pack, seeding and upgrades, the vetoes, learning across a restart and
the wiring, both in process and over stdio.
