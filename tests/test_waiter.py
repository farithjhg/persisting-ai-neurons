import threading
import unittest

from examples.waiter_brain import VisitClosed
from examples.waiter_brain.consolidation import consolidate
from examples.waiter_brain.graph import LEARNED
from examples.waiter_brain.recommender import rank

from helpers import DAY, BrainTestCase, memory_waiter

FULL_VISIT = ["Hello!", "A sparkling water please", "What's in the garlic prawns?",
              "We'll have the garlic prawns", "I'll have the ribeye steak", "Yes please",
              "Does the chocolate brownie contain nuts?", "No dessert, thanks", "The bill please",
              "I'll pay by card"]


def prefers_rioja(waiter_said):
    return "Yes please" if "Rioja" in waiter_said else "Actually, I'd prefer the Rioja"


STEAK_NIGHT = ["Two Estrellas please", "No starter, thanks", "The ribeye please", prefers_rioja,
               "That's all", "Card"]


def learned(g, a, b):
    return g.effective_weight(f"item:{a}", "pairs_with", f"item:{b}", LEARNED)


class VisitFlowTest(BrainTestCase):
    def test_full_visit_from_arrival_to_payment(self):
        vid, replies = self.run_visit(FULL_VISIT)
        stages = [r.stage for r in replies]
        self.assertEqual(stages[1], "STARTERS")
        self.assertEqual(stages[3], "MAINS")
        self.assertIn("Malbec", replies[4].text)            # proactive wine pairing
        self.assertIn("contains nuts (from walnut)", replies[6].text)
        self.assertEqual(stages[-1], "PAID")
        self.assertTrue(replies[-1].closed)
        bill = self.waiter.bill(vid)
        self.assertEqual(bill["total"], 42.50)
        self.assertEqual({l["name"] for l in bill["lines"]},
                         {"Sparkling Water", "Garlic Prawns", "Ribeye Steak", "Malbec (glass)"})

    def test_transcript_keeps_every_turn_in_order(self):
        vid, _ = self.run_visit(FULL_VISIT)
        t = self.waiter.transcript(vid)
        self.assertEqual(len(t), 1 + 2 * len(FULL_VISIT))
        self.assertEqual([s for s, _ in t[:3]], ["waiter", "customer", "waiter"])
        self.assertEqual(t[1][1], "Hello!")

    def test_closed_visit_cannot_continue(self):
        vid, _ = self.run_visit(FULL_VISIT)
        with self.assertRaises(VisitClosed):
            self.waiter.handle(vid, "One more beer")

    def test_price_is_frozen_at_order_time(self):
        vid = self.waiter.open_visit(1).visit_id
        self.waiter.handle(vid, "A cola please")
        self.waiter.g.set_props("item:cola", price=99.0)  # menu price changes mid-service
        self.assertEqual(self.waiter.bill(vid)["total"], 2.80)

    def test_many_lines_keep_their_order(self):
        vid = self.waiter.open_visit(1).visit_id
        for _ in range(12):
            self.waiter.handle(vid, "A cola please")
        self.assertEqual(self.waiter.bill(vid)["lines"][0]["qty"], 12)

    def test_concurrent_tables_do_not_mix(self):
        a = self.waiter.open_visit("A").visit_id
        b = self.waiter.open_visit("B").visit_id

        def serve(vid, drink):
            for _ in range(10):
                self.waiter.handle(vid, f"A {drink} please")

        threads = [threading.Thread(target=serve, args=(a, "cola")),
                   threading.Thread(target=serve, args=(b, "ipa"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual([(l["name"], l["qty"]) for l in self.waiter.bill(a)["lines"]], [("Cola", 10)])
        self.assertEqual([(l["name"], l["qty"]) for l in self.waiter.bill(b)["lines"]], [("House IPA", 10)])


class LearningTest(BrainTestCase):
    def test_guest_choices_change_the_recommendation(self):
        g = self.waiter.g
        self.assertEqual(rank(g, "item:ribeye-steak", "drink")[0].item, "item:malbec")  # sommelier prior
        for _ in range(3):
            self.clock.now += DAY
            self.run_visit(STEAK_NIGHT)
        self.assertEqual(rank(g, "item:ribeye-steak", "drink")[0].item, "item:rioja")
        self.assertLess(learned(g, "ribeye-steak", "malbec"), 0)

    def test_aperitif_is_not_learned_as_pairing(self):
        self.run_visit(STEAK_NIGHT)
        self.assertEqual(learned(self.waiter.g, "ribeye-steak", "estrella"), 0.0)
        self.assertGreater(learned(self.waiter.g, "ribeye-steak", "rioja"), 0)

    def test_consolidation_happens_once(self):
        vid, _ = self.run_visit(STEAK_NIGHT)
        w = learned(self.waiter.g, "ribeye-steak", "rioja")
        self.assertEqual(consolidate(self.waiter.g, vid), [])
        self.assertEqual(learned(self.waiter.g, "ribeye-steak", "rioja"), w)

    def test_open_visit_teaches_nothing_yet(self):
        vid = self.waiter.open_visit(1).visit_id
        self.waiter.handle(vid, "The ribeye please")
        self.waiter.handle(vid, "Yes please")
        self.assertEqual(learned(self.waiter.g, "ribeye-steak", "malbec"), 0.0)

    def test_unused_experience_fades(self):
        self.run_visit(STEAK_NIGHT)
        w = learned(self.waiter.g, "ribeye-steak", "rioja")
        self.clock.now += 60 * DAY
        self.assertAlmostEqual(learned(self.waiter.g, "ribeye-steak", "rioja"), w / 4, places=6)


class WakeUpTest(BrainTestCase):
    def test_brain_remembers_after_restart(self):
        for _ in range(3):
            self.clock.now += DAY
            self.run_visit(STEAK_NIGHT)
        self.restart()
        self.assertEqual(rank(self.waiter.g, "item:ribeye-steak", "drink")[0].item, "item:rioja")
        r = self.waiter.handle(self.waiter.open_visit(5).visit_id, "The ribeye please")
        self.assertIn("Rioja", r.text)

    def test_conversation_survives_restart_mid_visit(self):
        vid = self.waiter.open_visit(2).visit_id
        self.waiter.handle(vid, "A cola please")
        self.waiter.handle(vid, "The ribeye please")  # waiter suggests a wine
        self.restart()
        self.assertEqual(self.waiter.open_visits(), [vid])
        r = self.waiter.handle(vid, "Yes please")          # answers the pre-restart suggestion
        self.assertIn("Malbec", r.text)
        r = self.waiter.handle(vid, "Bill please")
        self.assertIn("Total", r.text)
        self.assertEqual(self.waiter.bill(vid)["total"], 2.80 + 24.00 + 6.50)


class InMemoryTest(unittest.TestCase):
    def test_brain_works_without_disk(self):
        w = memory_waiter()
        vid = w.open_visit(1).visit_id
        self.assertTrue(w.handle(vid, "A cola please").text.startswith("Great choice"))


if __name__ == "__main__":
    unittest.main()
