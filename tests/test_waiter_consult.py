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

import json
import os
import unittest

from neurons.graph import FACT, LEARNED, Graph

from examples.waiter_brain.consult import ConsultSession, brunchit_consult
from examples.waiter_brain.orchestrator import Orchestrator, Policy

from helpers import DAY, Clock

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


# --------------------------------------------------------------------------- #
# FEAT-003: bind the remaining contract groups.
# --------------------------------------------------------------------------- #


class AllergenVetoTest(unittest.TestCase):
    """Group 1: the allergen veto is deterministic, cites the allergen path, 0 LLM.

    The LLM is never a party to an allergen decision: it is ``None`` here so that any
    accidental resolver call would raise instead of silently passing.
    """

    def setUp(self):
        self.session = brunchit_consult(SEED_PATH, resolver=None, clock=Clock())

    def test_gluten_vetoes_every_gluten_main_and_offers_a_safe_alternative(self):
        vid = self.session.open(1).visit_id
        self.session.handle(vid, "I'm allergic to gluten")
        # Every main carries a gluten bread in this menu, so each is vetoed.
        for dish, name in (("item:croque-madame", "croque madame"),
                           ("item:next-level-avo-toast", "avo toast"),
                           ("item:tofu-scramble", "tofu scramble"),
                           ("item:shakshuka", "shakshuka")):
            c = self.session.handle(vid, f"Is the {name} safe for me?")
            self.assertEqual(c.outcome, "HIT")
            self.assertEqual(c.reason, "allergen-guard")
            self.assertEqual(c.llm_calls, 0)
            # The veto cites the allergen path: which allergen, from which ingredient.
            self.assertIn(dish, c.vetoed)
            self.assertIn("allergen:gluten", c.vetoed[dish])
            self.assertTrue(c.vetoed[dish]["allergen:gluten"])  # non-empty source list
        # FEAT-001: a real gluten-free MAIN (Huevos Rotos) is now offerable, not just drinks.
        self.assertTrue(c.safe_alternatives)
        self.assertIn("item:huevos-rotos", c.safe_alternatives)
        for alt in c.safe_alternatives:
            self.assertNotIn("allergen:gluten", c.vetoed.get(alt, {}))
        self.assertEqual(self.session.allergen_llm_calls(), 0)

    def test_dairy_vetoes_cafe_con_leche_and_leaves_dairy_free_drinks(self):
        vid = self.session.open(2).visit_id
        self.session.handle(vid, "I'm allergic to dairy")
        c = self.session.handle(vid, "Is the cafe con leche safe for me?")
        self.assertEqual(c.outcome, "HIT")
        self.assertEqual(c.reason, "allergen-guard")
        self.assertEqual(c.llm_calls, 0)
        self.assertIn("item:cafe-con-leche", c.vetoed)
        self.assertIn("allergen:dairy", c.vetoed["item:cafe-con-leche"])
        # Flat White con Avena (oat milk) and Agua con Gas are dairy-free and offerable.
        self.assertIn("item:flat-white-avena", c.safe_alternatives)
        self.assertIn("item:agua-con-gas", c.safe_alternatives)
        self.assertNotIn("item:cafe-con-leche", c.safe_alternatives)
        self.assertEqual(self.session.allergen_llm_calls(), 0)


