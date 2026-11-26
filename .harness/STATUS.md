State: PLANNING
Step: 0/6 - Base: claude/great-bohr-1cwzzj@eaf438e
Task: a Neurons brain for this repository's own development (dogfooding). Claude Code gets a generic, pack-seeded brain over MCP whose constraints guard task scope and the human-only gate files, and whose episodes learn which checks catch problems in which area.
Previous task: outcome evidence on learned answers, COMPLETE, archived in .harness/archive/outcome-evidence/.
Decisions for the owner before arming (the contract assumes these defaults):
    1. PROTOCOL.md is in scope. The task appends a "Brain" section, which changes how every later harness task runs. Existing lines are not touched.
    2. No admin tools. The repo-brain MCP server runs without --enable-admin, so the agent can record, suggest, commit and close, but can't declare or delete facts or rules. Changing the invariants means editing pack.json, which a human reviews.
    3. Outcome rule for check suggestions (what the brain learns from):
       - accepted: the suggested check ran during the task and was red at least once, so it caught something (a verify-first failure or a regression);
       - rejected: the reviewer REJECTed a step for a defect in that area while the check was green, so it missed it;
       - lapsed: otherwise, which teaches nothing.
       These are real outcomes, not a score the agent gives itself.
    4. Brain location: ./.neurons/repo-brain/. Cloud containers are ephemeral, so the brain only survives across sessions if its events.jsonl and snapshot.json are committed. This task commits no brain data; deciding to track it is left to the first task that uses the brain.
    5. Enforcement is advisory in this task. An agent that edits a file without calling brain_commit is not stopped. A PreToolUse hook that blocks it is a separate, later task.
    6. Pack loading is local. seed.py applies the pack in-process through declare_constraint and declare_signal, after neurons.pack.validate, because neurons.pack.load needs a running HTTP server. neurons/ is not changed. If the pack can't be expressed with the current engine, the task is BLOCKED.
Last verify (plan): bash .harness/dod.sh on Base eaf438e -> "DOD FAIL: examples/repo_brain/__init__.py is missing" (exit 1). Scope guard passed first. The embedded probe compiles (py_compile) and bash -n passes. server.test_mcp_waiter + server.test_mcp pass on Base.
Next action: owner reviews .harness/ and arms the gate.
