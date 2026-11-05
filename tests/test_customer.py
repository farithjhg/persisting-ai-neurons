import json
import threading
import unittest
from types import SimpleNamespace

from examples.waiter_brain import Graph, Waiter
from examples.waiter_brain.customer import PERSONAS, HttpChannel, InProcessChannel, LLMMind, ScriptedMind, dine
from examples.waiter_brain.restaurant import qr_payload
from examples.waiter_brain.server import ScaledClock, serve, start_service_loop

from helpers import Clock


def seat(waiter, clock, persona, table=1):
    channel = InProcessChannel(waiter, clock)
    transcript = dine(ScriptedMind(PERSONAS[persona]), channel, qr_payload(waiter.g, table), log=None)
    return channel.vid, transcript


class ScriptedCustomersTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.w = Waiter(Graph(clock=self.clock))

    def test_every_persona_dines_and_pays_without_calling_the_waiter(self):
        for table, name in enumerate(PERSONAS, start=1):
            with self.subTest(persona=name):
                vid, transcript = seat(self.w, self.clock, name, table)
                v = self.w.g.node(vid).props
                self.assertEqual(v["status"], "closed")
                self.assertGreater(v["paid_total"], 0)
                self.assertNotEqual(v["allergy_check"], "pending")
                self.assertEqual([t for t in transcript if t[1] == "event"], [])  # nobody waved the waiter over
                self.assertIn("check_back", v["nudges"])
                self.clock.now += 3 * 3600

    def test_nut_allergy_guest_is_never_served_nuts(self):
        vid, _ = seat(self.w, self.clock, "nut_allergy")
        nutty = {"item:chocolate-brownie", "item:pear-walnut-salad"}
        self.assertFalse(nutty & {l["item"] for l in self.w.bill(vid)["lines"]})
        self.assertIn("item:lemon-sorbet", {l["item"] for l in self.w.bill(vid)["lines"]})

    def test_unhappy_guest_alerts_staff_and_lowers_the_dish(self):
        self.seat_regulars()
        before = self.w.g.effective_weight("restaurant:main", "popular", "item:ribeye-steak", "learned")
        vid, _ = seat(self.w, self.clock, "unhappy")
        self.assertTrue(self.w.g.node(vid).props["needs_staff"])
        after = self.w.g.effective_weight("restaurant:main", "popular", "item:ribeye-steak", "learned")
        self.assertLess(after, before)

    def seat_regulars(self):
        seat(self.w, self.clock, "regular")
        self.clock.now += 3 * 3600

    def test_indecisive_guest_is_guided_through_every_course(self):
        vid, _ = seat(self.w, self.clock, "indecisive")
        for move in ("settle_in", "help_choose_drink", "help_choose_starter", "help_choose_main"):
            self.assertIn(move, self.w.g.node(vid).props["nudges"])

    def test_a_neglected_guest_calls_the_waiter_and_it_is_reported(self):
        mind = ScriptedMind(PERSONAS["regular"])

        class Deaf:  # a channel where the waiter never says anything
            vid, closed = "x", False

            def minute(self):
                return 0

            def scan(self, url):
                return []

            def wait(self, minutes):
                return []

            def say(self, text):
                self.closed = True
                return []

        transcript = dine(mind, Deaf(), "http://x/t/y", log=None)
        self.assertEqual(transcript[-1][1], "customer")
        self.assertIn(("event", "customer had to call the waiter"), [(t[1], t[2]) for t in transcript])


class LLMCustomerTest(unittest.TestCase):
    def test_request_and_action_parsing(self):
        sent = []

        def create(**req):
            sent.append(req)
            out = {"action": "say", "text": "A glass of Rioja, please.", "minutes": 0}
            return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(out))])

        client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
        mind = LLMMind(PERSONAS["nut_allergy"], client=client)
        mind.observe("waiter", "Good evening! Any allergies?")
        action = mind.next(["Good evening! Any allergies?"])
        self.assertEqual((action.kind, action.text), ("say", "A glass of Rioja, please."))
        req = sent[0]
        self.assertEqual(req["model"], "claude-opus-5-5")
        self.assertEqual(req["fallbacks"], "default")
        self.assertIn("nuts", req["system"][0]["text"])
        self.assertIn("Waiter: Good evening! Any allergies?", req["messages"][0]["content"])
        self.assertEqual(req["output_config"]["format"]["schema"]["properties"]["action"]["enum"],
                         ["say", "wait", "leave"])

    def test_refusal_is_not_silently_ignored(self):
        def create(**req):
            return SimpleNamespace(stop_reason="refusal", content=[])

        client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
        with self.assertRaises(RuntimeError):
            LLMMind(PERSONAS["regular"], client=client).next([])


class OverHttpTest(unittest.TestCase):
    """A customer on a real HTTP connection; the server's service loop makes the waiter proactive."""

    SPEED = 3000.0  # 50 restaurant minutes per real second

    def setUp(self):
        self.w = Waiter(Graph(clock=ScaledClock(self.SPEED)))
        self.server = serve(self.w, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.stop = start_service_loop(self.w, every=0.01)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.stop.set()
        self.server.shutdown()
        self.server.server_close()

    def test_customer_dines_over_http(self):
        channel = HttpChannel(speed=self.SPEED, poll=0.005)
        dine(ScriptedMind(PERSONAS["regular"]), channel, qr_payload(self.w.g, 5, self.base), log=None)
        v = self.w.g.node(channel.vid).props
        self.assertEqual((v["status"], v["table"]), ("closed", "5"))
        self.assertIn("check_back", v["nudges"])  # proactive, with nobody calling the waiter


if __name__ == "__main__":
    unittest.main()
