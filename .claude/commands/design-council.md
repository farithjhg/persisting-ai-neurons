---
description: Run the Brain-as-a-Service design council - analyst, challenger, judge - and revise the design until the judge accepts or stops it
argument-hint: [max rounds, default 5]
---
Run the design council on docs/BRAIN_AS_A_SERVICE.md. Maximum rounds: ${ARGUMENTS:-5}.

Each round:
1. Invoke the `design-analyst` subagent. Pass it the round number.
2. Invoke the `design-challenger` subagent. Pass it the round number and the full analyst report.
3. Invoke the `design-judge` subagent. Pass it the round number and both full reports.
4. Append the round to docs/BRAIN_AS_A_SERVICE_COUNCIL.md: the three reports verbatim (or faithfully condensed when
   very long, keeping every id, ruling and verdict), and the judge's verdict.
5. Act on the verdict:
   - STOP: do not revise further. Mark the design Status as STOPPED with the judge's reasoning, and report to the owner.
   - ACCEPT: mark the design Status as ACCEPTED (ready to plan phase 1, not proven), and report to the owner.
   - ITERATE: revise docs/BRAIN_AS_A_SERVICE.md to address every required revision. Never weaken the kill criteria
     or delete a sustained challenge to make it pass. Answer with evidence, a design change, or an explicit labelled
     assumption plus the experiment that would test it. Add a revision-log row listing the challenge ids addressed.
     Then start the next round.
6. Owner decisions (D1..D6) are recorded, never decided by the council.
7. If the maximum rounds are reached without STOP or ACCEPT, stop and report the remaining blocking issues to the owner.

The author (you) never acts as judge. Only the judge's verdict changes the design Status.
