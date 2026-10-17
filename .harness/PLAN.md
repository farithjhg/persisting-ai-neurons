# Plan

Task type: **feature** (see the protocol's table). Each step starts with tests on fake domains (no waiter import),
seen failing first; then the code; then the full suite. The waiter is untouched throughout.

## Step 1: declared constraints and signals
- What: `declare_constraint` (`path_hits_record`) and `declare_signal` as FACT neurons; a constraint evaluator that
  reads facts and the episode's records only (never learned weights).
- Files: `neurons/episodes.py` (new), `tests/brain/test_episodes.py` (new)
- Verify: tests for both paths of the allergen-shaped rule, for a learned edge on a fact relation the evaluator never
  follows, and for a missing record kind, fail first and then pass.

## Step 2: episodes: open, record, suggest, commit, withdraw, settle, read, list
- What: `EpisodeBrain` with the frozen contract, minus close. Context and data are masked; record re-checks
  commitments; suggest dedupes, vetoes, ranks, and lapses the previous pending suggestion; commit vetoes and accepts;
  idempotency keys are stored on the episode.
- Files: `neurons/episodes.py`, `tests/brain/test_episodes.py`
- Verify: AC1 repros fail first, then pass; idempotent replays write nothing.

## Step 3: close and learning
- What: `close_episode` learns once from the declared signals (with `episode=` for evidence); declined-then-committed
  counts as accepted, lapsed teaches nothing; the same outcome replays, another raises `EpisodeClosed`.
- Files: `neurons/episodes.py`, `tests/brain/test_episodes.py`
- Verify: AC2 repros fail first, then pass.

## Step 4: persistence
- What: the `format` key in snapshots, refusing unknown formats; episodes survive a restart (ids, keys, commitments).
- Files: `neurons/store.py`, `neurons/episodes.py`, `tests/brain/test_episodes.py`, `tests/brain/test_store.py`
  (add cases)
- Verify: AC4 repros fail first, then pass; the existing store tests are unchanged and green.

## Step 5: the library
- What: exports and `__version__`; `pyproject.toml` points its readme at `neurons/README.md` (with an optional `license`
  if the human chose one); `neurons/README.md` covers install from GitHub (pinned to a tag; private-repo access), a
  quick start that runs, the public API, and the stability policy (semantic versioning, the on-disk format, what is
  internal); `neurons/CHANGELOG.md`; a test that installs the package into a fresh venv and runs the README's examples
  outside the repository.
- Files: `neurons/__init__.py`, `pyproject.toml`, `neurons/README.md`, `neurons/CHANGELOG.md`,
  `tests/brain/test_packaging.py` (new), `LICENSE` (only if the human chose one)
- Verify: the packaging test fails first (no `__version__`, no README examples), then passes.

## Step 6: documentation and the ADR
- What: ADR-0001 gets its status (accepted only on the human's word) and a "Library-first amendment".
  - The Python library is the primary form; the HTTP mapping becomes a thin wrapper over it (the next task, for
    non-Python clients such as the Node.js backend).
  - It records the deployment direction: a container per brain first; Lambda only after a DynamoDB/S3 store with
    conditional writes on `seq` and one writer per brain; Bedrock for the use cases' LLM calls; AgentCore Runtime and
    Gateway for a conversational agent, with `commit` only through the backend and AgentCore Memory not replacing
    the brain.
  - `docs/BRAIN_SERVER_DESIGN.md` marks what was built, and the README links the library.
- Files: `docs/adr/0001-episode-api-contract.md`, `docs/BRAIN_SERVER_DESIGN.md`, `README.md`
- Verify: `bash .harness/dod.sh` fully green.

## Final
Reviewer on the full diff against Base: each AC has a test seen failing first; none weakened; the waiter untouched;
the brain standard-library only; the package installs and its README runs; the ADR amendment accurate;
`bash .harness/dod.sh` green.
