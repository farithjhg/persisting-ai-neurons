# The problem: reuse you can stand behind

Status: section 1 ACCEPTED by the owner on 2026-11-10 as the problem this project exists
to solve; the rest is revision 2 of a draft. This document defines the problem
only. It names no solution and no component of this repository on purpose: a design is
judged against this page, not the other way round.

Revision 2 applies two research documents the owner supplied (section 12). Legal points
are taken from those documents, were not re-checked here, and are not legal advice.
Statements marked ASSUMPTION have no evidence yet.

## 1. The problem in one sentence

A business is answerable for what its AI agent tells a customer, courts have not yet said
what reasonable care looks like, and current tooling checks a response at one moment
without keeping, for each answer, a standing warrant: who stands behind it, against which
version of which source, as of when, and whether it has been revoked.

Revision 1 said "nothing in today's stack can tell the business which answers it can
stand behind" and "knowledge that was right once cannot be safely reused". The research
found both overstated. Tools exist for adjacent parts (section 7), and teams do reuse
knowledge today; what they lack is a validity state they can defend.

## 2. Who has it

A business that puts an agent in front of its own customers, in a domain where some
answers carry a cost when they are wrong: a health risk, money owed, a legal commitment.
The person who feels it is whoever is accountable for what the agent says (the owner, the
operations lead, the compliance officer), not the developer who built it.

First concrete case in this repository: a restaurant whose virtual waiter answers guests
about dishes. Whether that is the right first case is open (section 11).

## 3. The business is answerable

| Evidence | What it shows | Strength |
|---|---|---|
| Moffatt v. Air Canada (BC Civil Resolution Tribunal, 2024) | The airline was liable for its chatbot's wrong statement on bereavement fares, even though the correct policy was elsewhere on its site. | Small-claims decision, about C$812, little precedential weight. A reasonable-care defence was never tested. |
| OLG Hamm, 12 May 2026 | A clinic was liable for titles its chatbot invented, even if it had fed the bot only correct data. The answers were the company's own conduct. | Unfair-competition claim, injunctive relief. Appeal allowed. |
| Munich Regional Court I v. Google, 28 May 2026 | AI-generated overviews treated as the company's own statements. | Preliminary injunction. |
| Chevrolet of Watsonville (2023), DPD (2024), New York City MyCity (2024) | Agents agreeing to a sale for one dollar, insulting the company, and giving advice that broke local law. | Incidents, not rulings. Reputational and regulatory cost. |

Direction: courts are attributing the agent's statements to the business that deployed
it. What counts as a sufficient defence is not settled.

The Hamm decision matters most for this problem. If liability attaches even when the
inputs were correct, then clean inputs (curated data, retrieval over good documents) are
not a defence. What has to be defensible is the answer that was given.

Not to be cited as support: the EU Product Liability Directive (it excludes information
as such) and the withdrawn AI Liability Directive. No Spanish case law was found.

## 4. What happens today

- **The model's answer is an unaccountable guess.** The host app's own logs showed guests
  told that dishes with egg or peanut "contain no allergens"
  (`FUNCTIONAL-DOCUMENTATION.md:403, 418`).
- **A deployed agent does not learn from its users.** The model is fixed. Everything that
  looks like learning is something written into a prompt, a memory, a cache or a
  knowledge base, and in practice a person reviewing transcripts does most of that
  writing. That person is the real learning mechanism, and does not scale. (Owner's
  observation; consistent with the research.)
- **What the agent writes for itself is unverified.** Memory and cache layers store model
  output and serve it again. A wrong answer is repeated to everyone who asks something
  similar; a stale one survives a policy change; and a crafted question can plant an
  answer that later, innocent users receive. A memory that keeps a conclusion but drops
  its source is worse than no memory, because it can no longer be corrected.
- **Checking is expensive, so it is done once or never.** A person can verify an answer,
  but the effort is wasted unless the verified answer is the one given next time.
- **Nobody can say how often the agent is wrong**, so there is no basis for deciding
  where it may be trusted.

How often a corrected error actually recurs in deployed business agents has not been
measured anywhere the research could find. The mechanism is supported; the size is not.

## 5. Why reuse is the heart of it

1. **Verification only pays if it is reused.** Reuse spreads the cost of one check over
   every later asking.
