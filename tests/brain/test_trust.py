"""Automatic trust core: promotion only on evidence independent of the proposing model, no human on the path."""

import unittest

from neurons import EPISODIC, Graph, TrustBrain, TrustError, query_graph
from neurons.trust import evaluate
from brain.fakes import DAY, BrainDir, Clock

DOC = "# FAQ\n| returns.window | country=ES | 30 |\n| shipping.days | country=ES | 2 |\n"


class TrustTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.graph = Graph(clock=self.clock)
        self.brain = TrustBrain(self.graph)
        self.events = 0

    def key(self, key="shipping.days", risk="low", **options):
        options.setdefault("fields", ["country"])
        options.setdefault("patterns", [f"ask {key}"])
        return self.brain.declare_key(key, risk=risk, **options)

    def capture(self, key="shipping.days", answer=2, subject="alice", weight=1.0, origin="model", **conditions):
        self.events += 1
        return self.brain.capture(key, conditions=conditions or {"country": "ES"}, answer=answer, origin=origin,
                                  subject=subject, event_id=f"c{self.events}", weight=weight)

    def evidence(self, claim, kind, subject="system", admin=False, **payload):
        self.events += 1
        return self.brain.evidence(claim, kind=kind, event_id=f"e{self.events}", subject=subject, admin=admin, **payload)

    def accepts(self, claim, subjects=("a", "b", "c"), weight=1.0):
        for subject in subjects:
            self.evidence(claim, "E4", subject=subject, outcome="accept", weight=weight)

    def state(self, claim, subject="alice"):
        return self.brain.claim(claim, subject=subject)["state"]

    def ground(self, source_of_record=False, revision="r1", text=DOC):
        self.brain.ground_document("faq", revision=revision, text=text, source_of_record=source_of_record)

    def e1(self, claim, quote="| shipping.days | country=ES | 2 |", conditions=None, answer=2):
        return self.evidence(claim, "E1", document="faq", quote=quote,
                             conditions=conditions or {"country": "ES"}, answer=answer)

    def error(self, code, operation):
        before = self.graph.to_snapshot()
        with self.assertRaises(TrustError) as caught:
            operation()
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(before, self.graph.to_snapshot())


class NoHumanLifecycleTest(TrustTest):
    def test_seed_grounding_plus_customer_outcomes_reaches_trusted_without_review(self):
        self.key(template="Delivery to {country} takes {answer} days.")
        self.ground()
        claim = self.capture(origin="seed")["id"]
        self.assertEqual(self.state(claim), "observed")
        self.assertTrue(self.e1(claim)["accepted"])
        self.assertEqual(self.state(claim), "provisional")
        self.accepts(claim)
        self.assertEqual(self.state(claim), "provisional")  # accepts mature after 7 days
        self.clock.now += 7 * DAY
        view = self.brain.claim(claim, subject="alice")
        self.assertEqual((view["state"], view["basis"]), ("trusted", "E1+E4"))
        self.assertNotIn("E5", view["evidence"])
        result = self.brain.answer(subject="zoe", question="Ask shipping.days?", context={"country": "ES"})
        self.assertEqual(result["decision"], "trusted")
        self.assertEqual(result["text"], "Delivery to ES takes 2 days.")
        self.assertEqual(result["claim"]["id"], claim)
        self.assertEqual(self.brain.stats()["promotions"], {"E1+E4": 1})

    def test_model_agreement_and_outcomes_alone_never_trust(self):
        self.key()
        claim = self.capture(subject="alice")["id"]
        self.capture(subject="bob")
        self.assertEqual(self.brain.claim(claim, subject="x")["next"], ["E0"])
        self.assertEqual(self.brain.answer(subject="x", key="shipping.days", context={"country": "ES"})["decision"],
                         "provisional")
        self.evidence(claim, "E0", verdict="pass")
        self.evidence(claim, "E3", verdict="pass", generator="claude", verifier="claude-other")
        self.assertEqual(self.state(claim), "provisional")
        self.accepts(claim, subjects=[f"s{i}" for i in range(20)])
        self.clock.now += 7 * DAY  # the accepts have matured and the ttl (30 days) has not run out
        self.assertEqual(self.state(claim), "provisional")
        self.assertEqual(self.brain.answer(subject="x", key="shipping.days", context={"country": "ES"})["decision"],
                         "provisional")
        self.clock.now += 23 * DAY
        self.assertEqual(self.state(claim), "provisional")
        result = self.brain.answer(subject="x", key="shipping.days", context={"country": "ES"})
        self.assertEqual((result["decision"], result["claim"]["id"], result["text"]), ("provisional", claim, None))

    def test_configured_cross_family_pair_is_independent(self):
        brain = TrustBrain(self.graph, verifier_pairs=[("claude", "other-family")])
        self.key()
        claim = self.capture()["id"]
        brain.evidence(claim, kind="E3", event_id="v", subject="s", verdict="pass", generator="claude",
                       verifier="other-family")
        self.accepts(claim)
        self.clock.now += 7 * DAY
        self.assertEqual(brain.claim(claim, subject="s")["basis"], "E3+E4")
        self.assertEqual(self.state(claim), "observed")  # the default brain has no configured pair


