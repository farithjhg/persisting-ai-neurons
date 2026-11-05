import unittest

from examples.waiter_brain import Graph, Waiter
from examples.waiter_brain.proactive import tick
from examples.waiter_brain.restaurant import qr_payload
from examples.waiter_brain.waiter import UnknownTable

from helpers import Clock

MIN = 60


class ProactiveTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.w = Waiter(Graph(clock=self.clock))
        self.vid = self.w.open_visit(1).visit_id

    def say(self, text):
        return self.w.handle(self.vid, text)

    def wait(self, minutes):
        """Let time pass minute by minute; return the first proactive reply, if any."""
        for _ in range(minutes):
            self.clock.now += MIN
            r = tick(self.w, self.vid)
            if r:
                return r
        return None

    def order_main(self):
        self.say("No allergies")
        self.say("A cola please")
        self.say("No starter, thanks")
        self.say("The ribeye please")
        self.say("No thanks")  # declines the wine
        self.say("No thanks")  # and the one alternative

    def test_never_interrupts_an_active_table(self):
        for _ in range(10):
            self.clock.now += 30
            self.assertIsNone(tick(self.w, self.vid))
            self.say("Hello")

    def test_comes_back_to_a_quiet_table(self):
        r = self.wait(10)
        self.assertEqual(r.intent, "proactive:settle_in")
        self.assertIn("No rush", r.text)

    def test_each_move_only_once(self):
        self.assertIsNotNone(self.wait(10))
        self.assertIsNone(self.wait(10))

    def test_helps_an_undecided_table_with_a_suggestion_they_can_accept(self):
        self.say("No allergies")
        r = self.wait(10)
        self.assertEqual(r.intent, "proactive:help_choose_drink")
        self.assertIn("Shall I bring you one?", r.text)
        r = self.say("Yes please")
        self.assertIn("Great choice", r.text)
        self.assertEqual(len(self.w.bill(self.vid)["lines"]), 1)

    def test_dessert_waits_until_the_main_course_is_finished(self):
        self.order_main()
        self.assertIn("shortly", self.w.transcript(self.vid)[-1][1])
        r = self.wait(26)  # main served after 20 min, check back 4 min later
        self.assertEqual(r.intent, "proactive:check_back")
        self.assertIn("How is the Ribeye Steak?", r.text)
        self.say("Lovely, thanks")
        r = self.wait(30)
        self.assertNotEqual(r.intent, "proactive:offer_dessert")  # still eating: a refill comes first
        self.assertEqual(r.intent, "proactive:refill")
        self.say("No thanks")
        r = self.wait(30)
        self.assertEqual(r.intent, "proactive:offer_dessert")
        self.assertGreaterEqual(self.clock.now - self.w.course_finished_at(self.vid, "main"), 0)

    def test_no_check_back_after_the_guest_already_praised_the_dish(self):
        self.order_main()
        self.wait(20)
        self.say("This steak is delicious!")
        nudges = []
        for _ in range(3):
            r = self.wait(15)
            if r:
                nudges.append(r.intent)
        self.assertNotIn("proactive:check_back", nudges)

    def test_offers_the_bill_when_dessert_is_declined_by_silence(self):
        self.order_main()
        intents = [r.intent for r in (self.wait(40) for _ in range(6)) if r]
        self.assertEqual(intents[-1], "proactive:offer_bill")
        self.assertEqual(self.w.g.node(self.vid).props["stage"], "BILL")
        self.assertIn("Total", self.say("Yes please").text)

    def test_proactive_suggestions_respect_allergies(self):
        self.say("I'm allergic to nuts")
        for _ in range(12):  # sit there all evening, never ordering
            r = self.wait(10)
            if r and self.w._pending(self.vid):
                item = self.w._pending(self.vid).props["item"]
                self.assertNotIn(item, ("item:chocolate-brownie", "item:pear-walnut-salad"))

    def test_an_unsafe_suggestion_can_never_be_recorded(self):
        self.say("I'm allergic to nuts")
        with self.assertRaises(ValueError):
            self.w._suggest_item(self.vid, "item:chocolate-brownie")
        self.assertIsNone(self.w._pending(self.vid))

    def test_closed_visit_gets_no_visits(self):
        self.say("No allergies")
        self.say("The bill please")
        self.say("Card")
        self.assertIsNone(self.wait(60))


class QrSeatingTest(unittest.TestCase):
    def setUp(self):
        self.w = Waiter(Graph(clock=Clock()))

    def token(self, table):
        return qr_payload(self.w.g, table).rsplit("/", 1)[1]

    def test_scanning_seats_the_guest_at_that_table(self):
        r = self.w.scan(self.token(7))
        self.assertIn("allergies", r.text)
        self.assertEqual(self.w.g.node(r.visit_id).props["table"], "7")

    def test_second_guest_joins_the_same_visit(self):
        first = self.w.scan(self.token(7))
        second = self.w.scan(self.token(7))
        self.assertEqual(first.visit_id, second.visit_id)
        self.assertIn("joined your table", second.text)

    def test_table_is_free_again_after_paying(self):
        vid = self.w.scan(self.token(7)).visit_id
        self.w.handle(vid, "No allergies")
        self.w.handle(vid, "Bill please")
        self.w.handle(vid, "Card")
        self.assertNotEqual(self.w.scan(self.token(7)).visit_id, vid)

    def test_tokens_are_unique_and_unguessable(self):
        tokens = {self.token(n) for n in range(1, 13)}
        self.assertEqual(len(tokens), 12)
        self.assertTrue(all(len(t) >= 12 for t in tokens))
        with self.assertRaises(UnknownTable):
            self.w.scan("table-7")


if __name__ == "__main__":
    unittest.main()
