# Validation plan: service desk data

Status: DRAFT for the owner, 2026-11-11, revision 2. Nothing has been run. Revision 1
assumed a Jira export; the data is in fact a set of warehouse tables analysed in
QuickSight, with the service desk in Zendesk and an AI agent already answering customers.
This revision is written from the column headers and ten sample rows of three tables.
Every mapping below is to be confirmed on the full data.

Purpose: (A) test the problem statement in `docs/PROBLEM.md` on real data, then (B)
compare possible solutions. The decision rules in section 6 were fixed by the owner on
2026-11-11, before any result was seen.

## 1. What the data is

| Table | Unit | Role |
|---|---|---|
| `zendesk_ticket_summary` | One customer ticket | The unit of analysis. Type, tags, reopens, replies, satisfaction, service levels, organisation, linked engineering issue. |
| `zendesk_ai_agent_summary` | One AI agent conversation | What the agent did: answered or escalated, why, which knowledge articles it used, and whether it counted the conversation as resolved. |
| `bridge_zendesk_jira_ticket_issue` | One ticket-to-issue link | Which tickets went to engineering, and which share an issue. |
| `zendesk_organization_summary` | One customer | Splitting repeats into one customer or many. |
| `jira_issue_summary`, `jira_issue_custom_fields` | One engineering issue | What happened to escalated tickets. Secondary. |

No table seen so far holds the text of the question or the answer (only the ticket
subject and the titles of the articles the agent used). Everything in part A is therefore
computed from fields, and anything that needs the meaning of the text is marked.

## 2. Handling the data

- The tables stay in the company's warehouse. Only counts and rates come into this
  repository. No ticket, name, email or organisation is written here.
- The sample rows shared so far contained requester and staff names and emails. From now
  on, headers or aggregates only; if rows are needed, drop the name and email columns.
- If text is later needed (section 5), it is anonymised inside the warehouse first, and
  the data owner decides whether a hosted model may read it.

## 3. The finding that shapes the plan

In `zendesk_ai_agent_summary`, a conversation is marked `automated_resolution = true`
with a written reasoning produced by a model: the customer asked a clear question, the
agent gave a relevant reply, there was no negative signal, so it is counted as resolved.

That is the agent's own verdict on its own answer. It is the unaccountable claim the
problem statement describes, recorded in production. The most direct test of the problem
statement is to check that verdict against what the ticket did afterwards.

## 4. Part A: is the problem real here?

Window for A1 to A3: the last 12 months of tickets. Window for A4 and A5: from the first
AI agent conversation onwards. Test conversations (`test_mode = true`) are excluded.
Use the unprefixed metric columns (`reopens`, `replies`), which already combine the
`tm_`, `hist_` and `fallback_` sources. Tickets from 2017 have gaps and are out of the
window anyway.

| # | Measure | From fields | What fields cannot show |
|---|---|---|---|
| A1 | **Mix.** Share of tickets that are a question with a reusable answer. | Three signals, shown separately: `type = question`; a cause tag meaning the cause was knowledge (`cause_connaissance` in the French tags); no `jira_issue_key`. | Whether the tag vocabulary is the same in every brand and language. Needs the list of distinct tags. |
| A2 | **Repeat rate.** | Two floors: tickets tagged `closed_by_merge`; tickets that share an engineering issue in the bridge table. A coarse proxy: same organisation, same category and product tags within 30 days. | True repeats of a question across customers. Needs text. A merge is often the same customer writing twice, so it overstates cross-customer repeats. |
| A3 | **Wrong rate of human answers.** | `reopens > 0` among solved in-scope tickets with no AI resolution; bad satisfaction where a rating was offered. | Answers contradicted in a later, separate ticket. |
| A4 | **Do the agent's "resolved" verdicts hold?** | Join `platform_conversation_id` to `ticket_id` (to be confirmed as the right key). Among `is_automated_resolution = true`: share later reopened, share with a human agent reply afterwards, share with a bad rating, share where the same organisation opened a ticket with the same category and product within 14 days. | Whether the answer was right when the customer simply gave up. |
| A5 | **Why the agent hands over.** | Distribution of `primary_escalation_reason`, in particular "knowledge answer generated, still escalated" and "no article found", by product and language. | — |
| A6 | **Staleness.** | Not available. `knowledge_sources` names the articles used but not their version or edit date. | Needs the help-centre article history. |

A4 is the central measure. A3 is its comparison: the same outcome signals for tickets a
person resolved. If answers the agent calls resolved fail more often than answers a
person gave, and nobody was told, the problem statement holds here.

Every rate is shown with its count. Satisfaction ratings appear to be offered on a
minority of tickets, so the coverage is reported next to any rate that uses them.

Known data-quality points: the bridge has hand-typed keys (one issue appears under two
spellings); `external_id` holds the text "null"; tags are one comma-separated string and
are matched with `locate`.

