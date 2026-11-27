# Validation: the generic `neurons` brain used from Claude Code

Date: 2026-11-27. Code: `origin/main` at `6c10d3c` (includes PR #13, an expect-absent `path` rule declared with
`against`). Interpreter: the repository's `.venv` (Python 3.13.1).

This report records one session of Claude Code using a Neurons brain on this repository's own development. It says
what works, what breaks and what the core is missing. The fix it led to is the harness task in `.harness/`.

## 1. How the brain was connected

There were two ways in:

1. **The live user-level server.** A `neurons-dev` MCP server is already configured for this user in
   `~/.claude.json`: `python3 -m neurons.mcp --brain ~/.neurons/persisting-ai-neurons`. It runs the main checkout's
   code, not this worktree's. Its brain was empty and it runs without `--enable-admin`, so there was no way to
   seed it from this session.
2. **A pack-seeded scratch brain, driven over MCP stdio.**
   - The pack mirrors the one planned on `claude/session-recovery-071dc2` (`.harness/GOAL.md` there, "The pack").
     It has areas, one `scope:` per area, `guard:human-only`, checks with `verified_by` priors,
     `constraint:task-scope` (`path_hits_record`, record `must_not_change`) and `constraint:human-only` (`path`
     absent, `against: "guard:human-only"`). It also has the signals `check-caught` (+0.5 on accepted) and
     `check-missed` (−0.3 on rejected).
   - Seeding it needed a running HTTP server: `neurons.pack load` only speaks HTTP.
   - Then `python -m neurons.mcp --brain DIR` was driven by a small JSON-RPC client. That is the same stdio protocol
     Claude Code uses.
   - The pack builder, the driver and both full transcripts are in [evidence/](evidence/): `build_pack.py`,
     `mcpdrive.py`, `mcp-run1.txt`, `mcp-run2.txt`.

That branch has a plan only: `examples/repo_brain/` does not exist yet, and its State is PLANNING. So nothing was
built twice. The pack builder and driver are kept here as evidence only, not as a package, so they don't compete
with that task's `examples/repo_brain/`.

## 2. Evidence

### 2.1 Pack

```
$ python -m neurons.pack check repo-pack.json
{"ok": true, "pack": "repo", "declarations": 47}                     exit 0
$ python -m neurons.pack load repo-pack.json --url http://127.0.0.1:18765 --brain repo
... 47 "create" steps, "refusals": []                                exit 0
$ (the same load again)
"steps": [], "refusals": []                                          exit 0  (nothing written)
```

### 2.2 MCP: constraints, recheck, learning, restart (all as designed)

```
brain_status -> both constraints "enforced": true; both signals listed; no admin tool in tools/list
brain_commit area:harness-gate (no records)
  -> ERROR vetoed "constraint:human-only: area:harness-gate -guarded_as-> guard:human-only, in 'guard:human-only'"
brain_record must_not_change mentions [scope:clients, scope:infra] -> ok
brain_commit area:clients -> ERROR vetoed "constraint:task-scope: area:clients -in_scope-> scope:clients, ..."
brain_record must_not_change mentions [scope:infar]   (typo)
  -> ERROR bad_request "... its mentions must be existing neuron ids; unknown: ['scope:infar']"
brain_suggest need=area over 5 areas -> ranked [area:neurons, area:docs];
  vetoed [area:clients, area:infra, area:harness-gate] with reasons
brain_commit area:docs -> ok;  then brain_record must_not_change mentions [scope:docs]
  -> conflicts [{"commitment": "...c002", "item": "area:docs", "on_fail": "refuse", ...}]
brain_suggest need=check for=area:neurons query={start: area:neurons, traverse verified_by}
  -> priors from the pack: brain-tests 0.6, all-tests 0.5, server-tests 0.4, dod 0.3
settle s003 (brain-tests) rejected; settle s004 (all-tests) accepted; close "complete"
  -> learned [check-missed area:neurons->check:brain-tests -0.3, check-caught area:neurons->check:all-tests +0.5]
close again -> same result, "replayed": true
--- new process, same directory ---
brain_suggest (same query) -> all-tests 1.0 (0.5 + 0.5), server-tests 0.4, brain-tests 0.3 (0.6 - 0.3), dod 0.3
```

### 2.3 Consult recall and learn (HTTP only)

```
PUT admin/consult/policy {"policy": {"never_labels": ["topic:harness-gate"], "refuse_answers_matching": ["approve\\.sh"]}}
recall "How do I run the full test suite?" labels [topic:tests] version 6c10d3c -> MISS unknown, learn_key
learn "PYTHONPATH=.:tests .venv/bin/python -m unittest discover -s tests -t tests"  -> learned
recall (same text)            -> HIT, no model call
recall (lower case, no "?")   -> HIT (the key is normalised)
recall "What command runs every test?" -> MISS unknown (a paraphrase is a new key)
recall (same text) version aaaaaaa      -> MISS stale
recall labels [topic:harness-gate]      -> MISS not_learnable, learn_key null
learn "Run bash .claude/harness/approve.sh" for another key -> refused_by_policy
outcome confirmed (audit) -> served 2, confirmed 1; metrics hit_rate 0.33, wrong_rate_upper_95 0.95
```

