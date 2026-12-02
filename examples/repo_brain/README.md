# The repo brain (`examples/repo_brain/`)

This is a Neurons brain for developing this repository. Claude Code gets it over MCP as the `repo-brain` server in
[`.mcp.json`](../../.mcp.json). It is the generic engine in `neurons/` seeded from one pack, so it is the first use of
Neurons outside the restaurant: the brain holds no business logic, and the domain arrives as `pack.json`.

```bash
python3 -m examples.repo_brain.mcp                      # the shared brain, opened per tool call
python3 -m examples.repo_brain.mcp --brain DIR [--shared]
```

**One brain for the repository.** Without `--brain` the server uses `<git common dir>/neurons/repo-brain` (for the
main checkout, `.git/neurons/repo-brain`): the Git directory every worktree shares, so every worktree and every session
uses and teaches the same brain, it is never committed, and it outlives any worktree. `NEURONS_REPO_BRAIN` moves it.
It offers 9 tools, not all 20: the episode tools a coding agent fires (`--tools` in `mcp.py`; an audit of the journal
found the trust and knowledge tools, and list/advance/withdraw, never fired here). Each description says when to fire
it, and the repo adds notes: the hook already opens, commits and closes; settle through the check runner. Hygiene
(`python3 -m neurons.maintain hygiene`) reports a tool offered in 10 sessions and never called as a pruning candidate.
It runs with `--shared`: the brain is opened for each tool call and closed after it, so the lock is held for one call,
not a whole session, and several sessions (and the edit hook) use it at once; a call waits up to 5 s for another's,
then answers `busy`. A shared brain compacts itself once its log passes 5000 events.

| File | What it is |
|---|---|
| `pack.json` | The pack (`neurons.pack/1`, id `repo`): areas, scopes, the guard, checks, two constraints, two signals |
| `seed.py` | `seed(graph)`: validates the pack and declares it in a local brain; idempotent; upgrades and prunes |
| `mcp.py` | `neurons.mcp.main(prepare=seed)`: seeds the brain on open, then serves it over stdio |
| `location.py` | `shared_brain()`: where the repository's one brain lives |
| `hook.py` | Claude Code hooks: every file edit and shell command goes through the brain (see "The edit hook") |
| `checks.py` | runs a check and settles its suggestion honestly, judged against a clean checkout of `HEAD` |
| `doctor.py` | `python3 -m examples.repo_brain.doctor`: every setup check, with the fix for each failure |

## What the brain holds

- **Areas**: FACT `area:<name>` neurons with a `paths` prop. They are `area:neurons`, `area:neurons-store`
  (`store.py`, `maintain.py`, `graph.py`), `area:neurons-api` (`server.py`, `mcp.py`), `area:apps`,
  `area:project` (`pyproject.toml`, `.mcp.json`, `.gitignore`, `.github/`, `lessons.jsonl`), `area:examples`,
  `area:tests`, `area:docs`, `area:wiring` (`.claude/settings.json`, guarded like the gate), `area:harness-spec` (GOAL,
  PLAN, STATUS, dod.sh) and `area:harness-gate` (`.harness/active`, `.harness/.approved`,
  `.claude/harness/approve.sh`).
- **Scopes**: one `scope:<name>` per area, linked by `area:<name> -in_scope-> scope:<name>`.
- **Guard**: `guard:human-only`, linked from `area:harness-gate` by `guarded_as`.
- **Checks**: FACT `check:<name>` neurons with a `command` prop (`check:brain-tests`, `check:server-tests`,
  `check:all-tests`, `check:dod`, and `check:console-tests` for the Brain Console's `npm test`, the leading prior for
  `area:apps`), and FACT `area -verified_by-> check` synapses whose weights are the priors.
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

## The edit hook

`.claude/settings.json` runs `hook.py` around Claude Code's edit tools (Edit, Write, MultiEdit, NotebookEdit), so the
brain no longer depends on the agent remembering the ceremony:

- **Before an edit** (`pre`, a `PreToolUse` hook) the file is mapped to its most specific area (`neurons/mcp.py` is `area:neurons-api`, not
  `area:neurons`). The first edit of a session opens one episode for it (kind `session`, context `{"session": <id>}`),
  and each area is committed there once. A vetoed commit blocks the edit with the brain's reason: the harness gate
  files always, and any area a `must_not_change` record in the episode names. A file in no area passes untouched.
- **After the first edit** (`post`, `PostToolUse`) the agent is told its episode id once, so it can record `must_not_change` areas,
  and the brain's ranking of the checks for that edit's area (pack priors plus what was learned, through
  `brain_suggest`), with the exact check-runner command for the winner, so the suggestion can settle from a real run.
