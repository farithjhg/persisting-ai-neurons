State: COMPLETE
Step: 6/6 — Base: brain-server-task-1@8de3d596eb44c9da05e983a30e78abed4237b621
Previous task (long-term memory needs 5 distinct visits) COMPLETE; its harness files are in git history at 8de3d59.
  PR #4 (brain-server-task-1 -> main) is open.
Task type: feature. Re-planned on the human's direction ("let's build the brain as a library that could be installed
  in any project from GitHub"): the brain as a pip-installable library (`pip install "neurons @
  git+https://github.com/farithjhg/persisting-ai-neurons@v0.1.0"`) carrying the first usable slice of the episode API,
  in-process (T1/T3 subset). The HTTP mapping (T8) moved out of scope: the next task, a thin wrapper over the library
  for non-Python clients (the ai-waiter-pro backend is Node.js). The first version of this plan (commit 26ae3ac)
  included HTTP and was never approved.
Already true at Base: pyproject.toml builds a wheel holding only neurons/ with no dependencies, and it imports from a
  fresh venv outside the repository; missing: __version__, the episode API, the library's README, a license.
Needs the human's word on approval: (1) ADR-0001 acceptance with a library-first amendment (dod.sh requires
  "Status: accepted"); (2) a license for the library (or none); (3) whether the GitHub repository is private (pip
  then needs a token or SSH; the README will say how).
Last verify (step 0): `bash .harness/dod.sh` FAILS as expected: "DOD FAIL: import: ModuleNotFoundError("No module
  named 'neurons.episodes'")". The packaging probe, dry-run against the Base package installed in a fresh venv,
  reports exactly the gaps: "neurons.__version__ None", "`from neurons import EpisodeBrain` fails" (and the other
  five names), "neurons/README.md doesn't exist"; no runtime dependencies and a wheel holding only neurons/ already
  pass. All three embedded probe blocks compile. Suite at Base: "Ran 307 tests ... OK".
Approval (2026-10-16): the human ran .claude/harness/approve.sh on their local checkout (the gate is armed there, not
  in this cloud session, where the protocol is followed manually) and said: "I accept ADR-0001, repo is private for
  now". License: none for now (no LICENSE file; the README says the package is private). Private repository: the
  README explains installing with a token or SSH.
Pending scope question (2026-10-16): the human asked for a mechanism to start the brain from a business definition
  (the restaurant and its menu). That is new scope; per the protocol it is not added silently. A proposal was given:
  fold it in as a new step (GOAL, PLAN and dod.sh change, so approve.sh must be re-run) or plan it as the next task.
  Step 1 waits for the answer.
Scope answers (2026-10-16): the business definition ("brain setup") is NOT folded into this task; the human chose to
  finish the brain server first and asked for the platform vision to be written down before step 1, as its own
  documentation-only change outside this task's GOAL ("option b, write docs/PLATFORM.md first"). docs/PLATFORM.md and a
  README link were reviewed separately: round 1 REJECT (popularity claim, library/HTTP claimed as built, ADR wording,
  hosting source), round 2 "DOC: APPROVE" with five minors, all applied. They will show in this task's diff vs Base and
  are not part of its acceptance criteria.
Prior art (2026-10-16): on the human's "go", docs/PLATFORM.md gained a "Prior art and positioning" section from the
  agent-memory survey the human shared (MCP server instead of a generic adapter, non-goals, roadmap items 2-6 updated).
  Documentation only, outside this task's GOAL. Reviewer: round 1 REJECT (procedure-format non-goal contradicted the
  task flow, uniqueness claim too strong, Cognee claims beyond the report), round 2 "DOC: APPROVE" with seven minors,
  all applied.
Last verify (step 1): tests/brain/test_episodes.py first failed on import ("No module named 'neurons.episodes'"),
  then against stubs raising NotImplementedError: "Ran 16 tests ... FAILED (errors=30)" (subtests counted). After the
  code: "Ran 16 tests ... OK"; full suite "Ran 323 tests in 14.137s OK".
Reviewer (step 1): APPROVE (rejections 0/3) with eight minors; applied before commit: the id is the neuron id
  (prefix added only when missing, as dod.sh passes "constraint:allergens"), non-finite deltas refused, a declaration
  never lands on another kind of neuron, look-alike domain neurons ignored, non-list paths raise ValueError, positive
  controls beside the negative tests. The new tests fail against the approved version ("FAILED (failures=14,
  errors=3)") and pass after: "Ran 19 tests ... OK"; full suite "Ran 326 tests ... OK". Left for step 5: the README
  states that accepted/rejected signals take no src and that constraints/signals/violations are internal.
Reviewer (step 1, re-check of the minors): APPROVE; its one minor (signal ids "signal:" and None untested) applied
  in a follow-up commit.
Last verify (step 2): 37 new tests in tests/brain/test_episodes.py first failed against an EpisodeBrain stub
  ("Ran 55 tests ... FAILED (errors=38)", the 19 step-1 tests passing); after the code "Ran 56 tests ... OK" (one more
  added for the counter neuron guard); full suite "Ran 363 tests ... OK". dod.sh: AC1 clean; it fails only on
  close_episode ("AC2/AC4 probe crashed: ... no attribute 'close_episode'"), steps 3-4.
Design notes (step 2): an episode is one EPISODIC neuron (records, suggestions, commitments and idempotency keys in its
  props), each operation one logged write; ids come from an EPISODIC counter neuron `episodes:counter` and skip ids
  already taken; learned = sum over distinct (source, relation) pairs of the declared signals; ties keep the
  candidates' order; a suggest with no candidate left still lapses the pending suggestion.
