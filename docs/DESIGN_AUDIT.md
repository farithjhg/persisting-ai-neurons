# Design audit: the code against the original proposal

This audit compares the current code with the original design proposal for the virtual waiter, requirement by
requirement, and lists the code changes needed to close the gaps. The requirements (R01–R33) are frozen in
`.harness/GOAL.md`: the three kinds of memory, the flow of a visit, facts vs experience, the backend parts, the
AI-NEURON lessons the proposal said it would reuse, the project vision, and the open questions it raised.

## Summary

Written in step 4, once every requirement has been audited.

## Method

**Base.** Branch `claude/amazing-pasteur-96iu4t` at commit `8d228ee`. No code was changed for this audit.

**How each requirement was checked.**

1. Find the code path that implements it and read it. Every verdict cites the lines as `path:line`.
2. Find the test that exercises it, when there is one.
3. Where reading the code left doubt, run a probe: a short script that drives the real waiter and records what
   actually happens. The observed result is quoted in the row's Notes column. Probes don't modify the
   repository. The ones used:
   - **Service stages:** list the stages and order a dessert before anything else (R10, R11).
   - **Asking for a person:** a customer asks to speak to a human (R24).
   - **Personal data:** a customer types a card number and a phone number; check whether they reach the LLM
     request and the log on disk (R26).
   - **Money:** inspect the type and arithmetic of bill amounts (R15).
   - **Imports and limits:** search for a point-in-time replay, for imports outside the standard library, and
     for any limit on LLM calls (R18, R27, R30).
4. Judge the requirement as the proposal stated it, not as later decisions reshaped it. When a later decision
   intentionally changed a requirement, the verdict is DIVERGES and the decision is recorded under
   "Intentional divergences".

**Verdicts.**

| Verdict | Meaning |
|---|---|
| IMPLEMENTED | Built as proposed, with evidence in the code (and usually a test) |
| PARTIAL | Built, but part of what the proposal described is missing |
| DIVERGES | Built differently from the proposal, or contrary to it |
| MISSING | Not built |
| DEFERRED | An open question the proposal raised, tracked but deliberately not built yet |

Two tie-break rules: a requirement that is both built differently and incomplete is DIVERGES, with the gap in
its notes; an open question that is neither tracked nor decided is MISSING.

Every PARTIAL, DIVERGES or MISSING requirement has an entry under "Changes needed", with files, effort
(S = under a day, M = a few days, L = a week or more) and risk. For an intentional divergence that should stay
as it is, the entry says so: "keep as is", with the effort and risk of keeping it.

## Requirement-by-requirement

| Id | Requirement | Verdict | Evidence | Notes |
|---|---|---|---|---|

## Changes needed

Written in step 4.

## Intentional divergences

Written in step 4.
