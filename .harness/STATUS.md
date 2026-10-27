State: IN_PROGRESS
Step: 2/5 - Base: feat/live-brain-observability@d2fb49d
Task: Pilot replay - prove or kill the idea offline on one design partner's anonymised transcripts (MVP cut, lighter process mode).
Previous task: Evidence boundaries, COMPLETE, archived in .harness/archive/evidence-boundaries/.
Current work: step 2 - inputs and check.
Last verify (step 1): (cd tests && python -m unittest brain.test_pilot_replay) -> "ModuleNotFoundError: No module named 'examples.pilot'"; bash .harness/dod.sh -> "DOD FAIL: examples/pilot/__init__.py is missing". 31 tests after review 1. Note: dod runs unittest from tests/, so the module puts the repo root on sys.path itself (examples/ is not installed).
Last verify (plan): bash .harness/dod.sh on Base d2fb49d -> scope guard passed, then "DOD FAIL: examples/pilot/__init__.py is missing" (exit 1).
Decisions for the owner before arming (the contract assumes these defaults):
    1. Proof first, deployment later: this task is offline replay only; a live shadow pilot is the next task, and only after a PASS on real partner data.
    2. Verdict defaults: at least 150 truth-labelled would-serve answers, 95% upper bound on the wrong rate at most 2%, automatic promotions at least 50%, positive learned-share economics; PASS needs all four.
    3. Lighter process: 5 steps, reviewer blocking only on ACs, correctness, privacy and scope; style is non-blocking; no final full-suite run because the core is guarded unchanged.
    4. A real verdict needs a design partner's export; synthetic fixtures prove the tool, not the idea.
Reviewer (step 1): APPROVE - rejections 2/3 - "The step-1 tests now pin AC1 to AC4 faithfully: no transcript answers, truth labels or context in the report, every evidence and capture row via dispatch with the right role, and an INCONCLUSIVE verdict that names every unmet condition; they fail on the missing package and are ready to commit." History: review 2: the all-unmet test pinned 3 reasons where AC4 implies 4 (bound unmet with 10 labels); now asserts each reason present and at least 3. Captures counted through dispatch too; seed timing (first record time) noted. Review 1: report leak check missed answer/truth/context text; dispatch-only writes not asserted. Fixed: distinctive answer/truth/context needles; spy asserts reporter/caller/connector calls and every evidence row came through dispatch; added seed split, all-unmet-reasons, check-prints-counts tests.
Product readiness: NOT ESTABLISHED.
Next action: step 1 re-review, then step 2 (inputs and check). Gate armed by the owner (.harness/active present).
