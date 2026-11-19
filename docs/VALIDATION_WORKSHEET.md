# Validation worksheet: part A

Companion to `docs/VALIDATION_PLAN.md`. It lists what to build in QuickSight and has a
results table to fill in. Only counts go in this file: no ticket, name or organisation.

Datasets: `gold_support_zendesk_ticket_summary` (tickets) and
`gold_support_zendesk_ai_agent_summary` (conversations).

## 0. Checks (answered 2026-11-11, from the QuickSight assistant's report)

| # | Check | Answer | How solid |
|---|---|---|---|
| 0.1 | `platform_conversation_id` is the Zendesk `ticket_id` | Taken as yes. | Weak: same number range, and 5 of 5 spot-checked ids found. No join was run. The join in section 2 is the real test: report the match rate. |
| 0.2 | Conversations per ticket | 48,623 non-test conversations over 48,609 ids; 14 ids have two. | Solid. Treat as one to one; take the maximum of the flags for the 14. |
| 0.3 | Distinct tags | 875. | The counts returned were per snapshot row, not per ticket. See the snapshot rule below. |
| 0.4 | "Cause was knowledge" tags | `cause_connaissance`, 41,612 tickets, the most common of 49 `cause_` tags. Prefixed variants exist (`ib_`, `ch_`, `de_`, `bl_`) but their list did not come back. | Incomplete. Need every tag containing `cause_`, with ticket counts. |
| 0.5 | First non-test conversation | 2026-05-29. | Solid. |
| 0.6 | Does `replies` count the AI agent | No: 5 agent-resolved tickets with 1 to 3 bot messages all show 0 replies. | Reasonable. It means `replies > 0` on an agent-resolved ticket is a person stepping in. |
| 0.7 | Rating coverage among solved tickets | 59,416 of 537,170 rated (11.1 percent): 54,440 good, 4,976 bad. | Solid, and low. Ratings are a weak signal here; whether agent-resolved tickets are surveyed at all is unknown. |

Three things the checks turned up:

- **The ticket table holds several snapshot rows per ticket** (`snapshot_date`). One tag
  shows 129,142 rows against 41,141 tickets. Every count must use the latest snapshot per
  ticket, or `distinct_count({ticket_id})`. Confirm whether the 537,170 in 0.7 is tickets
  or rows.
- **The two datasets could not be joined in one query.** A3 and A4 need them joined, so
  a joined dataset has to be built first (section 2).
- **Tags that may be useful signals**, to be explained by whoever owns the desk:
  `api_relatedtickets_success` and `api_relatedtickets_noresult` (a related-ticket lookup
  that either found a match or did not, which could be a direct repeat signal),
  `alerte_angry` (possibly a sentiment flag), and `agent_copilot_enabled` (people
  answering with AI assistance, which matters for the comparison group).

## 1. Scope

- **Window W1** (A1, A2): tickets created in the last 12 months.
- **Window W2** (A3 to A5): tickets created on or after 2026-05-29.
- Latest snapshot per ticket only.
- Exclude tickets tagged `closed_by_merge` from every denominator except A2.
- Exclude conversations with `test_mode` true.

## 2. The joined dataset

In QuickSight data preparation, create a dataset that left-joins the ticket dataset
(latest snapshot) to the conversation dataset (non-test) on `ticket_id` =
`platform_conversation_id`, casting one side so the types match.

First number to report: of the 48,609 conversation ids, how many found a ticket. If this
is not close to all of them, stop: check 0.1 was wrong.

## 3. Calculated fields

On the ticket fields:

```
is_question      = ifelse({type} = 'question', 1, 0)
knowledge_cause  = ifelse(locate({tags}, 'cause_connaissance') > 0, 1, 0)
merged           = ifelse(locate({tags}, 'closed_by_merge') > 0, 1, 0)
to_engineering   = ifelse(isNotNull({jira_issue_key}) AND {jira_issue_key} <> 'null', 1, 0)
reopened         = ifelse({reopens} > 0, 1, 0)
human_replied    = ifelse({replies} > 0, 1, 0)
rated            = ifelse(in({satisfaction_rating_score}, ['good', 'bad']), 1, 0)
rated_bad        = ifelse({satisfaction_rating_score} = 'bad', 1, 0)
in_scope         = ifelse(({is_question} = 1 OR {knowledge_cause} = 1) AND {to_engineering} = 0, 1, 0)
```

