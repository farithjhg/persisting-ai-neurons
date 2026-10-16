State: PLANNING
Step: 0/6 — Base: brain-server-task-1@8de3d596eb44c9da05e983a30e78abed4237b621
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
Next action: human approval of .harness/ (GOAL, PLAN, dod.sh), ADR-0001, the license; then step 1 — declared
  constraints and signals (tests first).
