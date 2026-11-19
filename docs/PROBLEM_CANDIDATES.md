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

**Superseded by section 5.2: P1 was dropped on 2026-11-19.** Original text: **P1 is the real problem.** It is measured on the full, properly joined data, it is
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

The third is a conversation, not a query, and should come first. Steps 1 and 2 are now a
fixed query round, section 5.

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

## 5. P1 round: real number or smoke? (FIXED by the owner on 2026-11-19, before any query was run)

Why: P1's headline (20.9 percent came back, half as new tickets) rests on a crude match,
same requester email plus same subject within 14 days. Only blank subjects were removed.
Four things could inflate it: generic or template subjects, shared mailboxes, same-day
duplicates, and no pair has ever been read. The reopen rate (about 10 percent) is a
Zendesk field and is not in doubt. This round tests the other half.

Queries: `docs/queries/p1_round.sql`, R0 to R5. Counts only, except R4, whose ticket ids
stay with the owner; only the tally comes back.

Definitions, fixed now:

| Term | Meaning |
|---|---|
| matched | the old Q1 follow-up |
| generic | subject under 5 characters, or used by 20 or more distinct requesters |
| shared | requester email with 60 or more tickets since 2026-05-29, or a role address (support@, info@, contact@, sav@ and similar) |
| duplicate | next ticket created less than 24 hours after the first |
| clean | matched, and not generic, not shared, not duplicate |
| came back (clean) | reopened, or a clean follow-up |
| invisible | a clean follow-up on a ticket that was not reopened |

Rules, fixed before any result is seen:

| Rule | Query | Pass line | If it fails |
|---|---|---|---|
| P1-A. Come-backs are more than the reopen rate | R3, row `all` | came back (clean) at least 15 percent of tickets | P1 reduces to the reopen rate, which the desk already sees: **P1 dropped** |
| P1-B. A real share is invisible | R3, row `all` | invisible at least 33 percent of came back (clean) | The come-backs are mostly reopenings: **the "invisible" claim is dropped**, P1 becomes an ordinary reopen-rate question |
| P1-C. A follow-up is usually the same issue | R4, 50 pairs read by the owner | 30 or more of 50 are "same" | 20 or fewer: **smoke, P1 dropped**. 21 to 29: **not shown**, recorded as such; no second sample |
| S1, S2. Explain, do not decide | R1, R2 | | Generic or shared at 50 percent or more of matched says the old 20.9 percent was mostly smoke |
| R0. Information | R0 | | If Zendesk has a column linking a follow-up to its source ticket, P1-B is re-measured against it before anything is said about invisibility |
| R5. Information | R5 | | Replies on follow-ups give a first cost figure; no rule |

Outcome:

- P1-A, P1-B and P1-C all pass: P1 is a measured problem on the data side. It becomes a
  real problem only after the support lead conversation (section 3, item 3) shows that
  nobody already tracks and owns this number.
- Any of P1-A, P1-B or P1-C fails: recorded as above, and P1 is closed or narrowed.

Stop rule, as in the final round: one run. After results are seen, no query is added and
no threshold is changed. Only a failing column name or type may be fixed, with the error
text recorded.

### 5.1 Results

**R0, 2026-11-19.** The ticket table has no column linking a follow-up to the ticket it
came from. Of the matching names, only `via_channel` concerns the source, and it names the
channel, not a ticket. So P1-B is measured as written, with no re-measurement. Limit: this
shows the link is missing from the warehouse table. It does not show the link is missing
from Zendesk itself, which can record a follow-up's source ticket. Whether the desk sees
it there is a question for the support lead. R0 also lists `solved_at` and full-resolution
times. Under the stop rule they are not added to R5.

**R1, 2026-11-19.** 7,440 matched follow-ups (the old Q1 definition).

| Of the matched | Count | Share |
|---|---|---|
| Generic subject (under 5 characters, or 20 or more requesters) | 369 | 5.0% |
| ... of which under 5 characters | 49 | 0.7% |
| Subject used by 5 or more requesters | 975 | 13.1% |
| Next ticket within 24 hours (duplicate) | 3,496 | 47.0% |
| Next ticket within 1 hour | 1,275 | 17.1% |

