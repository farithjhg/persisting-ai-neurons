State: COMPLETE
Step: 5/5 — Base: main@6ed677b894ac238a9ef639f83207ede9f2966bac
Task: brain-server task 1 — neurons package with brain-only tests (review changes 1–2), plus the design of the
  episode API and the resolution memory (docs/BRAIN_SERVER_DESIGN.md + docs/adr/0001-episode-api-contract.md).
Previous task (brain-independence review) COMPLETE; its harness files are in git history at 15c2a2b.
Environment (before planning): the suite was red on this machine (RealSDKTest.test_wire_format) because the
  installed anthropic SDK was 0.52.0 while requirements.txt pins >=1.13. `pip install -r requirements.txt` upgraded
  it to 1.14.0 and the suite is now "Ran 193 tests ... OK". Side effect to note: pip reported that the globally
  installed package core-analytics 0.9.0 pins anthropic==0.52.0; this repo's tests need the newer SDK, so a venv
  for this repo is the clean way to keep both.
Last verify (step 0): `bash .harness/dod.sh` → "DOD FAIL: neurons/__init__.py does not exist" (exit 1), as expected.
  Dry run in a scratch copy (not the repo): with step-2 stubs only it fails at "tests/brain does not exist"; with
  stub brain tests, a stub design doc and ADR it reaches "DOD PASS", so every check is satisfiable and none is inert.
Guardrails: the design steps carry the nxl-ea notices (ARCH-DEC-01 one-way door → ADR proposed here, implemented
  only once accepted; ARCH-SEC-01, ARCH-SEC-04, ARCH-BND-05, ARCH-RES-01/02, ARCH-OPS-01/03); see PLAN.md.
Approval: the human approved the plan in chat ("I approve the plan") and said "go" twice; approve.sh was run but
  left no .approved/active files in the project (this app does not execute "!" commands; the terminal run did not
  reach this directory), so, as in the two previous tasks, the gate is NOT armed and the protocol is followed
  manually: one step at a time, reviewer after each step, commit only after APPROVE, COMPLETE only when dod.sh is
  green and the final review approves.
Plan deviation (step 1): .gitignore's bare `brain/` pattern (local brain dirs) also ignored tests/brain/; changed to
  `/brain/` (root only) so the suite can be committed. .gitignore is not in the must-not-change list.
Last verify (step 1): brain tests red for want of the package: `python3 -m unittest discover -s tests/brain -t tests`
  → "ModuleNotFoundError: No module named 'neurons'" (4 files fail to import; FAILED (failures=1, errors=4)).
  47 tests in 4 files; no file mentions tests/helpers. The 193 base tests, loaded by name, "Ran 193 tests ... OK".
  Full discover: "Ran 199 tests ... FAILED (failures=1, errors=4)", all from tests/brain, as expected before step 2.
  Proof the assertions hold: in a scratch copy with a `neurons` alias onto today's waiter_brain modules, 45/47 pass;
  the 2 failures are the isolation tests (the alias imports waiter_brain), which step 2 turns green.
Reviewer (step 1, round 1): REJECT — rejections 1/3 — blocking: test_graph.py asserted [FACT, LEARNED] order on a
  (rel, dst) tie that Graph.out leaves to set iteration (failed on 8/20 hash seeds). Minor: the isolation subprocess
  ran with -I and no sys.path entry for the root; the AST test passed vacuously without neurons/; PLAN.md step 1
  lacked .gitignore; the allergen rule in graph.py:125 is the one brain behaviour not covered here (test_crud.py:66
  keeps it; it leaves the graph core in a later task, see BRAIN_INDEPENDENCE change 3).
  Fixed: order-insensitive set comparison; sys.path.insert(0, ROOT) in the probe; the AST test asserts graph.py,
  store.py and privacy.py were found; PLAN.md lists .gitignore.
Last verify (step 1, round 2): alias run of test_graph/test_store/test_privacy over 12 PYTHONHASHSEED values incl.
  the 8 failing ones → "Ran 44 tests ... OK" every time; repo run still red (ModuleNotFoundError: neurons), and the
  AST isolation test now fails too ("brain modules missing") instead of passing vacuously.
Reviewer (step 1, round 2): APPROVE — rejections 1/3 — all five round-1 issues confirmed fixed; set assertion passes
  on 21 hash seeds; 47/47 pass against today's modules through a scratch alias. Minor, noted: .gitignore is an
  accepted deviation for the final review; sys.stdlib_module_names needs Python 3.10+, so step 2's pyproject says
  requires-python >= 3.10.
Step 1 committed.
Plan deviation (step 2): GOAL's must-not-change list keeps every name importable from `waiter_brain`, and simulate.py,
  demo.py and nine tests import Waiter/Reply/VisitClosed from the package root. So instead of changing their import
  lines (PLAN step 2 said "import lines only"), waiter_brain/__init__.py keeps those three names through a lazy
  module __getattr__ (PEP 562): importing the package loads only the brain; the waiter loads on first use of the
  name. No test or script import changed; tests/helpers.py untouched.
