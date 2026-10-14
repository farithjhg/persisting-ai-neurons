State: COMPLETE
Step: 6/6 — Base: claude/amazing-pasteur-96iu4t@47c8856fc58e511fd9f89787a5ece8b4eeb550a1
Previous task (design audit) COMPLETE; its harness files are in git history at 47c8856.
Last verify (step 0): dod.sh run before any work — FAILS as expected:
  "DOD FAIL: waiter_brain.privacy.mask is not importable: No module named 'waiter_brain.privacy'"
Reviewer (step 0): n/a
Approval: the human chose option 3 in chat ("go with option 3"): proceed with the gate NOT armed; the protocol is
  followed manually (reviewer after each step, commit only after APPROVE, COMPLETE only with dod.sh green and a
  final APPROVE).
Last verify (step 1): test_privacy.py first FAILED (errors=1: module missing), then "Ran 8 tests ... OK";
  full suite OK.
Reviewer (step 1, round 1): REJECT — rejections 1/3 — blocking: a card followed by more digits (CVV, expiry)
  wasn't masked at all. Fixed: cards are found as any whole-group span of 13–19 Luhn-valid digits inside a digit
  run; also double spaces and dots as separators, a linear email regex, dates/year ranges no longer phones, exact
  assertions, boundary tests (13/19/12/20 digits, card+CVV/expiry, two cards), timing tests (4,000-char budget and
  a linear-scaling check; a 40k-char/0.5s test was flaky under load and replaced).
Last verify (step 1, round 2): the new tests FAIL against the rejected version (see below), and pass now:
  test_privacy 14 tests OK (corrected: earlier written as 15); full suite "Ran 127 tests ... OK" six runs in a row.
Reviewer (step 1, round 2): REJECT — rejections 2/3 — blocking: a number typed before a card could leave the
  card's last group(s) visible (~10% of cases): the scan took the leftmost valid span and never looked back.
  Fixed: every Luhn-valid whole-group span is a candidate; overlapping candidates form a cluster and the whole
  cluster is masked; when a cluster has a standard card layout (one block, 4-4-4-4, 4-6-5, 4-6-4, 4-4-4-4-3),
  short 1-3-digit groups outside it are kept (quantities, table numbers). Separators: dash/dot and up to 3
  spaces/tabs/newlines. Known limits documented in privacy.py (glued digits; long grouped numbers may be masked).
Last verify (step 1, round 3): new tests FAIL against the round-2 version (9 failures), pass now: test_privacy
  18 tests OK; full suite "Ran 131 tests ... OK" 3 runs. Own fuzz: 20,000 random cards (6 layouts, 8 separators,
  11 prefixes, 9 suffixes) → 0 leaks; 17 of ~2,200 "2 cokes" suffixes lost their "2" (accepted: privacy first);
  no ordinary message changed; 40k adversarial chars ≤ 0.35 s.
Reviewer (step 1, round 3): APPROVE — rejections 2/3 — 0 leaks in 140,000 fuzzed standard-layout/block cards
  (round 2 leaked ~50% of the same fuzz). Accepted minor issues, for a follow-up (not changed after approval):
  (a) a card typed in a non-standard layout (4-4-4-3, 4-4-4-2-2) right after a 4-digit number can show its last
      2–4 digits (~1% of such fuzz, well under 0.1% of realistic card messages); it is ambiguous with
      "quantity + 4-4-4-4 card", which the refinement deliberately keeps;
  (b) the phone pattern over-masks some ordinary text ("2026-10-13 20:30", "Order 12 13 14 15"): errs to privacy;
  (c) the random-context test covers 4-4-4-4 only.
Step 1 committed.
Human decision: "Finish the current task" — the brain-independence review starts after this task is COMPLETE.
Last verify (step 2): 3 new WaiterMasksTest tests FAILED first (LLM request, log+snapshot, transcript), then
  test_privacy "Ran 22 tests ... OK"; full suite "Ran 135 tests ... OK" twice. Waiter.handle is the only path for
  guest text into the brain (server POST /visits/<id>/messages calls it; grep shows no other caller of
  nlu.understand or of _say for the customer).
