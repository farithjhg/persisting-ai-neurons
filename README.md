# persisting-ai-neurons

**Memory for coding agents that is checked like code.** Every lesson an agent keeps about this repository comes with
a shell command that proves it. A lesson is served only while its command still does what it says; it is revoked the
moment it stops, and CI re-proves all of them on every push.

Most agent memory is text that quietly goes stale. Here a lesson is a claim with a test:

```jsonl
{"key": "trap:console-csp", "text": "The console's CSP is style-src 'self': inline style attributes are silently blocked; put styles in style.css classes.", "check": "grep -q \"style-src 'self'\" apps/console/server.mjs", "expect": "pass", "proven_at": "11b0fa0…"}
```

## How it works

1. **Propose.** A session that found something a later session needs (a test already broken on `HEAD`, the command
   that really verifies an area, a trap in the setup) proposes it with the command that proves it:

   ```bash
   python3 -m examples.repo_brain.learn propose --key trap:console-csp \
     --text "The console's CSP is style-src 'self': inline style attributes are silently blocked." \
     --check "grep -q \"style-src 'self'\" apps/console/server.mjs" --expect pass
   ```

   `--expect` is `pass`, `fail`, or `fail-on-head` (it fails on a clean checkout of `HEAD`, run in a temporary
   worktree). The code, not the model, runs the command. Only if it does what the lesson says is the lesson published
   in the local brain **and written to [`lessons.jsonl`](lessons.jsonl)**, to be reviewed and committed like code.

2. **Recall.** Claude Code's hooks brief every session at start: the lessons this brain proved, and any committed
   lesson it hasn't proved yet, marked as such. `python3 -m examples.repo_brain.learn sync` proves the committed ones
   into a fresh brain (a new clone, a cloud session) through the same gate.

3. **Unlearn.** `python3 -m examples.repo_brain.learn recheck` re-runs every lesson proven at another commit: it is
   published again at `HEAD` if its check still holds, and revoked (and removed from `lessons.jsonl`) if not.

4. **CI.** [`.github/workflows/lessons.yml`](.github/workflows/lessons.yml) runs
   `python3 -m examples.repo_brain.learn verify` on every push and pull request, with no brain: a lesson that no longer
   holds fails the build, so the file can't drift from the code.

## Quick start

```bash
python3 -m examples.repo_brain.doctor            # is everything wired? (Python 3.10+, standard library only)
python3 -m examples.repo_brain.learn list        # what this brain proved
python3 -m examples.repo_brain.learn sync        # prove the committed lessons here
npm --prefix apps/console install && npm --prefix apps/console start   # watch it (read-only)
```

See [docs/QUICKSTART.md](docs/QUICKSTART.md) for the full tour.

## What else the brain does

The lessons sit on a small persistent knowledge graph ([`neurons/`](neurons/README.md)), driven by Claude Code hooks
([`examples/repo_brain`](examples/repo_brain/README.md), wired in [`.claude/settings.json`](.claude/settings.json)):

- **Guards.** Each edit commits its area to the session's episode; an edit to a vetoed area (always the harness gate
  files, `constraint:human-only`) is refused with the reason.
- **Check rankings.** After an edit the brain ranks the checks that verify that area. When a check the agent runs goes
  red and later green, the pending suggestion is settled from that exit status. A run counts only when its exit status
  is the check's own: the exact check command, last in the command line (not piped into `tail`, not followed by `;`
  or `||`), after nothing but `cd <dir> &&`.
- **Console** ([`apps/console`](apps/console)): two read-only views of the brain directory. *Interactions* shows every
  call the agent, the hooks and `learn` made, plus the Lessons table (published, superseded, revoked). *Brain map*
  draws areas, checks, guards and lessons, with a replay of the history.

## Does it help?

[`evals/ab`](evals/ab/run.py) runs the same tasks with and without the brain in fresh worktrees (the committed
`lessons.jsonl` is kept out of both arms, so only the eval's own priming differs). It spends real model calls, so you
start it yourself:

```bash
python3 -m evals.ab.run --run
```

If lessons don't measurably cut repeated mistakes, they are not worth keeping.

## Layout

| Path | What |
| --- | --- |
| `lessons.jsonl` | The committed lessons, re-proven by CI |
| `examples/repo_brain/` | Hooks, `learn` (propose, list, recheck, verify, sync), checks, doctor, pack |
| `neurons/` | The knowledge graph engine (store, episodes, knowledge, MCP server, hygiene) |
| `apps/console/` | Read-only console: Interactions and Brain map |
| `evals/` | The A/B and the learning simulation |
| `tests/` | `tests/brain` (engine), `tests/server` (server, MCP, repo brain) |
| `.claude/harness/` | The human-gated task harness |

## Tests

```bash
python3 -m unittest discover -s tests/brain -t tests
python3 -m unittest discover -s tests/server -t tests
npm --prefix apps/console test
```

The brain itself lives in `<git common dir>/neurons/repo-brain`, shared by every worktree and never committed; the
lessons travel in `lessons.jsonl`.