- **After a shell command** (`bash`, `PostToolUse` on Bash) `git status` is compared with what the hook saw last (at
  session start, `start`, or the previous command): the areas of files the command changed are committed, and a change
  in a vetoed area is reported to the agent to revert. The command has run, so this catches rather than prevents.
  `git status` never shows a gitignored file, and `.harness/active` and `.harness/.approved` are gitignored, so
  `bash-pre` (a `PreToolUse` hook on Bash) also notes every single file an area names just before each command, and
  `bash` compares those across that command only. A command that creates a gate file is caught; a gate file you create
  between two commands (`approve.sh` in your own terminal) is not blamed on the agent's next command.
- **A check's own command** (`bash` on `PostToolUse` and `PostToolUseFailure` for Bash): when the agent runs a pack
  check's command directly (`npm --prefix apps/console test`, ...) instead of the check runner, its exit status (a
  failed command arrives as `PostToolUseFailure`) settles the session's pending suggestion. A check that goes red and
  later green in the session caught something: `accepted` if it is the suggested check, `rejected` if the suggested
  check had already run clean (it missed it). A check that stays red, or only ran green, settles nothing: a failure
  never fixed may be one `HEAD` already has, which only the check runner can tell.
- **At session end** (`end`, `SessionEnd`) the episode is closed with outcome `ended`: settled suggestions teach, a pending one
  lapses.
- The hook never blocks an edit on its own failure (no Git, the brain busy for 5 s): it says so on stderr and lets the
  edit through. Its calls go through the MCP server code and the brain's journal, so they show in the Interactions view.
- What is left to the agent: `brain_record` the areas that must not change, and run the suggested check through the
  check runner (below), which settles it.
- With `NEURONS_HOOK_TRACE=<file>` every hook run appends one line (mode, session, exit status, brain calls): the A/B
  evaluation (`evals/ab/run.py`) uses it to prove the hooks fired. The hook's journal lines carry `"source": "hook"` and
  the check runner's `"source": "checks"`, so the agent's own MCP calls can be told apart.

## Learning honestly: the check runner

```bash
python3 -m examples.repo_brain.checks run --check check:server-tests --suggestion <the brain_suggest id>
```

A failure counts only if the test passes on `HEAD`: the runner runs the same check once on a clean checkout of `HEAD`
(a temporary `git worktree`; never the working tree or the stash) and caches that per commit. So a test that is broken
on `HEAD` already never teaches anything. The suggestion is settled from the
runs alone: `accepted` when the suggested check caught a new failure; `rejected` when it ran clean and another check
then caught one in the same episode (it missed what a broader check found); otherwise it lapses.

