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
from unittest import mock

from neurons import ConsultBrain
from neurons.graph import Graph
from neurons.pack import (MANIFEST_TYPE, Admin, LocalAdmin, PackError, apply, check, export, load, main,
                          plan, validate)
from neurons.store import open_brain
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


class LocalAdminTest(PackTestCase):
    """LocalAdmin and apply(): the brain's own admin routes, in this process, answering as they do over HTTP."""

    def test_apply_declares_what_load_over_http_declares(self):
        other = Graph()
        result = apply(shop(), other)
        self.assertEqual(result, load(shop(), self.admin))
        self.assertEqual(LocalAdmin(other).call("GET", "/facts?type=product&limit=10"),
                         self.admin.call("GET", "/facts?type=product&limit=10"))
        self.assertEqual(export("shop", LocalAdmin(other)), export("shop", self.admin))
        self.assertEqual(other.node("pack:shop").props, self.manifest("shop"))

    def test_a_plan_through_either_admin_is_the_same(self):
        other = Graph()
        apply(shop(), other)
        load(shop(), self.admin)
        v2 = shop("2")
        v2["facts"][0]["props"]["name"] = "Desk lamp"
        del v2["catalogues"]
        self.assertEqual(plan(v2, LocalAdmin(other)), plan(v2, self.admin))

    def test_applying_the_same_pack_again_writes_nothing(self):
        graph = Graph()
        apply(shop(), graph)
        seq = graph.seq
        self.assertEqual(apply(shop(), graph)["steps"], [])
        self.assertEqual(graph.seq, seq)

    def test_a_refused_plan_raises_and_writes_nothing(self):
        graph = Graph()
        apply(shop(), graph)
        rival = shop()
        rival["id"] = "rival"
        seq = graph.seq
        with self.assertRaises(PackError) as caught:
            apply(rival, graph)
        self.assertEqual(caught.exception.code, "refused")
        self.assertTrue(any("belongs to pack 'shop'" in r for r in caught.exception.details))
        self.assertEqual(graph.seq, seq)
        self.assertIsNone(graph.node("pack:rival"))

    def test_the_brain_validates_each_declaration(self):
        p = shop()
        p["constraints"][0]["shape"] = "nonsense"
        with self.assertRaises(PackError) as caught:
            apply(p, Graph())
        self.assertEqual(caught.exception.code, "failed")
        self.assertIn("PUT /constraints/constraint%3Amaterials: 400", str(caught.exception))
        self.assertEqual(caught.exception.details[0]["code"], "bad_request")

    def test_errors_map_like_http_errors(self):
        local = LocalAdmin(Graph())
        for admin in (local, self.admin):
            self.assertIsNone(admin.call("GET", "/facts/nobody", missing_ok=True))
            with self.assertRaises(PackError) as caught:
                admin.call("GET", "/facts/nobody")
            self.assertEqual(caught.exception.code, "failed")
            self.assertEqual(str(caught.exception).split(":")[0], "GET /facts/nobody")
            self.assertIn(": 404 ", str(caught.exception))
            with self.assertRaises(PackError) as caught:
                admin.call("PUT", "/facts/x", {"type": "product", "props": [1]})
            self.assertIn(": 400 ", str(caught.exception))
        local_errors = []
        for admin in (local, self.admin):
            try:
                admin.call("PUT", "/facts/x", {"type": "product", "nonsense": 1})
            except PackError as exc:
                local_errors.append((str(exc), exc.details))
        self.assertEqual(local_errors[0], local_errors[1])

    def test_replies_are_copies_of_the_graph(self):
        graph = Graph()
        apply(shop(), graph)
        reply = LocalAdmin(graph).call("GET", "/facts/product%3Alamp")
        reply["props"]["name"] = "changed"
        self.assertEqual(graph.node("product:lamp").props["name"], "Lamp")

    def test_another_brain_name_routes_too(self):
        graph = Graph()
        admin = LocalAdmin(graph, name="my brain")
        load(shop(), admin)
        self.assertEqual(admin.call("GET", "/facts/pack%3Ashop")["props"]["pack"], "shop")

    def test_check_starts_no_server(self):
        with mock.patch("neurons.server.make_server", side_effect=AssertionError("no server")), \
                mock.patch("threading.Thread.start", side_effect=AssertionError("no thread")):
            self.assertEqual(check(shop())["refusals"], [])


