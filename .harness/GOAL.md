# Goal

Make sure that no single classification by Claude causes a lasting effect without a deterministic check: a payment,
a table's "no allergies" and a dish's popularity change only when the keyword matcher or the waiter's own rules
agree. Found in the review of deterministic vs probabilistic code in the core.

## Scope

May change:
- `waiter_brain/llm.py` (the merge of Claude's answer with the keyword matcher's), `waiter_brain/waiter.py`,
  `waiter_brain/consolidation.py`
- New tests in `tests/` (e.g. `tests/test_corroboration.py`); existing tests only to add cases
- `README.md` (main flow, understanding failures, validated scenarios, known limits)

Must not change:
- The allergen guarantees: `waiter_brain/safety.py`, `waiter_brain/recommender.py`, and every existing test (none
  removed, renamed or weakened)
- The brain: `neurons/` (this is use-case code; the brain has no probabilistic code)
- The keyword matcher's own behaviour (`waiter_brain/nlu.py`): when Claude is off or fails, the waiter behaves
  exactly as today
- `.claude/`, `requirements.txt` (no new dependencies)

## Non-goals

- Mistakes the keyword matcher makes on its own (e.g. "can I pay by card?" heard as a payment): deterministic, and a
  separate task
- Learning that ignores how much evidence it has, exploration, logging disagreements (review findings 4-6)
- A real payment integration

## Interfaces (frozen, so the Definition of Done can test them)

- **Payment needs agreement.** When Claude classifies a message as `pay` and the keyword matcher doesn't hear a
  payment, the intent becomes `ask_bill`: the bill is shown with "How would you like to pay?" and the visit stays
  open. A payment both hear closes the visit as today.
- **"No allergies" needs agreement.** Claude's "no allergies" counts only if the keyword matcher hears it too. This
  covers the `no_allergies` intent, the `no_allergies` flag on another intent, and `reject`/`skip` while the allergy
  question is open. Without agreement, the intent becomes `confirm_allergies` and the waiter asks again: the reply
  contains "Just to be sure", `allergy_check` stays `pending` and `allergy_question_open` is `True`. A flag on
  another intent is dropped and the rest of that intent is handled as today.
- **Feedback without a sentiment is neutral.** A `feedback` intent with no sentiment is recorded with
  `sentiment="neutral"`. It changes no popularity when the visit is learned from, raises no staff alert, and the
  reply doesn't claim the guest is enjoying the dish.

## Acceptance criteria

1. **Payment.** Claude hears `pay` in "I think we're ready to settle up" and the keyword matcher doesn't: the visit
   stays open, and the reply shows the bill and asks "How would you like to pay?". Then "Card" (both hear a payment)
   closes the visit as paid. A payment both hear, sent without asking for the bill first ("Here you go"), still
   closes the visit.
2. **No allergies.** Claude hears "no allergies" in "Nobody here is allergic to anything" and the keyword matcher
   doesn't: the waiter asks again ("Just to be sure"), and `allergy_check` stays `pending`. Then "No allergies"
   records `none`. The same holds for an order carrying Claude's `no_allergies` flag (the order is placed and
   `allergy_check` stays `pending`), and for Claude's `reject` while the allergy question is open. "None of us,
   thanks" (both hear it) records `none` straight away.
3. **Neutral feedback.** Claude classifies "The steak was certainly interesting" as feedback with no sentiment: no
   staff alert, the reply doesn't say "enjoying", the feedback is recorded as `neutral`, and after payment the
   ribeye's popularity is that of an order alone (+0.1). Positive and negative feedback still learn +0.3 and −0.5.
4. **Nothing weakened.** Every test that existed at the base commit still exists and passes; the suite grows; no
   new third-party import; `neurons/`, `nlu.py`, `safety.py`, `recommender.py` unchanged; `simulate.py` and
   `demo.py` still run; README.md documents the agreement rule.
