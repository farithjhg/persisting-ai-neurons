# Plan: pilot replay

Base: feat/live-brain-observability@d2fb49d. Five steps.

## Process: lighter mode, as the owner asked

- Five steps, not seven. No change to `neurons/` policy or transports, so there are no compatibility suites, and the
  dod guards the core unchanged instead.
- There is still a reviewer after each step, as the protocol requires. Blocking: an AC not met, a correctness bug, a
  privacy leak (transcript content in output), or a scope breach. Wording, style and nice-to-have tests are
  recommendations, recorded in STATUS and not rejections.
- STATUS stays short. Each step gets the last three lines of its verify output, plus the reviewer verdict.
- No full-suite discovery at the end. dod.sh plus the final reviewer on the full diff decide COMPLETE.

## Steps

1. Tests first (red).
   - What: write `tests/brain/test_pilot_replay.py` against the GOAL's contract. It needs at least 15 tests covering
     AC1 to AC4 and the AC2 privacy rule. Tiny in-test fixtures are built inline.
   - Files: `tests/brain/test_pilot_replay.py`.
   - Verify: the module fails because `examples.pilot` is missing. Paste the failure into STATUS. Then run
     `bash .harness/dod.sh` and confirm it still fails on the missing package.

2. Input contract and `check`.
   - What: `examples/pilot/inputs.py` loads and validates the catalogue and transcripts, with line-numbered,
     content-free errors and personal-data rejection in subject and id. `examples/pilot/replay.py` gets the CLI with
     `check`.
   - Files: `examples/pilot/__init__.py`, `inputs.py`, `replay.py`.
   - Verify: the AC1 tests pass, and the AC1 tests fail against a stub that echoes the line content (mutant in a
     scratch copy).

3. Shadow replay, proof report and verdict.
   - What: the replay loop (graph clock per record, `dispatch` with roles, shadow attribution, E2 from the source
     export when the claim's `next` asks), the metrics, the Clopper-Pearson bound, K2 inputs, the verdict, and the
     JSON and Markdown writers.
   - Files: `examples/pilot/replay.py`, `examples/pilot/report.py`.
   - Verify: all AC2 to AC4 tests pass. Mutants in scratch copies must be killed:
     - E4 attributed when the answers differ
     - verified weight sent through `caller`
     - PASS when labels are below `min_labelled`
     - high-risk basis check removed

4. Synthetic fixtures and docs.
   - What: `examples/pilot/fixtures.py` deterministically writes clean, wrong-source, tiny and no-economics fixtures
     from `examples/baas_trial/world.py` into a given directory. The fixtures are generated, not committed. Also
     write `examples/pilot/README.md`, the implementation-status entry and revision row in the design doc, and the
     CHANGELOG line. A synthetic run's report goes in `examples/pilot/results/`, labelled synthetic.
   - Files: `examples/pilot/fixtures.py`, `README.md`, `results/`, `docs/BRAIN_AS_A_SERVICE.md`,
     `neurons/CHANGELOG.md`.
   - Verify: `bash .harness/dod.sh` reports DOD PASS.

5. Final review.
   - What: run the reviewer subagent on the full diff against Base.
   - Verify: dod green, and the reviewer's APPROVE quoted in STATUS.