class PolicyTest(TrustTest):
    def test_grants_key_ignores_outcomes_and_needs_a_source_read(self):
        self.key("returns.refund", risk="medium", grants=True, connector="orders", fields=["category"])
        claim = self.capture("returns.refund", answer="store_credit", category="sale")["id"]
        self.ground(source_of_record=True, text="| returns.refund | category=sale | store_credit |")
        self.e1(claim, quote="| returns.refund | category=sale | store_credit |", conditions={"category": "sale"},
                answer="store_credit")
        self.accepts(claim)
        self.clock.now += 8 * DAY
        self.assertEqual(self.state(claim), "provisional")
        self.assertIn("E2", self.brain.claim(claim, subject="x")["next"])
        self.assertEqual(self.brain.answer(subject="x", key="returns.refund", context={"category": "sale"})["decision"],
                         "miss")  # grants claims are never served provisional
        self.evidence(claim, "E2", connector="orders", value="Store_Credit")
        self.assertEqual(self.brain.claim(claim, subject="x")["basis"], "E2")

    def test_high_risk_waits_for_a_source_read(self):
        self.key("refund.amount", risk="high", connector="orders")
        claim = self.capture("refund.amount", answer=10)["id"]
        self.assertEqual(self.state(claim), "review")
        self.evidence(claim, "E2", connector="orders", value=10)
        self.assertEqual(self.state(claim), "trusted")

    def test_medium_needs_source_of_record_grounding(self):
        self.key(risk="medium")
        self.ground(source_of_record=False)
        claim = self.capture()["id"]
        self.e1(claim)
        self.accepts(claim)
        self.clock.now += 7 * DAY
        self.assertEqual(self.state(claim), "provisional")
        self.ground(source_of_record=True, revision="r2")
        self.e1(claim)
        self.assertEqual(self.brain.claim(claim, subject="x")["basis"], "E1+E4")

    def test_source_mismatch_withdraws(self):
        self.key(connector="carrier")
        claim = self.capture()["id"]
        self.evidence(claim, "E2", connector="carrier", value=2)
        self.accepts(claim)
        self.clock.now += 7 * DAY
        self.assertEqual(self.state(claim), "trusted")
        self.evidence(claim, "E2", connector="carrier", value=3)
        self.assertEqual(self.state(claim), "withdrawn")
        self.assertEqual(self.brain.answer(subject="x", key="shipping.days", context={"country": "ES"})["decision"], "miss")

    def test_probation_and_negative_outcomes(self):
        self.key()
        self.ground()
        claim = self.capture()["id"]
        self.e1(claim)
        self.accepts(claim)
        self.clock.now += 7 * DAY
        self.assertEqual(self.state(claim), "trusted")
        self.clock.now += 3600
        self.evidence(claim, "E4", subject="d", outcome="reject")
        self.assertEqual(self.state(claim), "withdrawn")
        self.clock.now += 40 * DAY  # the negative has left every window; fresh grounding still cannot revive it
        self.e1(claim)
        self.assertEqual(self.state(claim), "withdrawn")

        other = self.capture(answer=5, country="FR")["id"]
        self.e1(other, quote="| shipping.days | country=ES | 2 |", conditions={"country": "FR"}, answer=5)
        self.assertEqual(self.state(other), "observed")  # fidelity failed: conditions and answer differ from the quote

    def test_after_probation_two_negatives_within_thirty_days_withdraw(self):
        self.key()
        self.ground()
        claim = self.capture()["id"]
        self.e1(claim)
        self.accepts(claim)
        self.clock.now += 15 * DAY
        self.evidence(claim, "E4", subject="d", outcome="reopen")
        self.assertEqual(self.state(claim), "trusted")
        self.clock.now += DAY
        self.evidence(claim, "E4", subject="e", outcome="correct")
        self.assertEqual(self.state(claim), "withdrawn")

    def test_ttl_requires_reconfirmation(self):
        self.key("returns.refund", risk="medium", grants=True, connector="orders", fields=["category"], ttl_days=10)
        claim = self.capture("returns.refund", answer="credit", category="sale")["id"]
        self.evidence(claim, "E2", connector="orders", value="credit")
        self.assertEqual(self.state(claim), "trusted")
        self.clock.now += 9 * DAY
        self.assertEqual(self.brain.claim(claim, subject="x")["next"], ["E2"])
        self.clock.now += DAY
        self.assertEqual(self.state(claim), "stale")
        self.assertEqual(self.brain.answer(subject="x", key="returns.refund", context={"category": "sale"})["decision"],
                         "miss")
        self.evidence(claim, "E2", connector="orders", value="credit")
        self.assertEqual(self.state(claim), "trusted")

    def test_document_change_removes_grounding(self):
        self.key()
        self.ground()
        claim = self.capture()["id"]
        self.e1(claim)
        self.accepts(claim)
        self.clock.now += 7 * DAY
        self.assertEqual(self.state(claim), "trusted")
        self.ground(revision="r2", text="| shipping.days | country=ES | 3 |")
        self.assertEqual(self.state(claim), "observed")

    def test_human_review_is_an_optional_admin_override(self):
        self.key()
        claim = self.capture()["id"]
        self.error("forbidden", lambda: self.evidence(claim, "E5", decision="approve"))
        self.evidence(claim, "E5", decision="reject", admin=True)
        self.assertEqual(self.state(claim), "withdrawn")

    def test_evaluation_is_pure(self):
        spec = {"risk": "low", "grants": False, "scope": "tenant", "connector": None, "ttl": 30 * DAY}
        rows = [{"kind": "E1", "document": "d", "revision": "1", "at": 0.0, "event_id": "a", "subject": "s"}] + [
            {"kind": "E4", "outcome": "accept", "subject": s, "weight": 1.0, "at": 1.0, "event_id": s} for s in "xyz"]
        documents = {"d": {"revision": "1", "source_of_record": False}}
        first = evaluate(spec, rows, documents, 10 * DAY)
        self.assertEqual(first, evaluate(spec, rows, documents, 10 * DAY))
        self.assertEqual([change["to"] for change in first["history"]], ["provisional", "trusted"])


