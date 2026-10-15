# Goal

Build the first usable slice of the brain server's episode API (`docs/BRAIN_SERVER_DESIGN.md`, T1/T3/T8 subset):
any use case, in-process or over HTTP, opens an episode, records what happens, asks for suggestions that the brain's
declared constraints have already filtered, commits to actions the brain can veto, and closes with an outcome the
brain learns from once. Built transport-independent, so a later task can run the same handler on AWS Lambda.

## Scope

May change:
- New `neurons/episodes.py` (declared constraints and signals, episodes, the Python contract), new `neurons/server.py`
  (transport-independent HTTP handler plus a standard-library server), `neurons/store.py` (snapshot `format` key),
  `neurons/graph.py` and `neurons/__init__.py` only if the contract needs it
- New tests under `tests/brain/` (fake domains only, no waiter import)
- `docs/EPISODE_API.md` (new: how to use it, with curl examples), `docs/adr/0001-episode-api-contract.md` (status and
  a deployment amendment), `docs/BRAIN_SERVER_DESIGN.md` (mark what this task built), `README.md` (a link)

Must not change:
- The waiter: everything under `waiter_brain/`, `simulate.py`, `demo.py`; every existing test (none removed, renamed or
  weakened); `.claude/`, `requirements.txt` (no new dependencies; the brain stays standard-library only)

## Non-goals

- Tasks and `advance` (T2), the resolution memory and `advice` (T4), agenda rules, the waiter moved onto the contract
  (T9), the tutor over HTTP (T10), the admin API over a brain (T7)
- Deployment: a Lambda adapter, a DynamoDB/S3 store, Bedrock, AgentCore (follow-up tasks; the ADR amendment records the
  direction and its preconditions)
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

HTTP, `neurons.server`:
- `make_app(brains, lock_timeout=2.0)`, with `brains = {name: (graph, token)}`, and
  `handle(app, method, path, headers, body)` → `(status, headers, body_bytes)`: the transport-independent seam.
  `serve(app, host, port)` runs it on the standard library.
- Routes: those of `docs/BRAIN_SERVER_DESIGN.md` "HTTP mapping" minus `advance`, plus
  `POST /v1/brains/{brain}/episodes/{id}/commitments/{cid}/withdraw`.
- Every route, `/v1/health` included, needs `Authorization: Bearer <token>`, compared in constant time. The status
  codes:

| Status | When |
|---|---|
| 401 | missing or wrong token |
| 403 | the brain has no token configured |
| 404 | unknown brain or episode |
| 409 | closed episode, vetoed commit, settled suggestion, close with another outcome |
| 413 | body over 64 KB, or more than 200 candidates |
| 422 | candidates or mentions naming missing neurons |
| 503 | lock not acquired within `lock_timeout`; sends `Retry-After` |

  Errors are `{"error", "code"}`. The `Idempotency-Key` header maps to `idempotency_key`.
- The snapshot carries `"format": 1`. `open_brain` treats an absent format as 1 and refuses any other value.

## Acceptance criteria

1. **Constraints are the brain's.** A table that declared a nut allergy is never suggested the brownie (it is listed
   as vetoed, with a reason) and can't commit it (`Vetoed`, or 409 over HTTP). An allergy declared after a commitment
   returns that commitment as a conflict. All of this is checked on a fake domain, with no waiter code.
2. **Learning through the contract.** Three episodes that decline the Malbec and commit the Rioja make the Rioja the
   next winner over the Malbec's higher prior, and the evidence counts three episodes. A declined-then-committed item
   learns as accepted, and a lapsed suggestion teaches nothing. Close is idempotent with the same outcome and refused
   with another.
3. **HTTP is safe to call from another system.** Through `handle`, with no socket:
   - A visit runs end to end.
   - A missing token gives 401, a brain without a token 403, and an unknown brain 404.
   - A vetoed commit gives 409, too many candidates or too big a body 413, and an unknown mention 422.
   - A busy lock gives 503 with `Retry-After`.
   - A repeated `Idempotency-Key` commit is replayed once.
4. **It survives restarts.** An episode continues after a restart, and its idempotency keys still replay. Ids are
   never reused. The snapshot says `"format": 1`, and an unknown format is refused.
5. **Nothing weakened, documented.**
   - Every test from the base commit still exists and passes, and the suite grows.
   - `waiter_brain/`, `simulate.py` and `demo.py` are unchanged and still run.
   - The brain stays standard-library only.
   - `docs/EPISODE_API.md` documents the routes.
   - ADR-0001 says `Status: accepted` (only with the human's explicit acceptance) and has a deployment amendment.