class LearnedPairingTest(unittest.TestCase):
    """Group 3: pairings are learned from actions, served with 0 LLM, and endure."""

    AVO = "item:next-level-avo-toast"
    GD = "item:zumo-green-detox"

    def setUp(self):
        self.clock = Clock()
        self.session = brunchit_consult(SEED_PATH, resolver=None, clock=self.clock)
        self.g = self.session.g

    def _avo_then_detox(self, table):
        """A group orders the avo toast and takes the suggested green detox."""
        vid = self.session.open(table).visit_id
        self.session.handle(vid, "No allergies")
        self.session.handle(vid, "The avo toast please")
        self.session.handle(vid, "Yes please")   # take the suggested pairing
        self.session.handle(vid, "Cash")
        self.clock.now += 3600
        return vid

    def _first_drink_suggested_for_avo(self, table):
        """Which drink the waiter suggests first to a new group ordering the avo toast."""
        vid = self.session.open(table).visit_id
        self.session.handle(vid, "No allergies")
        c = self.session.handle(vid, "The avo toast please")
        pending = [self.g.node(e.dst) for e in self.g.out(vid, "recommended")
                   if self.g.node(e.dst).props["outcome"] == "pending"]
        return vid, (pending[-1].props["item"] if pending else None), c

    def test_twenty_groups_teach_avo_green_detox_and_it_is_served_with_zero_llm(self):
        for t in range(20):
            self._avo_then_detox(1 + (t % 12))
        learned = self.g.effective_weight(self.AVO, "pairs_with", self.GD, LEARNED)
        prior = self.g.effective_weight(self.AVO, "pairs_with", self.GD, FACT)
        # The experience now outweighs the sommelier's seed prior (0.9).
        self.assertGreater(learned, prior)
        # A new group ordering the avo toast is offered the green detox first, 0 LLM.
        _, first, c = self._first_drink_suggested_for_avo(1)
        self.assertEqual(first, self.GD)
        self.assertEqual(c.llm_calls, 0)
        self.assertEqual(self.session.allergen_llm_calls(), 0)

    def test_learning_follows_actions_not_words(self):
        # Declines the suggested drink in words, then orders it anyway -> credited accepted.
        vid = self.session.open(3).visit_id
        self.session.handle(vid, "No allergies")
        self.session.handle(vid, "The avo toast please")   # waiter suggests the green detox
        self.session.handle(vid, "No thanks")              # declined in words
        self.session.handle(vid, "A green detox please")   # ordered anyway
        self.session.handle(vid, "Cash")
        self.assertGreater(self.g.effective_weight(self.AVO, "pairs_with", self.GD, LEARNED), 0)

    def test_a_drink_declined_and_never_ordered_is_not_credited(self):
        vid = self.session.open(4).visit_id
        self.session.handle(vid, "No allergies")
        self.session.handle(vid, "The avo toast please")   # waiter suggests the green detox
        self.session.handle(vid, "No thanks")              # declined and never ordered
        self.session.handle(vid, "Cash")
        self.assertLess(self.g.effective_weight(self.AVO, "pairs_with", self.GD, LEARNED), 0)

    def test_a_confirmed_pairing_survives_a_quiet_year_a_one_off_is_pruned(self):
        orch = Orchestrator(self.session.waiter)
        for t in range(20):
            self._avo_then_detox(1 + (t % 12))
        # A single-visit, lightly-reinforced co-ordering that should fade away.
        one_off = self.session.open(5).visit_id
        self.session.handle(one_off, "No allergies")
        self.session.handle(one_off, "The shakshuka please")
        self.session.handle(one_off, "An agua con gas please")
        self.session.handle(one_off, "Cash")
        self.assertIsNotNone(self.g.edge("item:shakshuka", "pairs_with", "item:agua-con-gas", LEARNED))

        self.clock.now += 365 * DAY
        orch.cycle()

        # The confirmed pairing is still there, above the long-term floor, still suggested.
        self.assertIsNotNone(self.g.edge(self.AVO, "pairs_with", self.GD, LEARNED), "confirmed pairing pruned")
        self.assertGreaterEqual(self.g.effective_weight(self.AVO, "pairs_with", self.GD, LEARNED), 0.5)
        _, first, _ = self._first_drink_suggested_for_avo(1)
        self.assertEqual(first, self.GD)
        # The one-off faded and was pruned ("use it or lose it").
        self.assertIsNone(self.g.edge("item:shakshuka", "pairs_with", "item:agua-con-gas", LEARNED))


