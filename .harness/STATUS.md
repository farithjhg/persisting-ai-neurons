State: IN_PROGRESS
Step: 3/6 — Base: claude/tender-euler-d4cyyj@f8b67d9 (main after PR #6; neurons 0.2.0; the T8 harness COMPLETE)
Previous task (T8, the HTTP episode API and the TypeScript client, 0.2.0) COMPLETE: its harness files are in git
  history at f8b67d9. v0.2.0 tagged and pushed by the human on 2026-10-18 (54575a0 -> f8b67d9, verified with
  git ls-remote).
Task type: feature. T7 from docs/BRAIN_SERVER_DESIGN.md (the admin API per brain, with its own token), carrying the
  constraint/v1 form of docs/CONSTRAINT_CONTRACT.md as the T8 PLAN.md's "Constraints on later tasks" recorded it,
  plus fact reads so a client builds candidates and priors from the brain; the library grows to 0.3.0 for it.
Approval: the human approved in chat on 2026-10-18 ("Go. I already approved") after running the approve script in
  their own clone. This container's gate files (.harness/active, .harness/.approved) are the human's and were not
  created here; Phase 2 runs as the protocol says regardless: one step at a time, the reviewer after each step,
  dod.sh and GOAL.md frozen as committed in c1890fc.
Decisions the human confirmed with that approval:
  (1) Kinds the engine doesn't evaluate (`path` present/all_in, `membership`, `compare`, `count`, `required`, `scope`)
      are stored, listed and answered with `enforced: false`, never refused and never silently enforced.
  (2) Ownership is enforced on the owner the caller declares (`owner` in the PUT body, `?owner=` on DELETE): one admin
      token per brain is the tenant's, so the product backend is what keeps a tenant from acting as the use case.
      A constraint declared in Python without an owner counts as the use case's (a tenant can't remove it).
  (3) Declaring is PUT by id and replaces (201 created / 200 replaced); deleting is idempotent (200 with `existed`), so
      every admin call is safe to retry without an Idempotency-Key, which admin routes refuse with 400.
  (4) `GET A/facts` lists every FACT-layer neuron (constraints and signals are FACT neurons too); `type=` narrows it.
      Only FACT synapses are read; learned weights stay out of the admin API.
  (5) The library goes to 0.3.0 with `declare_constraint`'s new fields and public `constraints`/`signals`; the
      `_known_key` fix stays out (the human's known-issues list), so it lands in a later release.
  (6) The client's end-to-end test seeds the café over HTTP and `test/seed_cafe.py` is removed.
Last verify (plan): `bash .harness/dod.sh` → "DOD FAIL: make_server takes no admin_token: make_server() got an
  unexpected keyword argument 'admin_token'" (exit 1; sections 0 and 1, the base checks, pass)
Last verify (step 1): `PYTHONPATH=tests python3 -m unittest brain.test_constraint_form` -> 16 errors before
  ("declare_constraint() got an unexpected keyword argument 'shape'"), then "Ran 16 tests in 0.010s / OK";
  `python3 -m unittest discover -s tests -t tests` -> "Ran 479 tests in 64.319s / OK (skipped=1)" (base 463).
Plan refinement (step 1): the Base test pins 0.2.0's listing shape for a bare path_hits_record rule, so
  constraints() adds `enforced` only to rules in the v1 form (any v1 field or another shape); logged in PLAN.md.
Reviewer (step 1): APPROVE — rejections 0/3 — "VERDICT: APPROVE"; five minor issues, four fixed before the
  commit (reserved `type`/`layer` fields; pass-through fields stored in their JSON form; the persistence test now
  drops fields across the replay; `_enforced` no longer deep-copies every rule per candidate) and re-verified:
  brain.test_constraint_form "Ran 16 tests / OK", full suite "Ran 479 tests in 62.730s / OK (skipped=1)".
  The fifth (the listing shape for bare 0.2.0 rules deviates from GOAL's literal "plus enforced" because the
  Base test pins that shape) is the refinement above; the human is told at the commit; step 6 documents
  `c.get("enforced", True)` for Python callers.
Step 1 committed as 525b8f7.
Last verify (step 2): `PYTHONPATH=tests python3 -m unittest server.test_admin_auth server.test_admin_facts` ->
  before: setUp errors ("make_server() got an unexpected keyword argument 'admin_token'"), then
  "Ran 40 tests in 20.896s / OK"; `python3 -m unittest discover -s tests -t tests` -> "Ran 519 tests in
  86.462s / OK (skipped=1)". Note for dod.sh's budget: the suite is now ~86 s (CLI subprocess tests).
Reviewer (step 2): REJECT — rejections 1/3 — three blocking: a prop named `self` made the graph call raise (500);
  the facts routes could overwrite or delete constraint/signal neurons, bypassing the rules' checks and the
  ownership rule; the synapse PUT merged props while the contract says PUT replaces. Fixed: `self` and the empty
  name refused as prop keys; a type or an existing neuron of type constraint/signal is 409 `conflict` on the
  facts declare and delete routes; the synapse PUT replaces weight and props (delete+add when a prop is dropped,
  which resets count/updated_at: documented in the docstring, README at step 6). Minors: equal brain and admin
  tokens refused by make_server and the CLI. Re-verified: step tests "Ran 42 tests in 22.226s / OK", suite
  "Ran 521 tests in 84.748s / OK (skipped=1)".
Reviewer (step 2, re-review): APPROVE — rejections 1/3 — "VERDICT: APPROVE"; three minors, two fixed before
  the commit (a rule neuron is refused as a synapse end with 422, so the rule routes can always delete it; a
  fact's type is validated like an id) and re-verified: step tests "Ran 42 tests in 21.946s / OK". The third
  (the --admin-token CLI test passes on HEAD too, as a pin) needs no change.
Step 2 committed (see git log). Next action: step 3, the constraints and signals routes with ownership (tests first).