`locate(..., 'cause_connaissance')` also matches the prefixed variants such as
`de_cause_connaissance`, if they are spelled the same. Other languages' wording must be
added once 0.4 is complete.

On the joined dataset (flags may be booleans rather than the string `'true'`):

```
who = ifelse({is_automated_resolution} = 'true', 'agent_resolved',
             isNotNull({conversation_id}), 'agent_handed_over',
             'no_agent')
```

## 4. Measures

**A1. Mix** (W1, not merged). Four counts over the same denominator: `is_question`,
`knowledge_cause`, not `to_engineering`, `in_scope`.

**A2. Repeats** (W1). Tickets with `merged` = 1 over all tickets. Tickets with
`api_relatedtickets_success` over tickets with either `api_relatedtickets_` tag, once the
meaning of those tags is confirmed. The shared-engineering-issue floor needs the bridge
table and can follow later.

**A3 and A4. Outcomes by who resolved the ticket** (W2, solved, not merged). A pivot of
`who` by `is_question`, with `distinct_count({ticket_id})` and the sums of `reopened`,
`human_replied`, `rated` and `rated_bad`.

How to read it:
- For `agent_resolved`, `human_replied` and `reopened` both mean the agent's verdict did
  not hold: a person had to step in, or the customer came back.
- For `no_agent` and `agent_handed_over`, a human reply is normal; only `reopened` and
  `rated_bad` are failures. So the comparison across groups is on `reopened` and
  `rated_bad`, and `human_replied` is read for `agent_resolved` alone.
- The agent resolves the easier tickets, so on equal quality `agent_resolved` should look
  **better** on reopenings. Equal or worse is the signal.
- Many `no_agent` tickets are answered by people using an AI copilot. That group is
  "people, often assisted", not "people alone".

"The same requester came back within 14 days" was dropped from this pass: it needs a
window function, which the joined dataset does not give easily. It can be added later
with SQL in the warehouse.

**A5. Why the agent hands over** (W2, non-test). Conversations by
`primary_escalation_reason`, by `language` and by product label.

## 5. Results (counts only)

First pass, 2026-11-11, from the QuickSight assistant. Latest snapshot per ticket,
distinct tickets. Not independently checked.

Join: **not run.** The assistant cannot join the two datasets. A3 and A4 by group are
therefore missing; the outcome table below is for all solved tickets together.

Distinct solved tickets, all time: 526,170 (the earlier 537,170 was snapshot rows).

| Measure | Numerator | Denominator | Rate |
|---|---|---|---|
| A1 `is_question` (W1, not merged) | 70,774 | 169,585 | 41.7% |
| A1 `knowledge_cause` | 18,259 | 169,585 | 10.8% |
| A1 not `to_engineering` | unusable | | `jira_issue_key` is empty on every ticket in this table |
| A1 question or knowledge cause | 75,991 | 169,585 | 44.8% |
| A2 merged (W1) | 4,641 | 174,226 | 2.7% |
| A2 related ticket found, of all tickets | 4,080 | 174,226 | 2.3% |
| A2 related ticket found, of tickets where the lookup ran | 4,080 | 21,248 | 19.2% |

Solved tickets created on or after 2026-05-29, not merged, all groups together:

| Kind | Tickets | Reopened | Human replied | Rated | Rated bad |
|---|---|---|---|---|---|
| question | 29,772 | 3,729 (12.5%) | 22,542 (75.7%) | 4,354 (14.6%) | 567 (13.0% of rated) |
| other | 37,655 | 2,913 (7.7%) | 31,173 (82.8%) | 4,969 (13.2%) | 533 (10.7% of rated) |
| all | 67,427 | 6,642 (9.9%) | 53,715 (79.7%) | 9,323 (13.8%) | 1,100 (11.8% of rated) |

Conversation side (non-test): 48,609 tickets with a conversation; 3,388 (7.0%) with an
automated resolution; 45,221 (93.0%) without.

| Escalation reason | Conversations | Share of 48,623 |
|---|---|---|
| 1. Incident detection use case | 28,803 | 59.2% |
| 4. Knowledge not understood / no article found | 8,115 | 16.7% |
| n/a - not escalated | 5,635 | 11.6% |
| 8. Other configured use case / procedure | 2,928 | 6.0% |
| 6. Knowledge answer generated, still escalated | 1,505 | 3.1% |
| 2. Direct escalation | 757 | 1.6% |
| 9. No AI response and no routing signal | 638 | 1.3% |
| 10. Other / transcript review required | 242 | 0.5% |

