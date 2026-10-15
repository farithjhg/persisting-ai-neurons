"""Three places where the brain didn't follow its own idea (every interaction becomes knowledge that makes the next
guest's service better): unpaid visits that never closed, learning that followed words instead of actions, and
long-term memory a quiet period erased. Each class starts with the repro that failed before the fix."""

import unittest

from waiter_brain.graph import LEARNED
from waiter_brain.orchestrator import Orchestrator, Policy
from waiter_brain.restaurant import qr_payload
from waiter_brain.store import compact
from waiter_brain.waiter import VisitClosed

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
