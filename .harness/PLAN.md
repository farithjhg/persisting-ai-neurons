# Plan

Task type: **bug fix** (see the protocol's table). Each fix starts with a repro test, using a fake Claude client like
`tests/test_llm.py` does, seen failing against the current code; then the root-cause fix; then the full suite.

## Step 1: payment needs agreement
- What: in `LLMUnderstander`'s merge, Claude's `pay` without the keyword matcher hearing a payment becomes
  `ask_bill`.
- Files: `waiter_brain/llm.py`, `tests/test_corroboration.py` (new)
- Verify: repro ("I think we're ready to settle up" closes the visit) fails first, then passes; the "Here you go"
  guard and the follow-up "Card" pass; full suite green.

## Step 2: "no allergies" needs agreement
- What: in the merge, Claude's `no_allergies` (intent, flag, or `reject`/`skip` while the allergy question is open)
  without the keyword matcher's agreement becomes `confirm_allergies` (intent) or is dropped (flag). New
  `Waiter._on_confirm_allergies` asks again with "Just to be sure" and keeps the question open.
- Files: `waiter_brain/llm.py`, `waiter_brain/waiter.py`, `tests/test_corroboration.py`
- Verify: repros (intent, flag, reject while the question is open) fail first, then pass; "None of us, thanks"
  still records `none`; existing `tests/test_llm.py` unchanged and green.

## Step 3: feedback without a sentiment is neutral
- What: `_on_feedback` records `neutral` with a neutral reply and no staff alert; consolidation changes popularity
  only for positive or negative feedback.
- Files: `waiter_brain/waiter.py`, `waiter_brain/consolidation.py`, `tests/test_corroboration.py`
- Verify: the repro (no sentiment learned as +0.3 and "enjoying") fails first, then passes; the positive and
  negative feedback guards pass.

## Step 4: documentation
- What: README: the agreement rule in the main flow (understanding), understanding failures table, validated
  scenarios, known limits (the keyword matcher's own mistakes are not covered).
- Files: `README.md`
- Verify: `bash .harness/dod.sh` fully green.

## Final
Reviewer on the full diff against Base: each repro failed before its fix, root causes fixed (not symptoms), no test
weakened, the keyword-only path unchanged, allergen guarantees untouched; `bash .harness/dod.sh` green.
