"""Trust evidence boundaries and hard constraints in the core (finding 2 and the role table of the contract).

Roles go through ``neurons.trust.dispatch(..., role=...)``, the entry every transport uses; library calls without a
role keep Base behaviour. Hard constraints are declared per key and evaluated in ``answer`` against an episode.
"""

import inspect
import unittest

from neurons import EPISODIC, EpisodeBrain, Graph, TrustBrain, TrustError, constraints, declare_constraint
from neurons.graph import FACT
from neurons.trust import dispatch
from brain.fakes import DAY, Clock


def _supports_roles():
    return "role" in inspect.signature(dispatch).parameters


class RoleTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.graph = Graph(clock=self.clock)
        self.brain = TrustBrain(self.graph)
        self.brain.declare_key("k", fields=["x"], risk="low", connector="orders")
        self.brain.ground_document("doc", revision="1", text="For x equal to blue the answer is 7.")
        self.claim = self.brain.capture("k", conditions={"x": "blue"}, answer=7, origin="model", subject="me",
                                        event_id="c")["id"]
        self.events = 0

    def body(self, kind, **payload):
        self.events += 1
        base = {"id": self.claim, "kind": kind, "event_id": f"e{self.events}", "subject": "s"}
        payload = {"E0": {"verdict": "pass"},
                   "E1": {"document": "doc", "quote": "For x equal to blue the answer is 7.",
                          "conditions": {"x": "blue"}, "answer": 7},
                   "E2": {"connector": "orders", "value": 7},
                   "E3": {"verdict": "pass", "generator": "a", "verifier": "b"},
                   "E4": {"outcome": "accept"},
                   "E5": {"decision": "approve"}}[kind] | payload
        return base | payload

    def call(self, operation, body, role):
        self.assertTrue(_supports_roles(), "neurons.trust.dispatch takes no role")
        return dispatch(self.brain, operation, body, role=role)

    def refused(self, operation, body, role, code="forbidden"):
        before = self.graph.seq
        with self.assertRaises(TrustError) as caught:
            self.call(operation, body, role)
        self.assertEqual(caught.exception.code, code, (operation, body.get("kind"), role))
        self.assertEqual(self.graph.seq, before, f"a refused {operation} by {role} wrote")

    def test_each_role_submits_only_its_evidence_kinds(self):
        allowed = {"caller": {"E0", "E4"}, "reporter": {"E0", "E4"}, "connector": {"E2"}, "verifier": {"E1", "E3"},
                   "admin": {"E0", "E1", "E2", "E3", "E4", "E5"}}
        for role, kinds in allowed.items():
            for kind in ("E0", "E1", "E2", "E3", "E4", "E5"):
                with self.subTest(role=role, kind=kind):
                    if kind in kinds:
                        self.assertTrue(self.call("evidence", self.body(kind), role)["accepted"])
                    else:
                        self.refused("evidence", self.body(kind), role)

    def test_weight_above_a_quarter_needs_a_signed_report(self):
        for role in ("caller",):
            self.refused("evidence", self.body("E4", weight=1.0), role)
            self.refused("capture", {"key": "k", "conditions": {"x": "blue"}, "answer": 7, "origin": "model",
                                     "subject": "you", "event_id": "c2", "weight": 0.5}, role)
        self.assertTrue(self.call("evidence", self.body("E4", weight=0.25), "caller")["accepted"])
        self.assertTrue(self.call("evidence", self.body("E4", subject="other", weight=1.0), "reporter")["accepted"])
        self.assertFalse(self.call("capture", {"key": "k", "conditions": {"x": "blue"}, "answer": 7, "origin": "model",
                                               "subject": "you", "event_id": "c3", "weight": 1.0},
                                   "reporter")["replayed"])

    def test_only_admin_declares_keys_and_documents(self):
        for role in ("caller", "reporter", "connector", "verifier"):
            with self.subTest(role=role):
                self.refused("keys", {"key": "k2", "fields": ["x"], "risk": "low"}, role)
                self.refused("documents", {"id": "d2", "revision": "1", "text": "text"}, role)
        self.assertFalse(self.call("keys", {"key": "k2", "fields": ["x"], "risk": "low"}, "admin")["replayed"])

    def test_connector_and_verifier_cannot_capture_or_answer(self):
        for role in ("connector", "verifier"):
            with self.subTest(role=role):
                self.refused("capture", {"key": "k", "conditions": {"x": "red"}, "answer": 1, "origin": "model",
                                         "subject": "s", "event_id": "c9"}, role)
                self.refused("answer", {"subject": "s", "key": "k", "context": {"x": "blue"}}, role)

    def test_an_unknown_role_is_a_bad_request(self):
        self.refused("evidence", self.body("E0"), "root", code="bad_request")
        self.refused("evidence", self.body("E0"), ["caller"], code="bad_request")
        self.refused("evidence", self.body("E0") | {"kind": ["E0"]}, "caller", code="bad_request")

    def test_independent_evidence_through_its_roles_reaches_trusted(self):
        self.call("evidence", self.body("E1"), "verifier")
        for subject in "abc":
            self.call("evidence", self.body("E4", subject=subject, weight=1.0), "reporter")
        self.clock.now += 7 * DAY + 1
        self.assertEqual(self.brain.claim(self.claim, subject="x")["state"], "trusted")

    def test_library_calls_without_a_role_keep_base_behaviour(self):
        self.assertTrue(self.brain.evidence(self.claim, kind="E1", event_id="lib1", subject="s", document="doc",
                                            quote="For x equal to blue the answer is 7.", conditions={"x": "blue"},
                                            answer=7)["accepted"])
        self.assertTrue(self.brain.evidence(self.claim, kind="E4", event_id="lib2", subject="t", outcome="accept",
                                            weight=1.0)["accepted"])
        with self.assertRaises(TrustError) as caught:
            self.brain.evidence(self.claim, kind="E5", event_id="lib3", subject="s", decision="approve")
        self.assertEqual(caught.exception.code, "forbidden")