Second pass, 2026-11-11 (ticket dataset only, tickets created on or after 2026-05-29):

- **No tag or label marks agent-resolved tickets.** `ai_agent_automated_resolution` is on
  35 tickets and `agent_label = AI Agent` on 115, against 3,388 automated resolutions in
  the conversation data. The `ai_brand_*` tags are on about 69,000 tickets and only mark
  the brand. The join is the only route to A3 and A4.
- **A reopening is a weak signal.** In Zendesk a customer reply on a solved ticket
  reopens it, including a "thank you", and so does an agent reply. This is general Zendesk
  behaviour as reported by the assistant, not checked against this desk's triggers. The
  reopen rates above are upper bounds on wrong answers.
- **Solved tickets with no human reply:** 13,711, all labelled Solved; 5,586 by email,
  4,848 by web, 2,738 by API, 536 side conversations. At most 3,388 of them can be
  automated resolutions. What solved the rest is still unknown.
- **The related-ticket tags are custom** and their meaning is unconfirmed. Whoever
  administers the desk's triggers has to say what they do.

Third pass, 2026-11-12: tickets the agent marked as an automated resolution. The ids
were carried across in 66 chunks of 50 (3,300 of 3,388 ids; the last 88 not run). No
filter on status or merge, and no split by type, so this is close to but not exactly the
population of the table above.

| Signal | Agent-resolved | All other solved tickets since 2026-05-29 (by subtraction) |
|---|---|---|
| Ids matched to a ticket | 3,293 of 3,300 (99.8%) | n/a |
| A person replied | 95 (2.9%) | normal for this group |
| Reopened | 16 (0.5%) | 6,626 of 64,134 (10.3%) |
| Rated | 494 (15.0%) | 8,829 (13.8%) |
| Rated bad, of those rated | 141 (28.5%; 95% interval about 25 to 33) | 959 (10.9%; about 10 to 12) |

The assistant's own totals for the last two rows were 510 rated and 131 bad (25.7%),
which do not match the sum of the per-chunk rows it reported (494 and 141). The table
uses the per-chunk sums. Either way the bad share is about two and a half times the
comparison group's and the intervals do not overlap.

The assistant later corrected its totals for chunks 0 to 65 to 494 rated and 141 bad,
matching the per-chunk sums (it gives 96 human replies where the rows sum to 95). It also
reported that the last two chunks, 66 and 67, were run on round-number placeholder ids it
had made up rather than real conversation ids. Those two chunks are excluded. They are
also a useful control: on made-up ids about half the tickets had a human reply, against
about 3 percent in chunks 0 to 65, which is what real agent-resolved tickets should look
like. Any further run through this assistant must reuse chunks 0 to 65 only, and its
inputs need the same kind of sanity check.

Reading under the fixed rules:
- **The join key is confirmed**: 99.8 percent of ids matched.
- **A4 is mixed, and the rule did not say which signal decides.** On reopenings the
  agent's verdicts look far better; on ratings clearly worse. Recorded as mixed, not as
  a pass or a fail.
- **The reopen comparison is not like for like.** People's tickets are reopened by thank
  you replies and by agents' own replies; a closed ticket cannot be reopened at all, and
  a customer who writes again gets a new ticket. This was noted before the full result
  but after the first batch.
- **What can be said:** of tickets the agent called resolved, at least 141 (4.3 percent)
  are known to have failed by a bad rating, and up to 236 (7.2 percent) if none of the 95
  with a human reply overlap. Only 15 percent were rated. If the rated ones were typical
  the figure would be near 28 percent, but ratings are self-selected, so the true rate
  lies somewhere between about 4 and 28 percent and this data cannot narrow it.

Fourth pass, 2026-11-12: did the customer come back?

"Same requester opened another ticket within 14 days" was abandoned: 37,308 of 62,789
tickets (59.4 percent) do, so it measures ordinary activity. Replaced by a **same-subject
follow-up**: the same requester opens another ticket within 14 days with the same
normalised subject. Because people's tickets fail by reopening and agent-resolved tickets
by a new ticket, the comparison row is "reopened or same-subject follow-up", named as the
deciding row before any result was seen.

Tickets created 2026-05-29 to 2026-10-28, solved or closed, not merged, with a requester.

