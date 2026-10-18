State: PLANNING
Step: 0/6 — Base: claude/tender-euler-d4cyyj@f8b67d9 (main after PR #6; neurons 0.2.0; the T8 harness COMPLETE)
Previous task (T8, the HTTP episode API and the TypeScript client, 0.2.0) COMPLETE: its harness files are in git
  history at f8b67d9. v0.2.0 is not tagged yet (the human tags it; the command is ready, see the chat).
Task type: feature. T7 from docs/BRAIN_SERVER_DESIGN.md (the admin API per brain, with its own token), carrying the
  constraint/v1 form of docs/CONSTRAINT_CONTRACT.md as the T8 PLAN.md's "Constraints on later tasks" recorded it,
  plus fact reads so a client builds candidates and priors from the brain; the library grows to 0.3.0 for it.
Decisions in this plan the human should confirm on approval:
  (1) Kinds the engine doesn't evaluate (`path` present/all_in, `membership`, `compare`, `count`, `required`, `scope`)
      are stored, listed and answered with `enforced: false`, never refused and never silently enforced. The
      alternative, refusing them until the engine exists, keeps the API from "leaving room" as the contract asks.
  (2) Ownership is enforced on the owner the caller declares (`owner` in the PUT body, `?owner=` on DELETE): one admin
      token per brain is the tenant's, so the product backend is what keeps a tenant from acting as the use case. A
      second, use-case-level token would make the brain enforce it alone; it is a non-goal here, say if it shouldn't be.
      A constraint declared in Python without an owner counts as the use case's (a tenant can't remove it).
  (3) Declaring is PUT by id and replaces (201 created / 200 replaced); deleting is idempotent (200 with `existed`), so
      every admin call is safe to retry without an Idempotency-Key, which admin routes refuse with 400.
  (4) `GET A/facts` lists every FACT-layer neuron (constraints and signals are FACT neurons too); `type=` narrows it.
      Only FACT synapses are read; learned weights stay out of the admin API.
  (5) The library goes to 0.3.0 with `declare_constraint`'s new fields and public `constraints`/`signals`; the
      `_known_key` fix stays out (the human's known-issues list), so it lands in a later release.
  (6) The client's end-to-end test seeds the café over HTTP and `test/seed_cafe.py` is removed.
Last verify: `bash .harness/dod.sh` → "DOD FAIL: make_server takes no admin_token: make_server() got an unexpected keyword argument 'admin_token'" (exit 1; sections 0 and 1, the base checks, pass)
Reviewer: none yet
Next action: the human reviews .harness/ and runs `.claude/harness/approve.sh`; then step 1.
