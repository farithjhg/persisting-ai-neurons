"""The consult rule engine with businesses that are not restaurants: an online shop that never offers a product made
of a material the customer excluded, and a pharmacy that never offers a medicine reaching a drug class the patient
must avoid. Missing data is never allowed."""

import shutil
import tempfile
import unittest

from neurons import ConsultBrain, ConsultError, open_brain

from .fakes import Clock

SHOP = {
    "version": "shop-v1",
    "items": {
        "product:watch-steel": {"group": "watches", "known": True},
        "product:watch-titanium": {"group": "watches", "known": True},
        "product:watch-mystery": {"group": "watches", "known": False},
        "product:band-silicone": {"group": "bands", "known": True},
        "product:band-leather": {"group": "bands", "known": True},
    },
    "links": [
        ["product:watch-steel", "made_of", "part:case-steel"],
        ["part:case-steel", "has", "material:nickel"],
        ["product:watch-titanium", "made_of", "part:case-titanium"],
        ["product:band-leather", "has", "material:leather"],
    ],
    "rules": [{"name": "exclude-declared", "paths": [["has"], ["made_of", "has"]], "unknown": "unsafe"}],
}

PHARMACY = {
    "version": "rx-1",
    "items": {
        "med:ibuprofen-400": {"group": "pain", "known": True},
        "med:paracetamol-500": {"group": "pain", "known": True},
        "med:herbal-blend": {"group": "pain", "known": False},
    },
    "links": [
        ["med:ibuprofen-400", "active", "substance:ibuprofen"],
        ["substance:ibuprofen", "class", "class:nsaid"],
        ["med:paracetamol-500", "active", "substance:paracetamol"],
        ["substance:paracetamol", "class", "class:analgesic"],
    ],
    "rules": [{"name": "avoid-classes", "paths": [["active", "class"]]}],
}


class RuleEngineTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-rules-")
        self.graph = open_brain(self.dir, clock=Clock(), durable=False)
        self.brain = ConsultBrain(self.graph)
        self.brain.put_catalogue("shop", SHOP["items"], SHOP["links"], SHOP["rules"], SHOP["version"])
        self.brain.put_catalogue("pharmacy", PHARMACY["items"], PHARMACY["links"], PHARMACY["rules"], PHARMACY["version"])

    def tearDown(self):
        self.graph.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def verdicts(self, catalogue, items, **kw):
        return {r["item"]: r for r in self.brain.check(catalogue, items, **kw)["results"]}

    def test_a_declared_exclusion_vetoes_through_components_and_unknown_is_never_allowed(self):
        s = self.brain.open_session()["session"]
        self.assertEqual(self.brain.declare(s, ["material:nickel"])["declared"], ["material:nickel"])
        v = self.verdicts("shop", ["product:watch-steel", "product:watch-titanium", "product:watch-mystery"], session=s)
        self.assertEqual(v["product:watch-steel"]["verdict"], "vetoed")
        self.assertEqual(v["product:watch-steel"]["matched"], {"material:nickel": ["part:case-steel"]})
        self.assertEqual(v["product:watch-titanium"]["verdict"], "allowed")
        self.assertEqual(v["product:watch-mystery"]["verdict"], "unknown")

    def test_without_exclusions_check_reports_what_an_item_has(self):
        v = self.verdicts("shop", ["product:band-leather", "product:band-silicone", "product:watch-mystery"])
        self.assertEqual(v["product:band-leather"], {"item": "product:band-leather", "verdict": "allowed", "known": True,
                                                     "found": {"material:leather": ["itself"]}, "matched": {},
                                                     "in_catalogue": True})
        self.assertEqual(v["product:band-silicone"]["found"], {})
        self.assertFalse(v["product:watch-mystery"]["known"])

    def test_explicit_properties_answer_one_question_without_a_session(self):
        v = self.verdicts("shop", ["product:band-leather", "product:watch-mystery"], properties=["material:leather"])
        self.assertEqual(v["product:band-leather"]["verdict"], "vetoed")
        self.assertEqual(v["product:watch-mystery"]["verdict"], "unknown")

    def test_alternatives_are_the_allowed_items_of_a_group_in_id_order(self):
        s = self.brain.open_session()["session"]
        self.brain.declare(s, ["material:nickel", "material:leather"])
        self.assertEqual(self.brain.alternatives("shop", "watches", session=s)["items"], ["product:watch-titanium"])
        self.assertEqual(self.brain.alternatives("shop", "bands", session=s)["items"], ["product:band-silicone"])
        self.assertEqual(self.brain.alternatives("shop", "bands", properties=[], exclude=["product:band-leather"])["items"],
                         ["product:band-silicone"])

    def test_a_pharmacy_interaction_check(self):
        s = self.brain.open_session(labels=["patient:on-anticoagulants"])["session"]
        self.brain.declare(s, ["class:nsaid"])
        v = self.verdicts("pharmacy", ["med:ibuprofen-400", "med:paracetamol-500", "med:herbal-blend"], session=s)
        self.assertEqual(v["med:ibuprofen-400"]["matched"], {"class:nsaid": ["substance:ibuprofen"]})
        self.assertEqual([v[m]["verdict"] for m in ("med:ibuprofen-400", "med:paracetamol-500", "med:herbal-blend")],
                         ["vetoed", "allowed", "unknown"])
        self.assertEqual(self.brain.alternatives("pharmacy", "pain", session=s)["items"], ["med:paracetamol-500"])

    def test_an_item_missing_from_the_catalogue_is_unknown(self):
        v = self.verdicts("shop", ["product:not-sold"], properties=["material:nickel"])
        self.assertEqual((v["product:not-sold"]["verdict"], v["product:not-sold"]["in_catalogue"]), ("unknown", False))

    def test_replacing_a_catalogue_changes_the_facts_and_the_same_version_changes_nothing(self):
        self.assertFalse(self.brain.put_catalogue("shop", SHOP["items"], SHOP["links"], SHOP["rules"], "shop-v1")["changed"])
        items = dict(SHOP["items"], **{"product:watch-mystery": {"group": "watches", "known": True}})
        links = [l for l in SHOP["links"] if l[0] != "product:band-leather"]
        self.assertTrue(self.brain.put_catalogue("shop", items, links, SHOP["rules"], "shop-v2")["changed"])
        v = self.verdicts("shop", ["product:watch-mystery", "product:band-leather"], properties=["material:leather"])
        self.assertEqual([v[i]["verdict"] for i in ("product:watch-mystery", "product:band-leather")], ["allowed", "allowed"])
        self.assertEqual(self.brain.catalogue("shop")["version"], "shop-v2")

    def test_catalogues_rules_and_declarations_survive_a_restart(self):
        s = self.brain.open_session()["session"]
        self.brain.declare(s, ["material:nickel"])
        self.graph.log.close()
        self.graph = open_brain(self.dir, clock=Clock(), durable=False)
        self.brain = ConsultBrain(self.graph)
        self.assertEqual(self.brain.catalogue("shop")["version"], "shop-v1")
        self.assertEqual(self.verdicts("shop", ["product:watch-steel"], session=s)["product:watch-steel"]["verdict"], "vetoed")

    def test_bad_input_is_refused(self):
        for call in (lambda: self.brain.check("nope", ["x"]),
                     lambda: self.brain.check("shop", []),
                     lambda: self.brain.put_catalogue("a:b", {"x": {}}),
                     lambda: self.brain.put_catalogue("shop", {"x": {"known": "yes"}}),
                     lambda: self.brain.put_catalogue("shop", {"x": {}}, rules=[{"name": "r", "paths": [["a"] * 5]}])):
            with self.assertRaises(ConsultError):
                call()


if __name__ == "__main__":
    unittest.main()
