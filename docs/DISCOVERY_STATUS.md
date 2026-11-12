# Discovery status and handoff

Written 2026-11-12 so the work can continue in a new session. Read this first, then the
documents it points to.

## Where we are

The project was challenged, a problem statement was accepted, and it is being tested on
real service desk data before any solution is designed. **Discovery closed on 2026-11-12**
with the verdict in `PROBLEM.md` section 14. One owner decision is open (below) before
solutions are compared.

| Document | What it holds |
|---|---|
| `docs/PROBLEM.md` | The accepted problem statement ("reuse you can stand behind"), its evidence and its open assumptions. |
| `docs/PROJECT_CHALLENGE.md` | The review of the current implementation and the defects found in the consult path. |
| `docs/VALIDATION_PLAN.md` | How the data tests the problem statement. Section 6 holds the decision rules, fixed on 2026-11-11 before any result. They must not be changed. |
| `docs/VALIDATION_WORKSHEET.md` | Every number received so far, pass by pass, with caveats. Counts only. |

## Decisions the owner has made

1. The problem statement in `PROBLEM.md` section 1 is what the project exists to solve.
   Cost reduction and "general learning brain" are secondary or to be retired.
2. The first domain is a customer-facing service desk (Zendesk tickets, an AI agent's
   conversation records, linked Jira issues), not the restaurant.
3. The data is used first to test the problem statement, then to compare solutions.
4. The decision rules are fixed.
5. No code change to the brain has been approved. `PROJECT_CHALLENGE.md` section 7 lists
   proposed changes; none has been started.

## Result against the fixed rules

| Rule | Result | Verdict |
|---|---|---|
| A1. Reusable-answer share at least 20 percent on some signal | 41.7 percent of tickets are type "question" (70,774 of 169,585); 10.8 percent carry the knowledge-cause tag | Passes, on one signal |
| A2. Repeat signals at least 10 percent | 10.9 percent of question tickets (7,738 of 70,720) share a subject with another customer's ticket. Merged 2.7 percent; related-ticket tag 2.3 percent | **Threshold reached**, narrowly, on one signal; generic subjects could account for the margin |
| A4. Agent-resolved tickets fail clearly more often than human-resolved | Deciding row (reopened or same-subject follow-up): 18.0 percent (72 of 400) against about 21.4 percent | **Not met** |

Signals recorded but not allowed to overturn A4: same-subject follow-ups alone, 18.0
against 11.7 percent; bad ratings among rated tickets, 28.5 against 10.9 percent.

Unplanned finding: about one ticket in five comes back (reopened, or the same requester
writes again with the same subject within 14 days), whoever closed it, and neither the
agent's "resolved" nor a person's "solved" records it. The agent marks only 7 percent of
the tickets it touches as resolved; in 8,115 conversations it found no article.

Under the fixed rules, A4 not met means the row "the agent's own verdict is good enough
here; the problem statement is not supported in this domain" applies. An earlier version
of this page said "partially supported"; the rule's own wording is the verdict. What the
data shows beside it: the agent is not the weak point, and "resolved" is unreliable for
everyone.

## The repeat check (run 2026-11-12)

Part A came back and is recorded in the worksheet's fifth pass. Part B (b) to (e) failed
(the query layer could not parse `knowledge_sources`) and is not measured. The query, for
the record:

```text
Return counts only; no subjects, names, emails or organisation names. If a step fails, say so and continue.

Part A, on gold_support_zendesk_ticket_summary (latest snapshot per ticket_id), tickets created in the last 12 months with type = question and tags not containing closed_by_merge. Normalise subject as lower-case, trimmed, with any leading "re:", "tr:", "fw:", "fwd:" or "aw:" removed. Give:
 a) distinct tickets
 b) distinct tickets whose normalised subject is shared with at least one other ticket
 c) distinct tickets whose normalised subject is shared by tickets from at least 2 different organization_id values
 d) number of distinct normalised subjects in (c)

Part B, on gold_support_zendesk_ai_agent_summary, non-test conversations where knowledge_sources is not empty. Parse knowledge_sources and count each article_url once per conversation. Give:
 a) conversations with at least one article
 b) distinct article_url values
 c) conversations covered by the 10 most-used articles
 d) conversations covered by the 50 most-used articles
 e) conversations covered by the 200 most-used articles
```

Part A (c) over (a) is the number for rule A2: the same subject arriving from different
customers.

Also still unanswered, for whoever administers the desk's triggers: what adds the tags
`api_relatedtickets_success` and `api_relatedtickets_noresult`, what "related" means, and
which tickets the lookup runs on.

## To close discovery

1. Done: the repeat check is in `VALIDATION_WORKSHEET.md` and rule A2 is applied.
2. Done: `PROBLEM.md` section 14 holds the discovery verdict.
3. **Open.** Decide with the owner whether the problem statement is reworded around the finding
   (unreliable "resolved" for everyone, and human answers that are not reused) before
   solutions are compared.

## Assumptions that go into the solution phase unverified

- Whether answers that came back were actually wrong. Needs question and answer text and
  a person judging a sample.
- Whether knowledge goes stale. Needs the help-centre article edit history.
- Whether people's answers are reusable and go unreused. Needs text.
- Whether the person who runs the desk sees any of this as a problem. No conversation is
  recorded; a half-hour talk would do more than further queries.
- What a wrong answer costs on this desk. It is business-to-business support, so the cost
  is operational, not the legal exposure in the research.
- Whether the desk's own tools already keep a per-answer status.
- Whether a shared subject is a shared question, and whether the agent's knowledge is a
  few articles or many (the article-concentration check failed).

## Cautions

- **The numbers came through a QuickSight assistant that is unreliable.** It truncated id
  lists silently, miscounted its own totals, once ran on ids it had made up, and its query
  layer reversed a date condition in about half of one batch. Figures are good enough to
  steer by. Re-run them on a properly joined dataset (tickets left-joined to conversations
  on `ticket_id` = `platform_conversation_id`) before anyone else relies on them.
- **The ticket table has several snapshot rows per ticket.** Always use the latest
  `snapshot_date` per `ticket_id` and distinct ticket counts.
- **No ticket data belongs in this repository.** The tables are a company's customer
  data. Only counts and rates are written here; no subjects, names, emails or
  organisations. Earlier sample rows shared in the session contained personal data and
  were not copied anywhere.
- **Do not reinterpret the fixed rules.** Where a rule proved ambiguous (A4 did not say
  which signal decides), that is recorded as a finding in the worksheet.

## After discovery: the solution phase

`VALIDATION_PLAN.md` section 7 compares four approaches on the same tickets: the deployed
agent as it is, similarity reuse, the curated article set, and warranted reuse. It needs
question and answer text, which no table seen so far holds.

A point to carry forward: the same-subject follow-up is an outcome signal that needs no
customer rating. Any approach that keeps evidence per answer could use it.

The untracked files in the repository root (`consult_token.txt`, `nano_brain_token.txt`,
`metrics_auth.txt` and the diagnostics) predate this work, were deliberately left out of
every commit, and may contain secrets.
