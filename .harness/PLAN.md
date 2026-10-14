# Plan

Task type: **feature** (see the protocol's table). Verify-first: each step writes its test, sees it fail, then
makes it pass. Every step ends with the full suite green.

## Step 1: `privacy.mask`
- What: `mask(text)` for Luhn-valid card numbers, phone numbers and email addresses, with tests for what must be
  masked and what must not (quantities, prices, table numbers, short numbers, a Luhn-invalid 16-digit number).
- Files: `waiter_brain/privacy.py` (new), `tests/test_privacy.py` (new)
- Verify: `python3 -m unittest discover -s tests -t tests -p test_privacy.py` fails first (module missing), then passes.

## Step 2: mask before understanding and storing
- What: `Waiter.handle` masks the text first; the LLM request, the utterance node, the log and the snapshot only
  ever see the masked text.
- Files: `waiter_brain/waiter.py`, `tests/test_privacy.py`
- Verify: a test with a fake LLM client and a brain on disk: card, phone and email absent from the request,
  `events.jsonl` and `snapshot.json`; `[card]` stored. Seen failing before the change.

## Step 3: `call_staff`
- What: the intent in the keyword matcher and the LLM schema; the handler sets `needs_staff` with a reason and
  answers that a person is on the way; resolving an alert clears it.
- Files: `waiter_brain/nlu.py`, `waiter_brain/llm.py`, `waiter_brain/waiter.py`, `tests/test_kitchen.py` (new),
  `tests/test_nlu.py` (add cases)
- Verify: new tests fail first, then pass.
- Added after the step 2 review: mask the `table` value of `POST /visits` / `open_visit`, and don't read a
  masked `[card]` mention as payment (a visit must not close at €0.00 because a guest mentioned their card).

## Step 4: kitchen tickets and real serving time
- What: a ticket node per placed order line (`new`); allergy cancellations set it `cancelled`; transitions
  `new → preparing → served` with impossible moves refused; marking served sets the order line's `served_at`, so
  proactive timing follows the kitchen. Without a report, the simulated time stays.
- Files: `waiter_brain/waiter.py` (or `waiter_brain/staff.py`), `tests/test_kitchen.py`
- Verify: tests for creation, allergies on the ticket, cancellation, transitions, and a check-back 4 minutes after
  a real serving time (well before the simulated 20 minutes). Seen failing first.

## Step 5: staff API
- What: `/staff/tickets`, `/staff/tickets/<id>/preparing|served`, `/staff/alerts`, `/staff/alerts/<visit>/resolve`;
  `serve(..., staff_token=)` and `--staff-token` / `WAITER_STAFF_TOKEN`; 401/403/404/409 as specified.
- Files: `waiter_brain/server.py`, `tests/test_kitchen.py`
- Verify: HTTP tests, seen failing first.
- Added after the step 4 review: while a dish's ticket is `preparing` (not `new`: that would break the simulated
  fallback for a kitchen that never uses the API) past its simulated serving time, the proactive service waits
  for the kitchen, for at most 3x the preparation time (45 minutes at least); a served ticket stays `served`
  when an allergy cancels its line; tests for cancelling via a declaration alongside another intent and of a `preparing` ticket.
  (Files: also `waiter_brain/waiter.py` / `waiter_brain/proactive.py`.)

## Step 6: documentation
- What: README (main flow, staff API, exceptions, validated scenarios); a status note in `docs/DESIGN_AUDIT.md`
  saying changes 1 and 2 are now implemented.
- Files: `README.md`, `docs/DESIGN_AUDIT.md`
- Verify: `bash .harness/dod.sh` fully green.

## Final
Reviewer on the full diff against Base: each acceptance criterion has a test seen failing first, no existing test
weakened, allergen guarantees untouched; `bash .harness/dod.sh` green.
