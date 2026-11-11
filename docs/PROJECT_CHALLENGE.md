# Project challenge: is Neurons the best way to solve its use cases?

Status: DRAFT for the owner, 2026-11-10, revision 2. Written from three independent
read-only analyses (use cases and evidence, code reality, outside alternatives), then
attacked by an independent reviewer who re-checked the claims against the code. Revision 2
applies that review. Nothing here is decided and no code has been changed.

## 1. Verdict

The project is solving three different problems under one name, and only one of them is
both evidenced and differentiated.

| Use case | Is Neurons the best way? | Why |
|---|---|---|
| A. Cut LLM cost by answering repeats without the model | No | The design's own economics reject it (`BRAIN_AS_A_SERVICE.md:487-490`). The matcher is an exact bag-of-words key: synonyms, typos and a different language all miss, so recall is below any semantic cache. Provider prompt caching and a cheap model cut the same cost with no wrong-hit risk. |
| B. Learn from use (answers and rankings improve with traffic) | Not shown | In the 600-question trust-ladder trial 0 of 12 promotions came from customer outcomes. For consult, `wrong_rate_upper_95` has no measurement in this repo. |
| C. Never give an answer the business cannot stand behind (declared constraints veto; served answers carry evidence, can be withdrawn, are auditable) | Yes, in principle | The fail-closed veto is the one strongly tested part. The host app's own logs showed guests told that dishes with egg or peanut "contain no allergens" (`FUNCTIONAL-DOCUMENTATION.md:403, 418`). No surveyed product combines outcome evidence per answer, withdrawal, a reported wrong-rate bound and a declared-constraint veto. |

The reviewer found no evidence in the repo that contradicts the verdict on A or B.

Recommendation: stop presenting Neurons as a cost reducer or a general learning brain and
make it one thing, **a governed answer gate**. The host's model understands and drafts;
the gate decides, deterministically and from declared data plus recorded evidence, what
may be served, what must come from facts, and what is withdrawn.

## 2. What is deployed

Revision 1 assumed the deployed consult path was the waiter example. It is not.
`infra/terraform/root/terraform.tfvars:14-16` runs `python -m neurons.server` for the
`nano` brain, and ai-waiter-pro calls `/v1/brains/nano/consult/recall`
(`.agents/tasks/brain-redeploy/plan.md:4-8`). The deployed store is the core's
`ConsultBrain` (`neurons/consult.py`). `examples/waiter_brain/answer_memory.py` is a
demo with a near copy of the same key logic.

Most of what revision 1 proposed already exists in `ConsultBrain`: policy as declared data
(`never_labels`, `refuse_answers_mentioning`, `refuse_answers_matching`, `check_answers`),
outcome evidence, host-driven audit sampling, and state in the logged graph under a lock.
The target below is therefore a delta on `ConsultBrain`, not a new design.

## 3. Defects, verified first-hand by the reviewer

1. **The answer key can serve the answer to a different question. Both stores.**
   The key sorts labels and content words (`neurons/consult.py:179, 196`;
   `answer_memory.py:94, 99`). "Is the Croque Madame bigger than the Avocado Toast?" was
   learned, and the swapped question came back as a HIT with the first answer. Same for
   "lunch cheaper than dinner". In the core this happens with and without the restaurant
   pack. No test pins it.
2. **The gate does not screen what the host is about to say.** `ConsultBrain` screens
   only learned answers (`_screen`, `_refused`). There is no public operation that checks
   a host model's draft against declared policy on a MISS. That is use case C, and it has
   no API.
3. **Answers with no version and no TTL never expire.** `ttl_seconds` is optional
   (`neurons/consult.py:360-393`); "Is the terrace open today?" is served indefinitely.
4. **Policy is only as good as the pack loaded.** With `examples/packs/restaurant.json`
   the core refused all six unsafe claim texts tried. With no policy it learned all of
   them. Whether the pack is loaded on `nano`, and whether the host sends labels so
   `never_labels` can fire, is **not verified** (the redeploy smoke test sends none).
