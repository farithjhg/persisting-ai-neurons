# Goal: a Neurons brain for this repository's own development

Claude Code working on this repository gets its own generic Neurons brain over MCP, not the restaurant one. The brain is seeded from a pack of this repository's areas, checks and invariants. Its constraints refuse edits to areas a harness task has put out of scope, and always refuse the human-only gate files. A harness task's episode learns which checks catch problems in which area, from real outcomes. The repository's own development then becomes the first test of the Neurons design on a domain other than the restaurant.

Context: `docs/PLATFORM.md` (the brain holds no business logic; a domain arrives as a pack), `docs/CONSTRAINT_CONTRACT.md`, `neurons/pack.py`, `neurons/episodes.py`, `neurons/mcp.py` (`main(prepare=...)`), and `examples/waiter_brain/brain_mcp.py`, the existing example of a seeded MCP server.

## Scope

**May change**
- New package `examples/repo_brain/`: `__init__.py`, `pack.json` (neurons.pack/1), `seed.py` (applies the pack to a local brain, idempotent, upgrades on a higher pack version), `mcp.py` (`neurons.mcp.main` with `prepare=seed`), `README.md`.
- New test file `tests/server/test_repo_brain.py`.
- `.mcp.json`: add a `repo-brain` server. The existing `neurons` and `neurons-consult` entries stay byte-for-byte the same.
- `.gitignore`: ignore `brain.lock` under `.neurons/`.
- `.claude/harness/PROTOCOL.md`: add a "Brain" section saying how a harness task uses the repo brain. All existing lines stay.
- Docs: `README.md` (a short section next to the existing MCP paragraph), `docs/FUNCTIONAL-DOCUMENTATION.md` (Part 2, a new subsection).

**Must not change**
- `neurons/` (the generic brain), `clients/`, `infra/`, `deploy/`, `apps/`, and everything under `examples/` except the new `examples/repo_brain/`.
- Any existing test (no line removed or changed).
- `.claude/harness/gate.sh`, `approve.sh`, `resume.sh`, `.claude/settings.json`, `.claude/CLAUDE.md`.

## Non-goals
- **Hooks** (`PreToolUse` calling `check`, `SessionStart` briefs). Enforcement in this task goes through `brain_suggest` and `brain_commit`. Hooks come in a later task, once this brain has been used.
- **A markdown or Obsidian projection** of the brain.
- **Measuring other agents** (Codex, Gemini CLI, and so on) with and without Neurons.
- **Committing a trained brain.** No `.neurons/repo-brain/` data is committed in this task. The first data is written when the next harness task uses the brain.
- **Admin tools for the agent.** The `repo-brain` server runs without `--enable-admin`, so the agent can't redeclare or weaken its own constraints. Only an edit to `pack.json` can.
- Any change to `neurons/`. If the pack can't be expressed with the current engine, the task is BLOCKED, not patched in the core.

## The pack (fixed by this task)
- **Areas**, FACT type `area`, each with a `paths` prop listing repo-relative paths that exist: `area:neurons`, `area:clients`, `area:infra`, `area:deploy`, `area:apps`, `area:examples`, `area:tests`, `area:docs`, `area:harness-spec` (`.harness/GOAL.md`, `PLAN.md`, `STATUS.md`, `dod.sh`) and `area:harness-gate` (`.harness/active`, `.harness/.approved`, `.claude/harness/approve.sh`).
- **Scopes**: one `scope:<name>` per area, with `area:<name> -in_scope-> scope:<name>`.
- **Guard**: `guard:human-only`, with `area:harness-gate -guarded_as-> guard:human-only`.
- **Checks**, FACT type `check`, each with a `command` prop: at least `check:brain-tests` (`python3 -m unittest discover -s tests/brain -t tests`), `check:all-tests` (`python3 -m unittest discover -s tests -t tests`) and `check:dod` (`bash .harness/dod.sh`). FACT `area -verified_by-> check` synapses with priors.
- **Constraints** (owner `usecase:repo`, `on_fail: refuse`):
  - `constraint:task-scope`: `path_hits_record`, paths `[["in_scope"]]`, record kind `must_not_change`.
  - `constraint:human-only`: shape `path`, `expect: absent`, paths `[["guarded_as"]]`, `against: "guard:human-only"`. No record is needed, so it holds in every episode.
- **Signals** on relation `verified_by`: `signal:check-caught` (on `accepted`, +0.5) and `signal:check-missed` (on `rejected`, −0.3).

## Acceptance criteria
1. **AC1 — Valid pack.** `python3 -m neurons.pack check examples/repo_brain/pack.json` exits 0. The pack declares everything in "The pack" above, and every area's `paths` entry exists in the repository, except `.harness/active` and `.harness/.approved`, which are runtime files.
2. **AC2 — Seeded on open, idempotent.** `python3 -m examples.repo_brain.mcp --brain DIR` on an empty directory seeds the pack. `brain_status` lists both constraints as `enforced: true` and both signals. Opening the same directory again appends no event to `events.jsonl`. A brain seeded with a lower pack `version` is upgraded on open. No admin tool is listed without `--enable-admin`.
3. **AC3 — Enforcement over MCP stdio.**
   - In a new episode with no records, `brain_commit` of `area:harness-gate` returns error code `vetoed`.
   - After `brain_record` of kind `must_not_change` mentioning `scope:neurons`, `brain_commit` of `area:neurons` returns `vetoed`, and `brain_suggest` over areas lists `area:neurons` under `vetoed`.
   - `brain_commit` of `area:docs` succeeds.
   - A `must_not_change` record mentioning a neuron that does not exist is refused (`bad_request`), so a typo can't silently disable the scope guard.
4. **AC4 — Learning from outcomes, across a restart.**
   - `brain_suggest` with need `checks`, `for` `area:neurons` and the area's checks as candidates ranks them.
   - Settling the suggestion `accepted` and closing the episode creates a LEARNED `area:neurons -verified_by-> <check>` synapse with evidence from that episode.
   - After the process exits, a new process on the same directory still has the learned synapse, and a later `brain_suggest` for `area:neurons` ranks that check first.
   - Closing the same episode again with the same outcome changes nothing.
5. **AC5 — Wired into the repository.**
   - `.mcp.json` has a `repo-brain` server running `-m examples.repo_brain.mcp --brain ./.neurons/repo-brain`, without `--enable-admin`. The `neurons` and `neurons-consult` entries are unchanged.
   - `.gitignore` ignores `.neurons/**/brain.lock`.
   - `.claude/harness/PROTOCOL.md` has a "Brain" section covering:
     - one episode per task, of kind `harness_task`;
     - GOAL's must-not-change areas recorded as `must_not_change`;
     - `brain_commit` of each area before editing it;
     - check suggestions settled by the rule in Decision 3;
     - closing at COMPLETE or BLOCKED.
   - `examples/repo_brain/README.md`, `README.md` and `docs/FUNCTIONAL-DOCUMENTATION.md` describe the repo brain and its limits (no hooks yet, so it advises unless the agent calls `brain_commit`).
6. **AC6 — Scope.** Nothing under "Must not change" changes. The new test module has at least 12 tests, and it passes together with `server.test_mcp_waiter` and `server.test_mcp`.
