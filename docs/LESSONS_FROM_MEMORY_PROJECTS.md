# Lessons from AI memory projects

What Hippo, HippocampAI, HippoRAG and GPTCache/vCache do that the Neurons don't, and which of those ideas are worth bringing in.
Each idea is checked against the current code. Status: proposal 1 is implemented; the others are proposals.

## Sources

| Project | What it is | Where |
|---|---|---|
| Hippo | Memory for coding agents. TypeScript and SQLite, BM25 retrieval, memories decay and are strengthened by use | github.com/kitfunso/hippo-memory |
| HippocampAI | Memory platform: Qdrant, Redis, Postgres, Celery, consolidation by LLM | github.com/rexdivakar/HippocampAI |
| HippoRAG 1/2 | Research retrieval method: knowledge graph and Personalized PageRank | github.com/OSU-NLP-Group/HippoRAG, arXiv 2405.14831, 2502.14802 |
| GPTCache, vCache | Semantic caches in front of an LLM. vCache adds a per-entry correctness bound | github.com/zilliztech/GPTCache, arXiv 2502.03771 |

All four supply context to the LLM or skip a call by similarity. None of them answers *instead of* the LLM while enforcing hard rules, which is what the Neurons do.
So the useful lessons are about **mechanisms**, not architecture.

## The two findings that drive the ranking

1. **Hippo's own ablations:** passive time decay scored the same as no decay, and the "sleep" step lowered LongMemEval hit@5 by 3.6 points.
   The two things that measurably helped were **outcome feedback** (marking a memory right or wrong) and **strengthening on retrieval**.
   The Neurons have a careful decay model (`neurons/graph.py:330-351`) but neither of those two:
   - `activate()` records use without changing weight (`neurons/graph.py:164-174`).
   - `reinforce()` is only called from consolidation.
   - Learned answers have no feedback or hit counters at all (`examples/waiter_brain/answer_memory.py:125-176`).
2. **vCache's measurement:** for cached LLM answers, correct and incorrect hits have nearly the same similarity distribution (means 0.84 vs 0.85). The best threshold per entry ranges from 0.71 to 1.0.
   **No global similarity threshold is safe.** Matching a cached answer to a reworded question is only safe with per-entry evidence that the answer is correct.
   This protects the Neurons' main promise: what the brain answers without the LLM is right.

## Proposals, ranked

### 1. Outcome evidence on learned answers (from Hippo and vCache)

**Status: implemented.** Proposal 1 is built in `examples/waiter_brain/answer_memory.py` and `consult.py`, with `POST /consult/outcome` and MCP `waiter_consult_outcome`, and is tested offline in `tests/test_answer_outcomes.py`. What was built differs from the proposal text below in five ways:
- **Where outcomes come from.** The host reports them explicitly with the `learn_key` (`guest`, `staff` or `audit`). The waiter's free-text feedback is not mapped to an answer, because "that was wrong" can't be tied to one learned answer reliably.
- **`KnowledgeBrain.feedback` is unchanged.** Feedback is not factual authority there.
- **Withdrawal rules.** No standing is halved, and there is no strict/other split. An answer is withdrawn on a staff correction, on `wrong − confirmed ≥ 1` (every answer), or on two wrongs less than 30 days apart.
- **The audit runs inline, not in the background.** It happens before the turn returns. If the auditor agrees, the HIT reports `llm_calls=1`; if it disagrees, the turn is a MISS that serves the auditor's answer.
- **The auditor is injected by the host.** It is not yet wired to a model in the server CLI.

**Gap.** Once a learned answer exists, it is served until the menu fingerprint changes or someone calls `forget` (`answer_memory.py:112-119, 161-167`).
- Nothing records whether it was right.
- Nothing ever checks it again.
- One bad LLM answer is served forever.

