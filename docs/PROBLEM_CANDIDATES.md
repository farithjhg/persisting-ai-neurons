# Problem candidates from the service desk data

Status: DRAFT for the owner, 2026-11-19. Written after the service desk was stopped as a
domain for the problem in `PROBLEM.md` section 1. This page asks a different question:
**what problem does this data actually show?**

Every number below is already in `VALIDATION_WORKSHEET.md`. No new query was run. The
final round's stop rule (`VALIDATION_PLAN.md` section 9) forbids adding queries to the
old question; confirming any candidate here would be a new, separate round, and the owner
decides whether to start one.

A guard against the mistake this project has made before: the candidates are ranked by
evidence and size, not by whether the existing brain could solve them. Section 4 says
where the brain fits, separately.

Population, unless stated: tickets created 2026-05-29 to 2026-10-28, solved or closed,
not merged. 63,882 tickets in five months, about 12,800 a month.

## 1. Candidates, ranked

### P1. Tickets come back, and the desk's own metrics miss half of it (strongest)

| Fact | Number | Source |
|---|---|---|
| Solved tickets that came back within 14 days (reopened, or the same requester wrote again with the same subject) | 13,332 of 63,882 (20.9%) | Q1 |
| Of those, came back as a **new ticket**, not a reopening | 6,963 (52%) | Q1: reopened-or-follow-up minus reopened, per group |
| Same, scaled to a year | about 32,000 come-backs, about 16,700 invisible to the reopen metric | Q1 |
| Rate is similar whoever closed it | agent 14.4%, people with no agent 19.8%, after an agent handover 22.1% | Q1 |
| Customer ratings that could reveal it | 11% of solved tickets are rated | first round, check 0.7 |

**The problem:** about one solved ticket in five is not actually finished, and the desk
cannot see half of those, because a customer who writes back after a ticket closes gets
a new ticket that nobody connects to the old one. The reopen rate, the usual quality
measure, reports roughly half the real figure. Ratings are too sparse to make up for it.

Who feels it: the support lead (quality and workload), and the customer who has to
explain the issue twice. Cost: each come-back is a second handling, about 2,700 a month.

What is not known: whether a same-subject follow-up always means the first answer failed
(it can be a new, related issue), and what a second handling costs in agent time.

### P2. Tickets that go through the AI agent and are handed over do worse

| Fact | Agent handed over | No agent | Source |
|---|---|---|---|
| Question tickets that came back | 24.8% (3,573 of 14,380) | 20.5% (2,189 of 10,681) | Q1 |
| Question tickets reopened | 17.6% | 9.4% | Q1 |
| Share of agent conversations that end in a handover | 93% | | first round |
| Most common reason | "incident detection" routing, 59% of conversations | | first round |

**The problem, as a hypothesis:** the AI agent's main job is routing, and tickets it
routes to people are reopened almost twice as often as tickets that reach people
directly, even among questions. That could mean context is lost at the handover, or the
customer is asked again for what they already told the bot.

Why it is only a hypothesis: the groups are not comparable. Tickets the agent hands over
may simply be harder, and 31% of no-agent tickets were solved with no human reply at all
(7,322 of 23,939; unexplained), which lowers that group's reopen rate. The data cannot
separate "the handover hurts" from "the handed-over tickets were harder".

### P3. The same customer asks the same thing again

| Fact | Number | Source |
|---|---|---|
| Question tickets sharing a subject with another ticket | 23,631 of 70,720 (33.4%) | fifth pass, first round |
| ... with another customer's ticket | 7,738 (10.9%); 9.0% without generic subjects | fifth pass; Q2 |
| ... therefore only within the same customer | about 15,900 (22.5%) | difference of the two |
| Most frequent cause tag | `cause_connaissance` (the customer's knowledge): 18,259 tickets in a year, the top cause | first round |

**The problem, as a hypothesis:** repeats inside one customer are twice as common as
repeats across customers. Each dealership keeps asking about its own setup, its own data
or its own processes, which no general article covers. The answer exists in an earlier
ticket of that customer but is not found again.

Why it is only a hypothesis: the within-customer figure comes from the first round's
unreliable assistant, includes generic subjects, and may include one incident reported
several times by the same customer rather than a question asked again later.

### P4. The desk measures itself poorly

| Fact | Source |
|---|---|
| 11% of solved tickets carry a rating; half the surveys go unanswered, a third are never sent | first round, check 0.7 |
| The AI agent's "resolved" is decided by a model grading its own conversation | `zendesk_ai_agent_summary`, `automated_resolution_reasoning` |
| `jira_issue_key` is empty on the ticket table; links exist only in a bridge table with hand-typed keys | first round |
| 31% of no-agent solved tickets have no human reply and no explanation | Q1 |

This is real, but it is a reporting problem, and it is mostly the cause of P1 being
invisible rather than a separate pain.

## 2. Which one is real

**P1 is the real problem.** It is measured on the full, properly joined data, it is
large (about 32,000 come-backs a year), it applies to people and the agent alike, and it
has a concrete mechanism (a closed ticket cannot reopen, so the customer's return is
logged as new work). P2 and P3 are plausible and worth one check each; P4 explains why
P1 has gone unnoticed.

## 3. What would confirm P1, if the owner starts a new round

1. How often a follow-up is the same issue: a person reads 50 random pairs of
   (first ticket, follow-up). If most are the same issue, P1 stands.
2. What a come-back costs: replies and handling time on follow-up tickets against first
   tickets, from fields already in the table.
3. The support lead's view: whether "first-contact resolution" or come-backs are
   tracked today, and whether anyone owns the number.

The third is a conversation, not a query, and should come first.

## 4. Where the brain fits, stated separately

- **P1** needs no learning brain. It needs the follow-up linked to the original ticket
  and counted. A standing record per answer, with evidence that it held or did not, is
  close to what the brain's outcome evidence does, but a report would solve most of it.
- **P2** is a handover design question for the AI agent's vendor configuration.
- **P3** is where a per-customer memory of earlier answers would fit: knowledge that is
  specific to one tenant and reusable within it. It is also the weakest-evidenced
  candidate. Choosing it because it suits the brain would repeat the project's earlier
  mistake; it should be confirmed first, by the same 50-pair reading as P1 restricted to
  same-customer repeats.
