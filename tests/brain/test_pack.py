"""Domain packs (neurons.pack): a domain's declarations as data, loaded through the admin API of a running brain.

The brain holds no business knowledge: these tests load packs of two businesses into a real server and pin what the
loader may and may not do: idempotent loads, plans that write nothing, ownership between packs, guarded removal of
rules, and exports that never carry what was learned.
"""

import copy
import io
import json
import os
import secrets
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout

from neurons import ConsultBrain
from neurons.graph import Graph
from neurons.pack import MANIFEST_TYPE, Admin, PackError, check, export, load, main, plan, validate
from neurons.server import make_server



def shop(version="1"):
    """A small pack with every section P1 knows."""
    return {
        "schema": "neurons.pack/1", "id": "shop", "version": version,
        "facts": [{"id": "product:lamp", "type": "product", "props": {"name": "Lamp"}},
                  {"id": "product:chair", "type": "product", "props": {"name": "Chair"}},
                  {"id": "material:latex", "type": "material", "props": {"name": "latex"}}],
        "synapses": [{"src": "product:chair", "rel": "made_of", "dst": "material:latex"}],
        "constraints": [{"id": "materials", "shape": "path", "expect": "absent", "paths": [["made_of"]],
                         "record": "excludes_material", "engine": "constraint/v1"}],
        "signals": [{"id": "accepted", "on": "accepted", "relation": "recommends", "delta": 0.2}],
        "catalogues": {"products": {"items": {"product:lamp": {"group": "lighting"},
                                              "product:chair": {"group": "seating"},
                                              "product:desk": {"group": "furniture", "known": False}},
                                    "links": [["product:chair", "made_of", "material:latex"]],
                                    "rules": [{"name": "materials", "paths": [["made_of"]]}]}},
    }