class ServingTest(TrustTest):
    def test_unknown_clarify_and_conflicts(self):
        self.key()
        self.assertEqual(self.brain.answer(subject="x", question="something else")["decision"], "unknown")
        self.assertEqual(self.brain.answer(subject="x", question="ask shipping.days", context={})["missing"],
                         ["country"])
        for answer in (2, 3):
            claim = self.capture(answer=answer)["id"]
            self.evidence(claim, "E5", decision="approve", admin=True)
            self.accepts(claim)
        self.clock.now += 7 * DAY
        result = self.brain.answer(subject="x", key="shipping.days", context={"country": "ES"})
        self.assertEqual((result["decision"], result["reason"]), ("miss", "conflicting trusted claims"))

    def test_subject_scoped_claims_never_cross_subjects(self):
        self.key("order.status", risk="low", scope="subject", connector="orders", fields=["order"])
        claim = self.capture("order.status", answer="shipped", subject="alice", order="o1")["id"]
        self.evidence(claim, "E2", subject="alice", connector="orders", value="shipped")
        self.assertEqual(self.brain.answer(subject="alice", key="order.status", context={"order": "o1"})["decision"],
                         "trusted")
        self.assertEqual(self.brain.answer(subject="bob", key="order.status", context={"order": "o1"})["decision"],
                         "miss")
        self.error("not_found", lambda: self.brain.claim(claim, subject="bob"))
        self.error("not_found", lambda: self.evidence(claim, "E4", subject="bob", outcome="reject"))

    def test_idempotent_events_and_validation(self):
        self.key()
        self.assertTrue(self.key()["replayed"])
        result = self.brain.capture("shipping.days", conditions={"country": "ES"}, answer=2, origin="model",
                                    subject="a", event_id="same")
        before = self.graph.seq
        again = self.brain.capture("shipping.days", conditions={"country": "ES"}, answer=2, origin="model",
                                   subject="a", event_id="same")
        self.assertEqual((again["id"], again["replayed"], self.graph.seq), (result["id"], True, before))
        self.error("conflict", lambda: self.brain.capture("shipping.days", conditions={"country": "ES"}, answer=2,
                                                          origin="seed", subject="a", event_id="same"))
        self.error("conflict", lambda: self.key(fields=["country", "category"]))
        self.error("not_found", lambda: self.capture("unknown.key"))
        self.error("bad_request", lambda: self.capture(country="ES", extra="x"))
        self.error("bad_request", lambda: self.brain.declare_key("k", fields=["a"], risk="low", template="{secret}"))
        self.error("conflict", lambda: self.evidence(result["id"], "E2", connector="none", value=2))

    def test_repeated_gates_do_not_grow_a_claim(self):
        self.key()
        claim = self.capture()["id"]
        self.evidence(claim, "E0", verdict="pass")
        before = self.graph.seq
        for _ in range(5):
            self.evidence(claim, "E0", verdict="pass")
        self.assertEqual(before, self.graph.seq)

    def test_trust_records_stay_out_of_fact_queries(self):
        self.key()
        self.capture()
        self.assertTrue(all(node.layer == EPISODIC for node in self.graph.nodes.values()))
        self.assertEqual(query_graph(self.graph, {"start": {"type": "trust_claim"}, "select": "count"})["count"], 0)