Reviewer (step 2): APPROVE — rejections 0/3 — real server driven over HTTP: no card/phone/email in brain/, logs,
  archive or admin reads; understanding unchanged across 470 literals. Minor issues carried into step 3 (same
  files): (a) POST /visits stores the "table" value unmasked (a card number there reached events.jsonl);
  (b) "my card is [card]" is understood as payment and closes the visit at €0.00 (pre-existing, but masking now
  puts "card" in every card mention). Simulator stdout prints raw simulated text (not the brain's files; no fix).
Step 2 committed.
Plan update (step 3): also fix (a) and (b), with tests seen failing first.
Last verify (step 3): new tests written first FAILED: test_kitchen "Ran 11 tests ... FAILED (failures=4, errors=4)",
  test_nlu "FAILED (failures=8)" (subtests). After the change: test_kitchen 11 OK, test_nlu 5 OK; full suite
  "Ran 148 tests ... OK"; simulate.py and demo.py exit 0. One test scenario corrected (not weakened): "The steak
  is overcooked" with a pending pairing suggestion is read as re-ordering the steak (pre-existing, out of
  scope), so the complaint test declines twice and then says "It's overcooked". Own review: dropped the phrase
  "a member of" ("A member of our party is allergic to nuts" must stay declare_allergy; test added).
Reviewer (step 3, round 1): REJECT — rejections 1/3 — blocking: (1) call_staff ran before declare_allergy, so
  "Nuts. Can I speak to a human?", "No nuts for me, can I talk to a real person?" lost the allergy (rules and LLM
  merge); (2) the Waiter.handle pay->ask_bill downgrade for "[card]" was untested (LLM path). Minor: bare-noun
  STAFF_PHRASES false positives ("your staff are lovely", "enough for a person"...); call_staff swallowed orders
  and questions; weak negatives; no LLM-path call_staff tests.
  Fixed: request-shaped detection (verb + fillers + human/person/staff/manager/waiter); `Intent.staff` flag so an
  order or question in the same message is answered and staff called too; call_staff carries the declaration
  the declare_allergy branch would make; LLM merge keeps a request for a person the LLM missed; a trailing "?"
  or leading can/could belonging to the staff request doesn't make it a question.
Last verify (step 3, round 2): new tests FAILED first: test_kitchen "FAILED (failures=6)", test_nlu
  "FAILED (failures=12, errors=5)"; now full suite "Ran 156 tests ... OK" twice; simulate/demo exit 0. Mutation:
  removing the pay->ask_bill downgrade makes test_an_llm_pay_on_a_typed_card_does_not_close_the_visit FAIL.
Reviewer (step 3, round 2): REJECT — rejections 2/3 — blocking: ignoring the trailing "?" when a person is asked
  for turned "Nuts, two brownies, and can I see the manager?" (allergy question open) from ask_allergens into an
  order of nut brownies. Minor: "Here you go, can I speak to the manager?" closed the visit and lost the alert;
  verb+filler false positives (need/want, "waiter's", "the person next to me"); "get me the waiter" missed.
  Fixed: the "?"/can/could leniency applies only when no allergen is named (it stays a question); pay + a request
  for a person shows the bill and keeps the visit open with the alert; verbs need/want and fillers one/to/with
  dropped, me/us added, a possessive or "next to" after the person doesn't count.
Last verify (step 3, round 3): new tests FAILED first: test_kitchen "FAILED (failures=2)", test_nlu
  "FAILED (failures=11)"; now full suite "Ran 159 tests ... OK" twice. Own before/after intent diff over 708
  probes (every string literal in tests/, customer.py, demo.py, simulate.py, with and without the allergy question
  open): every change is intended ([card] no longer pay, call_staff recognised, mixed messages keep their order or
  declaration); no declaration lost.
Reviewer (step 3, round 3): REJECT — rejections 3/3 — blocking: the "?"/can/could leniency checks only named
  allergens, but ask_allergens also fires on allergy words and safety words ("safe", "ok for me"). So "Could you
  call the waiter? Could I have the prawns, is it safe for me?", "Can I see the manager, can I get a salad, are
  they ok for me?" and "Two brownies, is that safe for me? Can I speak to a human?" now ORDER the dish (HEAD:
  ask_allergens, nothing ordered); 4,608 of 37,944 fuzzed messages. Minor: 5,760 went ask_allergens ->
  declare_allergy (safe, but the dish question goes unanswered). Reviewer's proposed fix:
  lenient = staff and not (allergens or allergy_words or safety_words), with the three messages as tests.
  Named-allergen fuzz (47,448 messages): no declaration lost, no unsafe order, no visit newly closed.