## 3. Findings

### Works

- Pack `check`, `load` and an idempotent reload. The constraint/v1 `against`-only absent rule (PR #13) is enough for
  the human-only gate guard.
- Vetoes at `suggest` and at `commit`, both with readable reasons. A record re-checks open commitments. Unknown
  mentions are refused.
- Learning from `accepted` and `rejected` settles, applied once per episode. An idempotent close survives a restart,
  and a learned weight shifts the ranking in a later episode.
- Consult HIT, MISS, stale, `never_labels`, `refuse_answers_matching` and outcome evidence.

### Breaks (bugs in the core)

1. **A record read by a path constraint can still disable it silently.**
   - `brain_record must_not_change mentions ["area:apps"]` is accepted, because the neuron exists. Then
     `brain_commit area:apps` succeeds (it should have been vetoed).
   - `constraint:task-scope` ends its path at a `scope:` neuron (`area -in_scope-> scope`). An `area:` mention can
     never be reached, so the record vetoes nothing.
   - The 0.3.0 typo guard in `EpisodeBrain.record` was added so that such a record can't turn a constraint off
     silently. Its own comment says "a mention no path can reach would veto nothing, silently". But it only checks
     that the neuron exists.
   - For an agent this is the most likely mistake: writing down the thing it must not touch (`area:X`) instead of
     the neuron the rule reads (`scope:X`).
   - Evidence: [evidence/mcp-run2.txt](evidence/mcp-run2.txt) "G1".
2. **A refused `open_episode` still uses up an id and writes to the log.**
   - `open_episode(kind, context={"task": "<not a FACT neuron>"})` raises `bad_request`. Before it raises, it
     advances `episodes:counter` and writes that event.
   - On the live `neurons-dev` brain, the refused call wrote events seq 2 to 3 (`"next": {"harness_task": 3}`), and
     the next good open got `harness_task:0002`.
   - Over HTTP: a refused `POST /episodes` with `{"task": "nope"}`, then the next open got `probe:0002`.
   - The rest of the API refuses without writing (`commit` "Raises `Vetoed` ... and writes nothing").

### Awkward (works, but is hard to use)

3. **You can't seed a local brain from a pack without HTTP.** `neurons.pack load` needs a running `neurons.server`
   and the admin and brain tokens, even to fill a directory that only an MCP server will open. The sibling task
   plans its own `seed.py` to get around this.
4. **`context.task` is a reserved key.** Any string value for it must name a FACT task neuron. A domain that puts
   free text there (`{"task": "absent-against-fix"}`, which is natural for a harness task) is refused. This is
   designed (`docs/BRAIN_SERVER_DESIGN.md`), but `neurons/README.md` doesn't say so.
5. **Inline candidates ignore the FACT priors.** `suggest` with `candidates` and no `prior` ranks at 0.0, even when
   the pack declares `verified_by` weights. Only the `query` form reads them. An agent passing candidates gets a
   ranking from learning alone.
6. **No path from a file to a neuron.** `commit` takes neuron ids. An agent about to edit `.harness/.approved` has to
   map that path to `area:harness-gate` itself. `brain_query` can't match a value inside a list prop
   (`where: {"paths": ".harness/.approved"}` returns nothing).
7. **Every new commit makes all answers stale.** Using the commit SHA as consult `version` is the obvious choice,
   but then every commit invalidates every answer. A version per area would fit a repository better.

### Missing (for the Claude Code use case)

8. **No consult tools over MCP.** `neurons.mcp` has episode, query, knowledge and trust tools, but no consult
   `recall`, `learn` or `outcome`. Claude Code can only use consult over HTTP.
9. **Enforcement is advisory.** Nothing stops an edit made without `brain_commit` (no `PreToolUse` hook). The
   sibling task leaves this as a non-goal for later.

## 4. What to fix first

Findings 1 and 2 are core correctness bugs, and both are small and local to `neurons/episodes.py`.

- **Finding 1 is the most valuable.** Through it, a hard constraint, the brain's one safety promise, can be switched
  off by an ordinary mistake. It is the exact failure the 0.3.0 typo guard was meant to prevent.
- **Finding 2** is the same rule ("a refused write writes nothing"). It is cheap to fix in the same task.

Both were planned as one harness bug-fix task in `.harness/`, approved by the owner, and fixed (see `.harness/STATUS.md`).

The other findings are follow-ups:

- 3 (local `pack load --brain DIR`) and 8 (consult over MCP) are features of their own, and 3 overlaps the sibling
  task's `seed.py`.
- 4 is a documentation gap.
- 5 to 7 are design choices for the owner.
