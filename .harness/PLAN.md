# Plan: a constrained record can't silently veto nothing, and a refused open writes nothing

Base: `claude/neurons-in-claude-code-9d8b41@6c10d3c` (origin/main, including PR #13). Task type: bug fix. Every step
ends with `git add -A` and the reviewer subagent. A step is committed only after the reviewer's APPROVE.

## Step 1 — Repro tests, red on Base
- **What:**
  - `tests/brain/test_record_reach.py`, with fixtures built in the test.
    - A repo-like graph: `area:*` `-in_scope->` `scope:*`, and `constraint:task-scope` (`path_hits_record`,
      `must_not_change`).
    - A café graph: a dish `contains` an ingredient that `has_allergen` `allergen:dairy`, plus an unused
      `allergen:sesame`.
  - `RecordReachTest` covers AC1, AC2 and AC3:
    - the wrong type is refused and writes nothing, and the message names the kind, the mention, its type and the
      expected types;
    - the right type vetoes;
    - an expected type that nothing reaches yet is accepted;
    - two reaching rules give the union of their end types;
    - a kind whose expected types are empty, an unread kind, and a kind read only by reference are each accepted;
    - an unknown mention and the case check still refuse.
  - `OpenRefusalTest` covers AC4: a refused open leaves `graph.seq` and the next id alone, and a valid `task`
    still works.
  - `tests/server/test_record_reach_api.py`:
    - HTTP: a wrong-type record is 400 `bad_request` and writes nothing, and a refused open uses up no id.
    - MCP: `brain_record` with a wrong-type mention gives `bad_request`.
    - HTTP is built on `tests/server/support.py` (`Running`). MCP uses the in-process
      `McpServer(LocalBackend(graph))` and `handle_message` pattern of `tests/server/test_mcp.py`.
- **Files:** the two new test files.
- **Verify:**
  - `PYTHONPATH=.:tests .venv/bin/python -m unittest brain.test_record_reach server.test_record_reach_api` fails on
    Base, and only the new-behaviour tests fail.
  - The tests that pin today's behaviour (AC2 right type, AC3) pass on Base.
  - Paste the counts into STATUS.md.

## Step 2 — The fix in `neurons/episodes.py`
- **What:**
  - Add a private helper `_expected_mention_types(graph, kind)`, which returns K's expected types (GOAL,
    Definitions).
    - It goes over `_enforced(graph)`: rules whose `record == kind` and that have `paths`.
    - It takes the last relation of each path, and collects the types of the destinations of FACT synapses with
      that relation (FACT layer only).
  - In `EpisodeBrain.record`, after the existence check, refuse the mentions whose type is not expected, when the
    expected set is non-empty.
  - In `EpisodeBrain.open_episode`, move the `context.task` check before the counter is read or written. The id
    logic itself stays the same.
- **Files:** `neurons/episodes.py`.
- **Verify:**
  - Step 1's tests pass.
  - `PYTHONPATH=.:tests .venv/bin/python -m unittest brain.test_episodes brain.test_constraint_form server.test_mcp
    server.test_mcp_waiter server.test_admin_rules` passes.
  - Before committing, run the full suite in the background:
    `PYTHONPATH=.:tests .venv/bin/python -m unittest discover -s tests -t tests`. Plan phase: a type-based sketch
    of this fix already passed all 1093 tests, in a throwaway worktree.

## Step 3 — Docs
- **What:**
  - `neurons/README.md`: add the type rule to the `record` row, and to the `open_episode` row that a refused open
    writes nothing.
  - `neurons/CHANGELOG.md` 0.3.0: a Fixed entry for each bug. The Changed entry for the 0.3.0 typo guard gains
    the wrong-type case.
- **Files:** `neurons/README.md`, `neurons/CHANGELOG.md`.
- **Verify:** `bash .harness/dod.sh` → DOD PASS.

## Step 4 — Final review
- **What:**
  - Run the full suite under the venv (in the background).
  - The reviewer checks the full diff against Base: every AC has a test that was seen failing first (or pins
    today's behaviour), the fix is at the root cause, and nothing is weakened.
- **Verify:**
  - `bash .harness/dod.sh` → DOD PASS.
  - The reviewer's verdict APPROVE, quoted in STATUS.md.
