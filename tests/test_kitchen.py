"""The staff channel: guests calling a person, kitchen tickets, and the staff API."""

import json
import unittest

from waiter_brain.llm import INTENTS, build_schema

from helpers import BrainTestCase, memory_waiter


class CallStaffTest(unittest.TestCase):
    def setUp(self):
        self.w = memory_waiter()
        self.vid = self.w.open_visit(5).visit_id
        self.w.handle(self.vid, "No allergies")

    def test_asking_for_a_human_raises_an_alert(self):
        r = self.w.handle(self.vid, "Can I speak to a human, please?")
        self.assertEqual(r.intent, "call_staff")
        self.assertIn("on the way", r.text)
        v = self.w.g.node(self.vid).props
        self.assertTrue(v["needs_staff"])
        self.assertIn("Can I speak to a human", v["staff_reason"])
        self.assertEqual(self.w.staff_alerts(), [{"visit": self.vid, "table": "5", "reason": v["staff_reason"]}])

    def test_resolving_clears_the_alert(self):
        self.w.handle(self.vid, "Could you call the waiter?")
        self.assertTrue(self.w.resolve_alert(self.vid))
        self.assertFalse(self.w.g.node(self.vid).props["needs_staff"])
        self.assertEqual(self.w.staff_alerts(), [])
        self.assertFalse(self.w.resolve_alert(self.vid))  # nothing left to resolve

    def test_resolving_an_unknown_visit(self):
        with self.assertRaises(KeyError):
            self.w.resolve_alert("visit:9999")

    def test_a_complaint_is_an_alert_too(self):
        self.w.handle(self.vid, "A ribeye steak please")
        self.w.handle(self.vid, "No thanks")
        self.w.handle(self.vid, "No thanks")
        r = self.w.handle(self.vid, "It's overcooked, I'm afraid")
        self.assertEqual(r.intent, "feedback")
        self.assertEqual([a["visit"] for a in self.w.staff_alerts()], [self.vid])

    def test_closed_visits_are_not_listed(self):
        self.w.handle(self.vid, "Can I speak to a human?")
        self.w.handle(self.vid, "Here you go")
        self.assertEqual(self.w.staff_alerts(), [])

    def test_the_service_carries_on_after_calling(self):
        self.w.handle(self.vid, "Can I speak to a human?")
        r = self.w.handle(self.vid, "Two Estrellas please")
        self.assertEqual(r.intent, "order")
        self.assertEqual(self.w.bill(self.vid)["lines"][0]["qty"], 2)

    def test_call_staff_is_in_the_llm_schema(self):
        self.assertIn("call_staff", INTENTS)
        self.assertIn("call_staff", build_schema(self.w.g)["properties"]["intent"]["enum"])


    def test_an_allergy_named_while_asking_for_a_person_is_declared(self):
        w = memory_waiter()
        for text, allergen in (("Nuts. Can I speak to a human?", "allergen:nuts"),
                               ("No nuts for me, can I talk to a real person?", "allergen:nuts"),
                               ("Gluten free please, can I get a member of staff?", "allergen:gluten")):
            with self.subTest(text=text):
                vid = w.open_visit(5).visit_id
                r = w.handle(vid, text)
                self.assertEqual(r.intent, "call_staff")
                self.assertEqual(w._allergies(vid), [allergen])
                self.assertEqual(w.g.node(vid).props["allergy_check"], "declared")
                self.assertTrue(w.g.node(vid).props["needs_staff"])

    def test_no_unsafe_dish_is_ordered_while_asking_for_a_person(self):
        w = memory_waiter()
        vid = w.open_visit(5).visit_id  # the allergy question is open
        r = w.handle(vid, "Nuts, two brownies, and can I see the manager?")
        self.assertEqual(w.bill(vid)["lines"], [])
        self.assertIn("contains", r.text)
        self.assertEqual([a["visit"] for a in w.staff_alerts()], [vid])

    def test_paying_while_asking_for_a_person_keeps_the_alert(self):
        self.w.handle(self.vid, "Two Estrellas please")
        r = self.w.handle(self.vid, "Here you go, can I speak to the manager?")
        self.assertFalse(r.closed)
        self.assertIn("on the way", r.text)
        self.assertEqual([a["visit"] for a in self.w.staff_alerts()], [self.vid])

    def test_a_safety_question_with_a_request_for_a_person_orders_nothing(self):
        for text in ("Could you call the waiter? Could I have the prawns, is it safe for me?",
                     "Can I see the manager, can I get a salad, are they ok for me?",
                     "Two brownies, is that safe for me? Can I speak to a human?",
                     "Two Estrellas and can I see the manager?"):
            with self.subTest(text=text):
                w = memory_waiter()
                vid = w.open_visit(5).visit_id
                w.handle(vid, "No allergies")
                w.handle(vid, text)
                self.assertEqual(w.bill(vid)["lines"], [])
                self.assertEqual([a["visit"] for a in w.staff_alerts()], [vid])

    def test_an_order_with_a_request_for_a_person_does_both(self):
        r = self.w.handle(self.vid, "Two Estrellas please, and get me the waiter")
        self.assertEqual(r.intent, "order")
        self.assertEqual(self.w.bill(self.vid)["lines"][0]["qty"], 2)
        self.assertIn("on the way", r.text)
        self.assertEqual([a["visit"] for a in self.w.staff_alerts()], [self.vid])


