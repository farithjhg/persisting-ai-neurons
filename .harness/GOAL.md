# Goal

Implement changes 1 and 2 of `docs/DESIGN_AUDIT.md`: mask personal data before it reaches the LLM or the disk,
and give staff a channel, with kitchen tickets and a way for guests to call a person.

## Scope

May change:
- `waiter_brain/privacy.py` (new), `waiter_brain/waiter.py`, `waiter_brain/nlu.py`, `waiter_brain/llm.py`,
  `waiter_brain/server.py`, `waiter_brain/proactive.py`, `waiter_brain/staff.py` (new, optional)
- New tests in `tests/` (e.g. `tests/test_privacy.py`, `tests/test_kitchen.py`); existing tests only to add cases
- `README.md` and `docs/DESIGN_AUDIT.md` (a status note on what's been implemented since the audit)

Must not change:
- The allergen guarantees: `waiter_brain/safety.py`, `waiter_brain/recommender.py`, and every existing test
  (none removed, renamed or weakened)
- `.claude/`, `requirements.txt` (no new dependencies)

## Non-goals

- Changes 3–12 of the audit (LLM budget, flow graph, COFFEE, money as cents, guest web page, digest, replay…)
- Real payment processing, push notifications, a staff screen or UI, seat-level tickets
- Masking anything beyond card numbers, phone numbers and email addresses

## Interfaces (frozen, so the Definition of Done can test them)

- `waiter_brain/privacy.py` exposes `mask(text) -> str`. It replaces Luhn-valid card numbers (13–19 digits,
  spaces or dashes allowed) with `[card]`, phone numbers with `[phone]` and email addresses with `[email]`.
- `Waiter.handle` masks the guest's text before it is understood or stored, so neither the LLM request nor any
  file on disk ever holds the original.
- A new intent `call_staff` ("can I speak to a human?", "could you call the waiter?") in both understanding
  layers. It sets the visit's `needs_staff`, gives a reason, and tells the guest a person is on the way.
- `serve(waiter, ..., staff_token=None)` and `--staff-token` (or `WAITER_STAFF_TOKEN`). Staff endpoints need
  `Authorization: Bearer <staff token>`; without a configured token they return `403`; a wrong token returns `401`.
  - `GET /staff/tickets[?status=]` → `{"tickets": [{"id", "visit", "table", "item", "name", "qty", "status",
    "allergies", "ordered_at", "served_at"}]}`. `allergies` lists the table's declared allergy names.
  - `POST /staff/tickets/<id>/preparing` and `POST /staff/tickets/<id>/served` → the updated ticket;
    `404` for an unknown ticket, `409` for an impossible move (e.g. a served or cancelled ticket back to preparing).
  - `GET /staff/alerts` → `{"alerts": [{"visit", "table", "reason"}]}` for open visits needing a person.
  - `POST /staff/alerts/<visit>/resolve` → clears that visit's alert.

## Acceptance criteria

1. **Masking.** A guest message containing a card number, a phone number and an email address leaves no trace of
   any of them in the LLM request, `events.jsonl` or `snapshot.json`. The masked placeholders are stored instead.
   Ordinary messages are unaffected: "3 Estrellas please" still orders three.
2. **Kitchen tickets.** Every placed order line creates a ticket (`new`) with table, dish, quantity and the
   table's declared allergies. A dish cancelled because of an allergy marks its ticket `cancelled`. Staff list
   tickets and move them `new → preparing → served` through the token-protected API; impossible moves get `409`.
3. **Real serving time.** When the kitchen marks a dish served, that time drives the proactive service (for
   example the check-back comes 4 minutes after the real serving time). Without a kitchen report, the simulated
   preparation time remains the fallback.
4. **Calling a person.** "Can I speak to a human, please?" is understood as `call_staff` by the keyword
   matcher and is in the LLM schema; it raises an alert listed by `GET /staff/alerts`, which staff can resolve.
5. **Nothing weakened.** Every test that existed at the base commit still exists and passes, the suite grows,
   no new third-party import is added, and README.md documents the staff API and masking.
