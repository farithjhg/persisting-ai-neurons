# Goal

Make the brain a library any Python project can install from GitHub
(`pip install "neurons @ git+https://github.com/farithjhg/persisting-ai-neurons@v0.1.0"`). It carries the first usable
slice of the episode API (`docs/BRAIN_SERVER_DESIGN.md`, the T1/T3 subset, in-process). A use case opens an episode,
records what happens, asks for suggestions the brain's declared constraints have already filtered, commits to actions
the brain can veto, and closes with an outcome the brain learns from once.

## Scope

May change:
- New `neurons/episodes.py` (declared constraints and signals, episodes, the Python contract); `neurons/store.py`
  (the snapshot `format` key); `neurons/__init__.py` (exports, `__version__`); `neurons/graph.py` only if the contract
  needs it
- `pyproject.toml` (packaging metadata); new `neurons/README.md` (the library's own README: install, quick start,
  API, stability policy); new `neurons/CHANGELOG.md`; a `LICENSE` only with the human's choice of license
- New tests under `tests/brain/` (fake domains only, no waiter import)
- `docs/adr/0001-episode-api-contract.md` (status and a library-first amendment), `docs/BRAIN_SERVER_DESIGN.md`
  (mark what this task built), `README.md` (a link)

Must not change:
- The waiter: everything under `waiter_brain/`, `simulate.py`, `demo.py`; every existing test (none removed, renamed or
  weakened); `.claude/`, `requirements.txt` (no new dependencies; the brain stays standard-library only)

## Non-goals

- Tasks and `advance` (T2), the resolution memory and `advice` (T4), agenda rules, the waiter moved onto the contract
  (T9), the tutor over HTTP (T10), the admin API over a brain (T7)
- The HTTP episode API (T8): the next task, a thin wrapper over this library (what the Node.js backend will call)
- Deployment: a Lambda adapter, a DynamoDB/S3 store, Bedrock, AgentCore (follow-up tasks; the ADR amendment records
  the direction and its preconditions)
- Publishing to PyPI; creating the `v0.1.0` tag (the human tags after the PR merges)
- The `path_misses_fact` and `reply_omits_fact` constraint shapes; the "rejected when another item of the same kind is
  committed" rule (a `declined` record rejects)

## Interfaces (frozen, so the Definition of Done can test them)

Python contract, `neurons.episodes`:
- `declare_constraint(graph, id, paths, record)`: a `path_hits_record` rule as a FACT neuron. A candidate or a
  commitment is vetoed when a path from the item along any of `paths` (lists of relations) ends at a neuron that a
  record of kind `record` in the same episode mentions.
- `declare_signal(graph, id, on, relation, delta, src=None)`: a learning signal as a FACT neuron. `on` is `accepted`
  or `rejected` (reinforces `suggestion.for -relation-> suggestion.item`, skipped when the suggestion has no `for`) or
  `committed` (reinforces `src -relation-> item` for every commitment not withdrawn).