2. **Reuse is also how a wrong answer spreads**, and how an attack on one conversation
   reaches the next customer.
3. **Learning from interaction is therefore a risk as well as a goal.** Anything an agent
   takes in from a conversation is, until someone or something warrants it, an unverified
   claim from an unknown party.

So the problem is not storing more or calling the model less. It is deciding, for each
piece of knowledge, whether the business will stand behind giving it again, and being
able to show that decision afterwards.

## 6. What "stand behind" means

Two things the business needs, and the properties that make them up.

**Scope control: the agent speaks from what the business has warranted, or hands over.**

| Property | Question it answers |
|---|---|
| Warrant | Who stands behind this answer: a declared fact, a named person, an audited process? |
| Applicability | Is this the question that was actually asked, not one that looks like it? |
| Currency | Against which version of which source, as of when? Is it still true? |
| Compliance | Does it break any rule the business has declared? A rule always wins. |
| Handover | When no warranted answer applies, does a person get the question, with its context? |

**Defensibility: when challenged, the business can show reasonable care.**

| Property | Question it answers |
|---|---|
| Evidence | What has happened since: confirmed, contradicted, audited, how many times? |
| Measured error | What is the upper bound on how often answers like this are wrong? |
| Revocability | Once found wrong, does it stop being given, everywhere, at once? |
| Trace | Can the business show why this answer was given to this customer, and what was checked? |

A citation is not a warrant. Studies of cited answers found a large share of citations
(up to 57 percent in one, about one in seven in another) were attached after the fact
rather than relied on.

## 7. What already exists, and the gap that remains

| Approach | What it covers | What it leaves open |
|---|---|---|
| Per-response policy checks (for example Amazon Bedrock Automated Reasoning) | Compliance of one response against encoded rules, at the moment it is produced. | No standing status for an answer; nothing reused; nothing revoked. |
| Approval-gated knowledge (Decagon Knowledge Suggestions, Sierra Expert Answers) | A person approves an article before it goes live. | Per-answer lineage and revocation are not documented. Evidence after approval, and a measured error rate, were not found. |
| Audit trails and logging | A record of what was said. | Records the event, not whether the answer was warranted. Vendors do not document replay and immutability in full. |
| Semantic or response cache | Skipping the model on similar questions. | Applicability, currency, evidence. Similarity cannot separate right from wrong hits; stale and poisoned entries are served. |
| Agent memory systems | Context about the user and the past. | They feed the model; they do not decide what may be said. No provenance tier on what is stored. |
| Retrieval over documents, including self-correcting variants | Grounding a fresh answer in sources. | Still a fresh guess per asking, and clean inputs are not a defence (section 3). |
| Human-curated FAQ | Answers a person signed off. | Only what was written in advance; goes stale unnoticed. |

The gap: nothing found keeps a **revocable, versioned warrant per answer** together with
evidence of how that answer has performed since. This is an absence of evidence in vendor
documentation, not proof of absence. The commercial support platforms are the closest,
and they have not been tested hands-on.

## 8. What the problem is not

- Not token cost or latency. A buyer who only wants savings does not have this problem.
- Not general agent memory, personalisation or long-context recall.
- Not making the model smarter. An excellent model still produces answers the business
  cannot account for.
- Not a storage problem. The hard part is deciding, not keeping.
- Not full removal of the person. Section 6 keeps a handover on purpose; the aim is that
  people decide what the business warrants instead of reading every transcript.

## 9. Who does not have this problem

A business whose agent's wrong answers are cheap (casual chat, brainstorming, internal
drafts), or one small enough that a person reads every answer. For them a plain model
with a good prompt is the right tool.

## 10. How we would know it is solved

For one business, on real traffic, over a fixed period:

1. Every answer given either carries a warrant (who, which source version, when) or was
   handed to a person.
2. No answer was given that breaks a declared rule. Count of violations: zero.
3. The wrong rate of reused answers has a stated upper bound, and the bound is below the
   wrong rate of the model answering fresh on the same questions.
4. An answer found wrong, or whose source changed, stopped being given from that moment,
   with no code change.
5. For any past answer, the business can produce the record a reasonable-care defence
   would need.
6. The accountable person did less checking per answer given than before, not more.