class KeepMintTest(PackTestCase):
    """A fact's ``keep`` props are the application's and its ``mint`` props the brain's secrets: a load never sets,
    changes or unsets the first, mints the second once, and neither is compared or exported."""

    def account(self, version="1", **extra):
        p = shop(version)
        p["facts"].append(dict({"id": "account:main", "type": "account", "props": {"name": "Main"}}, **extra))
        return p

    def test_keep_and_mint_are_validated(self):
        def fact(**extra):
            return self.account(**extra)
        for extra in ({"keep": "visits"}, {"keep": ["visits", "visits"]}, {"keep": [""]}, {"mint": [1]},
                      {"keep": ["name"]}, {"mint": ["name"]}, {"keep": ["a"], "mint": ["a"]}):
            with self.assertRaises(PackError, msg=extra) as caught:
                validate(fact(**extra))
            self.assertEqual(caught.exception.code, "invalid")
        out = validate(fact(keep=["visits"], mint=["secret"]))["facts"][-1]
        self.assertEqual((out["keep"], out["mint"]), (["visits"], ["secret"]))
        self.assertNotIn("keep", validate(shop())["facts"][0])  # absent stays absent: the hash of old packs holds
        self.assertEqual(validate(fact(keep=[]))["facts"][-1], validate(fact())["facts"][-1])

    def test_a_minted_secret_is_made_once_and_never_changed(self):
        load(self.account(mint=["secret"]), self.admin)
        secret = self.graph.node("account:main").props["secret"]
        self.assertIsInstance(secret, str)
        self.assertGreaterEqual(len(secret), 16)
        self.assertEqual(self.manifest("shop")["facts"], {"account:main": {"mint": ["secret"]}})
        v2 = self.account("2", mint=["secret"])
        self.assertIn({"do": "keep", "kind": "fact", "id": "account:main"}, plan(v2, self.admin)["steps"])
        v2["facts"][-1]["props"]["name"] = "Main account"
        load(v2, self.admin)
        props = self.graph.node("account:main").props
        self.assertEqual((props["name"], props["secret"]), ("Main account", secret))

    def test_a_mint_prop_added_later_is_minted_and_dropping_it_unsets_it(self):
        load(self.account(), self.admin)
        v2 = self.account("2", mint=["secret"])
        self.assertIn({"do": "replace", "kind": "fact", "id": "account:main"}, plan(v2, self.admin)["steps"])
        load(v2, self.admin)
        self.assertIn("secret", self.graph.node("account:main").props)
        load(self.account("3"), self.admin)
        self.assertNotIn("secret", self.graph.node("account:main").props)
        self.assertNotIn("facts", self.manifest("shop"))

    def test_kept_props_are_the_applications(self):
        load(self.account(keep=["visits"]), self.admin)
        self.assertNotIn("visits", self.graph.node("account:main").props)  # a load never sets one
        self.graph.set_props("account:main", visits=7)
        self.assertIn({"do": "keep", "kind": "fact", "id": "account:main"},
                      plan(self.account("2", keep=["visits"]), self.admin)["steps"])
        v3 = self.account("3", keep=["visits"])
        v3["facts"][-1]["props"]["name"] = "Main account"
        load(v3, self.admin)
        self.assertEqual(self.graph.node("account:main").props, {"name": "Main account", "visits": 7})
        load(self.account("4"), self.admin)  # without keep, the replace drops what the pack doesn't declare
        self.assertEqual(self.graph.node("account:main").props, {"name": "Main"})

    def test_export_writes_the_lists_and_never_the_values(self):
        load(self.account(keep=["visits"], mint=["secret"]), self.admin)
        self.graph.set_props("account:main", visits=7)
        secret = self.graph.node("account:main").props["secret"]
        out = export("shop", self.admin)
        self.assertNotIn(secret, json.dumps(out))
        self.assertEqual(out["facts"][-1], {"id": "account:main", "type": "account", "props": {"name": "Main"},
                                            "keep": ["visits"], "mint": ["secret"]})
        self.assertEqual(out["facts"], validate(self.account(keep=["visits"], mint=["secret"]))["facts"])
        other = Graph()
        apply(out, other)
        self.assertNotEqual(other.node("account:main").props["secret"], secret)  # its own secret
        self.assertEqual(apply(out, other)["steps"], [])

    def test_the_facts_route_takes_keep_and_mint(self):
        for admin in (LocalAdmin(Graph()), self.admin):
            created = admin.call("PUT", "/facts/x", {"type": "thing", "props": {"a": 1}, "mint": ["key"]})
            key = created["props"]["key"]
            admin.call("PUT", "/facts/x", {"type": "thing", "props": {"a": 1, "n": 2}})  # no mint: key is stale
            self.assertNotIn("key", admin.call("GET", "/facts/x")["props"])
            admin.call("PUT", "/facts/x", {"type": "thing", "props": {"a": 2}, "keep": ["n"], "mint": ["key"]})
            props = admin.call("GET", "/facts/x")["props"]
            self.assertEqual((props["a"], props["n"]), (2, 2))
            self.assertNotEqual(props["key"], key)
            again = admin.call("PUT", "/facts/x", {"type": "thing", "props": {"a": 2}, "mint": ["key", "n"]})
            self.assertEqual(again["props"], props)  # present: never changed
            for bad in ({"keep": "n"}, {"keep": ["n", "n"]}, {"keep": [""]}, {"keep": ["a"]}, {"mint": ["id"]},
                        {"keep": ["n"], "mint": ["n"]}, {"keep": [1]}):
                with self.assertRaises(PackError, msg=bad) as caught:
                    admin.call("PUT", "/facts/x", dict({"type": "thing", "props": {"a": 2}}, **bad))
                self.assertIn(": 400 ", str(caught.exception))