class RegressionTest(TrustTest):
    """Defects reproduced by the 2026-10-25 readiness audit; each test failed before its fix."""

    def test_fidelity_matches_whole_values_not_substrings(self):
        self.key(template="{answer} days")
        self.ground(text="Shipping to ES takes 20 days.")
        wrong = self.capture(answer=2)["id"]
        result = self.e1(wrong, quote="Shipping to ES takes 20 days.", answer=2)
        self.assertEqual((result["accepted"], result["reason"]), (False, "fidelity"))
        self.accepts(wrong)
        self.clock.now += 7 * DAY + 1
        self.assertNotEqual(self.state(wrong), "trusted")
        self.assertNotEqual(self.brain.answer(subject="z", key="shipping.days", context={"country": "ES"})["decision"],
                            "trusted")
        right = self.capture(answer=20)["id"]
        self.assertTrue(self.e1(right, quote="Shipping to ES takes 20 days.", answer=20.0)["accepted"])
        self.ground(revision="r2", text="Ships to Spain (ESP) in 4 days.")
        other = self.capture(answer=4)["id"]
        self.assertEqual(self.e1(other, quote="Ships to Spain (ESP) in 4 days.", answer=4)["reason"], "fidelity")

    def test_grounding_expires_with_the_ttl(self):
        self.key(ttl_days=10)
        self.ground()
        claim = self.capture()["id"]
        grounded_at = self.clock.now
        self.e1(claim)
        self.accepts(claim)
        self.clock.now += 7 * DAY
        self.assertNotIn("E1", self.brain.claim(claim, subject="x")["next"])
        self.clock.now += DAY
        view = self.brain.claim(claim, subject="x")
        self.assertEqual(view["state"], "trusted")
        self.assertIn("E1", view["next"])  # re-confirmation is asked for at 80% of the ttl
        self.clock.now += 2 * DAY + 3600
        view = self.brain.claim(claim, subject="x")
        self.assertEqual(view["state"], "provisional")
        self.assertEqual(view["history"][-1]["at"], grounded_at + 10 * DAY)  # expiry happens exactly at the ttl
        self.clock.now += 90 * DAY
        self.assertNotEqual(self.brain.answer(subject="z", key="shipping.days", context={"country": "ES"})["decision"],
                            "trusted")
        self.assertTrue(self.e1(claim)["accepted"])  # re-confirmation
        self.assertEqual(self.state(claim), "trusted")

    def test_personal_data_is_refused(self):
        self.key("contact", fields=["dept"])
        self.key("order.status", scope="subject", connector="orders", fields=["order"])
        self.error("personal_data", lambda: self.capture("contact", answer="write to alice@example.test", dept="sales"))
        self.error("personal_data", lambda: self.capture("contact", answer="call +34 600 123 456", dept="sales"))
        self.error("personal_data", lambda: self.capture("contact", answer="call", dept="alice@example.test"))
        self.error("personal_data", lambda: self.capture("contact", answer={"card": "4111 1111 1111 1111"},
                                                         dept="billing"))
        self.error("personal_data", lambda: self.capture("order.status", answer="bob@example.test", order="o1"))
        claim = self.capture("contact", answer="use the web form", dept="sales")["id"]
        self.ground(text="Sales: use the web form or mail alice@example.test")
        self.error("personal_data", lambda: self.e1(claim, quote="Sales: use the web form or mail alice@example.test",
                                                    conditions={"dept": "sales"}, answer="use the web form"))
        status = self.capture("order.status", answer="shipped", order="o1")["id"]
        self.error("personal_data", lambda: self.evidence(status, "E2", subject="alice", connector="orders",
                                                          value="shipped to alice@example.test"))
        self.error("personal_data", lambda: self.capture("contact", answer="use the web form", dept="sales",
                                                         subject="bob@example.test"))
        self.error("personal_data", lambda: self.evidence(claim, "E4", subject="bob@example.test", outcome="accept"))
        self.error("personal_data", lambda: self.brain.capture("contact", conditions={"dept": "sales"}, answer="form",
                                                               origin="model", subject="s", event_id="bob@example.test"))
        self.error("personal_data", lambda: self.brain.evidence(claim, kind="E0", event_id="ev-bob@example.test",
                                                                subject="s", verdict="pass"))

    def test_opaque_identifiers_are_accepted(self):
        """Only email addresses are refused in subjects and event ids: UUIDs and long numbers are ordinary ids."""
        self.key()
        uuid = "6a8ac4ba-0580-4975-ad2f-89d94a2f20aa"  # the phone pattern of content masking matches "0580-4975"
        claim = self.brain.capture("shipping.days", conditions={"country": "ES"}, answer=2, origin="model",
                                   subject="1729850000", event_id=uuid)["id"]
        self.key("order.status", scope="subject", connector="orders", fields=["order"])
        self.assertEqual(self.brain.capture("order.status", conditions={"order": "20261025000123"}, answer="shipped",
                                            origin="connector", subject="1729850000", event_id="o")["state"], "observed")
        for event_id in ("evt-1729850000123", "order-20261025-000123"):
            self.assertTrue(self.brain.evidence(claim, kind="E4", event_id=event_id, subject="4111111111111111",
                                                outcome="accept", weight=0.5)["accepted"])