5. **The demo store diverges.** The waiter's `AnswerMemory` filters claims with EN/ES
   regexes in code, learns "It has no nuts and is fine for vegans." and a French
   gluten-free claim, has no wired auditor (`server.py:393-395`) and keeps session state
   in an unlogged, unlocked graph. It is not deployed, but it is what the README shows.
6. **Concept sprawl.** `AnswerMemory`, `ConsultBrain`, `KnowledgeBrain`, `TrustBrain`
   claims and LEARNED synapses each hold "what we know" with their own trust rules.

Also noted: the core carries stopword and describe-word lists in code
(`neurons/consult.py:158-159`). That is language knowledge, not business knowledge, but
it sits in tension with "the core never parses meaning".

## 4. Target: changes to `ConsultBrain`

Constraints kept: stdlib-only core that never calls a model, deterministic over an
append-only log; constraints read facts only and beat learning; unknown fails closed; no
business knowledge in code.

| # | Change | Why |
|---|---|---|
| 4.1 | **Order-preserving key.** Keep content words and labels in the order asked instead of sorted. | Removes the swapped-question wrong hit with no API change. Costs some recall ("spicy is X" vs "X spicy" become two keys), which is the right side to err on. |
| 4.2 | **Screen operation.** A public `screen(text, session)` reusing `_screen`, exposed over HTTP and MCP, returning allow or the refusing rule. | Gives use case C an API: the host checks its model's draft before saying it. Makes "vetoes of the host's draft" countable. |
| 4.3 | **Learnable by declaration, default no.** A `learnable_labels` allowlist in policy; a learn without a `version` must carry a TTL. Keep the answer-side checks. | Fail closed. An intent allowlist alone would not stop "and it's gluten-free" inside a describe answer, so the existing answer screening stays. |
| 4.4 | **Demo onto the core.** The waiter example hosts `ConsultBrain`; delete `AnswerMemory` and its regexes. | One store, one set of rules, and the README demonstrates what is deployed. |

Dropped from revision 1 after review:
- **Host-supplied role slots.** It reintroduces a structured contract the owner already
  removed, and a wrong role from the host is a wrong hit the core cannot see. 4.1 fixes
  the same defect for about ten lines.
- **Aliases learned from "same answer confirmed".** Two different questions can share the
  answer "Yes", and the confirmer would be the host's model agreeing with itself. A
  paraphrase MISS is already learned under its own key with its own counters.

## 5. What to stop

- Brain-as-a-Service as a multi-tenant product, until there is a named partner corpus
  (the council's own condition; still unanswered).
- Further work on decay tuning, the E0-E5 ladder and knowledge reuse.
- Cost-saving claims in the README, MVP and functional documentation.

## 6. The test that decides whether even this is worth it

On real ai-waiter-pro traffic, over a fixed window:
1. share of turns that are learnable by declared policy and repeat at least once;
2. `wrong_rate_upper_95` on served learned answers;
3. count of host drafts refused by `screen`.

If (1) is small, drop learned answers and ship the screen and audit trail alone.
If (3) is near zero, the gate has no buyer in this domain.

## 7. Order of work

| Step | Change | Notes |
|---|---|---|
| 0 | Check `nano`: is the restaurant pack loaded, does the host send labels (`python -m neurons.pack plan`). | Read-only. Tells us whether defect 4 is live. |
| 1 | 4.1 key order, 4.3 TTL and allowlist, 4.2 screen. Tests for the swapped question, the terrace answer, and a refused draft. | Touches `neurons/consult.py`, `neurons/server.py`, `neurons/mcp.py`, the pack schema. Changes the key format: stored answers are orphaned (re-learned on next MISS) and tests asserting key strings change (`tests/brain/test_consult*.py`, `test_pack.py`, `tests/server/test_consult_api.py`). Needs a harness task with `neurons/` in scope. |
| 2 | 4.4 demo onto the core. | Removes `tests/test_answer_outcomes.py`-style duplicates or re-points them. |
| 3 | Section 6 on real traffic; decide. | Needs the host to call `screen` and post outcomes. |