class InterruptedLoadTest(PackTestCase):
    """A load the brain stops halfway never lets an export show a secret it minted or a prop it keeps."""

    def test_an_export_mid_load_hides_both_versions_keep_and_mint(self):
        """Before: the pending manifest kept the previous version's lists only, so the secret minted by the
        stopped load was exported as a declared prop."""
        v1 = {"schema": "neurons.pack/1", "id": "p", "version": "1",
              "facts": [{"id": "f", "type": "thing", "props": {"n": 1}, "keep": ["seen"]}]}
        load(v1, self.admin)
        self.graph.set_props("f", seen=3)
        v2 = copy.deepcopy(v1)
        v2["version"] = "2"
        v2["facts"][0].pop("keep")
        v2["facts"][0]["mint"] = ["token"]
        v2["signals"] = [{"id": "s", "on": "committed", "relation": "uses", "delta": 0.1, "src": "nope"}]
        with self.assertRaises(PackError):
            load(v2, self.admin)  # the brain refuses the signal after the fact was declared
        props = self.graph.node("f").props
        self.assertIn("token", props)
        out = export("p", self.admin)
        self.assertNotIn(props["token"], json.dumps(out))
        self.assertEqual(out["facts"], [{"id": "f", "type": "thing", "props": {"n": 1}, "keep": ["seen"],
                                         "mint": ["token"]}])
        v2["signals"] = []
        load(v2, self.admin)  # fixed: the final manifest holds the new lists only
        self.assertEqual(self.manifest("p")["facts"], {"f": {"mint": ["token"]}})
        self.assertEqual(self.graph.node("f").props["token"], props["token"])


class RecordedSignalTest(PackTestCase):
    def test_a_record_never_teaches_a_rule_or_a_manifest(self):
        """Before: a record mentioning a signal or the pack's manifest taught a learned synapse into it, and every
        later load that dropped that signal stopped halfway (409 referenced)."""
        from neurons.episodes import EpisodeBrain

        v1 = {"schema": "neurons.pack/1", "id": "p", "version": "1",
              "facts": [{"id": "a", "type": "thing"}, {"id": "b", "type": "thing"}],
              "signals": [{"id": "rec", "on": "recorded", "record": "note", "src": "a", "relation": "rel",
                           "delta": 0.1},
                          {"id": "x", "on": "accepted", "relation": "goes_with", "delta": 0.1}]}
        load(v1, self.admin)
        brain = EpisodeBrain(self.graph)
        ep = brain.open_episode("job")
        brain.record(ep, "note", mentions=["signal:x", "pack:p", "b"])
        self.assertEqual([(x["src"], x["dst"]) for x in brain.close_episode(ep, "done")["learned"]], [("a", "b")])
        v2 = copy.deepcopy(v1)
        v2["version"] = "2"
        v2["signals"] = v2["signals"][:1]
        load(v2, self.admin)
        self.assertIsNone(self.graph.node("signal:x"))
        self.assertNotIn("pending", self.manifest("p"))