Step 3 NOT committed: the work stays staged in the working tree (no APPROVE).
Next action (was): the human decides (see chat). Not fixed, per the protocol's 3-rejection rule.
Human decision: "go with option 2" — drop the "?"/can/could exception entirely (the source of all three
  rejections), so asking for a person never changes what counts as a question. Unblocked by the human; review
  round 4 on that change.
Last verify (step 3, round 4): question detection is again identical to HEAD (only a comment added). Tests
  updated to the decided behaviour (unapproved step-3 tests only, no base test touched): "Two Estrellas and can I
  see the manager?" is now describe + staff (nothing ordered); the order+staff test uses "Two Estrellas please,
  and get me the waiter". The reviewer's three round-3 messages added as tests (ask_allergens, nothing ordered).
  Mutation: putting the round-3 leniency back makes 8 tests FAIL; without it full suite "Ran 160 tests ... OK"
  twice.
Reviewer (step 3, round 4): APPROVE — after the human's option-2 decision — fuzz vs HEAD over 47,448 named-allergen,
  37,944 safety-word and 32,544 LLM-merge messages: 0 declarations lost, 0 new order lines, 0 visits newly closed;
  160 tests OK. Minor (accepted): "Two Estrellas and can I see the manager?" orders nothing (decided trade-off; a
  follow-up could say the order wasn't placed); rare verb+filler edge cases (alerts only); with the LLM answering
  call_staff, items in that message are not ordered (safe). The option-2 decision is the human's chat message.
Step 3 committed.
Last verify (step 4): new TicketTest/RealServingTimeTest FAILED first: test_kitchen "FAILED (errors=13)" (the one
  pass is the control "without a kitchen report the simulated time stays"); now full suite OK twice; simulate.py
  and demo.py exit 0. Tickets are visit-owned ids (visit:NNNN:tNNN), so store_away/recall/forget take them along
  with no orchestrator change; TicketMemoryTest guards this (passes by design; mutation to a "ticket:" prefix
  makes 2 tests FAIL). Moves: new -> preparing|served, preparing -> served; anything else TicketConflict;
  cancelled only via an allergy cancellation. served sets the order line's served_at (served_reported=True).
  Known limit (documented for step 6): a ticket left "preparing" past the simulated time doesn't hold back the
  check-back; only a "served" report replaces the simulated time.
Reviewer (step 4): APPROVE — rejections 0/3 — 14 new tests error against HEAD's waiter.py; 6 mutations each
  caught; every allergy-cancellation path cancels the ticket; no ticket for a refused dish; compaction+restart
  keep ticket state. Minor, carried into step 5: (1) a check-back can come before a slow kitchen's dish (ticket
  new/preparing past the simulated time): hold it back; (2) an allergy cancellation turns a served ticket into
  cancelled, losing "served"; (3) tests for cancelling via declare-alongside-another-intent and of a preparing
  ticket. Pre-existing, not fixed: "A cola please, and I'm allergic to nuts" doesn't order the cola (safe).
