"""Three places where the brain didn't follow its own idea (every interaction becomes knowledge that makes the next
guest's service better): unpaid visits that never closed, learning that followed words instead of actions, and
long-term memory a quiet period erased. Each class starts with the repro that failed before the fix."""

import unittest

from examples.waiter_brain.graph import LEARNED
from examples.waiter_brain.orchestrator import Orchestrator, Policy
from examples.waiter_brain.restaurant import qr_payload
from examples.waiter_brain.store import compact
from examples.waiter_brain.waiter import VisitClosed

from helpers import DAY, BrainTestCase

MIN = 60.0
RIB, MAL, RIO = "item:ribeye-steak", "item:malbec", "item:rioja"


class AbandonedVisitsTest(BrainTestCase):
    def setUp(self):
        super().setUp()
        self.orch = Orchestrator(self.waiter)

    def token(self, table):
        return qr_payload(self.waiter.g, table).rsplit("/", 1)[1]

    def weight(self, src, dst):
        g = self.waiter.g
        return g.effective_weight(src, "pairs_with", dst) if g.edge(src, "pairs_with", dst, LEARNED) else None

    def quiet_visit(self, table=3):
        """A table that ordered, took the suggestion, praised the food, and then went quiet."""
        vid = self.waiter.scan(self.token(table)).visit_id
        for text in ("No allergies", "The ribeye please", "Yes please", "Delicious, thank you"):
            self.waiter.handle(vid, text)
        return vid

    def test_the_default_quiet_time_is_four_hours(self):
        self.assertEqual(Policy().abandon_after_minutes, 240)
        self.assertEqual(self.waiter.abandon_after_minutes, 240)

    def test_a_quiet_visit_is_abandoned_by_the_cycle_and_learned_from(self):
        vid = self.quiet_visit()
        self.clock.now += 5 * 60 * MIN
        report = self.orch.cycle()
        v = self.waiter.g.node(vid).props
        self.assertEqual((v["status"], v.get("outcome")), ("closed", "abandoned"))
        self.assertEqual(v["closed_at"], self.clock.now)
        self.assertIn(vid, report["abandoned"])
        self.assertTrue(v.get("consolidated"))
        self.assertGreater(self.weight(RIB, MAL), 0)  # the accepted pairing was learned

    def test_a_visit_still_in_service_is_left_alone(self):
        vid = self.quiet_visit()
        self.clock.now += 30 * MIN
        report = self.orch.cycle()
        self.assertEqual(report["abandoned"], [])
        self.assertEqual(self.waiter.g.node(vid).props["status"], "open")

    def test_scanning_after_a_short_gap_joins_the_party(self):
        vid = self.quiet_visit(table=4)
        self.clock.now += 30 * MIN
        self.assertEqual(self.waiter.scan(self.token(4)).visit_id, vid)

    def test_scanning_after_a_long_gap_starts_a_new_visit(self):
        old = self.quiet_visit(table=5)
        self.clock.now += 5 * 60 * MIN
        r = self.waiter.scan(self.token(5))
        self.assertNotEqual(r.visit_id, old)
        self.assertIn("allergies", r.text)  # greeted as a new party, not "joined your table"
        self.assertEqual(self.waiter.g.node(old).props.get("outcome"), "abandoned")
        self.assertTrue(self.waiter.g.node(old).props.get("consolidated"))

    def test_an_abandoned_visit_is_stored_away_and_forgotten_like_a_paid_one(self):
        vid = self.quiet_visit()
        self.clock.now += 5 * 60 * MIN
        self.orch.cycle()
        self.clock.now += 2 * DAY
        self.assertIn(vid, self.orch.cycle()["archived"])
        self.assertIsNone(self.waiter.g.node(vid))
        self.clock.now += 91 * DAY
        self.assertIn(vid, self.orch.cycle()["forgotten"])
        self.assertIsNone(self.orch.cold.get(vid))

    def test_abandoning_a_closed_visit_is_refused(self):
        vid = self.quiet_visit()
        self.waiter.abandon_visit(vid)
        with self.assertRaises(VisitClosed):
            self.waiter.abandon_visit(vid)
        with self.assertRaises(VisitClosed):
            self.waiter.handle(vid, "Hello?")

    def test_abandoning_learns_exactly_once(self):
        vid = self.quiet_visit()
        self.waiter.abandon_visit(vid)
        after_once = self.weight(RIB, MAL)
        self.orch.cycle()  # consolidation runs again over closed visits: must be idempotent
        self.assertEqual(self.weight(RIB, MAL), after_once)

    def test_a_paid_visit_is_marked_paid(self):
        vid = self.waiter.open_visit(6).visit_id
        for text in ("No allergies", "A cola please", "Here you go"):
            self.waiter.handle(vid, text)
        v = self.waiter.g.node(vid).props
        self.assertEqual((v["status"], v.get("outcome")), ("closed", "paid"))

    def test_abandoned_visits_survive_a_restart(self):
        vid = self.quiet_visit()
        self.clock.now += 5 * 60 * MIN
        self.orch.cycle()
        self.restart()
        v = self.waiter.g.node(vid).props
        self.assertEqual((v["status"], v.get("outcome")), ("closed", "abandoned"))
        with self.assertRaises(VisitClosed):
            self.waiter.handle(vid, "Hello?")


if __name__ == "__main__":
    unittest.main()