class FakeLLM:
    """A client whose classification is fixed by the test."""

    def __init__(self, **out):
        self.out = {"intent": "unknown", "items": [], "allergens": [], "kind": "none", "category": "none",
                    "no_allergies": False, "sentiment": "none", **out}

    @property
    def beta(self):
        from types import SimpleNamespace
        return SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **req):
        from types import SimpleNamespace
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps(self.out))])


def llm_waiter(**out):
    from waiter_brain.llm import LLMUnderstander
    w = memory_waiter()
    w.nlu = LLMUnderstander(w.g, client=FakeLLM(**out))
    return w


class LLMStaffTest(unittest.TestCase):
    def test_the_llm_can_call_a_person(self):
        w = llm_waiter(intent="call_staff")
        vid = w.open_visit(5).visit_id
        r = w.handle(vid, "Could I have a word with someone?")
        self.assertEqual(r.intent, "call_staff")
        self.assertEqual([a["visit"] for a in w.staff_alerts()], [vid])

    def test_the_rules_keep_an_allergy_the_llm_missed(self):
        w = llm_waiter(intent="call_staff")
        vid = w.open_visit(5).visit_id
        w.handle(vid, "Nuts. Can I speak to a human?")
        self.assertEqual(w._allergies(vid), ["allergen:nuts"])

    def test_the_rules_keep_a_request_for_a_person_the_llm_missed(self):
        w = llm_waiter(intent="order", items=[{"item": "item:estrella", "qty": 2}])
        vid = w.open_visit(5).visit_id
        w.handle(vid, "No allergies")
        r = w.handle(vid, "Two Estrellas and can I see the manager?")
        self.assertIn("on the way", r.text)
        self.assertEqual([a["visit"] for a in w.staff_alerts()], [vid])

    def test_an_llm_pay_on_a_typed_card_does_not_close_the_visit(self):
        w = llm_waiter(intent="pay")
        vid = w.open_visit(3).visit_id
        r = w.handle(vid, "my card is 4111 1111 1111 1111")
        self.assertFalse(r.closed)
        self.assertEqual(w.g.node(vid).props["status"], "open")
        self.assertIn("hidden that card number", r.text)