- `EpisodeBrain(graph)` with:
  - `open_episode(kind, context=None, subject=None)` → id `"<kind>:<nnnn>"`, never reused, even after a restart;
    context strings are masked.
  - `record(ep, kind, data=None, mentions=(), idempotency_key=None)` → `{"record": id, "conflicts": [...]}`. Strings in
    `data` are masked. When `kind` is one a constraint reads, every open commitment is re-checked and each conflict is
    returned as `{"commitment", "item", "reason"}`. `kind="declined"` settles the pending suggestion as rejected.
  - `suggest(ep, need, candidates, for_item=None)`, where candidates is `[{"item", "prior"}]` →
    `{"suggestion", "winner", "ranked", "vetoed"}`.
    - It drops candidates already committed or rejected in the episode, and vetoes the ones a constraint forbids
      (`{"item", "reason"}`).
    - It scores the rest as prior + learned. Learned is the sum of the effective weights of the declared signals'
      relations to the candidate: from `for_item` for `accepted`/`rejected` signals, from `src` for `committed` ones.
    - The previous pending suggestion lapses, and the winner becomes the new pending one. When no candidate is left,
      `winner` and `suggestion` are `None`.
  - `commit(ep, item, qty=1, idempotency_key=None)` → `{"commitment": {...}}`, or it raises `Vetoed` (with `.reason`)
    and writes nothing. It accepts the pending suggestion when it names the same item.
  - `withdraw(ep, commitment_id)`: the commitment's status becomes `withdrawn`.
  - `settle(ep, suggestion_id, outcome, idempotency_key=None)`: outcome `accepted`, `rejected` or `lapsed`. Settling
    an already settled suggestion raises `AlreadySettled`.
  - `close_episode(ep, outcome, idempotency_key=None)` → `{"episode", "learned"}`.
    - It learns exactly once from the declared signals, passing the episode id as `episode=` (evidence counting).
    - A rejected suggestion whose item was nevertheless committed (and not withdrawn) counts as accepted. A lapsed
      suggestion teaches nothing.
    - Closing again with the same outcome returns the same result without learning again; with another outcome it
      raises `EpisodeClosed`. Every write to a closed episode raises `EpisodeClosed`.
  - `episode(ep)` → `{"id", "kind", "status", "outcome", "opened_at", "closed_at", "subject", "props",
    "pending_suggestion", "suggestions", "commitments", "records"}`.
  - `episodes(status=None, kind=None, props=None)` → at most 200, oldest first.
  - A repeated `idempotency_key` returns the first result with `"replayed": True` and writes nothing. Keys are stored
    with the episode, so they survive restarts.

Library, `neurons`:
- Distribution `neurons`, version `0.1.0`, `neurons.__version__ == "0.1.0"`, no runtime dependencies,
  `requires-python >= 3.10`, the package's readme `neurons/README.md`.
- The wheel contains only `neurons/`: no waiter, no tests, no harness files.
- `from neurons import ...` exports `EpisodeBrain`, `Vetoed`, `EpisodeClosed`, `AlreadySettled`,
  `declare_constraint`, `declare_signal`, plus what it exports today.
- Every ```python block of `neurons/README.md` runs, in order, with exit code 0 in a fresh virtual environment that
  installed the package from the repository path, from a directory outside the repository.
- The snapshot carries `"format": 1`. `open_brain` treats an absent format as 1 and refuses any other value.

## Acceptance criteria

1. **Constraints are the brain's.** A table that declared a nut allergy is never suggested the brownie (it is listed
   as vetoed, with a reason) and can't commit it (`Vetoed`, or 409 over HTTP). An allergy declared after a commitment
   returns that commitment as a conflict. All of this is checked on a fake domain, with no waiter code.
2. **Learning through the contract.** Three episodes that decline the Malbec and commit the Rioja make the Rioja the
   next winner over the Malbec's higher prior, and the evidence counts three episodes. A declined-then-committed item
   learns as accepted, and a lapsed suggestion teaches nothing. Close is idempotent with the same outcome and refused
   with another.
3. **Installable and usable from another project.** The package installs into a fresh virtual environment from the
   repository path (what `pip install git+https://...` builds). Its wheel holds only `neurons/`, it has no dependencies,
   its version is 0.1.0 everywhere, and the README's quick start runs as written outside the repository: it builds a
   small use case with a constraint and a signal, runs two episodes, and shows the veto and the learning.
4. **It survives restarts.** An episode continues after a restart, and its idempotency keys still replay. Ids are
   never reused. The snapshot says `"format": 1`, and an unknown format is refused.
5. **Nothing weakened, documented.**
   - Every test from the base commit still exists and passes, and the suite grows.
   - `waiter_brain/`, `simulate.py` and `demo.py` are unchanged and still run.
   - The brain stays standard-library only.
   - `neurons/README.md` documents installing from GitHub and the public API with its stability policy.
   - ADR-0001 says `Status: accepted` (only with the human's explicit acceptance) and has a library-first amendment.