S1 (generic at least 50 percent): no. Generic subjects are not what inflates the old
figure. Same-day repeats are: nearly half of the matches are a second ticket within
24 hours, and one in six within an hour. They are excluded from "clean" by the fixed
definition. Some may be fast genuine come-backs (a ticket solved in hours, the customer
writes again the same day). The definition is not changed; R4 reads only clean pairs.

**R2, 2026-11-19.** 7,440 matched follow-ups from 1,845 of 18,438 requesters (10 percent
of requesters ever have one).

| Of the matched | Count | Share |
|---|---|---|
| From requesters with 20 or more tickets | 4,764 | 64.0% |
| From requesters with 60 or more tickets | 3,470 | 46.6% |
| From requesters with 150 or more tickets | 2,786 | 37.4% |
| From role addresses | 481 | 6.5% |
| Shared (60 or more tickets, or a role address) | 3,838 | 51.6% |
| From the top 1 percent of requesters with a match (18 addresses) | 3,195 | 42.9% |

S2 (shared at least 50 percent): yes, narrowly. About 18 addresses produce 43 percent of
the old figure. What they are (automated senders, a dealership's central mailbox, or
very busy individuals) is not known from counts; the fixed definition excludes them
either way. R1 and R2 overlap (heavy senders likely also send same-day repeats), so the
clean count is not their difference: R3 gives it.

**R3, 2026-11-19.** The clean rerun of Q1. The population is 63,908 tickets, 26 more
than Q1's 63,882 (the table was refreshed in between).

| Who | Tickets | Reopened | Came back (old Q1) | Clean follow-ups | Came back (clean) | Invisible (clean) |
|---|---|---|---|---|---|---|
| Agent resolved | 3,044 | 13 (0.4%) | 439 (14.4%) | 203 | 215 (7.1%) | 202 |
| Agent handed over | 36,923 | 4,420 (12.0%) | 8,148 (22.1%) | 1,329 | 5,521 (15.0%) | 1,101 |
| No agent | 23,941 | 1,938 (8.1%) | 4,749 (19.8%) | 631 | 2,529 (10.6%) | 591 |
| **All** | **63,908** | **6,371 (10.0%)** | **13,336 (20.9%)** | **2,163** | **8,265 (12.9%)** | **1,894** |

Within 7 days instead of 14: 7,539 (11.8%).

- **P1-A (came back, clean, at least 15 percent): 12.9 percent. FAILS.**
- **P1-B (invisible at least 33 percent of came back, clean): 1,894 of 8,265, 22.9
  percent. FAILS.**
- Only 2,163 of the 7,440 old matches (29 percent) survive the filters.

### 5.2 Outcome

**P1 is dropped, as section 5 fixed it.** The old 20.9 percent was mostly same-day
repeats and a few very heavy senders. What is left is the reopen rate, about 10 percent,
which the desk already sees, plus about 3 percent of tickets (about 380 a month) that
come back as a new ticket the reporting tables do not link. That is real but small, and
it is not "half the come-backs are invisible".

R4 (the 50-pair reading) is not run: P1 has already failed two of its three rules, and
reading pairs cannot change the outcome. R5 is information only and is not needed.

Seen in passing, not a finding: the handed-over group still comes back more than the
no-agent group on the clean measure (15.0 against 10.6 percent). That is P2, whose groups
are not comparable (section 1), and it was not tested by this round.

**R5, 2026-11-19 (information, run by the owner after the outcome).** Human replies on
the follow-up ticket of the 2,163 clean pairs: 2,662 in total, 2.6 percent of the 100,979
replies on all tickets. A follow-up averages 1.23 replies, its first ticket 1.24, and all
tickets 1.58. Clean come-backs are lighter than an average ticket. This supports the
outcome: the cost of what is left of P1 is small.