Step 4 committed.
Plan update (step 5): also fix minor issues (1)-(3) above, with tests seen failing first.
Last verify (step 5): new tests FAILED first: test_kitchen "FAILED (failures=3, errors=8)" (StaffApiTest and the
  --staff-token/env test error: no staff_token/parse_args; the check-back and dessert hold-back and "a served
  ticket stays served" fail). Two cancellation-path tests (declaration alongside another intent; a preparing
  ticket) pass as guards: those paths already worked (reviewer's probe). Now full suite "Ran 188 tests ... OK"
  twice; simulate.py and demo.py exit 0. dod.sh: every check passes except "README.md doesn't document the staff
  API" (step 6).
  Design: waiter_brain/staff.py (routes + its own token check; 403 without a configured token, 401 wrong; the
  admin token is not accepted); serve(..., staff_token=); --staff-token / WAITER_STAFF_TOKEN via parse_args().
  Hold-back applies only while a ticket is "preparing" (kitchen engaged): holding on "new" too would break the
  simulated fallback for a restaurant that never uses the kitchen screen. Covers check-back, dessert offer,
  _main_in_progress, and the bill offer after dessert.
Reviewer (step 5, round 1): REJECT — rejections 1/3 — blocking: the bill hold-back (dessert preparing) and the
  awaiting_kitchen term in _main_in_progress had no test that fails without them. Minor: PLAN said new/preparing;
  weak token test (endswith mutation passed); no URL-encoded id test; empty ?status= listed all; the hold can stall
  a visit indefinitely.
  Fixed: the bill-hold test exposed that the check was dead code (ordering a dessert moves the stage to BILL, and
  _bill_when returned True for BILL before reaching it): the hold now comes first. _main_in_progress tested via a
  drink ordered in the dessert stage ("I'll have that out to you shortly"). The hold is capped (3x the dish's
  preparation time, 45 min at least). Exact-token 401 cases, percent-encoded ids, ?status= -> 400. PLAN.md
  step-5 line corrected (preparing only, and the cap).
Last verify (step 5, round 2): new tests FAILED first (test_kitchen "FAILED (failures=4)"); mutations, each
  caught: bill hold, _main_in_progress hold, compare_digest->endswith (5 failures), either unquote, blank status,
  no cap, check-back hold, dessert hold. Full suite OK twice; dod.sh only fails on README (step 6); simulate.py
  and demo.py exit 0.
Reviewer (step 5, round 2): APPROVE — rejections 1/3 — 15 mutations each caught; simulate.py and demo.py
  transcripts identical to HEAD without a kitchen (only QR tokens/temp paths differ). Minor, for the step-6 docs:
  the hold cap counts from ordered_at (3x prep, 45 min at least); after the cap the service continues but the
  check-back is skipped and the ticket stays "preparing" in the staff list. Pre-existing (not changed): without
  a kitchen the bill is offered ~3 min after a dessert is ordered.
Step 5 committed.
Last verify (step 6): before: dod.sh "DOD FAIL: README.md doesn't document the staff API"; after: "DOD PASS"
  (exit 0). README: masking (step 0 of each message), kitchen tickets and real serving time, staff API section,
  new exceptions, a Staff API column in the status codes, privacy and staff-channel scenarios (every cited test
  exists), known limits from the step 3-5 reviews, layout, 193 tests (matches the suite). DESIGN_AUDIT.md: status
  note that changes 1 and 2 are implemented (verdicts left as audited).
Reviewer (step 6): APPROVE — rejections 0/3 — endpoints, fields, codes, move rules, hold-back cap, cited tests
  and test count verified against the code.
Reviewer (final, full diff vs Base 47c8856): "FINAL: APPROVE" — new tests against Base code: "Ran 172 tests ...
  FAILED (failures=22, errors=68)"; tests/ diff vs Base "3 files changed, 855 insertions(+)", 0 lines removed;
  protected files diff empty; GOAL.md and dod.sh unchanged since 9db2f44; end-to-end allergen probes hold.
Final verify: `bash .harness/dod.sh` -> "DOD PASS", exit 0; full suite "Ran 193 tests ... OK".
Follow-ups (minor, not changed after approval):
  - README says times/dates are left alone, but "2026-10-13 20:30" -> "[phone]:30" (accepted step-1 issue b):
    name the date+time case in the known limits.
  - DESIGN_AUDIT note: R26 "IMPLEMENTED for card numbers, phone numbers and email addresses" (scope).
  - No test that the staff token is refused by the admin API (true in code).
  - Waiter.staff_alerts() reads without the graph lock (read-only; wrap it).
  - No test that marking served a ticket of a closed visit is harmless (benign in code).
  - From earlier steps: step-1 masking minor issues (a)-(c); "A cola please, and I'm allergic to nuts" doesn't
    order the cola; without a kitchen the bill is offered ~3 min after a dessert is ordered.
Next action: none for this task. Next task (queued by the human): /harness review of brain independence.
