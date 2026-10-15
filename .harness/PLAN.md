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

## Step 4: HTTP
- What: `neurons/server.py`: `make_app`, `handle`, `serve`; routes, bearer token (`hmac.compare_digest`), error shape
  and codes, 64 KB / 200-candidate limits, `Idempotency-Key`, 503 with `Retry-After` on a busy lock, one structured
  log line per request.
- Files: `neurons/server.py` (new), `tests/brain/test_episode_http.py` (new)
- Verify: AC3 through `handle`, plus one real-socket smoke test of `serve`.

## Step 5: persistence
- What: the `format` key in snapshots, refusing unknown formats; episodes survive a restart (ids, keys, commitments).
- Files: `neurons/store.py`, `neurons/episodes.py`, `tests/brain/test_episodes.py`, `tests/brain/test_store.py`
  (add cases)
- Verify: AC4 repros fail first, then pass; the existing store tests are unchanged and green.

## Step 6: documentation and the ADR
- What: `docs/EPISODE_API.md` (contract, routes, curl, errors, idempotency, limits);
  `docs/BRAIN_SERVER_DESIGN.md` marks what was built; ADR-0001 status (accepted only on the human's word) plus a
  "Deployment amendment": a container per brain first; Lambda only after a DynamoDB/S3 store with conditional writes
  on `seq`, reserved concurrency per brain, an EventBridge schedule for the orchestrator; Bedrock for the use cases'
  LLM calls; AgentCore Runtime/Gateway for the conversational agent, with `commit` only through the backend, not as a
  replacement for the brain's memory. README links.
- Files: `docs/EPISODE_API.md`, `docs/adr/0001-episode-api-contract.md`, `docs/BRAIN_SERVER_DESIGN.md`, `README.md`
- Verify: `bash .harness/dod.sh` fully green.

## Final
Reviewer on the full diff against Base: each AC has a test seen failing first; none weakened; the waiter untouched;
the brain standard-library only; the ADR amendment accurate; `bash .harness/dod.sh` green.