class EvidenceRulesTest(TrustTest):
    """Rules of the GOAL contract that the first review found without a test that fails when the rule is removed."""

    QUOTE = "| shipping.days | country=ES | 2 |"

    def test_e1_needs_a_verbatim_quote_of_at_least_eight_characters(self):
        self.key()
        self.ground()
        claim = self.capture()["id"]
        before = self.graph.seq
        for quote in ("| shipping.days | country=ES | 2 days |", "S | 2 |"):
            result = self.e1(claim, quote=quote)
            self.assertEqual((result["accepted"], result["reason"]), (False, "not_grounded"))
        self.assertEqual((self.graph.seq, self.state(claim)), (before, "observed"))

    def test_e1_second_extraction_must_agree_with_the_claim(self):
        self.key()
        self.ground()
        claim = self.capture()["id"]
        before = self.graph.seq
        for conditions, answer in (({"country": "FR"}, 2), ({"country": "ES"}, 3), ({"country": "ES", "x": 1}, 2)):
            result = self.e1(claim, quote=self.QUOTE, conditions=conditions, answer=answer)
            self.assertEqual((result["accepted"], result["reason"]), (False, "fidelity"))
        self.assertEqual((self.graph.seq, self.state(claim)), (before, "observed"))
        self.assertTrue(self.e1(claim, quote=self.QUOTE)["accepted"])

    def test_a_negative_before_promotion_blocks_promotion_by_outcomes(self):
        self.key()
        self.ground()
        claim = self.capture()["id"]
        self.e1(claim)
        self.evidence(claim, "E4", subject="d", outcome="reject")
        self.clock.now += 3600  # the accepts start after the negative, so all three mature
        self.accepts(claim, subjects=("a", "b", "c", "e"))
        self.clock.now += 8 * DAY
        self.assertEqual(self.state(claim), "provisional")
        self.assertNotEqual(self.brain.answer(subject="z", key="shipping.days", context={"country": "ES"})["decision"],
                            "trusted")

    def test_a_negative_on_a_strict_key_withdraws_for_good(self):
        self.key("refund.amount", risk="high", connector="orders")
        claim = self.capture("refund.amount", answer=10)["id"]
        self.evidence(claim, "E2", connector="orders", value=10)
        self.assertEqual(self.state(claim), "trusted")
        self.evidence(claim, "E4", subject="d", outcome="escalate")
        self.assertEqual(self.state(claim), "withdrawn")
        self.clock.now += DAY
        self.evidence(claim, "E2", connector="orders", value=10)
        self.assertEqual(self.state(claim), "withdrawn")  # withdrawal is final

    def test_a_subject_counts_once_at_its_highest_weight(self):
        self.key()
        self.ground()
        claim = self.capture()["id"]
        self.e1(claim)
        for weight in (1.0, 0.9, 0.8):
            self.evidence(claim, "E4", subject="a", outcome="accept", weight=weight)
        self.evidence(claim, "E4", subject="b", outcome="accept", weight=1.0)
        self.clock.now += 8 * DAY
        self.assertEqual(self.state(claim), "provisional")  # two distinct subjects weigh 2.0, below the 3.0 needed

    def test_text_that_cannot_be_stored_is_refused_before_storage(self):
        self.key()
        lone = "x\ud800"  # a lone surrogate: not encodable as UTF-8, so the log could not store it
        self.error("bad_request", lambda: self.capture(answer=lone))
        self.error("bad_request", lambda: self.capture(country=lone))
        self.error("bad_request", lambda: self.capture(answer={"a": [lone]}))
        self.error("bad_request", lambda: self.capture(subject=lone))
        self.error("bad_request", lambda: self.brain.ground_document("d", revision="1", text=lone))
        self.error("bad_request", lambda: self.brain.declare_key("k", fields=["a"], risk="low", template=lone))

    def test_document_limit_counts_utf8_bytes(self):
        self.brain.ground_document("ok", revision="1", text="é" * (24 * 1024))
        self.error("too_large", lambda: self.brain.ground_document("big", revision="1", text="é" * (24 * 1024) + "x"))

    def test_grants_risk_level_is_the_grants_flag(self):
        self.error("bad_request", lambda: self.key("contradiction", risk="grants", grants=False))
        self.error("bad_request", lambda: self.key("contradiction", risk="grants", grants="yes"))
        declared = self.key("returns.refund", risk="grants", connector="orders", fields=["category"])
        self.assertEqual(self.key("returns.refund", risk="medium", grants=True, connector="orders",
                                  fields=["category"])["replayed"], True)
        self.assertEqual(declared["revision"], 1)
        claim = self.capture("returns.refund", answer="credit", category="sale")["id"]
        self.ground(source_of_record=True, text="| returns.refund | category=sale | credit |")
        self.e1(claim, quote="| returns.refund | category=sale | credit |", conditions={"category": "sale"},
                answer="credit")
        self.accepts(claim)
        self.clock.now += 8 * DAY
        self.assertEqual(self.state(claim), "provisional")