**Bring:**
- **Per-entry counters, written to the log:** `served`, `confirmed`, `wrong` and `last_served`. Feed them from the existing feedback paths: guest feedback and staff correction in the waiter, and `KnowledgeBrain.feedback` in the generic brain.
- **Hippo's `netWrong` rule:** each net wrong mark halves the entry's standing. At `wrong − confirmed ≥ 1` on a strict topic, or ≥ 2 otherwise, the entry is withdrawn and the next ask goes to the LLM.
  This mirrors the trust ladder's withdrawal rules (`neurons/trust.py:254-270`). Reuse those rules rather than inventing a second set.
- **vCache-style audit sampling:** with probability `p` (high for new entries, falling as `confirmed` grows), a HIT also calls the LLM in the background and compares the two answers.
  - The result is logged as `confirmed` or `wrong`.
  - The cost is bounded and visible in `/consult/metrics`, which gains `audits` and `audit_disagreements`.
- **Report** `wrong_rate` with the Clopper-Pearson bound the pilot already uses (`examples/pilot/report.py`).

**Why first:** it turns "the brain never makes things up" from a design claim into a measured number. That number exists only once a host reports outcomes or an auditor is wired in. It is also the precondition for proposal 3.

### 2. Evidence-aware ranking (from Hippo's strength formula)

**Gap.** README, Known limits: one +0.5 accept can make a learned pairing outrank the sommelier's choice the next evening. Ranking uses the weight and ignores how many episodes back it (`README.md:610`, `neurons/episodes.py:623-631`).
The evidence counts already exist on every LEARNED synapse (`evidence {"+","-"}`, `graph.py:78-91`).

**Bring:**
- Scale the learned term by confidence in its evidence before adding it to the prior. Use a Wilson lower bound on `(+, −)`, or Hippo's `1 + 0.1·log2(n+1)` boost with an outcome factor `1 + 0.5·(pos−neg)/(pos+neg+1)`.
- One accept then moves the ranking a little, and five consistent episodes move it a lot.
- Hippo's `rewardFactor` also lengthens the half-life of synapses that keep being confirmed. It is a one-line change in `effective_weight`.

Small, local, fully deterministic, and it closes a documented limit.

### 3. Reworded questions, gated by evidence (from Hippo BM25, GPTCache, vCache)

**Gap.** A learned answer is found only by exact key: `items|sorted content words|lang` (`answer_memory.py:95-100`). "is it spicy" and "how hot is it" are different keys, so the second one costs an LLM call.
`KNOWLEDGE_REUSE.md:41` deliberately makes no claim to recognise rewordings.