class CardMentionTest(unittest.TestCase):
    """A card number typed into the chat is masked and never taken as payment."""

    def setUp(self):
        self.w = memory_waiter()
        self.vid = self.w.open_visit(3).visit_id
        self.w.handle(self.vid, "No allergies")
        self.w.handle(self.vid, "Two Estrellas please")

    def test_a_typed_card_does_not_close_the_visit(self):
        r = self.w.handle(self.vid, "my card is 4111 1111 1111 1111")
        self.assertFalse(r.closed)
        self.assertEqual(self.w.g.node(self.vid).props["status"], "open")
        self.assertIn("card", r.text.lower())
        self.assertNotIn("Payment of", r.text)

    def test_paying_by_card_still_works(self):
        r = self.w.handle(self.vid, "I'll pay by card")
        self.assertTrue(r.closed)


class TicketTest(unittest.TestCase):
    """Every placed order line becomes a kitchen ticket that staff move along."""

    def setUp(self):
        from helpers import Clock
        self.clock = Clock()
        self.w = memory_waiter(self.clock)
        self.vid = self.w.open_visit(3).visit_id
        self.w.handle(self.vid, "I'm allergic to nuts")

    def order_ribeye(self):
        self.w.handle(self.vid, "The ribeye please")
        self.w.handle(self.vid, "No thanks")
        self.w.handle(self.vid, "No thanks")
        return [t for t in self.w.tickets() if t["item"] == "item:ribeye-steak"][0]

    def test_a_placed_line_creates_a_new_ticket(self):
        t = self.order_ribeye()
        self.assertEqual({k: t[k] for k in ("visit", "table", "item", "name", "qty", "status")},
                         {"visit": self.vid, "table": "3", "item": "item:ribeye-steak", "name": "Ribeye Steak",
                          "qty": 1, "status": "new"})
        self.assertEqual(t["allergies"], ["nuts"])
        self.assertEqual(t["ordered_at"], self.clock.now)
        self.assertIsNone(t["served_at"])
        self.assertTrue(t["id"].startswith(self.vid + ":"))  # stored away and forgotten with its visit

    def test_every_line_gets_a_ticket(self):
        self.w.handle(self.vid, "Two Estrellas and a cola please")
        self.assertEqual(sorted((t["item"], t["qty"]) for t in self.w.tickets()),
                         [("item:cola", 1), ("item:estrella", 2)])

    def test_refused_dishes_get_no_ticket(self):
        self.w.handle(self.vid, "The pear salad please")  # contains walnuts: refused
        self.assertEqual(self.w.tickets(), [])

    def test_an_allergy_cancellation_cancels_the_ticket(self):
        w = memory_waiter()
        vid = w.open_visit(4).visit_id
        w.handle(vid, "We'll have the pear salad")
        w.handle(vid, "Oh wait, I'm allergic to nuts")
        [t] = w.tickets()
        self.assertEqual(t["status"], "cancelled")
        self.assertEqual(t["allergies"], ["nuts"])  # the table's allergies, as they are now

    def test_transitions(self):
        t = self.order_ribeye()
        self.assertEqual(self.w.move_ticket(t["id"], "preparing")["status"], "preparing")
        self.clock.now += 300
        served = self.w.move_ticket(t["id"], "served")
        self.assertEqual((served["status"], served["served_at"]), ("served", self.clock.now))
        from waiter_brain.waiter import TicketConflict
        for status in ("preparing", "served", "new", "cancelled"):
            with self.subTest(status=status), self.assertRaises(TicketConflict):
                self.w.move_ticket(t["id"], status)

    def test_a_new_ticket_can_go_straight_to_served(self):
        self.w.handle(self.vid, "A cola please")
        [t] = self.w.tickets()
        self.assertEqual(self.w.move_ticket(t["id"], "served")["status"], "served")

    def test_a_cancelled_ticket_cannot_move(self):
        from waiter_brain.waiter import TicketConflict
        w = memory_waiter()
        vid = w.open_visit(4).visit_id
        w.handle(vid, "We'll have the pear salad")
        w.handle(vid, "Oh wait, I'm allergic to nuts")
        [t] = w.tickets()
        for status in ("preparing", "served"):
            with self.subTest(status=status), self.assertRaises(TicketConflict):
                w.move_ticket(t["id"], status)

    def test_unknown_ticket(self):
        with self.assertRaises(KeyError):
            self.w.move_ticket("ticket:nope", "served")
        with self.assertRaises(KeyError):
            self.w.move_ticket(self.vid, "served")  # a visit is not a ticket

    def test_filter_by_status(self):
        t = self.order_ribeye()
        self.w.handle(self.vid, "A cola please")
        self.w.move_ticket(t["id"], "preparing")
        self.assertEqual([x["item"] for x in self.w.tickets("preparing")], ["item:ribeye-steak"])
        self.assertEqual([x["item"] for x in self.w.tickets("new")], ["item:cola"])

    def test_tickets_of_closed_visits_are_still_listed(self):
        self.w.handle(self.vid, "A cola please")
        self.w.handle(self.vid, "Here you go")
        self.assertEqual(len(self.w.tickets()), 1)


