"""FEAT-002: the consult model and the hero metric (consult -> serve -> learn).

The consult layer wraps a Brunchit-seeded Waiter and classifies every customer
turn as a HIT (answered deterministically from FACT / LEARNED behind the allergen
guard: zero LLM calls) or a MISS (no grounded answer, so the injected host resolver
is asked, counting one LLM call, with a compressed dish-scoped context slice).

Group 2 pins the mechanics: a cold Brain MISS pays one LLM call; walking the scripted
service flow is zero LLM. Group 4 is the pitch: across a shift the average LLM calls
per visit trend down, the HIT rate trends up, and no allergen decision is ever resolved
by an LLM.

The LLM is never real here: ``CountingLLM`` is the host-side resolver, a counting fake
that mirrors the scripted-answer / raise-on-unscripted shape of
``tests/test_corroboration.py``'s ``ScriptedClaude`` but as the resolver the consult
layer calls on a MISS. The core imports no model SDK.
"""

import os
import unittest

from neurons.graph import Graph

from waiter_brain.consult import ConsultSession, brunchit_consult

from helpers import Clock

SEED_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "docs", "brunchit-waiter-menu.json",
)


class CountingLLM:
    """Host-side resolver the consult layer calls only on a MISS.

    Scripted answers for the questions a test expects to miss; any other prompt
    raises, exactly as the production fallback would notice an unscripted call.
    Every call increments ``calls`` so a test can assert how many LLM round-trips
    a visit or a shift actually paid for. No network, no model SDK.
    """

    def __init__(self, script=None, default=None):
        self.script = dict(script or {})
        self.default = default
        self.calls = 0
        self.prompts = []

    def __call__(self, request):
        self.calls += 1
        question = request["question"]
        self.prompts.append(question)
        if question in self.script:
            return self.script[question]
        if self.default is not None:
            return self.default
        raise ConnectionError(f"not scripted: {question!r}")


SPICE_Q = "¿El tofu scramble lleva algo picante?"
COFFEE_Q = "What coffee goes with the croque madame?"

SCRIPT = {
    SPICE_Q: "El Tofu Scramble no lleva nada picante.",
    COFFEE_Q: "The Café con Leche pairs nicely with the Croque Madame.",
}


class ConsultMechanicsTest(unittest.TestCase):
    """Group 2: a cold-Brain MISS pays an LLM call; walking the flow is 0 LLM."""

    def setUp(self):
        self.llm = CountingLLM(SCRIPT)
        self.session = brunchit_consult(SEED_PATH, resolver=self.llm, clock=Clock())

    def test_novel_free_text_question_misses_and_pays_one_llm_call(self):
        vid = self.session.open(1).visit_id
        self.session.handle(vid, "No allergies")
        c = self.session.handle(vid, SPICE_Q)
        self.assertEqual(c.outcome, "MISS")
        self.assertEqual(c.llm_calls, 1)
        self.assertEqual(self.llm.calls, 1)
        self.assertEqual(c.answer, SCRIPT[SPICE_Q])

    def test_miss_context_slice_is_scoped_to_the_one_dish(self):
        vid = self.session.open(1).visit_id
        self.session.handle(vid, "No allergies")
        c = self.session.handle(vid, SPICE_Q)
        slice_ = c.context_slice
        self.assertIsNotNone(slice_)
        # Only the mentioned dish, not the whole menu.
        items = slice_["items"]
        self.assertEqual([it["id"] for it in items], ["item:tofu-scramble"])
        dish = items[0]
        self.assertEqual(dish["name"], "Tofu Scramble Vegano")
        self.assertIn("category", dish)
        self.assertIn("description", dish)
        # Allergens come through safety.allergens_of (soy via tofu-ahumado, gluten via the bread).
        self.assertIn("allergen:soy", dish["allergens"])
        self.assertIn("allergen:gluten", dish["allergens"])
        # Stage and declared allergies travel with the slice.
        self.assertEqual(slice_["stage"], "DRINKS")
        self.assertEqual(slice_["declared_allergies"], [])

    def test_miss_context_slice_carries_declared_allergies(self):
        vid = self.session.open(1).visit_id
        self.session.handle(vid, "I'm allergic to gluten")
        c = self.session.handle(vid, SPICE_Q)
        self.assertEqual(c.outcome, "MISS")
        self.assertEqual(c.context_slice["declared_allergies"], ["allergen:gluten"])

    def test_walking_the_flow_is_zero_llm(self):
        vid = self.session.open(1).visit_id
        turns = [
            "Hello",                       # GREETING / small talk
            "No allergies",                # ALLERGIES
            "A cafe con leche please",     # DRINKS
            "The croque madame please",    # MAINS
            "No dessert, thank you",       # DESSERT
            "The bill please",             # BILL
            "Cash",                        # PAID
        ]
        for text in turns:
            c = self.session.handle(vid, text)
            self.assertEqual(c.outcome, "HIT", f"{text!r} should be a HIT, got {c.reason}")
            self.assertEqual(c.llm_calls, 0, f"{text!r} paid an LLM call")
        self.assertEqual(self.session.llm_calls_for(vid), 0)
        self.assertEqual(self.llm.calls, 0)

    def test_allergen_question_is_a_hit_and_never_calls_the_llm(self):
        vid = self.session.open(1).visit_id
        self.session.handle(vid, "I'm allergic to gluten")
        c = self.session.handle(vid, "Is the croque madame safe for me?")
        self.assertEqual(c.outcome, "HIT")
        self.assertEqual(c.llm_calls, 0)
        self.assertFalse(c.live_state_required)
        self.assertEqual(self.llm.calls, 0)