Point 3 separates this from a cache, point 5 from a guardrail, point 6 from a curated FAQ.

## 11. What we do not know yet

- ASSUMPTION: enough of a real business's questions repeat, in a recognisable form, for
  reuse to matter. The project's own council estimated 2.3 to 15.5 percent of traffic
  (`BRAIN_AS_A_SERVICE_COUNCIL.md:92-94`). Never measured on real traffic.
- ASSUMPTION: customers or staff will report outcomes often enough to produce evidence.
  In the one trial that measured it, none of the evidence came from customer outcomes.
- ASSUMPTION: someone accountable will pay for this. No conversation with a buyer is
  recorded in this repository.
- Unknown: what a court will accept as reasonable care. The appeal in the Hamm case may
  say; until then "defensible" is a judgement, not a standard.
- Unknown: whether the support platforms already keep a per-answer warrant. Only a
  hands-on test will settle it.
- Unknown: how the "same question" can be recognised across wording and language without
  the recogniser itself becoming an unaccountable guess.
- Unknown: whether the restaurant is the right first domain. The legal evidence comes
  from an airline, a clinic and a city government. A wrong allergen answer is costly, but
  most waiter questions are cheap.

## 12. Sources

Supplied by the owner on 2026-11-10:

- "Can a Business Stand Behind Its AI Agent's Answers?", research note. Tests the
  revision 1 statement, hedges its claims and names what it could not find. Sections 1,
  3, 6 and 7 follow it.
- "The Enterprise AI Attribution Crisis". Used for the incident list and the ways a cache
  fails (stale, repeated error, poisoning). Used with care: it leans on blogs and vendor
  posts, presents the law as more settled than the first note shows, and cites the EU
  Product Liability Directive, which the first note says does not apply. Its
  architecture recommendations are solutions and are out of scope for this page.

## 13. Decisions for the owner

1. DECIDED 2026-11-10: section 1 is the problem this project exists to solve. Every other
   framing in the docs (cost reduction, learning brain, brain as a service) is secondary
   or to be retired. Those documents have not been edited yet.
2. DECIDED 2026-11-11: the first domain is a customer-facing service desk, using an
   export of its tickets. The restaurant is no longer the proving ground. The cost of a
   wrong answer here is operational and contractual (reopened tickets, missed service
   levels) rather than the legal exposure in section 3.
3. DECIDED 2026-11-11: the tickets are used first to test this problem statement, then
   to compare possible solutions. See `docs/VALIDATION_PLAN.md`.

## 14. Discovery verdict (2026-11-12)

The statement in section 1 was tested on one service desk's production data, under rules
fixed before any result (`VALIDATION_PLAN.md` section 6). Counts and caveats are in
`VALIDATION_WORKSHEET.md`. All figures came through an unreliable query assistant and
have not been re-run on a properly joined dataset; they are good enough to steer by, not
to publish.

| Rule | Result | Under the rule |
|---|---|---|
| A1. Reusable-answer share at least 20 percent on some signal | 41.7 percent of tickets are type "question" (70,774 of 169,585). The knowledge-cause tag is on 10.8 percent. | Passes, on one signal. |
| A2. Some repeat signal at least 10 percent | 10.9 percent of question tickets (7,738 of 70,720) share a subject with a ticket from another customer. Merged 2.7 percent, related-ticket tag 2.3 percent. | Threshold reached, narrowly and on one signal that the plan did not originally name. Generic subjects could account for the margin. |
| A4. Agent-resolved tickets fail clearly more often than human-resolved | Reopened or same-subject follow-up: 18.0 percent (72 of 400, interval about 14.5 to 22) against about 21.4 percent. | Not met. The intervals overlap. |

**Verdict under the fixed rules.** With A4 not met, the row of section 6 that applies is
"the agent's own verdict is good enough here; the problem statement is not supported in
this domain". The row that sends the project on to part B (A4 clearly worse, A1 and A2
above their thresholds) is not reached. A1 and A2 say there is enough repeated,
answerable traffic for reuse to matter; they do not rescue A4.

What that verdict does and does not cover: the rule tested one claim, that the agent's
"resolved" is less reliable than a person's. That claim failed. The rule did not test
whether anyone keeps a standing warrant per answer, which is what section 1 says.