Reviewer (step 2): APPROVE (rejections 0/3) with four minors: JSON-safety checked before any write, keys per operation
  (follow-up commit); close_episode replays its key before the closed check (step 3); quadratic log growth (step 4 note).
Step 2 follow-up (in the step 3 diff): context and record data must be JSON-storable, checked before the counter
  write; an idempotency key belongs to one operation (stored as {op, result}; reusing it for another raises
  ValueError). The new tests fail against the step 2 commit ("FAILED (failures=8)" with subtests) and pass after.
Last verify (step 3): 12 close/learning tests first failed ("FAILED (errors=15)", no close_episode); after the code
  one failed on my own arithmetic in the test (which materials job 1-3 turn down; corrected to what the scores give,
  the asserted pine evidence {"+": 3} unchanged); then "Ran 376 tests ... OK". dod.sh: AC1 and AC2 clean; it fails
  only on the snapshot format ("the snapshot's format is None, not 1"), step 4.
Design notes (step 3): close replays its key, then a same-outcome close, before the closed check; the close is
  written first with the plan it will learn, the reinforcements follow (a crash between loses that learning, never
  doubles it); each (signal, src, dst) teaches once per episode.
Reviewer (step 3): APPROVE (rejections 0/3) with five minors: plan entries with a missing endpoint and one episode
  teaching a synapse both ways (fixed in a follow-up commit); for the step 5 README: close is at-most-once (a crash
  between the close write and the reinforcements loses that learning), and a key retried on a closed episode raises
  EpisodeClosed rather than replaying (except close's own).
Step 3 follow-up (in the step 4 diff): a plan entry whose src or dst no longer exists is dropped before the close
  write, so `learned` is exactly what is applied; when one episode settles a (for, item) pair both ways, its last
  settled suggestion decides; withdraw's long line split. Both new tests fail against the step 3 commit
  ("FAILED (failures=1, errors=1)") and pass after.
Last verify (step 4): the snapshot-format tests (tests/brain/test_store.py SnapshotFormatTest) first failed
  ("FAILED (failures=5, errors=1)"). The four episode restart tests (EpisodesSurviveRestartsTest) passed on first
  run: steps 2-3 already keep episodes, keys and the counter in logged neuron props, so step 4 only pins that down;
  they were not seen failing. After the format code: "Ran 385 tests ... OK". dod.sh: AC1, AC2 and AC4 clean; it fails
  only on packaging (no exports, no neurons/README.md), step 5.
Reviewer (step 4): APPROVE (rejections 0/3). The restart tests not seen failing were accepted: mutants in a scratch
  copy (keys kept in memory, an unpersisted counter, a counter restarting at 1, the format check disabled or loosened)
  each fail them. Three minors, applied in the step 5 diff: pin that a refused snapshot closes the log, name the
  one-unsettled-suggestion invariant behind "the last settled decides", tidy the test module layout.
Last verify (step 5): tests/brain/test_packaging.py (a fresh venv builds the wheel from a copy of the sources, as
  pip install git+https builds it, installs it with --no-index, and runs the README's python blocks from a directory
  outside the repository) first failed: "FAILED (failures=1, errors=2)" (no neurons/README.md, so no long
  description and no examples). Its version and export tests passed on that first run, because __version__ and the
  exports were added just before the test was written; dod.sh saw both missing at steps 0-4 ("neurons.__version__
  None", "`from neurons import EpisodeBrain` fails"). The host's Debian setuptools can't build offline
  (install_layout), so the test builds with isolation like dod.sh and skips, saying why, only without network.
  After README and CHANGELOG: "Ran 5 tests ... OK"; full suite "Ran 390 tests ... OK"; dod.sh fails only on
  "ADR-0001 isn't accepted" (step 6).
Reviewer (step 5): APPROVE (rejections 0/3) with six minors, applied in the step 6 diff: the skip needs a connection
  error, the token recipe (a PAT secret, no token left in ~/.gitconfig or an image layer), closing a brain documented,
  "string values" are masked, the CHANGELOG names neurons/README.md, blank lines in test_episodes.py.
Last verify (step 6): dod.sh failed first on "DOD FAIL: ADR-0001 isn't accepted" (after steps 1-5); after the ADR's
  status (accepted on the human's word, 2026-10-16: "I accept ADR-0001"), its library-first amendment, the design's
  "Built so far" and the README link: "DOD PASS"; full suite "Ran 390 tests ... OK".
Reviewer (step 6): APPROVE (rejections 0/3) with four minors (ADR wording on what the human accepted, the exact
  error mapping, the suggestion id format, a stale "T8 waits for the ADR"), applied in a follow-up commit.
Step 6 follow-up (staged for the final review): the ADR no longer says the amendment was accepted with the record
  (it records the approved plan's direction; the owner confirms its text in the PR review), the error mapping follows
  the design's table and leaves the ValueError split to T8, ids written <episode>:s<nnn>, the stale "T8 waits for
  the ADR" reworded.
Final review (full diff vs Base 8de3d59): "VERDICT: APPROVE". AC1-AC5 met; nothing from Base weakened (one import
  line in tests/brain/test_store.py re-added with EventLog); the waiter untouched; stdlib only; "Ran 390 tests ... OK",
  brain-only "Ran 162 tests ... OK"; dod.sh "DOD PASS". Its minors applied before this commit: the README says ids
  stay unique only while the episodes:counter neuron is kept; the top-level README says the amendment awaits the
  owner's PR review; blank lines. Left as is: the ADR's Deciders line still names the EA (the Approved line says no
  EA sign-off is recorded).
Last verify (final): `bash .harness/dod.sh` -> "DOD PASS".
Next action: none in this task. For the human: review the PR, including the ADR amendment's text; tag v0.1.0 after
  it merges. Next task: the HTTP wrapper over the library (T8).