**Bring:**
- A stdlib BM25 index (k1 1.5, b 0.75, Hippo's parameters) over the stored question topics, plus the graph's alias lexicon. It is used **only to propose candidates**.
- **Serving rule:**
  - An exact key is served as today.
  - A reworded match is served only if the entry has passed proposal 1's evidence bar (enough `confirmed`, no `wrong`) **and** has the same item IDs.
  - Otherwise it becomes `reason`, and the candidate answer goes to the LLM as context. That still saves tokens, but not the call.
- Never apply this to allergen or other rule-bearing topics. Those stay fact-only, as today (`answer_memory.py:78`, `safety.py`).
- Measure it in the pilot replay: hit-rate gain against change in wrong-rate. Keep it off by default until a run passes.

Embeddings are not required. If they come later, follow HippocampAI's pattern and fuse rankings with RRF (k = 60); vectors are just another way to propose candidates.

### 4. Ranking by graph spreading (from HippoRAG)

**Gap.** Traversal follows fixed relation sequences (`graph.py:355-360`) or `query_graph` hops (`neurons/query.py:156-203`). There is no way to answer "what fits *this table*" by combining several signals at once, such as a dish, a declared preference and what the table already ordered.

**Bring:** Personalized PageRank, about 30 lines of stdlib. HippoRAG's ablations show it beats seeds alone (R@5 56 → 73) and beats plain 1-hop expansion.
- Seeds are the matched neurons, each weighted by specificity `1/df`, so rare matches count more than common ones.
- Restart probability 0.5 keeps the walk within 1–2 hops.
- Per-relation multipliers on synapses.
- **Constraint edges are excluded from the walk**, and the constraint veto still runs afterwards. Spreading only ranks; it never makes a vetoed item reachable.
- If no seed matches, return `reason` (HippoRAG falls back to dense retrieval; the Neurons fall back to the LLM).

**Candidate use:** `suggest` scoring and `query_graph` candidates, behind a flag, measured with the existing suggestion-acceptance signals.

### 5. Validity windows and "as of" (from HippocampAI's bi-temporal facts)

**Gap.** Knowledge has `valid_until` only (`neurons/knowledge.py:263`). FACT neurons have no validity at all, so "the menu changes on Monday" has to be applied by hand on Monday.

**Bring:**
- `valid_from` on knowledge items and on FACT props. A future-dated fact is stored but not yet served.
- An `as_of` parameter on `resolve` and `query_graph`.
- System time comes free from the event log (`seq` and timestamp per event), so "what did the brain believe on date X" is a replay up to that point. HippocampAI needed a separate store for this.
- "Latest value per key" already exists through `supersedes` (`knowledge.py:280-290`).

### 6. Write-time contradiction check (from Hippo `conflicts.ts`)

**Gap.** Knowledge catches conflicts on the *same* key (`knowledge.py:211-213, 248-260`). Two learned answers or candidates under *different* keys can contradict each other unnoticed.

**Bring:** Hippo's deterministic detector, with no LLM:
- The two texts share ≥ 2 distinctive tokens.
- Token Jaccard ≥ 0.5 after removing stopwords.
- A polarity cue appears within the first 40 words: yes/no, always/never, contains/free of, or a negation mismatch.

Match whole words only: HippocampAI's substring check makes "no" match "know".
A hit does not decide a winner. It holds both entries as `conflict` for staff review, the same way knowledge conflicts give `reason` rather than last-write-wins.

### 7. One "why" breakdown per answer (from Hippo `--explain`, HippocampAI `breakdown`)

**Partial today:** veto routes, `ranked` with prior, learned and score, and knowledge evidence descriptors.

**Bring:** one consistent `why` object on every answer and ranking:
- source (fact, learned answer, knowledge item, LLM)
- every scoring term: prior, learned weight, decay factor, long-term floor, evidence multiplier, spreading score
- the constraints evaluated
- for learned answers: `served/confirmed/wrong`

Add GPTCache-style timing per stage (match, rules, LLM) to the server log. That covers part of the "no metrics" gap in `BRAIN_AS_A_SERVICE.md:95`.

### 8. Merging near-duplicate learned answers (from Hippo merge and dedup)

Once proposal 3 exists, near-identical topics for the same items (token Jaccard ≥ 0.35) can be grouped under one canonical entry, with `parents[]` kept in the log. Their evidence counts add up, which speeds up proposal 1's evidence bar. The sources are demoted, not deleted (Hippo's approach), so the merge can be undone.

## What not to bring

- **Changes to time decay.** Hippo measured no gain from decay. The existing model is already more careful than Hippo's (long-term floor, evidence threshold). Put the effort into proposals 1 and 2.
- **Consolidation or recognition filters run by an LLM** (HippocampAI's nightly review, HippoRAG 2's filter). They break determinism and replay. HippoRAG 2's own ablation credits its filter with only about 0.7 points.
- **A global similarity threshold for reusing answers** (GPTCache's default of 0.8). vCache shows it is unsafe; proposal 3 gates by per-entry evidence instead.
- **Qdrant, Redis or Celery.** The stdlib-only design and the event log plus snapshot are strengths. Nothing above needs them.
- **LongMemEval as a target.** It measures recall of past conversation, which is not this product's job. The pilot replay's trusted hit rate and wrong rate are the right metrics.
- **Chat-history importers** (Hippo imports from ChatGPT, Claude and Cursor). They don't fit restaurant or tenant knowledge. A Markdown/FAQ importer that only creates *unpublished* knowledge candidates would fit, but it is low priority.

## Suggested order

Proposals 1 and 2 are independent, small and close documented gaps. Do them first, each as a harness task with tests.
Proposal 3 depends on 1. Proposals 4–8 are independent, can be done in any order, and each should be measured in the pilot replay before it is switched on by default.