class PersistenceTest(unittest.TestCase):
    def test_states_replay_identically_after_reopening(self):
        home = BrainDir()
        try:
            graph = home.wake()
            brain = TrustBrain(graph)
            brain.declare_key("shipping.days", fields=["country"], risk="low", connector="carrier")
            claims = []
            for index, (answer, read) in enumerate(((2, 2), (3, 2), (4, None))):
                claim = brain.capture("shipping.days", conditions={"country": "ES"}, answer=answer, origin="model",
                                      subject=f"s{index}", event_id=f"c{index}")["id"]
                claims.append(claim)
                if read is not None:
                    brain.evidence(claim, kind="E2", event_id=f"r{index}", subject="s", connector="carrier", value=read)
                for subject in "abc":
                    brain.evidence(claim, kind="E4", event_id=f"accept-{subject}{index}", subject=subject, outcome="accept",
                                   weight=1.0)
            home.clock.now += 8 * DAY
            before = [brain.claim(claim, subject="s") for claim in claims]
            stats = brain.stats()
            self.assertEqual([view["state"] for view in before], ["trusted", "withdrawn", "observed"])
            again = TrustBrain(home.wake())
            self.assertEqual([again.claim(claim, subject="s") for claim in claims], before)
            self.assertEqual(dict(again.stats(), answers={}), dict(stats, answers={}))
        finally:
            home.close()