class RetireTest(PackTestCase):
    """A fact with history (learned or episodic synapses) that a new version no longer declares is retired, not
    removed."""

    def without_chair(self, version="2"):
        p = shop(version)
        p["facts"] = [f for f in p["facts"] if f["id"] != "product:chair"]
        p["synapses"] = []
        p["catalogues"]["products"]["links"] = []
        p["catalogues"]["products"]["items"].pop("product:chair")
        return p

    def test_the_facts_route_counts_history(self):
        load(shop(), self.admin)
        read = self.admin.call("GET", "/facts/product%3Achair?history=true")
        self.assertEqual(read["history"], 0)  # a FACT synapse is not history
        self.graph.reinforce("product:chair", "bought_with", "product:lamp", 0.5)
        self.graph.add_node("ep:1", "episode", "episodic")
        self.graph.add_edge("ep:1", "mentions", "product:chair", "episodic")
        self.assertEqual(self.admin.call("GET", "/facts/product%3Achair?history=true")["history"], 2)
        self.assertEqual(LocalAdmin(self.graph).call("GET", "/facts/product%3Achair?history=true")["history"], 2)
        self.assertNotIn("history", self.admin.call("GET", "/facts/product%3Achair"))  # asked for only
        with self.assertRaises(PackError) as caught:
            self.admin.call("GET", "/facts/product%3Achair?history=yes")
        self.assertIn(": 400 ", str(caught.exception))

    def test_a_server_without_history_still_gets_a_dropped_fact_removed(self):
        """A server older than ``history`` refuses any parameter on a fact's read and never answers ``history``:
        the plan must not ask for it, and removes the fact as before."""
        load(shop(), self.admin)
        local = LocalAdmin(self.graph)

        class OldServer:  # the previous release's fact read: no parameter taken
            def call(self, method, path, body=None, missing_ok=False):
                if method == "GET" and path.startswith("/facts/") and "?" in path:
                    raise PackError("failed", f"{method} {path}: 400 unknown parameter 'history'",
                                    [{"error": "unknown parameter 'history'", "code": "bad_request"}])
                reply = local.call(method, path, body, missing_ok)
                if isinstance(reply, dict):
                    reply.pop("history", None)
                return reply

        steps = load(self.without_chair(), OldServer(), allow_rule_changes=True)
        self.assertIn({"do": "remove", "kind": "fact", "id": "product:chair"}, steps["steps"])
        self.assertIsNone(self.graph.node("product:chair"))

    def test_retiring_merges_and_never_reverts_what_the_application_writes(self):
        """Before: the retire read the fact, then replaced it whole with what it had read: a counter the application
        changed in between went back, a prop it added was unset."""
        v1 = shop()
        v1["facts"][1]["keep"] = ["stock"]
        load(v1, self.admin)
        self.graph.reinforce("product:chair", "bought_with", "product:lamp", 0.5)
        self.graph.set_props("product:chair", stock=10)
        real = self.admin.call

        def racing(method, path, body=None, missing_ok=False):
            reply = real(method, path, body, missing_ok)
            if method == "GET" and path == "/facts/product%3Achair" and self.graph.node("product:chair").props.get(
                    "stock") == 10 and any(c[0] == "DELETE" for c in self.admin.calls):
                self.graph.set_props("product:chair", stock=9, last_sale="2026-11-08")  # the application, meanwhile
            return reply

        with mock.patch.object(self.admin, "call", side_effect=racing):
            load(self.without_chair(), self.admin, allow_rule_changes=True)
        self.assertEqual(self.graph.node("product:chair").props,
                         {"name": "Chair", "stock": 9, "last_sale": "2026-11-08", "retired": True})

    def test_the_facts_route_merges(self):
        for admin in (LocalAdmin(Graph()), self.admin):
            admin.call("PUT", "/facts/x", {"type": "thing", "props": {"a": 1, "b": 2}})
            merged = admin.call("PUT", "/facts/x", {"type": "thing", "props": {"c": 3}, "merge": True})
            self.assertEqual(merged["props"], {"a": 1, "b": 2, "c": 3})
            for path, body, status in (("/facts/x", {"type": "thing", "props": {}, "merge": 1}, ": 400 "),
                                       ("/facts/y", {"type": "thing", "props": {}, "merge": True}, ": 404 "),
                                       ("/facts/x", {"type": "other", "props": {}, "merge": True}, ": 409 ")):
                with self.assertRaises(PackError) as caught:
                    admin.call("PUT", path, body)
                self.assertIn(status, str(caught.exception))

    def test_a_fact_with_a_learned_synapse_is_retired_cleanly(self):
        """Before: the plan said remove, the load deleted the chair's synapses, then refused to delete the chair (a
        LEARNED edge still touched it) and stopped halfway."""
        load(shop(), self.admin)
        self.graph.reinforce("product:chair", "bought_with", "product:lamp", 0.5)
        v2 = self.without_chair()
        steps = plan(v2, self.admin, allow_rule_changes=True)
        self.assertEqual(steps["refusals"], [])
        self.assertIn({"do": "retire", "kind": "fact", "id": "product:chair"}, steps["steps"])
        self.assertNotIn({"do": "remove", "kind": "fact", "id": "product:chair"}, steps["steps"])
        load(v2, self.admin, allow_rule_changes=True)
        self.assertEqual(self.graph.node("product:chair").props, {"name": "Chair", "retired": True})
        self.assertIsNone(self.graph.edge("product:chair", "made_of", "material:latex", "fact"))
        self.assertIsNotNone(self.graph.edge("product:chair", "bought_with", "product:lamp", "learned"))
        m = self.manifest("shop")
        self.assertEqual(m["retired"], ["product:chair"])
        self.assertIn("product:chair", m["owns"]["fact"])
        self.assertNotIn("pending", m)
        self.assertNotIn("product:chair", [f["id"] for f in export("shop", self.admin)["facts"]])

        # Still retired, with nothing to do, through later versions; still owned.
        v3 = self.without_chair("3")
        self.assertEqual([s for s in plan(v3, self.admin)["steps"] if s["id"] == "product:chair"], [])
        load(v3, self.admin)
        self.assertEqual(self.manifest("shop")["retired"], ["product:chair"])
        rival = {"schema": "neurons.pack/1", "id": "rival", "version": "1",
                 "facts": [{"id": "product:chair", "type": "product"}]}
        with self.assertRaises(PackError) as caught:
            load(rival, self.admin, adopt=True)
        self.assertTrue(any("belongs to pack 'shop'" in r for r in caught.exception.details))

        # Declared again: replaced normally, no longer retired.
        load(shop("4"), self.admin, allow_rule_changes=True)
        self.assertEqual(self.graph.node("product:chair").props, {"name": "Chair"})
        self.assertNotIn("retired", self.manifest("shop"))
        self.assertEqual(self.manifest("shop")["owns"]["fact"], [f["id"] for f in shop()["facts"]])

    def test_a_fact_with_history_is_retired_even_when_something_else_links_to_it(self):
        load(shop(), self.admin)
        self.admin.call("PUT", "/facts/review%3A1", {"type": "review", "props": {}})
        self.admin.call("PUT", "/facts/review%3A1/synapses/about/product%3Achair", {})
        self.graph.add_node("ep:1", "episode", "episodic")
        self.graph.add_edge("ep:1", "mentions", "product:chair", "episodic")
        load(self.without_chair(), self.admin, allow_rule_changes=True)
        self.assertTrue(self.graph.node("product:chair").props["retired"])
        self.assertIsNotNone(self.graph.edge("review:1", "about", "product:chair", "fact"))

    def test_a_fact_without_history_is_still_removed(self):
        load(shop(), self.admin)
        steps = load(self.without_chair(), self.admin, allow_rule_changes=True)
        self.assertIn({"do": "remove", "kind": "fact", "id": "product:chair"}, steps["steps"])
        self.assertIsNone(self.graph.node("product:chair"))
        self.assertNotIn("retired", self.manifest("shop"))


