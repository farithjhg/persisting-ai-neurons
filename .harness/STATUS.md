State: BLOCKED: dod.sh checks 1 and 5 and GOAL.md AC1 use `python3 -I -c`, which implies -P and drops the checkout from sys.path; they cannot pass from a plain checkout (check 5 not even with the package installed, since pyproject may not package waiter_brain). Fix needed in two frozen files, see below.
Step: 0/6 — Base: claude/brave-newton-qo4xj9@6ed677b894ac238a9ef639f83207ede9f2966bac
Task type: feature. MVP task A of docs/MVP_PLAN.md (plan page: https://claude.ai/artifact/Ec2ipB9M8MjfWDEzR6vQfk).
Previous task (brain independence review) COMPLETE; its harness files are in git history at 15c2a2b.
Baseline: .harness/expected_demo_learned.txt holds the learned synapses demo.py prints at Base (deterministic
  across two runs; the fact-node count is not frozen because version 4 adds the protection neuron).
Last verify (step 0): bash .harness/dod.sh -> "DOD FAIL: importing neurons failed: ... ModuleNotFoundError: No module
  named 'neurons'" (exit 1). Probe sanity: on today's code Waiter(Graph()) refuses the brownie suggestion, the brownie
  order and keeps the late-allergy cancellation (suggest/act/recheck all False), so the dod probe can only pass once the
  three moments really go through a removable brain constraint.
Approval: the human answered "Go" in chat; the gate is NOT armed (no .harness/active), as in the previous task. The
  protocol is followed manually: reviewer after each step, commit only after APPROVE, COMPLETE only with dod.sh green
  and a final APPROVE.
Step: 1/6 committed.
Last verify (step 1): before: `python3 -m unittest discover -s tests/brain -t tests` -> "ModuleNotFoundError: No module
  named 'neurons'" (4 modules error on import). Fake-domain check (dod grep) clean. Smoke test of the tests themselves
  through a throwaway `neurons` -> waiter_brain symlink on PYTHONPATH (scratchpad, deleted after): 40 tests, 38 pass,
  2 fail as expected: test_protection_is_read_from_the_graph (step 3) and test_import_loads_no_use_case (the shim loads
  the waiter, and -I ignores PYTHONPATH). .gitignore: `brain/` anchored to `/brain/`, it was ignoring tests/brain.
Reviewer (step 1): APPROVE — rejections 0/3 — 40 tests, not stubs; through the shim 38/40 pass and exactly the 2
  expected fail; protection test is dynamic (raise while linked, allow after unlinking, allow once the protection
  neuron is deleted); fake-domain grep clean; required dod names present; scope clean; pinned files byte-identical.
  Minor, carried: (1) `python3 -I` implies -P on 3.11+, so `python3 -I -c "import neurons"` only works with the package
  installed; dod.sh check 1 and tests/brain/test_import.py:17 share it (see BLOCKED). (2) test_import.py MODULES should
  grow to neurons.brain, neurons.constraints, neurons.suggest when steps 3-4 land. (3) tests/brain/test_privacy.py
  carries a subset of the masking cases; the rest stay covered via the re-export. (4) test_every_event_is_persisted_
  before_being_applied checks presence on disk, not ordering, same as the existing test it mirrors.
Step 1 committed.
BLOCKED detail (human decision needed, two frozen files):
  - .harness/dod.sh check 1: `python3 -I -c "..."` -> `python3 -E -s -c "..."` (still ignores PYTHONPATH and the user
    site, but keeps the checkout on sys.path). Check 5's probe: same substitution. Check 4 is fine as it is (unittest
    discover puts top_level_dir on sys.path itself).
  - .harness/GOAL.md AC1: the same substitution in the quoted command.
  - tests/brain/test_import.py:17 will follow whatever the human chooses (`-E -s`, or keep `-I` and add an editable
    install to the verify). Not changed until then.
  Verified: `python3 -I -c "import waiter_brain"` from the repo root fails today with ModuleNotFoundError; without -I
  it imports.
Next action: human edits dod.sh and GOAL.md as above (or tells me to), then "go": step 2 (the neurons package).