class LearningFromActionsTest(BrainTestCase):
    """Learning follows what guests did, not only what they said."""

    def weight(self, src, dst):
        g = self.waiter.g
        return g.effective_weight(src, "pairs_with", dst) if g.edge(src, "pairs_with", dst, LEARNED) else None

    def first_pairing_offered(self, table=9):
        """Which drink the waiter suggests first to the next guest who orders the ribeye."""
        vid = self.waiter.open_visit(table).visit_id
        self.waiter.handle(vid, "No allergies")
        self.waiter.handle(vid, "The ribeye please")
        pending = [self.waiter.g.node(e.dst) for e in self.waiter.g.out(vid, "recommended")
                   if self.waiter.g.node(e.dst).props["outcome"] == "pending"]
        self.waiter.handle(vid, "Here you go")
        return pending[-1].props["item"] if pending else None

    def decline_then_order(self, order, table=2):
        vid = self.waiter.open_visit(table).visit_id
        for text in ("No allergies", "The ribeye please", "No thanks", "No thanks", order, "Here you go"):
            self.waiter.handle(vid, text)
        self.clock.now += 3600
        return vid

    def test_a_declined_suggestion_that_is_ordered_anyway_counts_as_accepted(self):
        for _ in range(3):
            self.decline_then_order("Rioja Reserva please")
        self.assertGreater(self.weight(RIB, RIO), 0)
        self.assertEqual(self.first_pairing_offered(), RIO)

    def test_a_genuine_decline_stays_negative(self):
        self.decline_then_order("An IPA please")
        self.assertLess(self.weight(RIB, MAL), 0)

    def test_a_declined_item_that_was_ordered_then_cancelled_is_not_credited(self):
        vid = self.waiter.open_visit(2).visit_id
        for text in ("No allergies", "The ribeye please", "No thanks", "No thanks", "Rioja Reserva please"):
            self.waiter.handle(vid, text)
        self.waiter.handle(vid, "Actually I'm allergic to sulphites")  # the Rioja is cancelled
        self.waiter.handle(vid, "Here you go")
        self.assertLess(self.weight(RIB, RIO), 0)

    def test_the_order_is_credited_once_not_twice(self):
        self.decline_then_order("Rioja Reserva please")
        self.assertAlmostEqual(self.weight(RIB, RIO), 0.5, places=3)  # accepted (+0.5), not also co-ordered (+0.2)


class LongTermMemoryTest(BrainTestCase):
    """A pairing many guests confirmed outlives a quiet period; a one-off still fades."""

    def setUp(self):
        super().setUp()
        self.orch = Orchestrator(self.waiter)

    def weight(self, src, dst):
        g = self.waiter.g
        return g.effective_weight(src, "pairs_with", dst) if g.edge(src, "pairs_with", dst, LEARNED) else None

    def confirmed_by(self, guests):
        for _ in range(guests):
            vid = self.waiter.open_visit(2).visit_id
            for text in ("No allergies", "The ribeye please", "Yes please", "Here you go"):
                self.waiter.handle(vid, text)
            self.clock.now += 3600

    def first_pairing_offered(self, table=9):
        vid = self.waiter.open_visit(table).visit_id
        self.waiter.handle(vid, "No allergies")
        self.waiter.handle(vid, "The ribeye please")
        pending = [self.waiter.g.node(e.dst) for e in self.waiter.g.out(vid, "recommended")
                   if self.waiter.g.node(e.dst).props["outcome"] == "pending"]
        self.waiter.handle(vid, "Here you go")
        return pending[-1].props["item"] if pending else None

    def test_a_pairing_twenty_guests_took_survives_a_quiet_year(self):
        self.confirmed_by(20)
        self.clock.now += 365 * DAY
        self.orch.cycle()
        self.assertIsNotNone(self.weight(RIB, MAL), "pruned")
        self.assertGreaterEqual(self.weight(RIB, MAL), 0.5)
        self.assertEqual(self.first_pairing_offered(), MAL)

    def test_the_long_term_floor_survives_compaction_and_restart(self):
        self.confirmed_by(20)
        self.clock.now += 365 * DAY
        self.orch.cycle()
        before = self.weight(RIB, MAL)
        self.assertIsNotNone(before, "pruned")
        compact(self.waiter.g, self.dir)
        self.restart()
        self.assertAlmostEqual(self.weight(RIB, MAL), before, places=6)
        self.clock.now += 365 * DAY
        self.assertAlmostEqual(self.weight(RIB, MAL), before, places=6)

    def test_one_decline_after_a_quiet_year_doesnt_erase_it(self):
        self.confirmed_by(20)
        self.clock.now += 365 * DAY
        vid = self.waiter.open_visit(2).visit_id
        for text in ("No allergies", "The ribeye please", "No thanks", "An IPA please", "Here you go"):
            self.waiter.handle(vid, text)
        after_decline = self.weight(RIB, MAL)
        self.clock.now += 365 * DAY
        self.orch.cycle()
        self.assertIsNotNone(self.weight(RIB, MAL), "pruned")
        self.assertAlmostEqual(self.weight(RIB, MAL), after_decline, places=6)

    def test_a_single_visit_synapse_still_fades_and_is_pruned(self):
        self.run_visit(["No allergies", "A cola please", "Here you go"], table=4)
        self.assertIsNotNone(self.waiter.g.edge("restaurant:main", "popular", "item:cola", LEARNED))
        self.clock.now += 365 * DAY
        self.orch.cycle()
        self.assertIsNone(self.waiter.g.edge("restaurant:main", "popular", "item:cola", LEARNED))