class ProtectTest(unittest.TestCase):
    """A pack's ``protect``: the brain protects the union over every loaded pack, and only allow_rule_changes may
    weaken it."""

    def protected(self, version="1", types=("material",), relations=("made_of",)):
        return dict(shop(version), protect={"types": list(types), "relations": list(relations)})

    def test_protect_is_validated_and_normalised(self):
        for bad in ([], {"kinds": []}, {"types": "material"}, {"types": [""]}, {"relations": [1]}):
            with self.assertRaises(PackError, msg=bad):
                validate(dict(shop(), protect=bad))
        self.assertEqual(validate(dict(shop(), protect={"types": ["b", "a", "b"]}))["protect"],
                         {"types": ["a", "b"], "relations": []})
        self.assertNotIn("protect", validate(shop()))

    def test_a_load_protects_what_the_pack_names(self):
        graph = Graph()
        apply(self.protected(), graph)
        self.assertEqual((graph.protected_types, graph.protected_relations), ({"material"}, {"made_of"}))
        self.assertEqual(graph.node("pack:shop").props["protect"], {"types": ["material"], "relations": ["made_of"]})
        with self.assertRaises(PackError) as caught:
            LocalAdmin(graph).call("DELETE", "/facts/material%3Alatex?cascade=true")
        self.assertEqual(caught.exception.details[0]["code"], "protected")
        self.assertIsNotNone(graph.node("material:latex"))

    def test_a_load_over_http_protects_too(self):
        case = PackTestCase("run")
        case.setUp()
        try:
            load(self.protected(), case.admin)
            self.assertEqual(case.graph.protected_types, {"material"})
            self.assertEqual(export("shop", case.admin)["protect"], {"types": ["material"], "relations": ["made_of"]})
        finally:
            case.tearDown()

    def test_the_union_over_packs_and_the_owner(self):
        graph = Graph(protected_types={"own"})
        apply(self.protected(), graph)
        other = {"schema": "neurons.pack/1", "id": "other", "version": "1", "protect": {"relations": ["part_of"]}}
        result = apply(other, graph)
        self.assertEqual(result["steps"], [{"do": "create", "kind": "protect", "id": "protect"}])
        self.assertEqual(graph.protected_types, {"own", "material"})
        self.assertEqual(graph.protected_relations, {"made_of", "part_of"})
        graph.protected_types = graph.protected_types | {"later"}  # set by the owner after the Graph was made
        apply(self.protected("2", types=("material", "tool")), graph)
        self.assertEqual(graph.protected_types, {"own", "later", "material", "tool"})
        apply(self.protected("3", types=()), graph, allow_rule_changes=True)
        self.assertEqual(graph.protected_types, {"own", "later"})

    def test_an_owner_assigning_its_own_protection_keeps_the_packs(self):
        """Before: an owner (a ``prepare``) assigning protected_types after a pack load replaced the pack's
        protection until the next manifest write or a restart."""
        graph = Graph(protected_types={"own"})
        apply(self.protected(), graph)
        graph.protected_types = frozenset({"other"})
        graph.protected_relations = frozenset({"other_rel"})
        self.assertEqual((graph.protected_types, graph.protected_relations),
                         ({"other", "material"}, {"other_rel", "made_of"}))
        with self.assertRaises(PackError) as caught:
            LocalAdmin(graph).call("DELETE", "/facts/material%3Alatex?cascade=true")
        self.assertEqual(caught.exception.details[0]["code"], "protected")
        apply(self.protected("2", types=(), relations=()), graph, allow_rule_changes=True)
        self.assertEqual((graph.protected_types, graph.protected_relations), ({"other"}, {"other_rel"}))

    def test_a_prepare_after_pack_keeps_the_packs_protection(self):
        from neurons import mcp

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "shop.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(self.protected(), fh)
            seen = {}

            def prepare(g):
                g.protected_types = frozenset({"other"})
                seen["graph"] = g

            with mock.patch.object(mcp.McpServer, "serve_stdio", lambda self, *a, **k: None), \
                    redirect_stderr(io.StringIO()):
                mcp.main(["--brain", os.path.join(tmp, "brain"), "--pack", path], prepare=prepare)
            self.assertEqual(seen["graph"].protected_types, {"other", "material"})

    def test_weakening_needs_allow_rule_changes(self):
        graph = Graph()
        apply(self.protected(), graph)
        seq = graph.seq
        for weaker in (self.protected("2", relations=()), shop("2")):
            with self.assertRaises(PackError) as caught:
                apply(weaker, graph)
            self.assertEqual(caught.exception.code, "refused")
            self.assertTrue(any("made_of" in r and "allow_rule_changes" in r for r in caught.exception.details))
            self.assertEqual(graph.seq, seq)
        apply(self.protected("2", types=("material", "tool")), graph)  # protecting more is no weakening
        self.assertEqual(graph.protected_types, {"material", "tool"})
        self.assertIn({"do": "remove", "kind": "protect", "id": "protect"},
                      plan(shop("3"), LocalAdmin(graph))["steps"])
        apply(shop("3"), graph, allow_rule_changes=True)
        self.assertEqual((graph.protected_types, graph.protected_relations), (set(), set()))
        self.assertNotIn("protect", graph.node("pack:shop").props)

    def test_an_opened_brain_directory_is_protected(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph = open_brain(tmp)
            try:
                apply(self.protected(), graph)
            finally:
                graph.log.close()
            graph = open_brain(tmp)
            try:
                self.assertEqual((graph.protected_types, graph.protected_relations), ({"material"}, {"made_of"}))
            finally:
                graph.log.close()

    def test_export_round_trips_protect(self):
        graph = Graph()
        apply(self.protected(), graph)
        out = export("shop", LocalAdmin(graph))
        self.assertEqual(out["protect"], {"types": ["material"], "relations": ["made_of"]})
        self.assertIn({"do": "keep", "kind": "protect", "id": "protect"}, plan(out, LocalAdmin(graph))["steps"])
        other = Graph()
        apply(out, other)
        self.assertEqual((other.protected_types, other.protected_relations), ({"material"}, {"made_of"}))
        self.assertEqual(apply(out, other)["steps"], [])


class UnenforcedConstraintTest(unittest.TestCase):
    """A constraint the brain would store unenforced is refused; exports never carry the brain's ``enforced``."""

    def test_a_constraint_this_engine_would_not_evaluate_is_refused(self):
        p = shop()
        p["constraints"].append({"id": "half", "shape": "compare", "left": "episode.total"})  # no op, no right
        graph = Graph()
        result = plan(p, LocalAdmin(graph))
        self.assertTrue(any("constraint:half" in r and "does not evaluate" in r for r in result["refusals"]))
        with self.assertRaises(PackError) as caught:
            apply(p, graph)
        self.assertEqual(caught.exception.code, "refused")
        self.assertEqual(graph.seq, 0)
        p["constraints"][-1].update(op="<=", right=100)
        self.assertEqual(apply(p, graph)["refusals"], [])

    def test_export_never_writes_enforced(self):
        graph = Graph()
        apply(shop(), graph)
        admin = LocalAdmin(graph)
        admin.call("PUT", "/constraints/constraint%3Amaterials",  # changed by hand into a form nothing evaluates
                   {"shape": "compare", "left": "x", "owner": "usecase:shop"})
        self.assertIs(admin.call("GET", "/constraints/constraint%3Amaterials")["enforced"], False)
        out = export("shop", admin)
        self.assertNotIn("enforced", out["constraints"][0])
        with self.assertRaises(PackError) as caught:
            check(out)  # refused for what it is, not for a field the brain adds
        self.assertTrue(any("does not evaluate" in r for r in caught.exception.details))
        apply(shop("2"), graph, allow_rule_changes=True)
        self.assertEqual([set(c) & {"enforced"} for c in export("shop", admin)["constraints"]], [set()])


class CoverageCheckTest(unittest.TestCase):
    """A pack's ``checks``: every fact of a type must reach something through the pack's synapses or hold a value,
    checked on the pack alone, refusing or warning."""

    def checked(self, *checks):
        return dict(shop(), checks=list(checks))

    def test_checks_are_validated_and_normalised(self):
        for bad in ({}, [1], [{"id": "c", "type": "product"}], [{"id": "c", "type": "product", "any": []}],
                    [{"id": "c", "type": "product", "any": [{"path": []}]}],
                    [{"id": "c", "type": "product", "any": [{"path": ["made_of"], "prop": {"a": 1}}]}],
                    [{"id": "c", "type": "product", "any": [{"prop": {}}]}],
                    [{"id": "c", "type": "product", "any": [{"prop": {"a": [1]}}]}],
                    [{"id": "c", "type": "product", "any": [{"other": 1}]}],
                    [{"id": "c", "type": "product", "any": [{"prop": {"name": "Lamp"}}], "level": "loud"}],
                    [{"id": "c", "type": "product", "any": [{"prop": {"name": "Lamp"}}], "extra": 1}],
                    [{"id": "c", "type": "x", "any": [{"path": ["r"]}]}, {"id": "c", "type": "y",
                                                                          "any": [{"path": ["r"]}]}]):
            with self.assertRaises(PackError, msg=bad) as caught:
                validate(dict(shop(), checks=bad))
            self.assertEqual(caught.exception.code, "invalid")
        p = validate(self.checked({"id": "made", "type": "material", "any": [{"prop": {"name": "latex"}}]}))
        self.assertEqual(p["checks"], [{"id": "made", "type": "material", "any": [{"prop": {"name": "latex"}}],
                                        "level": "refuse"}])
        self.assertNotIn("checks", validate(shop()))

    def test_a_refusing_check_names_every_failing_fact(self):
        with self.assertRaises(PackError) as caught:
            validate(self.checked({"id": "materials", "type": "product", "any": [{"path": ["made_of"]}]}))
        self.assertEqual(caught.exception.code, "invalid")
        self.assertIn("product:lamp", str(caught.exception))
        self.assertNotIn("product:chair", str(caught.exception))  # it reaches latex
        self.assertIn("1 fact(s)", caught.exception.details[0])

    def test_a_path_must_be_followed_in_order_to_a_fact(self):
        p = shop()
        p["facts"].append({"id": "supplier:acme", "type": "supplier", "props": {}})
        p["synapses"].append({"src": "material:latex", "rel": "supplied_by", "dst": "supplier:acme"})
        p["checks"] = [{"id": "sourced", "type": "product", "level": "warn",
                        "any": [{"path": ["made_of", "supplied_by"]}]}]
        self.assertEqual(validate(p)["checks"][0]["level"], "warn")
        from neurons.pack import check_warnings
        self.assertEqual(len(check_warnings(validate(p))), 1)
        self.assertIn("product:lamp", check_warnings(validate(p))[0])
        self.assertNotIn("product:chair", check_warnings(validate(p))[0])
        p["checks"][0]["any"] = [{"path": ["supplied_by", "made_of"]}]  # the wrong order reaches nothing
        self.assertIn("product:chair", check_warnings(validate(p))[0])

    def test_any_entry_satisfies_and_a_prop_must_hold_exactly(self):
        ok = self.checked({"id": "c", "type": "product", "any": [{"path": ["made_of"]}, {"prop": {"name": "Lamp"}}]})
        self.assertEqual(validate(ok)["checks"][0]["id"], "c")
        for value in ("lamp", ["Lamp"], None):
            with self.assertRaises(PackError, msg=value):
                validate(self.checked({"id": "c", "type": "product", "any": [{"path": ["made_of"]},
                                                                             {"prop": {"name": value}}]}))
        p = shop()
        p["facts"][0]["props"]["count"] = 1
        with self.assertRaises(PackError):  # True is not 1
            validate(dict(p, checks=[{"id": "c", "type": "product",
                                      "any": [{"path": ["made_of"]}, {"prop": {"count": True}}]}]))
        validate(dict(p, checks=[{"id": "c", "type": "product", "any": [{"path": ["made_of"]},
                                                                        {"prop": {"count": 1.0}}]}]))

    def test_the_failing_ids_are_capped_with_a_count(self):
        p = shop()
        p["facts"] += [{"id": f"product:p{i:02}", "type": "product", "props": {}} for i in range(14)]
        with self.assertRaises(PackError) as caught:
            validate(dict(p, checks=[{"id": "c", "type": "product", "any": [{"path": ["made_of"]}]}]))
        message = str(caught.exception)
        self.assertIn("15 fact(s)", message)
        self.assertIn("and 5 more", message)
        self.assertNotIn("product:p13", message)

    def test_warnings_reach_plan_apply_check_and_the_command_line(self):
        warned = self.checked({"id": "materials", "type": "product", "level": "warn", "any": [{"path": ["made_of"]}]})
        self.assertEqual(check(shop())["warnings"], [])
        self.assertEqual(len(check(warned)["warnings"]), 1)
        graph = Graph()
        self.assertEqual(plan(warned, LocalAdmin(graph))["warnings"], check(warned)["warnings"])
        self.assertIn("product:lamp", apply(warned, graph)["warnings"][0])
        again = apply(warned, graph)
        self.assertEqual((again["steps"], len(again["warnings"])), ([], 1))  # the hash short-circuit too
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "p.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(warned, fh)
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["check", path]), 0)
                self.assertEqual(main(["load", path, "--dir", os.path.join(tmp, "brain")]), 0)
            check_line, load_reply = out.getvalue().split("\n", 1)
            self.assertEqual(len(json.loads(check_line)["warnings"]), 1)
            self.assertEqual(len(json.loads(load_reply)["warnings"]), 1)

    def test_checks_are_hashed_stored_and_exported(self):
        graph = Graph()
        admin = LocalAdmin(graph)
        first = {"id": "c", "type": "product", "level": "warn", "any": [{"path": ["made_of"]}]}
        apply(self.checked(first), graph)
        self.assertEqual(graph.node("pack:shop").props["checks"], [first])
        out = export("shop", admin)
        self.assertEqual(out["checks"], [first])
        self.assertEqual(apply(out, Graph())["warnings"], check(self.checked(first))["warnings"])
        self.assertEqual([s for s in plan(out, admin)["steps"] if s["kind"] == "checks"],
                         [{"do": "keep", "kind": "checks", "id": "checks"}])  # exported as they were declared
        changed = dict(first, any=[{"path": ["made_of"]}, {"prop": {"name": "Lamp"}}])
        result = plan(self.checked(changed), admin)
        self.assertEqual([s for s in result["steps"] if s["kind"] == "checks"],
                         [{"do": "replace", "kind": "checks", "id": "checks"}])
        apply(self.checked(changed), graph)
        self.assertEqual(export("shop", admin)["checks"], [dict(changed)])
        apply(shop("2"), graph)
        self.assertNotIn("checks", graph.node("pack:shop").props)
        self.assertNotIn("checks", export("shop", admin))

    def test_a_pack_without_checks_keeps_its_hash(self):
        from neurons.pack import content_hash
        self.assertNotEqual(content_hash(validate(self.checked(
            {"id": "c", "type": "material", "any": [{"prop": {"name": "latex"}}]}))), content_hash(validate(shop())))
        self.assertEqual(content_hash(validate(shop())), content_hash(validate(copy.deepcopy(shop()))))