class CountingAdmin(Admin):
    """Records every call, so a test can say nothing was written."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.calls = []

    def call(self, method, path, body=None, missing_ok=False):
        self.calls.append((method, path))
        return super().call(method, path, body, missing_ok)

    def writes(self):
        return [c for c in self.calls if c[0] != "GET"]


class PackTestCase(unittest.TestCase):
    def setUp(self):
        self.graph = Graph()
        self.admin_token = secrets.token_urlsafe(16)
        self.server = make_server(self.graph, secrets.token_urlsafe(16), "b", admin_token=self.admin_token)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.admin = CountingAdmin(self.url, "b", self.admin_token)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def manifest(self, pid):
        node = self.graph.node(f"pack:{pid}")
        return None if node is None else node.props


class ValidateTest(unittest.TestCase):
    def test_a_valid_pack_is_normalised(self):
        p = validate(shop())
        self.assertEqual(p["constraints"][0]["id"], "constraint:materials")
        self.assertEqual(p["constraints"][0]["owner"], "usecase:shop")
        self.assertEqual(p["signals"][0]["id"], "signal:accepted")
        self.assertEqual(p["synapses"][0]["weight"], 1.0)

    def test_malformed_packs_are_refused(self):
        bad = []
        for change in (lambda p: p.update(schema="neurons.pack/2"), lambda p: p.update(id="Shop!"),
                       lambda p: p.update(extra=1), lambda p: p["facts"].append(dict(p["facts"][0])),
                       lambda p: p["facts"].append({"id": "pack:x", "type": "t"}),
                       lambda p: p["synapses"].append({"src": "product:lamp", "rel": "r", "dst": "nowhere"}),
                       lambda p: p["synapses"].append(dict(p["synapses"][0])),
                       lambda p: p["constraints"].append(dict(p["constraints"][0])),
                       lambda p: p["catalogues"]["products"].update(extra=1), lambda p: p.update(version=""),
                       lambda p: p["facts"].append({"id": "a b", "type": "t"})):
            p = shop()
            change(p)
            bad.append(p)
        bad.append([])
        for p in bad:
            with self.assertRaises(PackError) as caught:
                validate(p)
            self.assertEqual(caught.exception.code, "invalid")


class LoadTest(PackTestCase):
    def test_load_declares_everything_and_writes_a_manifest(self):
        result = load(shop(), self.admin)
        self.assertEqual(result["refusals"], [])
        self.assertEqual({s["do"] for s in result["steps"]}, {"create"})
        self.assertEqual(self.graph.node("product:lamp").props, {"name": "Lamp"})
        self.assertIsNotNone(self.graph.edge("product:chair", "made_of", "material:latex", "fact"))
        self.assertEqual(self.graph.node("constraint:materials").props["owner"], "usecase:shop")
        self.assertIsNotNone(self.graph.node("signal:accepted"))
        verdicts = ConsultBrain(self.graph).check("products", ["product:lamp", "product:chair", "product:desk"],
                                                  properties=["material:latex"])["results"]
        self.assertEqual([v["verdict"] for v in verdicts], ["allowed", "vetoed", "unknown"])
        m = self.manifest("shop")
        self.assertEqual((self.graph.node("pack:shop").type, m["version"]), (MANIFEST_TYPE, "1"))
        self.assertEqual(m["owns"]["catalogue"], ["products"])

    def test_loading_the_same_pack_again_writes_nothing(self):
        load(shop(), self.admin)
        self.admin.calls.clear()
        result = load(shop(), self.admin)
        self.assertEqual((result["steps"], self.admin.writes()), ([], []))

    def test_a_new_version_replaces_only_what_changed(self):
        load(shop(), self.admin)
        p = shop("2")
        p["facts"][0]["props"]["name"] = "Floor lamp"
        self.admin.calls.clear()
        result = load(p, self.admin)
        changed = [(s["do"], s["kind"], s["id"]) for s in result["steps"] if s["do"] != "keep"]
        self.assertEqual(changed, [("replace", "fact", "product:lamp")])
        self.assertEqual([w for w in self.admin.writes() if "/facts/pack%3Ashop" not in w[1]],
                         [("PUT", "/facts/product%3Alamp")])
        self.assertEqual(self.graph.node("product:lamp").props["name"], "Floor lamp")
        self.assertEqual(self.manifest("shop")["version"], "2")

    def test_a_plan_writes_nothing(self):
        load(shop(), self.admin)
        p = shop("2")
        p["facts"] = p["facts"][:1]
        p["synapses"] = []
        self.admin.calls.clear()
        result = plan(p, self.admin)
        self.assertEqual(self.admin.writes(), [])
        removed = {(s["kind"], s["id"]) for s in result["steps"] if s["do"] == "remove"}
        self.assertEqual(removed, {("fact", "product:chair"), ("fact", "material:latex"),
                                   ("synapse", "product:chair|made_of|material:latex")})

    def test_removed_declarations_go_and_the_manifest_follows(self):
        load(shop(), self.admin)
        p = shop("2")
        p["facts"] = p["facts"][:1]
        p["synapses"] = []
        p["catalogues"]["products"]["links"] = []
        p["catalogues"]["products"]["items"] = {"product:lamp": {"group": "lighting"}}
        load(p, self.admin, allow_rule_changes=True)  # dropping a catalogue link is a rule change
        self.assertIsNone(self.graph.node("product:chair"))
        self.assertIsNone(self.graph.edge("product:chair", "made_of", "material:latex", "fact"))
        self.assertEqual(self.manifest("shop")["owns"]["fact"], ["product:lamp"])

    def test_removing_an_enforced_constraint_needs_allow_remove_rule(self):
        load(shop(), self.admin)
        p = shop("2")
        p["constraints"] = []
        self.admin.calls.clear()
        with self.assertRaises(PackError) as caught:
            load(p, self.admin)
        self.assertEqual(caught.exception.code, "refused")
        self.assertTrue(any("constraint:materials" in r for r in caught.exception.details))
        self.assertEqual(self.admin.writes(), [])
        self.assertIsNotNone(self.graph.node("constraint:materials"))
        load(p, self.admin, allow_rule_changes=True)
        self.assertIsNone(self.graph.node("constraint:materials"))

    def test_dropping_a_catalogue_rule_needs_allow_remove_rule(self):
        load(shop(), self.admin)
        p = shop("2")
        p["catalogues"]["products"]["rules"] = []
        with self.assertRaises(PackError):
            load(p, self.admin)
        self.assertEqual(ConsultBrain(self.graph).catalogue("products")["rules"], ["materials"])
        load(p, self.admin, allow_rule_changes=True)
        self.assertEqual(ConsultBrain(self.graph).catalogue("products")["rules"], [])

    def test_removing_a_catalogue_needs_allow_remove_rule(self):
        load(shop(), self.admin)
        p = shop("2")
        p["catalogues"] = {}
        with self.assertRaises(PackError):
            load(p, self.admin)
        load(p, self.admin, allow_rule_changes=True)
        with self.assertRaises(Exception):
            ConsultBrain(self.graph).catalogue("products")

    def test_a_pack_may_not_declare_what_another_pack_owns(self):
        load(shop(), self.admin)
        other = shop()
        other["id"] = "rival"
        other["constraints"], other["signals"], other["catalogues"], other["synapses"] = [], [], {}, []
        other["facts"] = [{"id": "product:lamp", "type": "product", "props": {"name": "Rival lamp"}}]
        self.admin.calls.clear()
        with self.assertRaises(PackError) as caught:
            load(other, self.admin)
        self.assertTrue(any("belongs to pack 'shop'" in r for r in caught.exception.details))
        self.assertEqual(self.admin.writes(), [])
        self.assertEqual(self.graph.node("product:lamp").props["name"], "Lamp")

    def test_an_unowned_declaration_is_taken_over_only_with_adopt(self):
        self.admin.call("PUT", "/facts/product%3Alamp", {"type": "product", "props": {"name": "Old"}})
        with self.assertRaises(PackError) as caught:
            load(shop(), self.admin)
        self.assertTrue(any("no pack owns it" in r for r in caught.exception.details))
        self.assertEqual(self.graph.node("product:lamp").props["name"], "Old")
        load(shop(), self.admin, adopt=True)
        self.assertEqual(self.graph.node("product:lamp").props["name"], "Lamp")

    def test_a_load_the_brain_stops_halfway_can_be_loaded_again_fixed_without_adopt(self):
        p = shop()
        p["signals"][0]["delta"] = 0
        with self.assertRaises(PackError) as caught:
            load(p, self.admin)
        self.assertEqual(caught.exception.code, "failed")
        m = self.manifest("shop")
        self.assertIsNone(m["hash"])  # not loaded: what it was about to declare is pending
        self.assertIn("product:lamp", m["pending"]["fact"])
        self.assertIsNotNone(self.graph.node("product:lamp"))
        load(shop(), self.admin)
        m = self.manifest("shop")
        self.assertEqual((m["version"], "pending" in m), ("1", False))
        self.assertEqual(self.graph.node("signal:accepted").props["delta"], 0.2)

    def test_a_forged_manifest_is_ignored_and_can_not_be_declared(self):
        load(shop(), self.admin)
        evil = {"schema": "neurons.pack/1", "id": "evil", "version": "1",
                "facts": [{"id": "zzz", "type": MANIFEST_TYPE, "props": {"pack": "shop", "owns": {}}}]}
        with self.assertRaises(PackError) as caught:
            load(evil, self.admin)
        self.assertEqual(caught.exception.code, "invalid")
        # Even a forged manifest written by hand changes nothing: only pack:<id> facts count.
        self.admin.call("PUT", "/facts/zzz", {"type": MANIFEST_TYPE, "props": {"pack": "shop", "owns": {}}})
        self.admin.call("PUT", "/facts/broken", {"type": MANIFEST_TYPE, "props": {}})
        rival = {"schema": "neurons.pack/1", "id": "rival", "version": "1",
                 "facts": [{"id": "product:lamp", "type": "product", "props": {"name": "HIJACKED"}}]}
        with self.assertRaises(PackError) as caught:
            load(rival, self.admin, adopt=True)
        self.assertTrue(any("belongs to pack 'shop'" in r for r in caught.exception.details))
        self.assertEqual(self.graph.node("product:lamp").props["name"], "Lamp")

    def test_a_field_the_new_version_drops_is_removed(self):
        p = shop()
        p["constraints"][0]["on_fail"] = "flag"
        load(p, self.admin)
        p2 = shop("2")
        result = plan(p2, self.admin, allow_rule_changes=True)
        self.assertIn({"do": "replace", "kind": "constraint", "id": "constraint:materials"}, result["steps"])
        load(p2, self.admin, allow_rule_changes=True)
        self.assertNotIn("on_fail", self.graph.node("constraint:materials").props)

    def test_changing_an_enforced_constraint_needs_allow_rule_changes(self):
        load(shop(), self.admin)
        p = shop("2")
        p["constraints"][0]["paths"] = [["made_of"], ["coated_with"]]
        with self.assertRaises(PackError) as caught:
            load(p, self.admin)
        self.assertTrue(any("would change" in r for r in caught.exception.details))
        load(p, self.admin, allow_rule_changes=True)
        self.assertEqual(self.graph.node("constraint:materials").props["paths"], [["made_of"], ["coated_with"]])

    def test_an_unchanged_constraint_is_kept_across_versions(self):
        load(shop(), self.admin)
        p = shop("2")
        p["facts"][0]["props"]["name"] = "Floor lamp"
        result = load(p, self.admin)
        self.assertIn({"do": "keep", "kind": "constraint", "id": "constraint:materials"}, result["steps"])

    def test_changing_a_catalogue_rule_needs_allow_rule_changes(self):
        load(shop(), self.admin)
        p = shop("2")
        p["catalogues"]["products"]["rules"][0]["unknown"] = "safe"
        with self.assertRaises(PackError) as caught:
            load(p, self.admin)
        self.assertTrue(any("would change its rule" in r for r in caught.exception.details))

    def test_a_catalogue_edit_that_allows_more_needs_allow_rule_changes(self):
        load(shop(), self.admin)
        dropped = shop("2")
        dropped["catalogues"]["products"]["links"] = []  # the chair would no longer reach latex
        known = shop("3")
        known["catalogues"]["products"]["items"]["product:desk"] = {"group": "furniture"}  # says it has data now
        for p, words in ((dropped, "drop 1 link"), (known, "has data it didn't have")):
            with self.assertRaises(PackError, msg=words) as caught:
                load(p, self.admin)
            self.assertTrue(any(words in r for r in caught.exception.details), caught.exception.details)
        named = shop("5")
        named["catalogues"]["products"]["names"] = {"material:latex": ["latex", "rubber"]}
        load(named, self.admin)
        renamed = shop("6")
        renamed["catalogues"]["products"]["names"] = {"material:latex": ["rubber"]}  # "latex" no longer screened
        with self.assertRaises(PackError) as caught:
            load(renamed, self.admin)
        self.assertTrue(any("drop 1 name" in r for r in caught.exception.details), caught.exception.details)
        grown = shop("4")
        grown["catalogues"]["products"]["names"] = {"material:latex": ["latex", "rubber", "caucho"]}
        grown["catalogues"]["products"]["items"]["product:shelf"] = {"group": "furniture", "known": False}
        load(grown, self.admin)  # adding an item, or a link, allows nothing more: no flag needed

    def test_another_packs_unfinished_load_is_owned_by_it(self):
        p = shop()
        p["signals"][0]["delta"] = 0
        with self.assertRaises(PackError):
            load(p, self.admin)
        rival = {"schema": "neurons.pack/1", "id": "rival", "version": "1",
                 "facts": [{"id": "product:lamp", "type": "product", "props": {"name": "Rival"}}]}
        with self.assertRaises(PackError) as caught:
            load(rival, self.admin, adopt=True)
        self.assertTrue(any("belongs to pack 'shop'" in r for r in caught.exception.details))

    def test_nothing_that_does_not_exist_is_planned_for_removal(self):
        p = shop()
        p["catalogues"]["extra"] = {"items": {"x:1": {}}}
        p["signals"][0]["delta"] = 0
        with self.assertRaises(PackError):
            load(p, self.admin)  # stops at the signal, before the catalogues: "extra" was never declared
        result = load(shop(), self.admin)
        self.assertNotIn({"do": "remove", "kind": "catalogue", "id": "extra"}, result["steps"])

    def test_a_fact_something_else_links_to_is_not_removed(self):
        load(shop(), self.admin)
        self.admin.call("PUT", "/facts/review%3A1", {"type": "review", "props": {}})
        self.admin.call("PUT", "/facts/review%3A1/synapses/about/product%3Achair", {})
        p = shop("2")
        p["facts"] = p["facts"][:1]
        p["synapses"] = []
        with self.assertRaises(PackError) as caught:
            load(p, self.admin)
        self.assertTrue(any("product:chair" in r and "link to it" in r for r in caught.exception.details))
        self.assertIsNotNone(self.graph.node("product:chair"))

    def test_a_bar_in_an_id_or_relation_is_refused(self):
        for change in (lambda p: p["facts"].append({"id": "a|b", "type": "t"}),
                       lambda p: p["synapses"].append({"src": "product:lamp", "rel": "x|y", "dst": "product:chair"})):
            p = shop()
            change(p)
            with self.assertRaises(PackError):
                validate(p)

    def test_the_learn_policy_and_names_load_change_and_export(self):
        p = shop()
        p["catalogues"]["products"]["names"] = {"product:lamp": ["lamp"], "material:latex": ["latex"]}
        p["learn_policy"] = {"refuse_answers_mentioning": {"products": ["material"]}, "check_answers": "products"}
        load(p, self.admin)
        brain = ConsultBrain(self.graph)
        self.assertEqual(brain.policy(), {"policy": p["learn_policy"], "owner": "pack:shop"})
        out = export("shop", self.admin)
        self.assertEqual(out["learn_policy"], p["learn_policy"])
        self.assertEqual(out["catalogues"]["products"]["names"]["material:latex"], ["latex"])
        p2 = copy.deepcopy(p)
        p2["version"] = "2"
        p2["learn_policy"] = {"check_answers": "products"}
        with self.assertRaises(PackError):
            load(p2, self.admin)
        load(p2, self.admin, allow_rule_changes=True)
        self.assertEqual(brain.policy()["policy"], {"check_answers": "products"})
        p3 = copy.deepcopy(p2)
        p3["version"] = "3"
        del p3["learn_policy"]
        load(p3, self.admin, allow_rule_changes=True)
        with self.assertRaises(Exception):
            brain.policy()

    def test_a_wrong_token_or_url_is_reported(self):
        with self.assertRaises(PackError) as caught:
            load(shop(), Admin(self.url, "b", "wrong-token"))
        self.assertEqual(caught.exception.code, "failed")
        with self.assertRaises(PackError) as caught:
            Admin("ftp://x", "b", "t")
        self.assertEqual(caught.exception.code, "invalid")
        with self.assertRaises(PackError) as caught:
            Admin(self.url, "b", "")
        self.assertEqual(caught.exception.code, "invalid")


class ExportTest(PackTestCase):
    def test_export_gives_back_the_declarations_and_nothing_learned(self):
        load(shop(), self.admin)
        brain = ConsultBrain(self.graph)
        miss = brain.recall("Is the lamp dimmable?", "en", context={"labels": ["product:lamp"]})
        brain.learn(miss["learn_key"], "Yes, it is dimmable.")
        out = export("shop", self.admin)
        text = json.dumps(out)
        self.assertNotIn("dimmable", text)
        expected = validate(shop())
        self.assertEqual(out["facts"], expected["facts"])
        self.assertEqual(out["synapses"], expected["synapses"])
        self.assertEqual([c["id"] for c in out["constraints"]], ["constraint:materials"])
        self.assertEqual([s["id"] for s in out["signals"]], ["signal:accepted"])
        self.assertEqual(sorted(out["catalogues"]["products"]["items"]), ["product:chair", "product:desk",
                                                                         "product:lamp"])

    def test_an_exported_pack_loads_into_another_brain_unchanged(self):
        load(shop(), self.admin)
        out = export("shop", self.admin)
        result = check(out)
        self.assertEqual(result["refusals"], [])
        other = PackTestCase("run")
        other.setUp()
        try:
            load(out, other.admin)
            self.assertEqual(load(out, other.admin)["steps"], [])
        finally:
            other.tearDown()

    def test_export_of_an_unknown_pack_is_refused(self):
        with self.assertRaises(PackError):
            export("nobody", self.admin)


class CheckAndCliTest(unittest.TestCase):
    def test_check_validates_in_a_throwaway_brain(self):
        self.assertEqual(check(shop())["refusals"], [])
        p = shop()
        p["constraints"][0]["shape"] = "nonsense"
        with self.assertRaises(PackError) as caught:
            check(p)
        self.assertEqual(caught.exception.code, "failed")

    def test_the_command_line_checks_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad = os.path.join(tmp, "good.json"), os.path.join(tmp, "bad.json")
            with open(good, "w", encoding="utf-8") as fh:
                json.dump(shop(), fh)
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(main(["check", good]), 0)
                self.assertEqual(main(["check", bad]), 2)
            self.assertTrue(json.loads(out.getvalue().splitlines()[0])["ok"])
            self.assertEqual(json.loads(err.getvalue())["code"], "invalid")

    def test_the_command_line_needs_the_admin_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "p.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(shop(), fh)
            saved = os.environ.pop("NEURONS_ADMIN_TOKEN", None)
            try:
                err = io.StringIO()
                with redirect_stderr(err), redirect_stdout(io.StringIO()):
                    self.assertEqual(main(["plan", path, "--url", "http://127.0.0.1:9", "--brain", "b"]), 2)
                self.assertIn("NEURONS_ADMIN_TOKEN", err.getvalue())
            finally:
                if saved is not None:
                    os.environ["NEURONS_ADMIN_TOKEN"] = saved


if __name__ == "__main__":
    unittest.main()
