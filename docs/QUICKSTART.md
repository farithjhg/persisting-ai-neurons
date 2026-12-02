# Quickstart: a brain for Claude Code in five minutes

**What it is.** Neurons is a small, persistent knowledge graph that an agent consults and teaches. Facts and hard
rules are declared up front; the agent opens an *episode* per task, *commits* to what it is about to change (a rule
can veto that), asks which *check* to run, and *settles* how that went. Settled outcomes become learned weights, so the
next task gets a better suggestion. Rules are never changed by learning.

**What it is not.** It is not a vector store, a memory of conversations, or a model. It does not read your code; it
knows the areas, checks and rules a pack declares, and what episodes taught it.

## 1. Check the setup

```bash
python3 -m examples.repo_brain.doctor
```

Every line is `ok`, `WARN` or `FAIL`, with the fix. Python 3.10+, standard library only; nothing to install for the
brain itself (`pip install -e .` adds the `neurons-maintain` command).

## 2. Use it from Claude Code

Nothing to do for the basics: `.claude/settings.json` runs the repo brain's hooks.

- The first file edit of a session opens an episode; each edit commits its area; an edit to a vetoed area (the harness
  gate files, always) is refused with the reason.
- A shell command that changes files is caught after it runs: its areas are committed, and a vetoed change is reported
  to revert.
- The session's end closes the episode.

To give the agent the brain's tools too (record what must not change, ask for checks), approve the project's
`repo-brain` MCP server once: run `claude` in the repository and accept it.

To make the brain learn, run checks through the honest runner, which counts only failures this change introduced
(it compares with a clean checkout of `HEAD`):

```bash
python3 -m examples.repo_brain.checks run --check check:server-tests --suggestion <the brain_suggest id>
```

## 3. Watch it

```bash
npm --prefix apps/console install   # once
npm --prefix apps/console start
```

Open **Interactions**: every call (the hooks' included), vetoes with their reasons, rankings, and the learned weights
as the brain ranks with them now.

## 4. Keep it

The repository's brain lives in `.git/neurons/repo-brain`, shared by every worktree and never committed.

```bash
python3 -m neurons.maintain verify  --brain .git/neurons/repo-brain          # every checksum, a full replay
python3 -m neurons.maintain export  --brain .git/neurons/repo-brain --out repo-brain.neurons.gz
python3 -m neurons.maintain import  --brain /path/to/new --from repo-brain.neurons.gz
python3 -m neurons.maintain inspect --brain .git/neurons/repo-brain          # stats and learned weights
python3 -m neurons.maintain hygiene --brain .git/neurons/repo-brain          # is what it knows still sound?
```

An export is one gzip file: the whole brain (or `--knowledge-only`: facts, rules and learned weights without the
episodes), sealed with SHA-256. Every log line carries a CRC-32 and the snapshot a SHA-256, so a changed byte is
refused rather than loaded; `repair` moves a damaged tail aside.

## 5. Lessons: what one session proves, the next one is told

```bash
python3 -m examples.repo_brain.learn propose --key <short-name> --text "<one sentence>" \
  --check "<shell command>" --expect pass|fail|fail-on-head
python3 -m examples.repo_brain.learn list      # what this brain proved
python3 -m examples.repo_brain.learn sync      # prove the lessons committed in lessons.jsonl into this brain
python3 -m examples.repo_brain.learn recheck   # after commits: publish again at HEAD, or revoke
python3 -m examples.repo_brain.learn verify    # re-prove lessons.jsonl with no brain (what CI runs)
```

A lesson is published only if its command does what it says, and then written to `lessons.jsonl` for review. The
brain itself never leaves this machine; the committed file carries the lessons to other clones, cloud sessions and
people, and CI fails the build when one stops being true.

## Next

- [`examples/repo_brain/README.md`](../examples/repo_brain/README.md): the pack, the hooks, the outcome rule, limits.
- [`neurons/README.md`](../neurons/README.md): the library and the HTTP API.
- [`docs/STABILITY.md`](STABILITY.md): what is stable, and the file formats.