class LiveStateTest(unittest.TestCase):
    """Group 5: a live-state question always MISSes to the host, never a stale HIT."""

    FOOD_READY = "¿está lista mi comida?"

    def setUp(self):
        # The resolver is never scripted for the kitchen question: a live-state MISS is a
        # structural hand-off to the host's live data, not an LLM text guess, so it must
        # not reach the resolver at all.
        self.llm = CountingLLM(SCRIPT)
        self.session = brunchit_consult(SEED_PATH, resolver=self.llm, clock=Clock())

    def _waiting_visit(self, table=1):
        vid = self.session.open(table).visit_id
        self.session.handle(vid, "No allergies")
        self.session.handle(vid, "A cafe con leche please")
        self.session.handle(vid, "The croque madame please")
        return vid

    def test_kitchen_status_is_a_miss_that_needs_live_state_and_is_never_learned(self):
        vid = self._waiting_visit()
        c = self.session.handle(vid, self.FOOD_READY)
        self.assertEqual(c.outcome, "MISS")
        self.assertTrue(c.live_state_required)
        # The Brain does not answer it from learned/stored neurons, and does not fake an
        # answer through the LLM: the host must consult live kitchen state.
        self.assertIsNone(c.answer)
        self.assertEqual(self.llm.calls, 0)

    def test_the_same_question_stays_a_live_miss_even_after_recurring(self):
        for table in range(1, 6):
            vid = self._waiting_visit(table)
            c = self.session.handle(vid, self.FOOD_READY)
            self.session.handle(vid, "Cash")
            self.assertEqual(c.outcome, "MISS")
            self.assertTrue(c.live_state_required)
        # Recurrence never turned it into a learned/stored HIT.
        again = self._waiting_visit(6)
        c = self.session.handle(again, self.FOOD_READY)
        self.assertEqual(c.outcome, "MISS")
        self.assertTrue(c.live_state_required)
        self.assertEqual(self.llm.calls, 0)


class ReSeedTest(unittest.TestCase):
    """Group 6: re-seeding updates changed facts, keeps learned pairings, retires removals."""

    AVO = "item:next-level-avo-toast"
    GD = "item:zumo-green-detox"
    CROQUE = "item:croque-madame"

    def setUp(self):
        self.clock = Clock()
        with open(SEED_PATH, encoding="utf-8") as fh:
            self.menu = json.load(fh)
        self.session = brunchit_consult(self.menu, resolver=None, clock=self.clock)
        self.g = self.session.g

    def _learn_avo_pairing(self):
        vid = self.session.open(1).visit_id
        self.session.handle(vid, "No allergies")
        self.session.handle(vid, "The avo toast please")
        self.session.handle(vid, "Yes please")
        self.session.handle(vid, "Cash")

    def test_reseed_updates_a_changed_price_deterministically(self):
        before = self.g.node(self.CROQUE).props["price"]
        self.assertEqual(before, 14.5)
        updated = json.loads(json.dumps(self.menu))
        updated["items"]["croque-madame"]["price_eur"] = 16.0
        from examples.waiter_brain.brunchit_seed import reseed_from_json
        reseed_from_json(self.g, updated)
        # A price question now reflects the new FACT price.
        c = self.session.handle(self.session.open(2).visit_id, "How much is the croque madame?")
        self.assertEqual(c.outcome, "HIT")
        self.assertEqual(c.reason, "menu-fact")
        self.assertEqual(self.g.node(self.CROQUE).props["price"], 16.0)
        self.assertIn("16", c.answer)

    def test_reseed_preserves_learned_pairings_for_surviving_dishes(self):
        self._learn_avo_pairing()
        learned_before = self.g.effective_weight(self.AVO, "pairs_with", self.GD, LEARNED)
        self.assertGreater(learned_before, 0)
        updated = json.loads(json.dumps(self.menu))
        updated["items"]["croque-madame"]["price_eur"] = 16.0
        from examples.waiter_brain.brunchit_seed import reseed_from_json
        reseed_from_json(self.g, updated)
        self.assertAlmostEqual(
            self.g.effective_weight(self.AVO, "pairs_with", self.GD, LEARNED),
            learned_before, places=6)

    def test_reseed_retires_a_removed_dish_so_it_no_longer_produces_hits(self):
        updated = json.loads(json.dumps(self.menu))
        del updated["items"]["shakshuka"]
        updated["pairings"].pop("shakshuka", None)
        from examples.waiter_brain.brunchit_seed import reseed_from_json
        reseed_from_json(self.g, updated)
        # The removed dish is gone from the menu graph: no node, not served, no HIT.
        self.assertIsNone(self.g.node("item:shakshuka"))
        self.assertNotIn("item:shakshuka",
                         [e.dst for e in self.g.out("restaurant:main", "serves")])


if __name__ == "__main__":
    unittest.main()