| | Tickets | Same-subject follow-up | Reopened or follow-up |
|---|---|---|---|
| All tickets (one query) | 62,789 | 7,558 (12.0%) | 13,338 (21.2%) |
| Agent-resolved (400 of 3,243 ids, the earliest) | 400 | 72 (18.0%; 95% interval about 14.5 to 22) | 72 (18.0%) |
| Everyone else (by subtraction, scaling the 400 to about 3,290) | about 59,500 | about 11.7% | about 21.4% |

The agent-resolved run was stopped at 400 ids: each query took 20 ids and the query layer
reversed the date condition in about half of them, so every chunk had to be audited.

Reading under the fixed rules:
- **On the deciding row the agent's verdicts are not worse.** 18.0 percent against about
  21.4 percent, and the interval includes the comparison rate. The rule's condition
  "agent-resolved clearly worse than human-resolved" is **not met**.
- On follow-ups alone the agent is worse (18.0 against 11.7 percent), and on ratings it
  is worse (28.5 against 10.9 percent). The reopen half of the composite is inflated for
  people by thank-you replies, which favours the agent. These are recorded, not used to
  overturn the deciding row.
- **What the data does show:** about one ticket in five comes back, whoever closed it,
  and the "resolved" or "solved" status records neither. For the agent this means roughly
  18 percent of what its vendor metric counts as resolved was followed by the same
  customer writing again about the same subject.
- Limits: 400 ids is 12 percent of the group and the earliest weeks; the comparison row
  is by subtraction with slightly different filters; a follow-up is not proof the answer
  was wrong.

Fifth pass, 2026-11-12: the repeat check for rule A2. One round through the QuickSight
assistant, no id list, not independently checked. The check and its deciding number
(part A, c over a) were written down in `DISCOVERY_STATUS.md` before the result came back.

Part A. Tickets created in the last 12 months, type "question", not merged, latest
snapshot. Subject normalised: lower case, trimmed, leading reply and forward prefixes
removed.

| | Tickets | Share of (a) |
|---|---|---|
| (a) Distinct question tickets | 70,720 | |
| (b) Normalised subject shared with at least one other ticket | 23,631 | 33.4% |
| (c) Normalised subject shared by tickets from at least 2 organisations | 7,738 | 10.9% (95% interval about 10.7 to 11.2) |
| (d) Distinct normalised subjects in (c) | 1,609 | about 4.8 tickets per subject |

Part B. Non-test conversations with at least one knowledge article: 6,059 (12.5 percent
of 48,623). **Parts (b) to (e) failed**: the query layer could not parse the
`knowledge_sources` array, and the raw export was capped at 5,000 of the 6,059 rows. The
number of distinct articles and how concentrated their use is are **not measured**.

Reading under the fixed rules:
- **A2: the threshold is reached.** The rule's condition for "questions do not repeat
  enough" is that every repeat signal is below 10 percent of in-scope tickets. This one is
  10.9 percent, so the condition is not met. It is reached on this one signal only: merged
  is 2.7 percent and the related-ticket tag 2.3 percent of all tickets.
- **The margin is thin.** 7,738 is 666 tickets above the 7,072 that make 10 percent. The
  interval above covers sampling only, not the assistant's errors.
- **A shared subject is not a shared question.** The signal was meant as a floor, because
  the same question is usually worded differently. But it also counts generic or empty
  subjects that different customers share by chance, which pushes it up. Which effect is
  larger cannot be told without the text, and at 0.9 points above the threshold a handful
  of generic subjects could decide it. The list of subjects was deliberately not brought
  here. Whoever has warehouse access can settle it by looking at the ten most-shared
  subjects in (c) and re-counting without the generic ones.
- **This is not one of the signals the plan named.** The plan's A2 lists merged tickets,
  shared engineering issues and a same-organisation proxy. The shared-issue floor was
  never run (`jira_issue_key` is empty on this table) and the proxy was not built. The
  cross-organisation subject match replaced them, and was named as the A2 number before
  its result was seen. Recorded as a finding, as the plan requires.
- The denominator is question tickets, not the plan's `in_scope` field (question or
  knowledge cause, not sent to engineering), which could not be built. It is 54 tickets
  below the 70,774 of the first pass; the difference is unexplained and too small to
  matter.
- Within one customer, repeats are much more common: a third of question tickets share a
  subject with another ticket, most of them inside the same organisation.

Open after the first pass:
- The join, for A3 and A4 by group. Without it the central rule cannot be applied.
- What a reopening means on this desk. If a customer's "thank you" on a solved ticket
  counts as one, the reopen rates overstate wrong answers.
