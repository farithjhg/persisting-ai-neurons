# Goal

Fix three places where the brain doesn't follow its own idea ("every interaction becomes knowledge that persists and
makes the next guest's service better"), found by running the code: unpaid visits that never close, learning that
follows a guest's words instead of what they did, and long-term memory that a quiet period erases.

## Scope

May change:
- `waiter_brain/waiter.py`, `waiter_brain/orchestrator.py`, `waiter_brain/consolidation.py`, `neurons/graph.py`,
  `neurons/store.py` (only if persistence of the new edge data needs it; `waiter_brain/graph.py` and `store.py` are
  shims and stay as they are), `waiter_brain/server.py` (only to pass the policy through)
- New tests in `tests/` (e.g. `tests/test_learning_signals.py`) and, for the graph's long-term floor, in
  `tests/brain/` on the fake domain; existing tests only to add cases
- `README.md` (main flow, exceptions, scenarios, known limits)

Must not change:
- The allergen guarantees: `waiter_brain/safety.py`, `waiter_brain/recommender.py`, and every existing test (none
  removed, renamed or weakened)
- `.claude/`, `requirements.txt` (no new dependencies)

## Non-goals

- The brain-independence refactor in `docs/BRAIN_INDEPENDENCE.md`
- Learning from questions, kitchen times or misunderstood phrases (noted as opportunities, a later task)
- Returning-customer memory

## Interfaces (frozen, so the Definition of Done can test them)

- `Policy.abandon_after_minutes` (default `240`) in `waiter_brain/orchestrator.py`, and the same default on the waiter as
  `Waiter.abandon_after_minutes`.
- `Waiter.abandon_visit(vid)`: closes an open visit with `status="closed"`, `outcome="abandoned"` and `closed_at`, and
  learns from it (consolidation) exactly once. Raises `VisitClosed` if the visit is already closed. A paid visit gets
  `outcome="paid"`.
- `Orchestrator.cycle()` abandons every open visit quiet for at least `abandon_after_minutes` and reports them under
  the new key `"abandoned"`; they are then stored away and forgotten like paid visits.
- `Waiter.scan(token)`: if the table's open visit has been quiet for at least `abandon_after_minutes`, it is abandoned
  and the guest gets a new visit; a quieter gap joins the party as today.
- Consolidation: a suggestion recorded as declined whose item was nevertheless ordered (not cancelled) in the same
  visit counts as accepted.
- Long-term memory: once a learned synapse's weight reaches `LONG_TERM_AT = 1.0` in absolute value
  (`neurons/graph.py`), it never decays below `LONG_TERM_SHARE = 0.25` of its peak absolute value, in the same
  direction, and the orchestrator doesn't prune it. The floor survives restarts and compaction. Synapses that never
  reached `LONG_TERM_AT` fade and are pruned as today.

## Acceptance criteria

1. **Abandoned visits close and teach.** A visit with an order, an accepted suggestion and praise, left quiet for 5
   hours, is closed as `abandoned` by the orchestrator, its accepted pairing is learned, and it is stored away after
   a day and forgotten after 90 days like a paid visit. A guest scanning that table after 5 hours gets a new visit; one
   scanning after 30 minutes joins the party.
2. **Learning follows what guests do.** Three guests who decline the Rioja suggestion and then order the Rioja leave a
   positive ribeye → Rioja synapse, and the next ribeye guest is offered the Rioja first. A guest who declines the
   Malbec and orders something else still leaves a negative ribeye → Malbec synapse.
3. **Long-term memory survives a quiet year.** A pairing accepted by 20 guests still has an effective weight of at
   least 0.5 after 365 days with no visits, survives an orchestrator cycle, a compaction and a restart, and is still
   offered first. A synapse from a single visit still fades and is pruned.
4. **Nothing weakened.** Every test that existed at the base commit still exists and passes; the suite grows; no new
   third-party import; `simulate.py` and `demo.py` still run; README.md documents abandoned visits and long-term memory.