class DirCliTest(unittest.TestCase):
    """The command line on a local brain directory (--dir) instead of a server (--url/--brain)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = os.path.join(self.tmp.name, "brain")
        self.file = os.path.join(self.tmp.name, "shop.json")
        with open(self.file, "w", encoding="utf-8") as fh:
            json.dump(shop(), fh)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_plan_and_export_never_make_a_directory(self):
        """Before: a mistyped --dir made an empty brain there, though plan and export only read."""
        for argv in (["plan", self.file], ["export", "shop"]):
            code, out, err = self.run_cli(*argv, "--dir", self.brain)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("no brain directory", err)
            self.assertFalse(os.path.exists(self.brain))
        self.assertEqual(self.run_cli("load", self.file, "--dir", self.brain)[0], 0)  # a load may start one

    def test_plan_load_and_export_on_a_directory(self):
        open_brain(self.brain).log.close()  # an empty brain
        code, out, _ = self.run_cli("plan", self.file, "--dir", self.brain)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["steps"])
        graph = open_brain(self.brain)
        try:
            self.assertIsNone(graph.node("pack:shop"))  # a plan writes nothing
        finally:
            graph.log.close()
        code, out, _ = self.run_cli("load", self.file, "--dir", self.brain)
        self.assertEqual(code, 0)
        code, out, _ = self.run_cli("load", self.file, "--dir", self.brain)
        self.assertEqual((code, json.loads(out)["steps"]), (0, []))
        code, out, _ = self.run_cli("export", "shop", "--dir", self.brain)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["facts"], validate(shop())["facts"])
        graph = open_brain(self.brain)  # closed (and its lock released) by the command line
        try:
            self.assertEqual(graph.node("pack:shop").props["version"], "1")
        finally:
            graph.log.close()

    def test_a_refused_plan_on_a_directory_exits_1(self):
        self.assertEqual(self.run_cli("load", self.file, "--dir", self.brain)[0], 0)
        rival = os.path.join(self.tmp.name, "rival.json")
        with open(rival, "w", encoding="utf-8") as fh:
            json.dump(dict(shop(), id="rival"), fh)
        code, out, _ = self.run_cli("load", rival, "--dir", self.brain)
        self.assertEqual(code, 1)
        self.assertTrue(json.loads(out)["refusals"])

    def test_exactly_one_form_is_accepted(self):
        for argv in (["plan", self.file, "--dir", self.brain, "--url", "http://127.0.0.1:9", "--brain", "b"],
                     ["plan", self.file, "--dir", self.brain, "--brain", "b"],
                     ["plan", self.file],
                     ["plan", self.file, "--url", "http://127.0.0.1:9"],
                     ["export", "shop"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                main(argv)
            self.assertEqual(caught.exception.code, 2)

    def test_a_held_brain_exits_2_with_one_line(self):
        graph = open_brain(self.brain)
        try:
            code, out, err = self.run_cli("load", self.file, "--dir", self.brain)
        finally:
            graph.log.close()
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("already open", err)


class CheckAndCliTest(unittest.TestCase):
    def test_check_holds_bodies_to_a_servers_size_limit(self):
        """Before: check said OK to a pack whose manifest a server refuses (413), so a load over HTTP stopped
        halfway. A brain held in this process (apply) takes any size."""
        big = {"schema": "neurons.pack/1", "id": "big", "version": "1",
               "facts": [{"id": f"product-number-{i:05d}", "type": "product"} for i in range(3000)]}
        with self.assertRaises(PackError) as caught:
            check(big)
        self.assertIn(": 413 ", str(caught.exception))
        self.assertEqual(caught.exception.details[0]["code"], "too_large")
        self.assertEqual(len(apply(big, Graph())["steps"]), 3000)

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