- Whether `type = question` is chosen by a person or is a default.
- Why the related-ticket lookup ran on only 12 percent of tickets.
- 13,712 solved tickets have no human reply, but only 3,388 have an automated resolution.
  What solved the other roughly 10,000 is unknown.
- 5,635 conversations were not escalated but only 3,388 count as resolved. The remaining
  2,247 are neither.

## 6. Reading the result

The rules are in section 6 of the plan and are fixed. Intervals are computed from these
counts when the table is filled; rates are not compared by eye.

## 7. Final round (Athena, run by the owner)

Queries in `docs/queries/final_round.sql`; rules in section 9 of the plan.

**Q0, 2026-11-19.** Sanity and join.

| Ticket rows | Distinct tickets | Non-test conversations | Conversation ticket ids | Ids matched to a ticket |
|---|---|---|---|---|
| 541,055 | 541,055 | 50,857 | 50,842 | 50,842 (100.0%) |

- **Rule: passes.** 100 percent of conversation ids match a ticket, well above the 95
  percent threshold. Q1 and Q4 may be read.
- The Athena table holds **one row per ticket**. The several snapshot rows per ticket
  reported in the first round were in the QuickSight dataset, or were the assistant's
  error; either way they do not apply here, and the queries' latest-snapshot step is
  harmless.
- 50,842 tickets with a conversation, against 48,609 in the first round: the data now
  runs about a week later. Counts in this round are not expected to equal the first
  round's.

**Q1, 2026-11-19.** Rule A4 on the full population, properly joined. Tickets created
2026-05-29 to 2026-10-28, solved or closed, not merged.

| Group | Kind | Tickets | Reopened | Same-subject follow-up | Reopened or follow-up | Human replied | Rated | Rated bad |
|---|---|---|---|---|---|---|---|---|
| agent_resolved | other | 39 | 4 | 7 | 9 | 20 | 4 | 1 |
| agent_resolved | question | 3,005 | 9 | 422 | 430 | 66 | 461 | 130 |
| agent_resolved | all | 3,044 | 13 | 429 | 439 | 86 | 465 | 131 |
| agent_handed_over | other | 22,519 | 1,883 | 2,770 | 4,573 | 20,598 | 3,535 | 426 |
| agent_handed_over | question | 14,380 | 2,535 | 1,366 | 3,573 | 13,823 | 2,503 | 301 |
| agent_handed_over | all | 36,899 | 4,418 | 4,136 | 8,146 | 34,421 | 6,038 | 727 |
| no_agent | other | 13,258 | 935 | 1,651 | 2,558 | 9,177 | 1,196 | 118 |
| no_agent | question | 10,681 | 1,003 | 1,222 | 2,189 | 7,440 | 1,129 | 127 |
| no_agent | all | 23,939 | 1,938 | 2,873 | 4,747 | 16,617 | 2,325 | 245 |

Rates with 95 percent intervals (normal approximation):

| Measure | agent_resolved | no_agent | agent_handed_over |
|---|---|---|---|
| **Reopened or follow-up (deciding row)** | **14.4% (13.2 to 15.7)** | **19.8% (19.3 to 20.3)** | 22.1% |
| Same, question tickets only | 14.3% | 20.5% | 24.8% |
| Same-subject follow-up alone | 14.1% (12.9 to 15.3) | 12.0% (11.6 to 12.4) | 11.2% |
| Reopened alone | 0.4% | 8.1% | 12.0% |
| Rated bad, of rated | 28.2% (24.1 to 32.3) | 10.5% (9.3 to 11.8) | 12.0% |
| Rating coverage | 15.3% | 9.7% | 16.4% |
| Human replied | 2.8% | 69.4% | 93.3% |

- **Rule (section 9 of the plan): the agent is better on the deciding row, and the
  intervals do not overlap. The A4 verdict of section 14 of `PROBLEM.md` stands, now on
  the full, properly joined population:** agent-resolved tickets are not clearly worse.
- The first round's 400-id estimate (18.0 percent) was too high; the full figure is 14.4.
- The two signals that went the other way in the first round still do, now with tight
  intervals: same-subject follow-ups are about 2 points higher for the agent (14.1
  against 12.0 percent), and bad ratings are about two and a half times as frequent
  (28.2 against 10.5 percent). Recorded; they do not overturn the deciding row.
