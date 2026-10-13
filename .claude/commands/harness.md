---
description: Start a harnessed task — goal, plan, Definition-of-Done script, then stop for approval
argument-hint: <goal in one sentence>
---
Start a harnessed task for: $ARGUMENTS

Follow .claude/harness/PROTOCOL.md, Phase 1 only.
- If .harness/STATUS.md exists and State is not COMPLETE: stop and ask me instead.
- mkdir -p .harness. Write GOAL.md, PLAN.md, dod.sh (chmod +x), STATUS.md.
- Run .harness/dod.sh once and show that it FAILS. If it passes now, it tests nothing — fix it.
- Stop. Tell me: "Review .harness/, then run: ! .claude/harness/approve.sh"