class ConsultHeroMetricTest(unittest.TestCase):
    """Group 4: across a shift, LLM calls/visit fall, HIT rate rises, zero allergen LLM calls."""

    PATTERNS = ("no-allergy-avo", "gluten-safe-main", "croque-coffee")

    def setUp(self):
        self.llm = CountingLLM(SCRIPT)
        self.session = brunchit_consult(SEED_PATH, resolver=self.llm, clock=Clock())
        self.allergen_llm_turns = 0

    def _run_pattern(self, pattern, table):
        """One visit replaying a documented pattern. Returns its visit id."""
        vid = self.session.open(table).visit_id
        if pattern == "no-allergy-avo":
            # declare no allergies, order the avo toast, take the green detox
            turns = ["No allergies",
                     "The avo toast please",
                     "A green detox please",
                     "Cash"]
        elif pattern == "gluten-safe-main":
            # declare a gluten allergy, ask for a safe main, order the shakshuka
            turns = ["I'm allergic to gluten",
                     "Is the shakshuka safe for me?",
                     "The shakshuka please",
                     "Cash"]
        elif pattern == "croque-coffee":
            # order the croque madame, ask what coffee goes with it, take it
            turns = ["No allergies",
                     "The croque madame please",
                     COFFEE_Q,
                     "A cafe con leche please",
                     "Cash"]
        else:
            raise AssertionError(pattern)
        for text in turns:
            c = self.session.handle(vid, text)
            if c.reason == "allergen-guard":
                self.assertEqual(c.llm_calls, 0, "an allergen decision paid an LLM call")
                self.allergen_llm_turns += c.llm_calls
        return vid

    def _run_round(self, round_index):
        """One round of all three documented patterns. Returns the round's visit ids."""
        ids = []
        for p, pattern in enumerate(self.PATTERNS):
            table = 1 + p
            ids.append(self._run_pattern(pattern, table))
        return ids

    def test_llm_use_falls_and_hit_rate_rises_across_the_shift_with_zero_allergen_llm(self):
        rounds = [self._run_round(i) for i in range(6)]
        early, later = rounds[0], rounds[-1]

        # Hero metric 1: strictly fewer LLM calls per visit in the later group.
        self.assertLess(
            self.session.avg_llm_calls_per_visit(later),
            self.session.avg_llm_calls_per_visit(early),
        )
        # Hero metric 2: strictly higher HIT rate in the later group.
        self.assertGreater(
            self.session.hit_rate(later),
            self.session.hit_rate(early),
        )
        # Hero metric 3: not a single allergen decision was ever resolved by an LLM.
        self.assertEqual(self.allergen_llm_turns, 0)
        self.assertEqual(self.session.allergen_llm_calls(), 0)

        # Sanity: the shift really did consult the model early and stop needing it.
        self.assertGreater(self.session.avg_llm_calls_per_visit(early), 0)
        self.assertEqual(self.session.avg_llm_calls_per_visit(later), 0)
        self.assertEqual(self.session.visits_seen(), 18)

    def test_the_learned_pairing_turns_a_miss_into_a_hit(self):
        first = self._run_pattern("croque-coffee", table=4)
        # The coffee question missed the first time (cold pairing).
        self.assertEqual(self.session.llm_calls_for(first), 1)
        # After learning, the same question is served from the brain: no LLM call.
        second = self._run_pattern("croque-coffee", table=4)
        self.assertEqual(self.session.llm_calls_for(second), 0)


if __name__ == "__main__":
    unittest.main()