Last verify (step 2): neurons/{graph,store,privacy}.py are the base modules with docstring wording only (diff vs
  base: 4 docstring hunks in graph.py, 1 in privacy.py, store.py identical); `python3 -I` import probe loads only
  neurons.*; `import waiter_brain` leaves waiter_brain.waiter unloaded, `from waiter_brain import Waiter` still
  works; brain tests in isolation "ran 47 ok True"; full suite "Ran 240 tests ... OK" (193 + 47);
  `bash .harness/dod.sh` → "DOD FAIL: docs/BRAIN_SERVER_DESIGN.md does not exist" (every code check before it
  passes); `python3 simulate.py` and `python3 demo.py` run to the end (exit 0).
Reviewer (step 2): APPROVE — rejections 0/3 — wording-only hunks confirmed, identity of every imported name,
  lazy __getattr__ accepted (star import, __all__, pickling checked), suite 240 OK, dod.sh fails only at the doc.
  Minor, applied: `import importlib` replaced by a private alias and a __dir__ listing the lazy names. Minor, noted:
  underscore names (_write_atomic, _luhn, _cards, _phone) are no longer reachable through the shims (no repo file
  imports them); pyproject's readme points at the waiter README until the brain has its own (a later task);
  neurons/*.py are CRLF in the working tree, LF in the index, like the originals.
Step 2 committed.
Last verify (step 3): docs/BRAIN_SERVER_DESIGN.md written with the Jira line, Summary, Context and Episode API
  (concepts, six operations, what the use case supplies in-process vs over HTTP, constraints as data in three rule
  shapes, HTTP mapping with resource shapes, bearer auth on every route, /v1/ additive-only versioning plus a
  snapshot format key, error table, Idempotency-Key, timeouts/retries, SLO and health; guardrail notices SEC-01,
  SEC-03, BND-05, RES-01, RES-02, OPS-01, OPS-03 inline). 45 distinct path:line citations, every one printed and
  checked by hand (5 corrected to the exact line); 3,515 words. `bash .harness/dod.sh` → "DOD FAIL: missing section:
  ## Resolution memory" (step 4), every code check before it passes.
Reviewer (step 3, round 1): REJECT — rejections 1/3 — blocking: (1) the allergen rule used one path, but
  safety.py:6 walks [contains, has_allergen] AND [has_allergen] (wines carry sulphites directly, restaurant.py:126):
  rule shape now takes a list of paths; (2) no way over HTTP to settle a suggestion as rejected (plain "no thanks",
  waiter.py:598) or lapsed (skip/bill/pay/quiet time): added the reserved record kind "declined", lapsing on
  advance/suggest/close, and a settle route POST .../suggestions/{sid}. Minor, all applied: lapsed = today's
  "ignored" (waiter.py:340) said; "same kind" = the use case's declared kind properties (waiter.py:541); episode
  props written through a props field on every writing operation (waiter.py:650); reply constraint evaluated on
  record(kind=said, speaker=assistant); suggest excludes committed and rejected items (waiter.py:365); list filters by
  props (scan, waiter.py:86); seeding over HTTP through the per-brain admin API; health probe carries the token and a
  token-less server is unhealthy on purpose.
Last verify (step 3, round 2): 56 distinct citations, the 13 new ones printed and checked; 3,863 words; dod.sh still
  fails only at "missing section: ## Resolution memory".
Reviewer (step 3, round 2): APPROVE — rejections 1/3 — all round-1 fixes confirmed, 13 new citations checked, the
  operations, routes, idempotency and settling text agree. Minor, applied before commit: settle added to the Summary
  and the RES-02 notice; 404/409 rows mention suggestions; brain.settle in the Python contract; "declined" with
  nothing pending settles nothing (waiter.py:594); the automatic advance after an order now lapsing a suggestion is
  noted as a deliberate change (waiter.py:353); learning gate cited at consolidation.py:36.
Step 3 committed.
Last verify (step 4): sections Resolution memory (what is learned: request pattern, strategy and resolution neurons,
  request -solved_by-> resolution; how written per open request and reinforced once at close from declared signals;
  how read: strategy choice before constraints, advice otherwise; why a constraint still beats it; decay, pruning
  and forgetting; SEC-04 notice), Constraints and privacy (evaluation order, what a rule may read, where data lives
  and what masking covers), Worked examples (waiter drink-for-the-steak; tutor stuck student over HTTP), Guardrail
  notices (DEC-01, SEC-01, SEC-03, SEC-04, BND-05, RES-01, RES-02, OPS-01, OPS-03, DATA-04, CONV fold) and Next
  tasks (T1-T11 mapped to review changes 3-13, 21-30 days). New citations printed and checked (one corrected: the
  guarantees table line of BRAIN_INDEPENDENCE.md). ~7,150 words. `bash .harness/dod.sh` → "DOD FAIL:
  docs/adr/0001-episode-api-contract.md does not exist" only (step 5).
Reviewer (step 4, round 1): REJECT — rejections 1/3 — blocking: (1) the open-request boundary ended a request at the
  first settled suggestion, so the multi-step resolutions in the examples could not exist and credit went to the
  wrong strategy; (2) a signal arriving after a request ended (the tutor's solved_after_hint) had no path to its
  synapse; (3) part 1 still gave the memory a scoring "vote"; (4) one-in-twenty exploration would change the
  waiter's transcripts, contradicting T4/T9. Fixed: a request now ends only on commit, an explicit settle of a
  request record, advance/close, or a request for another need; settled suggestions are steps; strategy score =
  +w(R) when the strategy made R's last suggestion, −|w(R)| when tried earlier and declined/lapsed; signals attach
  to a request by data.request or to the last ended request of the task; the delta is outcome + attached signals
  + episode bonus; part 1's vote removed; exploration only at a use-case-declared rate, none for the waiter.
  Minor, applied: shape built from the for-target type plus mention types; inapplicable strategies skipped
  (recommender.py:24) and popular includes the incoming learned pairing term (recommender.py:29); the rule
  evaluator fixes the layer of every walk (graph.py:272/:295) and T1's done-when tests it; T10 depends on T4-T5;
  counters' owners stated; graph.py:178 cited; the store-away line wrapped; T11's done-when made checkable.
Last verify (step 4, round 2): edits applied, new citations printed and checked; dod.sh still fails only on the
  missing ADR.
Reviewer (step 4, round 2): REJECT — rejections 2/3 — blocking: (1) the example deltas omitted the +0.1 episode
  bonus of the rule; (2) the declined-then-popular path cannot arise: strategy choice is per suggest from weights
  that change only at close and the waiter declares no exploration, so a second suggest in the same request picks
  the same strategy, as the waiter does today (waiter.py:604). Fixed: the episode bonus is dropped (the episode
  outcome feeds closed_well and awareness only); the examples use only paths the rules produce (accepted +0.8;
  declined then the same strategy accepted +0.5 → net 0 for the strategy; lapsed/moved_on −0.1, which is what lets
  popularity overtake pairing); a commit ends a request only when it is of the requested need, with the settlement
  as a step (>accepted>commit, >rejected>commit); "earlier" defined as before the last suggestion; the Summary
  bullet names three neuron types; GET episode / record carry "advice" and the ending operation carries "request";
  paths gets a layer argument in T1; "untouched by the memory, learned as today". The Guardrail notices section is
  condensed to a table plus the two notices not shown inline, keeping the words under the DoD's 8,000 bound.
Last verify (step 4, round 3): dod.sh fails only on the missing ADR; no long prose lines in part 2.
Reviewer (step 4, round 3): APPROVE — rejections 2/3 — every stated delta re-derived from the rules; every example
  path reachable with per-suggest choice and no exploration; parts 1 and 2 agree; 32 citations re-checked. Minor,
  applied before commit: the rejected step only when commit settles the suggestion as rejected (a pending suggestion
  of another kind lapses); settle also takes a request-kind record (Python and HTTP, 404/409 rows widened); the
  tutor declares no settlement deltas; the advice example uses the ">settled" id and carries the request key;
  consolidation.py:7 cited for rejected.
Step 4 committed.
Last verify (step 5): docs/adr/0001-episode-api-contract.md written from the nxl-ea template (Status: proposed,
  deciders owner + EA, Guardrail rule ARCH-DEC-01, context, decision, one-way door classification, five
  alternatives, accepted risk, revisit triggers incl. a date); README links the design and the ADR, shows neurons/
  and tests/brain/ in the layout and the 240-test count plus the brain-only test command; the design document's
  over-long prose lines were re-wrapped (formatting only, 30 changed lines). `bash .harness/dod.sh` → "DOD PASS"
  (exit 0); the one remaining >120-column non-table line is inside a JSON code block.
Reviewer (step 5): APPROVE — rejections 0/3 — ADR fields match the nxl-ea template on this machine, every rule id
  it cites exists, accuracy against the design confirmed, README counts and links verified, design-doc diff is
  wrapping only (identical word lists). Minor, applied: the ADR says "six operations plus settle" like the design;
  a sentence names what the chosen option gives up. Not applied (cosmetic): short trailing words left by the re-wrap.
Reviewer (final, full diff vs Base 6ed677b): "FINAL: APPROVE" — AC1-AC6 all met (import probe [], 47 brain tests
  green in isolation, suite "Ran 240 tests ... OK", shims only under waiter_brain, identity holds, 10 random
  citations accurate, ADR and README links); every changed file in the "May change" list plus the logged .gitignore
  deviation; simulate.py and demo.py exit 0; no whitespace errors; nothing unstaged or untracked.
Final verify: `bash .harness/dod.sh` -> "DOD PASS", exit 0.
Next action: none — task complete. Follow-up: T1 of docs/BRAIN_SERVER_DESIGN.md "Next tasks" (constraints as data),
  once the ADR has its reviewers; open a PR for this branch.