- Why the signals disagree: the agent's tickets almost never reopen (0.4 percent,
  against 8.1), so a dissatisfied customer shows up as a new ticket, which the follow-up
  catches, while reopenings on people's tickets include thank-you replies. On follow-ups
  alone, the only failure signal that applies the same way to both groups, the agent is
  modestly worse; on the composite it is better. The rule named the composite in advance.
- 99 percent of agent-resolved tickets are questions (3,005 of 3,044).
- 31 percent of no-agent solved tickets had no human reply (7,322 of 23,939). What
  solved them is still unknown.

**Q2, 2026-11-19.** Rule A2 without generic subjects. Question tickets of the last 12
months, not merged.

| Measure | Tickets | Share of 70,298 question tickets |
|---|---|---|
| Subject shared with a ticket from another customer | 7,693 (1,599 subjects) | 10.9% |
| of which blank or under 5 characters | 350 | 0.5% |
| of which among the 10 most-shared subjects | 1,000 | 1.4% |
| of which among the 50 most-shared subjects | 1,973 | 2.8% |
| **Without the top 10 and without blank or short** | **6,343** | **9.0% (8.8 to 9.2)** |
| Without the top 50 and without blank or short | 5,479 | 7.8% |

- **Rule (section 9 of the plan): below 10 percent. A2 is recorded as reached only with
  generic subjects, that is, not reached.** The first round's 10.9 percent is reproduced
  exactly; it cleared the threshold only because of the ten most common subjects.
- The decision is not close in the statistical sense (interval 8.8 to 9.2), only in the
  practical sense: about 9 percent of question tickets, some 6,300 a year, share a
  specific subject with another customer's ticket.
- A shared subject is still not proven to be a shared question; that needs text.

**Q3, 2026-11-19.** How concentrated the agent's knowledge is. Descriptive; no rule.

| Measure | Count | Share |
|---|---|---|
| Non-test conversations citing at least one article | 6,445 | 12.7% of 50,857 conversations |
| Distinct articles cited | 2,105 | |
| Conversations citing one of the 10 most-cited articles | 1,669 | 25.9% |
| ... one of the 50 most-cited | 2,737 | 42.5% |
| ... one of the 200 most-cited | 4,494 | 69.7% |

- Concentrated at the top, long at the tail: 200 articles (under a tenth) cover about 70
  percent of the conversations that cite one; the other 1,905 articles share the
  remaining 30 percent, roughly one conversation each.
- Only one conversation in eight cites any article at all. Most of the agent's traffic
  is routing (incident detection) rather than answering from knowledge.
- Shares are per conversation; a conversation citing several articles counts once in
  each cumulative row.

**Q4, 2026-11-19.** Where the agent found no article. Same population as Q1.

| Group | Tickets | Human replied | Came back | Cross-customer subject | Person answered and it held | **Held and cross-customer** | Distinct subjects |
|---|---|---|---|---|---|---|---|
| agent found no article | 6,736 | 6,545 | 1,408 (20.9%) | 672 | 5,157 | **471** | 312 |
| other agent conversation | 33,207 | 27,962 | 7,177 (21.6%) | 4,193 | 22,640 | 2,950 | 1,117 |
| no agent | 23,939 | 16,617 | 4,747 (19.8%) | 2,520 | 13,904 | 1,402 | 686 |

- **Rule (section 9 of the plan): `held_and_cross_org` in the no-article group is 471,
  below the threshold of 500. There is no list of missing articles worth building.**
  The threshold was a proposal with no evidence behind it; the owner did not change it
  before the query was run, so it stands. 471 is a five-month census, not a sample, so
  it has no sampling interval: it is simply below.
- Even taken at face value, the list would be thin: 471 tickets over 312 subjects is
  about 1.5 tickets per subject in five months. And this count does not remove generic
  subjects, which Q2 showed carry the margin, so the specific figure is lower still.
- When the agent found no article, people answered 97 percent of those tickets, and
  their answers came back at the same rate as everywhere else (about one in five).
- The larger pools of held, cross-customer answers are in the other two groups (2,950
  and 1,402). The rule did not ask about them.

**Decision after the round (section 9): the outcome under the rules is 3, "stop in this
domain".** Q4 does not pass, so option 1 (go) is out. Q1 did not turn against the agent,
so option 2 (go, differently) is out. Confirmed by the owner on 2026-11-19
(`PROBLEM.md` section 15). No further rounds are run on this data.
