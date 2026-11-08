# Project cleanup: delete list

Checked on 2026-11-04 against `feat/live-brain-observability@05c35c2`.

**Applied 2026-11-04**: every item, except that `.harness/next/UI_PLAN.md` was kept (owner's call). Item 7
turned out to be a delete, not a move: `examples/pilot/results/` already tracks the same four reports byte for
byte, so `demo-results/` was a duplicate and the README link was never broken. Tracked deletions are staged,
not committed.

Caches (`__pycache__`, `.pytest_cache`, `*.pyc`, `.DS_Store`) are not listed: `clean-orphans.sh` handles
them and `.gitignore` now ignores them.

## Tracked files

| # | Path | Why it can go | Evidence | Undo |
|---|------|---------------|----------|------|
| 1 | `magic.mgc` (7 MB) | Database for the `file` command, committed by accident | Added in `ada6f1b` (a docs commit); nothing in the repo refers to it | git history |
| 2 | `.DS_Store` | macOS folder metadata | Already removed from disk by `clean-orphans.sh`; only the deletion needs committing | git history |
| 3 | `postman-exports/` | You already deleted the three files | Deletion is uncommitted. `neurons/README.md:328` still links to `../postman-exports/README.md`, so that sentence is removed or repointed in the same commit | git history |
| 4 | `.harness/next/` (5 files) | Draft packet for the knowledge-reuse task, which is finished and archived | `GOAL.md` is identical to `.harness/archive/knowledge-reuse/GOAL.md`; `PLAN.md` is the earlier draft. **`UI_PLAN.md` has no archived copy**: it describes the two-flow console UI direction approved on 2026-10-22. Delete it only if that UI work is done or dropped | git history |
| 5 | `.harness/proposed-trust-core/` (4 files) | Draft packet for the automatic-trust-core task, which is finished and archived | `GOAL.md` is identical to `.harness/archive/automatic-trust-core/GOAL.md`; `PLAN.md` is the earlier draft | git history |
| 6 | `demo-fixtures/` (1.4 MB) | Generated synthetic pilot inputs | `python -m examples.pilot.fixtures <dir>` regenerates all 8 files byte for byte; nothing refers to `demo-fixtures/` | regenerate |
| 7 | `demo-results/` → **move** to `examples/pilot/results/` | The committed synthetic pilot reports, sitting at the root | `examples/pilot/README.md` links to `results/` next to itself, which does not exist, so the link is broken today. Moving them fixes it | `git mv` back |

## Untracked files (no git copy unless noted)

| # | Path | Why it can go | Evidence | Undo |
|---|------|---------------|----------|------|
| 8 | `docs/FUNCTIONAL-DOCUMENTATION_v0.md` | Old copy of the functional doc | Identical (ignoring line endings) to `docs/FUNCTIONAL-DOCUMENTATION.md` at commit `85ae057` | `git show 85ae057:docs/FUNCTIONAL-DOCUMENTATION.md` |
| 9 | `.kiro/specs/project-cleanup/requirements.md`, `design.md`, `tasks.md`, `.config.kiro` | Replaced by this list | The spec plans a cleanup tool and, by its own terms, never deletes anything in this repo | **none**: untracked; keep a copy elsewhere if you want it |

## Git housekeeping (no file content lost)

| # | What | Evidence | Undo |
|---|------|----------|------|
| 10 | Remove worktree `.claude/worktrees/gifted-wing-6a3b1e` and branch `claude/gifted-wing-6a3b1e` | Branch is merged into this branch; the worktree has no changes | recreate from the merged commit `7f80ce8` |
| 11 | Delete local branches `brain-server-task-1`, `brain-server-task-2`, `pr-3` | All merged into this branch (`git branch --merged`) | reflog / merged commits |
| 12 | `git worktree prune` | Two registered worktrees whose folders no longer exist (`persisting-ai-neurons-qa-fixes`, a temp `wt-task1`); only git's bookkeeping is removed | none needed |

## Kept on purpose

- `fix/qa-findings` branch: **not merged**. Its worktree folder is gone, but the branch still holds the commits.
- `.kiro/specs/memory-governance-hardening/`: a plan with 0 of 19 tasks done, not dead work.
- `demo.py`, `simulate.py`, `demo-brain-server.py`, `run-brain.ps1`, `run-brain.sh`: referenced by `README.md`,
  `neurons/README.md`, `apps/console/README.md` and `tests/server/test_demo.py`.
- `examples/baas_trial/trial.py`: referenced by the council doc, harness archives and its results README.
- `.agents/tasks/`, `.harness/archive/`: the project's task history.
- `clean-orphans.sh`: keep it as the cache cleaner.
