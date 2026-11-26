# Plan: a Neurons brain for this repository's own development

1. **Tests first.**
   - What: write `tests/server/test_repo_brain.py`, covering AC1–AC5, with at least 12 tests.
     - In-process tests use `LocalBackend` and `McpServer`, as `test_mcp_waiter.py` does.
     - One test class drives the real `python -m examples.repo_brain.mcp` over stdio, across a restart.
     - One test checks `.mcp.json`, `.gitignore` and the PROTOCOL "Brain" section.
   - Files: `tests/server/test_repo_brain.py`.
   - Verify: `PYTHONPATH=.:tests python3 -m unittest server.test_repo_brain` fails with `ModuleNotFoundError: examples.repo_brain`. Reviewer checks that each AC has a test and that no assertion contradicts GOAL.

2. **The pack.**
   - What: write `examples/repo_brain/pack.json` exactly as "The pack" in GOAL describes, and add `examples/repo_brain/__init__.py`.
   - Files: `examples/repo_brain/pack.json`, `examples/repo_brain/__init__.py`.
   - Verify: `python3 -m neurons.pack check examples/repo_brain/pack.json` exits 0, and the AC1 tests pass. This confirms that `against` on a `path`/`absent` constraint passes the pack's validation with no change to `neurons/`. If it doesn't, the task is BLOCKED.

3. **Seed and MCP entry point.**
   - What: `seed.py` applies the pack to a local graph:
     - facts and synapses, then constraints through `declare_constraint`, then signals through `declare_signal`;
     - it records the pack's version on a `pack:repo` manifest neuron, does nothing when the versions match, and redeclares on a higher version;
     - it validates with `neurons.pack.validate` first.
     `mcp.py` calls `neurons.mcp.main(argv, prepare=seed, prog=...)`.
   - Files: `examples/repo_brain/seed.py`, `examples/repo_brain/mcp.py`.
   - Verify: the AC2, AC3 and AC4 tests pass, and `server.test_mcp_waiter` and `server.test_mcp` still pass.

4. **Wire it into the repository.**
   - What:
     - add the `repo-brain` entry to `.mcp.json`;
     - add `.neurons/**/brain.lock` to `.gitignore`;
     - append the "Brain" section to `.claude/harness/PROTOCOL.md`.
   - Files: `.mcp.json`, `.gitignore`, `.claude/harness/PROTOCOL.md`.
   - Verify: the AC5 wiring tests pass, and `git diff` on `PROTOCOL.md` shows only added lines.

5. **Docs.**
   - What: write `examples/repo_brain/README.md` covering what the brain holds, how to extend the pack, the limits, and the outcome rule for check suggestions. Add a short section to `README.md` and a Part 2 subsection to `docs/FUNCTIONAL-DOCUMENTATION.md`.
   - Files: `examples/repo_brain/README.md`, `README.md`, `docs/FUNCTIONAL-DOCUMENTATION.md`.
   - Verify: `bash .harness/dod.sh` is green. Reviewer checks the docs against the code: every tool name and record kind they cite exists, and the limits are stated.

6. **Final review.**
   - What: reviewer on the full diff against Base.
   - Verify: `bash .harness/dod.sh` is green and the verdict is APPROVE.