Signals recorded but not allowed to overturn A4: on same-subject follow-ups alone the
agent is worse (18.0 against 11.7 percent), and on bad ratings among rated tickets it is
worse (28.5 against 10.9 percent). The rule did not say which signal decides; the
deciding row was named before its result was seen.

**The finding nobody planned for.** About one ticket in five comes back (reopened, or
the same requester writes again with the same subject within 14 days), whoever closed
it. Neither the agent's "resolved" nor a person's "solved" records that. The weak point
on this desk is not the agent; it is that "resolved" is unreliable for everyone. The
agent itself does little: it marks 7 percent of the tickets it touches as resolved, and
in 8,115 conversations it found no article.

**Still open.** These go into the solution phase unverified:

- Whether the answers that came back were actually wrong. A follow-up is not proof.
  Needs question and answer text and a person judging a sample.
- Whether a shared subject is a shared question (A2). Needs text, or at least a look at
  the most-shared subjects.
- Whether the agent's knowledge is a few articles or many. The article-concentration
  check failed and is not measured.
- Whether knowledge goes stale. Needs the help-centre article edit history.
- Whether people's answers are reusable and go unreused. Needs text.
- Whether the person who runs the desk sees any of this as a problem. No conversation
  is recorded.
- What a wrong answer costs on this desk. It is business-to-business support, so the
  cost is operational, not the legal exposure of section 3.
- Whether the desk's own tools already keep a per-answer status.
- What the related-ticket tags mean and which tickets the lookup runs on.

Section 11's first assumption (enough questions repeat) now has one measured number in
place of the council's estimate of 2.3 to 15.5 percent: 10.9 percent across customers,
33.4 percent including repeats within one customer, both by exact subject.

**Decision for the owner, not yet taken:** whether section 1 is reworded around the
finding before solutions are compared. Section 1 stands as accepted until then.

## 15. Final round and decision (2026-11-19)

The measures were re-run as SQL in Athena on the properly joined tables, by the owner,
under the rules of `VALIDATION_PLAN.md` section 9. Counts are in `VALIDATION_WORKSHEET.md`
section 7. These figures replace the first round's where they differ.

| Query | Result | Under the rule |
|---|---|---|
| Q0. Join | 50,842 of 50,842 conversation ids match a ticket | Passes. The round is valid. |
| Q1. A4 on the full data | Reopened or follow-up: agent-resolved 14.4 percent (13.2 to 15.7) against no agent 19.8 percent (19.3 to 20.3) | The agent is better. The A4 verdict of section 14 stands. |
| Q2. A2 without generic subjects | 9.0 percent of question tickets (6,343 of 70,298) share a specific subject with another customer's ticket | Below 10 percent: A2 not reached. Section 14's "reached" relied on generic subjects. |
| Q3. Article concentration | 200 of 2,105 articles cover 70 percent of conversations that cite one; only 12.7 percent of conversations cite any | Descriptive. |
| Q4. Missing articles | 471 tickets where the agent found no article, a person answered, it held, and the subject repeats across customers | Below 500: no list worth building. |

**Outcome under the rules: stop in this domain.** Neither Q4 (go) nor a reversal in Q1
(go, differently) happened.

What this means: on this desk, the problem as stated in section 1 is not where the pain
is. The AI agent's own "resolved" is no less reliable than a person's "solved"; specific
questions repeat across customers less than the bar set in advance; and the gap where
the agent had nothing to say is too small and too scattered to justify building reuse
for it. What remains true is the unplanned finding of section 14: about one ticket in
five comes back whoever closed it, and nothing records that. That is a measurement and
quality-of-closure problem for the desk, not a reuse problem.

Signals recorded but not allowed to overturn the rules: on same-subject follow-ups alone
the agent is worse (14.1 against 12.0 percent), and bad ratings among rated tickets are
about two and a half times as frequent (28.2 against 10.5 percent).

**Owner confirmation: CONFIRMED on 2026-11-19. Work in this domain stops here.** No
further queries are run on the service desk data and part B (solution comparison) is not
started on it. Whether to choose another domain or close this line of work is a separate,
later decision, not yet taken. Section 1 stays as the accepted statement; it was not
shown false, only absent from this desk.
