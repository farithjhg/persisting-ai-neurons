# Discovery status and handoff

Updated 2026-11-20. Read this first in any new session.

## Where we are

**Discovery is closed and the service desk line of work is closed.** The owner confirmed on
2026-11-19 the outcome of the final round under the fixed rules: stop in this domain
(`PROBLEM.md` section 15). A follow-up round on the strongest other problem the data
suggested (P1, tickets that come back) dropped it the same day, and the owner closed the
line of work there (`PROBLEM_CANDIDATES.md` section 5). No code change to the brain has
been approved.

| Document | What it holds |
|---|---|
| `docs/PROBLEM.md` | The accepted problem statement (section 1), the first verdict (section 14) and the final round and decision (section 15). |
| `docs/PROJECT_CHALLENGE.md` | The review of the current implementation and the defects found in the consult path. |
| `docs/VALIDATION_PLAN.md` | How the data tested the statement. Sections 6 and 9 hold the decision rules, fixed before any result. |
| `docs/VALIDATION_WORKSHEET.md` | Every count received, pass by pass. Section 7 is the final round, run as SQL in Athena. |
| `docs/queries/final_round.sql` | The Athena queries Q0 to Q4 (database `nxl_zendesk_gold_dev`). |
| `docs/PROBLEM_CANDIDATES.md` | Other problems the data suggested (P1 to P4), and the P1 round with its fixed rules and results (section 5). |
| `docs/queries/p1_round.sql` | The Athena queries R0 to R5 of the P1 round. |

## Decisions the owner has made

1. Section 1 of `PROBLEM.md` is the problem the project exists to solve. Cost reduction
   and "general learning brain" are secondary or retired.
2. The service desk (Zendesk tickets and the AI agent's records) was the first domain.
3. The data was used to test the statement before any solution.
4. The decision rules were fixed before results and were not changed.
5. 2026-11-19: the outcome "stop in this domain" is confirmed. No more queries on this
   data; part B is not started on it.
6. 2026-11-19: P1 was tested under rules fixed before the run and dropped. The owner
   closed the service desk line of work.
7. 2026-11-20: the owner stopped the project as a product.

## What the data showed

- The AI agent's "resolved" is not less reliable than a person's "solved": 14.4 percent
  of its resolved tickets came back against 19.8 percent of tickets it never touched.
- Specific questions repeat across customers on 9.0 percent of question tickets, below
  the 10 percent bar.
- Where the agent found no article, only 471 tickets in five months were answered by a
  person, held, and repeat across customers: below the 500 bar, and spread over 312
  subjects.
- "One ticket in five comes back" (20.9 percent) was mostly smoke: same-day repeats and
  about 18 very heavy senders. With them removed, 12.9 percent come back, mostly as
  reopenings the desk already sees; about 3 percent come back as an unlinked new ticket,
  and those take 2.6 percent of human replies.
- Lesson for the next domain: a crude match (same sender, same subject) inflated a
  figure by a factor of about two. Filter duplicates and heavy senders before believing
  a rate, and fix the pass lines before looking.

## Open decisions

None. On 2026-11-20 the owner stopped the project as a product: the service desk data did
not show a need for Brain as a Service, and no other domain or interview round will be
run. Any further work in this repository is personal or engineering work unless the
owner reopens the product question. If another domain is chosen, the criteria in this conversation's notes still apply:
most questions costly when wrong, a versioned source of truth, repetition, observable
outcomes, an accountable owner with a budget, and real traffic available.

## Cautions

- No ticket data belongs in this repository: counts and rates only.
- The untracked files in the repository root (`consult_token.txt`,
  `nano_brain_token.txt`, `metrics_auth.txt` and diagnostics) predate this work, may
  contain secrets, and were left out of every commit.
