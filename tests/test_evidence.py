"""Long-term memory needs enough evidence: a learned synapse keeps a floor however long it goes unused only after
LONG_TERM_EPISODES distinct visits taught it in the same direction. Three guests are not enough; five are."""

from examples.waiter_brain.graph import LEARNED
from examples.waiter_brain.orchestrator import Orchestrator
from examples.waiter_brain.store import compact

from helpers import DAY, BrainTestCase

RIB, MAL, POPULAR = "item:ribeye-steak", "item:malbec", ("restaurant:main", "popular", "item:ribeye-steak")
ACCEPT = ("No allergies", "The ribeye please", "Yes please", "Here you go")
PRAISE = ("No allergies", "The ribeye please", "No thanks", "No thanks", "Delicious, thank you", "Here you go")


class EvidenceTest(BrainTestCase):
    def guests(self, n, lines):
        for _ in range(n):
            vid = self.waiter.open_visit(2).visit_id
            for text in lines:
                self.waiter.handle(vid, text)
            self.clock.now += 3600

    def weight(self, src, rel, dst):
        g = self.waiter.g
        return g.effective_weight(src, rel, dst) if g.edge(src, rel, dst, LEARNED) else None

    def quiet_year(self):
        self.clock.now += 365 * DAY
        Orchestrator(self.waiter).cycle()

    def first_pairing_offered(self):
        vid = self.waiter.open_visit(9).visit_id
        self.waiter.handle(vid, "No allergies")
        self.waiter.handle(vid, "The ribeye please")
        pending = [self.waiter.g.node(e.dst) for e in self.waiter.g.out(vid, "recommended")
                   if self.waiter.g.node(e.dst).props["outcome"] == "pending"]
        return pending[-1].props["item"] if pending else None

    def test_a_pairing_three_guests_accepted_fades_over_a_quiet_year(self):
        self.guests(3, ACCEPT)
        self.assertGreaterEqual(self.weight(RIB, "pairs_with", MAL), 1.0)  # strong, but only three visits
        self.assertEqual(self.waiter.g.evidence(RIB, "pairs_with", MAL), {"+": 3, "-": 0})
        self.quiet_year()
        self.assertIsNone(self.weight(RIB, "pairs_with", MAL))

    def test_each_visit_counts_once_even_when_it_reinforces_twice(self):
        self.guests(3, PRAISE)  # ordered (+0.1) and praised (+0.3) in each visit
        self.assertEqual(self.waiter.g.evidence(*POPULAR), {"+": 3, "-": 0})
        self.quiet_year()
        self.assertIsNone(self.weight(*POPULAR))

    def test_a_pairing_five_guests_accepted_is_long_term(self):
        self.guests(5, ACCEPT)
        self.quiet_year()
        before = self.weight(RIB, "pairs_with", MAL)
        self.assertGreaterEqual(before, 0.5)
        compact(self.waiter.g, self.dir)
        self.restart()
        self.assertAlmostEqual(self.weight(RIB, "pairs_with", MAL), before, places=6)
        self.assertEqual(self.first_pairing_offered(), MAL)