class RealServingTimeTest(unittest.TestCase):
    """The kitchen's "served" drives the proactive service; the simulated time is only the fallback."""

    def setUp(self):
        from helpers import Clock
        self.clock = Clock()
        self.w = memory_waiter(self.clock)
        self.vid = self.w.open_visit(3).visit_id
        for text in ("No allergies", "The ribeye please", "No thanks", "No thanks"):
            self.w.handle(self.vid, text)
        self.ticket = [t for t in self.w.tickets() if t["item"] == "item:ribeye-steak"][0]

    def first_proactive(self, minutes):
        from waiter_brain.proactive import tick
        for minute in range(1, minutes + 1):
            self.clock.now += 60
            r = tick(self.w, self.vid)
            if r:
                return r.intent, minute
        return None

    def test_check_back_follows_the_real_serving_time(self):
        self.clock.now += 5 * 60
        self.w.move_ticket(self.ticket["id"], "served")
        self.assertEqual(self.first_proactive(15), ("proactive:check_back", 4))

    def test_without_a_kitchen_report_the_simulated_time_stays(self):
        from waiter_brain.waiter import PREP_MINUTES
        fired = self.first_proactive(40)
        self.assertEqual(fired, ("proactive:check_back", PREP_MINUTES["main"] + 4))

    def test_serving_sets_the_order_line(self):
        self.clock.now += 7 * 60
        self.w.move_ticket(self.ticket["id"], "served")
        [line] = self.w.course_lines(self.vid, "main")
        self.assertEqual(line.props["served_at"], self.clock.now)


class TicketMemoryTest(BrainTestCase):
    def paid_visit(self):
        vid, _ = self.run_visit(["No allergies", "A cola please", "Here you go"])
        return vid

    def test_tickets_are_stored_away_and_forgotten_with_their_visit(self):
        from waiter_brain.orchestrator import Orchestrator
        orch = Orchestrator(self.waiter)
        vid = self.paid_visit()
        [t] = self.waiter.tickets()
        orch.store_away(vid)
        self.assertEqual(self.waiter.tickets(), [])
        orch.recall(vid)
        self.assertEqual([x["id"] for x in self.waiter.tickets()], [t["id"]])
        orch.forget_visit(vid)
        self.assertEqual(self.waiter.tickets(), [])
        with open(self.events_path(), encoding="utf-8") as f:
            self.assertNotIn(t["id"], f.read())

    def test_tickets_survive_a_restart(self):
        vid = self.paid_visit()
        before = self.waiter.tickets()
        self.assertEqual(self.restart().tickets(), before)


class OpenVisitMasksTableTest(BrainTestCase):
    def test_the_table_value_is_masked(self):
        vid = self.waiter.open_visit("4111 1111 1111 1111").visit_id
        self.assertEqual(self.waiter.g.node(vid).props["table"], "[card]")
        with open(self.events_path(), encoding="utf-8") as f:
            self.assertNotIn("4111 1111 1111 1111", f.read())

    def test_an_ordinary_table_is_unchanged(self):
        vid = self.waiter.open_visit(7).visit_id
        self.assertEqual(self.waiter.g.node(vid).props["table"], "7")


if __name__ == "__main__":
    unittest.main()