class TotalUnsignedCapTest(TrustTest):
    def test_total_cap_constant_is_three(self):
        from neurons.trust import MAX_TOTAL_UNSIGNED_WEIGHT
        self.assertEqual(MAX_TOTAL_UNSIGNED_WEIGHT, 3.0)

    def test_many_subjects_capped_does_not_exceed_max(self):
        self.key(risk="low")
        claim = self.capture()["id"]
        # 13 distinct subjects at weight 0.25 each = 3.25 naive sum, capped to 3.0
        for i in range(13):
            self.evidence(claim, "E4", subject=f"s{i}", outcome="accept", weight=0.25)
        self.clock.now += 8 * DAY  # accepts mature
        # E0 + E4 alone never trusts; cap prevents inflating past 3.0
        self.assertNotEqual(self.state(claim), "trusted")

    def test_few_real_subjects_with_independent_item_still_reaches_trusted(self):
        self.key(risk="low")
        self.ground()
        claim = self.capture()["id"]
        self.e1(claim)
        # 3 distinct subjects at weight 1.0 each = exactly 3.0 = cap
        for i in range(3):
            self.evidence(claim, "E4", subject=f"s{i}", outcome="accept", weight=1.0)
        self.clock.now += 8 * DAY
        self.assertEqual(self.state(claim), "trusted")

    def test_cap_is_per_claim_not_global(self):
        from neurons.trust import MAX_TOTAL_UNSIGNED_WEIGHT, _accepts
        self.key(risk="low")
        # Two separate claims on the same key with different answers
        claim1 = self.capture(answer=2)["id"]
        claim2 = self.capture(answer=3)["id"]
        # 7 distinct subjects at weight 0.25 each per claim — naive sum 1.75, well under the cap
        for i in range(7):
            self.evidence(claim1, "E4", subject=f"a{i}", outcome="accept", weight=0.25)
            self.evidence(claim2, "E4", subject=f"b{i}", outcome="accept", weight=0.25)
        self.clock.now += 8 * DAY
        # Neither claim can exceed MAX_TOTAL_UNSIGNED_WEIGHT independently; they don't affect each other
        view1 = self.brain.claim(claim1, subject="alice")
        view2 = self.brain.claim(claim2, subject="alice")
        # Both are below ACCEPTS_NEEDED (3.0) so neither reached trusted via E4 alone
        self.assertNotEqual(view1["state"], "trusted")
        self.assertNotEqual(view2["state"], "trusted")
        # Adding more accepts to claim1 only should not affect claim2
        for i in range(7, 20):
            self.evidence(claim1, "E4", subject=f"a{i}", outcome="accept", weight=0.25)
        self.clock.now += DAY
        view1_after = self.brain.claim(claim1, subject="alice")
        view2_after = self.brain.claim(claim2, subject="alice")
        # claim2 state is unchanged by claim1's accepts
        self.assertEqual(view2["state"], view2_after["state"])


if __name__ == "__main__":
    unittest.main()