The second rule is what makes learning work. `python3 -m evals.learning` runs the real brain on a simulated stream of
tasks whose priors are wrong for some areas: told only about catches, the brain never moves off its priors (44.9% of
defects caught, the same as the priors); told about misses too, it gets close to the best check (72.0% when every miss
is reported, against an oracle's 75.0%); with the runner's cross-check and no reviewer, 55.5%.

## Lessons a command proves: propose, confirm, recall

The A/B showed the agent never calls the brain's tools on its own, so lessons go through the hooks:

- **Stop** (`stop`): once per session that edited a file or ran a few commands, the hook holds the stop once and asks
  whether the session found something a later one should know that no code search shows, with the exact command to
  propose it.
- **Propose and confirm** (`python3 -m examples.repo_brain.learn propose --key K --text T --check CMD --expect
  pass|fail|fail-on-head`): the lesson is observed as a knowledge candidate, then this code, not the model, runs the
  check (`fail-on-head` on a clean checkout of `HEAD`). Only a lesson whose check does what it says is published, for
  30 days, replacing the previous lesson with the same key. The rest stay candidates and are never served.
- **Briefing** (`start`, `SessionStart`, including after a resume or a context summary): the proven lessons, the three
  strongest learned check rankings, and this session's episode if it is still open, so a session that lost its context
  does not lose the brain. Right after the context was summarized (`source: compact`) it also asks the agent to propose
  what the summary's errors and fixes taught, through the same proof gate.
- **Recall** (`prompt`, `UserPromptSubmit`): on a session's first prompt, and whenever a lesson was published since, the
  proven lessons are added to the agent's context, each resolved by the knowledge core; one confirmed at an older
  commit says so. `python3 -m examples.repo_brain.learn list` shows them.
- **Recheck** (`python3 -m examples.repo_brain.learn recheck`): every stale lesson (proven at a commit other than
  `HEAD`, or expiring within 7 days, as `neurons.hygiene` finds it) has its check run again: a check that still holds
  publishes the lesson again at `HEAD`; one that no longer holds revokes it (`brain_revoke_knowledge`, admin, called
  by this code only). The console's Interactions view lists every lesson, its commit, expiry and state.

- **The repository keeps them** (`lessons.jsonl`): a published lesson is written there, sorted by key, for review
  and commit; a revoked one is removed. A session whose brain has not proved a committed lesson is briefed with it
  marked as such; `learn sync` proves them into this brain through the same gate; `learn verify` re-proves the file
  with no brain, and CI (`.github/workflows/lessons.yml`) runs it on every push and pull request.

## The gate: every tool call, fail closed

`.claude/settings.json` sends every tool call through `python3 -m examples.repo_brain.hook gate` (`PreToolUse`,
matcher `*`) and every result through `hook observe` (`PostToolUse` and `PostToolUseFailure`, `*`). The gate classifies
each call as a **read** (no side effect outside the session), an **act** (edits, commands, web fetches, other MCP
servers' tools, subagents, unknown tools) or **brain** (the repo-brain server's own tools), logs it with its decision
to `<brain>/gate.jsonl`, and runs the edit and command checks above. When an act needed the brain and it could not
answer (busy for 5 s, broken, an unreadable call), the act is **refused**; a read still runs, logged `unchecked`. A
human who has to work while the brain is down starts Claude Code with `NEURONS_FAIL_OPEN=1`. The wiring itself is
`area:wiring`, guarded by `constraint:human-only`: an agent's edit of it is refused, and a command that changes it is
reported to revert. See [docs/ORCHESTRATOR_CONTRACT.md](../../docs/ORCHESTRATOR_CONTRACT.md) for what remains.

## Settling from the agent's own check runs

The `bash` hook (`PostToolUse` and `PostToolUseFailure`) settles the session's pending suggestion from check commands
the agent ran itself: a check that goes red and later green caught something. A run counts only when the command's exit
status is the check's: the pack's exact check command (optionally `-v`/`-q`, output redirected, `PATH=...` before
it), last in the command line, after nothing but `cd <dir> &&`. So `check | tail` (tail's status), `check; echo`,
a narrower `check -p test_x.py`, and `learn propose --check "check"` (which only mentions it) are not runs of the
check. `cd apps/console && npm test` is not `check:console-tests` either: run the pack's own command.

## Changing the pack: replay before promoting

```bash
python3 -m examples.repo_brain.replay [--base HEAD] [--fail-on-change]
```

A change to `pack.json` changes what the brain vetoes and suggests from then on. The replay sends every episode call
in the brain's journal to two fresh in-memory brains, one seeded with the pack at `HEAD` and one with the working copy,
and lists each commit whose veto flips and each suggestion whose winner changes. A settle is replayed only where the
winner is the one recorded, since an outcome seen for one check teaches nothing about another. Nothing is written;
`--fail-on-change` makes it a CI gate, and the reviewer of the pack change reads the list.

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

## Watching it

Every tool call, the hook's included, is journaled to `interactions.jsonl` in the brain's directory (`--journal <path>` moves it, `--no-journal` turns it off). Run `npm --prefix apps/console start` and open **Interactions** to follow a session live: each episode's records, commits (a vetoed one with its constraint and reason), ranked check suggestions, settles and what the close learned, plus the current learned `verified_by` weights. No server or token is needed. The whole `.neurons/` directory is ignored by Git.

## Extending the pack

Edit `pack.json`, run `python3 -m neurons.pack check examples/repo_brain/pack.json`, and bump `version`
(dotted numbers: `1`, `2`, `1.3`). On the next open `seed` redeclares the pack and removes anything the new version
no longer declares (facts, FACT synapses, constraints, signals). It also redeclares when the content hash differs
with no version bump. A brain seeded by a newer version than the file is left alone, with a warning. What the brain
learned is kept. The server runs without `--enable-admin`, so the agent can't redeclare or weaken a rule: only an
edit to `pack.json`, which a human reviews, changes them.

## Limits

- **A shell command is caught, not prevented.** A change made through Bash is seen after the command ran and reported
  to revert; the edit tools are stopped before. The project's MCP servers also need approving once in Claude Code
  before the agent gets the brain's tools; the hooks work without that (`doctor` says which is missing).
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
- **No brain data is committed.** The shared brain lives inside the Git directory, and a `--brain` under `.neurons/`
  is ignored. A cloud container's brain is lost with the container.
- **A session's areas are coarse.** An episode commits whole areas; `area:neurons` still covers the rest of
  `neurons/`.
- **Without `--shared`** a server holds its brain for its whole life, and a second session on the same directory fails
  to start.
- **`python3`.** The `.mcp.json` entry runs `python3`. Where only `python` exists (some Windows installs), change
  the command locally.

`tests/server/test_repo_brain.py` covers the pack, seeding and upgrades, the vetoes, learning across a restart and
the wiring, both in process and over stdio.