class ConstraintTest(unittest.TestCase):
    """A café: the flat white contains milk, milk carries the dairy allergen; the espresso carries none."""

    def setUp(self):
        self.graph = Graph(clock=Clock())
        g = self.graph
        for node, kind in (("drink:flat_white", "drink"), ("drink:espresso", "drink"), ("ingredient:milk", "ingredient"),
                           ("allergen:dairy", "allergen")):
            g.add_node(node, kind, FACT)
        g.add_edge("drink:flat_white", "contains", "ingredient:milk", FACT)
        g.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)
        declare_constraint(g, "constraint:allergens", paths=[["contains", "has_allergen"]], record="declares_allergy")
        self.trust, self.episodes = TrustBrain(g), EpisodeBrain(g)

    def declare(self, key="drink.suggest", **options):
        options.setdefault("fields", ["occasion"])
        options.setdefault("constraints", ["constraint:allergens"])
        options.setdefault("item", "answer")
        try:
            return self.trust.declare_key(key, risk="high", connector="menu", **options)
        except TypeError as error:
            self.fail(f"declare_key does not take constraints and item: {error}")

    def trusted_claim(self, key="drink.suggest", answer="drink:flat_white", **conditions):
        claim = self.trust.capture(key, conditions=conditions or {"occasion": "cake"}, answer=answer, origin="model",
                                   subject="s", event_id=f"c-{key}-{answer}")["id"]
        self.trust.evidence(claim, kind="E2", event_id=f"r-{key}-{answer}", subject="menu", connector="menu",
                            value=answer)
        return claim

    def episode(self, subject="s", allergy=True):
        ep = self.episodes.open_episode("visit", subject=subject)
        if allergy:
            self.episodes.record(ep, "declares_allergy", mentions=["allergen:dairy"])
        return ep

    def ask(self, **extra):
        extra.setdefault("context", {"occasion": "cake"})
        try:
            return self.trust.answer(subject="s", key="drink.suggest", **extra)
        except TypeError as error:
            self.fail(f"answer does not take an episode: {error}")

    def test_a_violated_constraint_refuses_a_trusted_answer(self):
        self.declare()
        self.trusted_claim()
        result = self.ask(episode=self.episode())
        self.assertEqual((result["decision"], result["text"]), ("refused", None))
        self.assertEqual([v["constraint"] for v in result["violations"]], ["constraint:allergens"])
        self.assertIsNone(result["claim"], "a refused answer must not hand the forbidden answer to the caller")
        self.assertEqual(self.trust.stats()["answers"].get("refused"), 1)

    def test_no_violation_leaves_the_answer_trusted(self):
        self.declare()
        self.trusted_claim()
        self.assertEqual(self.ask(episode=self.episode(allergy=False))["decision"], "trusted")

    def test_only_the_constraints_a_key_declares_are_evaluated(self):
        declare_constraint(self.graph, "constraint:nuts", paths=[["contains", "has_allergen"]],
                           record="declares_nut_allergy")
        self.declare(constraints=["constraint:nuts"])  # the dairy rule is violated below, but this key does not list it
        claim = self.trusted_claim()
        result = self.ask(episode=self.episode())
        self.assertEqual((result["decision"], result["claim"]["id"]), ("trusted", claim))
        self.trust.declare_key("drink.plain", fields=["occasion"], risk="high", connector="menu")  # no constraints
        plain = self.trusted_claim("drink.plain")
        for extra in ({}, {"episode": self.episode()}):  # a key without constraints ignores the episode
            result = self.trust.answer(subject="s", key="drink.plain", context={"occasion": "cake"}, **extra)
            self.assertEqual((result["decision"], result["claim"]["id"]), ("trusted", plain))

    def test_a_record_reading_constraint_without_an_episode_asks_for_it(self):
        self.declare()
        self.trusted_claim()
        result = self.ask()
        self.assertEqual((result["decision"], result["missing"]), ("clarify", ["episode"]))

    def test_the_item_can_be_a_field(self):
        self.declare("drink.price", fields=["drink"], item="drink")
        self.trusted_claim("drink.price", answer=3, drink="drink:flat_white")
        result = self.trust.answer(subject="s", key="drink.price", context={"drink": "drink:flat_white"},
                                   episode=self.episode())
        self.assertEqual(result["decision"], "refused")
        espresso = self.trusted_claim("drink.price", answer=2, drink="drink:espresso")
        result = self.trust.answer(subject="s", key="drink.price", context={"drink": "drink:espresso"},
                                   episode=self.episode())
        self.assertEqual((result["decision"], result["claim"]["id"]), ("trusted", espresso))

    def test_a_provisional_answer_is_refused_too(self):
        self.trust.declare_key("drink.pair", fields=["occasion"], risk="low", constraints=["constraint:allergens"],
                               item="answer")
        claim = None
        for subject in ("a", "b"):
            claim = self.trust.capture("drink.pair", conditions={"occasion": "cake"}, answer="drink:flat_white",
                                       origin="model", subject=subject, event_id=f"p-{subject}", weight=1.0)["id"]
        self.trust.evidence(claim, kind="E0", event_id="v", subject="s", verdict="pass")
        self.assertEqual(self.trust.answer(subject="s", key="drink.pair", context={"occasion": "cake"},
                                           episode=self.episode(allergy=False))["decision"], "provisional")
        self.assertEqual(self.trust.answer(subject="s", key="drink.pair", context={"occasion": "cake"},
                                           episode=self.episode())["decision"], "refused")

    def test_another_subjects_episode_and_a_missing_one_give_the_same_error(self):
        self.declare()
        self.trusted_claim()
        errors = []
        for ep in (self.episode(subject="bob"), "visit:9999"):
            with self.assertRaises(TrustError) as caught:
                self.ask(episode=ep)
            errors.append((caught.exception.code, str(caught.exception)))
        self.assertEqual(errors[0], errors[1])
        self.assertEqual(errors[0][0], "forbidden")

    def test_constraints_must_be_declared_and_come_with_an_item(self):
        with self.assertRaises(TrustError) as caught:
            self.trust.declare_key("k1", fields=["occasion"], risk="low", constraints=["constraint:nope"], item="answer")
        self.assertEqual(caught.exception.code, "conflict")
        for options in ({"constraints": ["constraint:allergens"]}, {"item": "answer"},
                        {"constraints": ["constraint:allergens"], "item": "unknown_field"},
                        {"constraints": [], "item": "answer"},
                        {"constraints": ["constraint:allergens", "constraint:allergens"], "item": "answer"}):
            with self.subTest(options=options):
                with self.assertRaises(TrustError) as caught:
                    self.trust.declare_key("k2", fields=["occasion"], risk="low", **options)
                self.assertEqual(caught.exception.code, "bad_request")

    def test_redeclaring_a_key_without_constraints_removes_them(self):
        self.declare()
        claim = self.trusted_claim()
        plain = {"fields": ["occasion"], "risk": "high", "connector": "menu"}
        self.assertFalse(self.trust.declare_key("drink.suggest", **plain)["replayed"])
        props = self.graph.node("trust:key:drink.suggest").props
        self.assertNotIn("constraints", props)
        self.assertNotIn("item", props)
        self.assertTrue(self.trust.declare_key("drink.suggest", **plain)["replayed"], "an identical call is a replay")
        for extra in ({}, {"episode": self.episode()}):
            result = self.ask(**extra)
            self.assertEqual((result["decision"], result["claim"]["id"]), ("trusted", claim))
        self.assertNotIn("violations", result, "an answer of a key without constraints keeps Base's shape")

    def test_a_constraint_that_reads_no_records_is_evaluated_without_an_episode(self):
        declare_constraint(self.graph, "constraint:has_ingredients", shape="path", expect="present",
                           paths=[["contains"]], engine="constraint/v1")  # enforced, and it reads no records
        self.declare("drink.made", constraints=["constraint:has_ingredients"])
        self.trusted_claim("drink.made")
        result = self.trust.answer(subject="s", key="drink.made", context={"occasion": "cake"})
        self.assertEqual(result["decision"], "trusted")  # no episode asked for: the rule reads no records
        espresso = self.trusted_claim("drink.made", answer="drink:espresso", occasion="morning")
        self.assertIsNotNone(espresso)
        result = self.trust.answer(subject="s", key="drink.made", context={"occasion": "morning"})
        self.assertEqual((result["decision"], [v["constraint"] for v in result["violations"]]),
                         ("refused", ["constraint:has_ingredients"]))

    def test_a_listed_constraint_made_stored_only_takes_no_part(self):
        self.declare()
        claim = self.trusted_claim()
        # Redeclared as a rule this engine stores but does not evaluate (enforced False) that still reads episode
        # records: counting it would ask for an episode, so the test catches a stored-only rule taking part.
        declare_constraint(self.graph, "constraint:allergens", shape="compare",
                           left="episode.records[declares_allergy].allergen", op="eq", right="item")
        rule = next(c for c in constraints(self.graph) if c["id"] == "constraint:allergens")
        self.assertFalse(rule["enforced"])
        result = self.ask()  # no episode is asked for: the only listed constraint takes no part any more
        self.assertEqual((result["decision"], result["claim"]["id"]), ("trusted", claim))

    def test_an_id_that_is_not_an_episode_is_forbidden(self):
        self.declare()
        self.trusted_claim()
        for node in ("drink:espresso", "trust:key:drink.suggest"):
            with self.subTest(node=node):
                with self.assertRaises(TrustError) as caught:
                    self.ask(episode=node)
                self.assertEqual(caught.exception.code, "forbidden")

    def test_constraint_evaluation_writes_nothing(self):
        self.declare()
        self.trusted_claim()
        ep = self.episode()
        before = self.graph.seq
        self.ask(episode=ep)
        self.assertEqual(self.graph.seq, before)
        self.assertTrue(all(n.layer in (FACT, EPISODIC) for n in self.graph.nodes.values()))


if __name__ == "__main__":
    unittest.main()