## 5. Text, if part A justifies it

Fields cannot give the true repeat rate or staleness. If A4 shows a gap worth pursuing,
the next export is the question and answer text for a sample of in-scope tickets and of
agent-resolved conversations, anonymised in the warehouse, plus the article edit history.
A person labels a blind sample of 100; a model's labels are trusted only if they agree.

## 6. Decision rules (FIXED by the owner on 2026-11-11, before any result was seen)

These rules are not to be changed once numbers exist. If a rule turns out to be
unworkable, that is recorded as a finding, with the result under the original rule.

| Result | Meaning |
|---|---|
| A1 below 20 percent on every signal | Most of the desk is incidents that go to engineering. Reusable answers are a small part of this domain. |
| A2 floors and proxy all below 10 percent of in-scope tickets | Questions do not repeat enough for reuse to matter. |
| A4: agent-resolved tickets fail no more often than human-resolved ones (intervals overlap) | The agent's own verdict is good enough here. The problem statement is not supported in this domain. |
| A4 clearly worse than A3, and A1 and A2 above their thresholds | The problem statement holds on production data. Go to section 5 and part B. |

## 7. Part B: which solution does best on the same data?

Unchanged in intent from revision 1, and only run if part A passes and text is available.
Tickets are replayed in date order; each approach sees only what existed at the time.

| Approach | What it does |
|---|---|
| B0. The deployed agent as it is | Baseline, from the real records. No simulation needed. |
| B1. Similarity reuse | Serves the most similar earlier resolution above a threshold. Stands in for a semantic cache. |
| B2. Curated set | Serves only from the approved articles, else hands over. |
| B3. Warranted reuse | Serves an earlier resolution only while its warrant is valid: same question confirmed, source article unchanged, not reopened or contradicted since. Else hands over. |

Reported for each: share answered without a person, wrong rate among those with its
upper bound, share handed over, and which answers it would have withdrawn and when. The
test is that B3's wrong-rate bound is below B0's and B1's without handing over so much
that it saves no work compared with B2.

## 8. Order of work

1. Done 2026-11-11: section 6 rules fixed.
2. Confirm the join key between conversations and tickets, and the list of distinct tags.
3. Build A1 to A5 in QuickSight; report counts and rates.
4. Decide on section 5 and part B from the result.

## 9. Final round (PROPOSED 2026-11-12; the owner fixes it before any query is run)

The first round went through a query assistant that could not join the tables and made
errors (worksheet, cautions). This round re-runs the measures as SQL in Athena, run by
the owner, who pastes back counts only. The queries are in `docs/queries/final_round.sql`.

It is the last round of queries. The stop rule is part of the plan:

- Five queries (Q0 to Q4), run once. A query that fails on a column name, a type or the
  shape of a field may be corrected and re-run. No query is added for a new question.
- After the round, every open point is given one of two labels and nothing else:
  **answered**, or **not answerable from these tables**. The second kind is not pursued
  with more queries.
- Two points are known in advance to be of the second kind: whether a ticket that came
  back had a wrong answer (needs text and a person), and whether the person who runs the
  desk sees a problem (needs a conversation). They are settled by one conversation with
  that person and, only if that conversation says it is worth it, one judged sample of
  about 50 tickets. Neither blocks the decision below.

Rules for the round. Section 6 is unchanged and its first verdict stays on record.

| Query | Rule | Meaning |
|---|---|---|
| Q0 | Fewer than 95 percent of conversation ids match a ticket | The round is void. Fix the join; do not read Q1 or Q4. |
| Q1 | Same deciding row as before: reopened or same-subject follow-up, `agent_resolved` against `no_agent`, 95 percent intervals. | Intervals overlap, or the agent is better: the A4 verdict of section 14 of `PROBLEM.md` stands. The agent clearly worse: A4 is met on the full data and the verdict is revised, with both results kept. |
| Q2 | Cross-customer tickets without the 10 most-shared subjects and without blank or very short ones, over all question tickets | At least 10 percent: A2 holds. Below: A2 is recorded as reached only with generic subjects, that is, not reached. |
| Q3 | None. Descriptive. | How many articles the agent's answers rest on. |
| Q4 | `held_and_cross_org` in the group where the agent found no article: at least 500 tickets in the five months | There is a list of missing articles worth building: questions that repeat across customers, that the agent could not answer, and that a person answered without the customer coming back. Below 500, there is not. |

The 500 in Q4 is a proposal with no evidence behind it; the owner sets the number before
the query is run.

Decision after the round, taken once:

1. **Go.** Q4 passes: take the narrow problem statement and the missing-articles finding
   to the person who runs the desk.
2. **Go, differently.** Q4 fails but Q1 turns against the agent: the original statement
   of section 1 is supported after all; return to part B.
3. **Stop in this domain.** Neither. The desk does not show the problem; record it and
   choose another domain or close the line of work.
