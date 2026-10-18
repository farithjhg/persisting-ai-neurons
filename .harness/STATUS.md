State: COMPLETE
Step: 6/6 done — Base: claude/tender-euler-d4cyyj@f8b67d9 (main after PR #6; neurons 0.2.0; the T8 harness COMPLETE)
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
Step 2 committed as 8322c29.
Last verify (step 3): `PYTHONPATH=tests python3 -m unittest server.test_admin_rules` -> before: "Ran 19 tests
  / FAILED (failures=84)" (404 on every rule route), then "Ran 19 tests in 11.128s / OK"; full suite
  "Ran 540 tests in 97.072s / OK (skipped=1)"; `bash .harness/dod.sh` -> "DOD FAIL (server): neurons.__version__
  is 0.2.0" and nothing else: every probe of section 2 passes; the version is step 6's (section 3, the CLI
  probe, is then reached; the CLI with both tokens is covered by tests/server/test_admin_auth.py meanwhile).
Reviewer (step 3): REJECT — rejections 1/3 — one blocking: a constraint field named `self` reached the graph
  call (500). Fixed in the library (`_rule` refuses `self` and the empty name with ValueError; episodes.py is in
  scope additively) and in the wrapper (`id`, `graph`, `self`, `""` are 400). Minors fixed: the id length counts
  the prefix; a `src` on an accepted/rejected signal is 400 before the 422 existence check. Minors noted for
  step 6's docs: a tenant may replace or delete another tenant's rule (one tenant per brain; only
  usecase-vs-tenant is contracted) and the delete's `owner` is declarative with one admin token. Re-verified:
  brain.test_constraint_form + server.test_admin_rules "Ran 35 tests in 11.183s / OK"; suite "Ran 540 tests
  in 95.069s / OK (skipped=1)"; dod.sh fails only on the version.
Reviewer (step 3, re-review): APPROVE — rejections 1/3 — "VERDICT: APPROVE"; three minors: a rule neuron as
  a committed signal's src is now 422 (fixed, tested); AC3's "fields the contract doesn't name are 400" is to be
  read with the contract section's pass-through rule (unknown fields of a shape pass through; unknown shapes,
  expects, owners, on_fail values and reserved names are 400): to be stated in step 6's docs and at the final
  review; tenant-vs-tenant stays documented at step 6.
Step 3 committed as 70331e0.
Last verify (step 4): `cd clients/typescript && npm test` -> before: the build fails ("error TS2339: Property
  'facts' does not exist on type 'BrainClient'" and the like, plus adminToken on the options), then
  "# pass 33 / # fail 0" (base 23: ten new tests). package.json is 0.3.0; no dependency changed.
Reviewer (step 4): APPROVE — rejections 0/3 — "VERDICT: APPROVE"; four minors: `Constraint.owner` is now
  optional (Python-declared rules list without one; fixture `pythonRule` added) and the route test checks that
  only calls with a body send a Content-Type (fixed, "# pass 33 / # fail 0"); package-lock.json's version and
  package.json's description are step 6's (release).
Step 4 committed as 75f9af0.
Last verify (step 5): `cd clients/typescript && npm test` -> "# pass 35 / # fail 0" (33 before: the end-to-end
  file now has four tests; it starts `python -m neurons.server` on an EMPTY directory with both tokens, declares
  the café through the client's admin methods, builds DRINKS from `fact("cake:carrot")`'s pairs_with weights and
  runs the T8 visit on top; test/seed_cafe.py is removed). Seen failing first: the end-to-end test depends on the
  routes and methods steps 2 to 4 saw failing (404 on every admin route, no admin methods); it was not re-run
  against the 0.2.0 server separately.
Reviewer (step 5): APPROVE — rejections 0/3 — "VERDICT: APPROVE"; the reviewer re-ran the end-to-end test
  against the Base 0.2.0 server (4 of 35 fail: no admin routes), covering the seen-failing-first gap above.
  Three minors fixed before the commit (the README's opening line; the live constraint's key set compared with
  the fixture; a tenant's own replace in the ownership test): "# pass 35 / # fail 0".
Step 5 committed as 9f979b3.
Last verify (step 6): `bash .harness/dod.sh` -> first "DOD FAIL: neurons/README.md doesn't mention /admin/facts"
  (the table abbreviated the prefix; written out), then "DOD PASS" in 1m51s (real). It ran: the base checks,
  the stdlib check, the admin probes, the CLI probe, the release/doc checks, npm ci + npm test (35 pass), the
  offline tarball install with the admin methods, the Python suite (540 tests, OK, 1 skipped), simulate.py and
  demo.py. Version 0.3.0 in pyproject.toml, neurons.__version__, package.json and package-lock.json; CHANGELOG
  0.3.0; neurons/README.md documents the admin API, the constraint form, ownership, the limits and the new error
  rows, and the README's new python block runs under the packaging test; the design, platform and contract docs
  say what 0.3.0 built; README.md's test counts updated (540 tests, 179 in tests/brain).
Reviewer (step 6): the human said "Approved" and then "commit now, I'll re-review after" while the reviewer was
  still reading the diff (2026-10-18): step 6 was committed on the human's word as f005601. The reviewer's verdict
  then came back REJECT — rejections 1/3 — one blocking, doc-only: README.md's quick-start comments still said
  390/162 tests (the layout line had been updated). Fixed (540/179) together with its minors (the DELETE
  constraint's `owner` is required; 404 covers facts and constraints; `id`/`graph` are reserved over HTTP; the T7
  row says the waiter's route aliases were left out) in the follow-up commit 43511a7, on the human's instruction
  ("apply the doc fixes now"). Two scope notes for the human from that review: docs/PLATFORM.md's roadmap item 7
  prose was edited (GOAL allows "status rows only"; the old sentence would have been false), and
  package-lock.json's engines.node moved from >=18 to >=18.15, catching up with package.json as it was at Base.
Final review (full diff vs Base f8b67d9, at 5730023): "VERDICT: APPROVE" — rejections 0/3. Evidence quoted:
  "bash .harness/dod.sh -> DOD PASS (exit 0)"; "python3 -m unittest discover -s tests -t tests -> Ran 540 tests
  in 97.100s / OK (skipped=1) (Base: 463)"; scope clean (graph.py, store.py, privacy.py, waiter_brain, simulate.py,
  demo.py, requirements.txt, .claude unchanged vs Base; GOAL.md and dod.sh identical to c1890fc); no Base test
  removed, renamed or weakened; the four new test modules fail against Base's library and server (seen failing
  first); about 250 probe requests on every admin route gave zero 5xx, no write after any refusal, no token or
  content in a log line; the episode handlers are unchanged vs Base. The three recorded deviations (bare 0.2.0
  rules list without `enforced`; unknown fields of a shape pass through; tenant-vs-tenant unrestricted) judged
  acceptable under GOAL.md's own text. One minor of its own: a fact declared under `episodes:counter` on an
  empty brain would block every later open; fixed after the verdict (409 `conflict`, with a test), dod.sh re-run:
  "DOD PASS" (1m44s), server.test_admin_facts OK.
Known issues left as GOAL's non-goals, untouched: learning overreacts (priors 0..1 vs LEARNED_MAX 5); the
  `committed` signal scores an item in every context; suggestions never explore; `_known_key` reads the
  library's internal `keys` prop. Not done by design: the engine for the kinds beyond path/absent, the on_fail
  outcomes, a second (use case) admin token; the human tags v0.3.0 after review.
Next action: none. The human reviews the branch, merges, and tags v0.3.0 (the install lines point at it).
