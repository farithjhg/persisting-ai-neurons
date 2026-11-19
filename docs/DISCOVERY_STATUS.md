# Discovery status and handoff

Updated 2026-11-19. Read this first in any new session.

## Where we are

**Discovery is closed and the service desk domain is stopped.** The owner confirmed on
2026-11-19 the outcome of the final round under the fixed rules: stop in this domain
(`PROBLEM.md` section 15). No code change to the brain has been approved.

| Document | What it holds |
|---|---|
| `docs/PROBLEM.md` | The accepted problem statement (section 1), the first verdict (section 14) and the final round and decision (section 15). |
| `docs/PROJECT_CHALLENGE.md` | The review of the current implementation and the defects found in the consult path. |
| `docs/VALIDATION_PLAN.md` | How the data tested the statement. Sections 6 and 9 hold the decision rules, fixed before any result. |
| `docs/VALIDATION_WORKSHEET.md` | Every count received, pass by pass. Section 7 is the final round, run as SQL in Athena. |
| `docs/queries/final_round.sql` | The Athena queries Q0 to Q4 (database `nxl_zendesk_gold_dev`). |

## Decisions the owner has made

1. Section 1 of `PROBLEM.md` is the problem the project exists to solve. Cost reduction
   and "general learning brain" are secondary or retired.
2. The service desk (Zendesk tickets and the AI agent's records) was the first domain.
3. The data was used to test the statement before any solution.
4. The decision rules were fixed before results and were not changed.
5. 2026-11-19: the outcome "stop in this domain" is confirmed. No more queries on this
   data; part B is not started on it.

## What the data showed

- The AI agent's "resolved" is not less reliable than a person's "solved": 14.4 percent
  of its resolved tickets came back against 19.8 percent of tickets it never touched.
- Specific questions repeat across customers on 9.0 percent of question tickets, below
  the 10 percent bar.
- Where the agent found no article, only 471 tickets in five months were answered by a
  person, held, and repeat across customers: below the 500 bar, and spread over 312
  subjects.
- Unplanned finding: about one ticket in five comes back whoever closed it, and nothing
  records that. A closure-quality problem, not a reuse problem.

## The open decision

Choose another domain for the problem statement, or close this line of work. Not yet
taken. If another domain is chosen, the criteria in this conversation's notes still apply:
most questions costly when wrong, a versioned source of truth, repetition, observable
outcomes, an accountable owner with a budget, and real traffic available.

## Cautions

- No ticket data belongs in this repository: counts and rates only.
- The untracked files in the repository root (`consult_token.txt`,
  `nano_brain_token.txt`, `metrics_auth.txt` and diagnostics) predate this work, may
  contain secrets, and were left out of every commit.
